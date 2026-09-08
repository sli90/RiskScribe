"use client";

import { useEffect } from "react";

export function ImagePopup({ src, caption, onClose }: { src: string; caption: string; onClose: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-[60] flex flex-col items-center justify-center gap-3 bg-black/60 p-8"
      onClick={onClose}
    >
      {/* eslint-disable-next-line @next/next/no-img-element -- static bank asset shown at full size */}
      <img src={src} alt={caption} className="max-h-[85vh] max-w-[90vw] rounded shadow-2xl" />
      <span className="font-mono text-xs text-white/80">{caption}</span>
    </div>
  );
}
