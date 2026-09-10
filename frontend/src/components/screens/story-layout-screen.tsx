"use client";

import { useState } from "react";
import { cn, withBase } from "@/lib/utils";
import type { FrameworkCandidate, StoryRole, VariantCandidate } from "@/lib/types";
import { useWizardStore } from "@/store/wizard-store";
import { ImagePopup } from "@/components/layout/image-popup";

function EmptyState({ onBack }: { onBack: () => void }) {
  return (
    <div className="mx-auto flex max-w-[1040px] items-center justify-between px-10 py-10">
      <p className="text-sm text-gray-500">No data yet.</p>
      <button type="button" onClick={onBack} className="text-sm text-gray-500 hover:text-gray-700">
        Back
      </button>
    </div>
  );
}

const plain = "border border-[rgba(23,37,84,.25)]";
const hatch =
  "border border-[#2563eb] bg-[repeating-linear-gradient(45deg,rgba(37,99,235,.18)_0,rgba(37,99,235,.18)_3px,transparent_3px,transparent_7px)]";

// Gower distances are in [0,1], lower = better. Show an intuitive match score instead.
export function matchScore(distance: number) {
  return Math.round((1 - distance) * 100);
}

// ---- Story step (folio 04) ----------------------------------------------

function RoleRow({ role, last }: { role: StoryRole; last: boolean }) {
  const ok = role.status === "bound";
  const contentItems = role.contentItems?.length ? role.contentItems : role.content ? [role.content] : [];
  return (
    <div className={cn("flex flex-col gap-[7px] px-[18px] py-[15px]", !last && "border-b border-[#f3f4f6]")}>
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-baseline gap-[9px]">
          <span className="font-mono text-[11.5px] font-semibold text-[#1d4ed8]">{role.id}</span>
          <span className="text-[11.5px] text-gray-400">{role.job}</span>
        </div>
        <span
          className={cn(
            "shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold",
            ok ? "bg-[#ecfdf5] text-[#047857]" : "bg-[#fef3c7] text-[#92400e]",
          )}
        >
          {ok ? "OK" : role.status.replace(/_/g, " ").toUpperCase()}
        </span>
      </div>
      {contentItems.length ? (
        <>
          {contentItems.length === 1 ? (
            <p className="text-[13px] leading-[1.45] text-gray-900">{contentItems[0]}</p>
          ) : (
            <ul className="flex flex-col gap-1.5">
              {contentItems.map((item, index) => (
                <li key={`${role.id}-${index}`} className="flex gap-2 text-[13px] leading-[1.45] text-gray-900">
                  <span
                    aria-hidden="true"
                    className={cn(
                      "mt-[7px] h-1.5 w-1.5 shrink-0",
                      role.id === "action" ? "rounded-[2px] bg-[#047857]" : "rounded-full bg-[#2563eb]",
                    )}
                  />
                  <span>{item}</span>
                </li>
              ))}
            </ul>
          )}
          <div className="flex items-center gap-1.5">
            {role.blockTypes.map((bt, i) => (
              <span
                key={`${bt}-${i}`}
                className="rounded border border-[#dbeafe] bg-[#eff6ff] px-2 py-0.5 text-[10px] font-semibold text-[#1d4ed8]"
              >
                {bt}
              </span>
            ))}
            {role.detail && <span className="ml-auto text-[10.5px] text-gray-400">{role.detail}</span>}
          </div>
        </>
      ) : (
        <p className="text-[13px] leading-[1.45] text-gray-400 italic">{role.detail ?? "Not available"}</p>
      )}
    </div>
  );
}

