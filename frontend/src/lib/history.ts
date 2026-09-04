// Request/render history, persisted per-browser in localStorage. The rendered
// SVGs themselves live in public/renders/ on disk, so links stay valid across
// dev-server restarts.

export interface HistoryEntry {
  request: string;
  ts: number;
  status: string;
  renderUrl?: string;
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
  patch: { status?: string; renderUrl?: string },
): void {
  try {
    const list = loadHistory();
    const prev = list.find((e) => e.request === request);
    const entry: HistoryEntry = {
      request,
      ts: Date.now(),
      status: patch.status ?? prev?.status ?? "",
      renderUrl: patch.renderUrl ?? prev?.renderUrl,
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
