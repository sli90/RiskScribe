"use client";

import { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { fetchKgContext, MAP_URL, type KgContext } from "@/lib/kg";

type State =
  | { kind: "loading" }
  | { kind: "ready"; ctx: KgContext }
  | { kind: "unavailable" }
  | { kind: "empty" };

type EvidenceGroup = {
  concept: string;
  parent_label: string;
  label: string;
  grounded: boolean;
  sources: { source_file: string; source_link?: string }[];
};

function groupEvidence(ctx: KgContext): EvidenceGroup[] {
  const groups = new Map<string, EvidenceGroup>();
  for (const e of ctx.evidence) {
    const concept = e.triggering_concept || ctx.concepts[0] || "concept";
    const key = `${concept}|${e.parent_label}|${e.label}`;
    let group = groups.get(key);
    if (!group) {
      group = { concept, parent_label: e.parent_label, label: e.label, grounded: false, sources: [] };
      groups.set(key, group);
    }
    if (e.grounded) group.grounded = true;
    if (e.source_file && !group.sources.some((s) => s.source_file === e.source_file && s.source_link === e.source_link)) {
      group.sources.push({ source_file: e.source_file, source_link: e.source_link });
    }
  }
  return Array.from(groups.values());
}

export function KgEvidencePanel({ query }: { query: string }) {
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    if (!MAP_URL) return;
    const ac = new AbortController();
    // Defer instead of calling setState synchronously in the effect body
    // (matches the pattern in preview-screen.tsx).
    const kickoff = setTimeout(() => setState({ kind: "loading" }), 0);
    fetchKgContext(query, ac.signal).then((ctx) => {
      if (ac.signal.aborted) return;
      if (!ctx) {
        setState({ kind: "unavailable" });
      } else if (!ctx.evidence.length) {
        setState({ kind: "empty" });
      } else {
        setState({ kind: "ready", ctx });
      }
    });
    return () => {
      clearTimeout(kickoff);
      ac.abort();
    };
  }, [query]);

  if (!MAP_URL) return null;

  const grounded = state.kind === "ready" && state.ctx.evidence.some((e) => e.grounded);

  return (
    <div className="overflow-hidden rounded-[10px] border border-[#e5e7eb] bg-white shadow-[0_1px_3px_rgba(17,24,39,.05)]">
      <div className="flex items-center justify-between border-b border-[#e5e7eb] px-6 py-3">
        <div className="flex items-baseline gap-2.5">
          <h2 className="font-serif text-[15px] font-semibold text-[#172554]">Knowledge graph evidence</h2>
          <span className="text-[11px] text-gray-400">FLAI flood ontology · concept → class → source document</span>
        </div>
        {state.kind === "ready" && (
          <span className={grounded ? "rounded-full bg-[#ecfdf5] px-2 py-0.5 text-[10px] font-bold text-[#047857]" : "rounded-full bg-[#fef3c7] px-2 py-0.5 text-[10px] font-bold text-[#92400e]"}>
            {grounded ? "GROUNDED" : "UNGROUNDED"}
          </span>
        )}
      </div>

      {state.kind === "loading" && (
        <p className="flex items-center gap-2 px-6 py-4 text-[12.5px] text-gray-400">
          <Loader2 className="h-3.5 w-3.5 animate-spin" /> Consulting the flood ontology…
        </p>
      )}
      {state.kind === "unavailable" && (
        <p className="px-6 py-4 text-[12.5px] text-gray-400">
          Knowledge graph service unavailable — the AI Assist Map isn&apos;t reachable.
        </p>
      )}
      {state.kind === "empty" && (
        <p className="px-6 py-4 text-[12.5px] text-gray-400">No ontology concepts matched this request.</p>
      )}
      {state.kind === "ready" &&
        groupEvidence(state.ctx).map((g, i) => (
          <div key={`${g.concept}|${g.parent_label}|${g.label}-${i}`} className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-4 border-b border-[#f3f4f6] px-6 py-3 last:border-b-0">
            <div className="flex min-w-0 flex-wrap items-center gap-1.5 text-[12.5px]">
              <span className="rounded bg-[#eff6ff] px-2 py-0.5 font-semibold text-[#1d4ed8]">{g.concept}</span>
              <span className="text-gray-300">→</span>
              <span className="rounded border border-[#e5e7eb] px-2 py-0.5 text-gray-700">{g.parent_label}</span>
              <span className="text-gray-300">→</span>
              <span className="font-medium text-gray-900">{g.label}</span>
              {!g.grounded && <span className="text-[10px] text-[#92400e]">(not class-grounded)</span>}
            </div>
            <div className="flex max-w-[260px] flex-col items-end gap-0.5">
              {g.sources.map((s, j) =>
                s.source_link ? (
                  <a key={j} href={s.source_link} target="_blank" rel="noreferrer" title={s.source_file} className="block max-w-full truncate font-mono text-[11px] text-[#1d4ed8] hover:underline">{s.source_file}</a>
                ) : (
                  <span key={j} title={s.source_file} className="block max-w-full truncate font-mono text-[11px] text-gray-500">{s.source_file}</span>
                ),
              )}
            </div>
          </div>
        ))}

      <p className="border-t border-[#f3f4f6] px-6 py-2.5 text-[11px] text-gray-400">
        Domain knowledge is contextual — it informs the story, it does not enter the immutable fact set.
      </p>
    </div>
  );
}
