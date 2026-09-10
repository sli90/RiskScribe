# Phase 3 Communication-Intent Trial

This package tests two user requirements through RiskScribe Phase 3 Steps 1 and
2. It demonstrates how the complete request can guide the existing five-role
story profile without changing the UI, chart-selection method, or immutable
data values.

The source rows are a frozen replay of data previously exported read-only from
the FLAI Docker PostgreSQL database. Docker was unavailable during this run, so
the system did not claim a live retrieval.

## What changed

Step 1 still validates `topic`, `location`, and `request_type`, but now also
retains a controlled `communication_intent` record:

- audience;
- communication goal;
- requested analytical emphasis;
- requested guidance topics;
- explicitly named SVI themes; and
- presentation intent.

Every value must map to explicit text in the request. The intent controls
selection and emphasis only; it is not treated as factual evidence.

Step 2 then:

1. selects the requested records without rewriting them;
2. derives additional facts deterministically from locked source rows;
3. exposes only the resulting FactPacket to the narrative LLM;
4. requires the LLM to cite all requested context facts; and
5. binds protective or planning language from approved source-backed templates.

## Results

| Case | Data scope | Chart result | Verified story result |
| --- | --- | --- | --- |
| Jefferson rainfall | 72 source rows; 12 monthly 2024 rows selected | Trend & Evolution; Line Graph ranked first | `story_spec_ready`; OpenAI narrative passed in 1 attempt |
| Dallas SVI | 20 source rows; 18 rows from the 3 requested themes selected | Categorical Comparison; Horizontal Bar ranked first | `story_spec_ready`; OpenAI narrative passed in 2 attempts |

### 1. Jefferson County rainfall

**Requirement:** Generate a public-facing infographic illustrating monthly
rainfall totals for Jefferson County, Alabama, in 2024. Highlight overall
multi-year trends alongside any unusually wet or dry months critical for
emergency management awareness. Include actionable safety guidelines advising
the public on what precautions to take during extreme wet and dry conditions.

**Headline:** Jefferson County, AL rainfall mixed in 2024

**KPI:** 51.22 in precipitation over the selected 2024 period.

**Context:**

- Annual totals from 2020 to 2025 had a downward least-squares slope of 4.97 in/year, with totals ranging from 47.85 to 70.32 in.
- The largest 2024 same-month departures were September at +4.22 in and October at -3.75 in relative to the other available years.

**Action block:** Conditional wet- and dry-weather guidance from approved FEMA
and NOAA/NWS sources replaces the prior generic chart-reading text.

The word "unusually" is not asserted as an official classification because the
data contains no authoritative anomaly threshold. The output instead labels the
largest reproducible same-month departures and records the derivation.

### 2. Dallas County SVI

**Requirement:** Summarize the CDC 2022 Social Vulnerability Index (SVI)
indicators for Dallas County, Alabama, focusing on the Socioeconomic Status,
Household Characteristics, and Housing Type & Transportation themes. Highlight
key insights relevant to local emergency planners in a clear, public-friendly
manner to help residents better understand their community's social and
economic landscape.

**Headline:** Dallas County, AL No Vehicle at 100th percentile

**KPI:** No Vehicle, 100th percentile.

**Context:**

- 2022 theme percentiles: Socioeconomic Status 86.36%, Household Characteristics 81.82%, and Housing Type & Transportation 59.09%.
- Highest indicator percentiles in those themes: Housing Cost Burden 92.42%, Aged 17 & Younger 89.39%, and No Vehicle 100.0%.

**Action block:** CDC/ATSDR-backed planning uses replace generic instructions on
how to read the chart.

The phrase "Socioeconomic Status" no longer triggers a live status request or
river-gauge retrieval.

## Files

Each case directory contains:

- `input.json`: exact user requirement and offline run controls;
- `retrieval_override.json`: immutable Docker-derived source snapshot;
- `step1_output.json`: validated entities and communication intent;
- `step2_output.json`: complete FactPacket, chart ranking, and five-role story;
- `review_summary.json`: compact result for quick inspection.

`summary.json` contains both compact results.

## Safety boundary

- Retrieved numeric values are never sent to the intent extractor.
- The narrative LLM receives narratable facts, not raw database rows.
- Every narrative number and requested context item is checked against cited facts.
- User intent may prioritize facts but cannot create facts.
- Guidance comes from approved templates based on [FEMA flood guidance](https://www.ready.gov/floods), [NOAA/NWS drought guidance](https://www.weather.gov/wrn/drought-sm), and [CDC/ATSDR SVI guidance](https://www.atsdr.cdc.gov/place-health/php/svi/index.html).
