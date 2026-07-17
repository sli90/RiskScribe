"use client";

import { Badge } from "@/components/ui/badge";
import { useWizardStore } from "@/store/wizard-store";
import { Lock } from "lucide-react";

export function SummaryRail() {
  const { request, entities, result } = useWizardStore();

  if (!entities && !request) {
    return (
      <div className="rounded-2xl border border-dashed border-slate-200 bg-slate-50/80 p-4 text-sm text-slate-500">
        Your recommendation summary will appear here after you enter a request.
      </div>
    );
  }

  const chart = result?.chartSubtypes.find(
    (c) => c.id === result.selectedChartSubtypeId,
  );
  const framework = result?.frameworks.find(
    (f) => f.id === result.selectedFrameworkId,
  );
  const variant = result?.variants.find((v) => v.id === result.selectedVariantId);

  return (
    <aside className="space-y-4">
      <div>
        <p className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          Recommendation summary
        </p>
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <dl className="space-y-3 text-sm">
            <Item label="Request">
              <span className="line-clamp-3 text-slate-700">
                {request || "—"}
              </span>
            </Item>
            <Item label="Topic">
              {entities?.topic ? (
                <Badge tone="teal">{entities.topic}</Badge>
              ) : (
                "—"
              )}
            </Item>
            <Item label="Location">{entities?.location || "—"}</Item>
            <Item label="Request type">
              {entities?.requestType ? (
                <Badge tone="info">{entities.requestType}</Badge>
              ) : (
                "—"
              )}
            </Item>
            <Item label="Time">{entities?.timeScope || "—"}</Item>
            <Item label="Chart">
              {chart ? (
                <span className="font-medium text-slate-800">
                  {chart.label}
                  <span className="ml-1 text-xs font-normal text-slate-500">
                    (rank {chart.rank})
                  </span>
                </span>
              ) : (
                "—"
              )}
            </Item>
            <Item label="Framework">
              {framework ? (
                <span className="font-medium text-slate-800">{framework.name}</span>
              ) : result?.status === "degraded_needs_review" ? (
                <Badge tone="warning">blocked</Badge>
              ) : (
                "—"
              )}
            </Item>
            <Item label="Variant">
              {variant ? (
                <span className="font-medium text-slate-800">{variant.label}</span>
              ) : (
                "—"
              )}
            </Item>
          </dl>
        </div>
      </div>

      <div className="rounded-2xl border border-sky-100 bg-sky-50/70 p-4">
        <div className="mb-2 flex items-center gap-2 text-sm font-semibold text-sky-950">
          <Lock className="h-4 w-4" />
          Fact-lock policy
        </div>
        <p className="text-xs leading-relaxed text-sky-900/80">
          Numeric claims, units, place, and time are immutable evidence. Only
          presentation wording and decoration can change within the selected
          layout framework.
        </p>
      </div>
    </aside>
  );
}

function Item({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div>
      <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-400">
        {label}
      </dt>
      <dd className="mt-0.5 text-slate-800">{children}</dd>
    </div>
  );
}
