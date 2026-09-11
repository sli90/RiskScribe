# RiskScribe inside the FLAI platform — short report

**Date:** 2026-09-09  
**Branch:** `riskscribe-platform` on `SAIL-UA/FLAI_PLATFORM` (new; `main` untouched).  
RiskScribe itself stays in its own repo on branch `AAAI-27` and is pulled into the platform as the git submodule `riskscribe/`.

## What the platform is now

Two modules behind one front door:

| URL | Module |
|---|---|
| `/` | FLAI hub (landing page with two cards) |
| `/map/` | AI Assist Map (unchanged, plus one small endpoint and a button) |
| `/riskscribe` | RiskScribe infographic wizard |

Removed from this branch: Neo4j, Milvus, the Social Monitor, and the old infographics service. The map never needed Neo4j or Milvus; its knowledge graph is a FAISS index over the flood ontology.

## What was done

1. **One database.** The map and RiskScribe read the same PostGIS database (`flai_map`). RiskScribe's retrieval works against it; the Jefferson rainfall example returns 12 rows through the live stack.
2. **Map → RiskScribe handoff.** In the map chat there is a button "Build an infographic from this chat". It opens RiskScribe with the last question already filled in and the chat transcript shown in a side panel for reference. Any earlier question in the transcript can be reused with one click.
3. **Knowledge graph in the Data step.** Under the retrieved PostGIS layers, RiskScribe shows a "Knowledge graph evidence" card: `concept → ontology class → source document`, marked GROUNDED or UNGROUNDED. It comes from the map's own ontology router, so nothing was duplicated. It is labelled as context only; it does not enter the fact set.
4. **Navigation.** RiskScribe's header has Hub, Map, Restart, and History. Renders keep running on the server if the user leaves the page. When a render finishes, an "Infographics" pill on the map and the History button in RiskScribe light up with a count of new infographics; the count clears once the gallery is viewed.
5. **Testing.** 45 end-to-end checks run against the live Docker stack (routing, database retrieval, a real render, the handoff, the knowledge graph panel, the notifications, layout down to 1024 px). 25 unit tests cover the handoff parsing and the knowledge graph client. All pass.

## How to run it

```bash
git clone --recurse-submodules -b riskscribe-platform git@github.com:SAIL-UA/FLAI_PLATFORM.git
cd FLAI_PLATFORM
cp .env.example .env        # add OPENAI_API_KEY and GOOGLE_API
docker compose up --build -d
```

First build takes about 10 minutes and seeds the database automatically. Then open <http://localhost>.

To try the full flow: open the map, ask "What is the land cover distribution in Mobile County, Alabama?", click "Build an infographic from this chat", then Parse → Data (knowledge graph card is below the table) → Chart → Story → Layout → Preview → Generate infographic.

To re-run the end-to-end checks against a running stack:

```bash
cd riskscribe/frontend && npm ci && node scripts/platform-e2e.mjs
```

## One open question for you

RiskScribe currently receives the raw chat question. Its offline parser accepts the sample questions, but conversational phrasing may not parse. A next step would be to turn the map's detected county and data types into a requirement-style prompt. This is logged as stage P8 in `PLAN.md` and waits for your input.

## Update 2026-09-10

- **New branch `riskscribe-platform-decoration`** = `riskscribe-platform` + your decoration step turned on (`RISKSCRIBE_DECORATE=1`). Each render is restyled by the image model; Preview shows Decorated / Original SVG and offers **Download PNG / SVG**.
- Fabricio's story-profile commits are integrated. Two follow-ups for him are logged in `PLAN.md` (M10, M11): the trend/KPI window and a verifier rule that rejects the package's own deterministic wording for some infrastructure requests. The wrapper now falls back to the deterministic narrative when the LLM narrative fails verification, so runs no longer error for that reason.
- Map is now **FLAI-Geo: Geospatial Intelligence** (CIROH icon); precipitation range bug fixed (seed loader), forecast layer instant (cache warmed at start), floodplain file gzipped and only parsed for floodplain questions, sidebar scrolls.
- Your two demo prompts are in place (map chat example; RiskScribe first sample with a pre-rendered, decorated infographic). Hub card shows a real infographic. Step pages have a light-blue wave background.
- Dataset check: land cover, rainfall, SVI and flood events bind for all six test counties; river gauges need the live NOAA feed.

## Update 2026-09-11

- Research page lists the two MDPI papers, the Research Square preprint and the AAAI 2027 submission (authors shown: Fabricio, Shenglin, Margulan, Jiaqi; "et al." marks omitted co-authors).
- RiskScribe suggests only your two demo prompts; both are pre-rendered and decorated, and Preview now shows the decorated infographic only (PNG/SVG downloads remain).
- Map: chat keeps two example questions; forecast layer fixed (it was never added once the cached response arrived before the map style); CIROH logo circular; sidebar scroll; nav pills fit the sidebar.
- For Fabricio (PLAN.md M14): the SVI render draws a line chart although "Vertical Bar" was selected.
