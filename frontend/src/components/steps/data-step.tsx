"use client";

import { StepShell } from "@/components/layout/step-shell";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useWizardStore } from "@/store/wizard-store";
import { AlertTriangle, CheckCircle2, Database } from "lucide-react";

const statusTone = {
  available: "success" as const,
  partial: "warning" as const,
  missing: "danger" as const,
};

export function DataStep() {
  const { result, goNext } = useWizardStore();

  if (!result) {
    return (
      <StepShell stepId="data" hideContinue>
        <p className="text-sm text-slate-500">Run retrieval from the previous step.</p>
      </StepShell>
    );
  }

  const degraded = result.status === "degraded_needs_review";
  const issues = result.completeness.issues;

  return (
    <StepShell
      stepId="data"
      continueLabel={degraded ? "Continue with caution" : "Continue to chart"}
      onContinue={goNext}
      continueDisabled={degraded && !result.completeness.requiredEvidence}
    >
      <div className="space-y-4">
        {issues.length > 0 && (
          <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950">
            <div className="mb-1 flex items-center gap-2 font-semibold">
              <AlertTriangle className="h-4 w-4" />
              Completeness audit
            </div>
            <ul className="list-inside list-disc space-y-1 text-amber-900/90">
              {issues.map((issue) => (
                <li key={issue}>{issue}</li>
              ))}
            </ul>
            {degraded && (
              <p className="mt-2 text-xs font-medium">
                Status: degraded_needs_review — layout matching stays blocked until
                required evidence is available.
              </p>
            )}
          </div>
        )}

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Database className="h-4 w-4 text-teal-700" />
              Retrieved layers
            </CardTitle>
            <CardDescription>
              Immutable data layer — values, units, place, and time are fact-locked.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {result.dataLayers.map((layer) => (
              <div
                key={layer.id}
                className="flex flex-col gap-2 rounded-xl border border-slate-100 bg-slate-50/80 px-4 py-3 sm:flex-row sm:items-center sm:justify-between"
              >
                <div>
                  <div className="flex items-center gap-2">
                    <p className="font-medium text-slate-900">{layer.name}</p>
                    <Badge tone={statusTone[layer.status]}>{layer.status}</Badge>
                  </div>
                  <p className="mt-0.5 text-xs text-slate-500">
                    {layer.source} · {layer.records} records
                    {layer.notes ? ` · ${layer.notes}` : ""}
                  </p>
                </div>
                {layer.status === "available" ? (
                  <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-600" />
                ) : (
                  <AlertTriangle className="h-5 w-5 shrink-0 text-amber-600" />
                )}
              </div>
            ))}
          </CardContent>
        </Card>
      </div>
    </StepShell>
  );
}
