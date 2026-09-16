"use client";

import { create } from "zustand";
import { DEMO_RENDERS } from "@/lib/demo-renders";
import { newRenderId, recordHistory } from "@/lib/history";
import {
  findMatchingPreGeneratedRender,
  resolveRenderStrategy,
} from "@/lib/render-policy";
import * as mockApi from "@/lib/mock-api";
import {
  parseRequest as realParseRequest,
  renderInfographic as realRenderInfographic,
  runPipeline as realRunPipeline,
} from "@/lib/api";
import type {
  EntityFields,
  PipelineResult,
  PipelineStatus,
  WizardOverrides,
  WizardStepId,
} from "@/lib/types";
import { WIZARD_STEPS } from "@/lib/types";
import { withBase } from "@/lib/utils";
import type { Handoff } from "@/lib/handoff";

const USE_MOCK = process.env.NEXT_PUBLIC_USE_MOCK === "1";

type ApiImpl = {
  parseRequest: (request: string) => Promise<EntityFields>;
  // real pipeline re-parses the request itself in one call, so `entities` is accepted
  // only to match the mock's signature and is ignored on the real path.
  runPipeline: (request: string, entities: EntityFields | null, overrides?: WizardOverrides) => Promise<PipelineResult>;
};

const api: ApiImpl = USE_MOCK
  ? { parseRequest: mockApi.parseRequest, runPipeline: (r, e, o) => mockApi.runPipeline(r, e as EntityFields, o) }
  : { parseRequest: realParseRequest, runPipeline: (r, _e, o) => realRunPipeline(r, o) };

interface WizardState {
  request: string;
  entities: EntityFields | null;
  result: PipelineResult | null;
  currentStep: WizardStepId;
  maxReachedIndex: number;
  status: PipelineStatus;
  loading: boolean;
  error: string | null;
  showDebug: boolean;
  rendering: boolean;
  renderUrl: string | null;
  decoratedUrl: string | null;
  // wall-clock start of the in-flight render; lives in the store so the
  // Preview progress card survives navigating away and back mid-render
  renderStartedAt: number | null;
  activeRenderId: string | null;
  handoff: Handoff | null;
  showMapContext: boolean;
  liveGenerationEnabled: boolean;

  setRequest: (value: string) => void;
  setShowDebug: (value: boolean) => void;
  setEntities: (entities: EntityFields) => void;
  setHandoff: (h: Handoff) => void;
  setShowMapContext: (v: boolean) => void;
  setLiveGenerationEnabled: (value: boolean) => void;
  goToStep: (step: WizardStepId) => void;
  goNext: () => void;
  goBack: () => void;
  reset: () => void;

  submitRequest: () => Promise<void>;
  retrieveData: () => Promise<void>;
  selectChart: (chartId: string) => Promise<void>;
  selectFramework: (frameworkId: string) => Promise<void>;
  selectVariant: (variantId: string) => Promise<void>;
  renderInfographic: () => Promise<void>;
}

const stepIndex = (id: WizardStepId) => WIZARD_STEPS.findIndex((s) => s.id === id);

const initialState = {
  request: "",
  entities: null as EntityFields | null,
  result: null as PipelineResult | null,
  currentStep: "request" as WizardStepId,
  maxReachedIndex: 0,
  status: "idle" as PipelineStatus,
  loading: false,
  error: null as string | null,
  showDebug: false,
  rendering: false,
  renderUrl: null as string | null,
  decoratedUrl: null as string | null,
  renderStartedAt: null as number | null,
  activeRenderId: null as string | null,
  handoff: null as Handoff | null,
  showMapContext: false,
  liveGenerationEnabled: false,
};

