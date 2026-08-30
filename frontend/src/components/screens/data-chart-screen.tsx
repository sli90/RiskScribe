"use client";

import { Info } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import type { ChartSubtype, DataLayer } from "@/lib/types";
import { useWizardStore } from "@/store/wizard-store";

const STATUS_STYLE: Record<DataLayer["status"], string> = {
  verified: "bg-[#ecfdf5] text-[#059669] ring-emerald-100",
  partial: "bg-[#fef3c7] text-[#d97706] ring-amber-100",
  missing: "bg-rose-50 text-rose-700 ring-rose-100",
};
const STATUS_LABEL: Record<DataLayer["status"], string> = {
  verified: "Verified",
  partial: "Partial",
  missing: "Missing",
};

function StatusPill({ status }: { status: DataLayer["status"] }) {
  return (
    <Badge className={cn("gap-1", STATUS_STYLE[status])}>
      <span className="h-1.5 w-1.5 rounded-full bg-current" />
      {STATUS_LABEL[status]}
    </Badge>
  );
}

function ChartThumbnail({ id, selected }: { id: string; selected: boolean }) {
  const fill = selected ? "#0d9488" : "#d1d5db";
  const tint = selected ? "#99f6e4" : "#e5e7eb";
  if (id === "voronoi_treemap") {
    return (
      <svg viewBox="0 0 100 60" className="h-[70px] w-[110px]">
        <polygon points="30,5 45,15 42,40 18,45 5,30 8,10" fill={tint} />
        <polygon points="55,10 78,8 90,25 82,45 60,48 48,30" fill={fill} />
      </svg>
    );
  }
  if (id === "proportional_area") {
    return (
      <svg viewBox="0 0 100 60" className="h-[70px] w-[110px]">
        <circle cx="35" cy="30" r="22" fill={fill} />
        <circle cx="72" cy="22" r="10" fill={tint} />
        <circle cx="80" cy="45" r="6" fill={tint} />
      </svg>
    );
  }
  if (id === "treemap") {
    return (
      <svg viewBox="0 0 100 60" className="h-[70px] w-[110px]">
        <rect x="4" y="4" width="52" height="52" fill={fill} />
        <rect x="60" y="4" width="36" height="24" fill={tint} />
        <rect x="60" y="32" width="36" height="24" fill={tint} />
      </svg>
    );
  }
  // generic bars for every other chart id
  return (
    <svg viewBox="0 0 100 60" className="h-[70px] w-[110px]">
      <rect x="10" y="24" width="18" height="32" fill={fill} />
      <rect x="41" y="8" width="18" height="48" fill={tint} />
      <rect x="72" y="34" width="18" height="22" fill={tint} />
    </svg>
  );
}

