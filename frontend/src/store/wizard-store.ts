"use client";

import { create } from "zustand";
import {
  parseRequest,
  refreshAfterChartChange,
  refreshAfterFrameworkChange,
  refreshAfterVariantChange,
  runPipeline,
} from "@/lib/mock-api";
import type {
  EntityFields,
  PipelineResult,
  PipelineStatus,
  StoryRole,
  WizardStepId,
} from "@/lib/types";
import { WIZARD_STEPS } from "@/lib/types";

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

  setRequest: (value: string) => void;
  setShowDebug: (value: boolean) => void;
  setEntities: (entities: EntityFields) => void;
  setStoryRoles: (roles: StoryRole[]) => void;
  goToStep: (step: WizardStepId) => void;
  goNext: () => void;
  goBack: () => void;
  reset: () => void;

  submitRequest: () => Promise<void>;
  confirmEntitiesAndRun: () => Promise<void>;
  selectChart: (chartId: string) => Promise<void>;
  selectFramework: (frameworkId: string) => Promise<void>;
  selectVariant: (variantId: string) => Promise<void>;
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
};

export const useWizardStore = create<WizardState>((set, get) => ({
  ...initialState,

  setRequest: (value) => set({ request: value, error: null }),
  setShowDebug: (value) => set({ showDebug: value }),
  setEntities: (entities) => set({ entities }),
  setStoryRoles: (roles) => {
    const { result } = get();
    if (!result) return;
    set({
      result: {
        ...result,
        storyRoles: roles,
        scaffold: {
          ...result.scaffold,
          regions: result.scaffold.regions.map((region) => {
            if (region.role === "headline") {
              const hook = roles.find((r) => r.id === "hook_situation");
              return { ...region, assignedContent: hook?.content ?? region.assignedContent };
            }
            if (region.role === "context") {
              const ctx = roles.find((r) => r.id === "context");
              return { ...region, assignedContent: ctx?.content ?? region.assignedContent };
            }
            if (region.role === "action") {
              const act = roles.find((r) => r.id === "action");
              return { ...region, assignedContent: act?.content ?? region.assignedContent };
            }
            if (region.role === "source") {
              const src = roles.find((r) => r.id === "source");
              return { ...region, assignedContent: src?.content ?? region.assignedContent };
            }
            return region;
          }),
        },
      },
    });
  },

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
    const layoutSteps: WizardStepId[] = ["framework", "variant", "scaffold", "export"];
    if (
      result?.status === "degraded_needs_review" &&
      layoutSteps.includes(next.id)
    ) {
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

  reset: () => set({ ...initialState }),

  submitRequest: async () => {
    const { request } = get();
    set({ loading: true, error: null, status: "parsing" });
    try {
      const entities = await parseRequest(request);
      set({
        entities,
        loading: false,
        status: "validated",
        currentStep: "entities",
        maxReachedIndex: Math.max(get().maxReachedIndex, stepIndex("entities")),
      });
    } catch (e) {
      set({
        loading: false,
        status: "error",
        error: e instanceof Error ? e.message : "Failed to parse request",
      });
    }
  },

  confirmEntitiesAndRun: async () => {
    const { request, entities } = get();
    if (!entities) return;
    set({ loading: true, error: null });
    try {
      const result = await runPipeline(request, entities);
      const nextStep: WizardStepId =
        result.status === "degraded_needs_review" ? "data" : "data";
      set({
        result,
        loading: false,
        status: result.status,
        currentStep: nextStep,
        maxReachedIndex: Math.max(get().maxReachedIndex, stepIndex(nextStep)),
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
    const { result, request } = get();
    if (!result) return;
    set({ loading: true, error: null });
    try {
      const next = await refreshAfterChartChange(result, chartId, request);
      set({
        result: next,
        loading: false,
        status: next.status,
      });
    } catch (e) {
      set({
        loading: false,
        error: e instanceof Error ? e.message : "Chart refresh failed",
      });
    }
  },

  selectFramework: async (frameworkId) => {
    const { result, request } = get();
    if (!result) return;
    set({ loading: true, error: null });
    try {
      const next = await refreshAfterFrameworkChange(result, frameworkId, request);
      set({
        result: next,
        loading: false,
        status: next.status,
      });
    } catch (e) {
      set({
        loading: false,
        error: e instanceof Error ? e.message : "Framework refresh failed",
      });
    }
  },

  selectVariant: async (variantId) => {
    const { result, request } = get();
    if (!result) return;
    set({ loading: true, error: null });
    try {
      const next = await refreshAfterVariantChange(result, variantId, request);
      set({
        result: next,
        loading: false,
        status: next.status,
      });
    } catch (e) {
      set({
        loading: false,
        error: e instanceof Error ? e.message : "Variant refresh failed",
      });
    }
  },
}));
