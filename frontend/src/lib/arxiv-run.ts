import { spawn } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import { access, copyFile, mkdir, open, readFile, realpath, stat, unlink, writeFile } from "node:fs/promises";
import path from "node:path";
import { constants } from "node:fs";
import { DECORATION_MODELS, RUN_STATUSES, isRecord, parseSourceTables } from "./arxiv-types.ts";
import type { DecorationModel, DecorationResult, RequirementInput, VerifiedRun } from "./arxiv-types.ts";

const MAX_BODY_BYTES = 2 * 1024 * 1024;
const MAX_OUTPUT_BYTES = 8 * 1024 * 1024;
const TIMEOUT_MS = 20 * 60 * 1000;
const VENV_PYTHON = process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python";

export interface RunnerOptions {
  input: RequirementInput;
  outputDir: string;
  projectRoot: string;
  signal: AbortSignal;
}

type Runner = (options: RunnerOptions) => Promise<unknown>;

function failure(message: string, status: VerifiedRun["status"] = "error"): VerifiedRun {
  return { status, message, artifacts: {}, artifact_urls: {} };
}

function response(body: object, status = 200): Response {
  return Response.json(body, { status, headers: { "cache-control": "no-store" } });
}

export function validateInput(value: unknown): RequirementInput {
  if (!isRecord(value)) throw new Error("Send a JSON object with a requirement.");
  const allowed = new Set(["request", "orientation", "tables"]);
  if (Object.keys(value).some((key) => !allowed.has(key))) {
    throw new Error("Only request, orientation, and optional source tables are accepted. Chart and layout selection are automatic.");
  }
  if (typeof value.request !== "string" || !value.request.trim() || value.request.length > 12000) {
    throw new Error("Enter a requirement between 1 and 12,000 characters.");
  }
  const orientation = value.orientation ?? "portrait";
  if (orientation !== "portrait" && orientation !== "landscape") {
    throw new Error("Orientation must be portrait or landscape.");
  }
  return {
    request: value.request.trim(),
    orientation,
    ...(value.tables === undefined ? {} : { tables: parseSourceTables(value.tables) }),
  };
}

