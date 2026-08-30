/** Wire types for the future ClearVis HTTP API — see docs/API.md.
 *  Field names follow docs/framework-selection-explanation.pdf; verify against real outputs. */

export interface Step1Intent {
  request: string;
  entities: { topic: string; location: string; request_type: string };
  data_shape: {
    temporal: boolean; part_to_whole: boolean; n_series: number;
    n_categories: "one" | "few" | "many"; reference_cmp: boolean; two_quantitative: boolean;
    flow: boolean; hierarchical: boolean; spatial: boolean; single_value: boolean;
  };
  chart_selection: {
    category: string;
    recommended_subtypes: { rank: number; subtype: string; score: number; reason: string }[];
  };
}

export interface Step2StorySpec {
  status: "story_spec_ready" | "degraded_needs_review";
  story_roles: {
    role: "hook_situation" | "evidence" | "context" | "action" | "source";
    job: string;
    blocks: { block_type: string; content: string; provenance_class?: string }[];
    status: "bound" | "not_available" | "degraded";
    required: boolean;
  }[];
  target_profile: {
    visual_to_text: number; count_chart: number; count_text: number;
    has_map: 0 | 1; has_kpi: 0 | 1; has_footer: 0 | 1;
  };
}

export interface Step3FrameworkMatch {
  method: string;
  framework_rankings: {
    rank: number; framework_id: string; distance: number; members: number;
    stability: "confident" | "provisional"; jaccard: number; medoid_document_id: string;
    decisive_differences?: string;
  }[];
  selected_framework: string;
}

export interface Step4VariantMatch {
  framework_id: string;
  variant_rankings: { rank: number; variant_id: string; label: string; distance: number; members: number }[];
  selected_variant: string;
}

export interface RunOverrides {
  selected_chart_subtype?: string;
  selected_framework_id?: string;
  selected_variant_id?: string;
}
