export const RUN_STATUSES = [
  "completed", "needs_data", "validation_failed", "unsupported_chart",
  "no_feasible_layout", "configuration_error", "error",
] as const;

export type RunStatus = (typeof RUN_STATUSES)[number];
export type Orientation = "portrait" | "landscape";
export type SourceTable = Record<string, unknown>;

export const DECORATION_MODELS = ["gpt", "claude", "gemini"] as const;
export type DecorationModel = (typeof DECORATION_MODELS)[number];

export interface DecorationResult {
  status: "completed" | "completed_with_warnings" | "failed";
  model: DecorationModel;
  route?: "immersive_in_place" | "expanded_editorial_spread";
  message?: string;
  artifact_urls: Record<string, string>;
}

export interface RequirementInput {
  request: string;
  orientation: Orientation;
  tables?: SourceTable[];
}

export interface VerifiedRun {
  status: RunStatus;
  message: string;
  run_id?: string;
  artifacts: Record<string, string>;
  artifact_urls: Record<string, string>;
  summary?: Record<string, unknown>;
  checks?: unknown;
  error_code?: string;
}

export const STATUS_LABELS: Record<RunStatus, string> = {
  completed: "Verified SVG ready",
  needs_data: "More source data needed",
  validation_failed: "Validation did not pass",
  unsupported_chart: "Chart is not supported",
  no_feasible_layout: "Content does not fit",
  configuration_error: "Service needs configuration",
  error: "Run could not finish",
};

export function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export function parseSourceTables(value: unknown): SourceTable[] {
  const tables = isRecord(value) ? value.tables : value;
  if (!Array.isArray(tables) || !tables.length || tables.length > 100 || !tables.every(isRecord)) {
    throw new Error("Source data must be a nonempty JSON array of table objects (or an object with a tables array), with at most 100 tables.");
  }
  return tables;
}
