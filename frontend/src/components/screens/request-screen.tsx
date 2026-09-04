"use client";

import { useEffect } from "react";
import { Loader2 } from "lucide-react";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { useWizardStore } from "@/store/wizard-store";

const DRAFT_KEY = "clearvis-draft";

// Tested question bank (any of the 67 Alabama counties works in the county slot).
// Explicit years/ranges are supported: rainfall covers 2020-2025, SVI release is 2022.
const EXAMPLE_PROMPTS = [
  "What is the land cover distribution in Mobile County, Alabama?",
  "How much rainfall did Mobile County, Alabama receive in 2024?",
  "What was the rainfall trend in Jefferson County, Alabama from 2022 to 2025?",
  "Show social vulnerability indicators for Dallas County, Alabama in 2022",
  "Show critical infrastructure in Jefferson County, Alabama",
];

function Field({
  label,
  value,
  className,
}: {
  label: string;
  value: string;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-col gap-1 bg-white px-5 py-[15px]", className)}>
      <span className="text-[10px] font-semibold tracking-[0.12em] text-gray-400 uppercase">
        {label}
      </span>
      <span className="text-[13.5px] font-semibold text-gray-900">{value}</span>
    </div>
  );
}

export function RequestScreen() {
  const { request, setRequest, entities, setEntities, submitRequest, retrieveData, loading, error } =
    useWizardStore();

  useEffect(() => {
    if (request) return;
    try {
      const draft = localStorage.getItem(DRAFT_KEY);
      if (draft) {
        const parsed = JSON.parse(draft);
        if (parsed.request) setRequest(parsed.request);
        if (parsed.entities) setEntities(parsed.entities);
      }
    } catch {
      // ignore corrupt draft
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    try {
      localStorage.setItem(DRAFT_KEY, JSON.stringify({ request, entities }));
    } catch {
      // storage unavailable
    }
  }, [request, entities]);

  // A parse failure never leaves `entities` set, so its absence alongside an
  // error is what distinguishes "the offline parser rejected this" from any
  // other error (e.g. a retrieveData failure after entities already exist).
  const parseFailed = Boolean(error) && !entities;

  return (
    <div className="flex flex-col">
      <div className="relative flex justify-center overflow-hidden bg-[#042f2e] px-10 pt-16 pb-16">
        <svg
          width="360"
          height="230"
          viewBox="0 0 132 82"
          aria-hidden
          className="pointer-events-none absolute -right-10 -bottom-10 opacity-[0.07]"
        >
          <rect x="0" y="0" width="64" height="46" fill="none" stroke="#5eead4" strokeWidth=".8" />
          <rect x="0" y="48" width="64" height="34" fill="none" stroke="#5eead4" strokeWidth=".8" />
          <rect x="66" y="0" width="30" height="47" fill="none" stroke="#5eead4" strokeWidth=".8" />
          <rect x="98" y="0" width="19" height="47" fill="none" stroke="#5eead4" strokeWidth=".8" />
          <rect x="119" y="0" width="13" height="47" fill="none" stroke="#5eead4" strokeWidth=".8" />
          <rect x="66" y="49" width="18" height="33" fill="none" stroke="#5eead4" strokeWidth=".8" />
          <rect x="86" y="49" width="15" height="33" fill="none" stroke="#5eead4" strokeWidth=".8" />
          <rect x="103" y="49" width="12" height="33" fill="none" stroke="#5eead4" strokeWidth=".8" />
          <rect x="117" y="49" width="15" height="33" fill="none" stroke="#5eead4" strokeWidth=".8" />
        </svg>

        <div className="relative flex w-full max-w-[780px] flex-col gap-[30px]">
          <div className="flex flex-col items-center gap-3 text-center">
            <p className="text-[10.5px] font-semibold tracking-[0.22em] text-[#5eead4] uppercase">
              The infographic press · Alabama county data
            </p>
            <h1 className="font-serif text-[44px] leading-[1.12] font-normal tracking-[-0.01em] text-[#f0fdfa]">
              What would you like
              <br />
              to <span className="text-[#5eead4] italic">visualize</span>?
            </h1>
            <p className="text-sm leading-[1.55] text-[#99f6e4] opacity-85">
              Ask a plain-English hazard or planning question.
              <br />
              ClearVis sets it as a designed infographic.
            </p>
          </div>

          <div
            className={cn(
              "flex flex-col gap-3.5 rounded-xl bg-white px-[22px] pt-5 pb-3.5",
              parseFailed
                ? "shadow-[0_0_0_1.5px_#f87171,0_0_40px_rgba(248,113,113,.25),0_24px_60px_rgba(0,0,0,.4)]"
                : "shadow-[0_0_0_1px_#14b8a6,0_0_46px_rgba(45,212,191,.28),0_24px_60px_rgba(0,0,0,.4)]",
            )}
          >
            <Textarea
              className="min-h-[52px] resize-none border-0 bg-transparent p-0 text-[16.5px] leading-[1.55] text-gray-900 shadow-none focus:ring-0"
              value={request}
              onChange={(e) => setRequest(e.target.value)}
              placeholder="What would you like to visualize?"
            />
            <div className="flex items-center justify-between border-t border-[#f3f4f6] pt-3">
              <span className="text-[11.5px] text-gray-400">
                Offline parser · keyword-based · all 67 Alabama counties
              </span>
              <button
                type="button"
                onClick={submitRequest}
                disabled={loading || !request.trim()}
                className="flex items-center gap-2 rounded-lg bg-[#0d9488] px-[22px] py-2.5 text-[13.5px] font-semibold text-white shadow-[0_1px_3px_rgba(0,0,0,.3)] hover:bg-[#0f766e] disabled:cursor-not-allowed disabled:opacity-50"
              >
                {loading && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                Parse request <span>→</span>
              </button>
            </div>
          </div>

          {parseFailed ? (
            <div className="flex gap-4 rounded-xl bg-white p-6 shadow-[0_18px_48px_rgba(0,0,0,.35)]">
              <div className="flex h-[38px] w-[38px] shrink-0 items-center justify-center rounded-full bg-[#fee2e2] font-serif text-[19px] font-semibold text-[#b91c1c]">
                ?
              </div>
              <div className="flex flex-1 flex-col gap-3">
                <div className="flex flex-col gap-1">
                  <h2 className="font-serif text-[17px] font-semibold text-[#b91c1c]">
                    Request not understood by the offline parser
                  </h2>
                  <p className="text-[13px] leading-[1.55] text-gray-600">{error}</p>
                </div>
                <div className="flex flex-wrap gap-2">
                  {EXAMPLE_PROMPTS.map((p) => (
                    <button
                      key={p}
                      type="button"
                      onClick={() => setRequest(p)}
                      className="rounded-full border border-[#99f6e4] bg-[#f0fdfa] px-3.5 py-[7px] text-[12.5px] text-[#0f766e] hover:bg-[#ccfbf1]"
                    >
                      {p}
                    </button>
                  ))}
                </div>
                <span className="text-[11.5px] text-gray-400">
                  Clicking an example fills the prompt — all 67 Alabama counties are covered.
                </span>
              </div>
            </div>
          ) : entities ? (
            <div className="flex flex-col gap-4 rounded-xl bg-white p-6 shadow-[0_18px_48px_rgba(0,0,0,.35)]">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <h2 className="font-serif text-xl font-semibold text-[#042f2e]">Detected fields</h2>
                  <span className="-rotate-2 rounded border-[1.5px] border-[#059669] px-2.5 py-[3px] font-serif text-[10.5px] font-semibold tracking-[0.14em] text-[#059669]">
                    PARSED ✓
                  </span>
                </div>
                <span className="text-[11.5px] text-gray-400">
                  Read-only — fields do not feed back into the pipeline
                </span>
              </div>
              <div className="grid grid-cols-3 gap-px overflow-hidden rounded-[10px] border border-[#e5e7eb] bg-[#e5e7eb]">
                <Field label="Topic" value={entities.topic} />
                <Field label="Location" value={entities.location} />
                <Field label="Request type" value={entities.requestType} />
                <Field label="Time scope" value={entities.timeScope} />
                <Field label="Audience" value={entities.audience} className="col-span-2" />
              </div>
              <div className="flex items-center justify-end gap-3">
                {error && <p className="text-sm text-red-600">{error}</p>}
                <button
                  type="button"
                  onClick={retrieveData}
                  disabled={loading}
                  className="flex items-center gap-2 rounded-lg bg-[#0d9488] px-[26px] py-[11px] text-sm font-semibold text-white shadow-[0_2px_6px_rgba(13,148,136,.35)] hover:bg-[#0f766e] disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {loading && <Loader2 className="h-4 w-4 animate-spin" />}
                  Continue to Data <span>→</span>
                </button>
              </div>
            </div>
          ) : (
            <div className="flex flex-col gap-[11px]">
              <div className="flex items-center gap-3">
                <div className="h-px flex-1 bg-[#5eead4]/25" />
                <span className="text-[10px] font-semibold tracking-[0.18em] text-[#5eead4] uppercase">
                  Try a supported question
                </span>
                <div className="h-px flex-1 bg-[#5eead4]/25" />
              </div>
              <div className="flex flex-wrap justify-center gap-2">
                {EXAMPLE_PROMPTS.map((p) => (
                  <button
                    key={p}
                    type="button"
                    onClick={() => setRequest(p)}
                    className="rounded-full border border-[#5eead4]/45 bg-[#0d9488]/[0.18] px-[15px] py-[7px] text-[12.5px] text-[#ccfbf1] hover:bg-[#0d9488]/35"
                  >
                    {p}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
