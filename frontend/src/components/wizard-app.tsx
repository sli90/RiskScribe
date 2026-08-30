"use client";

import { AppHeader } from "@/components/layout/app-header";
import { DebugDrawer } from "@/components/layout/debug-drawer";
import { Stepper } from "@/components/layout/stepper";
import { useWizardStore } from "@/store/wizard-store";

export function WizardApp() {
  const { currentStep } = useWizardStore();

  return (
    <div className="flex min-h-full flex-col">
      <AppHeader />
      <Stepper />

      <main className="mx-auto w-full max-w-[1440px] px-12 py-10">
        <div>TODO {currentStep}</div>
      </main>

      <DebugDrawer />
    </div>
  );
}
