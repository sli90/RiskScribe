import { delay } from "./utils";
import type {
  ChartSubtype,
  DataLayer,
  EntityFields,
  FrameworkCandidate,
  PipelineResult,
  PipelineStatus,
  ScaffoldBinding,
  StoryRole,
  VariantCandidate,
  WizardOverrides,
} from "./types";

const EXAMPLE_PROMPTS = [
  "What is the land cover distribution in Mobile County, Alabama?",
  "Compare recent rainfall for Mobile and Baldwin Counties, Alabama.",
  "Create a public warning about tomorrow's rainfall in Tuscaloosa County, Alabama.",
];

export { EXAMPLE_PROMPTS };

function detectScenario(request: string): "land_cover" | "rainfall_compare" | "rainfall_warning" {
  const r = request.toLowerCase();
  if (r.includes("land cover") || r.includes("landcover")) return "land_cover";
  if (r.includes("compare") || (r.includes("mobile") && r.includes("baldwin")))
    return "rainfall_compare";
  return "rainfall_warning";
}

function buildEntities(scenario: ReturnType<typeof detectScenario>, request: string): EntityFields {
  if (scenario === "land_cover") {
    return {
      topic: "land_cover",
      location: "Mobile County, Alabama",
      county: "Mobile County",
      state: "Alabama",
      fips: "01097",
      requestType: "brief",
      timeScope: "latest available",
      audience: "planning brief",
      dataLayers: ["land_cover_distribution"],
    };
  }
  if (scenario === "rainfall_compare") {
    return {
      topic: "rainfall",
      location: "Mobile County & Baldwin County, Alabama",
      county: "Mobile County, Baldwin County",
      state: "Alabama",
      fips: "01097,01003",
      requestType: "comparison",
      timeScope: "last 30 days",
      audience: "public briefing",
      dataLayers: ["rainfall", "flood_history"],
    };
  }
  return {
    topic: "rainfall",
    location: "Tuscaloosa County, Alabama",
    county: "Tuscaloosa County",
    state: "Alabama",
    fips: "01125",
    requestType: "warning",
    timeScope: "tomorrow",
    audience: "public warning",
    dataLayers: ["rainfall_forecast", "flood_risk"],
  };
}

function buildDataLayers(scenario: ReturnType<typeof detectScenario>): DataLayer[] {
  if (scenario === "land_cover") {
    return [
      {
        id: "land_cover_distribution",
        name: "Land cover distribution",
        status: "available",
        records: 8,
        source: "NLCD / USGS (mock)",
        notes: "Class percentages for Mobile County",
      },
      {
        id: "county_boundary",
        name: "County boundary",
        status: "available",
        records: 1,
        source: "Census TIGER (mock)",
      },
    ];
  }
  if (scenario === "rainfall_compare") {
    return [
      {
        id: "rainfall",
        name: "Recent rainfall totals",
        status: "available",
        records: 60,
        source: "NWS AHPS (mock)",
        notes: "Daily totals, last 30 days",
      },
      {
        id: "flood_history",
        name: "Flood history",
        status: "partial",
        records: 12,
        source: "FEMA NFIP claims (mock)",
        notes: "Partial coverage for Baldwin County",
      },
    ];
  }
  return [
    {
      id: "rainfall_forecast",
      name: "Rainfall forecast",
      status: "available",
      records: 24,
      source: "NWS NDFD (mock)",
      notes: "Tomorrow valid period",
    },
    {
      id: "flood_risk",
      name: "Flood risk context",
      status: "available",
      records: 4,
      source: "NWS / FEMA (mock)",
    },
  ];
}

