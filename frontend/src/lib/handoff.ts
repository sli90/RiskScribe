// Chat context handed over from the AI Assist Map via the URL hash
// (#handoff=<urlencoded JSON>). The fragment never reaches the server.
export interface HandoffMessage { role: "user" | "bot"; text: string }
export interface Handoff {
  v: 1;
  source: string;
  county?: string;
  question: string;
  messages: HandoffMessage[];
}

export function parseHandoffHash(hash: string): Handoff | null {
  const m = /^#handoff=(.+)$/.exec(hash);
  if (!m) return null;
  try {
    const h = JSON.parse(decodeURIComponent(m[1]));
    if (h?.v !== 1 || typeof h.question !== "string" || !Array.isArray(h.messages)) return null;
    if (!h.messages.every((msg: unknown) => {
      const mm = msg as { role?: unknown; text?: unknown };
      return (mm.role === "user" || mm.role === "bot") && typeof mm.text === "string";
    })) return null;
    return h as Handoff;
  } catch {
    return null;
  }
}