export function DataChartScreen() {
  const { result, currentStep, loading, selectChart, goNext, goBack } = useWizardStore();

  if (!result) {
    return (
      <div className="flex items-center justify-between rounded-xl border border-[#e5e7eb] bg-white px-5 py-4">
        <p className="text-sm text-slate-500">No data yet — go back to the request.</p>
        <button onClick={goBack} className="text-sm text-slate-500 hover:text-slate-700">
          Back
        </button>
      </div>
    );
  }

  const sortedCharts = [...result.chartSubtypes].sort((a, b) => a.rank - b.rank);
  const selectedChart: ChartSubtype | undefined = sortedCharts.find(
    (c) => c.id === result.selectedChartSubtypeId,
  );

  return (
    <div className="flex flex-col gap-6">
      <Card className="rounded-xl border-[#e5e7eb]">
        <div className="flex items-center justify-between px-5 py-4">
          <h3 className="text-base font-semibold text-slate-900">Retrieved Data</h3>
          <span className="text-[11px] font-medium uppercase tracking-wide text-slate-400">
            Fact Baseline
          </span>
        </div>
        <table className="w-full text-sm">
          <thead className="bg-[#f9fafb]">
            <tr>
              {["Source", "Time Coverage", "Records", "Status"].map((h) => (
                <th
                  key={h}
                  className="px-5 py-2 text-left text-[11px] font-medium uppercase tracking-wide text-slate-500"
                >
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {result.dataLayers.length === 0 && (
              <tr><td colSpan={4} className="px-4 py-4 text-sm text-gray-500">No verified data retrieved for this request.</td></tr>
            )}
            {result.dataLayers.map((layer) => (
              <tr key={layer.id} className="border-t border-[#e5e7eb]">
                <td className="px-5 py-3 font-medium text-slate-900">{layer.name}</td>
                <td className="px-5 py-3 text-slate-600">{layer.timeCoverage}</td>
                <td className="px-5 py-3 text-slate-600">{layer.records.toLocaleString()}</td>
                <td className="px-5 py-3">
                  <StatusPill status={layer.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="flex items-center gap-3 px-5 py-4">
          <div className="h-px flex-1 bg-[#e5e7eb]" />
          <span className="shrink-0 text-xs text-slate-400">
            Retrieved facts above · Generated content below
          </span>
          <div className="h-px flex-1 bg-[#e5e7eb]" />
        </div>
        {currentStep === "data" && (
          <div className="px-5 pb-5">
            {result.status === "degraded_needs_review" && (
              <div className="mb-4 rounded-lg border border-amber-300 bg-[#fffbeb] px-4 py-3 text-sm text-amber-800">
                <p className="font-semibold">Required data is missing — layout matching is blocked.</p>
                <ul className="mt-1 list-disc pl-5">
                  {result.scaffold.warnings.map((w) => <li key={w}>{w}</li>)}
                </ul>
              </div>
            )}
            <Button onClick={goNext}>Continue to chart →</Button>
          </div>
        )}
      </Card>

      {currentStep === "chart" && (
        <Card className="rounded-xl border-[#e5e7eb]">
          <div className="flex items-center justify-between px-5 py-4">
            <h3 className="text-base font-semibold text-slate-900">Select Chart Type</h3>
            <span className="text-[11px] font-medium uppercase tracking-wide text-slate-400">
              Visual Encoding
            </span>
          </div>
          <div className="flex flex-wrap gap-4 px-5 pb-5">
            {sortedCharts.map((chart) => {
              const selected = chart.id === result.selectedChartSubtypeId;
              return (
                <button
                  key={chart.id}
                  onClick={() => selectChart(chart.id)}
                  className={cn(
                    "w-[220px] rounded-xl border p-3 text-left transition-colors",
                    selected
                      ? "border-teal-600 ring-2 ring-teal-600 bg-teal-50"
                      : "border-[#e5e7eb] hover:border-slate-300",
                  )}
                >
                  <div
                    className={cn(
                      "mb-3 flex h-[100px] items-center justify-center rounded-lg",
                      selected ? "bg-teal-50" : "bg-slate-50",
                    )}
                  >
                    <ChartThumbnail id={chart.id} selected={selected} />
                  </div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-medium text-slate-900">{chart.label}</span>
                    {chart.rank === 1 && (
                      <Badge className="bg-[#ecfdf5] text-[#059669] ring-emerald-100">
                        Recommended
                      </Badge>
                    )}
                  </div>
                </button>
              );
            })}
          </div>
          <div className="px-5 pb-4">
            <details>
              <summary className="flex cursor-pointer list-none items-center gap-1.5 text-sm text-slate-600">
                <Info className="h-4 w-4" />
                Why this fits
              </summary>
              {selectedChart && (
                <p className="mt-2 text-xs text-slate-500">
                  {selectedChart.reason} · Score {selectedChart.score}
                </p>
              )}
            </details>
          </div>
          <div className="flex items-center justify-end gap-3 border-t border-[#e5e7eb] px-5 py-4">
            <button
              onClick={goBack}
              className="text-sm text-slate-500 hover:text-slate-700"
            >
              Back
            </button>
            <Button onClick={goNext} disabled={loading}>
              Confirm chart →
            </Button>
          </div>
        </Card>
      )}
    </div>
  );
}