function buildCharts(scenario: ReturnType<typeof detectScenario>): ChartSubtype[] {
  if (scenario === "land_cover") {
    return [
      {
        id: "Treemap",
        label: "Treemap",
        description: "Part-to-whole land cover classes",
        dataShape: "categorical proportions",
        rank: 1,
      },
      {
        id: "StackedBar",
        label: "Stacked bar",
        description: "Horizontal composition of classes",
        dataShape: "categorical proportions",
        rank: 2,
      },
      {
        id: "Donut",
        label: "Donut",
        description: "Simple share overview with KPI center",
        dataShape: "categorical proportions",
        rank: 3,
      },
    ];
  }
  if (scenario === "rainfall_compare") {
    return [
      {
        id: "GroupedBar",
        label: "Grouped bar",
        description: "Side-by-side county rainfall totals",
        dataShape: "multi-series comparison",
        rank: 1,
      },
      {
        id: "Slope",
        label: "Slope chart",
        description: "Change between periods by county",
        dataShape: "multi-series comparison",
        rank: 2,
      },
      {
        id: "SmallMultiples",
        label: "Small multiples",
        description: "One sparkline panel per county",
        dataShape: "time series × category",
        rank: 3,
      },
    ];
  }
  return [
    {
      id: "KPI_Map",
      label: "KPI + map",
      description: "Headline value with county silhouette",
      dataShape: "scalar + spatial unit",
      rank: 1,
    },
    {
      id: "Bullet",
      label: "Bullet gauge",
      description: "Forecast vs typical threshold",
      dataShape: "scalar + threshold",
      rank: 2,
    },
    {
      id: "IconArray",
      label: "Icon array",
      description: "Public-friendly magnitude encoding",
      dataShape: "scalar",
      rank: 3,
    },
  ];
}

function buildStory(
  scenario: ReturnType<typeof detectScenario>,
  entities: EntityFields,
): StoryRole[] {
  if (scenario === "land_cover") {
    return [
      {
        id: "hook_situation",
        label: "Headline / situation",
        content: `Land cover distribution in ${entities.location}`,
        factLocked: false,
        complete: true,
      },
      {
        id: "evidence",
        label: "Evidence",
        content:
          "Forest 38% · Developed 22% · Wetlands 18% · Agriculture 12% · Other 10% (mock NLCD classes).",
        factLocked: true,
        complete: true,
        evidenceIds: ["land_cover_distribution"],
      },
      {
        id: "context",
        label: "Context",
        content:
          "Wetland and forest share is relevant for flood retention and heat mitigation planning.",
        factLocked: false,
        complete: true,
      },
      {
        id: "action",
        label: "Action",
        content: "Use class shares when prioritizing conservation and development review areas.",
        factLocked: false,
        complete: true,
      },
      {
        id: "source",
        label: "Source",
        content: "NLCD land cover (mock retrieval) · County: Mobile, AL · FIPS 01097",
        factLocked: true,
        complete: true,
        evidenceIds: ["land_cover_distribution"],
      },
    ];
  }
  if (scenario === "rainfall_compare") {
    return [
      {
        id: "hook_situation",
        label: "Headline / situation",
        content: "Recent rainfall comparison: Mobile vs Baldwin Counties",
        factLocked: false,
        complete: true,
      },
      {
        id: "evidence",
        label: "Evidence",
        content:
          "Mobile County: 6.2 in · Baldwin County: 4.8 in over the last 30 days (mock NWS totals).",
        factLocked: true,
        complete: true,
        evidenceIds: ["rainfall"],
      },
      {
        id: "context",
        label: "Context",
        content: "Mobile totals sit above the 30-day local normal; Baldwin is near normal (mock).",
        factLocked: true,
        complete: true,
        evidenceIds: ["rainfall"],
      },
      {
        id: "action",
        label: "Action",
        content: "Monitor low-lying corridors in Mobile where cumulative rainfall remains elevated.",
        factLocked: false,
        complete: true,
      },
      {
        id: "source",
        label: "Source",
        content: "NWS AHPS daily totals (mock) · Period: last 30 days",
        factLocked: true,
        complete: true,
        evidenceIds: ["rainfall"],
      },
    ];
  }
  return [
    {
      id: "hook_situation",
      label: "Headline / situation",
      content: "Tuscaloosa County, Alabama — Rainfall forecast",
      factLocked: false,
      complete: true,
    },
    {
      id: "evidence",
      label: "Evidence",
      content: "2.5 in rainfall expected tomorrow (mock NWS forecast).",
      factLocked: true,
      complete: true,
      evidenceIds: ["rainfall_forecast"],
    },
    {
      id: "context",
      label: "Context",
      content: "Valid tomorrow · Elevated runoff possible in poor-drainage areas.",
      factLocked: true,
      complete: true,
      evidenceIds: ["rainfall_forecast", "flood_risk"],
    },
    {
      id: "action",
      label: "Action",
      content: "Avoid flooded roadways. Never drive through standing water.",
      factLocked: false,
      complete: true,
    },
    {
      id: "source",
      label: "Source",
      content: "NWS NDFD forecast (mock) · County FIPS 01125",
      factLocked: true,
      complete: true,
      evidenceIds: ["rainfall_forecast"],
    },
  ];
}

