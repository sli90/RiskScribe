"use client";

import { AppHeader } from "@/components/layout/app-header";
import { DebugDrawer } from "@/components/layout/debug-drawer";
import { Stepper } from "@/components/layout/stepper";
import { DataChartScreen } from "@/components/screens/data-chart-screen";
import { PreviewScreen } from "@/components/screens/preview-screen";
import { RequestScreen } from "@/components/screens/request-screen";
import { StoryLayoutScreen } from "@/components/screens/story-layout-screen";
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
  const { currentStep } = useWizardStore();
  const Screen = SCREENS[currentStep];

  return (
    <div className="flex min-h-full flex-col">
      <AppHeader />
      <Stepper />
      <main className="mx-auto w-full max-w-[1440px] flex-1 px-12 py-10">
        <Screen />
      </main>
      <DebugDrawer />
    </div>
  );
}