function StoryStep() {
  const { result, goNext } = useWizardStore();
  if (!result) return null;

  return (
    <div className="mx-auto flex max-w-[760px] flex-col gap-5 px-10 pt-[38px] pb-[52px]">
      <div className="flex items-center gap-[18px]">
        <span className="font-serif text-[60px] leading-none font-light text-[#172554] opacity-[0.14]">
          04
        </span>
        <div className="flex flex-col gap-1">
          <h1 className="font-serif text-[29px] font-semibold tracking-[-0.01em] text-[#172554]">
            Story profile
          </h1>
          <p className="text-[13px] text-gray-500">
            Five-role binding, read-only — from the pipeline&apos;s story spec.
          </p>
        </div>
      </div>
      <div className="cv-perforation" />
      <div className="flex items-baseline gap-2.5">
        <h2 className="font-serif text-[17px] font-semibold text-[#172554]">Story binding</h2>
        <span className="rounded-full bg-[#f3f4f6] px-2.5 py-0.5 text-[9.5px] font-semibold tracking-[0.1em] text-gray-500">
          READ-ONLY · FROM PIPELINE
        </span>
      </div>
      <div className="overflow-hidden rounded-[10px] border border-[#e5e7eb] bg-white shadow-[0_1px_3px_rgba(17,24,39,.05)]">
        {result.storyRoles.map((role, i) => (
          <RoleRow key={role.id} role={role} last={i === result.storyRoles.length - 1} />
        ))}
      </div>
      <div className="flex items-center justify-end">
        <button
          type="button"
          onClick={goNext}
          className="flex items-center gap-2 rounded-lg bg-[#2563eb] px-[26px] py-[11px] text-sm font-semibold text-white shadow-[0_2px_6px_rgba(37,99,235,.35)] hover:bg-[#1d4ed8]"
        >
          Continue to Layout <span>→</span>
        </button>
      </div>
    </div>
  );
}

// ---- Layout step (folio 05) ----------------------------------------------

function FrameworkSilhouette({ silhouette }: { silhouette: FrameworkCandidate["silhouette"] }) {
  const box =
    "flex h-[120px] w-[92px] shrink-0 flex-col gap-1 rounded-[3px] border border-[rgba(23,37,84,.3)] bg-white p-2";
  if (silhouette === "editorial-split") {
    return (
      <div className={box}>
        <div className="h-[13px] shrink-0 rounded-[1px] border border-[rgba(23,37,84,.35)]" />
        <div className="flex gap-[3px]">
          <div className={cn(plain, "h-[9px] flex-1")} />
          <div className={cn(plain, "h-[9px] flex-1")} />
          <div className={cn(plain, "h-[9px] flex-1")} />
        </div>
        <div className="flex flex-1 gap-[3px]">
          <div className={cn(hatch, "flex-[1.6]")} />
          <div className="flex flex-1 flex-col gap-[3px]">
            <div className={cn(plain, "flex-1")} />
            <div className={cn(plain, "flex-1")} />
          </div>
        </div>
        <div className="h-[7px] shrink-0 border border-[rgba(23,37,84,.2)]" />
      </div>
    );
  }
  if (silhouette === "visual-block") {
    return (
      <div className={box}>
        <div className="h-[13px] shrink-0 rounded-[1px] border border-[rgba(23,37,84,.35)]" />
        <div className="flex flex-1 gap-[3px]">
          <div className={cn(hatch, "flex-1")} />
          <div className={cn(hatch, "flex-1")} />
        </div>
        <div className={cn(plain, "h-5 shrink-0")} />
      </div>
    );
  }
  if (silhouette === "multi-kpi") {
    return (
      <div className={box}>
        <div className="h-[13px] shrink-0 rounded-[1px] border border-[rgba(23,37,84,.35)]" />
        <div className="flex gap-[3px]">
          <div className={cn(plain, "h-6 flex-1")} />
          <div className={cn(plain, "h-6 flex-1")} />
        </div>
        <div className={cn(hatch, "flex-1")} />
        <div className="h-[7px] shrink-0 border border-[rgba(23,37,84,.2)]" />
      </div>
    );
  }
  return (
    <div className={box}>
      <div className="h-[13px] shrink-0 rounded-[1px] border border-[rgba(23,37,84,.35)]" />
      <div className="h-2 shrink-0 border border-[rgba(23,37,84,.2)]" />
      <div className="h-2 shrink-0 border border-[rgba(23,37,84,.2)]" />
      <div className="h-2 shrink-0 border border-[rgba(23,37,84,.2)]" />
      <div className={cn(plain, "flex-1")} />
    </div>
  );
}

