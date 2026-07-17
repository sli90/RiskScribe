"use client";

import { StepShell } from "@/components/layout/step-shell";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import { useWizardStore } from "@/store/wizard-store";
import { Layers } from "lucide-react";

export function VariantStep() {
  const { result, selectVariant, goNext, loading } = useWizardStore();

  if (!result) {
    return (
      <StepShell stepId="variant" hideContinue>
        <p className="text-sm text-slate-500">No variants yet.</p>
      </StepShell>
    );
  }

  if (result.variants.length === 0) {
    return (
      <StepShell stepId="variant" hideContinue>
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950">
          No variants available. Confirm a framework first.
        </div>
      </StepShell>
    );
  }

  return (
    <StepShell stepId="variant" onContinue={goNext} continueDisabled={loading}>
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Layers className="h-4 w-4 text-teal-700" />
            Ranked variants in selected framework
          </CardTitle>
          <CardDescription>
            Choose a compatible composition variant. Changing variant reruns
            region assignment and scaffold binding.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3">
          {result.variants.map((variant) => {
            const selected = variant.id === result.selectedVariantId;
            return (
              <button
                key={variant.id}
                type="button"
                disabled={loading}
                onClick={() => selectVariant(variant.id)}
                className={cn(
                  "rounded-xl border px-4 py-3 text-left transition-all",
                  selected
                    ? "border-teal-600 bg-teal-50/80 ring-2 ring-teal-600/20"
                    : "border-slate-200 hover:border-slate-300 hover:bg-slate-50",
                )}
              >
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-slate-900">
                        {variant.name}
                      </span>
                      {variant.rank === 1 && <Badge tone="teal">Recommended</Badge>}
                      {selected && <Badge tone="success">Selected</Badge>}
                    </div>
                    <p className="mt-1 text-sm text-slate-600">{variant.description}</p>
                    <p className="mt-1 text-xs text-slate-400">{variant.composition}</p>
                  </div>
                  <div className="text-right">
                    <span className="rounded-md bg-slate-100 px-2 py-1 text-xs font-medium text-slate-600">
                      Rank {variant.rank}
                    </span>
                    <p className="mt-2 text-xs text-slate-400">
                      fit {variant.fitDistance.toFixed(2)}
                    </p>
                  </div>
                </div>
              </button>
            );
          })}
        </CardContent>
      </Card>
    </StepShell>
  );
}
