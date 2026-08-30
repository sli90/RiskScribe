"use client";

import { Button } from "@/components/ui/button";
import { useWizardStore } from "@/store/wizard-store";
import type { FrameworkCandidate, StoryRole, VariantCandidate } from "@/lib/types";

function RoleCard({ role, index }: { role: StoryRole; index: number }) {
  const bound = role.status === "bound";
  return (
    <div
      className={`relative overflow-hidden rounded-lg border-l-[3px] px-5 py-4 ${
        bound ? "border-l-brand" : "border-l-warn bg-[#fffbeb]"
      }`}
    >
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <span className="flex h-6 w-6 items-center justify-center rounded-full bg-brand-50 text-xs font-semibold text-brand-dark">
            {index + 1}
          </span>
          <span className="font-bold text-gray-900">{role.id}</span>
        </div>
        <span
          className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
            bound ? "bg-success-50 text-success" : "bg-warn-50 text-warn"
          }`}
        >
          &#9679; {role.status}
        </span>
      </div>
      <p className="mt-2 text-sm text-gray-600">Communicative job: {role.job}</p>
      <div className="mt-2 flex flex-wrap gap-1.5">
        {role.blockTypes.length ? (
          role.blockTypes.map((bt) => (
            <span
              key={bt}
              className="rounded bg-gray-100 px-2 py-0.5 text-xs text-gray-600"
            >
              {bt}
            </span>
          ))
        ) : (
          <span className="text-xs text-gray-400">–</span>
        )}
      </div>
      <div className="mt-3 rounded-lg border border-gray-200 bg-gray-50 px-3.5 py-3">
        {role.content ? (
          <>
            <p className="text-sm font-medium text-gray-900">{role.content}</p>
            {role.detail && <p className="mt-1 text-[13px] text-gray-500">{role.detail}</p>}
          </>
        ) : (
          <p className="text-[13px] italic text-gray-400">{role.detail}</p>
        )}
      </div>
    </div>
  );
}

function FrameworkThumb({ silhouette }: { silhouette: FrameworkCandidate["silhouette"] }) {
  const box = "rounded bg-gray-100";
  if (silhouette === "editorial-split")
    return (
      <div className="flex h-20 gap-1.5">
        <div className={`flex flex-1 items-center justify-center text-[11px] text-gray-400 ${box}`}>Story</div>
        <div className={`flex flex-1 items-center justify-center text-[11px] text-gray-400 ${box}`}>Chart</div>
      </div>
    );
  if (silhouette === "visual-block")
    return (
      <div className={`flex h-20 items-center justify-center text-[11px] text-gray-400 ${box}`}>Full Image</div>
    );
  if (silhouette === "multi-kpi")
    return (
      <div className="flex h-20 flex-col gap-1.5">
        <div className="flex flex-1 gap-1.5">
          <div className={`flex-1 ${box}`} />
          <div className={`flex-1 ${box}`} />
          <div className={`flex-1 ${box}`} />
        </div>
        <div className={`flex-[1.4] ${box}`} />
      </div>
    );
  return (
    <div className="flex h-20 flex-col gap-1.5">
      <div className={`h-3 ${box}`} />
      <div className={`h-3 ${box}`} />
      <div className={`h-3 ${box}`} />
      <div className={`flex-1 ${box}`} />
    </div>
  );
}

function VariantThumb({ silhouette }: { silhouette: VariantCandidate["silhouette"] }) {
  if (silhouette === "figure-dominant")
    return (
      <div className="flex h-16 gap-1.5">
        <div className="flex-[2] rounded bg-brand-100" />
        <div className="flex-1 rounded bg-gray-100" />
      </div>
    );
  return (
    <div className="flex h-16 gap-1.5">
      <div className="flex-1 rounded bg-gray-100" />
      <div className="flex-[2] rounded bg-gray-100" />
    </div>
  );
}

export function StoryLayoutScreen() {
  const { result, currentStep, loading, error, selectFramework, selectVariant, goNext, goBack } =
    useWizardStore();

  if (!result) {
    return (
      <div>
        <p className="text-sm text-gray-500">No data yet.</p>
        <button onClick={goBack} className="mt-4 text-sm text-gray-500">
          Back
        </button>
      </div>
    );
  }

  const topFrameworks = [...result.frameworks].sort((a, b) => a.rank - b.rank).slice(0, 3);
  const selectedFramework = result.frameworks.find((f) => f.id === result.selectedFrameworkId);
  const sortedVariants = [...result.variants].sort((a, b) => a.rank - b.rank);

  const leftPanel = (
    <div>
      <h2 className="text-lg font-bold text-gray-900">Provenance</h2>
      <p className="text-sm text-gray-500">5-role narrative binding</p>
      <div className="mt-4 divide-y divide-gray-100 rounded-2xl border border-gray-200 bg-white">
        {result.storyRoles.map((role, i) => (
          <RoleCard key={role.id} role={role} index={i} />
        ))}
      </div>
      {currentStep === "story" && (
        <div className="mt-4 flex items-center justify-between">
          <button onClick={goBack} className="text-sm text-gray-500">
            Back
          </button>
          {error && <p className="mr-4 self-center text-sm text-amber-700">{error}</p>}
          <Button onClick={goNext}>Continue to layout &rarr;</Button>
        </div>
      )}
    </div>
  );

  if (currentStep !== "layout") return leftPanel;

  return (
    <div className="grid grid-cols-[minmax(0,1fr)_420px] gap-8">
      {leftPanel}
      <div>
        <h3 className="text-base font-semibold text-gray-900">Select Framework</h3>
        <div className="mt-3 grid grid-cols-2 gap-3">
          {topFrameworks.map((fw) => {
            const selected = fw.id === result.selectedFrameworkId;
            return (
              <button
                key={fw.id}
                onClick={() => selectFramework(fw.id)}
                className={`rounded-xl border p-3 text-left ${
                  selected ? "border-brand ring-2 ring-brand bg-brand-50" : "border-gray-200 bg-white"
                }`}
              >
                <FrameworkThumb silhouette={fw.silhouette} />
                <div className="mt-2 flex items-center justify-between">
                  <span className="text-xs font-semibold text-gray-900">{fw.name}</span>
                  {fw.rank === 1 && (
                    <span className="rounded-full bg-brand px-1.5 py-0.5 text-[10px] font-medium text-white">
                      REC
                    </span>
                  )}
                </div>
                <p className="mt-0.5 text-[11px] text-gray-500">
                  {fw.distance.toFixed(4)} &middot; {fw.members} docs &middot; {fw.stability}
                </p>
              </button>
            );
          })}
        </div>
        {selectedFramework && (
          <details className="mt-3 text-sm text-gray-600">
            <summary className="cursor-pointer font-medium text-gray-700">
              Why this framework
            </summary>
            <p className="mt-1.5">
              {selectedFramework.rank === 1
                ? "Best overall fit — minimum Gower distance."
                : selectedFramework.decisiveDiff}
            </p>
            <p className="mt-1 text-gray-500">Medoid: {selectedFramework.medoid}</p>
          </details>
        )}

        <div className="mt-6 flex items-center justify-between">
          <h3 className="text-base font-semibold text-gray-900">Select Variant</h3>
          {loading && <span className="text-xs text-brand">&#9689; Recalculating&hellip;</span>}
        </div>
        <div className="mt-3 grid grid-cols-2 gap-3">
          {sortedVariants.map((v) => {
            const selected = v.id === result.selectedVariantId;
            return (
              <button
                key={v.id}
                onClick={() => selectVariant(v.id)}
                className={`rounded-xl border p-3 text-left ${
                  selected ? "border-brand ring-2 ring-brand bg-brand-50" : "border-gray-200 bg-white"
                }`}
              >
                <VariantThumb silhouette={v.silhouette} />
                <div className="mt-2 flex items-center justify-between">
                  <span className="text-xs font-semibold text-gray-900">{v.label}</span>
                  {v.rank === 1 && (
                    <span className="rounded-full bg-brand px-1.5 py-0.5 text-[10px] font-medium text-white">
                      REC
                    </span>
                  )}
                </div>
                <p className="mt-0.5 text-[11px] text-gray-500">{v.distance.toFixed(4)}</p>
              </button>
            );
          })}
        </div>

        <Button className="mt-6 w-full" onClick={goNext} disabled={loading}>
          Continue to preview &rarr;
        </Button>
        <button onClick={goBack} className="mt-3 text-sm text-gray-500">
          Back
        </button>
      </div>
    </div>
  );
}
