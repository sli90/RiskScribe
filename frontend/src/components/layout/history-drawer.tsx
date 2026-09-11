"use client";

import { useEffect, useState } from "react";
import { X } from "lucide-react";
import { clearHistory, loadHistory, refreshPendingRenders, type HistoryEntry } from "@/lib/history";
import { useWizardStore } from "@/store/wizard-store";

function formatWhen(ts: number) {
  return new Date(ts).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function StatusChip({ status }: { status: string }) {
  const rendered = status === "rendered";
  const degraded = status === "degraded_needs_review";
  const rendering = status === "rendering";
  const failed = status === "render_failed";
  return (
    <span
      className={
        rendered
          ? "rounded-full bg-[#ecfdf5] px-2 py-0.5 text-[10px] font-bold text-[#047857]"
          : degraded
            ? "rounded-full bg-[#fef3c7] px-2 py-0.5 text-[10px] font-bold text-[#92400e]"
            : rendering
              ? "rounded-full bg-[#fef3c7] px-2 py-0.5 text-[10px] font-bold text-[#92400e]"
              : failed
                ? "rounded-full bg-[#fee2e2] px-2 py-0.5 text-[10px] font-bold text-[#b91c1c]"
                : "rounded-full bg-[#f3f4f6] px-2 py-0.5 text-[10px] font-bold text-gray-500"
      }
    >
      {rendered ? "rendered" : degraded ? "degraded" : rendering ? "rendering…" : failed ? "render failed" : status || "run"}
    </span>
  );
}

export function HistoryDrawer({ onClose }: { onClose: () => void }) {
  const { setRequest, goToStep } = useWizardStore();
  const [entries, setEntries] = useState<HistoryEntry[]>(() => loadHistory());

  useEffect(() => {
    refreshPendingRenders().then((changed) => {
      if (changed) setEntries(loadHistory());
    });
  }, []);

  const load = (entry: HistoryEntry) => {
    setRequest(entry.request);
    goToStep("request");
    onClose();
  };

  return (
    <div className="fixed inset-y-0 right-0 z-50 flex w-full max-w-xl flex-col border-l border-[#e5e7eb] bg-white shadow-2xl">
      <div className="flex items-center justify-between border-b border-[#e5e7eb] px-5 py-3.5">
        <div>
          <p className="font-serif text-[15px] font-semibold text-[#172554]">History</p>
          <p className="text-xs text-gray-400">Past requests and their generated infographics (this browser)</p>
        </div>
        <div className="flex items-center gap-2">
          {entries.length > 0 && (
            <button
              type="button"
              onClick={() => {
                clearHistory();
                setEntries([]);
              }}
              className="rounded-md border border-[#e5e7eb] px-2.5 py-1 text-[11px] font-semibold text-gray-500 hover:bg-[#f3f4f6]"
            >
              Clear
            </button>
          )}
          <button
            type="button"
            aria-label="Close history"
            onClick={onClose}
            className="rounded-md p-1.5 text-gray-400 hover:bg-[#f3f4f6] hover:text-gray-600"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      </div>
      <div className="flex-1 overflow-auto">
        {entries.length === 0 ? (
          <p className="px-5 py-8 text-center text-sm text-gray-400">
            No requests yet — parse a question and it will show up here.
          </p>
        ) : (
          entries.map((e) => (
            <div key={e.request} className="flex flex-col gap-2 border-b border-[#f3f4f6] px-5 py-4">
              <div className="flex items-center justify-between gap-3">
                <span className="text-[11px] text-gray-400">{formatWhen(e.ts)}</span>
                <StatusChip status={e.status} />
              </div>
              <p className="text-[13.5px] leading-snug font-medium text-gray-900">{e.request}</p>
              {e.status === "rendering" ? (
                <p className="text-[12px] text-gray-400">
                  Rendering on the server — this updates by itself when it&apos;s done.
                </p>
              ) : (
                e.renderUrl && (
                  <a href={e.decoratedUrl ?? e.renderUrl} target="_blank" rel="noreferrer">
                    {/* eslint-disable-next-line @next/next/no-img-element -- runtime-generated image */}
                    <img
                      src={e.decoratedUrl ?? e.renderUrl}
                      alt={`Infographic for: ${e.request}`}
                      className="w-full rounded-lg border border-[#e5e7eb] hover:border-[#bfdbfe]"
                    />
                  </a>
                )
              )}
              <div className="flex items-center gap-3">
                <button
                  type="button"
                  onClick={() => load(e)}
                  className="text-[11.5px] font-semibold text-[#1d4ed8] hover:underline"
                >
                  Load request
                </button>
                {e.status !== "rendering" && e.renderUrl && (
                  <a
                    href={e.decoratedUrl ?? e.renderUrl}
                    target="_blank"
                    rel="noreferrer"
                    className="text-[11.5px] font-semibold text-[#1d4ed8] hover:underline"
                  >
                    Open infographic ↗
                  </a>
                )}
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