function buildFrameworks(scenario: ReturnType<typeof detectScenario>): FrameworkCandidate[] {
  const base: FrameworkCandidate[] = [
    {
      id: "0",
      name: "Framework 0 — Figure-dominant",
      family: "Family A",
      description: "Large visual center with supporting KPI and source strip",
      fitDistance: scenario === "land_cover" ? 0.12 : 0.21,
      rank: scenario === "land_cover" ? 1 : 2,
      regionSummary: ["headline", "chart", "kpi", "source"],
      silhouette: "A",
    },
    {
      id: "1",
      name: "Framework 1 — Map + metrics",
      family: "Family B",
      description: "Spatial panel with metric stack and action callout",
      fitDistance: scenario === "rainfall_warning" ? 0.09 : 0.28,
      rank: scenario === "rainfall_warning" ? 1 : 3,
      regionSummary: ["headline", "map", "kpi", "action", "source"],
      silhouette: "B",
    },
    {
      id: "2",
      name: "Framework 2 — Comparison columns",
      family: "Family C",
      description: "Two-column comparison with shared legend and context",
      fitDistance: scenario === "rainfall_compare" ? 0.11 : 0.33,
      rank: scenario === "rainfall_compare" ? 1 : 4,
      regionSummary: ["headline", "chart", "context", "source"],
      silhouette: "C",
    },
    {
      id: "3",
      name: "Framework 3 — Warning poster",
      family: "Family D",
      description: "High-contrast public warning with iconography bounds",
      fitDistance: scenario === "rainfall_warning" ? 0.15 : 0.41,
      rank: scenario === "rainfall_warning" ? 2 : 5,
      regionSummary: ["headline", "kpi", "action", "source"],
      silhouette: "D",
    },
  ];
  return base.sort((a, b) => a.rank - b.rank).map((f, i) => ({ ...f, rank: i + 1 }));
}

function buildVariants(frameworkId: string): VariantCandidate[] {
  return [
    {
      id: `${frameworkId}-0`,
      frameworkId,
      name: "Variant 0 — figure-dominant",
      label: "figure-dominant",
      description: "Chart/map takes majority of vertical space",
      fitDistance: 0.08,
      rank: 1,
      composition: "60% visual · 25% text · 15% source/KPI",
    },
    {
      id: `${frameworkId}-1`,
      frameworkId,
      name: "Variant 1 — balanced split",
      label: "balanced-split",
      description: "Even split between evidence visual and story text",
      fitDistance: 0.14,
      rank: 2,
      composition: "45% visual · 40% text · 15% source/KPI",
    },
    {
      id: `${frameworkId}-2`,
      frameworkId,
      name: "Variant 2 — text-forward",
      label: "text-forward",
      description: "Stronger action/context bands for public messaging",
      fitDistance: 0.19,
      rank: 3,
      composition: "35% visual · 50% text · 15% source/KPI",
    },
  ];
}

function buildScaffold(
  scenario: ReturnType<typeof detectScenario>,
  story: StoryRole[],
  chartId: string,
  framework: FrameworkCandidate,
  variant: VariantCandidate,
): ScaffoldBinding {
  const byId = Object.fromEntries(story.map((s) => [s.id, s]));
  const regions = [
    {
      id: "r-headline",
      role: "headline" as const,
      label: "Headline region",
      assignedContent: byId.hook_situation?.content ?? "",
      bound: true,
    },
    {
      id: "r-kpi",
      role: "kpi" as const,
      label: "KPI region",
      assignedContent:
        scenario === "rainfall_warning"
          ? "2.5 in"
          : scenario === "rainfall_compare"
            ? "6.2 in vs 4.8 in"
            : "8 land-cover classes",
      bound: true,
    },
    {
      id: "r-chart",
      role: (scenario === "rainfall_warning" ? "map" : "chart") as "chart" | "map",
      label: scenario === "rainfall_warning" ? "Map region" : "Chart region",
      assignedContent: `${chartId} · ${framework.name} · ${variant.label}`,
      bound: true,
    },
    {
      id: "r-context",
      role: "context" as const,
      label: "Context region",
      assignedContent: byId.context?.content ?? "",
      bound: true,
    },
    {
      id: "r-action",
      role: "action" as const,
      label: "Action region",
      assignedContent: byId.action?.content ?? "",
      bound: true,
    },
    {
      id: "r-source",
      role: "source" as const,
      label: "Source region",
      assignedContent: byId.source?.content ?? "",
      bound: true,
    },
  ];

  const warnings: string[] = [];
  if (scenario === "rainfall_compare") {
    warnings.push("Flood history layer is partial for Baldwin County — context copy kept generic.");
  }

  return {
    regions,
    warnings,
    coverageOk: true,
  };
}

