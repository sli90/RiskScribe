import { delay } from "./utils";
import type {
  ChartSubtype,
  DataLayer,
  EntityFields,
  FrameworkCandidate,
  PipelineResult,
  PipelineStatus,
  StoryRole,
  TargetProfile,
  VariantCandidate,
  VisualRegion,
  WizardOverrides,
} from "./types";

const EXAMPLE_PROMPTS = [
  "What is the land cover distribution in Mobile County, Alabama?",
  "Compare recent rainfall for Mobile and Baldwin Counties, Alabama.",
  "Create a public warning about tomorrow's rainfall in Tuscaloosa County, Alabama.",
];

export { EXAMPLE_PROMPTS };

type Scenario = "land_cover" | "rainfall_compare" | "rainfall_warning";

function detectScenario(request: string): Scenario {
  const r = request.toLowerCase();
  if (r.includes("land cover") || r.includes("landcover")) return "land_cover";
  if (r.includes("compare") || (r.includes("mobile") && r.includes("baldwin")))
    return "rainfall_compare";
  return "rainfall_warning";
}

function buildEntities(scenario: Scenario): EntityFields {
  if (scenario === "land_cover") {
    return {
      topic: "Land cover",
      location: "Mobile County, Alabama",
      requestType: "Planning brief",
      timeScope: "Static baseline",
      audience: "Public planning",
    };
  }
  if (scenario === "rainfall_compare") {
    return {
      topic: "Rainfall",
      location: "Mobile & Baldwin Counties, Alabama",
      requestType: "Comparison",
      timeScope: "Last 30 days",
      audience: "Public briefing",
    };
  }
  return {
    topic: "Rainfall",
    location: "Tuscaloosa County, Alabama",
    requestType: "Public warning",
    timeScope: "Tomorrow",
    audience: "Public warning",
  };
}

function buildDataLayers(scenario: Scenario): DataLayer[] {
  if (scenario === "land_cover") {
    return [
      {
        id: "nlcd_2021",
        name: "NLCD 2021 (USGS)",
        status: "verified",
        records: 842189,
        timeCoverage: "2021 Baseline",
        source: "USGS",
      },
      {
        id: "usda_cdl",
        name: "USDA Cropland Data Layer",
        status: "verified",
        records: 512894,
        timeCoverage: "Annual 2022",
        source: "USDA",
      },
      {
        id: "al_gap",
        name: "AL Gap Analysis Project",
        status: "verified",
        records: 241582,
        timeCoverage: "Decadal Baseline",
        source: "AL GAP",
      },
    ];
  }
  if (scenario === "rainfall_compare") {
    return [
      {
        id: "rainfall_totals",
        name: "Rainfall totals (NWS AHPS)",
        status: "verified",
        records: 60,
        timeCoverage: "Last 30 days",
        source: "NWS",
      },
      {
        id: "flood_history",
        name: "Flood history (FEMA NFIP)",
        status: "partial",
        records: 12,
        timeCoverage: "Historical",
        source: "FEMA",
      },
    ];
  }
  return [
    {
      id: "rainfall_forecast",
      name: "Rainfall forecast (NWS NDFD)",
      status: "verified",
      records: 24,
      timeCoverage: "Tomorrow",
      source: "NWS",
    },
    {
      id: "flood_risk",
      name: "Flood risk context",
      status: "verified",
      records: 4,
      timeCoverage: "Current",
      source: "NWS / FEMA",
    },
  ];
}

