import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { DEMO_RENDERS } from "./demo-renders.ts";

const DALLAS_SVI_REQUEST =
  "Summarize the CDC 2022 Social Vulnerability Index (SVI) indicators for Dallas County, Alabama, focusing on the Socioeconomic Status, Household Characteristics, and Housing Type & Transportation themes. Highlight key insights relevant to local emergency planners in a clear, public-friendly manner to help residents better understand their community's social and economic landscape.";

test("Dallas SVI demo registry and cached SVG agree on the horizontal-bar result", () => {
  const cached = DEMO_RENDERS[DALLAS_SVI_REQUEST];
  assert.ok(cached);
  assert.equal(cached.chart, "Horizontal Bar");
  assert.equal(cached.framework, "1");
  assert.equal(cached.variant, "1-1");

  const assetUrl = new URL("../../public/demo-renders/svi-dallas-2022/", import.meta.url);
  const svgBytes = readFileSync(fileURLToPath(new URL("infographic.svg", assetUrl)));
  const svg = svgBytes.toString("utf8");

  assert.match(svg, /data-chart="horizontal-bar"/);
  assert.doesNotMatch(svg, /data-chart="line"/);
  assert.match(svg, />18 records(?:\s|<)/);

  const recordIndexes = [...svg.matchAll(/data-record-index="(\d+)"/g)].map(
    (match) => Number(match[1]),
  );
  assert.deepEqual(recordIndexes, Array.from({ length: 18 }, (_, index) => index));

  for (const expectedLabel of [
    "Household Characteristics",
    "Aged 17 &amp; Younger",
    "Housing Type &amp; Transportation",
    "No Vehicle",
    "Socioeconomic Status",
    "Housing Cost Burden",
  ]) {
    assert.match(svg, new RegExp(`Indicator: ${expectedLabel.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`));
  }
  assert.doesNotMatch(svg, /Racial &amp; Ethnic Minority Status/);
  assert.doesNotMatch(svg, /Minority \(all except white, non-Hispanic\)/);

});