// Framework thumbnail = the bank's medoid infographic for that framework
// (public/bank/<document_id>.jpg). Falls back to the sketch silhouette if the
// image is missing.
function FrameworkThumbnail({
  fw,
  onExpand,
}: {
  fw: FrameworkCandidate;
  onExpand: () => void;
}) {
  const [failed, setFailed] = useState(false);
  if (failed) return <FrameworkSilhouette silhouette={fw.silhouette} />;
  return (
    <button
      type="button"
      onClick={(e) => {
        e.stopPropagation();
        onExpand();
      }}
      className="h-[120px] w-[92px] shrink-0 overflow-hidden rounded-[3px] border border-[#e5e7eb] bg-white"
    >
      {/* eslint-disable-next-line @next/next/no-img-element -- static bank asset with runtime fallback */}
      <img
        src={withBase(`/bank/${fw.medoid}.jpg`)}
        alt={`${fw.name} medoid infographic`}
        className="h-full w-auto max-w-full object-contain"
        onError={() => setFailed(true)}
      />
    </button>
  );
}

function FrameworkCard({
  fw,
  selected,
  loading,
  onSelect,
}: {
  fw: FrameworkCandidate;
  selected: boolean;
  loading: boolean;
  onSelect: () => void;
}) {
  const score = matchScore(fw.distance);
  const [popupOpen, setPopupOpen] = useState(false);
  // A plain div (not <button>) — the thumbnail below is its own real <button>
  // for the popup, and buttons can't nest inside buttons.
  return (
    <>
      <div
        role="button"
        tabIndex={loading ? -1 : 0}
        aria-disabled={loading}
        aria-pressed={selected}
        onClick={selected || loading ? undefined : onSelect}
        onKeyDown={(e) => {
          if ((e.key === "Enter" || e.key === " ") && !selected && !loading) {
            e.preventDefault();
            onSelect();
          }
        }}
        className={cn(
          "relative flex gap-[18px] rounded-[10px] border bg-white p-5 text-left transition",
          loading ? "cursor-not-allowed opacity-60" : "cursor-pointer",
          selected
            ? "border-[#2563eb] shadow-[0_0_0_3px_#dbeafe,0_8px_24px_rgba(37,99,235,.14)]"
            : "border-[#e5e7eb] shadow-[0_1px_3px_rgba(17,24,39,.05)] hover:border-[#2563eb] hover:shadow-[0_6px_18px_rgba(17,24,39,.09)]",
        )}
      >
        {selected && (
          <span className="absolute top-3.5 right-3.5 rotate-2 rounded border-[1.5px] border-[#1d4ed8] bg-white px-2.5 py-[3px] font-serif text-[9.5px] font-semibold tracking-[0.14em] text-[#1d4ed8]">
            DEFAULT ✓
          </span>
        )}
        <FrameworkThumbnail fw={fw} onExpand={() => setPopupOpen(true)} />
        <div className="flex min-w-0 flex-1 flex-col gap-2">
          <span className={cn("font-serif text-[19px] font-semibold text-[#172554]", selected && "pr-[72px]")}>
            {fw.name}
          </span>
          <div className="flex flex-col gap-1">
            <div className="flex items-baseline justify-between">
              <span className="text-[10px] font-semibold tracking-[0.1em] text-gray-400 uppercase">
                Structural match
              </span>
              <span
                className={cn(
                  "text-[13.5px] font-bold tabular-nums",
                  selected ? "text-[#2563eb]" : "text-gray-600",
                )}
              >
                {score}%
              </span>
            </div>
            <div className="h-[3px] rounded-full bg-[#eef0f2]">
              <div
                className={cn("h-full rounded-full", selected ? "bg-[#2563eb]" : "bg-gray-400")}
                style={{ width: `${score}%` }}
              />
            </div>
          </div>
          <div className="flex flex-col gap-1 text-[11.5px] text-gray-500">
            <span>
              <span className="font-bold text-gray-900">{fw.members}</span> members
            </span>
            <span className="truncate">
              medoid: <span className="font-mono text-[10.5px] text-gray-600">{fw.medoid}</span>
            </span>
          </div>
        </div>
      </div>
      {popupOpen && (
        <ImagePopup
          src={withBase(`/bank/${fw.medoid}.jpg`)}
          caption={`medoid: ${fw.medoid}`}
          onClose={() => setPopupOpen(false)}
        />
      )}
    </>
  );
}

