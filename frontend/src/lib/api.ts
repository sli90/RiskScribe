import { toPipelineResult } from "./pipeline-adapter";
import type { EntityFields, PipelineResult, WizardOverrides } from "./types";
import { withBase } from "./utils";

export async function runPipeline(
  request: string,
  overrides: WizardOverrides = {},
): Promise<PipelineResult> {
  const res = await fetch(withBase("/api/run"), {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ request, ...overrides }),
  });
  const json = await res.json();
  if (!res.ok) throw new Error(json.error ?? "pipeline failed");
  return toPipelineResult(json);
}

// Full pipeline + Phase 4 render (OpenAI decoration, ~2-4 min). Returns the SVG url
// and, when RISKSCRIBE_DECORATE=1 on the server, the decorated PNG url.
export async function renderInfographic(
  request: string,
  overrides: WizardOverrides = {},
  renderId?: string,
): Promise<{ url: string; decoratedUrl?: string }> {
  const res = await fetch(withBase("/api/run"), {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ request, ...overrides, render: true, render_id: renderId }),
  });
  const json = await res.json();
  if (!res.ok) throw new Error(json.error ?? "render failed");
  if (!json.render?.url) throw new Error("render did not produce an infographic");
  return { url: json.render.url, decoratedUrl: json.render.decorated_url };
}

// The runner does entity parsing + the full pipeline in one ~1s call, so parsing just runs it once.
export async function parseRequest(request: string): Promise<EntityFields> {
  return (await runPipeline(request)).entities;
}
