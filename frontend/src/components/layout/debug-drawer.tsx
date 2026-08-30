"use client";

import { Button } from "@/components/ui/button";
import { useWizardStore } from "@/store/wizard-store";
import { X } from "lucide-react";

export function DebugDrawer() {
  const { showDebug, setShowDebug, result, entities, status, currentStep, request } =
    useWizardStore();

  if (!showDebug) return null;

  const payload = {
    currentStep,
    status,
    request,
    entities,
    result,
  };

  return (
    <div className="fixed inset-y-0 right-0 z-50 flex w-full max-w-xl flex-col border-l border-slate-200 bg-slate-950 text-slate-100 shadow-2xl">
      <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
        <div>
          <p className="text-sm font-semibold">Developer / debug view</p>
          <p className="text-xs text-slate-400">
            Raw JSON — not shown to end users by default
          </p>
        </div>
        <Button
          variant="ghost"
          size="sm"
          className="text-slate-300 hover:bg-slate-800 hover:text-white"
          aria-label="Close debug view"
          onClick={() => setShowDebug(false)}
        >
          <X className="h-4 w-4" />
        </Button>
      </div>
      <pre className="flex-1 overflow-auto p-4 font-mono text-xs leading-relaxed text-emerald-300/90">
        {JSON.stringify(payload, null, 2)}
      </pre>
    </div>
  );
}
