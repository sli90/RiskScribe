"use client";

import { StepShell } from "@/components/layout/step-shell";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import { useWizardStore } from "@/store/wizard-store";
import { LayoutTemplate } from "lucide-react";

const silhouettes: Record<string, string> = {
  A: "from-teal-600 to-teal-400",
  B: "from-sky-700 to-sky-400",
  C: "from-indigo-700 to-violet-400",
  D: "from-amber-700 to-orange-400",
};

export function FrameworkStep() {
  const { result, selectFramework, goNext, loading } = useWizardStore();

  if (!result) {
    return (
      <StepShell stepId="framework" hideContinue>
        <p className="text-sm text-slate-500">No frameworks yet.</p>
      </StepShell>
    );
  }

  if (result.status === "degraded_needs_review" || result.frameworks.length === 0) {
    return (
      <StepShell stepId="framework" hideContinue>
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950">
          Layout matching is blocked (degraded_needs_review). Resolve data issues
          before selecting a framework.
        </div>
      </StepShell>
    );
  }

  return (
    <StepShell stepId="framework" onContinue={goNext} continueDisabled={loading}>
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <LayoutTemplate className="h-4 w-4 text-teal-700" />
            Ranked layout frameworks
          </CardTitle>
          <CardDescription>
            Distances are deterministic fit measurements against the LayoutBank —
            not model confidence. Changing framework reruns variant, region, and
            scaffold steps.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3 sm:grid-cols-2">
          {result.frameworks.map((fw) => {
            const selected = fw.id === result.selectedFrameworkId;
            return (
              <button
                key={fw.id}
                type="button"
                disabled={loading}
                onClick={() => selectFramework(fw.id)}
                className={cn(
                  "rounded-xl border p-4 text-left transition-all",
                  selected
                    ? "border-teal-600 bg-teal-50/70 ring-2 ring-teal-600/20"
                    : "border-slate-200 hover:border-slate-300 hover:bg-slate-50",
                )}
              >
                <div
                  className={cn(
                    "mb-3 h-16 rounded-lg bg-gradient-to-br opacity-90",
                    silhouettes[fw.silhouette],
                  )}
                />
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <p className="font-semibold text-slate-900">{fw.name}</p>
                    <p className="mt-1 text-xs text-slate-500">{fw.family}</p>
                  </div>
                  <span className="rounded-md bg-slate-100 px-2 py-1 text-xs font-medium text-slate-600">
                    #{fw.rank}
                  </span>
                </div>
                <p className="mt-2 text-sm text-slate-600">{fw.description}</p>
                <div className="mt-3 flex flex-wrap gap-1.5">
                  {fw.rank === 1 && <Badge tone="teal">Recommended</Badge>}
                  {selected && <Badge tone="success">Selected</Badge>}
                  <Badge tone="neutral">fit {fw.fitDistance.toFixed(2)}</Badge>
                </div>
                <p className="mt-2 text-xs text-slate-400">
                  Regions: {fw.regionSummary.join(" · ")}
                </p>
              </button>
            );
          })}
        </CardContent>
      </Card>
    </StepShell>
  );
}
