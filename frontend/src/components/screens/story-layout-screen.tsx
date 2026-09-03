"use client";

import { cn } from "@/lib/utils";
import type { FrameworkCandidate, StoryRole, VariantCandidate } from "@/lib/types";
import { useWizardStore } from "@/store/wizard-store";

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

const plain = "border border-[rgba(4,47,46,.25)]";
const hatch =
  "border border-[#0d9488] bg-[repeating-linear-gradient(45deg,rgba(13,148,136,.18)_0,rgba(13,148,136,.18)_3px,transparent_3px,transparent_7px)]";

// ---- Story step (folio 04) ----------------------------------------------

function RoleRow({ role, last }: { role: StoryRole; last: boolean }) {
  const ok = role.status === "bound";
  return (
    <div className={cn("flex flex-col gap-[7px] px-[18px] py-[15px]", !last && "border-b border-[#f3f4f6]")}>
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-baseline gap-[9px]">
          <span className="font-mono text-[11.5px] font-semibold text-[#0f766e]">{role.id}</span>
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
      {role.content ? (
        <>
          <p className="text-[13px] leading-[1.45] text-gray-900">{role.content}</p>
          <div className="flex items-center gap-1.5">
            {role.blockTypes.map((bt, i) => (
              <span
                key={`${bt}-${i}`}
                className="rounded border border-[#ccfbf1] bg-[#f0fdfa] px-2 py-0.5 text-[10px] font-semibold text-[#0f766e]"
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

function FrameworkSilhouette({ silhouette }: { silhouette: FrameworkCandidate["silhouette"] }) {
  const box =
    "flex h-[120px] w-[92px] shrink-0 flex-col gap-1 rounded-[3px] border border-[rgba(4,47,46,.3)] bg-white p-2";
  if (silhouette === "editorial-split") {
    return (
      <div className={box}>
        <div className="h-[13px] shrink-0 rounded-[1px] border border-[rgba(4,47,46,.35)]" />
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
        <div className="h-[7px] shrink-0 border border-[rgba(4,47,46,.2)]" />
      </div>
    );
  }
  if (silhouette === "visual-block") {
    return (
      <div className={box}>
        <div className="h-[13px] shrink-0 rounded-[1px] border border-[rgba(4,47,46,.35)]" />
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
        <div className="h-[13px] shrink-0 rounded-[1px] border border-[rgba(4,47,46,.35)]" />
        <div className="flex gap-[3px]">
          <div className={cn(plain, "h-6 flex-1")} />
          <div className={cn(plain, "h-6 flex-1")} />
        </div>
        <div className={cn(hatch, "flex-1")} />
        <div className="h-[7px] shrink-0 border border-[rgba(4,47,46,.2)]" />
      </div>
    );
  }
  return (
    <div className={box}>
      <div className="h-[13px] shrink-0 rounded-[1px] border border-[rgba(4,47,46,.35)]" />
      <div className="h-2 shrink-0 border border-[rgba(4,47,46,.2)]" />
      <div className="h-2 shrink-0 border border-[rgba(4,47,46,.2)]" />
      <div className="h-2 shrink-0 border border-[rgba(4,47,46,.2)]" />
      <div className={cn(plain, "flex-1")} />
    </div>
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
  const gaugeWidth = Math.min(100, fw.distance * 250);
  return (
    <button
      type="button"
      onClick={selected ? undefined : onSelect}
      disabled={loading}
      className={cn(
        "relative flex gap-[18px] rounded-[10px] border bg-white p-5 text-left transition disabled:cursor-not-allowed disabled:opacity-60",
        selected
          ? "border-[#0d9488] shadow-[0_0_0_3px_#ccfbf1,0_8px_24px_rgba(13,148,136,.14)]"
          : "border-[#e5e7eb] shadow-[0_1px_3px_rgba(17,24,39,.05)] hover:border-[#0d9488] hover:shadow-[0_6px_18px_rgba(17,24,39,.09)]",
      )}
    >
      {selected && (
        <span className="absolute top-3.5 right-3.5 rotate-2 rounded border-[1.5px] border-[#0f766e] bg-white px-2.5 py-[3px] font-serif text-[9.5px] font-semibold tracking-[0.14em] text-[#0f766e]">
          DEFAULT ✓
        </span>
      )}
      <FrameworkSilhouette silhouette={fw.silhouette} />
      <div className={cn("flex flex-1 flex-col gap-2", selected && "pr-[60px]")}>
        <div className="flex items-center gap-2">
          <span className="font-serif text-[19px] font-semibold text-[#042f2e]">{fw.name}</span>
          <span
            className={cn(
              "rounded-full px-2.5 py-0.5 text-[10px] font-bold",
              fw.stability === "confident" ? "bg-[#ecfdf5] text-[#047857]" : "bg-[#fef3c7] text-[#92400e]",
            )}
          >
            {fw.stability}
          </span>
        </div>
        <div className="flex flex-col gap-1">
          <div className="flex items-baseline justify-between">
            <span className="text-[10px] font-semibold tracking-[0.1em] text-gray-400 uppercase">
              Gower distance
            </span>
            <span
              className={cn(
                "text-[13.5px] font-bold tabular-nums",
                selected ? "text-[#0d9488]" : "text-gray-600",
              )}
            >
              {fw.distance.toFixed(4)}
            </span>
          </div>
          <div className="h-[3px] rounded-full bg-[#eef0f2]">
            <div
              className={cn("h-full rounded-full", selected ? "bg-[#0d9488]" : "bg-gray-400")}
              style={{ width: `${gaugeWidth}%` }}
            />
          </div>
        </div>
        <div className="flex gap-4 text-[11.5px] text-gray-500">
          <span>
            <span className="font-bold text-gray-900">{fw.members}</span> members
          </span>
          <span>
            {fw.decisiveDiff ? (
              <>
                decisive difference: <span className="font-mono text-gray-600">{fw.decisiveDiff}</span>
              </>
            ) : (
              "closest structural match"
            )}
          </span>
        </div>
      </div>
    </button>
  );
}

function StoryStep() {
  const { result, loading, error, selectFramework, goNext } = useWizardStore();
  if (!result) return null;
  const topFrameworks = [...result.frameworks].sort((a, b) => a.rank - b.rank).slice(0, 3);

  return (
    <div className="mx-auto flex max-w-[1240px] flex-col gap-5 px-10 pt-[38px] pb-[52px]">
      <div className="flex items-center gap-[18px]">
        <span className="font-serif text-[60px] leading-none font-light text-[#042f2e] opacity-[0.14]">
          04
        </span>
        <div className="flex flex-col gap-1">
          <h1 className="font-serif text-[29px] font-semibold tracking-[-0.01em] text-[#042f2e]">
            Story &amp; framework
          </h1>
          <p className="text-[13px] text-gray-500">
            Five-role binding (read-only) · framework selection re-runs variant, roles and binding (~1–3 s)
          </p>
        </div>
      </div>
      <div className="cv-perforation" />
      <div className="grid grid-cols-[1fr_1.05fr] gap-7">
        <div className="flex flex-col gap-3">
          <div className="flex items-baseline gap-2.5">
            <h2 className="font-serif text-[17px] font-semibold text-[#042f2e]">Story binding</h2>
            <span className="rounded-full bg-[#f3f4f6] px-2.5 py-0.5 text-[9.5px] font-semibold tracking-[0.1em] text-gray-500">
              READ-ONLY · FROM PIPELINE
            </span>
          </div>
          <div className="overflow-hidden rounded-[10px] border border-[#e5e7eb] bg-white shadow-[0_1px_3px_rgba(17,24,39,.05)]">
            {result.storyRoles.map((role, i) => (
              <RoleRow key={role.id} role={role} last={i === result.storyRoles.length - 1} />
            ))}
          </div>
        </div>

        <div className="flex flex-col gap-3">
          <div className="flex flex-col gap-0.5">
            <h2 className="font-serif text-[17px] font-semibold text-[#042f2e]">Select framework</h2>
            <p className="text-xs text-gray-500">
              Best Gower match preselected · numeric identifiers from the pipeline
            </p>
          </div>
          {topFrameworks.map((fw) => (
            <FrameworkCard
              key={fw.id}
              fw={fw}
              selected={fw.id === result.selectedFrameworkId}
              loading={loading}
              onSelect={() => selectFramework(fw.id)}
            />
          ))}
          <div className="mt-1 flex items-center justify-end gap-3">
            {error && <p className="text-sm text-amber-700">{error}</p>}
            <button
              type="button"
              onClick={goNext}
              disabled={loading}
              className="flex items-center gap-2 rounded-lg bg-[#0d9488] px-[26px] py-[11px] text-sm font-semibold text-white shadow-[0_2px_6px_rgba(13,148,136,.35)] hover:bg-[#0f766e] disabled:cursor-not-allowed disabled:opacity-50"
            >
              Continue to Layout <span>→</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

// ---- Layout step (folio 05) ----------------------------------------------

function VariantSilhouette({ silhouette }: { silhouette: VariantCandidate["silhouette"] }) {
  const box =
    "flex h-[162px] w-[124px] shrink-0 flex-col gap-[5px] rounded-[3px] border border-[rgba(4,47,46,.3)] bg-white p-2.5 shadow-[0_2px_8px_rgba(17,24,39,.08)]";
  if (silhouette === "figure-dominant") {
    return (
      <div className={box}>
        <div className="h-[17px] shrink-0 rounded-[1px] border border-[rgba(4,47,46,.35)]" />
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
        <div className="h-[9px] shrink-0 border border-[rgba(4,47,46,.2)]" />
      </div>
    );
  }
  return (
    <div className={box}>
      <div className="h-[17px] shrink-0 rounded-[1px] border border-[rgba(4,47,46,.35)]" />
      <div className={cn(plain, "h-[30px] shrink-0")} />
      <div className="flex flex-1 gap-1">
        <div className="flex flex-1 flex-col gap-1">
          <div className={cn(plain, "flex-1")} />
          <div className={cn(plain, "flex-1")} />
        </div>
        <div className={cn(hatch, "flex-1")} />
      </div>
      <div className="h-[9px] shrink-0 border border-[rgba(4,47,46,.2)]" />
    </div>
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
  const gaugeWidth = Math.min(100, v.distance * 250);
  return (
    <button
      type="button"
      onClick={selected ? undefined : onSelect}
      disabled={loading}
      className={cn(
        "relative flex gap-[22px] rounded-[10px] border bg-white p-[26px] text-left transition disabled:cursor-not-allowed disabled:opacity-60",
        selected
          ? "border-[#0d9488] shadow-[0_0_0_3px_#ccfbf1,0_8px_24px_rgba(13,148,136,.14)]"
          : "border-[#e5e7eb] shadow-[0_1px_3px_rgba(17,24,39,.05)] hover:border-[#0d9488] hover:shadow-[0_6px_18px_rgba(17,24,39,.09)]",
      )}
    >
      <span
        className={cn(
          "absolute top-3.5 right-3.5 rounded border-[1.5px] bg-white px-[11px] py-1 font-serif text-[10px] font-semibold tracking-[0.14em]",
          selected ? "rotate-2 border-[#0f766e] text-[#0f766e]" : "-rotate-2 border-gray-400 text-gray-500",
        )}
      >
        RANK {v.rank}
        {selected ? " ✓" : ""}
      </span>
      <VariantSilhouette silhouette={v.silhouette} />
      <div className="flex flex-1 flex-col gap-[9px] pr-10">
        <span className="font-serif text-xl font-semibold text-[#042f2e]">{v.label}</span>
        <div className="flex flex-col gap-1">
          <div className="flex items-baseline justify-between">
            <span className="text-[10px] font-semibold tracking-[0.1em] text-gray-400 uppercase">
              Distance
            </span>
            <span
              className={cn("text-sm font-bold tabular-nums", selected ? "text-[#0d9488]" : "text-gray-600")}
            >
              {v.distance.toFixed(4)}
            </span>
          </div>
          <div className="h-[3px] rounded-full bg-[#eef0f2]">
            <div
              className={cn("h-full rounded-full", selected ? "bg-[#0d9488]" : "bg-gray-400")}
              style={{ width: `${gaugeWidth}%` }}
            />
          </div>
        </div>
        <div className="text-[11.5px] text-gray-500">
          <span className="font-bold text-gray-900">{v.members}</span> members
        </div>
      </div>
    </button>
  );
}

function LayoutStep() {
  const { result, loading, error, selectVariant, goNext } = useWizardStore();
  if (!result) return null;
  const framework = result.frameworks.find((f) => f.id === result.selectedFrameworkId);
  const sortedVariants = [...result.variants].sort((a, b) => a.rank - b.rank);

  return (
    <div className="mx-auto flex max-w-[1000px] flex-col gap-5 px-10 pt-[38px] pb-[52px]">
      <div className="flex items-center gap-[18px]">
        <span className="font-serif text-[60px] leading-none font-light text-[#042f2e] opacity-[0.14]">
          05
        </span>
        <div className="flex flex-col gap-1">
          <div className="flex items-center gap-2.5">
            <h1 className="font-serif text-[29px] font-semibold tracking-[-0.01em] text-[#042f2e]">
              Layout variant
            </h1>
            {framework && (
              <span className="rounded-full border border-[#ccfbf1] bg-[#f0fdfa] px-[11px] py-[3px] text-[11px] font-semibold text-[#0f766e]">
                within {framework.name}
              </span>
            )}
          </div>
          <p className="text-[13px] text-gray-500">
            Rank 1 preselected · changing variant re-runs roles and binding (~1–3 s)
          </p>
        </div>
      </div>
      <div className="cv-perforation" />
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
      <div className="flex items-center justify-between">
        <span className="text-xs text-gray-400">
          {error ?? "Only ranked candidates within the chosen framework are offered."}
        </span>
        <button
          type="button"
          onClick={goNext}
          disabled={loading}
          className="flex items-center gap-2 rounded-lg bg-[#0d9488] px-[26px] py-[11px] text-sm font-semibold text-white shadow-[0_2px_6px_rgba(13,148,136,.35)] hover:bg-[#0f766e] disabled:cursor-not-allowed disabled:opacity-50"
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
