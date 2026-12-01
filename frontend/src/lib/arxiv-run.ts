import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { access, mkdir, realpath, stat } from "node:fs/promises";
import path from "node:path";
import { constants } from "node:fs";
import { RUN_STATUSES, isRecord, parseSourceTables } from "./arxiv-types.ts";
import type { RequirementInput, VerifiedRun } from "./arxiv-types.ts";

const MAX_BODY_BYTES = 2 * 1024 * 1024;
const MAX_OUTPUT_BYTES = 8 * 1024 * 1024;
const TIMEOUT_MS = 20 * 60 * 1000;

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

function response(body: VerifiedRun, status = 200): Response {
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

async function readInput(request: Request): Promise<RequirementInput> {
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
  let value: unknown;
  try {
    value = JSON.parse(Buffer.concat(chunks).toString("utf8"));
  } catch {
    throw new Error("The request body is not valid JSON.");
  }
  return validateInput(value);
}

async function findPython(projectRoot: string): Promise<string> {
  if (process.env.RISKSCRIBE_PYTHON) return process.env.RISKSCRIBE_PYTHON;
  for (const candidate of [".venv/bin/python", "riskscribe_supplement/.venv/bin/python"]) {
    const executable = path.join(projectRoot, candidate);
    try {
      await access(/* turbopackIgnore: true */ executable, constants.X_OK);
      return executable;
    } catch { /* Try the next local environment. */ }
  }
  return "python3";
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

export async function publishResult(raw: unknown, outputDir: string, runId: string, basePath = ""): Promise<VerifiedRun> {
  if (!isRecord(raw) || !RUN_STATUSES.includes(raw.status as VerifiedRun["status"]) || typeof raw.message !== "string") {
    throw new Error("The pipeline returned an invalid status response.");
  }
  if (raw.artifacts !== undefined && !isRecord(raw.artifacts)) throw new Error("Invalid artifact manifest.");
  const artifacts: Record<string, string> = {};
  const urls: Record<string, string> = {};
  const root = await realpath(/* turbopackIgnore: true */ outputDir);
  for (const [name, relative] of Object.entries(raw.artifacts ?? {})) {
    if (typeof relative !== "string" || !relative || path.isAbsolute(relative) ||
        relative.split("/").some((part) => !part || part === "." || part === "..") || /[\\?#\x00-\x1f]/.test(relative)) {
      throw new Error("The pipeline returned an unsafe artifact path.");
    }
    const file = await realpath(/* turbopackIgnore: true */ path.join(root, relative));
    if (!file.startsWith(root + path.sep) || !(await stat(/* turbopackIgnore: true */ file)).isFile()) {
      throw new Error("The pipeline returned an artifact outside this run.");
    }
    artifacts[name] = relative;
    urls[name] = `${basePath}/api/renders/arxiv/${runId}/${relative.split("/").map(encodeURIComponent).join("/")}`;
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
    input = await readInput(request);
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
