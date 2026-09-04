"use client";

import { useState } from "react";
import { History } from "lucide-react";
import { HistoryDrawer } from "@/components/layout/history-drawer";
import { Stepper } from "@/components/layout/stepper";
import { useWizardStore } from "@/store/wizard-store";

export function AppHeader() {
  const { showDebug, setShowDebug } = useWizardStore();
  const [showHistory, setShowHistory] = useState(false);

  return (
    <header className="sticky top-0 z-40 border-b border-[#e5e7eb] bg-white">
      <div className="mx-auto flex w-full max-w-[1440px] items-center gap-9 px-10 py-[13px]">
        <div className="flex items-center gap-2.5">
          <div className="flex h-[27px] w-[27px] shrink-0 items-center justify-center rounded-md bg-[#042f2e] font-serif text-[15px] font-semibold text-[#5eead4]">
            C
          </div>
          <span className="font-serif text-lg font-semibold text-[#042f2e]">ClearVis</span>
        </div>

        <Stepper />

        <button
          type="button"
          onClick={() => setShowHistory(true)}
          className="flex shrink-0 items-center gap-1.5 rounded-md border border-[#e5e7eb] px-3 py-[5px] text-[11.5px] font-semibold text-[#6b7280] hover:bg-[#f3f4f6]"
        >
          <History className="h-3.5 w-3.5" />
          History
        </button>
        <button
          type="button"
          onClick={() => setShowDebug(!showDebug)}
          aria-pressed={showDebug}
          className="flex shrink-0 items-center gap-1.5 rounded-md border border-[#e5e7eb] px-3 py-[5px] text-[11.5px] font-semibold text-[#6b7280] hover:bg-[#f3f4f6]"
        >
          <span className="font-mono text-[11px]">{"{ }"}</span>
          Debug
        </button>
      </div>
      {showHistory && <HistoryDrawer onClose={() => setShowHistory(false)} />}
    </header>
  );
}
