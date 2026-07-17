"use client";

import { AppHeader } from "@/components/layout/app-header";
import { DebugDrawer } from "@/components/layout/debug-drawer";
import { Stepper } from "@/components/layout/stepper";
import { SummaryRail } from "@/components/layout/summary-rail";
import { ChartStep } from "@/components/steps/chart-step";
import { DataStep } from "@/components/steps/data-step";
import { EntitiesStep } from "@/components/steps/entities-step";
import { ExportStep } from "@/components/steps/export-step";
import { FrameworkStep } from "@/components/steps/framework-step";
import { RequestStep } from "@/components/steps/request-step";
import { ScaffoldStep } from "@/components/steps/scaffold-step";
import { StoryStep } from "@/components/steps/story-step";
import { VariantStep } from "@/components/steps/variant-step";

export function WizardApp() {
  return (
    <div className="app-shell">
      <AppHeader />

      <main className="mx-auto grid w-full max-w-[1440px] flex-1 gap-6 px-4 py-6 sm:px-6 lg:grid-cols-[240px_minmax(0,1fr)_280px]">
        <aside className="hidden lg:block">
          <div className="sticky top-24 rounded-2xl border border-slate-200/80 bg-white/90 p-3 shadow-sm backdrop-blur">
            <Stepper />
          </div>
        </aside>

        <section className="min-w-0 rounded-2xl border border-slate-200/80 bg-white p-5 shadow-sm sm:p-7">
          <div className="mb-4 lg:hidden">
            <Stepper />
          </div>
          <RequestStep />
          <EntitiesStep />
          <DataStep />
          <ChartStep />
          <StoryStep />
          <FrameworkStep />
          <VariantStep />
          <ScaffoldStep />
          <ExportStep />
        </section>

        <aside className="hidden lg:block">
          <div className="sticky top-24">
            <SummaryRail />
          </div>
        </aside>
      </main>

      <footer className="border-t border-slate-200/80 bg-white/70 py-4 text-center text-xs text-slate-500">
        ClearVis MVP · Guided workflow for RiskScribe · Mock pipeline · Facts
        immutable · Decoration generative
      </footer>

      <DebugDrawer />
    </div>
  );
}
