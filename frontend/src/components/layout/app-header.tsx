"use client";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useWizardStore } from "@/store/wizard-store";
import { Bug, RotateCcw, Save } from "lucide-react";

function toTitleCase(value: string) {
  return value
    .split(" ")
    .map((w) => (w ? w[0].toUpperCase() + w.slice(1) : w))
    .join(" ");
}

export function AppHeader() {
  const { showDebug, setShowDebug, reset, result, entities } = useWizardStore();

  const runTitle = entities
    ? `${entities.location.split(",")[0]} ${toTitleCase(entities.topic)}`
    : null;

  return (
    <header className="sticky top-0 z-40 h-16 border-b border-[#e5e7eb] bg-white">
      <div className="mx-auto flex h-full max-w-[1440px] items-center justify-between gap-4 px-12">
        <div className="flex items-center gap-4">
          <span className="text-lg font-semibold tracking-tight text-brand">
            ClearVis
          </span>
          {runTitle && (
            <>
              <span className="h-6 w-px bg-[#e5e7eb]" />
              <div className="flex items-center gap-2">
                <span className="text-sm font-medium text-gray-900">{runTitle}</span>
                <Badge tone="neutral">DRAFT</Badge>
              </div>
            </>
          )}
        </div>

        <div className="flex items-center gap-2">
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setShowDebug(!showDebug)}
            aria-pressed={showDebug}
          >
            <Bug className="h-4 w-4" />
            Debug
          </Button>
          <Button variant="ghost" size="sm" onClick={() => reset()}>
            <RotateCcw className="h-4 w-4" />
            New run
          </Button>
          <button
            type="button"
            aria-label="Save"
            className="flex h-9 w-9 items-center justify-center rounded-lg text-gray-500 hover:bg-gray-100"
          >
            <Save className="h-4 w-4" />
          </button>
          {result && <span className="h-6 w-px bg-[#e5e7eb]" />}
          <div className="flex h-8 w-8 items-center justify-center rounded-full bg-brand text-xs font-semibold text-white">
            JD
          </div>
        </div>
      </div>
    </header>
  );
}
