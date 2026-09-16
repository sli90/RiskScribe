"use client";

import { useEffect, useRef, useState } from "react";
import { Loader2, Search } from "lucide-react";
import { DataMissingNotice } from "@/components/data-missing-notice";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { useWizardStore } from "@/store/wizard-store";

// Requirement-style prompts, tested against the real pipeline — keep verbatim.
const EXAMPLE_PROMPTS = [
  "Generate a public-facing infographic illustrating monthly rainfall totals for Jefferson County, Alabama, in 2024. Highlight overall multi-year trends alongside any unusually wet or dry months critical for emergency management awareness. Include actionable safety guidelines advising the public on what precautions to take during extreme wet and dry conditions.",
  "Summarize the CDC 2022 Social Vulnerability Index (SVI) indicators for Dallas County, Alabama, focusing on the Socioeconomic Status, Household Characteristics, and Housing Type & Transportation themes. Highlight key insights relevant to local emergency planners in a clear, public-friendly manner to help residents better understand their community's social and economic landscape.",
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
  const { request, setRequest, entities, result, submitRequest, retrieveData, loading, error, handoff } =
    useWizardStore();
  const [focused, setFocused] = useState(false);
  // Google-style: clicking the bar shows all suggestions; filtering only kicks
  // in once the user actually types in this focus session.
  const [typedSinceFocus, setTypedSinceFocus] = useState(false);
  const blurTimeout = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => () => {
    if (blurTimeout.current) clearTimeout(blurTimeout.current);
  }, []);

  // A parse failure never leaves `entities` set, so its absence alongside an
  // error is what distinguishes "the offline parser rejected this" from any
  // other error (e.g. a retrieveData failure after entities already exist).
  const parseFailed = Boolean(error) && !entities;
  const dataMissing = result?.dataAvailability.status === "missing";

  const typedWords = request.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const filteredPrompts = typedSinceFocus
    ? EXAMPLE_PROMPTS.filter((p) => {
        const lower = p.toLowerCase();
        return typedWords.every((w) => lower.includes(w));
      })
    : EXAMPLE_PROMPTS;
  const showSuggestions = focused && filteredPrompts.length > 0;

  const pickPrompt = (p: string) => {
    setRequest(p);
    setFocused(false);
  };

  return (
    <div className="flex flex-col">
      <div className="relative flex justify-center bg-[#172554] px-10 pt-16 pb-16">
        {/* clips only the corner motif, so the suggestions dropdown can overflow the hero */}
        <div className="pointer-events-none absolute inset-0 overflow-hidden" aria-hidden>
        <svg
          width="360"
          height="230"
          viewBox="0 0 132 82"
          aria-hidden
          className="pointer-events-none absolute -right-10 -bottom-10 opacity-[0.07]"
        >
          <rect x="0" y="0" width="64" height="46" fill="none" stroke="#93c5fd" strokeWidth=".8" />
          <rect x="0" y="48" width="64" height="34" fill="none" stroke="#93c5fd" strokeWidth=".8" />
          <rect x="66" y="0" width="30" height="47" fill="none" stroke="#93c5fd" strokeWidth=".8" />
          <rect x="98" y="0" width="19" height="47" fill="none" stroke="#93c5fd" strokeWidth=".8" />
          <rect x="119" y="0" width="13" height="47" fill="none" stroke="#93c5fd" strokeWidth=".8" />
          <rect x="66" y="49" width="18" height="33" fill="none" stroke="#93c5fd" strokeWidth=".8" />
          <rect x="86" y="49" width="15" height="33" fill="none" stroke="#93c5fd" strokeWidth=".8" />
          <rect x="103" y="49" width="12" height="33" fill="none" stroke="#93c5fd" strokeWidth=".8" />
          <rect x="117" y="49" width="15" height="33" fill="none" stroke="#93c5fd" strokeWidth=".8" />
        </svg>
        </div>

        <div className="relative flex w-full max-w-[780px] flex-col gap-[30px]">
          <div className="flex flex-col items-center gap-3 text-center">
            <p className="text-[10.5px] font-semibold tracking-[0.22em] text-[#93c5fd] uppercase">
              The infographic press · Alabama county data
            </p>
            <h1 className="font-serif text-[44px] leading-[1.12] font-normal tracking-[-0.01em] text-[#eff6ff]">
              What would you like
              <br />
              to <span className="text-[#93c5fd] italic">visualize</span>?
            </h1>
            <p className="text-sm leading-[1.55] text-[#bfdbfe] opacity-85">
              Ask a plain-English hazard or planning question.
              <br />
              RiskScribe sets it as a designed infographic.
            </p>
          </div>

          <div className="relative">
            <div
              className={cn(
                "flex items-center gap-3 rounded-[28px] bg-white py-2.5 pr-2.5 pl-5",
                parseFailed
                  ? "shadow-[0_0_0_1.5px_#f87171,0_0_40px_rgba(248,113,113,.25),0_24px_60px_rgba(0,0,0,.4)]"
                  : "shadow-[0_0_0_1px_#3b82f6,0_0_46px_rgba(96,165,250,.28),0_24px_60px_rgba(0,0,0,.4)]",
                showSuggestions && "rounded-b-none",
              )}
            >
              <Search className="h-[18px] w-[18px] shrink-0 text-gray-400" />
              <Textarea
                className="min-h-[44px] flex-1 resize-none border-0 bg-transparent p-0 text-[16.5px] leading-[1.55] text-gray-900 shadow-none focus:ring-0"
                value={request}
                onChange={(e) => {
                  setRequest(e.target.value);
                  setTypedSinceFocus(true);
                }}
                onFocus={() => {
                  if (blurTimeout.current) clearTimeout(blurTimeout.current);
                  setFocused(true);
                  setTypedSinceFocus(false);
                }}
                onBlur={() => {
                  blurTimeout.current = setTimeout(() => setFocused(false), 150);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Escape") setFocused(false);
                }}
                rows={2}
                placeholder="What would you like to visualize?"
              />
              <button
                type="button"
                onClick={submitRequest}
                disabled={loading || !request.trim()}
                className="flex shrink-0 items-center gap-2 rounded-full bg-[#2563eb] px-[22px] py-2.5 text-[13.5px] font-semibold text-white shadow-[0_1px_3px_rgba(0,0,0,.3)] hover:bg-[#1d4ed8] disabled:cursor-not-allowed disabled:opacity-50"
              >
                {loading && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                Parse request <span>→</span>
              </button>
            </div>

            {showSuggestions && (
              <div className="absolute inset-x-0 top-full z-10 overflow-hidden rounded-b-[20px] border border-t-0 border-[#e5e7eb] bg-white shadow-[0_18px_36px_rgba(0,0,0,.18)]">
                {filteredPrompts.map((p) => (
                  <button
                    key={p}
                    type="button"
                    onClick={() => pickPrompt(p)}
                    className="flex w-full items-start gap-3 px-5 py-3 text-left text-[13.5px] text-gray-700 hover:bg-[#eff6ff]"
                  >
                    <Search className="mt-0.5 h-3.5 w-3.5 shrink-0 text-gray-400" />
                    {p}
                  </button>
                ))}
              </div>
            )}
          </div>

          <p className="text-center text-[11.5px] text-[#bfdbfe]/80">
            {handoff && !entities
              ? request.trim()
                ? "Prefilled from your map chat — edit it into a requirement, then parse."
                : "Your map chat is on the right — type a requirement, then parse."
              : "Offline parser · keyword-based · all 67 Alabama counties"}
          </p>

          {parseFailed && (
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
                      className="rounded-full border border-[#bfdbfe] bg-[#eff6ff] px-3.5 py-[7px] text-[12.5px] text-[#1d4ed8] hover:bg-[#dbeafe]"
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
          )}

          {entities && (
            <div className="flex flex-col gap-4 rounded-xl bg-white p-6 shadow-[0_18px_48px_rgba(0,0,0,.35)]">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <h2 className="font-serif text-xl font-semibold text-[#172554]">Detected fields</h2>
                  <span className="-rotate-2 rounded border-[1.5px] border-[#059669] px-2.5 py-[3px] font-serif text-[10.5px] font-semibold tracking-[0.14em] text-[#059669]">
                    PARSED ✓
                  </span>
                </div>
                <span className="text-[11.5px] text-gray-400">
                  Read-only — fields do not feed back into the pipeline
                </span>
              </div>
              {dataMissing && result && (
                <DataMissingNotice availability={result.dataAvailability} page="request" />
              )}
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
                  className="flex items-center gap-2 rounded-lg bg-[#2563eb] px-[26px] py-[11px] text-sm font-semibold text-white shadow-[0_2px_6px_rgba(37,99,235,.35)] hover:bg-[#1d4ed8] disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {loading && <Loader2 className="h-4 w-4 animate-spin" />}
                  {dataMissing ? "Review missing data" : "Continue to Data"} <span>→</span>
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
