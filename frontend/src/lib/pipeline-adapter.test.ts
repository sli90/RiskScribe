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
  assert.equal(result.dataAvailability.status, "available");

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
  assert.equal(
    result.storyRoles.find((r) => r.id === "source")?.content,
    "Sources: RiskScribe data snapshot",
  );
  assert.ok(result.dataLayers.every((layer) => layer.source === "RiskScribe data snapshot"));

  assert.equal(result.scaffold.regions.length, 5);
  assert.ok(result.scaffold.regions.every((r) => r.bound));
  assert.equal(result.scaffold.coverageOk, true);
});

test("toPipelineResult safely maps an early data-missing stop", () => {
  const missing = JSON.parse(JSON.stringify(raw));
  missing.status = "data_missing";
  missing.data_availability = {
    status: "missing",
    message: "Required rainfall records are not available.",
    missing_targets: [
      {
        id: "rainfall_monthly",
        label: "Monthly rainfall",
        reason: "The requested year is outside database coverage.",
      },
    ],
  };
  missing.phase2.retrieval_plan = [
    {
      target_id: "rainfall_monthly",
      label: "Monthly rainfall",
      retrieval_kind: "historical_observation",
      priority: 1,
    },
  ];
  missing.phase2.data_retrieval.targets = {
    rainfall_monthly: {
      status: "not_available",
      records: [],
      source: { display_name: "Monthly rainfall" },
    },
  };
  delete missing.step2;
  delete missing.step3;
  delete missing.step4;
  delete missing.step45;
  delete missing.step5;

  const result = toPipelineResult(missing);

  assert.equal(result.status, "data_missing");
  assert.equal(result.dataAvailability.status, "missing");
  assert.deepEqual(result.dataAvailability.missingTargets, [
    {
      id: "rainfall_monthly",
      label: "Monthly rainfall",
      reason: "The requested year is outside database coverage.",
    },
  ]);
  assert.equal(result.dataLayers[0].status, "missing");
  assert.deepEqual(result.storyRoles, []);
  assert.deepEqual(result.frameworks, []);
  assert.deepEqual(result.variants, []);
  assert.deepEqual(result.scaffold.regions, []);
  assert.equal(result.scaffold.coverageOk, false);
});

test("toPipelineResult does not label a connection error as absent data", () => {
  const transient = JSON.parse(JSON.stringify(raw));
  transient.phase2.retrieval_plan = [
    {
      target_id: "rainfall_monthly",
      label: "Monthly rainfall",
      retrieval_kind: "historical_observation",
      priority: 1,
    },
  ];
  transient.phase2.data_retrieval.targets = {
    rainfall_monthly: { status: "connection_error", records: [] },
  };

  const result = toPipelineResult(transient);

  assert.equal(result.dataAvailability.status, "available");
  assert.equal(result.dataLayers[0].status, "partial");
});

test("toPipelineResult keeps a missing row when retrieval omitted the planned target", () => {
  const missing = JSON.parse(JSON.stringify(raw));
  const targetId = missing.phase2.retrieval_plan[0].target_id;
  missing.status = "data_missing";
  missing.data_availability = {
    status: "missing",
    message: "A required target was not returned.",
    missing_targets: [
      {
        id: targetId,
        label: "Land Cover Distribution",
        reason: "No retrieval result was returned for this required data.",
      },
    ],
  };
  missing.phase2.data_retrieval.targets = {};
  delete missing.step2;
  delete missing.step3;
  delete missing.step4;
  delete missing.step45;
  delete missing.step5;

  const result = toPipelineResult(missing);

  assert.equal(result.dataLayers.length, 1);
  assert.equal(result.dataLayers[0].name, "Land Cover Distribution");
  assert.equal(result.dataLayers[0].status, "missing");
  assert.equal(result.dataLayers[0].records, 0);
});

test("toPipelineResult treats a verified zero-event result as available", () => {
  const zeroEvents = JSON.parse(JSON.stringify(raw));
  zeroEvents.phase2.retrieval_plan = [
    {
      target_id: "flood_history",
      label: "Flood History",
      retrieval_kind: "historical_event_record",
      priority: 1,
    },
  ];
  zeroEvents.phase2.data_retrieval.targets = {
    flood_history: { status: "ok", records: [] },
  };

  const result = toPipelineResult(zeroEvents);

  assert.equal(result.dataAvailability.status, "available");
  assert.equal(result.dataLayers[0].status, "verified");
  assert.equal(result.dataLayers[0].records, 0);
});

test("toPipelineResult preserves every bound context and action item", () => {
  const enriched = JSON.parse(JSON.stringify(raw));
  const roles = enriched.step2.story_spec.roles;
  const context = roles.find((role: { role: string }) => role.role === "context");
  context.status = "bound";
  context.blocks = [
    { block_type: "annotation", content: "Multi-year trend." },
    { block_type: "annotation", content: "Wet and dry month comparison." },
  ];
  const action = roles.find((role: { role: string }) => role.role === "action");
  action.status = "bound";
  action.blocks = [
    {
      block_type: "checklist",
      items: ["Flood action.", "Drought action.", "Follow local alerts."],
    },
  ];
  const evidence = roles.find((role: { role: string }) => role.role === "evidence");
  evidence.blocks[0].content =
    "Line Graph based on 12 retrieved records covering Jan 2024 to Dec 2024.";

  const result = toPipelineResult(enriched);
  assert.deepEqual(
    result.storyRoles.find((role) => role.id === "context")?.contentItems,
    ["Multi-year trend.", "Wet and dry month comparison."],
  );
  assert.deepEqual(
    result.storyRoles.find((role) => role.id === "action")?.contentItems,
    ["Flood action.", "Drought action.", "Follow local alerts."],
  );
  assert.equal(
    result.storyRoles.find((role) => role.id === "hook_situation")?.contentItems?.length,
    1,
  );
  assert.equal(
    result.storyRoles.find((role) => role.id === "evidence")?.content,
    "Line Graph based on 12 retrieved records covering Jan 2024 to Dec 2024.",
  );
});
