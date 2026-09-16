"use client";

import { useState } from "react";
import { Lock } from "lucide-react";
import { DataMissingNotice } from "@/components/data-missing-notice";
import { cn, withBase } from "@/lib/utils";
import type { ChartSubtype, DataLayer } from "@/lib/types";
import { useWizardStore } from "@/store/wizard-store";
import { KgEvidencePanel } from "./kg-evidence-panel";

function EmptyState({ onBack }: { onBack: () => void }) {
  return (
    <div className="mx-auto flex max-w-[1040px] items-center justify-between px-10 py-10">
      <p className="text-sm text-gray-500">No data yet — go back to the request.</p>
      <button type="button" onClick={onBack} className="text-sm text-gray-500 hover:text-gray-700">
        Back
      </button>
    </div>
  );
}

// ---- Data step (folio 02) ----------------------------------------------

const ROW_ROTATIONS = [-2, 1.5, -1];

function DataRow({ layer, index, last }: { layer: DataLayer; index: number; last: boolean }) {
  const rotate = ROW_ROTATIONS[index % ROW_ROTATIONS.length];
  return (
    <div
      className={cn(
        "grid grid-cols-[2.2fr_1.1fr_1fr_.8fr_1.3fr] items-center px-6 py-4 hover:bg-[#f9fafb]",
        !last && "border-b border-[#f3f4f6]",
        layer.status === "missing" && "bg-[#fef2f2]",
      )}
    >
      <span className="text-sm font-semibold text-gray-900">{layer.name}</span>
      <div>
        {layer.status === "verified" ? (
          <span
            style={{ transform: `rotate(${rotate}deg)` }}
            className="inline-block rounded border-[1.5px] border-[#059669] px-2.5 py-[3px] font-serif text-[10px] font-semibold tracking-[0.14em] text-[#059669]"
          >
            VERIFIED
          </span>
        ) : (
          <span
            className={cn(
              "inline-flex items-center gap-1.5 rounded-full px-[11px] py-1 text-[11.5px] font-semibold",
              layer.status === "partial" ? "bg-[#fef3c7] text-[#92400e]" : "bg-[#fee2e2] text-[#b91c1c]",
            )}
          >
            <span
              className={cn(
                "h-1.5 w-1.5 rounded-full",
                layer.status === "partial" ? "bg-[#d97706]" : "bg-[#dc2626]",
              )}
            />
            {layer.status}
          </span>
        )}
      </div>
      <span className={cn("text-[13px] tabular-nums", layer.status === "missing" ? "text-[#b91c1c]" : "text-gray-600")}>
        {layer.records.toLocaleString()}
      </span>
      <span className="text-[13px] text-gray-600">{layer.timeCoverage}</span>
      <span className="font-mono text-xs text-gray-500">{layer.source}</span>
    </div>
  );
}

