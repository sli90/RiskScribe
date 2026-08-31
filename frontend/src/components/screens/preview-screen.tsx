"use client";

import { useState } from "react";
import { StepHeading } from "@/components/layout/step-heading";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import type { VisualRegion } from "@/lib/types";
import { useWizardStore } from "@/store/wizard-store";

function Slot({
  region,
  box,
  border,
  bg,
  text,
  className,
}: {
  region: VisualRegion | undefined;
  box: string;
  border: string;
  bg: string;
  text: string;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "flex min-w-0 flex-col items-center justify-center gap-1 overflow-hidden rounded-md border-2 border-dashed px-3 text-center",
        box,
        border,
        bg,
        className,
      )}
    >
      <p className={cn("text-[11px] font-semibold uppercase tracking-wide", text)}>
        {region ? `${region.label} (${region.sizeHint})` : "—"}
      </p>
      {region?.assignedContent ? (
        <p className="w-full truncate text-xs normal-case text-gray-500">
          {region.assignedContent}
        </p>
      ) : null}
    </div>
  );
}

export function PreviewScreen() {
  const { result, goBack, selectVariant, loading, renderInfographic, rendering, renderUrl, error } =
    useWizardStore();
  const [approved, setApproved] = useState(false);

  if (!result) {
    return (
      <div>
        <p className="text-sm text-gray-500">No scaffold yet.</p>
        <Button variant="ghost" className="mt-4" onClick={goBack}>
          Back
        </Button>
      </div>
    );
  }

  const byRole = (role: VisualRegion["role"]) =>
    result.scaffold.regions.find((r) => r.role === role);

  const chart = result.chartSubtypes.find((c) => c.id === result.selectedChartSubtypeId);
  const framework = result.frameworks.find((f) => f.id === result.selectedFrameworkId);
  const variant = result.variants.find((v) => v.id === result.selectedVariantId);
  const verified = result.dataLayers.filter((d) => d.status === "verified").length;
  const total = result.dataLayers.length;
  const warnings = result.scaffold.warnings;

  return (
    <div className="grid grid-cols-[minmax(0,1fr)_420px] gap-0">
      <div className="pr-8">
        <StepHeading
          step={6}
          title="Review your infographic scaffold"
          subtitle="Inspect the structural grid generated from your request. Ensure content priority aligns with goals."
        />
        {renderUrl ? (
          <div className="mb-6 rounded-2xl border border-teal-200 bg-white p-4">
            <div className="mb-2 flex items-center justify-between">
              <p className="text-sm font-semibold text-teal-700">Rendered infographic</p>
              <a
                href={renderUrl}
                target="_blank"
                rel="noreferrer"
                className="text-xs font-medium text-teal-700 underline"
              >
                Open full size
              </a>
            </div>
            {/* eslint-disable-next-line @next/next/no-img-element -- runtime-generated SVG, next/image can't optimize it */}
            <img src={renderUrl} alt="Rendered infographic" className="w-full rounded-lg" />
          </div>
        ) : null}
        <div className="space-y-3 rounded-2xl border border-gray-200 bg-white p-8">
          <Slot
            region={byRole("headline")}
            box="h-20"
            border="border-teal-400"
            bg="bg-[#f0fdfa]"
            text="text-teal-700"
          />
          <Slot
            region={byRole("kpi")}
            box="h-12"
            border="border-emerald-400"
            bg="bg-[#ecfdf5]"
            text="text-emerald-700"
          />
          <div className="grid grid-cols-[minmax(0,3fr)_minmax(0,2fr)] gap-3">
            <Slot
              region={byRole("chart")}
              box="h-[400px]"
              border="border-blue-300"
              bg="bg-[#eff6ff]"
              text="text-blue-600"
            />
            <div className="flex min-w-0 flex-col gap-3">
              <Slot
                region={byRole("context")}
                box="h-[180px]"
                border="border-gray-300"
                bg="bg-[#f3f4f6]"
                text="text-gray-600"
              />
              <Slot
                region={byRole("action")}
                box="flex-1"
                border="border-amber-400"
                bg="bg-[#fef3c7]"
                text="text-amber-600"
              />
            </div>
          </div>
          <Slot
            region={byRole("source")}
            box="h-10"
            border="border-gray-300"
            bg="bg-[#f3f4f6]"
            text="text-gray-600"
          />
        </div>
      </div>

      <div className="min-h-[calc(100vh-8rem)] border-l border-[#e5e7eb] bg-white p-8">
        <h2 className="text-base font-semibold text-gray-900">Preview Inspector</h2>

        <div className="mt-6 space-y-4">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-wide text-gray-400">Chart</p>
            <p className="text-sm font-medium text-gray-900">{chart?.label ?? "—"}</p>
          </div>
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-wide text-gray-400">Framework</p>
            <p className="text-sm font-medium text-gray-900">{framework?.name ?? "—"}</p>
          </div>
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-wide text-gray-400">Variant</p>
            <p className="text-sm font-medium text-gray-900">{variant?.label ?? "—"}</p>
          </div>
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-wide text-gray-400">Data status</p>
            <p className="text-sm font-medium text-emerald-600">
              ● {verified}/{total} sources verified
            </p>
          </div>
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-wide text-gray-400">
              Unresolved warnings
            </p>
            <p
              className={cn(
                "text-sm font-medium",
                warnings.length > 0 ? "text-amber-600" : "text-emerald-600",
              )}
            >
              ● {warnings.length > 0 ? `${warnings.length} warning(s)` : "none"}
            </p>
            {warnings.map((w, i) => (
              <div
                key={i}
                className="mt-2 rounded-lg border border-[#fbbf24] bg-[#fffbeb] px-3 py-2 text-[13px] text-gray-700"
              >
                {w}
              </div>
            ))}
          </div>
        </div>

        <div className="mt-6 space-y-2 border-t border-gray-100 pt-6">
          {approved ? (
            <>
              <Button className="w-full bg-emerald-600 hover:bg-emerald-600" disabled>
                Approved ✓
              </Button>
              <Button
                variant="primary"
                className="w-full"
                disabled={rendering || loading}
                onClick={renderInfographic}
              >
                {rendering
                  ? "Rendering… (takes a few minutes)"
                  : renderUrl
                    ? "Re-render infographic"
                    : "Generate infographic"}
              </Button>
              {error ? <p className="text-xs text-red-600">{error}</p> : null}
            </>
          ) : (
            <Button variant="primary" className="w-full" onClick={() => setApproved(true)}>
              Approve preview
            </Button>
          )}
          <Button
            variant="outline"
            className="w-full border-teal-700 text-teal-700 hover:bg-teal-50"
            disabled={loading}
            onClick={() => selectVariant(result.selectedVariantId)}
          >
            Regenerate binding
          </Button>
          <Button variant="ghost" className="w-full" onClick={goBack}>
            Back
          </Button>
        </div>

        <p className="mt-8 text-center text-xs text-gray-500">
          {approved
            ? "Scaffold approved · export JSON available in Debug"
            : "Rendering and export available after approval"}
        </p>
      </div>
    </div>
  );
}
