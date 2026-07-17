"use client";

import { Button } from "@/components/ui/button";
import { WIZARD_STEPS, type WizardStepId } from "@/lib/types";
import { useWizardStore } from "@/store/wizard-store";
import { ArrowLeft, ArrowRight, Loader2 } from "lucide-react";

export function StepShell({
  stepId,
  children,
  onContinue,
  continueLabel = "Continue",
  continueDisabled,
  hideContinue,
}: {
  stepId: WizardStepId;
  children: React.ReactNode;
  onContinue?: () => void | Promise<void>;
  continueLabel?: string;
  continueDisabled?: boolean;
  hideContinue?: boolean;
}) {
  const { goBack, goNext, loading, error, currentStep } = useWizardStore();
  const meta = WIZARD_STEPS.find((s) => s.id === stepId)!;
  const index = WIZARD_STEPS.findIndex((s) => s.id === stepId);
  const isFirst = index === 0;

  if (currentStep !== stepId) return null;

  const handleContinue = async () => {
    if (onContinue) {
      await onContinue();
      return;
    }
    goNext();
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="mb-6">
        <p className="text-xs font-semibold uppercase tracking-wider text-teal-700">
          Step {index + 1} of {WIZARD_STEPS.length}
        </p>
        <h2 className="mt-1 text-2xl font-semibold tracking-tight text-slate-900">
          {meta.label}
        </h2>
        <p className="mt-1 text-sm text-slate-500">{meta.description}</p>
      </div>

      <div className="flex-1">{children}</div>

      {error && (
        <div
          role="alert"
          className="mt-4 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
        >
          {error}
        </div>
      )}

      <div className="mt-6 flex items-center justify-between gap-3 border-t border-slate-100 pt-4">
        <Button variant="outline" onClick={goBack} disabled={isFirst || loading}>
          <ArrowLeft className="h-4 w-4" />
          Back
        </Button>
        {!hideContinue && (
          <Button
            onClick={handleContinue}
            disabled={continueDisabled || loading}
          >
            {loading && <Loader2 className="h-4 w-4 animate-spin" />}
            {continueLabel}
            {!loading && <ArrowRight className="h-4 w-4" />}
          </Button>
        )}
      </div>
    </div>
  );
}
