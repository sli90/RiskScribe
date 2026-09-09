"use client";

import { ArrowLeft, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { useWizardStore } from "@/store/wizard-store";

const MAP_URL = process.env.NEXT_PUBLIC_MAP_URL || "http://localhost:3001";

export function MapContextPanel() {
  const { handoff, setShowMapContext, setRequest, goToStep } = useWizardStore();
  if (!handoff) return null;
  return (
    <aside aria-label="From AI Assist Map" className="sticky top-[57px] flex h-[calc(100vh-57px)] w-[340px] shrink-0 flex-col border-l border-[#e5e7eb] bg-white">
      <div className="flex items-start justify-between border-b border-[#e5e7eb] px-4 py-3">
        <div>
          <p className="font-serif text-[15px] font-semibold text-[#172554]">From AI Assist Map</p>
          <p className="text-[11px] text-gray-400">Your chat, for reference while you phrase the request</p>
          {handoff.county && (
            <span className="mt-1.5 inline-block rounded-full bg-[#eff6ff] px-2 py-0.5 text-[10.5px] font-semibold text-[#1d4ed8]">
              {handoff.county} County
            </span>
          )}
        </div>
        <button type="button" aria-label="Hide map context" onClick={() => setShowMapContext(false)} className="rounded-md p-1.5 text-gray-400 hover:bg-[#f3f4f6] hover:text-gray-600">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="flex flex-1 flex-col gap-2.5 overflow-auto px-4 py-3">
        {handoff.messages.map((m, i) => (
          <div key={i} className={cn("max-w-[92%] rounded-xl px-3 py-2 text-[12.5px] leading-[1.45] whitespace-pre-wrap", m.role === "user" ? "self-end bg-[#2563eb] text-white" : "self-start bg-[#f3f4f6] text-gray-800")}>
            {m.text.replace(/\*\*/g, "")}
            {m.role === "user" && (
              <button
                type="button"
                onClick={() => {
                  setRequest(m.text);
                  goToStep("request");
                }}
                className="mt-1 block text-[10.5px] font-semibold text-white/80 underline-offset-2 hover:underline"
              >
                Use as request
              </button>
            )}
          </div>
        ))}
      </div>
      <a href={MAP_URL} className="flex items-center gap-1.5 border-t border-[#e5e7eb] px-4 py-3 text-[12px] font-semibold text-[#1d4ed8] hover:bg-[#f9fafb]">
        <ArrowLeft className="h-3.5 w-3.5" /> Back to the map
      </a>
    </aside>
  );
}
