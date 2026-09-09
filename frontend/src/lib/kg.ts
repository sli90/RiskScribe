// Knowledge-graph evidence from the AI Assist Map's FAISS ontology router.
// Disabled (returns null) unless NEXT_PUBLIC_MAP_URL is set.
export interface KgEvidence {
  label: string;
  parent_label: string;
  grounded: boolean;
  triggering_concept?: string;
  source_file?: string;
  source_link?: string;
}
export interface KgContext {
  concepts: string[];
  matched_classes: { label: string }[];
  evidence: KgEvidence[];
  graph_paths: string[];
}

export const MAP_URL = process.env.NEXT_PUBLIC_MAP_URL ?? "";
const cache = new Map<string, KgContext>();

export async function fetchKgContext(query: string, signal?: AbortSignal): Promise<KgContext | null> {
  if (!MAP_URL || !query.trim()) return null;
  const hit = cache.get(query);
  if (hit) return hit;
  try {
    const res = await fetch(`${MAP_URL}/api/kg-context`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ query }),
      signal,
    });
    if (!res.ok) return null;
    const ctx = (await res.json()) as KgContext;
    cache.set(query, ctx);
    return ctx;
  } catch {
    return null;
  }
}