function VariantSilhouette({ silhouette }: { silhouette: VariantCandidate["silhouette"] }) {
  const box =
    "flex h-[162px] w-[124px] shrink-0 flex-col gap-[5px] rounded-[3px] border border-[rgba(23,37,84,.3)] bg-white p-2.5 shadow-[0_2px_8px_rgba(17,24,39,.08)]";
  if (silhouette === "figure-dominant") {
    return (
      <div className={box}>
        <div className="h-[17px] shrink-0 rounded-[1px] border border-[rgba(23,37,84,.35)]" />
        <div className="flex gap-1">
          <div className={cn(plain, "h-3 flex-1")} />
          <div className={cn(plain, "h-3 flex-1")} />
          <div className={cn(plain, "h-3 flex-1")} />
        </div>
        <div className="flex flex-1 gap-1">
          <div className={cn(hatch, "flex-[1.6]")} />
          <div className="flex flex-1 flex-col gap-1">
            <div className={cn(plain, "flex-1")} />
            <div className={cn(plain, "flex-1")} />
          </div>
        </div>
        <div className="h-[9px] shrink-0 border border-[rgba(23,37,84,.2)]" />
      </div>
    );
  }
  return (
    <div className={box}>
      <div className="h-[17px] shrink-0 rounded-[1px] border border-[rgba(23,37,84,.35)]" />
      <div className={cn(plain, "h-[30px] shrink-0")} />
      <div className="flex flex-1 gap-1">
        <div className="flex flex-1 flex-col gap-1">
          <div className={cn(plain, "flex-1")} />
          <div className={cn(plain, "flex-1")} />
        </div>
        <div className={cn(hatch, "flex-1")} />
      </div>
      <div className="h-[9px] shrink-0 border border-[rgba(23,37,84,.2)]" />
    </div>
  );
}

// Representative infographic per variant — the bank member closest to the
// framework medoid within that variant (from layoutbank_variant_assignments.csv,
// the frozen bank). Keyed by VariantCandidate.id ("<frameworkId>-<variantIdWithinFramework>").
const VARIANT_REPRESENTATIVE: Record<string, string> = {
  "0-0": "111_emergency-events-can-impact-indoor-air-quality-jpg",
  "0-1": "274_nidcd-multimedia-como-cuidar-la-voz",
  "0-2": "299_prepare-for-power-outage",
  "1-0": "017_5-asthma-in-kids-infographic-steps-to-take-0",
  "1-1": "087_caregivers-infographic-not-alone",
  "2-0": "413_wind-impacts-cat-4",
  "2-1": "171_gather-important-documents-english",
  "3-0": "041_Mammogram_0818",
  "3-1": "184_healthbenefitsofpaadults16x9",
};

