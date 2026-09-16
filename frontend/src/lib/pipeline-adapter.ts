// Relative imports only (no "@/") so this can run under plain `node --test`.
import type {
  ChartSubtype,
  DataAvailability,
  DataLayer,
  EntityFields,
  FrameworkCandidate,
  PipelineResult,
  PipelineStatus,
  StoryRole,
  TargetProfile,
  VariantCandidate,
  VisualRegion,
} from "./types";

/* eslint-disable @typescript-eslint/no-explicit-any */

const REQUEST_TYPE_MAP: Record<string, EntityFields["requestType"]> = {
  risk_brief: "Planning brief",
  warning: "Public warning",
  comparison: "Comparison",
  status: "Status",
};

const FRAMEWORK_SILHOUETTE: Record<string, FrameworkCandidate["silhouette"]> = {
  "1": "editorial-split",
  "0": "visual-block",
  "3": "multi-kpi",
  "2": "dense-report",
};

const BLOCK_TYPE_ROLE: Record<string, VisualRegion["role"]> = {
  headline: "headline",
  kpi: "kpi",
  chart: "chart",
  map: "chart",
  checklist: "action",
  footer: "source",
  text: "context",
};

const STORY_ROLE_FALLBACK: Record<string, VisualRegion["role"]> = {
  hook_situation: "headline",
  evidence: "chart",
  context: "context",
  action: "action",
  source: "source",
};

