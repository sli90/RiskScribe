/** Pipeline / UI status machine from ClearVis handoff */
export type PipelineStatus =
  | "idle"
  | "parsing"
  | "validated"
  | "story_spec_ready"
  | "data_missing"
  | "degraded_needs_review"
  | "framework_matched"
  | "variant_matched"
  | "visual_roles_assigned"
  | "scaffold_bound"
  | "skipped_degraded_input"
  | "error";

export type WizardStepId = "request" | "data" | "chart" | "story" | "layout" | "preview";

export const WIZARD_STEPS: { id: WizardStepId; label: string }[] = [
  { id: "request", label: "Request" },
  { id: "data", label: "Data" },
  { id: "chart", label: "Chart" },
  { id: "story", label: "Story" },
  { id: "layout", label: "Layout" },
  { id: "preview", label: "Preview" },
];

export interface EntityFields {
  topic: string;
  location: string;
  requestType: "Planning brief" | "Public warning" | "Comparison" | "Status";
  timeScope: string;
  audience: string;
}

export interface DataLayer {
  id: string;
  name: string;
  status: "verified" | "partial" | "missing";
  records: number;
  timeCoverage: string;
  source: string;
}

export interface MissingDataTarget {
  id: string;
  label: string;
  reason: string;
}

export interface DataAvailability {
  status: "available" | "missing";
  message: string;
  missingTargets: MissingDataTarget[];
}

export interface ChartSubtype {
  id: string;
  label: string;
  score: number;
  rank: number;
  reason: string;
}

export interface StoryRole {
  id: "hook_situation" | "evidence" | "context" | "action" | "source";
  label: string;
  job: string;
  blockTypes: string[];
  content: string;
  contentItems?: string[];
  detail?: string;
  status: "bound" | "not_available" | "degraded";
  required: boolean;
}

export interface FrameworkCandidate {
  id: string;
  name: string;
  rank: number;
  distance: number;
  members: number;
  stability: "confident" | "provisional";
  medoid: string;
  silhouette: "editorial-split" | "visual-block" | "multi-kpi" | "dense-report";
  decisiveDiff?: string;
}

export interface VariantCandidate {
  id: string;
  frameworkId: string;
  label: string;
  rank: number;
  distance: number;
  members: number;
  silhouette: "figure-dominant" | "text-dominant";
}

export interface TargetProfile {
  visual_to_text: number;
  count_chart: number;
  count_text: number;
  has_map: 0 | 1;
  has_kpi: 0 | 1;
  has_footer: 0 | 1;
}

export interface VisualRegion {
  id: string;
  role: "headline" | "kpi" | "chart" | "context" | "action" | "source";
  label: string;
  sizeHint: string;
  assignedContent: string;
  bound: boolean;
}

export interface PipelineResult {
  status: PipelineStatus;
  entities: EntityFields;
  dataLayers: DataLayer[];
  dataAvailability: DataAvailability;
  chartSubtypes: ChartSubtype[];
  selectedChartSubtypeId: string;
  storyRoles: StoryRole[];
  targetProfile: TargetProfile;
  frameworks: FrameworkCandidate[];
  selectedFrameworkId: string;
  variants: VariantCandidate[];
  selectedVariantId: string;
  scaffold: {
    regions: VisualRegion[];
    warnings: string[];
    coverageOk: boolean;
  };
  rawDebug: Record<string, unknown>;
}

export interface WizardOverrides {
  selected_chart_subtype?: string;
  selected_framework_id?: string;
  selected_variant_id?: string;
}