function VariantThumbnail({
  v,
  onExpand,
}: {
  v: VariantCandidate;
  onExpand: () => void;
}) {
  const [failed, setFailed] = useState(false);
  const documentId = VARIANT_REPRESENTATIVE[v.id];
  if (!documentId || failed) return <VariantSilhouette silhouette={v.silhouette} />;
  return (
    <button
      type="button"
      onClick={(e) => {
        e.stopPropagation();
        onExpand();
      }}
      className="h-[162px] w-[124px] shrink-0 overflow-hidden rounded-[3px] border border-[#e5e7eb] bg-white shadow-[0_2px_8px_rgba(17,24,39,.08)]"
    >
      {/* eslint-disable-next-line @next/next/no-img-element -- static bank asset with runtime fallback */}
      <img
        src={withBase(`/bank/${documentId}.jpg`)}
        alt={`${v.label} representative infographic`}
        className="h-full w-auto max-w-full object-contain"
        onError={() => setFailed(true)}
      />
    </button>
  );
}

function VariantCard({
  v,
  selected,
  loading,
  onSelect,
}: {
  v: VariantCandidate;
  selected: boolean;
  loading: boolean;
  onSelect: () => void;
}) {
  const score = matchScore(v.distance);
  const documentId = VARIANT_REPRESENTATIVE[v.id];
  const [popupOpen, setPopupOpen] = useState(false);
  // A plain div (not <button>) — the thumbnail below is its own real <button>
  // for the popup, and buttons can't nest inside buttons.
  return (
    <>
      <div
        role="button"
        tabIndex={loading ? -1 : 0}
        aria-disabled={loading}
        aria-pressed={selected}
        onClick={selected || loading ? undefined : onSelect}
        onKeyDown={(e) => {
          if ((e.key === "Enter" || e.key === " ") && !selected && !loading) {
            e.preventDefault();
            onSelect();
          }
        }}
        className={cn(
          "relative flex gap-[22px] rounded-[10px] border bg-white p-[26px] text-left transition",
          loading ? "cursor-not-allowed opacity-60" : "cursor-pointer",
          selected
            ? "border-[#2563eb] shadow-[0_0_0_3px_#dbeafe,0_8px_24px_rgba(37,99,235,.14)]"
            : "border-[#e5e7eb] shadow-[0_1px_3px_rgba(17,24,39,.05)] hover:border-[#2563eb] hover:shadow-[0_6px_18px_rgba(17,24,39,.09)]",
        )}
      >
        <span
          className={cn(
            "absolute top-3.5 right-3.5 rounded border-[1.5px] bg-white px-[11px] py-1 font-serif text-[10px] font-semibold tracking-[0.14em]",
            selected ? "rotate-2 border-[#1d4ed8] text-[#1d4ed8]" : "-rotate-2 border-gray-400 text-gray-500",
          )}
        >
          RANK {v.rank}
          {selected ? " ✓" : ""}
        </span>
        <VariantThumbnail v={v} onExpand={() => setPopupOpen(true)} />
        <div className="flex flex-1 flex-col gap-[9px] pr-10">
          <span className="font-serif text-xl font-semibold text-[#172554]">{v.label}</span>
          <div className="flex flex-col gap-1">
            <div className="flex items-baseline justify-between">
              <span className="text-[10px] font-semibold tracking-[0.1em] text-gray-400 uppercase">
                Match
              </span>
              <span
                className={cn("text-sm font-bold tabular-nums", selected ? "text-[#2563eb]" : "text-gray-600")}
              >
                {score}%
              </span>
            </div>
            <div className="h-[3px] rounded-full bg-[#eef0f2]">
              <div
                className={cn("h-full rounded-full", selected ? "bg-[#2563eb]" : "bg-gray-400")}
                style={{ width: `${score}%` }}
              />
            </div>
          </div>
          <div className="text-[11.5px] text-gray-500">
            <span className="font-bold text-gray-900">{v.members}</span> members
          </div>
        </div>
      </div>
      {popupOpen && documentId && (
        <ImagePopup
          src={withBase(`/bank/${documentId}.jpg`)}
          caption={documentId}
          onClose={() => setPopupOpen(false)}
        />
      )}
    </>
  );
}