function capitaliseFirst(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

// "land_cover_distribution" -> "Land cover distribution"
function humaniseWords(s: string): string {
  return capitaliseFirst(s.replace(/_/g, " "));
}

function buildEntities(raw: any): EntityFields {
  const record = raw.step1.record;
  const bucket = raw.phase2.time_context.bucket;
  const audience = raw.phase2.entities.audience?.[0];
  return {
    topic: humaniseWords(record.topic),
    location: record.location.raw,
    requestType: REQUEST_TYPE_MAP[record.request_type] ?? "Planning brief",
    timeScope: bucket === "current" ? "Current" : capitaliseFirst(String(bucket)),
    audience: audience === "general_public" ? "Public planning" : audience ? capitaliseFirst(audience) : "Public planning",
  };
}

function buildDataLayers(
  raw: any,
  entities: EntityFields,
  availability: DataAvailability,
): DataLayer[] {
  const targets = raw.phase2?.data_retrieval?.targets ?? {};
  const retrievalPlan = raw.phase2?.retrieval_plan ?? [];
  const planById = new Map<string, any>(
    retrievalPlan
      .filter((item: any) => item?.target_id)
      .map((item: any) => [String(item.target_id), item]),
  );
  const missingById = new Map(availability.missingTargets.map((target) => [target.id, target]));
  const targetIds = new Set<string>([
    ...planById.keys(),
    ...Object.keys(targets),
    ...missingById.keys(),
  ]);

  return [...targetIds].map((id) => {
    const target = targets[id] ?? {};
    const plan = planById.get(id) ?? {};
    const missingTarget = missingById.get(id);
    const records = Array.isArray(target.records) ? target.records : [];
    const validEmptyResult = [
      "historical_event_record",
      "spatial_asset_inventory",
      "spatial_hazard_layer",
    ].includes(plan.retrieval_kind);
    const confirmedMissing = [
      "not_available",
      "unavailable",
      "no_records",
      "county_not_found",
      "no_location",
    ].includes(target.status);
    const status: DataLayer["status"] =
      target.status === "ok" && (records.length || validEmptyResult)
        ? "verified"
        : missingTarget || confirmedMissing || (target.status === "ok" && !records.length)
          ? "missing"
          : "partial";
    const sourceMetadata = target.source ?? {};
    const explicitSource =
      sourceMetadata.display_name ?? sourceMetadata.dataset_name ?? sourceMetadata.dataset;
    const agencySource = [sourceMetadata.agency, sourceMetadata.system]
      .filter(Boolean)
      .join(" ");
    return {
      id,
      name: String(target.label ?? plan.label ?? missingTarget?.label ?? humaniseWords(id)),
      status,
      records: records.length,
      timeCoverage: entities.timeScope,
      source: (explicitSource ?? agencySource) || "RiskScribe data snapshot",
    };
  });
}

function buildDataAvailability(raw: any): DataAvailability {
  const availability = raw.data_availability ?? {};
  const missingTargets = (availability.missing_targets ?? []).map((target: any) => ({
    id: String(target.id ?? "unknown"),
    label: String(target.label ?? humaniseWords(String(target.id ?? "unknown"))),
    reason: String(target.reason ?? "Required records are not available in the database."),
  }));
  const missing = availability.status === "missing" || raw.status === "data_missing";

  return {
    status: missing ? "missing" : "available",
    message: String(
      availability.message ??
        (missing
          ? "The database does not contain all records required for this request."
          : "The required data is available."),
    ),
    missingTargets,
  };
}

function buildCharts(raw: any): { chartSubtypes: ChartSubtype[]; selectedChartSubtypeId: string } {
  const chartSelection = raw.phase2?.chart_selection ?? {};
  const subtypes = chartSelection.recommended_subtypes ?? [];
  const chartSubtypes: ChartSubtype[] = subtypes.map((s: any) => ({
    id: s.subtype,
    label: s.subtype,
    score: s.score,
    rank: s.rank,
    reason: s.reason,
  }));
  const selected =
    chartSelection.selected_subtype?.subtype ??
    subtypes.find((s: any) => s.rank === 1)?.subtype ??
    chartSubtypes[0]?.id ??
    "";
  return { chartSubtypes, selectedChartSubtypeId: selected };
}

// priority chain: block's own content -> chart template -> first checklist item -> ""
function firstBlockContent(first: any): string {
  if (!first) return "";
  if (first.content !== undefined) {
    return typeof first.content === "string" ? first.content : JSON.stringify(first.content);
  }
  if (first.block_type === "chart") {
    return `${first.chart_subtype} over the retrieved records`;
  }
  if (first.items) {
    return first.items[0] ?? "";
  }
  return "";
}

function blockContentItems(block: any): string[] {
  if (!block) return [];
  if (block.block_type === "kpi") return [];
  if (block.block_type === "footer" && Array.isArray(block.source_tables)) {
    const publicLabels = [
      ...(block.data_sources ?? []),
      ...(block.knowledge_graph_sources ?? []).map((label: string) => `KG: ${label}`),
      ...(block.guidance_sources ?? []),
    ].filter((label): label is string => typeof label === "string" && Boolean(label.trim()));
    return [
      `Sources: ${publicLabels.length ? publicLabels.join(", ") : "RiskScribe data snapshot"}`,
    ];
  }
  if (Array.isArray(block.items)) {
    return block.items
      .filter((item: unknown) => typeof item === "string" && item.trim())
      .map((item: string) => item.trim());
  }
  const content = typeof block.content === "object" ? "" : firstBlockContent(block).trim();
  return content ? [content] : [];
}

function buildStoryRoles(raw: any): StoryRole[] {
  const roles = raw.step2?.story_spec?.roles ?? [];
  return roles.map((role: any) => {
    const blocks = role.blocks ?? [];
    const first = blocks[0];
    const contentItems = blocks.flatMap(blockContentItems);
    let detail: string | undefined;
    if (role.role === "hook_situation") {
      const kpi = blocks[1];
      const c = kpi?.content;
      if (c && typeof c === "object") {
        const unit = c.unit ? (c.unit === "%" ? c.unit : ` ${c.unit}`) : "";
        detail = c.value !== undefined ? `KPI = ${c.label}, ${c.value}${unit}` : c.reason;
      }
    } else if (role.role === "evidence") {
      if (first?.provenance_class) detail = `provenance class ${first.provenance_class}`;
    } else if (role.role === "context") {
      if (blocks.length === 0) detail = "no thresholds / references exist for this topic";
    }
    if (blocks.length === 0 && role.status === "degraded") detail = "required content missing — run is degraded";
    return {
      id: role.role,
      label: role.role,
      job: role.communicative_job,
      blockTypes: Array.from(new Set<string>(blocks.map((b: any) => b.block_type))),
      content: contentItems[0] ?? "",
      contentItems,
      detail,
      status: role.status,
      required: !role.optional,
    };
  });
}

function buildTargetProfile(raw: any): TargetProfile {
  const tp = raw.step2?.target_profile;
  if (!tp) {
    return {
      visual_to_text: 0,
      count_chart: 0,
      count_text: 0,
      has_map: 0,
      has_kpi: 0,
      has_footer: 0,
    };
  }
  return {
    visual_to_text: tp.continuous.visual_to_text.raw_value,
    count_chart: tp.continuous.count_chart.raw_value,
    count_text: tp.continuous.count_text.raw_value,
    has_map: tp.binary.has_map,
    has_kpi: tp.binary.has_kpi,
    has_footer: tp.binary.has_footer,
  };
}

function buildFrameworks(raw: any): { frameworks: FrameworkCandidate[]; selectedFrameworkId: string } {
  const rankings = [...(raw.step3.framework_rankings ?? [])].sort((a: any, b: any) => a.distance - b.distance);
  const frameworks: FrameworkCandidate[] = rankings.map((f: any, i: number) => {
    const id = String(f.framework_id);
    const fw: FrameworkCandidate = {
      id,
      // mentor's instruction: plain numeric identifiers, matching the ids in the walkthrough PDF
      name: `Framework ${id}`,
      rank: i + 1,
      distance: f.distance,
      members: f.member_count,
      stability: f.framework_stability,
      medoid: f.framework_medoid_document_id,
      silhouette: FRAMEWORK_SILHOUETTE[id] ?? "dense-report",
    };
    if (i > 0) {
      const prev = rankings[i - 1];
      let best: { feature: string; diff: number } | null = null;
      for (const pf of f.per_feature ?? []) {
        const prevPf = (prev.per_feature ?? []).find((x: any) => x.feature === pf.feature);
        if (!prevPf) continue;
        const diff = pf.distance - prevPf.distance;
        if (!best || Math.abs(diff) > Math.abs(best.diff)) best = { feature: pf.feature, diff };
      }
      if (best) fw.decisiveDiff = `${best.feature} ${best.diff.toFixed(3)}`;
    }
    return fw;
  });
  return { frameworks, selectedFrameworkId: String(raw.step3.selected_framework?.framework_id ?? "") };
}

function buildVariants(raw: any): { variants: VariantCandidate[]; selectedVariantId: string } {
  const rankings = [...(raw.step4.variant_rankings ?? [])].sort((a: any, b: any) => a.distance - b.distance);
  const variants: VariantCandidate[] = rankings.map((v: any, i: number) => ({
    id: `${v.framework_id}-${v.variant_id_within_framework}`,
    frameworkId: v.framework_id,
    label: v.variant_label,
    rank: i + 1,
    distance: v.distance,
    members: v.member_count,
    silhouette: v.variant_label === "text-dominant" ? "text-dominant" : "figure-dominant",
  }));
  const sel = raw.step4.selected_variant;
  const selectedVariantId = sel ? `${sel.framework_id}-${sel.variant_id_within_framework}` : "";
  return { variants, selectedVariantId };
}

function buildScaffold(raw: any): { regions: VisualRegion[]; warnings: string[]; coverageOk: boolean } {
  const step5 = raw.step5;
  if (!step5) {
    return { regions: [], warnings: ["No compatible layout found for this framework/variant."], coverageOk: false };
  }
  const bindings = step5.content_bindings ?? [];
  const regions: VisualRegion[] = bindings.map((b: any) => {
    const role = BLOCK_TYPE_ROLE[b.block_type] ?? STORY_ROLE_FALLBACK[b.story_role] ?? "context";
    const bbox = b.region?.bbox_norm;
    const sizeHint = bbox
      ? `${Math.round((bbox.x2 - bbox.x1) * 100)}% × ${Math.round((bbox.y2 - bbox.y1) * 100)}%`
      : "—";
    return {
      id: b.binding_id,
      role,
      label: `${humaniseWords(b.block_type)} region`,
      sizeHint,
      assignedContent: b.content_summary ?? "",
      bound: b.status === "bound",
    };
  });
  const audit = step5.coverage_audit ?? {};
  const warnings: string[] = [...(audit.missing_required_blocks ?? []), ...(audit.optional_unbound_blocks ?? [])];
  if (raw.status === "degraded_needs_review") {
    for (const m of raw.step2?.completeness_audit?.missing ?? []) {
      warnings.push(`Missing required element: ${m}`);
    }
  }
  return { regions, warnings, coverageOk: audit.status === "pass" };
}

export function toPipelineResult(raw: any): PipelineResult {
  const entities = buildEntities(raw);
  const dataAvailability = buildDataAvailability(raw);
  const dataLayers = buildDataLayers(raw, entities, dataAvailability);
  const { chartSubtypes, selectedChartSubtypeId } = buildCharts(raw);
  const storyRoles = buildStoryRoles(raw);
  const targetProfile = buildTargetProfile(raw);

  let frameworks: FrameworkCandidate[] = [];
  let selectedFrameworkId = "";
  let variants: VariantCandidate[] = [];
  let selectedVariantId = "";
  let scaffold = { regions: [] as VisualRegion[], warnings: [] as string[], coverageOk: false };

  if (dataAvailability.status === "missing") {
    scaffold.warnings = [
      dataAvailability.message,
      ...dataAvailability.missingTargets.map(
        (target) => `${target.label}: ${target.reason}`,
      ),
    ];
  } else if (raw.step3) {
    ({ frameworks, selectedFrameworkId } = buildFrameworks(raw));
    ({ variants, selectedVariantId } = buildVariants(raw));
    scaffold = buildScaffold(raw);
  } else {
    for (const m of raw.step2?.completeness_audit?.missing ?? []) {
      scaffold.warnings.push(`Missing required element: ${m}`);
    }
  }

  const rawDebug = { ...raw };
  delete rawDebug.step45;

  return {
    status: raw.status as PipelineStatus,
    entities,
    dataLayers,
    dataAvailability,
    chartSubtypes,
    selectedChartSubtypeId,
    storyRoles,
    targetProfile,
    frameworks,
    selectedFrameworkId,
    variants,
    selectedVariantId,
    scaffold,
    rawDebug,
  };
}
