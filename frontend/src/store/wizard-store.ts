"use client";

import { create } from "zustand";
import { DEMO_RENDERS } from "@/lib/demo-renders";
import { newRenderId, recordHistory } from "@/lib/history";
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
  handoff: Handoff | null;
  showMapContext: boolean;

  setRequest: (value: string) => void;
  setShowDebug: (value: boolean) => void;
  setEntities: (entities: EntityFields) => void;
  setHandoff: (h: Handoff) => void;
  setShowMapContext: (v: boolean) => void;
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
  handoff: null as Handoff | null,
  showMapContext: false,
};

export const useWizardStore = create<WizardState>((set, get) => ({
  ...initialState,

  // editing the prompt invalidates previously detected fields and any cached run
  setRequest: (value) =>
    set((s) =>
      value === s.request
        ? { request: value, error: null }
        : { request: value, error: null, entities: null, result: null, renderUrl: null, decoratedUrl: null },
    ),
  setShowDebug: (value) => set({ showDebug: value }),
  setEntities: (entities) => set({ entities }),
  setHandoff: (handoff) =>
    set({ handoff, showMapContext: true, request: handoff.question, entities: null, result: null, renderUrl: null, decoratedUrl: null, error: null, currentStep: "request", maxReachedIndex: 0 }),
  setShowMapContext: (showMapContext) => set({ showMapContext }),

  goToStep: (step) => {
    const idx = stepIndex(step);
    const max = get().maxReachedIndex;
    if (idx <= max) set({ currentStep: step, error: null });
  },

  goNext: () => {
    const { currentStep, maxReachedIndex, result } = get();
    const idx = stepIndex(currentStep);
    if (idx >= WIZARD_STEPS.length - 1) return;

    // Block layout steps when degraded
    const next = WIZARD_STEPS[idx + 1];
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

  reset: () => set({ ...initialState, handoff: get().handoff, showMapContext: get().showMapContext }),

  submitRequest: async () => {
    const { request } = get();
    set({ loading: true, error: null, status: "parsing" });
    try {
      if (USE_MOCK) {
        const entities = await api.parseRequest(request);
        set({ entities, loading: false, status: "validated" });
      } else {
        // single call does parse + run — stash the result so retrieveData can skip re-fetching
        const result = await api.runPipeline(request, null);
        recordHistory(request, { status: result.status });
        set({ entities: result.entities, result, loading: false, status: "validated" });
      }
    } catch (e) {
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
    set({ loading: true, error: null });
    try {
      const next = result ?? (await api.runPipeline(request, entities));
      recordHistory(request, { status: next.status });
      set({
        result: next,
        loading: false,
        status: next.status,
        currentStep: "data",
        maxReachedIndex: Math.max(get().maxReachedIndex, stepIndex("data")),
      });
    } catch (e) {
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
    set({ loading: true, error: null });
    try {
      const next = await api.runPipeline(request, result.entities, {
        selected_chart_subtype: chartId,
        selected_framework_id: result.selectedFrameworkId,
        selected_variant_id: result.selectedVariantId,
      });
      set({
        result: next,
        loading: false,
        status: next.status,
        renderUrl: null,
        decoratedUrl: null,
      });
    } catch (e) {
      set({
        loading: false,
        error: e instanceof Error ? e.message : "Chart refresh failed",
      });
    }
  },

  selectFramework: async (frameworkId) => {
    const { result, request, loading } = get();
    if (!result || loading) return;
    set({ loading: true, error: null });
    try {
      const next = await api.runPipeline(request, result.entities, {
        selected_chart_subtype: result.selectedChartSubtypeId,
        selected_framework_id: frameworkId,
        // variant reset — rank 1 of new framework
      });
      set({
        result: next,
        loading: false,
        status: next.status,
        renderUrl: null,
        decoratedUrl: null,
      });
    } catch (e) {
      set({
        loading: false,
        error: e instanceof Error ? e.message : "Framework refresh failed",
      });
    }
  },

  selectVariant: async (variantId) => {
    const { result, request, loading } = get();
    if (!result || loading) return;
    set({ loading: true, error: null });
    try {
      const next = await api.runPipeline(request, result.entities, {
        selected_chart_subtype: result.selectedChartSubtypeId,
        selected_framework_id: result.selectedFrameworkId,
        selected_variant_id: variantId,
      });
      set({
        result: next,
        loading: false,
        status: next.status,
        renderUrl: null,
        decoratedUrl: null,
      });
    } catch (e) {
      set({
        loading: false,
        error: e instanceof Error ? e.message : "Variant refresh failed",
      });
    }
  },

  renderInfographic: async () => {
    const { result, request, rendering } = get();
    if (!result || rendering) return;
    if (USE_MOCK) {
      set({ error: "Rendering needs the real pipeline — turn off NEXT_PUBLIC_USE_MOCK." });
      return;
    }
    // Demo shortcut: the three sample requirements have pre-generated renders
    // (committed under public/demo-renders). Serve those after a short
    // simulated wait — but only while the selections still match the ones the
    // pre-render used; any override falls through to real generation.
    const demo = DEMO_RENDERS[request.trim()];
    if (
      demo &&
      demo.chart === result.selectedChartSubtypeId &&
      demo.framework === result.selectedFrameworkId &&
      demo.variant === result.selectedVariantId
    ) {
      set({ rendering: true, error: null, renderStartedAt: Date.now() });
      await new Promise((resolve) => setTimeout(resolve, 5000));
      recordHistory(request, { status: "rendered", renderUrl: withBase(demo.url), decoratedUrl: demo.decoratedUrl ? withBase(demo.decoratedUrl) : undefined });
      set({ renderUrl: withBase(demo.url), decoratedUrl: demo.decoratedUrl ? withBase(demo.decoratedUrl) : null, rendering: false, renderStartedAt: null });
      return;
    }

    const id = newRenderId();
    recordHistory(request, { status: "rendering", renderUrl: withBase(`/api/renders/${id}/infographic.svg`) });
    set({ rendering: true, error: null, renderStartedAt: Date.now() });
    try {
      const { url, decoratedUrl } = await realRenderInfographic(
        request,
        {
          selected_chart_subtype: result.selectedChartSubtypeId,
          selected_framework_id: result.selectedFrameworkId,
          selected_variant_id: result.selectedVariantId,
        },
        id,
      );
      recordHistory(request, { status: "rendered", renderUrl: url, decoratedUrl });
      set({ renderUrl: url, decoratedUrl: decoratedUrl ?? null, rendering: false, renderStartedAt: null });
    } catch (e) {
      recordHistory(request, { status: "render_failed" });
      set({
        rendering: false,
        renderStartedAt: null,
        error: e instanceof Error ? e.message : "Render failed",
      });
    }
  },
}));
