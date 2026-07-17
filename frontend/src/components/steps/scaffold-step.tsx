"use client";

import { StepShell } from "@/components/layout/step-shell";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useWizardStore } from "@/store/wizard-store";
import { Boxes } from "lucide-react";

const roleColors: Record<string, string> = {
  headline: "bg-slate-900 text-white",
  kpi: "bg-teal-700 text-white",
  chart: "bg-sky-700 text-white",
  map: "bg-indigo-700 text-white",
  context: "bg-slate-100 text-slate-800",
  action: "bg-amber-100 text-amber-950",
  source: "bg-slate-200 text-slate-700",
  decoration: "bg-rose-50 text-rose-800",
};

export function ScaffoldStep() {
  const { result, goNext } = useWizardStore();

  if (!result) {
    return (
      <StepShell stepId="scaffold" hideContinue>
        <p className="text-sm text-slate-500">No scaffold yet.</p>
      </StepShell>
    );
  }

  const { scaffold } = result;

  return (
    <StepShell stepId="scaffold" continueLabel="Continue to export" onContinue={goNext}>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Boxes className="h-4 w-4 text-teal-700" />
              Bound scaffold preview
            </CardTitle>
            <CardDescription>
              Semantic visual-region assignments with content bindings. Final
              pixel rendering remains a future step.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="overflow-hidden rounded-xl border border-slate-200 bg-gradient-to-b from-slate-50 to-white p-3 shadow-inner">
              <div className="mx-auto flex max-w-sm flex-col gap-2">
                {scaffold.regions.map((region) => (
                  <div
                    key={region.id}
                    className={`rounded-lg px-3 py-2 text-xs ${roleColors[region.role] ?? "bg-slate-100"}`}
                  >
                    <div className="mb-1 flex items-center justify-between gap-2 opacity-80">
                      <span className="font-semibold uppercase tracking-wide">
                        {region.role}
                      </span>
                      {region.bound ? (
                        <span className="rounded bg-white/20 px-1.5 py-0.5 text-[10px]">
                          bound
                        </span>
                      ) : (
                        <span className="rounded bg-rose-500/80 px-1.5 py-0.5 text-[10px]">
                          unbound
                        </span>
                      )}
                    </div>
                    <p className="line-clamp-3 text-[11px] leading-relaxed opacity-95">
                      {region.assignedContent || "—"}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Region assignments</CardTitle>
            <CardDescription>
              Coverage gate:{" "}
              {scaffold.coverageOk ? (
                <Badge tone="success">passed</Badge>
              ) : (
                <Badge tone="danger">failed</Badge>
              )}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {scaffold.regions.map((region) => (
              <div
                key={region.id}
                className="rounded-lg border border-slate-100 px-3 py-2"
              >
                <div className="flex items-center justify-between gap-2">
                  <p className="text-sm font-medium text-slate-900">{region.label}</p>
                  <Badge tone="neutral">{region.role}</Badge>
                </div>
                <p className="mt-1 text-xs text-slate-600">{region.assignedContent}</p>
                {region.warning && (
                  <p className="mt-1 text-xs text-amber-700">{region.warning}</p>
                )}
              </div>
            ))}

            {scaffold.warnings.length > 0 && (
              <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-950">
                <p className="font-semibold">Unresolved warnings</p>
                <ul className="mt-1 list-inside list-disc">
                  {scaffold.warnings.map((w) => (
                    <li key={w}>{w}</li>
                  ))}
                </ul>
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </StepShell>
  );
}
