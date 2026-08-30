import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { test } from "node:test";
import { toPipelineResult } from "./pipeline-adapter.ts";

const dir = path.dirname(fileURLToPath(import.meta.url));
const raw = JSON.parse(readFileSync(path.join(dir, "fixtures/land-cover-run.json"), "utf8"));

test("toPipelineResult maps the land-cover reference run", () => {
  const result = toPipelineResult(raw);

  assert.equal(result.status, "scaffold_bound");

  assert.equal(result.chartSubtypes.length, 3);
  const treemap = result.chartSubtypes.find((c) => c.label === "Treemap");
  assert.ok(treemap);
  assert.equal(treemap.score, 92);
  assert.equal(treemap.rank, 1);

  assert.equal(result.frameworks[0].id, "1");
  assert.ok(Math.abs(result.frameworks[0].distance - 0.2189) < 1e-3);
  assert.equal(result.frameworks[0].members, 72);

  assert.equal(result.variants[0].label, "figure-dominant");
  assert.ok(Math.abs(result.variants[0].distance - 0.0589) < 1e-3);

  assert.equal(result.storyRoles.length, 5);
  const context = result.storyRoles.find((r) => r.id === "context");
  assert.ok(context);
  assert.equal(context.status, "not_available");

  assert.equal(result.scaffold.regions.length, 5);
  assert.ok(result.scaffold.regions.every((r) => r.bound));
  assert.equal(result.scaffold.coverageOk, true);
});
