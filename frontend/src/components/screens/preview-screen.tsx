"use client";

import { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { DEMO_RENDERS } from "@/lib/demo-renders";
import {
  findMatchingPreGeneratedRender,
  resolveRenderStrategy,
} from "@/lib/render-policy";
import { cn } from "@/lib/utils";
import type { PipelineResult, VisualRegion } from "@/lib/types";
import { useWizardStore } from "@/store/wizard-store";
import { matchScore } from "@/components/screens/story-layout-screen";

function EmptyState({ onBack }: { onBack: () => void }) {
  return (
    <div className="mx-auto flex max-w-[1040px] items-center justify-between px-10 py-10">
      <p className="text-sm text-gray-500">No scaffold yet.</p>
      <button type="button" onClick={onBack} className="text-sm text-gray-500 hover:text-gray-700">
        Back
      </button>
    </div>
  );
}

function TreemapOutline() {
  return (
    <svg viewBox="0 0 132 82" className="h-[124px] w-[200px] opacity-50" aria-hidden>
      <rect x="0" y="0" width="64" height="46" fill="none" stroke="#2563eb" />
      <rect x="0" y="48" width="64" height="34" fill="none" stroke="#2563eb" />
      <rect x="66" y="0" width="30" height="47" fill="none" stroke="#2563eb" />
      <rect x="98" y="0" width="19" height="47" fill="none" stroke="#2563eb" />
      <rect x="119" y="0" width="13" height="47" fill="none" stroke="#2563eb" />
      <rect x="66" y="49" width="18" height="33" fill="none" stroke="#2563eb" />
      <rect x="86" y="49" width="15" height="33" fill="none" stroke="#2563eb" />
      <rect x="103" y="49" width="12" height="33" fill="none" stroke="#2563eb" />
      <rect x="117" y="49" width="15" height="33" fill="none" stroke="#2563eb" />
    </svg>
  );
}

// ---- Paper scaffold ------------------------------------------------------

function CropMarks({ children }: { children: React.ReactNode }) {
  return (
    <div className="relative w-[588px] p-3.5">
      <div className="absolute top-0 left-0 h-3.5 w-3.5 border-r border-b border-gray-400 opacity-60" />
      <div className="absolute top-0 right-0 h-3.5 w-3.5 border-b border-l border-gray-400 opacity-60" />
      <div className="absolute bottom-0 left-0 h-3.5 w-3.5 border-t border-r border-gray-400 opacity-60" />
      <div className="absolute right-0 bottom-0 h-3.5 w-3.5 border-t border-l border-gray-400 opacity-60" />
      {children}
    </div>
  );
}

function ProofSheet({ result, dim }: { result: PipelineResult; dim: boolean }) {
  const byRole = (role: VisualRegion["role"]) => result.scaffold.regions.find((r) => r.role === role);
  const headline = byRole("headline");
  const kpi = byRole("kpi");
  const chartRegion = byRole("chart");
  const contextRegion = byRole("context");
  const actionRegion = byRole("action");
  const sourceRegion = byRole("source");
  const chart = result.chartSubtypes.find((c) => c.id === result.selectedChartSubtypeId);

  // Real data only carries one combined KPI region — split on the same
  // separators the pipeline uses to join multiple facts, so the 3-up strip
  // below reflects whatever the pipeline actually bound (never invented values).
  const kpiParts = (kpi?.assignedContent ?? "")
    .split(/[·,]/)
    .map((s) => s.trim())
    .filter(Boolean);

  return (
    <div
      className={cn(
        "flex h-[648px] flex-col gap-[13px] bg-white p-[34px] shadow-[0_22px_48px_rgba(17,24,39,.16),0_4px_10px_rgba(17,24,39,.08)]",
        dim && "opacity-35 grayscale",
      )}
    >
      <div className="flex flex-col gap-1 border border-[rgba(23,37,84,.3)] px-[15px] py-[13px]">
        <div className="flex justify-between">
          <span className="text-[8.5px] font-semibold tracking-[0.18em] text-[#1d4ed8]">HEADLINE</span>
          <span className="text-[8.5px] tracking-[0.1em] text-gray-400">
            {headline?.sizeHint?.toUpperCase() ?? ""}
          </span>
        </div>
        <span className="font-serif text-base font-semibold text-[#172554]">
          {headline?.assignedContent || "—"}
        </span>
      </div>

      {kpiParts.length > 1 ? (
        <div className="grid grid-cols-3 gap-[11px]">
          {kpiParts.slice(0, 3).map((p, i) => (
            <div key={i} className="flex flex-col gap-[3px] border border-[rgba(23,37,84,.25)] px-3 py-2.5">
              <span className="text-[8.5px] font-semibold tracking-[0.18em] text-[#1d4ed8]">KPI {i + 1}</span>
              <span className="text-xs text-gray-600">{p}</span>
            </div>
          ))}
        </div>
      ) : kpiParts.length === 1 ? (
        <div className="flex flex-col gap-[3px] border border-[rgba(23,37,84,.25)] px-3 py-2.5">
          <span className="text-[8.5px] font-semibold tracking-[0.18em] text-[#1d4ed8]">KPI</span>
          <span className="text-xs text-gray-600">{kpiParts[0]}</span>
        </div>
      ) : null}

      <div className="grid flex-1 grid-cols-[1.5fr_1fr] gap-[11px]">
        <div className="flex flex-col gap-1.5 border border-[#2563eb] bg-[repeating-linear-gradient(45deg,rgba(37,99,235,.05)_0,rgba(37,99,235,.05)_5px,transparent_5px,transparent_11px)] px-[15px] py-[13px]">
          <div className="flex justify-between">
            <span className="text-[8.5px] font-semibold tracking-[0.18em] text-[#1d4ed8]">
              CHART{chart ? ` · ${chart.label.toUpperCase()}` : ""}
            </span>
            <span className="text-[8.5px] tracking-[0.1em] text-gray-400">
              {chartRegion?.sizeHint?.toUpperCase() ?? ""}
            </span>
          </div>
          <span className="text-[11.5px] text-gray-600">{chartRegion?.assignedContent || "—"}</span>
          <div className="flex flex-1 items-center justify-center">
            <TreemapOutline />
          </div>
        </div>
        <div className="flex flex-col gap-[11px]">
          <div className="flex flex-1 flex-col gap-1 border border-[rgba(23,37,84,.25)] px-[15px] py-[13px]">
            <span className="text-[8.5px] font-semibold tracking-[0.18em] text-[#1d4ed8]">CONTEXT</span>
            <span className="text-[11.5px] leading-[1.5] text-gray-600">
              {contextRegion?.assignedContent || "—"}
            </span>
          </div>
          <div className="flex flex-1 flex-col gap-1 border border-[rgba(23,37,84,.25)] px-[15px] py-[13px]">
            <span className="text-[8.5px] font-semibold tracking-[0.18em] text-[#1d4ed8]">ACTION</span>
            <span className="text-[11.5px] leading-[1.5] text-gray-600">
              {actionRegion?.assignedContent || "—"}
            </span>
          </div>
        </div>
      </div>

      <div className="flex items-center justify-between border border-[rgba(23,37,84,.2)] px-[15px] py-2">
        <span className="text-[8.5px] font-semibold tracking-[0.18em] text-[#1d4ed8]">SOURCE / FOOTER</span>
        <span className="text-[10.5px] text-gray-500">{sourceRegion?.assignedContent || "—"}</span>
      </div>
    </div>
  );
}

// ---- Inspector / rendering progress --------------------------------------

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between">
      <span className="text-[12.5px] text-gray-500">{label}</span>
      <span className="text-[12.5px] font-semibold text-gray-900">{value}</span>
    </div>
  );
}

