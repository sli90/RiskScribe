"use client";

import { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { fetchKgContext, MAP_URL, type KgContext } from "@/lib/kg";

type State = { kind: "loading" } | { kind: "ready"; ctx: KgContext } | { kind: "unavailable" };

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
      setState(ctx && ctx.evidence.length ? { kind: "ready", ctx } : { kind: "unavailable" });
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
        <p className="px-6 py-4 text-[12.5px] text-gray-400">No ontology concepts matched this request.</p>
      )}
      {state.kind === "ready" &&
        state.ctx.evidence.map((e, i) => (
          <div key={`${e.label}-${i}`} className="grid grid-cols-[1fr_auto] items-center gap-4 border-b border-[#f3f4f6] px-6 py-3 last:border-b-0">
            <div className="flex flex-wrap items-center gap-1.5 text-[12.5px]">
              <span className="rounded bg-[#eff6ff] px-2 py-0.5 font-semibold text-[#1d4ed8]">{e.triggering_concept || state.ctx.concepts[0] || "concept"}</span>
              <span className="text-gray-300">→</span>
              <span className="rounded border border-[#e5e7eb] px-2 py-0.5 text-gray-700">{e.parent_label}</span>
              <span className="text-gray-300">→</span>
              <span className="font-medium text-gray-900">{e.label}</span>
              {!e.grounded && <span className="text-[10px] text-[#92400e]">(not class-grounded)</span>}
            </div>
            {e.source_file &&
              (e.source_link ? (
                <a href={e.source_link} target="_blank" rel="noreferrer" className="font-mono text-[11px] text-[#1d4ed8] hover:underline">{e.source_file}</a>
              ) : (
                <span className="font-mono text-[11px] text-gray-500">{e.source_file}</span>
              ))}
          </div>
        ))}

      <p className="border-t border-[#f3f4f6] px-6 py-2.5 text-[11px] text-gray-400">
        Domain knowledge is contextual — it informs the story, it does not enter the immutable fact set.
      </p>
    </div>
  );
}
