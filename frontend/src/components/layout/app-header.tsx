"use client";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useWizardStore } from "@/store/wizard-store";
import { Bug, Layers3, RotateCcw } from "lucide-react";

export function AppHeader() {
  const { status, showDebug, setShowDebug, reset, result } = useWizardStore();

  return (
    <header className="sticky top-0 z-40 border-b border-slate-200/80 bg-white/90 backdrop-blur">
      <div className="mx-auto flex h-16 max-w-[1440px] items-center justify-between gap-4 px-4 sm:px-6">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-teal-700 to-slate-900 text-white shadow-sm">
            <Layers3 className="h-5 w-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="text-base font-semibold tracking-tight text-slate-900">
                ClearVis
              </span>
              <Badge tone="teal">RiskScribe</Badge>
            </div>
            <p className="text-xs text-slate-500">
              Fact-locked infographic generation
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {result && (
            <Badge
              tone={
                status === "degraded_needs_review"
                  ? "warning"
                  : status === "scaffold_bound"
                    ? "success"
                    : "info"
              }
            >
              {status}
            </Badge>
          )}
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setShowDebug(!showDebug)}
            aria-pressed={showDebug}
          >
            <Bug className="h-4 w-4" />
            Debug
          </Button>
          <Button variant="outline" size="sm" onClick={() => reset()}>
            <RotateCcw className="h-4 w-4" />
            New run
          </Button>
        </div>
      </div>
    </header>
  );
}
