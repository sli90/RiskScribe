import { toPipelineResult } from "./pipeline-adapter";
import type { EntityFields, PipelineResult, WizardOverrides } from "./types";

export async function runPipeline(
  request: string,
  overrides: WizardOverrides = {},
): Promise<PipelineResult> {
  const res = await fetch("/api/run", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ request, ...overrides }),
  });
  const json = await res.json();
  if (!res.ok) throw new Error(json.error ?? "pipeline failed");
  return toPipelineResult(json);
}

// The runner does entity parsing + the full pipeline in one ~1s call, so parsing just runs it once.
export async function parseRequest(request: string): Promise<EntityFields> {
  return (await runPipeline(request)).entities;
}
