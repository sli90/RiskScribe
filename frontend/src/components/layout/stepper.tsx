"use client";

import { cn } from "@/lib/utils";
import { WIZARD_STEPS, type WizardStepId } from "@/lib/types";
import { useWizardStore } from "@/store/wizard-store";
import { Check } from "lucide-react";

export function Stepper() {
  const { currentStep, maxReachedIndex, goToStep, result } = useWizardStore();
  const currentIndex = WIZARD_STEPS.findIndex((s) => s.id === currentStep);
  const degraded = result?.status === "degraded_needs_review";
  const blocked: WizardStepId[] = ["framework", "variant", "scaffold", "export"];

  return (
    <nav aria-label="Workflow steps" className="space-y-1">
      <p className="mb-3 px-2 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
        Workflow
      </p>
      <ol className="space-y-1">
        {WIZARD_STEPS.map((step, index) => {
          const isCurrent = step.id === currentStep;
          const isDone = index < currentIndex;
          const isReachable = index <= maxReachedIndex;
          const isBlocked = degraded && blocked.includes(step.id);
          const disabled = !isReachable || isBlocked;

          return (
            <li key={step.id}>
              <button
                type="button"
                disabled={disabled}
                onClick={() => goToStep(step.id)}
                className={cn(
                  "flex w-full items-start gap-3 rounded-xl px-3 py-2.5 text-left transition-colors",
                  isCurrent && "bg-teal-50 ring-1 ring-teal-200",
                  !isCurrent && isReachable && !isBlocked && "hover:bg-slate-50",
                  disabled && "cursor-not-allowed opacity-45",
                )}
              >
                <span
                  className={cn(
                    "mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold",
                    isDone && "bg-teal-700 text-white",
                    isCurrent && "bg-teal-700 text-white",
                    !isDone && !isCurrent && "bg-slate-100 text-slate-500",
                  )}
                >
                  {isDone ? <Check className="h-3.5 w-3.5" /> : index + 1}
                </span>
                <span className="min-w-0">
                  <span
                    className={cn(
                      "block text-sm font-medium",
                      isCurrent ? "text-teal-900" : "text-slate-800",
                    )}
                  >
                    {step.shortLabel}
                  </span>
                  <span className="block truncate text-xs text-slate-500">
                    {step.description}
                  </span>
                </span>
              </button>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
