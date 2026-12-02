import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdtemp, mkdir, readFile, readdir, rm, symlink, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { after, test } from "node:test";
import { handleDecoration, handleRun, publishResult } from "./arxiv-run.ts";
import type { DecorationRunner, RunnerOptions } from "./arxiv-run.ts";

const roots: string[] = [];
async function workspace() {
  const root = await mkdtemp(path.join(os.tmpdir(), "riskscribe-route-"));
  roots.push(root);
  return root;
}
after(async () => { await Promise.all(roots.map((root) => rm(root, { recursive: true, force: true }))); });

function request(body: unknown) {
  return new Request("http://localhost/api/run", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
}

async function completed({ outputDir }: RunnerOptions) {
  const artifacts = { svg: "infographic.svg", manifest: "manifest.json", handoff: "handoff.json", ledger: "ledger.json" };
  await Promise.all(Object.values(artifacts).map((file) => writeFile(path.join(outputDir, file), file.endsWith(".svg") ? '<svg xmlns="http://www.w3.org/2000/svg" />' : "{}")));
  return { status: "completed", message: "Verified", artifacts, summary: { verified: true } };
}

test("POST forwards requirement and source tables, with fixed orientation and fresh artifacts for each run", async () => {
  const frontendRoot = await workspace();
  const calls: RunnerOptions[] = [];
  const runner = async (options: RunnerOptions) => { calls.push(options); return completed(options); };
  const tables = [{ id: "annual", rows: [{ year: 2024, value: 12 }] }];
  const first = await handleRun(request({ request: "  Compare annual observations.  ", orientation: "landscape", tables }), { frontendRoot, runner });
  const second = await handleRun(request({ request: "Another brief" }), { frontendRoot, runner });
  assert.equal(first.status, 200);
  assert.equal(first.headers.get("cache-control"), "no-store");
  const result = await first.json();
  assert.equal(result.status, "completed");
  assert.match(result.artifact_urls.svg, /\/api\/renders\/arxiv\/run-[\da-f-]+\/infographic\.svg$/);
  assert.equal(result.artifacts.svg, "infographic.svg");
  assert.deepEqual(calls[0].input, { request: "Compare annual observations.", orientation: "landscape", tables });
  assert.equal(calls[1].input.orientation, "portrait");
  assert.notEqual(calls[0].outputDir, calls[1].outputDir);
  assert.notEqual(result.run_id, (await second.json()).run_id);
  assert.equal(calls[0].projectRoot, path.resolve(frontendRoot, ".."));
});

test("POST rejects malformed, oversized, and legacy manual-selection input before invoking the pipeline", async () => {
  let calls = 0;
  const runner = async () => { calls++; return {}; };
  const invalid = [null, {}, { request: " " }, { request: "x", orientation: "square" }, { request: "x", selected_chart_subtype: "bar" }, { request: "x", render_id: "old-run" }, { request: "x", tables: [] }, { request: "x", tables: [1] }];
  for (const body of invalid) {
    const result = await handleRun(request(body), { runner });
    assert.equal(result.status, 400);
    assert.equal((await result.json()).status, "validation_failed");
  }
  const malformed = new Request("http://localhost/api/run", { method: "POST", headers: { "content-type": "application/json" }, body: "{" });
  assert.equal((await handleRun(malformed, { runner })).status, 400);
  assert.equal((await handleRun(request({ request: "x", tables: [{ text: "x".repeat(2 * 1024 * 1024) }] }), { runner })).status, 400);
  assert.equal(calls, 0);
});

test("pipeline failure states are preserved and never substituted with a demo or cached SVG", async () => {
  const frontendRoot = await workspace();
  for (const status of ["needs_data", "validation_failed", "unsupported_chart", "no_feasible_layout", "configuration_error", "error"]) {
    const result = await handleRun(request({ request: "Build a brief" }), { frontendRoot, runner: async () => ({ status, message: `Stopped: ${status}`, artifacts: {} }) });
    const body = await result.json();
    assert.equal(body.status, status);
    assert.equal(body.message, `Stopped: ${status}`);
    assert.deepEqual(body.artifact_urls, {});
  }
});

test("a completed response without required artifacts fails closed", async () => {
  const frontendRoot = await workspace();
  const result = await handleRun(request({ request: "Build a brief" }), { frontendRoot, runner: async () => ({ status: "completed", message: "Done", artifacts: {} }) });
  assert.equal(result.status, 500);
  const body = await result.json();
  assert.equal(body.status, "error");
  assert.deepEqual(body.artifact_urls, {});
});

test("artifact publication rejects path traversal, missing files, and symlink escape", async () => {
  const root = await workspace();
  const outputDir = path.join(root, "run");
  const outside = path.join(root, "outside");
  await Promise.all([mkdir(outputDir), mkdir(outside)]);
  await writeFile(path.join(outside, "outside.json"), "{}");
  await symlink(outside, path.join(outputDir, "linked"), process.platform === "win32" ? "junction" : "dir");
  for (const relative of ["../outside/outside.json", path.join(outside, "outside.json"), "a/../../outside.json", "linked/outside.json", "missing.json", "report.json?x=1", "..\\outside.json"]) {
    await assert.rejects(publishResult({ status: "needs_data", message: "Needs data", artifacts: { ledger: relative } }, outputDir, "run-test"));
  }
});

const verifiedRunId = "run-a0b1c2d3-ab12-4abc-8def-0123456789ab";
const sha = (bytes: Buffer | string) => createHash("sha256").update(bytes).digest("hex");

async function verifiedWorkspace() {
  const frontendRoot = path.join(await workspace(), "frontend");
  const publicRun = path.join(frontendRoot, "public/renders/arxiv", verifiedRunId);
  await mkdir(publicRun, { recursive: true });
  const artifacts = {
    svg: "infographic.svg", resolved_manifest: "resolved_manifest.json", layout: "layout.json",
    verification: "verification.json", decoration_handoff: "decoration_handoff.json", reproduction: "reproduction.json",
    manifest: "manifest.json",
  };
  for (const file of Object.values(artifacts)) await writeFile(path.join(publicRun, file), file);
  await writeFile(path.join(publicRun, "result.json"), JSON.stringify({ status: "completed", verification: { passed: true }, artifacts }));
  return { frontendRoot, publicRun };
}

const completedDecoration: DecorationRunner = async ({ outputDir, model }) => {
  const attempt = path.join(outputDir, "decoration", `${model}-1234567890ab`);
  await mkdir(path.join(attempt, "composite"), { recursive: true });
  const exports = { svg: "composite/final_infographic.svg", png: "composite/final_infographic.png", artwork: "composite/artwork.png" };
  for (const [key, file] of Object.entries(exports)) await writeFile(path.join(attempt, file), key);
  await writeFile(path.join(attempt, "result.json"), '{"worker_output_dir":"private"}');
  return {
    status: "completed_with_warnings", model, route: "expanded_editorial_spread", execution_outcome: "placement_fallback",
    diagnostics: { canonical: { passed: true } }, artifact_sha256: Object.fromEntries(Object.keys(exports).map((key) => [key, sha(key)])),
    artifacts: exports, output_dir: attempt, source_file_sha256: sha(await readFile(path.join(outputDir, "infographic.svg"))),
    worker_output_dir: "private",
  };
};

test("decoration uses a private byte-for-byte handoff of an existing verified browser run", async () => {
  const { frontendRoot, publicRun } = await verifiedWorkspace();
  const response = await handleDecoration(request({ run_id: verifiedRunId, model: "gpt" }), { frontendRoot, runner: async (options) => {
    assert.match(options.outputDir, /outputs[\\/]web-decoration[\\/]/);
    assert.deepEqual((await readdir(options.outputDir)).sort(), ["decoration_handoff.json", "infographic.svg", "layout.json", "reproduction.json", "resolved_manifest.json", "result.json", "verification.json"]);
    for (const file of await readdir(options.outputDir)) {
      assert.deepEqual(await readFile(path.join(options.outputDir, file)), await readFile(path.join(publicRun, file)));
    }
    return completedDecoration(options);
  } });
  assert.equal(response.status, 200);
  const body = await response.json();
  assert.deepEqual(Object.keys(body).sort(), ["artifact_urls", "message", "model", "route", "status"]);
  assert.equal(body.status, "completed_with_warnings");
  assert.equal(body.route, "expanded_editorial_spread");
  assert.match(body.message, /fallback/);
  assert.match(body.artifact_urls.png, /\/decoration\/gpt-1234567890ab\/final_infographic\.png$/);
  assert.equal(await readFile(path.join(publicRun, "decoration/gpt-1234567890ab/final_infographic.png"), "utf8"), "png");
  await assert.rejects(readFile(path.join(publicRun, "decoration/gpt-1234567890ab/result.json")), { code: "ENOENT" });
});

test("decoration refuses a changed export and retains the verified original", async () => {
  const { frontendRoot, publicRun } = await verifiedWorkspace();
  const response = await handleDecoration(request({ run_id: verifiedRunId, model: "gpt" }), { frontendRoot, runner: async (options) => {
    const result = await completedDecoration(options) as { output_dir: string };
    await writeFile(path.join(result.output_dir, "composite/final_infographic.png"), "tampered");
    return result;
  } });
  assert.equal(response.status, 500);
  assert.deepEqual((await response.json()).artifact_urls, {});
  assert.equal(await readFile(path.join(publicRun, "infographic.svg"), "utf8"), "infographic.svg");
  await assert.rejects(readdir(path.join(publicRun, "decoration")), { code: "ENOENT" });
});

test("decoration blocks invalid run ids and duplicate in-flight dispatches", async () => {
  const { frontendRoot } = await verifiedWorkspace();
  let calls = 0;
  let started!: () => void;
  let release!: () => void;
  const running = new Promise<void>((resolve) => { started = resolve; });
  const pending = new Promise<void>((resolve) => { release = resolve; });
  const runner: DecorationRunner = async () => { calls++; started(); await pending; return { status: "failed" }; };
  for (const body of [{ run_id: "../outside", model: "gpt" }, { run_id: verifiedRunId, model: "other" }, { run_id: verifiedRunId, model: "gpt", env_file: "private" }]) {
    assert.equal((await handleDecoration(request(body), { frontendRoot, runner })).status, 400);
  }
  const input = { run_id: verifiedRunId, model: "gpt" };
  const first = handleDecoration(request(input), { frontendRoot, runner });
  await running;
  assert.equal((await handleDecoration(request(input), { frontendRoot, runner })).status, 409);
  release();
  assert.equal((await first).status, 500);
  assert.equal(calls, 1);
  await assert.rejects(readFile(path.resolve(frontendRoot, "../outputs/web-decoration", verifiedRunId, ".decoration.lock")), { code: "ENOENT" });
});

test("only the current run diagnostics are published on a validation failure", async () => {
  const frontendRoot = await workspace();
  const result = await handleRun(request({ request: "Build a brief" }), { frontendRoot, runner: async ({ outputDir }) => {
    await writeFile(path.join(outputDir, "ledger.json"), '{"status":"validation_failed"}');
    return { status: "validation_failed", message: "Source citation is missing", artifacts: { ledger: "ledger.json" }, error_code: "citation_missing" };
  } });
  const body = await result.json();
  assert.equal(body.status, "validation_failed");
  assert.equal(body.error_code, "citation_missing");
  assert.deepEqual(Object.keys(body.artifact_urls), ["ledger"]);
});