function buildCharts(scenario: Scenario): ChartSubtype[] {
  if (scenario === "land_cover") {
    return [
      {
        id: "treemap",
        label: "Treemap",
        score: 92,
        rank: 1,
        reason: "part_to_whole is true with many or nested categories",
      },
      {
        id: "voronoi_treemap",
        label: "Voronoi Treemap",
        score: 82,
        rank: 2,
        reason: "same composition fit, organic packing variant",
      },
      {
        id: "proportional_area",
        label: "Proportional Area",
        score: 76,
        rank: 3,
        reason: "many category magnitudes as scaled areas",
      },
    ];
  }
  if (scenario === "rainfall_compare") {
    return [
      { id: "grouped_bar", label: "Grouped Bar", score: 88, rank: 1, reason: "multi-series comparison across two counties" },
      { id: "slope", label: "Slope Chart", score: 74, rank: 2, reason: "change between two periods by county" },
      { id: "small_multiples", label: "Small Multiples", score: 68, rank: 3, reason: "one panel per county, time series" },
    ];
  }
  return [
    { id: "kpi_map", label: "KPI + Map", score: 90, rank: 1, reason: "scalar forecast with spatial context" },
    { id: "bullet", label: "Bullet Gauge", score: 71, rank: 2, reason: "forecast vs typical threshold" },
    { id: "icon_array", label: "Icon Array", score: 63, rank: 3, reason: "public-friendly magnitude encoding" },
  ];
}

function buildStory(scenario: Scenario, entities: EntityFields): StoryRole[] {
  if (scenario === "land_cover") {
    return [
      {
        id: "hook_situation",
        label: "Hook / situation",
        job: "what, where, when",
        blockTypes: ["headline", "kpi"],
        content: "Land Cover | Mobile County, AL",
        detail: "KPI = Largest land cover: Forest, 32.63%",
        status: "bound",
        required: true,
      },
      {
        id: "evidence",
        label: "Evidence",
        job: "why believe it / how much",
        blockTypes: ["chart"],
        content: "Treemap over the 8 land-cover records",
        detail: "provenance class A",
        status: "bound",
        required: true,
      },
      {
        id: "context",
        label: "Context",
        job: "how unusual is this",
        blockTypes: [],
        content: "",
        detail: "no thresholds / references exist for this topic",
        status: "not_available",
        required: false,
      },
      {
        id: "action",
        label: "Action",
        job: "what to do",
        blockTypes: ["checklist"],
        content: "approved template TPL-LC-01",
        detail: '"Planning context" (class C)',
        status: "bound",
        required: true,
      },
      {
        id: "source",
        label: "Source",
        job: "who says so",
        blockTypes: ["footer"],
        content: "Sources: flai.tblandcover",
        status: "bound",
        required: true,
      },
    ];
  }
  if (scenario === "rainfall_compare") {
    return [
      {
        id: "hook_situation",
        label: "Hook / situation",
        job: "what, where, when",
        blockTypes: ["headline", "kpi"],
        content: `Rainfall | ${entities.location}`,
        detail: "KPI = Mobile 6.2in vs Baldwin 4.8in (30d)",
        status: "bound",
        required: true,
      },
      {
        id: "evidence",
        label: "Evidence",
        job: "why believe it / how much",
        blockTypes: ["chart"],
        content: "Grouped bar over 30-day rainfall totals",
        status: "bound",
        required: true,
      },
      {
        id: "context",
        label: "Context",
        job: "how unusual is this",
        blockTypes: ["text"],
        content: "Mobile totals sit above the 30-day local normal.",
        status: "bound",
        required: false,
      },
      {
        id: "action",
        label: "Action",
        job: "what to do",
        blockTypes: ["text"],
        content: "Monitor low-lying corridors in Mobile County.",
        status: "bound",
        required: true,
      },
      {
        id: "source",
        label: "Source",
        job: "who says so",
        blockTypes: ["footer"],
        content: "Sources: NWS AHPS daily totals",
        status: "bound",
        required: true,
      },
    ];
  }
  return [
    {
      id: "hook_situation",
      label: "Hook / situation",
      job: "what, where, when",
      blockTypes: ["headline", "kpi"],
      content: `Rainfall warning | ${entities.location}`,
      detail: "KPI = 2.5in expected tomorrow",
      status: "bound",
      required: true,
    },
    {
      id: "evidence",
      label: "Evidence",
      job: "why believe it / how much",
      blockTypes: ["chart"],
      content: "KPI + map over tomorrow's forecast",
      status: "bound",
      required: true,
    },
    {
      id: "context",
      label: "Context",
      job: "how unusual is this",
      blockTypes: ["text"],
      content: "Elevated runoff possible in poor-drainage areas.",
      status: "bound",
      required: false,
    },
    {
      id: "action",
      label: "Action",
      job: "what to do",
      blockTypes: ["checklist"],
      content: "Avoid flooded roadways. Never drive through standing water.",
      status: "bound",
      required: true,
    },
    {
      id: "source",
      label: "Source",
      job: "who says so",
      blockTypes: ["footer"],
      content: "Sources: NWS NDFD forecast",
      status: "bound",
      required: true,
    },
  ];
}