export const useWizardStore = create<WizardState>((set, get) => ({
  ...initialState,

  // editing the prompt invalidates previously detected fields and any cached run
  setRequest: (value) =>
    set((s) =>
      value === s.request
        ? { request: value, error: null }
        : {
            request: value,
            error: null,
            entities: null,
            result: null,
            renderUrl: null,
            decoratedUrl: null,
            rendering: false,
            renderStartedAt: null,
            activeRenderId: null,
            liveGenerationEnabled: false,
            currentStep: "request",
            maxReachedIndex: 0,
            status: "idle",
            loading: false,
          },
    ),
  setShowDebug: (value) => set({ showDebug: value }),
  setEntities: (entities) => set({ entities }),
  setHandoff: (handoff) =>
    set({ handoff, showMapContext: true, request: handoff.question, entities: null, result: null, renderUrl: null, decoratedUrl: null, error: null, currentStep: "request", maxReachedIndex: 0, liveGenerationEnabled: false, loading: false, rendering: false, renderStartedAt: null, activeRenderId: null }),
  setShowMapContext: (showMapContext) => set({ showMapContext }),
  setLiveGenerationEnabled: (liveGenerationEnabled) =>
    set({ liveGenerationEnabled, error: null }),

  goToStep: (step) => {
    const idx = stepIndex(step);
    const { maxReachedIndex: max, result } = get();
    if (result?.dataAvailability.status === "missing" && idx > stepIndex("chart")) {
      set({
        error: "Generation stopped on Page 3 because the required data is not in the database.",
        status: "data_missing",
      });
      return;
    }
    if (idx <= max) set({ currentStep: step, error: null });
  },

  goNext: () => {
    const { currentStep, maxReachedIndex, result } = get();
    const idx = stepIndex(currentStep);
    if (idx >= WIZARD_STEPS.length - 1) return;

    const next = WIZARD_STEPS[idx + 1];
    if (result?.dataAvailability.status === "missing" && stepIndex(next.id) > stepIndex("chart")) {
      set({
        error: "Generation stopped on Page 3 because the required data is not in the database.",
        status: "data_missing",
      });
      return;
    }

    // Block layout steps when degraded
    const blockedSteps: WizardStepId[] = ["layout", "preview"];
    if (result?.status === "degraded_needs_review" && blockedSteps.includes(next.id)) {
      set({
        error:
          "Layout matching is blocked until data issues are resolved (degraded_needs_review).",
        status: "degraded_needs_review",
      });
      return;
    }

    const nextIdx = idx + 1;
    set({
      currentStep: next.id,
      maxReachedIndex: Math.max(maxReachedIndex, nextIdx),
      error: null,
    });
  },

  goBack: () => {
    const idx = stepIndex(get().currentStep);
    if (idx <= 0) return;
    set({ currentStep: WIZARD_STEPS[idx - 1].id, error: null });
  },

  reset: () =>
    set({
      ...initialState,
      handoff: get().handoff,
      showMapContext: get().showMapContext,
    }),

  submitRequest: async () => {
    const { request } = get();
    set({
      loading: true,
      error: null,
      status: "parsing",
      rendering: false,
      renderStartedAt: null,
      activeRenderId: null,
    });
    try {
      if (USE_MOCK) {
        const entities = await api.parseRequest(request);
        if (get().request !== request) return;
        set({ entities, loading: false, status: "validated" });
      } else {
        // single call does parse + run — stash the result so retrieveData can skip re-fetching
        const result = await api.runPipeline(request, null);
        if (get().request !== request) return;
        recordHistory(request, { status: result.status });
        set({
          entities: result.entities,
          result,
          loading: false,
          status: result.status === "data_missing" ? "data_missing" : "validated",
        });
      }
    } catch (e) {
      if (get().request !== request) return;
      set({
        loading: false,
        status: "error",
        error: e instanceof Error ? e.message : "Failed to parse request",
      });
    }
  },

  retrieveData: async () => {
    const { request, entities, result } = get();
    if (!entities) return;
    set({
      loading: true,
      error: null,
      rendering: false,
      renderStartedAt: null,
      activeRenderId: null,
    });
    try {
      const next = result ?? (await api.runPipeline(request, entities));
      if (get().request !== request) return;
      recordHistory(request, { status: next.status });
      set({
        result: next,
        loading: false,
        status: next.status,
        currentStep: "data",
        maxReachedIndex: Math.max(get().maxReachedIndex, stepIndex("data")),
      });
    } catch (e) {
      if (get().request !== request) return;
      set({
        loading: false,
        status: "error",
        error: e instanceof Error ? e.message : "Pipeline failed",
      });
    }
  },

  selectChart: async (chartId) => {
    const { result, request, loading } = get();
    if (!result || loading) return;
    if (result.dataAvailability.status === "missing") {
      set({
        error: "Chart generation is unavailable because the required data is missing.",
        status: "data_missing",
      });
      return;
    }
    set({
      loading: true,
      error: null,
      renderUrl: null,
      decoratedUrl: null,
      rendering: false,
      renderStartedAt: null,
      activeRenderId: null,
    });
    try {
      const next = await api.runPipeline(request, result.entities, {
        selected_chart_subtype: chartId,
        selected_framework_id: result.selectedFrameworkId,
        selected_variant_id: result.selectedVariantId,
      });
      if (get().request !== request) return;
      set({
        result: next,
        loading: false,
        status: next.status,
        renderUrl: null,
        decoratedUrl: null,
        ...(next.dataAvailability.status === "missing"
          ? {
              currentStep: "chart" as WizardStepId,
              maxReachedIndex: Math.min(get().maxReachedIndex, stepIndex("chart")),
            }
          : {}),
      });
    } catch (e) {
      if (get().request !== request) return;
      set({
        loading: false,
        error: e instanceof Error ? e.message : "Chart refresh failed",
      });
    }
  },

  selectFramework: async (frameworkId) => {
    const { result, request, loading } = get();
    if (!result || loading) return;
    if (result.dataAvailability.status === "missing") {
      set({
        error: "Layout generation is unavailable because the required data is missing.",
        status: "data_missing",
      });
      return;
    }
    set({
      loading: true,
      error: null,
      renderUrl: null,
      decoratedUrl: null,
      rendering: false,
      renderStartedAt: null,
      activeRenderId: null,
    });
    try {
      const next = await api.runPipeline(request, result.entities, {
        selected_chart_subtype: result.selectedChartSubtypeId,
        selected_framework_id: frameworkId,
        // variant reset — rank 1 of new framework
      });
      if (get().request !== request) return;
      set({
        result: next,
        loading: false,
        status: next.status,
        renderUrl: null,
        decoratedUrl: null,
        ...(next.dataAvailability.status === "missing"
          ? {
              currentStep: "chart" as WizardStepId,
              maxReachedIndex: Math.min(get().maxReachedIndex, stepIndex("chart")),
            }
          : {}),
      });
    } catch (e) {
      if (get().request !== request) return;
      set({
        loading: false,
        error: e instanceof Error ? e.message : "Framework refresh failed",
      });
    }
  },

  selectVariant: async (variantId) => {
    const { result, request, loading } = get();
    if (!result || loading) return;
    if (result.dataAvailability.status === "missing") {
      set({
        error: "Layout generation is unavailable because the required data is missing.",
        status: "data_missing",
      });
      return;
    }
    set({
      loading: true,
      error: null,
      renderUrl: null,
      decoratedUrl: null,
      rendering: false,
      renderStartedAt: null,
      activeRenderId: null,
    });
    try {
      const next = await api.runPipeline(request, result.entities, {
        selected_chart_subtype: result.selectedChartSubtypeId,
        selected_framework_id: result.selectedFrameworkId,
        selected_variant_id: variantId,
      });
      if (get().request !== request) return;
      set({
        result: next,
        loading: false,
        status: next.status,
        renderUrl: null,
        decoratedUrl: null,
        ...(next.dataAvailability.status === "missing"
          ? {
              currentStep: "chart" as WizardStepId,
              maxReachedIndex: Math.min(get().maxReachedIndex, stepIndex("chart")),
            }
          : {}),
      });
    } catch (e) {
      if (get().request !== request) return;
      set({
        loading: false,
        error: e instanceof Error ? e.message : "Variant refresh failed",
      });
    }
  },

  renderInfographic: async () => {
    const { result, request, rendering, liveGenerationEnabled } = get();
    if (!result || rendering) return;
    if (result.dataAvailability.status === "missing") {
      set({
        error: "Infographic generation stopped because the required data is missing.",
        status: "data_missing",
      });
      return;
    }
    if (USE_MOCK) {
      set({ error: "Rendering needs the real pipeline — turn off NEXT_PUBLIC_USE_MOCK." });
      return;
    }
    const demo = findMatchingPreGeneratedRender(request, result, DEMO_RENDERS);
    const strategy = resolveRenderStrategy(liveGenerationEnabled, Boolean(demo));

    if (strategy === "blocked") {
      set({
        error:
          "No pre-generated result matches this request and selection. Turn on live generation to create and decorate a new infographic.",
      });
      return;
    }

    // Presentation mode serves a committed result without calling the live
    // renderer. Live mode intentionally bypasses this shortcut, even when a
    // matching presentation render exists.
    if (strategy === "pre_generated" && demo) {
      recordHistory(request, { status: "rendered", renderUrl: withBase(demo.url), decoratedUrl: demo.decoratedUrl ? withBase(demo.decoratedUrl) : undefined });
      set({ renderUrl: withBase(demo.url), decoratedUrl: demo.decoratedUrl ? withBase(demo.decoratedUrl) : null, rendering: false, renderStartedAt: null, activeRenderId: null, error: null });
      return;
    }

    const id = newRenderId();
    recordHistory(request, { status: "rendering", renderUrl: withBase(`/api/renders/${id}/infographic.svg`) });
    set({ rendering: true, error: null, renderStartedAt: Date.now(), activeRenderId: id });
    const renderSelection = {
      chart: result.selectedChartSubtypeId,
      framework: result.selectedFrameworkId,
      variant: result.selectedVariantId,
    };
    try {
      const { url, decoratedUrl } = await realRenderInfographic(
        request,
        {
          selected_chart_subtype: renderSelection.chart,
          selected_framework_id: renderSelection.framework,
          selected_variant_id: renderSelection.variant,
        },
        id,
      );
      const current = get();
      if (
        current.request !== request ||
        !current.rendering ||
        current.activeRenderId !== id ||
        current.result?.selectedChartSubtypeId !== renderSelection.chart ||
        current.result?.selectedFrameworkId !== renderSelection.framework ||
        current.result?.selectedVariantId !== renderSelection.variant
      ) {
        return;
      }
      recordHistory(request, { status: "rendered", renderUrl: url, decoratedUrl });
      set({ renderUrl: url, decoratedUrl: decoratedUrl ?? null, rendering: false, renderStartedAt: null, activeRenderId: null });
    } catch (e) {
      if (
        get().request !== request ||
        !get().rendering ||
        get().activeRenderId !== id
      ) return;
      recordHistory(request, { status: "render_failed" });
      set({
        rendering: false,
        renderStartedAt: null,
        activeRenderId: null,
        error: e instanceof Error ? e.message : "Render failed",
      });
    }
  },
}));
