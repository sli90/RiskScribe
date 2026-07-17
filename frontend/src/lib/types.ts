/** Pipeline / UI status machine from ClearVis handoff */
export type PipelineStatus =
  | "idle"
  | "parsing"
  | "validated"
  | "story_spec_ready"
  | "degraded_needs_review"
  | "framework_matched"
  | "variant_matched"
  | "visual_roles_assigned"
  | "scaffold_bound"
  | "skipped_degraded_input"
  | "error";

export type WizardStepId =
  | "request"
  | "entities"
  | "data"
  | "chart"
  | "story"
  | "framework"
  | "variant"
  | "scaffold"
  | "export";

export const WIZARD_STEPS: {
  id: WizardStepId;
  label: string;
  shortLabel: string;
  description: string;
}[] = [
  {
    id: "request",
    label: "Describe request",
    shortLabel: "Request",
    description: "Enter a plain-language hazard or data request",
  },
  {
    id: "entities",
    label: "Confirm intent",
    shortLabel: "Intent",
    description: "Review topic, location, time, and audience",
  },
  {
    id: "data",
    label: "Data & evidence",
    shortLabel: "Data",
    description: "Review retrieved layers and source availability",
  },
  {
    id: "chart",
    label: "Chart choice",
    shortLabel: "Chart",
    description: "Confirm a compatible chart subtype",
  },
  {
    id: "story",
    label: "Story blocks",
    shortLabel: "Story",
    description: "Review fact-locked story roles",
  },
  {
    id: "framework",
    label: "Layout framework",
    shortLabel: "Layout",
    description: "Confirm a ranked layout family",
  },
  {
    id: "variant",
    label: "Layout variant",
    shortLabel: "Variant",
    description: "Confirm a variant inside the framework",
  },
  {
    id: "scaffold",
    label: "Scaffold review",
    shortLabel: "Scaffold",
    description: "Review region assignments and bindings",
  },
  {
    id: "export",
    label: "Generate & export",
    shortLabel: "Export",
    description: "Scaffold ready; renderer is a future step",
  },
];

export type RequestType = "warning" | "comparison" | "status" | "brief";

export interface EntityFields {
  topic: string;
  location: string;
  county?: string;
  state?: string;
  fips?: string;
  requestType: RequestType;
  timeScope: string;
  audience: string;
  dataLayers: string[];
}

export interface DataLayer {
  id: string;
  name: string;
  status: "available" | "partial" | "missing";
  records: number;
  source: string;
  notes?: string;
}

export interface ChartSubtype {
  id: string;
  label: string;
  description: string;
  dataShape: string;
  rank: number;
}

export interface StoryRole {
  id: "hook_situation" | "evidence" | "context" | "action" | "source";
  label: string;
  content: string;
  factLocked: boolean;
  complete: boolean;
  evidenceIds?: string[];
}

export interface FrameworkCandidate {
  id: string;
  name: string;
  family: string;
  description: string;
  fitDistance: number;
  rank: number;
  regionSummary: string[];
  silhouette: "A" | "B" | "C" | "D";
}

export interface VariantCandidate {
  id: string;
  frameworkId: string;
  name: string;
  label: string;
  description: string;
  fitDistance: number;
  rank: number;
  composition: string;
}

export interface VisualRegion {
  id: string;
  role: "headline" | "kpi" | "chart" | "map" | "context" | "action" | "source" | "decoration";
  label: string;
  assignedContent: string;
  bound: boolean;
  warning?: string;
}

export interface ScaffoldBinding {
  regions: VisualRegion[];
  warnings: string[];
  coverageOk: boolean;
}

export interface CompletenessAudit {
  requiredEvidence: boolean;
  storyRolesComplete: boolean;
  sourcesPresent: boolean;
  issues: string[];
}

export interface PipelineResult {
  status: PipelineStatus;
  entities: EntityFields;
  dataLayers: DataLayer[];
  chartSubtypes: ChartSubtype[];
  selectedChartSubtypeId: string;
  storyRoles: StoryRole[];
  completeness: CompletenessAudit;
  frameworks: FrameworkCandidate[];
  selectedFrameworkId: string;
  variants: VariantCandidate[];
  selectedVariantId: string;
  scaffold: ScaffoldBinding;
  rawDebug: Record<string, unknown>;
}

export interface WizardOverrides {
  selected_chart_subtype?: string;
  selected_framework_id?: string;
  selected_variant_id?: string;
}
