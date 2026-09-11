// Request/render history, persisted per-browser in localStorage. The rendered
// SVGs themselves live in public/renders/ on disk, so links stay valid across
// dev-server restarts.

export interface HistoryEntry {
  request: string;
  ts: number;
  status: string;
  renderUrl?: string;
  decoratedUrl?: string;
}

const KEY = "clearvis-history";
const MAX = 50;

export function loadHistory(): HistoryEntry[] {
  try {
    const raw = localStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as HistoryEntry[]) : [];
  } catch {
    return [];
  }
}

// Upsert keyed by request text; newest first.
export function recordHistory(
  request: string,
  patch: { status?: string; renderUrl?: string; decoratedUrl?: string },
): void {
  try {
    const list = loadHistory();
    const prev = list.find((e) => e.request === request);
    const entry: HistoryEntry = {
      request,
      ts: Date.now(),
      status: patch.status ?? prev?.status ?? "",
      renderUrl: patch.renderUrl ?? prev?.renderUrl,
      decoratedUrl: patch.decoratedUrl ?? prev?.decoratedUrl,
    };
    localStorage.setItem(
      KEY,
      JSON.stringify([entry, ...list.filter((e) => e.request !== request)].slice(0, MAX)),
    );
  } catch {
    // storage unavailable
  }
}

export function clearHistory(): void {
  try {
    localStorage.removeItem(KEY);
  } catch {
    // storage unavailable
  }
}

export function newRenderId(): string {
  return `run-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

// Entries left in "rendering" (user navigated away mid-render): probe the expected URL.
// Returns true when any entry changed. Older than 20 min and still missing → "render_failed".
export async function refreshPendingRenders(fetchImpl: typeof fetch = fetch): Promise<boolean> {
  const list = loadHistory();
  let changed = false;
  for (const e of list) {
    if (e.status !== "rendering" || !e.renderUrl) continue;
    try {
      const res = await fetchImpl(e.renderUrl, { method: "HEAD" });
      if (res.ok) {
        e.status = "rendered";
        e.ts = Date.now();
        changed = true;
        continue;
      }
    } catch {
      // still pending
    }
    if (Date.now() - e.ts > 20 * 60_000) {
      e.status = "render_failed";
      changed = true;
    }
  }
  if (changed) {
    try {
      localStorage.setItem(KEY, JSON.stringify(list));
    } catch {
      // storage unavailable
    }
  }
  return changed;
}

export const SEEN_KEY = "clearvis-history-seen";

export function unseenRenderedCount(): number {
  let seen = 0;
  try {
    seen = Number(localStorage.getItem(SEEN_KEY) ?? 0);
  } catch {
    // storage unavailable
  }
  return loadHistory().filter((e) => e.status === "rendered" && e.ts > seen).length;
}

export function markHistorySeen(): void {
  try {
    localStorage.setItem(SEEN_KEY, String(Date.now()));
  } catch {
    // storage unavailable
  }
}
