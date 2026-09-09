"use client";

import { useState } from "react";
import { History, MessageSquare } from "lucide-react";
import { HistoryDrawer } from "@/components/layout/history-drawer";
import { Stepper } from "@/components/layout/stepper";
import { withBase } from "@/lib/utils";
import { useWizardStore } from "@/store/wizard-store";

export function AppHeader() {
  const { showDebug, setShowDebug, handoff, showMapContext, setShowMapContext } = useWizardStore();
  const [showHistory, setShowHistory] = useState(false);

  return (
    <header className="sticky top-0 z-40 border-b border-[#e5e7eb] bg-white">
      <div className="mx-auto flex w-full max-w-[1440px] items-center gap-6 px-10 py-[13px]">
        <div className="flex items-center gap-2.5">
          {/* eslint-disable-next-line @next/next/no-img-element -- static logo asset */}
          <img src={withBase("/ciroh.png")} alt="CIROH" className="h-[27px] w-[27px] rounded-md object-contain" />
          <span className="font-serif text-lg font-semibold text-[#172554]">RiskScribe</span>
        </div>

        <Stepper />

        {handoff && (
          <button type="button" onClick={() => setShowMapContext(!showMapContext)} aria-pressed={showMapContext}
            title="Map context" aria-label="Map context"
            className="flex shrink-0 items-center gap-1.5 rounded-md border border-[#bfdbfe] bg-[#eff6ff] px-3 py-[5px] text-[11.5px] font-semibold text-[#1d4ed8] hover:bg-[#dbeafe]">
            <MessageSquare className="h-3.5 w-3.5" /> <span className="hidden xl:inline">Map context</span>
          </button>
        )}
        <button
          type="button"
          onClick={() => setShowHistory(true)}
          title="History"
          aria-label="History"
          className="flex shrink-0 items-center gap-1.5 rounded-md border border-[#e5e7eb] px-3 py-[5px] text-[11.5px] font-semibold text-[#6b7280] hover:bg-[#f3f4f6]"
        >
          <History className="h-3.5 w-3.5" />
          <span className="hidden xl:inline">History</span>
        </button>
        <button
          type="button"
          onClick={() => setShowDebug(!showDebug)}
          aria-pressed={showDebug}
          title="Debug"
          aria-label="Debug"
          className="flex shrink-0 items-center gap-1.5 rounded-md border border-[#e5e7eb] px-3 py-[5px] text-[11.5px] font-semibold text-[#6b7280] hover:bg-[#f3f4f6]"
        >
          <span className="font-mono text-[11px]">{"{ }"}</span>
          <span className="hidden xl:inline">Debug</span>
        </button>
      </div>
      {showHistory && <HistoryDrawer onClose={() => setShowHistory(false)} />}
    </header>
  );
}
