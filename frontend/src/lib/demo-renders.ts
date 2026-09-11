// Pre-generated renders for the three sample requirements (demo shortcut).
// Each entry records the default selections the pre-render ran with; the
// store only serves the cached SVG while the user's selections still match,
// so any override falls through to real generation. Regenerate with:
//   riskscribe_supplement/.venv/bin/python backend/pipeline_runner.py "<request>" \
//     --retrieve --render frontend/public/demo-renders/<slug>
export const DEMO_RENDERS: Record<
  string,
  { url: string; chart: string; framework: string; variant: string; decoratedUrl?: string }
> = {
  "Generate a public-facing infographic illustrating monthly rainfall totals for Jefferson County, Alabama, in 2024. Highlight overall multi-year trends alongside any unusually wet or dry months critical for emergency management awareness. Include actionable safety guidelines advising the public on what precautions to take during extreme wet and dry conditions.":
    { url: "/demo-renders/rainfall-jefferson-2024/infographic.svg", decoratedUrl: "/demo-renders/rainfall-jefferson-2024/decorated.png", chart: "Line Graph", framework: "1", variant: "1-1" },
  "Summarize the CDC 2022 Social Vulnerability Index (SVI) indicators for Dallas County, Alabama, focusing on the Socioeconomic Status, Household Characteristics, and Housing Type & Transportation themes. Highlight key insights relevant to local emergency planners in a clear, public-friendly manner to help residents better understand their community's social and economic landscape.":
    { url: "/demo-renders/svi-dallas-2022/infographic.svg", decoratedUrl: "/demo-renders/svi-dallas-2022/decorated.png", chart: "Vertical Bar", framework: "1", variant: "1-1" },
  "Generate a public-facing infographic illustrating monthly rainfall totals for Jefferson County, Alabama, from 2022 to 2025. Highlight overall multi-year trends alongside any unusually wet or dry months critical for emergency management awareness.":
    { url: "/demo-renders/rainfall-jefferson-2022-2025/infographic.svg", decoratedUrl: "/demo-renders/rainfall-jefferson-2022-2025/decorated.png", chart: "Line Graph", framework: "1", variant: "1-1" },
  "Create a planning brief on the land cover distribution in Mobile County, Alabama, breaking down the forest, wetland, developed and open-water shares for a public planning audience reviewing land-use policy.":
    {
      url: "/demo-renders/land-cover-mobile/infographic.svg",
      chart: "Treemap",
      framework: "1",
      variant: "1-1",
      decoratedUrl: "/demo-renders/land-cover-mobile/decorated.png",
    },
  "Prepare a report on the monthly rainfall totals Jefferson County, Alabama received from 2022 to 2025, highlighting the overall trend and any unusually wet or dry months emergency managers should note.":
    { url: "/demo-renders/rainfall-jefferson/infographic.svg", chart: "Line Graph", framework: "1", variant: "1-1" },
  "Summarize the social vulnerability indicators for Dallas County, Alabama from the 2022 SVI release, covering the household, housing and socioeconomic themes that matter to local emergency planners.":
    { url: "/demo-renders/svi-dallas/infographic.svg", chart: "Horizontal Bar", framework: "1", variant: "1-1" },
};