function LayoutStep() {
  const { result, loading, error, selectFramework, selectVariant, goNext } = useWizardStore();
  if (!result) return null;
  const topFrameworks = [...result.frameworks].sort((a, b) => a.rank - b.rank).slice(0, 3);
  const framework = result.frameworks.find((f) => f.id === result.selectedFrameworkId);
  const sortedVariants = [...result.variants].sort((a, b) => a.rank - b.rank);

  return (
    <div className="mx-auto flex max-w-[1140px] flex-col gap-8 px-10 pt-[38px] pb-[52px]">
      <div className="flex items-center gap-[18px]">
        <span className="font-serif text-[60px] leading-none font-light text-[#172554] opacity-[0.14]">
          05
        </span>
        <div className="flex flex-col gap-1">
          <h1 className="font-serif text-[29px] font-semibold tracking-[-0.01em] text-[#172554]">
            Layout variant
          </h1>
          <p className="text-[13px] text-gray-500">
            Best structural match preselected · changing framework or variant re-runs roles and binding (~1–3 s)
          </p>
        </div>
      </div>
      <div className="cv-perforation" />

      <div className="flex flex-col gap-3">
        <div className="flex flex-col gap-0.5">
          <h2 className="font-serif text-[19px] font-semibold text-[#172554]">Select framework</h2>
          <p className="text-xs text-gray-500">
            Best structural match preselected · numeric identifiers from the pipeline
          </p>
        </div>
        <div className="grid grid-cols-3 gap-[18px]">
          {topFrameworks.map((fw) => (
            <FrameworkCard
              key={fw.id}
              fw={fw}
              selected={fw.id === result.selectedFrameworkId}
              loading={loading}
              onSelect={() => selectFramework(fw.id)}
            />
          ))}
        </div>
      </div>

      <div className="flex flex-col gap-3">
        <div className="flex flex-col gap-0.5">
          <div className="flex items-center gap-2.5">
            <h2 className="font-serif text-[19px] font-semibold text-[#172554]">Select variant</h2>
            {framework && (
              <span className="rounded-full border border-[#dbeafe] bg-[#eff6ff] px-[11px] py-[3px] text-[11px] font-semibold text-[#1d4ed8]">
                within {framework.name}
              </span>
            )}
          </div>
          <p className="text-xs text-gray-500">Rank 1 preselected · changing variant re-runs roles and binding</p>
        </div>
        {sortedVariants.length === 0 ? (
          <p className="text-sm text-gray-500">No layout variants for this framework.</p>
        ) : (
          <div className="grid grid-cols-2 gap-6">
            {sortedVariants.map((v) => (
              <VariantCard
                key={v.id}
                v={v}
                selected={v.id === result.selectedVariantId}
                loading={loading}
                onSelect={() => selectVariant(v.id)}
              />
            ))}
          </div>
        )}
      </div>

      <div className="flex items-center justify-between">
        <span className="text-xs text-gray-400">
          {error ?? "Only ranked candidates within the chosen framework are offered."}
        </span>
        <button
          type="button"
          onClick={goNext}
          disabled={loading}
          className="flex items-center gap-2 rounded-lg bg-[#2563eb] px-[26px] py-[11px] text-sm font-semibold text-white shadow-[0_2px_6px_rgba(37,99,235,.35)] hover:bg-[#1d4ed8] disabled:cursor-not-allowed disabled:opacity-50"
        >
          Continue to Preview <span>→</span>
        </button>
      </div>
    </div>
  );
}

export function StoryLayoutScreen() {
  const { result, currentStep, goBack } = useWizardStore();
  if (!result) return <EmptyState onBack={goBack} />;
  return currentStep === "layout" ? <LayoutStep /> : <StoryStep />;
}
