"use client";

import { StepShell } from "@/components/layout/step-shell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useWizardStore } from "@/store/wizard-store";
import { CheckCircle2, Download, ImageIcon, ShieldCheck } from "lucide-react";

export function ExportStep() {
  const { result, status, setShowDebug, reset } = useWizardStore();

  if (!result) {
    return (
      <StepShell stepId="export" hideContinue>
        <p className="text-sm text-slate-500">Complete the workflow first.</p>
      </StepShell>
    );
  }

  const ready = status === "scaffold_bound" && result.scaffold.coverageOk;

  return (
    <StepShell stepId="export" hideContinue>
      <div className="space-y-4">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              {ready ? (
                <CheckCircle2 className="h-5 w-5 text-emerald-600" />
              ) : (
                <ShieldCheck className="h-5 w-5 text-amber-600" />
              )}
              {ready ? "Scaffold ready for render" : "Not ready for export"}
            </CardTitle>
            <CardDescription>
              MVP stops at a bound scaffold. Pixel composition, verification gate,
              and PNG/SVG/HTML export are future pipeline steps.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="flex flex-wrap gap-2">
              <Badge tone={ready ? "success" : "warning"}>{status}</Badge>
              <Badge tone="info">
                chart: {result.selectedChartSubtypeId}
              </Badge>
              <Badge tone="teal">
                framework: {result.selectedFrameworkId || "—"}
              </Badge>
              <Badge tone="neutral">
                variant: {result.selectedVariantId || "—"}
              </Badge>
            </div>

            <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-6 text-center">
              <ImageIcon className="mx-auto h-10 w-10 text-slate-300" />
              <p className="mt-3 text-sm font-medium text-slate-700">
                Published infographic placeholder
              </p>
              <p className="mt-1 text-xs text-slate-500">
                Renderer not wired — verification gate will require every visible
                value to trace to a retrieved evidence record.
              </p>
            </div>

            <div className="flex flex-wrap gap-2">
              <Button
                variant="outline"
                disabled
                title="Future: PNG export"
              >
                <Download className="h-4 w-4" />
                Export PNG (soon)
              </Button>
              <Button
                variant="outline"
                disabled
                title="Future: SVG export"
              >
                <Download className="h-4 w-4" />
                Export SVG (soon)
              </Button>
              <Button
                variant="secondary"
                onClick={() => {
                  const blob = new Blob(
                    [JSON.stringify(result, null, 2)],
                    { type: "application/json" },
                  );
                  const url = URL.createObjectURL(blob);
                  const a = document.createElement("a");
                  a.href = url;
                  a.download = "clearvis-scaffold.json";
                  a.click();
                  URL.revokeObjectURL(url);
                }}
              >
                <Download className="h-4 w-4" />
                Download scaffold JSON
              </Button>
              <Button variant="ghost" onClick={() => setShowDebug(true)}>
                Open debug JSON
              </Button>
              <Button variant="primary" onClick={() => reset()}>
                Start new run
              </Button>
            </div>
          </CardContent>
        </Card>
      </div>
    </StepShell>
  );
}