function buildTargetProfile(scenario: Scenario): TargetProfile {
  if (scenario === "land_cover") {
    return { visual_to_text: 0.5, count_chart: 1, count_text: 2, has_map: 0, has_kpi: 1, has_footer: 1 };
  }
  if (scenario === "rainfall_compare") {
    return { visual_to_text: 0.6, count_chart: 1, count_text: 3, has_map: 0, has_kpi: 1, has_footer: 1 };
  }
  return { visual_to_text: 0.55, count_chart: 1, count_text: 2, has_map: 1, has_kpi: 1, has_footer: 1 };
}

function buildFrameworks(): FrameworkCandidate[] {
  return [
    {
      id: "1",
      name: "Editorial split",
      rank: 1,
      distance: 0.21894,
      members: 72,
      stability: "provisional",
      medoid: "017_5-asthma-in-kids-infographic-steps-to-take-0",
      silhouette: "editorial-split",
    },
    {
      id: "0",
      name: "Visual block",
      rank: 2,
      distance: 0.28379,
      members: 131,
      stability: "confident",
      medoid: "111_emergency-events-can-impact-indoor-air-quality",
      silhouette: "visual-block",
      decisiveDiff: "has_footer 0.397 (only 60% of members have footers)",
    },
    {
      id: "3",
      name: "Multi-KPI banner",
      rank: 3,
      distance: 0.28605,
      members: 77,
      stability: "provisional",
      medoid: "184_healthbenefitsofpaadults16x9",
      silhouette: "multi-kpi",
      decisiveDiff: "has_footer 0.494; count_text 0.139",
    },
    {
      id: "2",
      name: "Dense report",
      rank: 4,
      distance: 0.31815,
      members: 130,
      stability: "confident",
      medoid: "413_wind-impacts-cat-4",
      silhouette: "dense-report",
      decisiveDiff: "has_footer 0.515; count_text 0.134",
    },
  ];
}

function buildVariants(frameworkId: string): VariantCandidate[] {
  return [
    {
      id: `${frameworkId}-0`,
      frameworkId,
      label: "figure-dominant",
      rank: 1,
      distance: 0.0589,
      members: 23,
      silhouette: "figure-dominant",
    },
    {
      id: `${frameworkId}-1`,
      frameworkId,
      label: "text-dominant",
      rank: 2,
      distance: 0.142,
      members: 18,
      silhouette: "text-dominant",
    },
  ];
}

function buildScaffoldRegions(story: StoryRole[], chart: ChartSubtype): VisualRegion[] {
  const byId = Object.fromEntries(story.map((s) => [s.id, s]));
  return [
    {
      id: "r-headline",
      role: "headline",
      label: "Headline region",
      sizeHint: "full width, 80px",
      assignedContent: byId.hook_situation?.content ?? "",
      bound: true,
    },
    {
      id: "r-kpi",
      role: "kpi",
      label: "KPI strip region",
      sizeHint: "full width, 48px",
      assignedContent: byId.hook_situation?.detail ?? "",
      bound: true,
    },
    {
      id: "r-chart",
      role: "chart",
      label: `${chart.label} chart region`,
      sizeHint: "60% width, ~300px",
      assignedContent: byId.evidence?.content ?? "",
      bound: true,
    },
    {
      id: "r-context",
      role: "context",
      label: "Context / map region",
      sizeHint: "180px",
      assignedContent: byId.context?.content ?? "",
      bound: byId.context?.status === "bound",
    },
    {
      id: "r-action",
      role: "action",
      label: "Action text region",
      sizeHint: "flexible",
      assignedContent: byId.action?.content ?? "",
      bound: true,
    },
    {
      id: "r-source",
      role: "source",
      label: "Source footer region",
      sizeHint: "full width, 40px",
      assignedContent: byId.source?.content ?? "",
      bound: true,
    },
  ];
}

