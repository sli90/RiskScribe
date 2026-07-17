"use client";

import { StepShell } from "@/components/layout/step-shell";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import { useWizardStore } from "@/store/wizard-store";
import { BarChart3 } from "lucide-react";

export function ChartStep() {
  const { result, selectChart, goNext, loading } = useWizardStore();

  if (!result) {
    return (
      <StepShell stepId="chart" hideContinue>
        <p className="text-sm text-slate-500">No chart candidates yet.</p>
      </StepShell>
    );
  }

  return (
    <StepShell stepId="chart" onContinue={goNext} continueDisabled={loading}>
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <BarChart3 className="h-4 w-4 text-teal-700" />
            Compatible chart subtypes
          </CardTitle>
          <CardDescription>
            Only ranked compatible subtypes are selectable — not the full catalog.
            Rank 1 is recommended by default. Changing chart refreshes the chart
            specification and preview.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3">
          {result.chartSubtypes.map((chart) => {
            const selected = chart.id === result.selectedChartSubtypeId;
            return (
              <button
                key={chart.id}
                type="button"
                disabled={loading}
                onClick={() => selectChart(chart.id)}
                className={cn(
                  "rounded-xl border px-4 py-3 text-left transition-all",
                  selected
                    ? "border-teal-600 bg-teal-50/80 ring-2 ring-teal-600/20"
                    : "border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50",
                )}
              >
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-slate-900">{chart.label}</span>
                      {chart.rank === 1 && <Badge tone="teal">Recommended</Badge>}
                      {selected && <Badge tone="success">Selected</Badge>}
                    </div>
                    <p className="mt-1 text-sm text-slate-600">{chart.description}</p>
                    <p className="mt-1 text-xs text-slate-400">
                      Data shape: {chart.dataShape}
                    </p>
                  </div>
                  <span className="rounded-md bg-slate-100 px-2 py-1 text-xs font-medium text-slate-600">
                    Rank {chart.rank}
                  </span>
                </div>
              </button>
            );
          })}
        </CardContent>
      </Card>
    </StepShell>
  );
}
