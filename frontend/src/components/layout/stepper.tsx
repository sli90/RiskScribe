"use client";

import { cn } from "@/lib/utils";
import { WIZARD_STEPS } from "@/lib/types";
import { useWizardStore } from "@/store/wizard-store";
import { Check } from "lucide-react";

export function Stepper() {
  const { currentStep, maxReachedIndex, goToStep } = useWizardStore();
  const currentIndex = WIZARD_STEPS.findIndex((s) => s.id === currentStep);

  return (
    <nav aria-label="Workflow steps" className="border-b border-[#e5e7eb] bg-white">
      <ol className="mx-auto flex h-14 max-w-[1440px] items-stretch px-12">
        {WIZARD_STEPS.map((step, index) => {
          const isDone = index < currentIndex;
          const isCurrent = step.id === currentStep;
          const isReachable = index <= maxReachedIndex;

          return (
            <li key={step.id} className="flex flex-1 items-stretch">
              <button
                type="button"
                disabled={!isReachable}
                onClick={() => goToStep(step.id)}
                className={cn(
                  "flex h-full shrink-0 items-center gap-2 px-4 text-sm transition-colors",
                  isCurrent && "bg-brand-50 font-semibold text-brand",
                  !isCurrent && isDone && "font-medium text-brand",
                  !isCurrent && !isDone && "text-gray-400",
                  isReachable && !isCurrent && "cursor-pointer hover:text-brand-dark",
                  !isReachable && "cursor-not-allowed",
                )}
              >
                {isDone ? (
                  <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-brand text-white">
                    <Check className="h-3 w-3" />
                  </span>
                ) : (
                  <span
                    className={cn(
                      "flex h-5 w-5 shrink-0 items-center justify-center rounded-full border text-xs",
                      isCurrent ? "border-brand text-brand" : "border-gray-300 text-gray-400",
                    )}
                  >
                    {index + 1}
                  </span>
                )}
                {step.label}
              </button>
              {index < WIZARD_STEPS.length - 1 && (
                <div
                  className={cn("my-auto h-0.5 flex-1", isDone ? "bg-brand" : "bg-gray-200")}
                />
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
