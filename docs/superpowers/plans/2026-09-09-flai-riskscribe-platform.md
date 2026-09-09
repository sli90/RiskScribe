# FLAI Platform × RiskScribe integration — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Ponytail mode applies to every task: shortest working diff, no new dependencies, no speculative abstractions.

**Goal:** A two-module FLAI platform (AI Assist Map + RiskScribe) behind the existing FLAI gateway and nginx, where the map's chat can hand its conversation to RiskScribe, and RiskScribe's Data step shows knowledge-graph evidence next to the retrieved PostGIS layers.

**Architecture:** FLAI_PLATFORM gets a new branch `riskscribe-platform` that trims the stack to gateway + map + one Postgres + RiskScribe (added as a git submodule pinned to RiskScribe's `AAAI-27` branch). The map exposes one new endpoint that wraps its existing FAISS knowledge-graph router; RiskScribe calls it from the browser. The map → RiskScribe handoff travels in the URL hash fragment (never sent to a server, works across dev ports and behind nginx alike).

**Tech Stack:** Next.js 16 / React 19 / Tailwind 4 / Zustand (RiskScribe, gateway), Express + esbuild-bundled React chat (map), Python 3.12 (`riskscribe_supplement`), Python 3.x + FAISS + OpenAI (map KG), Docker Compose + nginx.

**Spec:** this document's "Design decisions" section (the brainstorm was resolved in-session; the owner asked for autonomous execution).

## Global constraints

- RiskScribe changes go on branch `AAAI-27` in `/Users/margulanbaizhakyp/repos/RiskScribe` (never `main`). FLAI changes go on the new branch `riskscribe-platform` in `/Users/margulanbaizhakyp/Documents/FLAI_PLATFORM` (never `main`).
- `riskscribe_supplement/` is frozen: never modify it.
- No new npm or pip dependencies in either repo.
- Never write secrets (`.env` contents, API keys) into any tracked file or into chat output.
- Commit after every task with a short message ending in `Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>`.
- Keep the existing visual language of each app (RiskScribe blue theme `#172554` / `#2563eb`; map chat Tailwind classes with `isDarkMode` variants; gateway slate/cyan).

## Design decisions (resolved)

| Question | Decision | Why |
|---|---|---|
| Where does the integration live? | New FLAI branch; RiskScribe pulled in as a submodule | FLAI already has the hub menu, nginx routing and compose orchestration; RiskScribe is a single page with none of that. Deleting two cards is cheaper than building a hub. |
| Neo4j / Milvus? | Dropped | The map's chat never touches them: `server.js` only spawns `get_flood_context.py`, whose KG step is FAISS over local index files plus OpenAI embeddings. The compose `depends_on` was stale. |
| Shared data | One Postgres container, RiskScribe points at the map's `flai_map` database | Both apps use the identical `flai.*` schema (`tbllandcover`, `tblrivergauge`, `tblsvi`, `tblfloodevents`, `tblinfrastructure`, `tblmonthlyprecipitation`, `tclcounties`, …). Verified at Task 7; fallback documented there. |
| Handoff transport | URL hash `#handoff=<urlencoded JSON>` | Fragment never reaches nginx or Next (no size/header limits), identical behaviour on `localhost:3001 → localhost:3000` (dev) and `/map/ → /riskscribe/` (prod). No storage, no backend. |
| Where the handoff button sits | A single strip above the chat input, visible once there is ≥1 message: "Build an infographic from this chat →" | One discoverable, contextual location; no per-message clutter, no hidden header icon. |
| What RiskScribe does with it | Prefills the request with the last user question, opens a right-hand "From AI Assist Map" panel with the transcript and county | The user phrases the requirement while seeing what they explored. The prefilled text is editable; the existing parse-failure card already offers the tested example prompts. |
| Knowledge graph in the Data step | New panel "Knowledge graph evidence" under the PostGIS layers table, fed by a new map endpoint `POST /api/kg-context` that wraps `kg_router.retrieve_kg_context` | Reuses the map's KG code instead of copying FAISS indices and prompts into RiskScribe. Shows `concept → ontology class → source document` paths, i.e. *provenance* of domain knowledge, alongside the *provenance* of measured data. It is labelled contextual and does not enter the immutable fact set (product rule). Hidden entirely when `NEXT_PUBLIC_MAP_URL` is unset, so standalone RiskScribe is unaffected. |
| Numeric KG scores | Not displayed | Mentor's rule for Step 2 scores applies by analogy: users don't need cosine scores. |
| Next.js under `/riskscribe/` | `basePath` from `NEXT_PUBLIC_BASE_PATH`, nginx does **not** strip the prefix | Next rewrites its own routes/assets; the handful of hard-coded `/…` asset and fetch paths get a `withBase()` helper. |
| Renders in Docker | Served through a small `GET /api/renders/[...slug]` route | `next start` only serves `public/` files that existed at build time; runtime-generated SVGs need a route. |

**Follow-ups deliberately left out (note in PLAN.md, need the mentor):** turning the map's detected data types + county into a requirement-style prompt template; unifying the map's `populate_db.py` schema with the supplement's `10_flai_seed.sql` if parity fails.

---

## File map

**FLAI_PLATFORM (branch `riskscribe-platform`)**
- Modify `docker-compose.yml` — remove 8 services, add `riskscribe`, fix `depends_on`.
- Modify `nginx/conf.d/default.conf` — remove 3 locations, add `/riskscribe/`.
- Delete `postgres-init/01-create-flood-story-db.sh`.
- Modify `README.md`, `.env.example` — two-module docs, submodule note.
- Modify `flai-platform/app/page.tsx`, `flai-platform/app/components/InfographicCard.tsx`, `flai-platform/Dockerfile`; delete `SocialMonitorCard.tsx`, `KnowledgeGraphCard.tsx`, `flai-platform/app/social/`, `flai-platform/app/api/social/`, `flai-platform/data/`, `flai-platform/scripts/`.
- Create `AI-ASSIST-MAP/AI_assistance_map/kg/kg_context_cli.py`; modify `AI-ASSIST-MAP/server.js` (one endpoint), `AI-ASSIST-MAP/index.html` (one global); create `AI-ASSIST-MAP/chat/handoff.ts`, `AI-ASSIST-MAP/chat/HandoffBar.tsx`, `AI-ASSIST-MAP/chat/handoff.test.ts`; modify `chat/ChatPanel.tsx`, `chat/useChat.ts`, `chat/types.ts`.
- Add submodule `riskscribe/` → `git@github.com:sli90/RiskScribe.git` branch `AAAI-27`.

**RiskScribe (branch `AAAI-27`)**
- Create `Dockerfile`, `.dockerignore`, `frontend/.env.example`; modify `.gitignore`.
- Modify `frontend/next.config.ts`, `frontend/src/lib/utils.ts` (`withBase`), `frontend/src/lib/api.ts`, `frontend/src/app/api/run/route.ts`, `frontend/src/store/wizard-store.ts`, `frontend/src/components/layout/app-header.tsx`, `frontend/src/components/screens/data-chart-screen.tsx`, `frontend/src/components/screens/request-screen.tsx`, `frontend/src/components/wizard-app.tsx`.
- Create `frontend/src/app/api/renders/[...slug]/route.ts`, `frontend/src/lib/handoff.ts` (+ `.test.ts`), `frontend/src/lib/kg.ts` (+ `.test.ts`), `frontend/src/components/layout/map-context-panel.tsx`, `frontend/src/components/screens/kg-evidence-panel.tsx`.
- Modify `PLAN.md`, `CLAUDE.md` (pointer to this plan and the FLAI branch).

Execution order: Tasks 1–3 (FLAI) and Tasks 4–6 (RiskScribe) are two independent chains and run in parallel, one task at a time per repo. Task 7 runs last.

---

### Task 1: FLAI branch + trimmed stack (compose, nginx, README)

**Files:**
- Modify: `docker-compose.yml`, `nginx/conf.d/default.conf`, `README.md`, `.env.example`
- Delete: `postgres-init/01-create-flood-story-db.sh`

**Interfaces:**
- Produces: compose service `riskscribe` on internal port 3002 with build context `./riskscribe` (the submodule added in Task 7) and build args `NEXT_PUBLIC_BASE_PATH=/riskscribe`, `NEXT_PUBLIC_MAP_URL=/map`; nginx location `/riskscribe/` proxied without prefix stripping; gateway build arg `NEXT_PUBLIC_RISKSCRIBE_URL=/riskscribe`.

- [ ] **Step 1: Create the branch**

```bash
cd /Users/margulanbaizhakyp/Documents/FLAI_PLATFORM && git checkout -b riskscribe-platform
```

- [ ] **Step 2: Rewrite `docker-compose.yml`**

Keep: `nginx`, `gateway`, `alabama-map`, `postgres`, `create-flai-map-db`, `seed-flai-map-db`, network, volume `flai_postgres_data`. Remove: `create-flood-story-db`, `neo4j`, `populate-neo4j`, `etcd`, `minio`, `standalone`, `infographics-backend`, `infographics-frontend`, volumes `etcd_data`, `minio_data`, `milvus_data`.

Edits inside kept services:
- `nginx.depends_on`: `gateway`, `alabama-map`, `riskscribe`.
- `gateway.build.args`: keep `NEXT_PUBLIC_MAP_URL=/map` and `OPENAI_API_KEY`; replace the KG and INFOGRAPHICS args with `NEXT_PUBLIC_RISKSCRIBE_URL=/riskscribe`.
- `alabama-map`: delete env `MILVUS_HOST`, `MILVUS_PORT`, `NEO4J_URI`; `depends_on` becomes only `create-flai-map-db: condition: service_completed_successfully`.

Add:

```yaml
  ##### RISKSCRIBE (Next.js + Python pipeline) #####
  riskscribe:
    build:
      context: ./riskscribe
      dockerfile: Dockerfile
      args:
        - NEXT_PUBLIC_BASE_PATH=/riskscribe
        - NEXT_PUBLIC_MAP_URL=/map
    container_name: flai-riskscribe
    ports:
      - "3002:3002"
    environment:
      - NODE_ENV=production
      - POSTGRES_HOST=postgres
      - POSTGRES_PORT=5432
      - POSTGRES_DB=flai_map
      - POSTGRES_USER=postgres
      - POSTGRES_PASSWORD=postgres
    env_file:
      - .env
    volumes:
      - riskscribe_renders:/app/frontend/public/renders
    depends_on:
      seed-flai-map-db:
        condition: service_completed_successfully
    networks:
      - flai_network
    restart: unless-stopped
```

and `riskscribe_renders:` under `volumes:`.

- [ ] **Step 3: Rewrite `nginx/conf.d/default.conf`**

Delete the `/infographics/`, `/infographics-api/`, `= /knowledgeGraph` and `/knowledgeGraph/` blocks. Add after the `/map/` block:

```nginx
    # RiskScribe - Next.js basePath is /riskscribe, so do NOT strip the prefix
    location /riskscribe/ {
        set $upstream_riskscribe http://riskscribe:3002;
        proxy_pass $upstream_riskscribe;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        # Phase 4 render takes 2-4 minutes
        proxy_read_timeout 600;
        proxy_connect_timeout 60;
        proxy_send_timeout 600;
    }
    location = /riskscribe { return 301 /riskscribe/; }
```

Update the header comment to list the three routes. Validate syntax:

```bash
docker run --rm -v "$PWD/nginx/conf.d:/etc/nginx/conf.d:ro" nginx:alpine nginx -t
```
Expected: `syntax is ok` (upstream hostnames are variables, so unresolved hosts don't fail the test).

- [ ] **Step 4: Delete the flood_story init script and update docs**

```bash
git rm postgres-init/01-create-flood-story-db.sh
```

`README.md`: modules table → Gateway 3000, Flood Map 3001, RiskScribe 3002; "Getting Started" → clone with `--recurse-submodules` (or `git submodule update --init`), `cp .env.example .env`, `docker compose up --build -d`; remove Step 3 A/B/C (seeding is automatic via `seed-flai-map-db`) and the Knowledge Graph query section; "Access" → `/`, `/map/`, `/riskscribe/`; repository structure → `flai-platform/`, `AI-ASSIST-MAP/`, `riskscribe/` (submodule). Keep it short.

`.env.example`: drop `SECRET_KEY`, `ASSISTANT_ID`, PgAdmin lines; set `POSTGRES_DB=flai_map`; keep `GOOGLE_API`, `OPENAI_API_KEY`, `POSTGRES_*`.

- [ ] **Step 5: Validate compose file and commit**

```bash
docker compose config -q && git add -A docker-compose.yml nginx README.md .env.example postgres-init && git commit -m "Trim platform to gateway + map + RiskScribe; drop Neo4j/Milvus/legacy infographics" -m "Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```
(`docker compose config` will warn that `./riskscribe` doesn't exist yet; that is expected until Task 7. If it errors instead of warning, temporarily `mkdir riskscribe` for the check and remove it before committing.)

---

### Task 2: Gateway with two modules

**Files:**
- Modify: `flai-platform/app/page.tsx`, `flai-platform/app/components/InfographicCard.tsx`, `flai-platform/Dockerfile`, `flai-platform/package.json` (remove `openai`, `react-force-graph-2d` if only the deleted pages used them — verify with grep first)
- Delete: `flai-platform/app/components/SocialMonitorCard.tsx`, `KnowledgeGraphCard.tsx`, `flai-platform/app/social/`, `flai-platform/app/api/social/`, `flai-platform/data/`, `flai-platform/scripts/`

- [ ] **Step 1: Delete the two retired modules**

```bash
cd flai-platform && git rm -r app/components/SocialMonitorCard.tsx app/components/KnowledgeGraphCard.tsx app/social app/api/social data scripts
grep -rn "react-force-graph\|from \"openai\"\|from 'openai'" app lib || true
```
If grep finds no remaining users, `npm uninstall openai react-force-graph-2d` (keeps `package-lock.json` in sync). Keep `recharts`/`framer-motion` if `app/research` uses them (check with grep).

- [ ] **Step 2: Rewrite `page.tsx` for a 3-column single row**

Replace the hub grid with: left `AiMapCard`, centre `CoreAiHub`, right `InfographicCard`. Keep the title, "View Research" link, ambience and grid patterns. Keep two connection lines (centre → left, centre → right) by deleting the TL/BL paths, gradients and circles and moving the remaining two to a horizontal layout (`viewBox="0 0 1200 400"`, lines from `(560,200)` to `(320,200)` and `(640,200)` to `(880,200)`). Grid classes: `grid grid-cols-1 gap-6 md:grid-cols-3 md:grid-rows-1 lg:gap-8 min-h-[420px]`, cards `md:col-start-1`, hub `md:col-start-2`, RiskScribe `md:col-start-3`, all `md:row-start-1`.

Env:

```tsx
const mapUrl = process.env.NEXT_PUBLIC_MAP_URL ?? "http://localhost:3001";
const riskscribeUrl = process.env.NEXT_PUBLIC_RISKSCRIBE_URL ?? "http://localhost:3002";
```

Remove the unused `SocialMonitorCard` / `KnowledgeGraphCard` imports.

- [ ] **Step 3: Retitle the infographic card**

In `InfographicCard.tsx`: `title="RiskScribe · Infographic Generator"`, banner text `Data-grounded infographics from plain-English requests`, footer label `Facts immutable · design generated`. No structural change.

- [ ] **Step 4: Dockerfile**

Remove the `NEXT_PUBLIC_KNOWLEDGE_GRAPH_URL` and `NEXT_PUBLIC_INFографиICS_URL` ARG/ENV pairs, add `ARG NEXT_PUBLIC_RISKSCRIBE_URL=/riskscribe` + `ENV NEXT_PUBLIC_RISKSCRIBE_URL=$NEXT_PUBLIC_RISKSCRIBE_URL`, delete the `COPY --from=builder --chown=nextjs:nodejs /app/data ./data` line.

- [ ] **Step 5: Build and commit**

```bash
npm ci && npm run build
```
Expected: build succeeds, routes `/` and `/research` only.

```bash
cd .. && git add -A flai-platform && git commit -m "Gateway: two-module hub (AI Assist Map, RiskScribe)" -m "Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 3: Map — KG endpoint + handoff button

**Files:**
- Create: `AI-ASSIST-MAP/AI_assistance_map/kg/kg_context_cli.py`, `AI-ASSIST-MAP/chat/handoff.ts`, `AI-ASSIST-MAP/chat/handoff.test.ts`, `AI-ASSIST-MAP/chat/HandoffBar.tsx`
- Modify: `AI-ASSIST-MAP/server.js`, `AI-ASSIST-MAP/index.html`, `AI-ASSIST-MAP/chat/types.ts`, `AI-ASSIST-MAP/chat/useChat.ts`, `AI-ASSIST-MAP/chat/ChatPanel.tsx`

**Interfaces:**
- Produces: `POST /api/kg-context` body `{query: string}` → JSON `{concepts: string[], matched_classes: {label,uri,score,triggering_concept}[], evidence: {label,parent_label,concept,description,information,source_file,source_link,score,grounded,triggering_concept}[], graph_paths: string[]}` (exactly `retrieve_kg_context`'s return). Errors → `{error: string}` with status 500.
- Produces: handoff URL `${window.RISKSCRIBE_URL}#handoff=<encodeURIComponent(JSON)>` where JSON is `{v:1, source:"ai-assist-map", county?: string, question: string, messages: {role:"user"|"bot", text:string}[]}` (last 20 messages, each text truncated to 2000 chars, `question` = last user message).

- [ ] **Step 1: Python CLI wrapper**

`AI_assistance_map/kg/kg_context_cli.py` (mirror how `get_flood_context.py` loads `OPENAI_API_KEY` — grep `load_dotenv` / `OPENAI_API_KEY` there and reuse the same path logic):

```python
"""stdin: user query. stdout: retrieve_kg_context() as JSON. Used by server.js /api/kg-context."""
import json, os, sys
from pathlib import Path
from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
load_dotenv(HERE.parent.parent / ".env")          # AI-ASSIST-MAP/.env (local dev)
load_dotenv(HERE.parent.parent.parent / ".env")   # FLAI_PLATFORM/.env (platform)
sys.path.insert(0, str(HERE.parent))
from kg.kg_router import retrieve_kg_context

query = sys.stdin.read().strip()
key = os.getenv("OPENAI_API_KEY")
if not query or not key:
    print(json.dumps({"error": "query and OPENAI_API_KEY are required"})); sys.exit(1)
print(json.dumps(retrieve_kg_context(query, key)))
```

Smoke test (needs the map's `.venv`; create it with `python3 -m venv .venv && .venv/bin/pip install -r AI_assistance_map/requirements.txt` if missing):

```bash
cd AI-ASSIST-MAP && echo "land cover distribution in Mobile County" | .venv/bin/python3 AI_assistance_map/kg/kg_context_cli.py 2>/dev/null | head -c 400
```
Expected: JSON starting with `{"concepts": [...`. If no OpenAI key is available locally, expect the `error` JSON and exit 1 — that is the correct failure mode; note it in the report.

- [ ] **Step 2: Express endpoint**

In `server.js`, directly above `// --- NEW CHAT ENDPOINT ---`, add (same spawn pattern as `/api/noaa-flood`):

```js
// --- KNOWLEDGE GRAPH CONTEXT (used by RiskScribe's Data step) ---
app.post('/api/kg-context', (req, res) => {
    const query = req.body?.query;
    if (!query) return res.status(400).json({ error: 'Query is required.' });
    const scriptDirectory = path.resolve('AI_assistance_map');
    const py = spawn(path.resolve('.venv', 'bin', 'python3'), ['kg/kg_context_cli.py'], { cwd: scriptDirectory });
    let out = '', err = '';
    py.stdout.on('data', d => { out += d; });
    py.stderr.on('data', d => { err += d; });
    py.on('error', e => res.status(500).json({ error: e.message }));
    py.on('close', code => {
        if (res.headersSent) return;
        try {
            const json = JSON.parse(out.trim());
            return res.status(code === 0 ? 200 : 500).json(json);
        } catch {
            return res.status(500).json({ error: 'kg-context failed', details: err.slice(-2000) });
        }
    });
    py.stdin.end(query);
});
```

- [ ] **Step 3: Global for the RiskScribe URL**

`index.html`, inside the existing `<script>` that sets `MAP_API_BASE`:

```html
        window.RISKSCRIBE_URL = window.location.pathname.startsWith('/map') ? '/riskscribe/' : 'http://localhost:3000/';
```

- [ ] **Step 4: Handoff builder + test**

`chat/types.ts`: add `county?: string;` to `Message`. `chat/useChat.ts`: in the `result` branch, add `county: data.county_name || undefined,` to the `botMessage` literal.

`chat/handoff.ts`:

```ts
import { Message } from './types';

export interface HandoffPayload {
  v: 1;
  source: 'ai-assist-map';
  county?: string;
  question: string;
  messages: { role: 'user' | 'bot'; text: string }[];
}

const MAX_MESSAGES = 20;
const MAX_TEXT = 2000;

export function buildHandoff(messages: Message[]): HandoffPayload {
  const recent = messages.slice(-MAX_MESSAGES);
  const lastUser = [...messages].reverse().find(m => !m.isBot);
  const county = [...messages].reverse().find(m => m.county)?.county;
  return {
    v: 1,
    source: 'ai-assist-map',
    ...(county ? { county } : {}),
    question: lastUser?.text ?? '',
    messages: recent.map(m => ({ role: m.isBot ? 'bot' : 'user', text: m.text.slice(0, MAX_TEXT) })),
  };
}

export function buildHandoffUrl(messages: Message[], base: string): string {
  return `${base}#handoff=${encodeURIComponent(JSON.stringify(buildHandoff(messages)))}`;
}
```

`chat/handoff.test.ts` (Node's built-in runner; strip-types flag needed on Node 22):

```ts
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { buildHandoff, buildHandoffUrl } from './handoff.ts';

const msg = (text: string, isBot: boolean, county?: string) =>
  ({ id: text, text, isBot, timestamp: new Date(), county }) as any;

test('question is the last user message, county from latest bot answer, cap 20', () => {
  const many = Array.from({ length: 25 }, (_, i) => msg(`m${i}`, i % 2 === 1, i === 23 ? 'Mobile' : undefined));
  const h = buildHandoff(many);
  assert.equal(h.messages.length, 20);
  assert.equal(h.question, 'm24');
  assert.equal(h.county, 'Mobile');
});

test('url round-trips through the hash', () => {
  const url = buildHandoffUrl([msg('rain in Tuscaloosa?', false), msg('It rained.', true)], 'http://x/');
  const json = decodeURIComponent(url.split('#handoff=')[1]);
  assert.equal(JSON.parse(json).question, 'rain in Tuscaloosa?');
});
```

Run: `node --experimental-strip-types --test chat/handoff.test.ts` → 2 passing.

- [ ] **Step 5: HandoffBar + wire into the panel**

`chat/HandoffBar.tsx`:

```tsx
import React from 'react';
import { LayoutTemplate } from 'lucide-react';

export function HandoffBar({ href, isDarkMode }: { href: string; isDarkMode: boolean }) {
  return (
    <a
      href={href}
      onMouseDown={e => e.stopPropagation()}
      className={`flex items-center justify-center gap-2 border-t px-4 py-2 text-xs font-semibold transition-colors ${
        isDarkMode ? 'border-white/10 text-primary-300 hover:bg-white/5' : 'border-black/10 text-primary-700 hover:bg-primary-50'
      }`}
      title="Open RiskScribe with this conversation as context"
    >
      <LayoutTemplate className="h-4 w-4" />
      Build an infographic from this chat →
    </a>
  );
}
```

`chat/ChatPanel.tsx`: import `HandoffBar` and `buildHandoffUrl`; render directly above `<ChatInput …/>`:

```tsx
      {messages.length > 0 && (
        <HandoffBar
          isDarkMode={isDarkMode}
          href={buildHandoffUrl(messages, (window as unknown as { RISKSCRIBE_URL?: string }).RISKSCRIBE_URL ?? 'http://localhost:3000/')}
        />
      )}
```

- [ ] **Step 6: Build, smoke, commit**

```bash
npm run build:chat && node -e "require('http')" && git status --short
```
Expected: `dist/chat-bundle.js` rebuilt, no TS errors from esbuild. Optionally `node server.js &` and `curl -s -X POST localhost:3001/api/kg-context -H 'content-type: application/json' -d '{"query":"land cover in Mobile County"}' | head -c 300` (requires the venv + key; report the observed result either way).

```bash
git add AI_assistance_map/kg/kg_context_cli.py server.js index.html chat && git commit -m "Map: /api/kg-context endpoint and 'Build an infographic' handoff to RiskScribe" -m "Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```
(`dist/` is git-ignored; the Docker build regenerates it.)

---

### Task 4: RiskScribe — basePath, render route, Dockerfile

**Files:**
- Modify: `frontend/next.config.ts`, `frontend/src/lib/utils.ts`, `frontend/src/lib/api.ts`, `frontend/src/app/api/run/route.ts`, `frontend/src/store/wizard-store.ts` (demo render URL), `frontend/src/components/layout/app-header.tsx`, `frontend/src/components/screens/data-chart-screen.tsx` (chart specimen img), any other `src="/…"` found by grep, `.gitignore`
- Create: `frontend/src/app/api/renders/[...slug]/route.ts`, `Dockerfile`, `.dockerignore`, `frontend/.env.example`

**Interfaces:**
- Produces: `withBase(path: string): string` and `BASE_PATH` in `@/lib/utils`; env vars `NEXT_PUBLIC_BASE_PATH` (default `""`) and `NEXT_PUBLIC_MAP_URL` (default `""`, used by Tasks 5–6); container listens on 3002 with `PIPELINE_PYTHON=/usr/local/bin/python`.

- [ ] **Step 1: basePath + helper**

`frontend/next.config.ts`: add `basePath: process.env.NEXT_PUBLIC_BASE_PATH ?? "",` to the config object.

`frontend/src/lib/utils.ts`: append

```ts
export const BASE_PATH = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
export const withBase = (p: string) => `${BASE_PATH}${p}`;
```

- [ ] **Step 2: Prefix every hard-coded absolute path**

```bash
cd frontend && grep -rn "fetch(\"/\|src={\`/\|src=\"/\|href=\"/\|\"/demo-renders\|\"/renders\|\"/bank\|\"/chart-specimens" src
```
Wrap each hit with `withBase(...)`: both `fetch("/api/run")` calls in `api.ts`; `/ciroh.png` in `app-header.tsx`; the chart specimen `src` in `data-chart-screen.tsx`; bank images in `story-layout-screen.tsx` if present; in `wizard-store.ts` use `withBase(demo.url)` where the demo render URL is recorded/served (two places). Anything under `public/` referenced by CSS `url()` in `globals.css` also needs the prefix — grep `url(` there.

`route.ts`: `renderUrl = \`${BASE_PATH}/api/renders/${id}/infographic.svg\`` (import `BASE_PATH` from `@/lib/utils`).

- [ ] **Step 3: Render file route**

`frontend/src/app/api/renders/[...slug]/route.ts`:

```ts
import { readFile } from "fs/promises";
import path from "path";

const ROOT = path.join(process.cwd(), "public/renders");

export async function GET(_req: Request, ctx: { params: Promise<{ slug: string[] }> }) {
  const { slug } = await ctx.params;
  const file = path.resolve(ROOT, ...slug);
  if (!file.startsWith(ROOT + path.sep)) return new Response("not found", { status: 404 });
  try {
    const body = await readFile(file);
    const type = file.endsWith(".svg") ? "image/svg+xml" : file.endsWith(".json") ? "application/json" : "application/octet-stream";
    return new Response(body, { headers: { "content-type": type, "cache-control": "public, max-age=31536000, immutable" } });
  } catch {
    return new Response("not found", { status: 404 });
  }
}
```

Check locally (dev server running on 3000, with any existing file under `public/renders/`): `curl -sI localhost:3000/api/renders/<id>/infographic.svg | head -1` → `200`. Missing file → `404`. `../` traversal → `404`.

- [ ] **Step 4: Dockerfile + ignore files**

Repo-root `.dockerignore`:

```
**/node_modules
**/.next
**/.venv
**/__pycache__
.git
LayoutBank
docs
frontend/public/renders
riskscribe_supplement/outputs
```

Repo-root `Dockerfile`:

```dockerfile
# RiskScribe: Next.js UI + Python 3.12 pipeline (riskscribe_supplement) in one image.
FROM python:3.12-slim
COPY --from=node:20-bookworm-slim /usr/local/bin/node /usr/local/bin/node
COPY --from=node:20-bookworm-slim /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && apt-get update && apt-get install -y --no-install-recommends libpq5 curl && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY riskscribe_supplement/ riskscribe_supplement/
RUN pip install --no-cache-dir -r riskscribe_supplement/requirements.txt \
 && pip install --no-cache-dir -e riskscribe_supplement
COPY backend/ backend/

COPY frontend/package.json frontend/package-lock.json frontend/
RUN cd frontend && npm ci
COPY frontend/ frontend/
ARG NEXT_PUBLIC_BASE_PATH=
ARG NEXT_PUBLIC_MAP_URL=
ENV NEXT_PUBLIC_BASE_PATH=$NEXT_PUBLIC_BASE_PATH NEXT_PUBLIC_MAP_URL=$NEXT_PUBLIC_MAP_URL
RUN cd frontend && npm run build

ENV PIPELINE_PYTHON=/usr/local/bin/python NODE_ENV=production PORT=3002
WORKDIR /app/frontend
EXPOSE 3002
CMD ["npm", "start", "--", "-p", "3002"]
```

If `pip install` needs extra system packages (the build log will say which `.h` or `.so` is missing), add them to the single `apt-get install` line — nothing else.

`frontend/.env.example`:

```
# Prefix when served behind a reverse proxy (e.g. /riskscribe). Empty for standalone dev.
NEXT_PUBLIC_BASE_PATH=
# AI Assist Map origin; enables the Knowledge-graph evidence panel. Empty disables it.
NEXT_PUBLIC_MAP_URL=http://localhost:3001
```

`.gitignore`: add `frontend/.env*.local`.

- [ ] **Step 5: Verify locally and in Docker**

```bash
cd frontend && npm run test && npm run lint && npm run build
```
Expected: adapter test passes, lint clean, build OK with `basePath ""`.

```bash
cd .. && docker build -t riskscribe:dev . && docker run --rm riskscribe:dev python /app/backend/pipeline_runner.py "Create a planning brief on the land cover distribution in Mobile County, Alabama, breaking down the forest, wetland, developed and open-water shares for a public planning audience reviewing land-use policy." | python3 -c "import json,sys; d=json.load(sys.stdin); print(d.get('status') or list(d)[:5])"
```
Expected: a non-error status (the Mobile County request uses the frozen offline snapshot, no DB needed). Then `docker run --rm -p 3002:3002 riskscribe:dev` and `curl -sI localhost:3002/ | head -1` → `200`.

- [ ] **Step 6: Commit**

```bash
git add Dockerfile .dockerignore .gitignore frontend && git commit -m "Serve under a basePath, stream renders via /api/renders, add Dockerfile" -m "Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 5: RiskScribe — handoff receiver + "From AI Assist Map" panel

**Files:**
- Create: `frontend/src/lib/handoff.ts`, `frontend/src/lib/handoff.test.ts`, `frontend/src/components/layout/map-context-panel.tsx`
- Modify: `frontend/src/store/wizard-store.ts`, `frontend/src/components/wizard-app.tsx`, `frontend/src/components/layout/app-header.tsx`, `frontend/src/components/screens/request-screen.tsx`

**Interfaces:**
- Consumes: the hash format from Task 3 (`#handoff=<urlencoded JSON>`; payload `{v:1, source, county?, question, messages:[{role,text}]}`), `NEXT_PUBLIC_MAP_URL` from Task 4.
- Produces: store fields `handoff: Handoff | null`, `showMapContext: boolean`, actions `setHandoff(h: Handoff)`, `setShowMapContext(v: boolean)`.

- [ ] **Step 1: Parser + test (write the test first, run it, watch it fail)**

`frontend/src/lib/handoff.test.ts`:

```ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { parseHandoffHash } from "./handoff.ts";

const payload = { v: 1, source: "ai-assist-map", county: "Mobile", question: "land cover?", messages: [{ role: "user", text: "land cover?" }, { role: "bot", text: "Mostly forest." }] };

test("parses a valid handoff hash", () => {
  const h = parseHandoffHash(`#handoff=${encodeURIComponent(JSON.stringify(payload))}`);
  assert.equal(h?.question, "land cover?");
  assert.equal(h?.messages.length, 2);
});

test("rejects missing, malformed and wrong-version hashes", () => {
  assert.equal(parseHandoffHash(""), null);
  assert.equal(parseHandoffHash("#other=1"), null);
  assert.equal(parseHandoffHash("#handoff=%7Bnot-json"), null);
  assert.equal(parseHandoffHash(`#handoff=${encodeURIComponent(JSON.stringify({ ...payload, v: 2 }))}`), null);
});
```

Run `npm run test` → fails (module not found). Then `frontend/src/lib/handoff.ts`:

```ts
// Chat context handed over from the AI Assist Map via the URL hash
// (#handoff=<urlencoded JSON>). The fragment never reaches the server.
export interface HandoffMessage { role: "user" | "bot"; text: string }
export interface Handoff {
  v: 1;
  source: string;
  county?: string;
  question: string;
  messages: HandoffMessage[];
}

export function parseHandoffHash(hash: string): Handoff | null {
  const m = /^#handoff=(.+)$/.exec(hash);
  if (!m) return null;
  try {
    const h = JSON.parse(decodeURIComponent(m[1]));
    if (h?.v !== 1 || typeof h.question !== "string" || !Array.isArray(h.messages)) return null;
    return h as Handoff;
  } catch {
    return null;
  }
}
```

Run `npm run test` → passes (both files).

- [ ] **Step 2: Store**

In `wizard-store.ts`: import `type { Handoff }`; add to `WizardState` `handoff: Handoff | null; showMapContext: boolean; setHandoff: (h: Handoff) => void; setShowMapContext: (v: boolean) => void;`; add `handoff: null as Handoff | null, showMapContext: false,` to `initialState`; implement

```ts
  setHandoff: (handoff) =>
    set({ handoff, showMapContext: true, request: handoff.question, entities: null, result: null, renderUrl: null, error: null, currentStep: "request", maxReachedIndex: 0 }),
  setShowMapContext: (showMapContext) => set({ showMapContext }),
```
`reset` must keep `handoff` (spread `initialState` then re-set `handoff: get().handoff`), so "reset" doesn't lose the transcript.

- [ ] **Step 3: Read the hash on mount, push-layout panel**

`wizard-app.tsx`:

```tsx
import { useEffect } from "react";
import { MapContextPanel } from "@/components/layout/map-context-panel";
import { parseHandoffHash } from "@/lib/handoff";
…
  const { currentStep, showMapContext, setHandoff } = useWizardStore();
  useEffect(() => {
    const h = parseHandoffHash(window.location.hash);
    if (!h) return;
    setHandoff(h);
    window.history.replaceState(null, "", window.location.pathname + window.location.search);
  }, [setHandoff]);
…
      <div className="flex flex-1">
        <main className="min-w-0 flex-1"><Screen /></main>
        {showMapContext && <MapContextPanel />}
      </div>
```

`map-context-panel.tsx` (sticky right aside, 340px, below the 57px header; uses the same tokens as `history-drawer.tsx`):

```tsx
"use client";

import { ArrowLeft, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { useWizardStore } from "@/store/wizard-store";

const MAP_URL = process.env.NEXT_PUBLIC_MAP_URL || "http://localhost:3001";

export function MapContextPanel() {
  const { handoff, setShowMapContext } = useWizardStore();
  if (!handoff) return null;
  return (
    <aside className="sticky top-[57px] flex h-[calc(100vh-57px)] w-[340px] shrink-0 flex-col border-l border-[#e5e7eb] bg-white">
      <div className="flex items-start justify-between border-b border-[#e5e7eb] px-4 py-3">
        <div>
          <p className="font-serif text-[15px] font-semibold text-[#172554]">From AI Assist Map</p>
          <p className="text-[11px] text-gray-400">Your chat, for reference while you phrase the request</p>
          {handoff.county && (
            <span className="mt-1.5 inline-block rounded-full bg-[#eff6ff] px-2 py-0.5 text-[10.5px] font-semibold text-[#1d4ed8]">
              {handoff.county} County
            </span>
          )}
        </div>
        <button type="button" aria-label="Hide map context" onClick={() => setShowMapContext(false)} className="rounded-md p-1.5 text-gray-400 hover:bg-[#f3f4f6] hover:text-gray-600">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="flex flex-1 flex-col gap-2.5 overflow-auto px-4 py-3">
        {handoff.messages.map((m, i) => (
          <div key={i} className={cn("max-w-[92%] rounded-xl px-3 py-2 text-[12.5px] leading-[1.45] whitespace-pre-wrap", m.role === "user" ? "self-end bg-[#2563eb] text-white" : "self-start bg-[#f3f4f6] text-gray-800")}>
            {m.text}
          </div>
        ))}
      </div>
      <a href={MAP_URL} className="flex items-center gap-1.5 border-t border-[#e5e7eb] px-4 py-3 text-[12px] font-semibold text-[#1d4ed8] hover:bg-[#f9fafb]">
        <ArrowLeft className="h-3.5 w-3.5" /> Back to the map
      </a>
    </aside>
  );
}
```

- [ ] **Step 4: Header toggle + request hint**

`app-header.tsx`: read `handoff, showMapContext, setShowMapContext` from the store; when `handoff` is set render, before the History button:

```tsx
        {handoff && (
          <button type="button" onClick={() => setShowMapContext(!showMapContext)} aria-pressed={showMapContext}
            className="flex shrink-0 items-center gap-1.5 rounded-md border border-[#bfdbfe] bg-[#eff6ff] px-3 py-[5px] text-[11.5px] font-semibold text-[#1d4ed8] hover:bg-[#dbeafe]">
            <MessageSquare className="h-3.5 w-3.5" /> Map context
          </button>
        )}
```
(`MessageSquare` from `lucide-react`.)

`request-screen.tsx`: read `handoff` from the store; replace the static "Offline parser · keyword-based · all 67 Alabama counties" line with

```tsx
          <p className="text-center text-[11.5px] text-[#bfdbfe]/80">
            {handoff && !entities
              ? "Prefilled from your map chat — edit it into a requirement, then parse."
              : "Offline parser · keyword-based · all 67 Alabama counties"}
          </p>
```

- [ ] **Step 5: Verify and commit**

`npm run test && npm run lint && npm run build`. Manual: with `npm run dev`, open

```
http://localhost:3000/#handoff=%7B%22v%22%3A1%2C%22source%22%3A%22ai-assist-map%22%2C%22county%22%3A%22Mobile%22%2C%22question%22%3A%22What%20is%20the%20land%20cover%20distribution%20in%20Mobile%20County%2C%20Alabama%3F%22%2C%22messages%22%3A%5B%7B%22role%22%3A%22user%22%2C%22text%22%3A%22What%20is%20the%20land%20cover%20distribution%20in%20Mobile%20County%2C%20Alabama%3F%22%7D%2C%7B%22role%22%3A%22bot%22%2C%22text%22%3A%22Mobile%20County%20is%20mostly%20forest%20and%20wetland.%22%7D%5D%7D
```
Expected: request prefilled, right panel open with 2 bubbles and "Mobile County" chip, hash removed from the address bar, "Map context" toggle in the header hides/shows the panel, "Parse request" runs the pipeline as before.

```bash
git add frontend/src && git commit -m "Accept map-chat handoff via URL hash; show transcript in a Map context panel" -m "Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 6: RiskScribe — Knowledge-graph evidence panel in the Data step

**Files:**
- Create: `frontend/src/lib/kg.ts`, `frontend/src/lib/kg.test.ts`, `frontend/src/components/screens/kg-evidence-panel.tsx`
- Modify: `frontend/src/components/screens/data-chart-screen.tsx`

**Interfaces:**
- Consumes: `POST ${NEXT_PUBLIC_MAP_URL}/api/kg-context` from Task 3 (response shape in Task 3's Interfaces). The map enables CORS globally, so the browser can call it cross-origin in dev.
- Produces: `fetchKgContext(query: string, signal?: AbortSignal): Promise<KgContext | null>` with an in-memory cache per query; `KgEvidencePanel({ query })`.

- [ ] **Step 1: Client + cache + test (test first)**

`frontend/src/lib/kg.test.ts`:

```ts
import { test } from "node:test";
import assert from "node:assert/strict";

process.env.NEXT_PUBLIC_MAP_URL = "http://map.test";
const { fetchKgContext } = await import("./kg.ts");

test("caches per query and posts the query", async () => {
  let calls = 0;
  globalThis.fetch = (async (_url: string, init: RequestInit) => {
    calls++;
    assert.equal(JSON.parse(init.body as string).query, "rain in Mobile");
    return new Response(JSON.stringify({ concepts: ["rain"], matched_classes: [], evidence: [], graph_paths: [] }), { status: 200 });
  }) as typeof fetch;
  assert.deepEqual((await fetchKgContext("rain in Mobile"))?.concepts, ["rain"]);
  await fetchKgContext("rain in Mobile");
  assert.equal(calls, 1);
});

test("non-ok response yields null and is not cached", async () => {
  let calls = 0;
  globalThis.fetch = (async () => { calls++; return new Response("x", { status: 500 }); }) as typeof fetch;
  assert.equal(await fetchKgContext("svi in Dallas"), null);
  await fetchKgContext("svi in Dallas");
  assert.equal(calls, 2);
});
```

`frontend/src/lib/kg.ts`:

```ts
// Knowledge-graph evidence from the AI Assist Map's FAISS ontology router.
// Disabled (returns null) unless NEXT_PUBLIC_MAP_URL is set.
export interface KgEvidence {
  label: string;
  parent_label: string;
  grounded: boolean;
  triggering_concept?: string;
  source_file?: string;
  source_link?: string;
}
export interface KgContext {
  concepts: string[];
  matched_classes: { label: string }[];
  evidence: KgEvidence[];
  graph_paths: string[];
}

export const MAP_URL = process.env.NEXT_PUBLIC_MAP_URL ?? "";
const cache = new Map<string, KgContext>();

export async function fetchKgContext(query: string, signal?: AbortSignal): Promise<KgContext | null> {
  if (!MAP_URL || !query.trim()) return null;
  const hit = cache.get(query);
  if (hit) return hit;
  try {
    const res = await fetch(`${MAP_URL}/api/kg-context`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ query }),
      signal,
    });
    if (!res.ok) return null;
    const ctx = (await res.json()) as KgContext;
    cache.set(query, ctx);
    return ctx;
  } catch {
    return null;
  }
}
```

Run `npm run test` → both new tests pass alongside the existing ones.

- [ ] **Step 2: Panel component**

`frontend/src/components/screens/kg-evidence-panel.tsx`:

```tsx
"use client";

import { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { fetchKgContext, MAP_URL, type KgContext } from "@/lib/kg";

type State = { kind: "loading" } | { kind: "ready"; ctx: KgContext } | { kind: "unavailable" };

export function KgEvidencePanel({ query }: { query: string }) {
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    if (!MAP_URL) return;
    const ac = new AbortController();
    setState({ kind: "loading" });
    fetchKgContext(query, ac.signal).then((ctx) => {
      if (ac.signal.aborted) return;
      setState(ctx && ctx.evidence.length ? { kind: "ready", ctx } : { kind: "unavailable" });
    });
    return () => ac.abort();
  }, [query]);

  if (!MAP_URL) return null;

  const grounded = state.kind === "ready" && state.ctx.evidence.some((e) => e.grounded);

  return (
    <div className="overflow-hidden rounded-[10px] border border-[#e5e7eb] bg-white shadow-[0_1px_3px_rgba(17,24,39,.05)]">
      <div className="flex items-center justify-between border-b border-[#e5e7eb] px-6 py-3">
        <div className="flex items-baseline gap-2.5">
          <h2 className="font-serif text-[15px] font-semibold text-[#172554]">Knowledge graph evidence</h2>
          <span className="text-[11px] text-gray-400">FLAI flood ontology · concept → class → source document</span>
        </div>
        {state.kind === "ready" && (
          <span className={grounded ? "rounded-full bg-[#ecfdf5] px-2 py-0.5 text-[10px] font-bold text-[#047857]" : "rounded-full bg-[#fef3c7] px-2 py-0.5 text-[10px] font-bold text-[#92400e]"}>
            {grounded ? "GROUNDED" : "UNGROUNDED"}
          </span>
        )}
      </div>

      {state.kind === "loading" && (
        <p className="flex items-center gap-2 px-6 py-4 text-[12.5px] text-gray-400">
          <Loader2 className="h-3.5 w-3.5 animate-spin" /> Consulting the flood ontology…
        </p>
      )}
      {state.kind === "unavailable" && (
        <p className="px-6 py-4 text-[12.5px] text-gray-400">No ontology concepts matched this request.</p>
      )}
      {state.kind === "ready" &&
        state.ctx.evidence.map((e, i) => (
          <div key={`${e.label}-${i}`} className="grid grid-cols-[1fr_auto] items-center gap-4 border-b border-[#f3f4f6] px-6 py-3 last:border-b-0">
            <div className="flex flex-wrap items-center gap-1.5 text-[12.5px]">
              <span className="rounded bg-[#eff6ff] px-2 py-0.5 font-semibold text-[#1d4ed8]">{e.triggering_concept || state.ctx.concepts[0] || "concept"}</span>
              <span className="text-gray-300">→</span>
              <span className="rounded border border-[#e5e7eb] px-2 py-0.5 text-gray-700">{e.parent_label}</span>
              <span className="text-gray-300">→</span>
              <span className="font-medium text-gray-900">{e.label}</span>
              {!e.grounded && <span className="text-[10px] text-[#92400e]">(not class-grounded)</span>}
            </div>
            {e.source_file &&
              (e.source_link ? (
                <a href={e.source_link} target="_blank" rel="noreferrer" className="font-mono text-[11px] text-[#1d4ed8] hover:underline">{e.source_file}</a>
              ) : (
                <span className="font-mono text-[11px] text-gray-500">{e.source_file}</span>
              ))}
          </div>
        ))}

      <p className="border-t border-[#f3f4f6] px-6 py-2.5 text-[11px] text-gray-400">
        Domain knowledge is contextual — it informs the story, it does not enter the immutable fact set.
      </p>
    </div>
  );
}
```

- [ ] **Step 3: Mount it in the Data step**

In `data-chart-screen.tsx` → `DataStep`: read `request` from the store (`const { result, loading, goNext, request } = useWizardStore();`), import `KgEvidencePanel`, and render `<KgEvidencePanel query={request} />` directly after the layers-table `<div>` and before the footer row.

- [ ] **Step 4: Verify and commit**

`npm run test && npm run lint && npm run build`. Manual with `NEXT_PUBLIC_MAP_URL=http://localhost:3001` in `frontend/.env.local` and the map's server running with an OpenAI key: run the Mobile County request → the Data step shows the panel with grounded paths; stop the map server → the panel shows "No ontology concepts matched this request." after the fetch fails; unset the env → panel absent. Without a key locally, verify only the last two states and say so.

```bash
git add frontend/src && git commit -m "Data step: knowledge-graph evidence panel fed by the map's /api/kg-context" -m "Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 7: Wire the submodule, run the full stack, verify, document (orchestrator)

**Files:**
- FLAI: add submodule `riskscribe/`; possibly `docker-compose.yml` (fallback only)
- RiskScribe: `PLAN.md`, `CLAUDE.md`

- [ ] **Step 1: Publish RiskScribe's branch and add the submodule**

```bash
cd /Users/margulanbaizhakyp/repos/RiskScribe && git push origin AAAI-27
cd /Users/margulanbaizhakyp/Documents/FLAI_PLATFORM && git submodule add -b AAAI-27 git@github.com:sli90/RiskScribe.git riskscribe && git commit -am "Add RiskScribe (AAAI-27) as a submodule" -m "Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

- [ ] **Step 2: Bring the stack up**

```bash
cp -n .env.example .env   # only if no .env exists; never overwrite
docker compose up -d --build
docker compose ps
```
Expected: `flai-nginx`, `flai-gateway`, `alabama-map`, `flai_postgres`, `flai-riskscribe` running; `create-flai-map-db` and `seed-flai-map-db` exited 0.

- [ ] **Step 3: HTTP checks**

```bash
for p in / /map/ /riskscribe/; do printf "%s " "$p"; curl -s -o /dev/null -w "%{http_code}\n" "http://localhost$p"; done
curl -s -X POST http://localhost/riskscribe/api/run -H 'content-type: application/json' -d '{"request":"Prepare a report on the monthly rainfall totals Jefferson County, Alabama received from 2022 to 2025, highlighting the overall trend and any unusually wet or dry months emergency managers should note."}' | python3 -c "import json,sys; d=json.load(sys.stdin); print(d.get('status'), list((d.get('phase2',{}).get('data_retrieval',{}).get('targets') or {}).keys()))"
curl -s -X POST http://localhost/map/api/kg-context -H 'content-type: application/json' -d '{"query":"land cover distribution in Mobile County"}' | head -c 300
```
Expected: three `200`s; the Jefferson rainfall run is **not** `degraded_needs_review` (that proves RiskScribe reads the shared `flai_map` database); kg-context returns JSON with `graph_paths`.

**Fallback if the Jefferson run is degraded because of a schema mismatch** (check `docker compose logs riskscribe` for the SQL error): mount the supplement's snapshot as a second database in the same Postgres and point RiskScribe at it — add `- ./riskscribe/riskscribe_supplement/docker/init:/docker-entrypoint-initdb.d/riskscribe:ro` is *not* picked up by Postgres (no recursion), so instead copy the two SQL files into `postgres-init/` as `10_riskscribe_extensions.sql` and `11_riskscribe_seed.sql` (they run against the default `ciroh` database), set `POSTGRES_DB=ciroh` on the `riskscribe` service, `docker compose down -v && docker compose up -d --build`, re-run the check, and record "schema parity: mentor to unify" in `PLAN.md`.

- [ ] **Step 4: Browser check of the handoff**

Open `http://localhost/map/`, open the chat, ask "What is the land cover distribution in Mobile County, Alabama?" (needs the OpenAI and Google keys in `.env`), click "Build an infographic from this chat →". Expected: lands on `http://localhost/riskscribe/`, request prefilled, Map-context panel open, hash cleared. Click "Parse request" → "Continue to Data" → the Data step shows the PostGIS layers table and, beneath it, the Knowledge-graph evidence panel. If the chat can't run for lack of keys, paste the hash URL from Task 5 Step 5 against `http://localhost/riskscribe/` instead and note the gap.

- [ ] **Step 5: Document and commit**

RiskScribe `PLAN.md`: append a "Platform integration (FLAI_PLATFORM branch `riskscribe-platform`)" table with rows for Tasks 1–7 and their status, plus a `[needs mentor]` row for the prompt-template follow-up. RiskScribe `CLAUDE.md`: one bullet under **Backend** pointing to this plan and the FLAI branch, and the two env vars. Commit on `AAAI-27`, push. Commit the FLAI branch and push it (`git push -u origin riskscribe-platform`).

---

## Self-review

- Coverage: hub menu (T2), stack trim (T1), map button + context handoff (T3 → T5), shared data (T1 compose + T7 verification), KG evidence in the Data step (T3 endpoint → T6 panel), new branch (T1), submodule + docs (T7). Ponytail: no new deps; every non-trivial branch has one `node:test` check (handoff parse, handoff build, kg cache); trivial `withBase` has none.
- Types: `Handoff.messages[].role` is `"user" | "bot"` in both T3 (`buildHandoff`) and T5 (`parseHandoffHash`); `KgContext.evidence[]` field names in T6 match `retrieve_grounded_evidence` in the map (`label`, `parent_label`, `grounded`, `triggering_concept`, `source_file`, `source_link`).
- Known ceilings: the prefilled request is the raw chat question, which the offline parser may reject (existing failure card handles it); the KG call costs one OpenAI round-trip per new request text.
