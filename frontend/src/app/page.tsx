"use client";

import dynamic from "next/dynamic";

const WizardApp = dynamic(
  () =>
    import("@/components/wizard-app").then((mod) => mod.WizardApp),
  {
    ssr: false,
    loading: () => <div className="app-loading">Loading ClearVis…</div>,
  },
);

export default function Home() {
  return <WizardApp />;
}