export async function parseRequest(request: string): Promise<EntityFields> {
  await delay(450);
  if (!request.trim()) {
    throw new Error("Request text is required.");
  }
  return buildEntities(detectScenario(request), request);
}

export async function runPipeline(
  request: string,
  entities: EntityFields,
  overrides: WizardOverrides = {},
): Promise<PipelineResult> {
  await delay(700);

  const scenario = detectScenario(request);
  const dataLayers = buildDataLayers(scenario);
  const missingRequired = dataLayers.some(
    (l) => l.status === "missing" && entities.dataLayers.includes(l.id),
  );

  const chartSubtypes = buildCharts(scenario);
  const selectedChart =
    chartSubtypes.find((c) => c.id === overrides.selected_chart_subtype) ??
    chartSubtypes[0];

  const storyRoles = buildStory(scenario, entities);
  const issues: string[] = [];
  if (missingRequired) {
    issues.push("Required data layer is missing; layout matching is blocked.");
  }
  if (dataLayers.some((l) => l.status === "partial")) {
    issues.push("One or more layers are partial; review context wording carefully.");
  }

  const completeness = {
    requiredEvidence: !missingRequired,
    storyRolesComplete: storyRoles.every((r) => r.complete),
    sourcesPresent: storyRoles.some((r) => r.id === "source" && r.complete),
    issues,
  };

  if (missingRequired) {
    return {
      status: "degraded_needs_review",
      entities,
      dataLayers,
      chartSubtypes,
      selectedChartSubtypeId: selectedChart.id,
      storyRoles,
      completeness,
      frameworks: [],
      selectedFrameworkId: "",
      variants: [],
      selectedVariantId: "",
      scaffold: { regions: [], warnings: issues, coverageOk: false },
      rawDebug: {
        scenario,
        overrides,
        note: "degraded — layout steps skipped",
      },
    };
  }

  const frameworks = buildFrameworks(scenario);
  const selectedFramework =
    frameworks.find((f) => f.id === overrides.selected_framework_id) ?? frameworks[0];
  const variants = buildVariants(selectedFramework.id);
  const selectedVariant =
    variants.find((v) => v.id === overrides.selected_variant_id) ?? variants[0];
  const scaffold = buildScaffold(
    scenario,
    storyRoles,
    selectedChart.id,
    selectedFramework,
    selectedVariant,
  );

  let status: PipelineStatus = "scaffold_bound";
  if (!scaffold.coverageOk) status = "degraded_needs_review";

  return {
    status,
    entities,
    dataLayers,
    chartSubtypes,
    selectedChartSubtypeId: selectedChart.id,
    storyRoles,
    completeness,
    frameworks,
    selectedFrameworkId: selectedFramework.id,
    variants,
    selectedVariantId: selectedVariant.id,
    scaffold,
    rawDebug: {
      scenario,
      overrides,
      selected_chart_subtype: selectedChart.id,
      selected_framework_id: selectedFramework.id,
      selected_variant_id: selectedVariant.id,
      framework_rankings: frameworks.map((f) => ({
        id: f.id,
        rank: f.rank,
        fitDistance: f.fitDistance,
      })),
      variant_rankings: variants.map((v) => ({
        id: v.id,
        rank: v.rank,
        fitDistance: v.fitDistance,
      })),
      recommended_subtypes: chartSubtypes.map((c) => c.id),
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
