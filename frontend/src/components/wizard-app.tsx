"use client";

import { useEffect } from "react";
import { AppHeader } from "@/components/layout/app-header";
import { DebugDrawer } from "@/components/layout/debug-drawer";
import { MapContextPanel } from "@/components/layout/map-context-panel";
import { DataChartScreen } from "@/components/screens/data-chart-screen";
import { PreviewScreen } from "@/components/screens/preview-screen";
import { RequestScreen } from "@/components/screens/request-screen";
import { StoryLayoutScreen } from "@/components/screens/story-layout-screen";
import { parseHandoffHash } from "@/lib/handoff";
import { useWizardStore } from "@/store/wizard-store";

const SCREENS = {
  request: RequestScreen,
  data: DataChartScreen,
  chart: DataChartScreen,
  story: StoryLayoutScreen,
  layout: StoryLayoutScreen,
  preview: PreviewScreen,
} as const;

export function WizardApp() {
  const { currentStep, showMapContext, setHandoff } = useWizardStore();
  const Screen = SCREENS[currentStep];

  useEffect(() => {
    function readHash() {
      const h = parseHandoffHash(window.location.hash);
      if (!h) return;
      setHandoff(h);
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    }
    readHash();
    window.addEventListener("hashchange", readHash);
    return () => window.removeEventListener("hashchange", readHash);
  }, [setHandoff]);

  return (
    <div className="flex min-h-full flex-col bg-[#fbfbfa]">
      <AppHeader />
      <div className="flex flex-1">
        <main className="min-w-0 flex-1"><Screen /></main>
        {showMapContext && <MapContextPanel />}
      </div>
      <DebugDrawer />
    </div>
  );
}
