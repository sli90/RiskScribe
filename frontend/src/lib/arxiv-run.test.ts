import assert from "node:assert/strict";
import { mkdtemp, mkdir, rm, symlink, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { after, test } from "node:test";
import { handleRun, publishResult } from "./arxiv-run.ts";
import type { RunnerOptions } from "./arxiv-run.ts";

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
  await mkdir(outputDir);
  await writeFile(path.join(root, "outside.json"), "{}");
  await symlink(path.join(root, "outside.json"), path.join(outputDir, "linked.json"));
  for (const relative of ["../outside.json", path.join(root, "outside.json"), "a/../../outside.json", "linked.json", "missing.json", "report.json?x=1", "..\\outside.json"]) {
    await assert.rejects(publishResult({ status: "needs_data", message: "Needs data", artifacts: { ledger: relative } }, outputDir, "run-test"));
  }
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