async function readJson(request: Request): Promise<unknown> {
  if (!request.headers.get("content-type")?.includes("application/json")) {
    throw new Error("The request must use application/json.");
  }
  const reader = request.body?.getReader();
  if (!reader) throw new Error("A JSON request body is required.");
  const chunks: Uint8Array[] = [];
  let length = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      length += value.length;
      if (length > MAX_BODY_BYTES) {
        await reader.cancel();
        throw new Error("Source data exceeds the 2 MB request limit.");
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  try {
    return JSON.parse(Buffer.concat(chunks).toString("utf8"));
  } catch {
    throw new Error("The request body is not valid JSON.");
  }
}

async function findPython(projectRoot: string): Promise<string> {
  if (process.env.RISKSCRIBE_PYTHON) return process.env.RISKSCRIBE_PYTHON;
  for (const directory of [projectRoot, path.join(projectRoot, "riskscribe_supplement")]) {
    const executable = path.join(directory, VENV_PYTHON);
    try {
      await access(/* turbopackIgnore: true */ executable, constants.X_OK);
      return executable;
    } catch { /* Try the next local environment. */ }
  }
  return process.platform === "win32" ? "python" : "python3";
}

export async function executeRunner({ input, outputDir, projectRoot, signal }: RunnerOptions): Promise<unknown> {
  const python = await findPython(projectRoot);
  const pythonPath = [path.join(projectRoot, "riskscribe_supplement/src"), process.env.PYTHONPATH]
    .filter(Boolean).join(path.delimiter);
  return new Promise((resolve, reject) => {
    const child = spawn(python, [path.join(projectRoot, "backend/arxiv_runner.py"), "--output-dir", outputDir], {
      cwd: projectRoot,
      env: { ...process.env, PYTHONPATH: pythonPath, PYTHONUNBUFFERED: "1" },
      stdio: ["pipe", "pipe", "pipe"],
      signal,
    });
    const stdout: Buffer[] = [];
    let outputBytes = 0;
    let stopped = false;
    const stop = (message: string) => {
      if (stopped) return;
      stopped = true;
      child.kill("SIGKILL");
      reject(new Error(message));
    };
    const timer = setTimeout(() => stop("The run exceeded the 20-minute processing limit. No completed SVG was returned."), TIMEOUT_MS);
    child.stdout.on("data", (chunk: Buffer) => {
      outputBytes += chunk.length;
      if (outputBytes > MAX_OUTPUT_BYTES) stop("The pipeline returned too much output.");
      else stdout.push(chunk);
    });
    child.stderr.on("data", (chunk: Buffer) => {
      outputBytes += chunk.length;
      if (outputBytes > MAX_OUTPUT_BYTES) stop("The pipeline returned too much diagnostic output.");
    });
    child.stdin.on("error", () => { /* Process errors are handled below. */ });
    child.on("error", (error: NodeJS.ErrnoException) => {
      clearTimeout(timer);
      stopped = true;
      reject(new Error(error.name === "AbortError" ? "The run was cancelled." :
        error.code === "ENOENT" ? "Python was not found. Configure RISKSCRIBE_PYTHON on the server." : "The pipeline process could not start."));
    });
    child.on("close", (code) => {
      clearTimeout(timer);
      if (stopped) return;
      try {
        const result: unknown = JSON.parse(Buffer.concat(stdout).toString("utf8"));
        if (code !== 0 && isRecord(result) && result.status === "completed") {
          reject(new Error("The pipeline exited unsuccessfully; its SVG cannot be published."));
          return;
        }
        resolve(result);
      } catch {
        reject(new Error("The pipeline did not return a valid result. Check the server configuration and run diagnostics."));
      }
    });
    child.stdin.end(JSON.stringify(input));
  });
}

async function artifactFile(root: string, relative: string): Promise<string> {
  if (!relative || path.isAbsolute(relative) || relative.split("/").some((part) => !part || part === "." || part === "..") || /[\\:?#\x00-\x1f]/.test(relative)) {
    throw new Error("The pipeline returned an unsafe artifact path.");
  }
  const file = await realpath(/* turbopackIgnore: true */ path.join(root, relative));
  if (!file.startsWith(root + path.sep) || !(await stat(/* turbopackIgnore: true */ file)).isFile()) {
    throw new Error("The pipeline returned an artifact outside this run.");
  }
  return file;
}

function artifactUrl(basePath: string, runId: string, relative: string): string {
  return `${basePath}/api/renders/arxiv/${runId}/${relative.split("/").map(encodeURIComponent).join("/")}`;
}

export async function publishResult(raw: unknown, outputDir: string, runId: string, basePath = ""): Promise<VerifiedRun> {
  if (!isRecord(raw) || !RUN_STATUSES.includes(raw.status as VerifiedRun["status"]) || typeof raw.message !== "string") {
    throw new Error("The pipeline returned an invalid status response.");
  }
  if (raw.artifacts !== undefined && !isRecord(raw.artifacts)) throw new Error("Invalid artifact manifest.");
  const artifacts: Record<string, string> = {};
  const urls: Record<string, string> = {};
  const root = await realpath(/* turbopackIgnore: true */ outputDir);
  for (const [name, relative] of Object.entries(raw.artifacts ?? {})) {
    if (typeof relative !== "string") throw new Error("The pipeline returned an unsafe artifact path.");
    await artifactFile(root, relative);
    artifacts[name] = relative;
    urls[name] = artifactUrl(basePath, runId, relative);
  }
  if (raw.status === "completed" && (!artifacts.svg?.endsWith(".svg") || !artifacts.manifest || !artifacts.handoff)) {
    throw new Error("The completed run is missing its SVG, manifest, or handoff. No result was published.");
  }
  return {
    status: raw.status as VerifiedRun["status"],
    message: raw.message,
    run_id: runId,
    artifacts,
    artifact_urls: urls,
    ...(isRecord(raw.summary) ? { summary: raw.summary } : {}),
    ...(raw.checks === undefined ? {} : { checks: raw.checks }),
    ...(typeof raw.error_code === "string" ? { error_code: raw.error_code } : {}),
  };
}

export async function handleRun(request: Request, options: { frontendRoot?: string; runner?: Runner } = {}): Promise<Response> {
  let input: RequirementInput;
  try {
    input = validateInput(await readJson(request));
  } catch (error) {
    return response(failure(error instanceof Error ? error.message : "Invalid input.", "validation_failed"), 400);
  }
  const frontendRoot = options.frontendRoot ?? process.cwd();
  const runId = `run-${randomUUID()}`;
  const outputDir = path.join(frontendRoot, "public/renders/arxiv", runId);
  try {
    await mkdir(outputDir, { recursive: true });
    const raw = await (options.runner ?? executeRunner)({
      input, outputDir, projectRoot: path.resolve(/* turbopackIgnore: true */ frontendRoot, ".."), signal: request.signal,
    });
    return response(await publishResult(raw, outputDir, runId, process.env.NEXT_PUBLIC_BASE_PATH ?? ""));
  } catch (error) {
    const message = error instanceof Error ? error.message : "The run failed unexpectedly.";
    return response({ ...failure(message), run_id: runId }, 500);
  }
}

export type DecorationRunner = (options: { outputDir: string; projectRoot: string; model: DecorationModel }) => Promise<unknown>;

async function isFile(candidate: string): Promise<boolean> {
  try {
    return (await stat(/* turbopackIgnore: true */ candidate)).isFile();
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
    return false;
  }
}

async function localEnvFile(projectRoot: string): Promise<string | undefined> {
  if (process.env.RISKSCRIBE_DECORATION_ENV_FILE) {
    return path.resolve(projectRoot, process.env.RISKSCRIBE_DECORATION_ENV_FILE);
  }
  for (const candidate of [path.join(projectRoot, ".env"), path.resolve(projectRoot, "../.env")]) {
    if (await isFile(candidate)) return candidate;
  }
}

const executeDecoration: DecorationRunner = async ({ outputDir, projectRoot, model }) => {
  const env = process.env;
  const bundled = path.join(projectRoot, "decoration");
  const legacy = path.resolve(projectRoot, "../RiskScribe_Decoration");
  let packageRoot = path.resolve(projectRoot, env.RISKSCRIBE_DECORATION_PACKAGE || "decoration");
  if (!env.RISKSCRIBE_DECORATION_PACKAGE && !(await isFile(path.join(packageRoot, "run.py")))) packageRoot = legacy;
  let python = env.RISKSCRIBE_DECORATION_PYTHON
    ? path.resolve(projectRoot, env.RISKSCRIBE_DECORATION_PYTHON) : path.join(packageRoot, VENV_PYTHON);
  if (!env.RISKSCRIBE_DECORATION_PYTHON && packageRoot === bundled && !(await isFile(python))) {
    const legacyPython = path.join(legacy, VENV_PYTHON);
    if (await isFile(legacyPython)) python = legacyPython;
  }
  const args = ["-B", path.join(projectRoot, "backend/decorate_infographic.py"), outputDir, "--allow-api-calls",
    "--model", model, "--decoration-package", packageRoot];
  const envFile = await localEnvFile(projectRoot);
  if (envFile) args.push("--env-file", envFile);
  return new Promise((resolve, reject) => {
    // Let the controller finish recording a dispatched job if the browser disconnects.
    const child = spawn(python, args, {
      cwd: projectRoot, env: { ...env, PYTHONUNBUFFERED: "1", PYTHONUTF8: "1" }, stdio: ["ignore", "pipe", "inherit"],
    });
    const chunks: Buffer[] = [];
    let size = 0;
    child.stdout.on("data", (chunk: Buffer) => {
      size += chunk.length;
      if (size <= MAX_OUTPUT_BYTES) chunks.push(chunk);
    });
    child.on("error", reject);
    child.on("close", (code) => {
      try {
        if (size > MAX_OUTPUT_BYTES) throw new Error("The decoration worker returned too much output.");
        const result: unknown = JSON.parse(Buffer.concat(chunks).toString("utf8"));
        if (code !== 0 && (!isRecord(result) || result.status !== "failed")) throw new Error("The decoration process stopped.");
        resolve(result);
      } catch (error) { reject(error); }
    });
  });
};

async function readHandoff(root: string) {
  const serialized = await readFile(/* turbopackIgnore: true */ await artifactFile(root, "result.json"));
  const result: unknown = JSON.parse(serialized.toString("utf8"));
  if (!isRecord(result) || result.status !== "completed" || !isRecord(result.artifacts) ||
      !isRecord(result.verification) || result.verification.passed !== true) {
    throw new Error("This run does not have a verified SVG.");
  }
  const required = ["svg", "resolved_manifest", "layout", "verification", "decoration_handoff", "reproduction"];
  if (result.artifacts.png !== undefined) required.push("png");
  const files = new Map<string, string>();
  for (const key of required) {
    const relative = result.artifacts[key];
    if (typeof relative !== "string" || relative === "result.json" || files.has(relative)) {
      throw new Error("This run does not have a complete, independent handoff.");
    }
    files.set(relative, await artifactFile(root, relative));
  }
  return { files, serialized, sourceSvg: files.get(result.artifacts.svg as string)! };
}

async function stageHandoff(handoff: Awaited<ReturnType<typeof readHandoff>>, outputDir: string) {
  await mkdir(/* turbopackIgnore: true */ outputDir);
  for (const [relative, file] of handoff.files) {
    const target = path.join(outputDir, relative);
    await mkdir(/* turbopackIgnore: true */ path.dirname(target), { recursive: true });
    await copyFile(/* turbopackIgnore: true */ file, /* turbopackIgnore: true */ target);
  }
  await writeFile(/* turbopackIgnore: true */ path.join(outputDir, "result.json"), handoff.serialized);
}

async function publishDecoration(raw: unknown, model: DecorationModel, outputDir: string, originalSvg: string,
  publicDir: string, runId: string, basePath: string): Promise<DecorationResult> {
  if (!isRecord(raw) || (raw.status !== "completed" && raw.status !== "completed_with_warnings") ||
      raw.model !== model || typeof raw.output_dir !== "string" || !path.isAbsolute(raw.output_dir) ||
      !isRecord(raw.artifacts) || !isRecord(raw.artifact_sha256) || !isRecord(raw.diagnostics) ||
      !isRecord(raw.diagnostics.canonical) || raw.diagnostics.canonical.passed !== true) {
    throw new Error("The decoration worker did not return a verified composite.");
  }
  const attempt = await realpath(/* turbopackIgnore: true */ raw.output_dir);
  const attemptId = path.basename(attempt);
  if (path.dirname(attempt) !== path.join(outputDir, "decoration") || !new RegExp(`^${model}-[a-f0-9]{12}$`).test(attemptId)) {
    throw new Error("The decoration receipt is bound to a different run.");
  }
  const source = await readFile(/* turbopackIgnore: true */ originalSvg);
  if (createHash("sha256").update(source).digest("hex") !== raw.source_file_sha256) {
    throw new Error("The decoration receipt is bound to a different source SVG.");
  }
  const files = { svg: "final_infographic.svg", png: "final_infographic.png", artwork: "artwork.png" } as const;
  const verified: { key: keyof typeof files; file: string; bytes: Buffer }[] = [];
  for (const key of Object.keys(files) as (keyof typeof files)[]) {
    if (key === "artwork" && raw.artifacts[key] === undefined) continue;
    const relative = `composite/${files[key]}`;
    if (raw.artifacts[key] !== relative) throw new Error("The decoration artifact does not match its receipt.");
    const file = await artifactFile(attempt, relative);
    const bytes = await readFile(/* turbopackIgnore: true */ file);
    if (createHash("sha256").update(bytes).digest("hex") !== raw.artifact_sha256[key]) {
      throw new Error("The decoration export changed after verification.");
    }
    verified.push({ key, file: files[key], bytes });
  }

  const parent = path.join(publicDir, "decoration");
  await mkdir(/* turbopackIgnore: true */ parent, { recursive: true });
  if (await realpath(/* turbopackIgnore: true */ parent) !== parent) throw new Error("Invalid decoration output directory.");
  const target = path.join(parent, attemptId);
  await mkdir(/* turbopackIgnore: true */ target);
  const artifact_urls: Record<string, string> = {};
  for (const artifact of verified) {
    await writeFile(/* turbopackIgnore: true */ path.join(target, artifact.file), artifact.bytes);
    artifact_urls[artifact.key] = artifactUrl(basePath, runId, `decoration/${attemptId}/${artifact.file}`);
  }
  const route = raw.route === "immersive_in_place" || raw.route === "expanded_editorial_spread" ? raw.route : undefined;
  const fallback = raw.execution_outcome === "placement_fallback" || raw.execution_outcome === "execution_fallback";
  const message = fallback ? "The export used a fallback layout or background."
    : raw.status === "completed_with_warnings" ? "The export has diagnostics to review." : undefined;
  return { status: raw.status, model, route, message, artifact_urls };
}

export async function handleDecoration(request: Request,
  options: { frontendRoot?: string; runner?: DecorationRunner } = {}): Promise<Response> {
  let input: unknown;
  try { input = await readJson(request); } catch { /* Report the invalid request below. */ }
  if (!isRecord(input) || Object.keys(input).length !== 2 || typeof input.run_id !== "string" ||
      !/^run-[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(input.run_id) ||
      !DECORATION_MODELS.includes(input.model as DecorationModel)) {
    return response({ status: "failed", message: "Choose a verified run and a decoration model.", artifact_urls: {} }, 400);
  }
  const runId = input.run_id;
  const model = input.model as DecorationModel;
  const fail = (message: string, status: number) => response({ status: "failed", model, message, artifact_urls: {} }, status);
  const frontendRoot = options.frontendRoot ?? process.cwd();
  const projectRoot = path.resolve(/* turbopackIgnore: true */ frontendRoot, "..");
  let publicDir: string;
  let handoff: Awaited<ReturnType<typeof readHandoff>>;
  try {
    const publicRoot = await realpath(/* turbopackIgnore: true */ path.join(frontendRoot, "public/renders/arxiv"));
    publicDir = path.join(publicRoot, runId);
    if (await realpath(/* turbopackIgnore: true */ publicDir) !== publicDir) throw new Error("Invalid run path.");
    handoff = await readHandoff(publicDir);
  } catch {
    return fail("Generate a verified SVG before decorating.", 404);
  }

  const privateRoot = path.join(projectRoot, "outputs/web-decoration", runId);
  const lockPath = path.join(privateRoot, ".decoration.lock");
  let lock;
  try {
    await mkdir(/* turbopackIgnore: true */ privateRoot, { recursive: true });
    lock = await open(/* turbopackIgnore: true */ lockPath, "wx");
  } catch (error) {
    return (error as NodeJS.ErrnoException).code === "EEXIST"
      ? fail("Decoration is already running for this infographic.", 409)
      : fail("Decoration could not start. Your verified SVG is still available.", 500);
  }
  try {
    const outputDir = path.join(await realpath(/* turbopackIgnore: true */ privateRoot), randomUUID());
    await stageHandoff(handoff, outputDir);
    const raw = await (options.runner ?? executeDecoration)({ outputDir, projectRoot, model });
    return response(await publishDecoration(raw, model, outputDir, handoff.sourceSvg, publicDir, runId, process.env.NEXT_PUBLIC_BASE_PATH ?? ""));
  } catch {
    return fail("Decoration could not finish. Your verified SVG is still available.", 500);
  } finally {
    await lock.close();
    await unlink(/* turbopackIgnore: true */ lockPath);
  }
}