function InspectorCard({
  chartLabel,
  frameworkLabel,
  variantLabel,
  verified,
  total,
  warnings,
}: {
  chartLabel: string;
  frameworkLabel: string;
  variantLabel: string;
  verified: number;
  total: number;
  warnings: string[];
}) {
  return (
    <div className="overflow-hidden rounded-[10px] border border-[#e5e7eb] bg-white shadow-[0_1px_3px_rgba(17,24,39,.05)]">
      <div className="border-b border-[#f3f4f6] px-5 py-[13px]">
        <span className="font-serif text-[15px] font-semibold text-[#172554]">Preview inspector</span>
      </div>
      <div className="flex flex-col gap-[13px] px-5 py-[18px]">
        <Row label="Chart" value={chartLabel} />
        <Row label="Framework" value={frameworkLabel} />
        <Row label="Variant" value={variantLabel} />
        <div className="flex items-center justify-between">
          <span className="text-[12.5px] text-gray-500">Data status</span>
          <span className="flex items-center gap-1.5 text-[12.5px] font-semibold text-[#047857]">
            <span className="h-1.5 w-1.5 rounded-full bg-[#059669]" />
            {verified}/{total} sources verified
          </span>
        </div>
        <div className="flex flex-col gap-1.5 border-t border-[#f3f4f6] pt-3">
          <span className="text-[10px] font-semibold tracking-[0.12em] text-gray-400 uppercase">
            Unresolved warnings
          </span>
          {warnings.length === 0 && <span className="text-[12.5px] text-emerald-600">None</span>}
          {warnings.map((w) => (
            <div key={w} className="flex gap-2 rounded-lg bg-[#fef3c7] px-3 py-2.5">
              <span className="text-xs font-bold text-[#92400e]">!</span>
              <span className="text-xs leading-[1.45] text-[#92400e]">{w}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

// Fixed early stages tick at these elapsed offsets; Decorate/Render have no
// real signal from the API (one opaque call), so they're approximated off a
// typical total. ponytail: time-based approximation, not real progress —
// upgrade to streaming stage events from the runner if that ever exists.
const FIXED_STAGES = [
  { key: "parse", label: "Parse", at: 1_000 },
  { key: "retrieve", label: "Retrieve", at: 3_000 },
  { key: "match", label: "Match", at: 5_000 },
  { key: "bind", label: "Bind", at: 8_000 },
];
const ESTIMATE_MS = 210_000;
const DECORATE_END_MS = ESTIMATE_MS * 0.85;

function formatMMSS(ms: number) {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const m = Math.floor(totalSec / 60);
  const s = totalSec % 60;
  return `${m}:${s.toString().padStart(2, "0")}`;
}

// startedAt lives in the store, so remounting this screen mid-render (user
// visits Chart/Story/Layout and comes back) resumes at the true elapsed time.
function useRenderElapsed(startedAt: number | null) {
  const [elapsedMs, setElapsedMs] = useState(() => (startedAt ? Date.now() - startedAt : 0));
  useEffect(() => {
    if (!startedAt) return;
    const tick = () => setElapsedMs(Date.now() - startedAt);
    // Defer the first tick instead of calling setState synchronously in the
    // effect body — the interval then keeps it current every 500ms.
    const kickoff = setTimeout(tick, 0);
    const id = setInterval(tick, 500);
    return () => {
      clearTimeout(kickoff);
      clearInterval(id);
    };
  }, [startedAt]);
  return startedAt ? elapsedMs : 0;
}

function StageRow({
  label,
  state,
  time,
}: {
  label: string;
  state: "done" | "active" | "pending";
  time?: string;
}) {
  return (
    <div className={cn("flex items-center gap-3 py-2", state === "pending" && "opacity-45")}>
      {state === "done" && (
        <span className="flex h-[21px] w-[21px] shrink-0 items-center justify-center rounded-full bg-[#059669] text-[10px] font-bold text-white">
          ✓
        </span>
      )}
      {state === "active" && (
        <span className="flex h-[21px] w-[21px] shrink-0 items-center justify-center rounded-full border-2 border-[#2563eb] bg-[#eff6ff]">
          <span className="h-[7px] w-[7px] animate-pulse rounded-full bg-[#2563eb]" />
        </span>
      )}
      {state === "pending" && <span className="h-[21px] w-[21px] shrink-0 rounded-full border-2 border-gray-300" />}
      <span className={cn("text-[13px]", state === "active" ? "font-bold text-[#1d4ed8]" : "font-semibold text-gray-900")}>
        {label}
      </span>
      {time && (
        <span className={cn("ml-auto text-[11px] tabular-nums", state === "active" ? "text-[#1d4ed8]" : "text-gray-400")}>
          {time}
        </span>
      )}
    </div>
  );
}

function RenderProgressCard({ elapsedMs }: { elapsedMs: number }) {
  return (
    <div className="overflow-hidden rounded-[10px] border border-[#bfdbfe] bg-white shadow-[0_10px_32px_rgba(37,99,235,.15)]">
      <div className="h-[3px] bg-[#eef0f2]">
        <div
          className="h-full bg-gradient-to-r from-[#2563eb] to-[#60a5fa]"
          style={{ width: `${Math.min(100, (elapsedMs / ESTIMATE_MS) * 100)}%` }}
        />
      </div>
      <div className="flex flex-col gap-5 p-6">
        <div className="flex items-center gap-3.5">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full border border-[#dbeafe] bg-[#eff6ff]">
            <Loader2 className="h-5 w-5 animate-spin text-[#2563eb]" />
          </div>
          <div className="flex flex-col gap-0.5">
            <span className="font-serif text-lg font-semibold text-[#172554]">Rendering your infographic…</span>
            <span className="text-[12.5px] text-gray-500">
              This takes a few minutes. Keep this tab open — it will appear here.
            </span>
          </div>
        </div>
        <div className="flex flex-col">
          {FIXED_STAGES.map((stage) => (
            <StageRow
              key={stage.key}
              label={stage.label}
              state={elapsedMs >= stage.at ? "done" : "pending"}
              time={elapsedMs >= stage.at ? formatMMSS(stage.at) : undefined}
            />
          ))}
          <StageRow
            label="Decorate — language model at work…"
            state={elapsedMs < 8_000 ? "pending" : elapsedMs < DECORATE_END_MS ? "active" : "done"}
            time={elapsedMs >= 8_000 ? formatMMSS(elapsedMs) : undefined}
          />
          <StageRow label="Render final SVG" state={elapsedMs >= DECORATE_END_MS ? "active" : "pending"} />
        </div>
        <div className="flex items-center justify-between border-t border-[#f3f4f6] pt-3.5">
          <span className="text-xs text-gray-500">
            Elapsed <span className="font-bold text-gray-900 tabular-nums">{formatMMSS(elapsedMs)}</span> ·
            typically 3–4 min
          </span>
          <span className="text-[11.5px] text-gray-400">Facts stay fixed — only decoration is generated</span>
        </div>
      </div>
    </div>
  );
}

// url like ".../<slug>/infographic.svg" or ".../<slug>/decorated.png" -> "<slug>"
function slugFromRenderUrl(url: string): string {
  const parts = url.split("/").filter(Boolean);
  return parts[parts.length - 2] || "infographic";
}

export function PreviewScreen() {
  const {
    result,
    goBack,
    selectVariant,
    loading,
    renderInfographic,
    rendering,
    renderUrl,
    decoratedUrl,
    renderStartedAt,
    error,
    request,
    liveGenerationEnabled,
    setLiveGenerationEnabled,
  } = useWizardStore();
  const [approvedClicked, setApprovedClicked] = useState(false);
  // a finished or in-flight render implies the preview was approved
  const approved = approvedClicked || Boolean(renderUrl) || rendering;
  const elapsedMs = useRenderElapsed(renderStartedAt);
  // Final result is the decorated image; the plain SVG shows only when no decoration exists.
  const displayedUrl = decoratedUrl ?? renderUrl;
  const slug = renderUrl ? slugFromRenderUrl(renderUrl) : "infographic";

  if (!result) return <EmptyState onBack={goBack} />;

  const chart = result.chartSubtypes.find((c) => c.id === result.selectedChartSubtypeId);
  const framework = result.frameworks.find((f) => f.id === result.selectedFrameworkId);
  const variant = result.variants.find((v) => v.id === result.selectedVariantId);
  const verified = result.dataLayers.filter((d) => d.status === "verified").length;
  const total = result.dataLayers.length;
  const preGeneratedRender = findMatchingPreGeneratedRender(request, result, DEMO_RENDERS);
  const renderStrategy = resolveRenderStrategy(
    liveGenerationEnabled,
    Boolean(preGeneratedRender),
  );
  const renderBlocked = renderStrategy === "blocked";
  const renderButtonLabel = liveGenerationEnabled
    ? renderUrl
      ? "Re-render live infographic"
      : "Generate live infographic"
    : renderBlocked
      ? "No pre-generated result available"
      : renderUrl
        ? "Reload pre-generated infographic"
        : "Show pre-generated infographic";

  return (
    <div className="mx-auto grid max-w-[1240px] grid-cols-[1.3fr_1fr] items-start gap-9 px-10 pt-[38px] pb-14">
      <div className="flex flex-col gap-4">
        <div className="flex items-center gap-[18px]">
          <span className="font-serif text-[60px] leading-none font-light text-[#172554] opacity-[0.14]">
            06
          </span>
          <div className="flex flex-col gap-1">
            <h1 className="font-serif text-[29px] font-semibold tracking-[-0.01em] text-[#172554]">
              {rendering ? "On the press" : renderUrl ? "Final infographic" : "Proof sheet"}
            </h1>
            <p className="text-[13px] text-gray-500">
              {rendering
                ? "Scaffold is locked while the infographic is decorated and set"
                : renderUrl
                  ? `Rendered · ${framework?.name ?? "—"} / ${variant?.label ?? "—"}`
                  : `Layout scaffold · ${framework?.name ?? "—"} / ${variant?.label ?? "—"} · bound regions`}
            </p>
          </div>
        </div>

        {renderUrl && !rendering && (
          <div className="rounded-xl border border-[#bfdbfe] bg-white p-4">
            <div className="mb-2 flex items-center justify-between">
              <span className="font-serif text-[15px] font-semibold text-[#172554]">Rendered infographic</span>
              <a
                href={displayedUrl ?? renderUrl}
                target="_blank"
                rel="noreferrer"
                className="text-xs font-semibold text-[#1d4ed8] underline"
              >
                Open full size
              </a>
            </div>
            {/* eslint-disable-next-line @next/next/no-img-element -- runtime-generated image, next/image can't optimize it */}
            <img src={displayedUrl ?? renderUrl} alt="Rendered infographic" className="w-full rounded-lg" />
            <div className="mt-3 flex gap-2.5">
              {decoratedUrl && (
                <a
                  href={decoratedUrl}
                  download={`riskscribe-${slug}.png`}
                  className="rounded-lg border border-[#d1d5db] bg-white px-3.5 py-2 text-[12.5px] font-semibold text-[#172554] hover:bg-[#f3f4f6]"
                >
                  Download PNG
                </a>
              )}
              <a
                href={renderUrl}
                download={`riskscribe-${slug}.svg`}
                className="rounded-lg border border-[#d1d5db] bg-white px-3.5 py-2 text-[12.5px] font-semibold text-[#172554] hover:bg-[#f3f4f6]"
              >
                Download SVG
              </a>
            </div>
          </div>
        )}

        {/* once a render exists the scaffold has served its purpose — show only the infographic */}
        {(!renderUrl || rendering) && (
          <div className="relative">
            <CropMarks>
              <ProofSheet result={result} dim={rendering} />
            </CropMarks>
            {rendering && (
              <div className="pointer-events-none absolute inset-3.5 flex items-center justify-center">
                <div className="flex items-center gap-2.5 rounded-full bg-[#172554] px-[18px] py-2.5 text-[12.5px] font-semibold text-[#eff6ff] shadow-[0_10px_28px_rgba(23,37,84,.4)]">
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-[#93c5fd]" />
                  Scaffold locked during render
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      <div className="mt-[76px] flex flex-col gap-4">
        {rendering ? (
          <>
            <RenderProgressCard elapsedMs={elapsedMs} />
            <div className="flex flex-col gap-2.5 opacity-50">
              <div className="flex items-center justify-center gap-2.5 rounded-lg bg-[#f3f4f6] px-4 py-3.5 text-sm font-bold text-gray-400">
                <Loader2 className="h-4 w-4 animate-spin text-gray-400" />
                Rendering…
              </div>
              <div className="rounded-lg border border-[#f3f4f6] px-4 py-2.5 text-center text-[12.5px] font-semibold text-gray-300">
                Regenerate binding
              </div>
            </div>
          </>
        ) : (
          <>
            <div
              className={cn(
                "rounded-[10px] border bg-white p-5 shadow-[0_1px_3px_rgba(17,24,39,.05)]",
                liveGenerationEnabled ? "border-[#93c5fd]" : "border-[#e5e7eb]",
              )}
            >
              <div className="flex items-start justify-between gap-4">
                <div className="flex flex-col gap-1">
                  <span className="font-serif text-[15px] font-semibold text-[#172554]">
                    Real-time generation
                  </span>
                  <span className="text-[12.5px] font-semibold text-gray-600">
                    {liveGenerationEnabled ? "On — generate and decorate now" : "Off — presentation mode"}
                  </span>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={liveGenerationEnabled}
                  aria-label="Real-time infographic generation"
                  onClick={() => setLiveGenerationEnabled(!liveGenerationEnabled)}
                  disabled={rendering}
                  className={cn(
                    "relative h-6 w-11 shrink-0 rounded-full transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#2563eb] disabled:cursor-not-allowed disabled:opacity-50",
                    liveGenerationEnabled ? "bg-[#2563eb]" : "bg-gray-300",
                  )}
                >
                  <span
                    className={cn(
                      "absolute top-[3px] left-[3px] h-[18px] w-[18px] rounded-full bg-white shadow-sm transition-transform",
                      liveGenerationEnabled && "translate-x-5",
                    )}
                  />
                </button>
              </div>
              <p className="mt-3 border-t border-[#f3f4f6] pt-3 text-[11.5px] leading-[1.5] text-gray-500">
                {liveGenerationEnabled
                  ? "Runs the renderer and the decoration step on demand. Keep this tab open for about 3–4 minutes."
                  : preGeneratedRender
                    ? "Uses the matching pre-generated result and makes no live generation call."
                    : "No matching pre-generated result is available. Turn this on to create one now."}
              </p>
            </div>
            <InspectorCard
              chartLabel={chart ? `${chart.label} · score ${chart.score}` : "—"}
              frameworkLabel={framework ? `${framework.name} · ${matchScore(framework.distance)}% match` : "—"}
              variantLabel={variant ? `${variant.label} · ${matchScore(variant.distance)}% match` : "—"}
              verified={verified}
              total={total}
              warnings={result.scaffold.warnings}
            />
            <div className="flex flex-col gap-2.5">
              {approved ? (
                <>
                  <div className="flex items-center justify-center gap-2 rounded-lg border border-[#a7f3d0] bg-[#ecfdf5] px-4 py-2.5 text-[13.5px] font-bold text-[#047857]">
                    Approved ✓
                  </div>
                  <button
                    type="button"
                    onClick={renderInfographic}
                    disabled={loading || renderBlocked}
                    className="flex items-center justify-center gap-2 rounded-lg bg-[#2563eb] px-4 py-[13px] text-[14.5px] font-bold text-white shadow-[0_2px_8px_rgba(37,99,235,.4)] hover:bg-[#1d4ed8] disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {renderButtonLabel}
                  </button>
                  <p className="text-center text-[11.5px] text-gray-400">
                    {liveGenerationEnabled
                      ? "Live rendering includes the LLM decoration step."
                      : renderBlocked
                        ? "Enable real-time generation to continue."
                        : "Presentation mode uses the pre-generated decorated result."}
                  </p>
                  {error && <p className="text-center text-xs text-red-600">{error}</p>}
                </>
              ) : (
                <button
                  type="button"
                  onClick={() => setApprovedClicked(true)}
                  className="flex items-center justify-center gap-2 rounded-lg bg-[#2563eb] px-4 py-[13px] text-[14.5px] font-bold text-white shadow-[0_2px_8px_rgba(37,99,235,.4)] hover:bg-[#1d4ed8]"
                >
                  Approve preview
                </button>
              )}
              <button
                type="button"
                onClick={() => selectVariant(result.selectedVariantId)}
                disabled={loading}
                className="rounded-lg border border-[#e5e7eb] px-4 py-2.5 text-center text-[12.5px] font-semibold text-gray-600 hover:bg-[#f3f4f6] disabled:cursor-not-allowed disabled:opacity-50"
              >
                Regenerate binding
              </button>
              <button
                type="button"
                onClick={goBack}
                className="text-center text-[12.5px] font-semibold text-gray-400 hover:text-gray-600"
              >
                Back
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