function DegradedBanner({ warnings }: { warnings: string[] }) {
  return (
    <div className="flex gap-4 rounded-[10px] border border-[#fde68a] bg-[#fffbeb] px-6 py-5">
      <div className="flex h-[38px] w-[38px] shrink-0 items-center justify-center rounded-full bg-[#fef3c7]">
        <Lock className="h-3.5 w-3.5 text-[#b45309]" />
      </div>
      <div className="flex flex-1 flex-col gap-2">
        <h2 className="font-serif text-[16.5px] font-semibold text-[#92400e]">
          Layout matching is blocked until data issues are resolved{" "}
          <span className="font-mono text-xs font-semibold">(degraded_needs_review)</span>
        </h2>
        <p className="text-[13px] leading-[1.55] text-[#92400e]">
          You can still inspect Data, Chart and Story. Layout and Preview unlock once the missing element
          below is resolved.
        </p>
        {warnings.map((w) => (
          <div
            key={w}
            className="flex items-start gap-2 rounded-lg border border-[#fde68a] bg-white px-3.5 py-2.5"
          >
            <span className="text-xs font-extrabold text-[#b45309]">!</span>
            <span className="text-[12.5px] leading-[1.5] text-gray-600">{w}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function DataStep() {
  const { result, loading, goNext, request } = useWizardStore();
  if (!result) return null;

  const degraded = result.status === "degraded_needs_review";
  const dataMissing = result.dataAvailability.status === "missing";
  const verified = result.dataLayers.filter((l) => l.status === "verified").length;
  const partial = result.dataLayers.filter((l) => l.status === "partial").length;
  const missing = result.dataLayers.filter((l) => l.status === "missing").length;

  return (
    <div className="mx-auto flex max-w-[1040px] flex-col gap-5 px-10 pt-[38px] pb-[52px]">
      <div className="flex items-end justify-between">
        <div className="flex items-center gap-[18px]">
          <span className="font-serif text-[60px] leading-none font-light text-[#172554] opacity-[0.14]">
            02
          </span>
          <div className="flex flex-col gap-1">
            <h1 className="font-serif text-[29px] font-semibold tracking-[-0.01em] text-[#172554]">
              Data layers
            </h1>
            <p className="text-[13px] text-gray-500">
              Retrieved from PostGIS ·{" "}
              <span className="font-semibold text-gray-600">{result.entities.location}</span> ·{" "}
              {result.entities.topic.toLowerCase()}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <span className="text-xs font-semibold text-[#059669]">{verified} verified</span>
          <span className="text-gray-300">·</span>
          <span className="text-xs font-semibold text-[#d97706]">{partial} partial</span>
          <span className="text-gray-300">·</span>
          <span className="text-xs font-semibold text-gray-400">{missing} missing</span>
        </div>
      </div>

      {dataMissing ? (
        <DataMissingNotice availability={result.dataAvailability} page="data" />
      ) : degraded ? (
        <DegradedBanner warnings={result.scaffold.warnings} />
      ) : (
        <div className="cv-perforation" />
      )}

      <div className="overflow-hidden rounded-[10px] border border-[#e5e7eb] bg-white shadow-[0_1px_3px_rgba(17,24,39,.05)]">
        <div className="grid grid-cols-[2.2fr_1.1fr_1fr_.8fr_1.3fr] border-b border-[#e5e7eb] px-6 py-[11px]">
          {["Layer", "Status", "Rows retrieved", "Coverage", "Source tables"].map((h) => (
            <span
              key={h}
              title={h === "Rows retrieved" ? "Database rows returned from the source table for this county and topic (e.g. one row per month of rainfall)" : undefined}
              className="text-[10px] font-semibold tracking-[0.12em] text-gray-400 uppercase"
            >
              {h}
            </span>
          ))}
        </div>
        {result.dataLayers.length === 0 && (
          <div className="px-6 py-6 text-sm text-gray-500">No data retrieved for this request.</div>
        )}
        {result.dataLayers.map((layer, i) => (
          <DataRow key={layer.id} layer={layer} index={i} last={i === result.dataLayers.length - 1} />
        ))}
      </div>

      <KgEvidencePanel query={request} />

      <div className="flex items-center justify-between">
        <span className="text-xs text-gray-400">
          {dataMissing
            ? "Page 3 will halt generation; later workflow pages remain locked."
            : degraded
              ? "Chart and Story remain inspectable; Layout & Preview are locked in the step bar above."
              : "Retrieved data is read-only — facts are immutable through the pipeline."}
        </span>
        <button
          type="button"
          onClick={goNext}
          disabled={loading}
          className="flex items-center gap-2 rounded-lg bg-[#2563eb] px-[26px] py-[11px] text-sm font-semibold text-white shadow-[0_2px_6px_rgba(37,99,235,.35)] hover:bg-[#1d4ed8] disabled:cursor-not-allowed disabled:opacity-50"
        >
          {dataMissing ? "Review stop on Page 3" : degraded ? "Inspect Chart" : "Continue to Chart"}{" "}
          <span>→</span>
        </button>
      </div>
    </div>
  );
}

// ---- Chart step (folio 03) ----------------------------------------------

// Real reference infographics from the mentor's IGenBench case gallery
// (https://igen-bench.vercel.app/), cropped to the Reference panel and stored
// in public/chart-specimens/<slug>.jpg — one per catalog subtype name.
function ChartMiniature({ label, selected }: { label: string; selected: boolean }) {
  const [imgFailed, setImgFailed] = useState(false);
  const slug = label.toLowerCase().replace(/\s+/g, "-");
  if (!imgFailed) {
    return (
      /* eslint-disable-next-line @next/next/no-img-element -- static selection asset with runtime fallback */
      <img
        src={withBase(`/chart-specimens/${slug}.jpg`)}
        alt={`${label} example infographic`}
        className="h-[128px] w-auto max-w-full rounded object-contain"
        onError={() => setImgFailed(true)}
      />
    );
  }
  // fallback sketch for subtypes without a reference image
  return (
    <svg viewBox="0 0 132 82" className="h-[94px] w-[150px]" aria-hidden>
      <rect x="10" y="30" width="24" height="52" fill={selected ? "#2563eb" : "#9ca3af"} />
      <rect x="54" y="10" width="24" height="72" fill={selected ? "#93c5fd" : "#d1d5db"} />
      <rect x="98" y="44" width="24" height="38" fill={selected ? "#bfdbfe" : "#e5e7eb"} />
    </svg>
  );
}

const RANK_STAMP = [
  { rotate: 3, border: "border-[#1d4ed8]", text: "text-[#1d4ed8]" },
  { rotate: -2, border: "border-gray-400", text: "text-gray-500" },
  { rotate: 2, border: "border-gray-400", text: "text-gray-500" },
];

function ChartCard({
  chart,
  index,
  selected,
  loading,
  onSelect,
}: {
  chart: ChartSubtype;
  index: number;
  selected: boolean;
  loading: boolean;
  onSelect: () => void;
}) {
  const stamp = RANK_STAMP[index % RANK_STAMP.length];
  return (
    <button
      type="button"
      onClick={selected ? undefined : onSelect}
      disabled={loading}
      className={cn(
        "relative flex flex-col gap-[15px] rounded-[10px] border bg-white p-6 text-left transition disabled:cursor-not-allowed disabled:opacity-60",
        selected
          ? "border-[#2563eb] shadow-[0_0_0_3px_#dbeafe,0_8px_24px_rgba(37,99,235,.14)]"
          : "border-[#e5e7eb] shadow-[0_1px_3px_rgba(17,24,39,.05)] hover:border-[#2563eb] hover:shadow-[0_6px_18px_rgba(17,24,39,.09)]",
      )}
    >
      <span
        style={{ transform: `rotate(${stamp.rotate}deg)` }}
        className={cn(
          "absolute top-3.5 right-3.5 inline-block rounded border-[1.5px] bg-white px-2.5 py-1 font-serif text-[10px] font-semibold tracking-[0.14em]",
          stamp.border,
          stamp.text,
        )}
      >
        RANK {chart.rank}
      </span>
      <div className="flex h-32 items-center justify-center rounded-md border border-[#e5e7eb] bg-[#f8faf9]">
        <ChartMiniature label={chart.label} selected={selected} />
      </div>
      <div className="flex flex-col gap-2">
        <div className="flex items-baseline justify-between">
          <span className="font-serif text-[19px] font-semibold text-[#172554]">{chart.label}</span>
          <span
            className={cn(
              "font-serif text-[23px] font-semibold tabular-nums",
              selected ? "text-[#2563eb]" : "text-gray-600",
            )}
          >
            {chart.score}
          </span>
        </div>
        <div className="flex items-center gap-2">
          <div className="h-[3px] flex-1 rounded-full bg-[#eef0f2]">
            <div
              className={cn("h-full rounded-full", selected ? "bg-[#2563eb]" : "bg-gray-400")}
              style={{ width: `${Math.min(100, chart.score)}%` }}
            />
          </div>
          <span className="text-[10px] text-gray-400">score</span>
        </div>
        <p className="text-[12.5px] leading-[1.5] text-gray-500">{chart.reason}</p>
      </div>
      <div className="flex items-center gap-[7px] border-t border-[#f3f4f6] pt-[11px]">
        {selected ? (
          <>
            <span className="flex h-4 w-4 items-center justify-center rounded-full bg-[#2563eb] text-[9px] font-bold text-white">
              ✓
            </span>
            <span className="text-[11.5px] font-semibold tracking-[0.06em] text-[#1d4ed8] uppercase">
              Selected
            </span>
          </>
        ) : (
          <>
            <span className="h-4 w-4 rounded-full border-[1.5px] border-gray-300" />
            <span className="text-[11.5px] font-semibold tracking-[0.06em] text-gray-400 uppercase">
              Select — reruns pipeline
            </span>
          </>
        )}
      </div>
    </button>
  );
}

function ChartStep() {
  const { result, loading, selectChart, goNext, goBack, error } = useWizardStore();
  if (!result) return null;
  if (result.dataAvailability.status === "missing") {
    return (
      <div className="mx-auto flex max-w-[1040px] flex-col gap-5 px-10 pt-[38px] pb-[52px]">
        <div className="flex items-center gap-[18px]">
          <span className="font-serif text-[60px] leading-none font-light text-[#172554] opacity-[0.14]">
            03
          </span>
          <div className="flex flex-col gap-1">
            <h1 className="font-serif text-[29px] font-semibold tracking-[-0.01em] text-[#172554]">
              Chart generation
            </h1>
            <p className="text-[13px] text-gray-500">
              The workflow stops here when its evidence cannot be retrieved.
            </p>
          </div>
        </div>
        <div className="cv-perforation" />
        <DataMissingNotice availability={result.dataAvailability} page="chart" />
        {error && <p className="text-sm text-[#b91c1c]">{error}</p>}
        <div className="flex justify-end">
          <button
            type="button"
            onClick={goBack}
            className="rounded-lg border border-[#d1d5db] bg-white px-[22px] py-[10px] text-sm font-semibold text-[#172554] hover:bg-[#f3f4f6]"
          >
            ← Back to Data
          </button>
        </div>
      </div>
    );
  }
  const sorted = [...result.chartSubtypes].sort((a, b) => a.rank - b.rank);

  return (
    <div className="mx-auto flex max-w-[1140px] flex-col gap-5 px-10 pt-[38px] pb-[52px]">
      <div className="flex items-center gap-[18px]">
        <span className="font-serif text-[60px] leading-none font-light text-[#172554] opacity-[0.14]">
          03
        </span>
        <div className="flex flex-col gap-1">
          <h1 className="font-serif text-[29px] font-semibold tracking-[-0.01em] text-[#172554]">
            Chart selections
          </h1>
          <p className="text-[13px] text-gray-500">
            Ranked candidates for this request. Selecting another candidate re-runs the pipeline (~1–3 s).
          </p>
        </div>
      </div>
      <div className="cv-perforation" />
      {sorted.length === 0 ? (
        <p className="text-sm text-gray-500">No chart candidates for this request.</p>
      ) : (
        <div className="grid grid-cols-3 gap-[22px]">
          {sorted.map((chart, i) => (
            <ChartCard
              key={chart.id}
              chart={chart}
              index={i}
              selected={chart.id === result.selectedChartSubtypeId}
              loading={loading}
              onSelect={() => selectChart(chart.id)}
            />
          ))}
        </div>
      )}
      <div className="flex items-center justify-between">
        <span className="text-xs text-gray-400">
          Only the pipeline&apos;s ranked candidates are offered — no free-form chart choice.
        </span>
        <button
          type="button"
          onClick={goNext}
          disabled={loading}
          className="flex items-center gap-2 rounded-lg bg-[#2563eb] px-[26px] py-[11px] text-sm font-semibold text-white shadow-[0_2px_6px_rgba(37,99,235,.35)] hover:bg-[#1d4ed8] disabled:cursor-not-allowed disabled:opacity-50"
        >
          Continue to Story <span>→</span>
        </button>
      </div>
    </div>
  );
}

export function DataChartScreen() {
  const { result, currentStep, goBack } = useWizardStore();
  if (!result) return <EmptyState onBack={goBack} />;
  return currentStep === "chart" ? <ChartStep /> : <DataStep />;
}
