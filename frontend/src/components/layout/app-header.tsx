"use client";

import { useEffect, useState } from "react";
import { ArrowLeft, History, Home, MessageSquare, RotateCcw } from "lucide-react";
import { HistoryDrawer } from "@/components/layout/history-drawer";
import { Stepper } from "@/components/layout/stepper";
import { markHistorySeen, refreshPendingRenders, unseenRenderedCount } from "@/lib/history";
import { withBase } from "@/lib/utils";
import { useWizardStore } from "@/store/wizard-store";

const MAP_URL = process.env.NEXT_PUBLIC_MAP_URL || "http://localhost:3001";
// Platform hub (FLAI landing page). Empty in standalone RiskScribe → button hidden.
const HUB_URL = process.env.NEXT_PUBLIC_HUB_URL ?? "";

export function AppHeader() {
  const { showDebug, setShowDebug, handoff, showMapContext, setShowMapContext, reset } = useWizardStore();
  const [showHistory, setShowHistory] = useState(
    () => typeof window !== "undefined" && window.location.hash === "#history",
  );
  const [unseen, setUnseen] = useState(0);

  useEffect(() => {
    if (window.location.hash === "#history") {
      markHistorySeen();
      history.replaceState(null, "", window.location.pathname + window.location.search);
    }

    // sync() below reads unseenRenderedCount(), which is already 0 post-markHistorySeen.
    const sync = () => {
      try {
        setUnseen(unseenRenderedCount());
      } catch {
        // storage unavailable
      }
    };
    sync();

    window.addEventListener("storage", sync);
    const interval = setInterval(() => {
      refreshPendingRenders().finally(sync);
    }, 10_000);
    return () => {
      window.removeEventListener("storage", sync);
      clearInterval(interval);
    };
  }, []);

  const openHistory = () => {
    markHistorySeen();
    setShowHistory(true);
    setUnseen(0);
  };

  return (
    <header className="sticky top-0 z-40 border-b border-[#e5e7eb] bg-white">
      <div className="mx-auto flex w-full max-w-[1440px] items-center gap-6 px-10 py-[13px]">
        <div className="flex shrink-0 items-center gap-2.5">
          {/* eslint-disable-next-line @next/next/no-img-element -- static logo asset */}
          <img src={withBase("/ciroh.png")} alt="CIROH" className="h-[27px] w-[27px] rounded-md object-contain" />
          <span className="font-serif text-lg font-semibold text-[#172554]">RiskScribe</span>
        </div>

        <span aria-hidden className="mx-1 h-5 w-px bg-[#e5e7eb]" />

        {HUB_URL && (
          <a
            href={HUB_URL}
            title="Back to the FLAI hub"
            className="flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1 text-[11.5px] font-medium text-[#6b7280] hover:bg-[#f3f4f6] hover:text-[#172554]"
          >
            <Home className="h-3.5 w-3.5" />
            <span className="hidden xl:inline">Hub</span>
          </a>
        )}
        <a
          href={MAP_URL}
          title="Back to the AI Assist Map"
          className="flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1 text-[11.5px] font-medium text-[#6b7280] hover:bg-[#f3f4f6] hover:text-[#172554]"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          <span className="hidden xl:inline">Map</span>
        </a>

        <div className="mx-2 flex min-w-0 flex-1 items-center rounded-full border border-[#e5e7eb] bg-[#f9fafb] px-2 py-1">
          <Stepper />
        </div>

        <span aria-hidden className="mx-1 h-5 w-px bg-[#e5e7eb]" />

        {handoff && (
          <button type="button" onClick={() => setShowMapContext(!showMapContext)} aria-pressed={showMapContext}
            title="Map context" aria-label="Map context"
            className="flex shrink-0 items-center gap-1.5 rounded-md border border-[#bfdbfe] bg-[#eff6ff] px-3 py-[5px] text-[11.5px] font-semibold text-[#1d4ed8] hover:bg-[#dbeafe]">
            <MessageSquare className="h-3.5 w-3.5" /> <span className="hidden xl:inline">Map context</span>
          </button>
        )}
        <button
          type="button"
          onClick={() => reset()}
          title="Start over with a new prompt"
          aria-label="Restart"
          className="flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1 text-[11.5px] font-medium text-[#6b7280] hover:bg-[#f3f4f6] hover:text-[#172554]"
        >
          <RotateCcw className="h-3.5 w-3.5" />
          <span className="hidden xl:inline">Restart</span>
        </button>
        <button
          type="button"
          onClick={openHistory}
          title={unseen > 0 ? "New infographic ready" : "History"}
          aria-label="History"
          className={
            unseen > 0
              ? "flex shrink-0 items-center gap-1.5 rounded-md border border-[#2563eb] bg-[#eff6ff] px-3 py-[5px] text-[11.5px] font-semibold text-[#1d4ed8]"
              : "flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1 text-[11.5px] font-medium text-[#6b7280] hover:bg-[#f3f4f6] hover:text-[#172554]"
          }
        >
          <History className="h-3.5 w-3.5" />
          <span className="hidden xl:inline">History</span>
          {unseen > 0 && (
            <>
              <span className="ml-0.5 rounded-full bg-[#2563eb] px-1.5 text-[10px] font-bold text-white">{unseen}</span>
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-[#2563eb]" />
            </>
          )}
        </button>
        <button
          type="button"
          onClick={() => setShowDebug(!showDebug)}
          aria-pressed={showDebug}
          title="Debug"
          aria-label="Debug"
          className="flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1 text-[11.5px] font-medium text-[#6b7280] hover:bg-[#f3f4f6] hover:text-[#172554]"
        >
          <span className="font-mono text-[11px]">{"{ }"}</span>
          <span className="hidden xl:inline">Debug</span>
        </button>
      </div>
      {showHistory && <HistoryDrawer onClose={() => setShowHistory(false)} />}
    </header>
  );
}