export async function parseRequest(request: string): Promise<EntityFields> {
  await delay(450);
  if (!request.trim()) {
    throw new Error("Request text is required.");
  }
  return buildEntities(detectScenario(request));
}

export async function runPipeline(
  request: string,
  entities: EntityFields,
  overrides: WizardOverrides = {},
): Promise<PipelineResult> {
  await delay(700);

  const scenario = detectScenario(request);
  const dataLayers = buildDataLayers(scenario);
  const missingRequired = dataLayers.some((l) => l.status === "missing");

  const chartSubtypes = buildCharts(scenario);
  const selectedChart =
    chartSubtypes.find((c) => c.id === overrides.selected_chart_subtype) ?? chartSubtypes[0];

  const storyRoles = buildStory(scenario, entities);
  const targetProfile = buildTargetProfile(scenario);

  if (missingRequired) {
    return {
      status: "degraded_needs_review",
      entities,
      dataLayers,
      chartSubtypes,
      selectedChartSubtypeId: selectedChart.id,
      storyRoles,
      targetProfile,
      frameworks: [],
      selectedFrameworkId: "",
      variants: [],
      selectedVariantId: "",
      scaffold: { regions: [], warnings: ["Required data layer is missing."], coverageOk: false },
      rawDebug: { scenario, overrides, note: "degraded — layout steps skipped" },
    };
  }

  const frameworks = buildFrameworks();
  const selectedFramework =
    frameworks.find((f) => f.id === overrides.selected_framework_id) ?? frameworks[0];
  const variants = buildVariants(selectedFramework.id);
  const selectedVariant =
    variants.find((v) => v.id === overrides.selected_variant_id) ?? variants[0];
  const regions = buildScaffoldRegions(storyRoles, selectedChart);

  const status: PipelineStatus = "scaffold_bound";

  return {
    status,
    entities,
    dataLayers,
    chartSubtypes,
    selectedChartSubtypeId: selectedChart.id,
    storyRoles,
    targetProfile,
    frameworks,
    selectedFrameworkId: selectedFramework.id,
    variants,
    selectedVariantId: selectedVariant.id,
    scaffold: {
      regions,
      warnings: ["Source block missing temporal validation"],
      coverageOk: true,
    },
    rawDebug: {
      scenario,
      overrides,
      selected_chart_subtype: selectedChart.id,
      selected_framework_id: selectedFramework.id,
      selected_variant_id: selectedVariant.id,
      framework_rankings: frameworks.map((f) => ({ id: f.id, rank: f.rank, distance: f.distance })),
      variant_rankings: variants.map((v) => ({ id: v.id, rank: v.rank, distance: v.distance })),
      status_chain: [
        "validated",
        "story_spec_ready",
        "framework_matched",
        "variant_matched",
        "visual_roles_assigned",
        "scaffold_bound",
      ],
    },
  };
}

/** Simulate partial pipeline refresh after override changes */
export async function refreshAfterChartChange(
  previous: PipelineResult,
  chartSubtypeId: string,
  request: string,
): Promise<PipelineResult> {
  return runPipeline(request, previous.entities, {
    selected_chart_subtype: chartSubtypeId,
    selected_framework_id: previous.selectedFrameworkId,
    selected_variant_id: previous.selectedVariantId,
  });
}

export async function refreshAfterFrameworkChange(
  previous: PipelineResult,
  frameworkId: string,
  request: string,
): Promise<PipelineResult> {
  return runPipeline(request, previous.entities, {
    selected_chart_subtype: previous.selectedChartSubtypeId,
    selected_framework_id: frameworkId,
    // variant reset — rank 1 of new framework
  });
}

export async function refreshAfterVariantChange(
  previous: PipelineResult,
  variantId: string,
  request: string,
): Promise<PipelineResult> {
  return runPipeline(request, previous.entities, {
    selected_chart_subtype: previous.selectedChartSubtypeId,
    selected_framework_id: previous.selectedFrameworkId,
    selected_variant_id: variantId,
  });
}
