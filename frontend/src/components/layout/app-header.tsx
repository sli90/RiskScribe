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
      <div className="mx-auto flex w-full max-w-[1440px] items-center justify-between gap-4 px-6 py-3 2xl:max-w-[1600px]">
        <div className="flex shrink-0 items-center gap-3">
          {/* eslint-disable-next-line @next/next/no-img-element -- static logo asset */}
          <img src={withBase("/ciroh.png")} alt="CIROH" className="h-[27px] w-[27px] rounded-md object-contain" />
          <span className="font-serif text-lg font-semibold text-[#172554]">RiskScribe</span>

          <span aria-hidden className="mx-1 h-6 w-px bg-[#d1d5db]" />

          {HUB_URL && (
            <a
              href={HUB_URL}
              title="Back to the FLAI hub"
              className="flex shrink-0 items-center gap-1.5 rounded-md px-2.5 py-1.5 text-[12.5px] font-semibold text-[#172554] hover:bg-[#eff6ff] hover:text-[#1d4ed8]"
            >
              <Home className="h-4 w-4" />
              <span className="hidden min-[1400px]:inline">Hub</span>
            </a>
          )}
          <a
            href={MAP_URL}
            title="Back to the AI Assist Map"
            className="flex shrink-0 items-center gap-1.5 rounded-md px-2.5 py-1.5 text-[12.5px] font-semibold text-[#172554] hover:bg-[#eff6ff] hover:text-[#1d4ed8]"
          >
            <ArrowLeft className="h-4 w-4" />
            <span className="hidden min-[1400px]:inline">Map</span>
          </a>
        </div>

        <div className="flex flex-1 justify-center">
          <div className="flex w-fit shrink-0 items-center rounded-full border border-[#d1d5db] bg-[#eef2f6] px-2 py-1.5">
            <Stepper />
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          {handoff && (
            <button type="button" onClick={() => setShowMapContext(!showMapContext)} aria-pressed={showMapContext}
              title="Map context" aria-label="Map context"
              className="flex shrink-0 items-center gap-1.5 rounded-md border border-[#bfdbfe] bg-[#eff6ff] px-2.5 py-1.5 text-[12.5px] font-semibold text-[#1d4ed8] hover:bg-[#dbeafe]">
              <MessageSquare className="h-4 w-4" /> <span className="hidden 2xl:inline">Map context</span>
            </button>
          )}
          <button
            type="button"
            onClick={() => reset()}
            title="Start over with a new prompt"
            aria-label="Restart"
            className="flex shrink-0 items-center gap-1.5 rounded-md border border-[#d1d5db] bg-white px-2.5 py-1.5 text-[12.5px] font-semibold text-[#172554] hover:border-[#9ca3af] hover:bg-[#f9fafb]"
          >
            <RotateCcw className="h-4 w-4" />
            <span className="hidden min-[1400px]:inline">Restart</span>
          </button>
          <button
            type="button"
            onClick={openHistory}
            title={unseen > 0 ? "New infographic ready" : "History"}
            aria-label="History"
            className={
              unseen > 0
                ? "flex shrink-0 items-center gap-1.5 rounded-md border border-[#2563eb] bg-[#eff6ff] px-2.5 py-1.5 text-[12.5px] font-semibold text-[#1d4ed8] hover:bg-[#dbeafe]"
                : "flex shrink-0 items-center gap-1.5 rounded-md border border-[#d1d5db] bg-white px-2.5 py-1.5 text-[12.5px] font-semibold text-[#172554] hover:border-[#9ca3af] hover:bg-[#f9fafb]"
            }
          >
            <History className="h-4 w-4" />
            <span className="hidden min-[1400px]:inline">History</span>
            {unseen > 0 && (
              <>
                <span className="ml-0.5 rounded-full bg-[#2563eb] px-1.5 text-[10px] font-bold text-white">{unseen}</span>
                <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-[#2563eb]" />
              </>
            )}
          </button>
          <span aria-hidden className="mx-1 h-6 w-px bg-[#e5e7eb]" />
          <button
            type="button"
            onClick={() => setShowDebug(!showDebug)}
            aria-pressed={showDebug}
            title="Debug"
            aria-label="Debug"
            className="flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1.5 text-[12px] font-medium text-[#6b7280] hover:bg-[#f3f4f6] hover:text-[#172554]"
          >
            <span className="font-mono text-[11px]">{"{ }"}</span>
            <span className="hidden min-[1400px]:inline">Debug</span>
          </button>
        </div>
      </div>
      {showHistory && <HistoryDrawer onClose={() => setShowHistory(false)} />}
    </header>
  );
}
