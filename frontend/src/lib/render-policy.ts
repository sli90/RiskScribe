import type { PipelineResult } from "./types";

export type RenderStrategy = "pre_generated" | "live" | "blocked";

export interface PreGeneratedRender {
  url: string;
  chart: string;
  framework: string;
  variant: string;
  decoratedUrl?: string;
}

export function findMatchingPreGeneratedRender(
  request: string,
  result: Pick<
    PipelineResult,
    "selectedChartSubtypeId" | "selectedFrameworkId" | "selectedVariantId"
  >,
  renders: Record<string, PreGeneratedRender>,
): PreGeneratedRender | undefined {
  const render = renders[request.trim()];
  if (
    render?.chart === result.selectedChartSubtypeId &&
    render.framework === result.selectedFrameworkId &&
    render.variant === result.selectedVariantId
  ) {
    return render;
  }
  return undefined;
}

export function resolveRenderStrategy(
  liveGenerationEnabled: boolean,
  hasMatchingPreGeneratedRender: boolean,
): RenderStrategy {
  if (liveGenerationEnabled) return "live";
  return hasMatchingPreGeneratedRender ? "pre_generated" : "blocked";
}
