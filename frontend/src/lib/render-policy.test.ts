import assert from "node:assert/strict";
import { test } from "node:test";
import {
  findMatchingPreGeneratedRender,
  resolveRenderStrategy,
  type PreGeneratedRender,
} from "./render-policy.ts";

test("presentation mode only serves an exact pre-generated result", () => {
  assert.equal(resolveRenderStrategy(false, true), "pre_generated");
  assert.equal(resolveRenderStrategy(false, false), "blocked");
});

test("live mode always bypasses the pre-generated result", () => {
  assert.equal(resolveRenderStrategy(true, true), "live");
  assert.equal(resolveRenderStrategy(true, false), "live");
});

test("pre-generated lookup requires the request and all selections to match", () => {
  const render: PreGeneratedRender = {
    url: "/cached.svg",
    chart: "Line Graph",
    framework: "1",
    variant: "1-1",
  };
  const renders = { "Known request": render };
  const selection = {
    selectedChartSubtypeId: "Line Graph",
    selectedFrameworkId: "1",
    selectedVariantId: "1-1",
  };

  assert.equal(findMatchingPreGeneratedRender(" Known request ", selection, renders), render);
  assert.equal(
    findMatchingPreGeneratedRender(
      "Known request",
      { ...selection, selectedVariantId: "1-0" },
      renders,
    ),
    undefined,
  );
});
