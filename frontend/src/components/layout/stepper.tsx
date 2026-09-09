"use client";

import { cn } from "@/lib/utils";
import { WIZARD_STEPS, type WizardStepId } from "@/lib/types";
import { useWizardStore } from "@/store/wizard-store";
import { Check, Lock } from "lucide-react";

const LOCKABLE_STEPS: WizardStepId[] = ["layout", "preview"];

export function Stepper() {
  const { currentStep, maxReachedIndex, goToStep, result } = useWizardStore();
  const currentIndex = WIZARD_STEPS.findIndex((s) => s.id === currentStep);
  const degraded = result?.status === "degraded_needs_review";

  return (
    <ol aria-label="Workflow steps" className="flex flex-1 items-center gap-[7px]">
      {WIZARD_STEPS.map((step, index) => {
        const isDone = index < currentIndex;
        const isCurrent = step.id === currentStep;
        const isReachable = index <= maxReachedIndex;
        const isLocked = degraded && LOCKABLE_STEPS.includes(step.id);

        return (
          <li key={step.id} className="flex items-center gap-[7px]">
            <button
              type="button"
              disabled={!isReachable && !isCurrent}
              onClick={() => goToStep(step.id)}
              className={cn(
                "flex items-center gap-2 rounded-full py-[5px] pl-[6px] text-[10.5px] font-semibold tracking-[0.08em] uppercase transition-colors",
                isCurrent ? "pr-[14px]" : "pr-[6px] xl:pr-[14px]",
                isCurrent && "bg-[#172554] text-white",
                !isCurrent &&
                  isDone &&
                  !isLocked &&
                  "cursor-pointer border border-[#bfdbfe] bg-white text-[#1d4ed8] hover:bg-[#eff6ff]",
                !isCurrent &&
                  !isDone &&
                  !isLocked &&
                  "border border-[#e5e7eb] bg-[#f9fafb] text-[#9ca3af]",
                isLocked &&
                  !isCurrent &&
                  "border border-[#fde68a] bg-[#fffbeb] text-[#92400e]",
                !isReachable && !isCurrent && "cursor-not-allowed",
              )}
            >
              <span
                className={cn(
                  "flex h-[19px] w-[19px] shrink-0 items-center justify-center rounded-full font-serif text-[11px]",
                  isCurrent && "bg-white/[0.16] text-[#93c5fd]",
                  !isCurrent && isDone && !isLocked && "bg-[#2563eb] text-white",
                  !isCurrent && !isDone && !isLocked && "bg-[#eef0f2]",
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
                  "h-px w-2 xl:w-4",
                  isDone && !isLocked ? "bg-[#bfdbfe]" : "bg-[#e5e7eb]",
                )}
              />
            )}
          </li>
        );
      })}
    </ol>
  );
}
