"use client";

import { cn } from "@/lib/utils";
import { WIZARD_STEPS, type WizardStepId } from "@/lib/types";
import { useWizardStore } from "@/store/wizard-store";
import { Check, Lock } from "lucide-react";

const DEGRADED_LOCKABLE_STEPS: WizardStepId[] = ["layout", "preview"];
const DATA_MISSING_LOCKABLE_STEPS: WizardStepId[] = ["story", "layout", "preview"];

export function Stepper() {
  const { currentStep, maxReachedIndex, goToStep, result } = useWizardStore();
  const currentIndex = WIZARD_STEPS.findIndex((s) => s.id === currentStep);
  const degraded = result?.status === "degraded_needs_review";
  const dataMissing = result?.dataAvailability.status === "missing";

  return (
    <ol aria-label="Workflow steps" className="flex items-center gap-1.5">
      {WIZARD_STEPS.map((step, index) => {
        const isDone = index < currentIndex;
        const isCurrent = step.id === currentStep;
        const isReachable = index <= maxReachedIndex;
        const isLocked = dataMissing
          ? DATA_MISSING_LOCKABLE_STEPS.includes(step.id)
          : Boolean(degraded && DEGRADED_LOCKABLE_STEPS.includes(step.id));

        return (
          <li key={step.id} className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={isLocked || (!isReachable && !isCurrent)}
              aria-label={
                isLocked
                  ? `${step.label} — locked because ${dataMissing ? "required data is missing" : "the run needs review"}`
                  : step.label
              }
              onClick={() => goToStep(step.id)}
              className={cn(
                "flex items-center gap-1.5 rounded-full py-[6px] pl-[6px] text-[11px] font-semibold tracking-[0.05em] uppercase transition-colors",
                isCurrent ? "pr-[14px]" : "pr-[6px] xl:pr-[14px]",
                isCurrent && "bg-[#172554] text-white shadow-[0_1px_2px_rgba(23,37,84,.35)]",
                !isCurrent &&
                  isDone &&
                  !isLocked &&
                  "cursor-pointer border border-[#93c5fd] bg-white text-[#1d4ed8] hover:bg-[#eff6ff]",
                !isCurrent &&
                  !isDone &&
                  !isLocked &&
                  "border border-[#d1d5db] bg-white text-[#4b5563]",
                isLocked &&
                  !isCurrent &&
                  "border border-[#fde68a] bg-[#fffbeb] text-[#92400e]",
                !isReachable && !isCurrent && "cursor-not-allowed",
              )}
            >
              <span
                className={cn(
                  "flex h-5 w-5 shrink-0 items-center justify-center rounded-full font-serif text-[11px]",
                  isCurrent && "bg-white/[0.18] text-[#bfdbfe]",
                  !isCurrent && isDone && !isLocked && "bg-[#2563eb] text-white",
                  !isCurrent && !isDone && !isLocked && "bg-[#e5e7eb] text-[#374151]",
                  isLocked && !isCurrent && "bg-[#fef3c7]",
                )}
              >
                {isLocked ? (
                  <Lock className="h-2.5 w-2.5 text-[#b45309]" />
                ) : isDone ? (
                  <Check className="h-2.5 w-2.5" />
                ) : (
                  index + 1
                )}
              </span>
              <span className={cn("hidden xl:inline", isCurrent && "inline")}>{step.label}</span>
            </button>
            {index < WIZARD_STEPS.length - 1 && (
              <div
                className={cn(
                  "h-px w-2 xl:w-3",
                  isDone && !isLocked ? "bg-[#93c5fd]" : "bg-[#cbd5e1]",
                )}
              />
            )}
          </li>
        );
      })}
    </ol>
  );
}
