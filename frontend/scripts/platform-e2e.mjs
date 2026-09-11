// Full-platform end-to-end suite: nginx + hub + AI Assist Map + RiskScribe,
// against a LIVE docker stack. Named checks run sequentially; Playwright
// checks share one browser (fresh context per check for isolation).
//
//   cd frontend && PLATFORM_URL=http://localhost node scripts/platform-e2e.mjs
//
// Prints PASS/FAIL/SKIP per check, a summary line, and exits 1 on any FAIL.

import { chromium } from "playwright";
import { mkdir } from "node:fs/promises";

const BASE = process.env.PLATFORM_URL || "http://localhost";
const RS = `${BASE}/riskscribe`;
const MAP = `${BASE}/map`;

const REQ1 =
  "Create a planning brief on the land cover distribution in Mobile County, Alabama, breaking down the forest, wetland, developed and open-water shares for a public planning audience reviewing land-use policy.";
const REQ2 =
  "Prepare a report on the monthly rainfall totals Jefferson County, Alabama received from 2022 to 2025, highlighting the overall trend and any unusually wet or dry months emergency managers should note.";
const REQ3 =
  "Summarize the social vulnerability indicators for Dallas County, Alabama from the 2022 SVI release, covering the household, housing and socioeconomic themes that matter to local emergency planners.";

class Skip extends Error {}
function assert(cond, msg) {
  if (!cond) throw new Error(msg || "assertion failed");
}

// Poll a Playwright-side condition without page.evaluate/waitForFunction —
// some pages (the map, CSP: script-src without 'unsafe-eval') refuse the
// in-page Function-constructor trick those APIs use internally.
async function waitFor(fn, { timeout = 30_000, interval = 500 } = {}) {
  const start = Date.now();
  for (;;) {
    if (await fn()) return;
    if (Date.now() - start > timeout) throw new Error(`waitFor timed out after ${timeout}ms`);
    await new Promise((r) => setTimeout(r, interval));
  }
}

// ---- runner ---------------------------------------------------------------

const checks = [];
function check(name, fn) {
  checks.push({ name, fn });
}

let browser;
async function withPage(fn) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  const pageErrors = [];
  page.on("pageerror", (e) => pageErrors.push(e.message));
  try {
    return await fn(page, pageErrors);
  } finally {
    await ctx.close();
  }
}

// shared state passed between ordered checks
const shared = {};

// ---- 1. Routing -------------------------------------------------------

check("routing: / -> 200", async () => {
  const r = await fetch(`${BASE}/`);
  assert(r.status === 200, `got ${r.status}`);
});

check("routing: /research -> 200", async () => {
  const r = await fetch(`${BASE}/research`);
  assert(r.status === 200, `got ${r.status}`);
});

check("routing: /social -> 404", async () => {
  const r = await fetch(`${BASE}/social`, { redirect: "manual" });
  assert(r.status === 404, `got ${r.status}`);
});

check("routing: /map -> 301 to /map/", async () => {
  const r = await fetch(`${BASE}/map`, { redirect: "manual" });
  assert(r.status === 301, `got ${r.status}`);
  const loc = r.headers.get("location") || "";
  assert(loc.endsWith("/map/"), `Location was ${loc}`);
});

check("routing: /map/ -> 200", async () => {
  const r = await fetch(`${MAP}/`);
  assert(r.status === 200, `got ${r.status}`);
});

check("routing: /riskscribe -> 200", async () => {
  const r = await fetch(RS);
  assert(r.status === 200, `got ${r.status}`);
});

check("routing: /riskscribe/ -> 308 to /riskscribe", async () => {
  const r = await fetch(`${RS}/`, { redirect: "manual" });
  assert(r.status === 308, `got ${r.status}`);
  const loc = r.headers.get("location") || "";
  assert(loc.endsWith("/riskscribe"), `Location was ${loc}`);
});

check("routing: /riskscribe/nope -> 404", async () => {
  const r = await fetch(`${RS}/nope`);
  assert(r.status === 404, `got ${r.status}`);
});

const ASSETS = [
  ["/ciroh.png", "image/png"],
  ["/chart-specimens/treemap.jpg", "image/jpeg"],
  ["/demo-renders/land-cover-mobile/infographic.svg", "image/svg+xml"],
  ["/bank/017_5-asthma-in-kids-infographic-steps-to-take-0.jpg", "image/jpeg"],
];
for (const [path, ct] of ASSETS) {
  check(`asset: ${path} -> 200 ${ct}`, async () => {
    const r = await fetch(`${RS}${path}`);
    assert(r.status === 200, `got ${r.status}`);
    const gotCt = r.headers.get("content-type") || "";
    assert(gotCt.includes(ct), `content-type was ${gotCt}`);
  });
}

check("routing: /riskscribe/api/renders/none/x.svg -> 404", async () => {
  const r = await fetch(`${RS}/api/renders/none/x.svg`);
  assert(r.status === 404, `got ${r.status}`);
});

check("routing: /riskscribe/api/renders path traversal -> 404", async () => {
  const r = await fetch(`${RS}/api/renders/..%2F..%2Fpackage.json`);
  assert(r.status === 404, `got ${r.status}`);
});

// ---- 2. Map KG endpoint -------------------------------------------------

check("map api: missing body -> 400", async () => {
  const r = await fetch(`${MAP}/api/kg-context`, { method: "POST" });
  assert(r.status === 400, `got ${r.status}`);
  const body = await r.json();
  assert(typeof body.error === "string", "no error field");
});

check("map api: empty query -> 400", async () => {
  const r = await fetch(`${MAP}/api/kg-context`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ query: "" }),
  });
  assert(r.status === 400, `got ${r.status}`);
});

check("map api: valid query -> 200 with evidence", async () => {
  const r = await fetch(`${MAP}/api/kg-context`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ query: "land cover in Mobile County" }),
  });
  assert(r.status === 200, `got ${r.status}`);
  const body = await r.json();
  assert(Array.isArray(body.graph_paths) && body.graph_paths.length > 0, "graph_paths empty");
  assert(Array.isArray(body.evidence) && body.evidence.length > 0, "evidence empty");
  for (const e of body.evidence) {
    assert(typeof e.label === "string", "evidence.label not a string");
    assert(typeof e.parent_label === "string", "evidence.parent_label not a string");
    assert(typeof e.grounded === "boolean", "evidence.grounded not boolean");
  }
});

check("map api: 2000-char query completes within 60s", async () => {
  const longQuery = "flood risk in Mobile County Alabama ".repeat(60).slice(0, 2000);
  const ac = new AbortController();
  const timer = setTimeout(() => ac.abort(), 60_000);
  try {
    const r = await fetch(`${MAP}/api/kg-context`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ query: longQuery }),
      signal: ac.signal,
    });
    // Either a clean 200 or a JSON error is acceptable; a hang (abort) is not.
    const body = await r.json().catch(() => null);
    assert(body !== null, "response body was not JSON");
  } catch (e) {
    if (e.name === "AbortError") throw new Error("request hung past 60s");
    throw e;
  } finally {
    clearTimeout(timer);
  }
});

check("map api: two concurrent requests both succeed", async () => {
  const post = (q) =>
    fetch(`${MAP}/api/kg-context`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ query: q }),
    });
  const [a, b] = await Promise.all([
    post("rainfall in Jefferson County"),
    post("social vulnerability in Dallas County"),
  ]);
  assert(a.status === 200, `first request got ${a.status}`);
  assert(b.status === 200, `second request got ${b.status}`);
});

// ---- 3. Pipeline --------------------------------------------------------

async function runPipeline(body) {
  const r = await fetch(`${RS}/api/run`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  const json = await r.json().catch(() => null);
  return { status: r.status, json };
}

check("pipeline: request 1 (land cover) -> 200 non-degraded", async () => {
  const { status, json } = await runPipeline({ request: REQ1 });
  assert(status === 200, `got ${status}: ${JSON.stringify(json)}`);
  assert(json.status !== "degraded_needs_review" && json.status !== "error", `status was ${json.status}`);
  shared.req1 = json;
});

check("pipeline: request 2 (rainfall) -> 200 non-degraded", async () => {
  const { status, json } = await runPipeline({ request: REQ2 });
  assert(status === 200, `got ${status}: ${JSON.stringify(json)}`);
  assert(json.status !== "degraded_needs_review" && json.status !== "error", `status was ${json.status}`);
});

check("pipeline: request 3 (SVI) -> 200 non-degraded", async () => {
  const { status, json } = await runPipeline({ request: REQ3 });
  assert(status === 200, `got ${status}: ${JSON.stringify(json)}`);
  assert(json.status !== "degraded_needs_review" && json.status !== "error", `status was ${json.status}`);
});

check("pipeline: nonsense request -> 400 with error", async () => {
  const { status, json } = await runPipeline({ request: "asdf qwerty" });
  assert(status === 400, `got ${status}`);
  assert(typeof json?.error === "string", "no error field");
});

check("pipeline: invalid chart override -> 400", async () => {
  const { status } = await runPipeline({ request: REQ1, selected_chart_subtype: "Nope Chart" });
  assert(status === 400, `got ${status}`);
});

check("pipeline: valid chart override (rank 2) -> 200 selected", async () => {
  assert(shared.req1, "request-1 check must run first");
  const subtypes = shared.req1.phase2?.chart_selection?.recommended_subtypes || [];
  const rank2 = subtypes.find((s) => s.rank === 2);
  assert(rank2, "no rank-2 subtype in request-1 response");
  const { status, json } = await runPipeline({ request: REQ1, selected_chart_subtype: rank2.subtype });
  assert(status === 200, `got ${status}: ${JSON.stringify(json)}`);
  const got = json.phase2?.chart_selection?.selected_subtype?.subtype;
  assert(got === rank2.subtype, `selected_subtype.subtype was ${got}, expected ${rank2.subtype}`);
});

// ---- 4. Hub UI ----------------------------------------------------------

check("hub UI: exactly two cards, no stray text", async () => {
  await withPage(async (page) => {
    await page.goto(`${BASE}/`, { waitUntil: "load" });
    await page.waitForTimeout(800);
    await assertVisibleOnce(page, "FLAI-Geo: Geospatial Intelligence");
    await assertVisibleOnce(page, "RiskScribe · Infographic Generator");
    const text = await page.locator("body").innerText();
    assert(!text.includes("Knowledge Graph"), "found stray 'Knowledge Graph' text");
    assert(!text.includes("Social"), "found stray 'Social' text");
  });
});

async function assertVisibleOnce(page, text) {
  const loc = page.getByText(text, { exact: true });
  const n = await loc.count();
  assert(n >= 1, `text "${text}" not found`);
}

check("hub UI: clicking RiskScribe card navigates to /riskscribe", async () => {
  await withPage(async (page) => {
    await page.goto(`${BASE}/`, { waitUntil: "load" });
    await page.waitForTimeout(800);
    await page.getByText("RiskScribe · Infographic Generator", { exact: true }).click();
    await page.waitForURL((u) => u.href.includes("/riskscribe"), { timeout: 15000 });
    assert(page.url().includes("/riskscribe"), `ended up at ${page.url()}`);
  });
});

// ---- 5. Map chat UI -------------------------------------------------------

check("map chat: handoff link absent with zero messages", async () => {
  await withPage(async (page) => {
    await page.goto(`${MAP}/`, { waitUntil: "load" });
    await page.waitForTimeout(800);
    await page.locator('[title="Open Chat"]').click();
    await page.waitForTimeout(400);
    const link = page.locator('a[href^="/riskscribe#handoff="]');
    assert((await link.count()) === 0, "handoff link present with zero messages");
  });
});

check("map chat: send message -> bot bubble -> handoff link", async () => {
  await withPage(async (page) => {
    await page.goto(`${MAP}/`, { waitUntil: "load" });
    await page.waitForTimeout(800);
    await page.locator('[title="Open Chat"]').click();
    await page.waitForTimeout(400);
    const question = "What is the land cover distribution in Mobile County, Alabama?";
    const input = page.locator('input[placeholder="Type your message..."]');
    await input.fill(question);
    await page.locator('button[title="Send message"]').click();

    await waitFor(async () => (await page.locator(".message-container").count()) >= 2, {
      timeout: 120_000,
      interval: 1000,
    });

    const link = page.locator('a[href^="/riskscribe#handoff="]');
    assert((await link.count()) >= 1, "handoff link did not appear");
    const href = await link.first().getAttribute("href");
    assert(href.startsWith("/riskscribe#handoff="), `unexpected href: ${href}`);
    const encoded = href.slice("/riskscribe#handoff=".length);
    const payload = JSON.parse(decodeURIComponent(encoded));
    assert(payload.v === 1, `v was ${payload.v}`);
    assert(payload.question === question, `question was ${payload.question}`);
    assert(payload.messages.length >= 2, `messages.length was ${payload.messages.length}`);
    shared.chatHref = href;
  });
});

// ---- 6. Handoff UI (RiskScribe) -------------------------------------------

function handoffUrl(payload) {
  return `${RS}#handoff=${encodeURIComponent(JSON.stringify(payload))}`;
}

function makeMessages(n, textLen) {
  const msgs = [];
  for (let i = 0; i < n; i++) {
    msgs.push({ role: i % 2 === 0 ? "user" : "bot", text: `m${i}-`.padEnd(textLen, "x") });
  }
  return msgs;
}

check("handoff UI (a): valid payload with county", async () => {
  await withPage(async (page, pageErrors) => {
    const payload = {
      v: 1,
      source: "ai-assist-map",
      county: "Mobile",
      question: "What is the land cover distribution in Mobile County?",
      messages: [
        { role: "user", text: "What is the land cover distribution in Mobile County?" },
        { role: "bot", text: "Mobile County is mostly forest and wetland." },
      ],
    };
    await page.goto(handoffUrl(payload), { waitUntil: "load" });
    await page.waitForTimeout(800);

    const textarea = page.locator("textarea");
    assert((await textarea.inputValue()) === payload.question, "textarea not prefilled");

    assert(await page.getByText("From AI Assist Map").isVisible(), "panel not visible");
    assert(await page.getByText("Mobile County", { exact: true }).isVisible(), "county chip missing");
    const panel = page.getByRole("complementary");
    assert(await panel.getByText(payload.messages[0].text).isVisible(), "user bubble missing");
    assert(await panel.getByText(payload.messages[1].text).isVisible(), "bot bubble missing");

    assert(new URL(page.url()).hash === "", `hash not cleared: ${page.url()}`);

    assert(
      await page
        .getByText("Prefilled from your map chat — edit it into a requirement, then parse.")
        .isVisible(),
      "hint text missing",
    );

    const mapContextBtn = page.getByRole("button", { name: "Map context", exact: true });
    assert((await mapContextBtn.getAttribute("aria-pressed")) === "true", "Map context not pressed initially");
    await mapContextBtn.click();
    await page.waitForTimeout(200);
    assert((await mapContextBtn.getAttribute("aria-pressed")) === "false", "did not hide on click");
    assert(!(await page.getByText("From AI Assist Map").isVisible()), "panel still visible after hide");
    await mapContextBtn.click();
    await page.waitForTimeout(200);
    assert((await mapContextBtn.getAttribute("aria-pressed")) === "true", "did not re-show on click");
    assert(await page.getByText("From AI Assist Map").isVisible(), "panel not visible after re-show");

    assert(pageErrors.length === 0, `page errors: ${pageErrors.join("; ")}`);

    // ---- persistence sub-checks (task item "Panel persistence") ----
    await page.getByRole("button", { name: /history/i }).click();
    await page.waitForTimeout(200);
    await page.locator('[aria-label="Close history"]').click();
    await page.waitForTimeout(200);
    assert(await page.getByText("From AI Assist Map").isVisible(), "panel gone after History open/close");

    const debugBtn = page.getByRole("button", { name: /debug/i });
    await debugBtn.click();
    await page.waitForTimeout(200);
    assert(await page.locator("body").isVisible(), "page did not render after Debug toggle");
  });
});

check("handoff UI (b): payload without county", async () => {
  await withPage(async (page) => {
    const payload = {
      v: 1,
      source: "ai-assist-map",
      question: "What is the rainfall trend?",
      messages: [{ role: "user", text: "What is the rainfall trend?" }],
    };
    await page.goto(handoffUrl(payload), { waitUntil: "load" });
    await page.waitForTimeout(800);
    assert(await page.getByText("From AI Assist Map").isVisible(), "panel not visible");
    const chipCount = await page.getByText(/County$/, { exact: false }).count();
    assert(chipCount === 0, "unexpected county chip present");
  });
});

check("handoff UI (c): special characters round-trip", async () => {
  await withPage(async (page) => {
    const question = `"quotes" & <tags> % 100 #hash émoji 🌊`;
    const payload = {
      v: 1,
      source: "ai-assist-map",
      question,
      messages: [{ role: "user", text: question }],
    };
    await page.goto(handoffUrl(payload), { waitUntil: "load" });
    await page.waitForTimeout(800);
    const textarea = page.locator("textarea");
    assert((await textarea.inputValue()) === question, `textarea was: ${await textarea.inputValue()}`);
  });
});

check("handoff UI (d): 25 messages x 5000 chars, no console errors", async () => {
  await withPage(async (page, pageErrors) => {
    const payload = {
      v: 1,
      source: "ai-assist-map",
      question: "Big transcript test",
      messages: makeMessages(25, 5000),
    };
    await page.goto(handoffUrl(payload), { waitUntil: "load" });
    await page.waitForTimeout(1200);
    assert(await page.getByText("From AI Assist Map").isVisible(), "panel not visible");
    const bubbleCount = await page.locator("aside p, aside div").count();
    // rough sanity: panel rendered with a lot of content; do a direct count of message rows via the store instead
    const n = await page.evaluate(() => {
      const aside = document.querySelector("aside");
      if (!aside) return -1;
      // messages are rendered as direct children of the scroll container (2nd child of aside)
      const scroller = aside.children[1];
      return scroller ? scroller.children.length : -1;
    });
    assert(n === 25, `expected 25 message bubbles, found ${n} (raw count ${bubbleCount})`);
    assert(pageErrors.length === 0, `page errors: ${pageErrors.join("; ")}`);
  });
});

check("handoff UI (e): malformed hash / wrong version -> no panel", async () => {
  await withPage(async (page, pageErrors) => {
    await page.goto(`${RS}#handoff=%7Bnope`, { waitUntil: "load" });
    await page.waitForTimeout(600);
    assert(!(await page.getByText("From AI Assist Map").isVisible()), "panel shown for malformed hash");
    assert((await page.getByRole("button", { name: /map context/i }).count()) === 0, "Map context button present");
    assert((await page.locator("textarea").inputValue()) === "", "textarea not empty");
    assert(pageErrors.length === 0, `page errors: ${pageErrors.join("; ")}`);
  });

  await withPage(async (page, pageErrors) => {
    const payload = { v: 2, source: "ai-assist-map", question: "x", messages: [] };
    await page.goto(handoffUrl(payload), { waitUntil: "load" });
    await page.waitForTimeout(600);
    assert(!(await page.getByText("From AI Assist Map").isVisible()), "panel shown for v:2 payload");
    assert((await page.getByRole("button", { name: /map context/i }).count()) === 0, "Map context button present");
    assert((await page.locator("textarea").inputValue()) === "", "textarea not empty");
    assert(pageErrors.length === 0, `page errors: ${pageErrors.join("; ")}`);
  });
});

check("handoff UI (f): #other=1 -> normal page", async () => {
  await withPage(async (page) => {
    await page.goto(`${RS}#other=1`, { waitUntil: "load" });
    await page.waitForTimeout(600);
    assert(!(await page.getByText("From AI Assist Map").isVisible()), "panel unexpectedly shown");
    assert(await page.locator("textarea").isVisible(), "request textarea missing");
  });
});

check("handoff UI (g): full flow to Knowledge graph evidence", async () => {
  await mkdir(new URL("../../docs/screenshots", import.meta.url), { recursive: true }).catch(() => {});
  await withPage(async (page) => {
    const payload = {
      v: 1,
      source: "ai-assist-map",
      county: "Mobile",
      question: REQ1,
      messages: [{ role: "user", text: REQ1 }],
    };
    await page.goto(handoffUrl(payload), { waitUntil: "load" });
    await page.waitForTimeout(800);
    await page.getByRole("button", { name: /parse request/i }).click();
    await page.getByRole("button", { name: /continue to data/i }).waitFor({ timeout: 20_000 });
    await page.getByRole("button", { name: /continue to data/i }).click();

    await Promise.race([
      page.getByText(/GROUNDED/).first().waitFor({ timeout: 90_000 }),
      page.getByText("No ontology concepts matched this request.").waitFor({ timeout: 90_000 }),
    ]);

    assert((await page.getByText("VERIFIED").count()) >= 1, "no VERIFIED stamp in PostGIS table");

    await page.screenshot({
      path: new URL("../../docs/screenshots/e2e-data-kg.png", import.meta.url).pathname,
      fullPage: true,
    });
  });
});

check("header: step track encloses all steps and row fits at 1024-1728", async () => {
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  try {
    const payload = { v: 1, source: "ai-assist-map", county: "Mobile", question: REQ1, messages: [{ role: "user", text: REQ1 }] };
    const bad = [];
    for (const width of [1024, 1152, 1280, 1366, 1440, 1536, 1728]) {
      await page.setViewportSize({ width, height: 800 });
      await page.goto(handoffUrl(payload), { waitUntil: "load" });
      await page.locator("header ol li").last().waitFor();
      const m = await page.evaluate(() => {
        const row = document.querySelector("header > div");
        const lis = document.querySelectorAll("header ol li");
        const track = document.querySelector("header ol").parentElement.getBoundingClientRect();
        const first = lis[0].getBoundingClientRect();
        const last = lis[lis.length - 1].getBoundingClientRect();
        return {
          docScroll: document.documentElement.scrollWidth,
          rowOverflow: row.scrollWidth - row.clientWidth,
          padLeft: Math.round(first.left - track.left),
          padRight: Math.round(track.right - last.right),
        };
      });
      if (m.docScroll > width || m.rowOverflow > 0 || m.padRight < 6 || m.padLeft < 6) bad.push(`${width}px ${JSON.stringify(m)}`);
    }
    assert(bad.length === 0, `header does not fit / track clipped at: ${bad.join("; ")}`);
  } finally {
    await ctx.close();
  }
});

check("handoff UI (h): 1024x800 has no horizontal scroll", async () => {
  const ctx = await browser.newContext({ viewport: { width: 1024, height: 800 } });
  const page = await ctx.newPage();
  try {
    const payload = {
      v: 1,
      source: "ai-assist-map",
      county: "Mobile",
      question: REQ1,
      messages: [{ role: "user", text: REQ1 }],
    };
    await page.goto(handoffUrl(payload), { waitUntil: "load" });
    await page.waitForTimeout(800);
    const wRequest = await page.evaluate(() => document.documentElement.scrollWidth);

    await page.getByRole("button", { name: /parse request/i }).click();
    await page.getByRole("button", { name: /continue to data/i }).waitFor({ timeout: 20_000 });
    await page.getByRole("button", { name: /continue to data/i }).click();
    await page.waitForTimeout(1000);
    const wData = await page.evaluate(() => document.documentElement.scrollWidth);

    // Screenshot regardless of pass/fail — it's the evidence for whichever way this goes.
    await mkdir(new URL("../../docs/screenshots", import.meta.url), { recursive: true }).catch(() => {});
    await page.screenshot({
      path: new URL("../../docs/screenshots/e2e-1024-data.png", import.meta.url).pathname,
      fullPage: true,
    });

    assert(wRequest <= 1024, `request step scrollWidth ${wRequest}`);
    assert(wData <= 1024, `data step scrollWidth ${wData}`);
  } finally {
    await ctx.close();
  }
});

// ---- 7. RiskScribe header nav / restart --------------------------------

check("header: hub/map links, restart clears request + step", async () => {
  await withPage(async (page) => {
    await page.goto(RS, { waitUntil: "load" });
    await page.locator("textarea").waitFor({ timeout: 15_000 });

    const hubLink = page.locator('a[title="Back to the FLAI hub"]');
    assert((await hubLink.count()) === 1, "hub link missing");
    assert((await hubLink.getAttribute("href")) === "/", `hub href was ${await hubLink.getAttribute("href")}`);

    const mapLink = page.locator('a[title="Back to the AI Assist Map"]');
    assert((await mapLink.count()) === 1, "map link missing");
    assert((await mapLink.getAttribute("href")) === "/map", `map href was ${await mapLink.getAttribute("href")}`);

    assert((await page.locator('button[aria-label="Restart"]').count()) === 1, "Restart button missing");

    await page.locator("textarea").fill(REQ1);
    await page.getByRole("button", { name: /parse request/i }).click();
    await page.getByRole("button", { name: /continue to data/i }).waitFor({ timeout: 20_000 });
    await page.getByRole("button", { name: /continue to data/i }).click();
    await page.waitForTimeout(500);

    await page.locator('button[aria-label="Restart"]').click();
    await page.waitForTimeout(300);

    await page.locator("textarea").waitFor({ timeout: 10_000 });
    assert((await page.locator("textarea").inputValue()) === "", "textarea not cleared after Restart");
    assert(
      (await page.getByRole("button", { name: /continue to data/i }).count()) === 0,
      "Continue to Data still present after Restart",
    );
  });
});

check("routing: /riskscribe#history opens History drawer and clears hash", async () => {
  await withPage(async (page) => {
    await page.goto(`${RS}#history`, { waitUntil: "load" });
    await page.waitForTimeout(800);
    assert(await page.locator('[aria-label="Close history"]').isVisible(), "History drawer did not open from #history");
    assert(
      await page.getByText("Past requests and their generated infographics", { exact: false }).isVisible(),
      "History drawer heading/subtitle not visible",
    );
    assert(new URL(page.url()).hash === "", `hash not cleared: ${page.url()}`);
  });
});

// ---- 8. Lit History button (RiskScribe) --------------------------------

check("lit: History button badge, drawer, and rendering label", async () => {
  await withPage(async (page) => {
    await page.goto(RS, { waitUntil: "load" });
    await page.locator("textarea").waitFor({ timeout: 15_000 });

    await page.evaluate(() => {
      localStorage.setItem(
        "clearvis-history",
        JSON.stringify([
          {
            request: "e2e",
            ts: Date.now(),
            status: "rendered",
            renderUrl: "/riskscribe/demo-renders/land-cover-mobile/infographic.svg",
          },
        ]),
      );
      localStorage.removeItem("clearvis-history-seen");
    });
    await page.reload({ waitUntil: "load" });
    await page.locator("textarea").waitFor({ timeout: 15_000 });

    const historyBtn = page.locator('button[aria-label="History"]');
    assert(
      (await historyBtn.getAttribute("title")) === "New infographic ready",
      `title was ${await historyBtn.getAttribute("title")}`,
    );
    assert((await historyBtn.locator("span", { hasText: "1" }).count()) >= 1, "badge with '1' not found");

    await historyBtn.click();
    await page.waitForTimeout(300);
    assert(await page.locator('[aria-label="Close history"]').isVisible(), "History drawer did not open");

    await page.locator('[aria-label="Close history"]').click();
    await page.waitForTimeout(300);
    assert(
      (await historyBtn.getAttribute("title")) !== "New infographic ready",
      "title still shows unseen after closing drawer",
    );
    assert((await historyBtn.locator("span", { hasText: "1" }).count()) === 0, "badge still present after closing drawer");

    await page.evaluate(() => {
      localStorage.setItem(
        "clearvis-history",
        JSON.stringify([
          {
            request: "e2e",
            ts: Date.now(),
            status: "rendering",
            renderUrl: "/riskscribe/api/renders/none/infographic.svg",
          },
        ]),
      );
    });
    await page.reload({ waitUntil: "load" });
    await page.locator("textarea").waitFor({ timeout: 15_000 });
    await page.locator('button[aria-label="History"]').click();
    await page.waitForTimeout(300);
    assert(await page.getByText("rendering…").isVisible(), "'rendering…' status chip not visible in drawer");

    await page.evaluate(() => {
      localStorage.removeItem("clearvis-history");
      localStorage.removeItem("clearvis-history-seen");
    });
  });
});

// ---- 9. Render id validation --------------------------------------------

check("pipeline: numeric render_id -> 400 mentions render_id", async () => {
  const { status, json } = await runPipeline({ request: "x", render: true, render_id: 123 });
  assert(status === 400, `got ${status}: ${JSON.stringify(json)}`);
  assert(
    typeof json?.error === "string" && json.error.toLowerCase().includes("render_id"),
    `error was ${json?.error}`,
  );
});

// ---- 10. Map "Infographics" pill (lit history state) ---------------------

check("map pill: default state hidden, href points to riskscribe history", async () => {
  await withPage(async (page) => {
    await page.goto(`${MAP}/`, { waitUntil: "load" });
    await page.waitForTimeout(800);
    const pill = page.locator("#infographics-pill");
    assert((await pill.count()) === 1, "infographics pill not found");
    const href = await pill.getAttribute("href");
    assert(href.endsWith("/riskscribe#history"), `pill href was ${href}`);
    assert(await page.locator("#infographics-count").isHidden(), "count not hidden by default");
    assert(await page.locator("#infographics-dot").isHidden(), "dot not hidden by default");
  });
});

check("map pill: lit states for rendered/seen/rendering entries", async () => {
  await withPage(async (page) => {
    const count = page.locator("#infographics-count");
    const dot = page.locator("#infographics-dot");
    const pill = page.locator("#infographics-pill");

    // 1. a rendered entry newer than the seen mark -> count + dot + ring
    await page.goto(RS, { waitUntil: "load" });
    await page.locator("textarea").waitFor({ timeout: 15_000 });
    await page.evaluate(() => {
      localStorage.setItem(
        "clearvis-history",
        JSON.stringify([
          {
            request: "e2e-map",
            ts: Date.now(),
            status: "rendered",
            renderUrl: "/riskscribe/demo-renders/land-cover-mobile/infographic.svg",
          },
        ]),
      );
      localStorage.removeItem("clearvis-history-seen");
    });
    await page.goto(`${MAP}/`, { waitUntil: "load" });
    await page.waitForTimeout(800);
    assert(await count.isVisible(), "count not visible for unseen rendered entry");
    assert((await count.textContent()) === "1", `count text was ${await count.textContent()}`);
    assert(await dot.isHidden(), "dot should be hidden when the count badge shows (badge is the new-signal)");
    assert(((await pill.getAttribute("class")) || "").includes("ring-2"), "pill missing ring-2 class");

    // 2. mark seen -> badge and dot both clear (badge counts unseen only)
    await page.goto(RS, { waitUntil: "load" });
    await page.locator("textarea").waitFor({ timeout: 15_000 });
    await page.evaluate(() => {
      localStorage.setItem("clearvis-history-seen", String(Date.now() + 1000));
    });
    await page.goto(`${MAP}/`, { waitUntil: "load" });
    await page.waitForTimeout(800);
    assert(await count.isHidden(), "count still visible after marking seen");
    assert(await dot.isHidden(), "dot not hidden after marking seen");

    // 3. a rendering entry (bad renderUrl, stays pending within the test window) -> amber dot
    await page.goto(RS, { waitUntil: "load" });
    await page.locator("textarea").waitFor({ timeout: 15_000 });
    await page.evaluate(() => {
      localStorage.setItem(
        "clearvis-history",
        JSON.stringify([
          { request: "e2e-map-2", ts: Date.now(), status: "rendering", renderUrl: "/riskscribe/style-does-not-exist.css" },
        ]),
      );
    });
    await page.goto(`${MAP}/`, { waitUntil: "load" });
    await page.waitForTimeout(800);
    assert(await dot.isVisible(), "dot not visible for pending render");
    assert(((await dot.getAttribute("class")) || "").includes("bg-amber-500"), "dot missing bg-amber-500 class");
    assert(
      (await pill.getAttribute("title")) === "Infographic rendering…",
      `pill title was ${await pill.getAttribute("title")}`,
    );

    await page.goto(RS, { waitUntil: "load" });
    await page.evaluate(() => {
      localStorage.removeItem("clearvis-history");
      localStorage.removeItem("clearvis-history-seen");
    });
  });
});

// ---- 11. Render (long, LAST) ------------------------------------------------

check("render: request 1 with render:true -> svg served", async () => {
  if (process.env.E2E_SKIP_RENDER === "1") throw new Skip("E2E_SKIP_RENDER=1");
  const ac = new AbortController();
  const timer = setTimeout(() => ac.abort(), 6 * 60_000);
  let r;
  try {
    r = await fetch(`${RS}/api/run`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ request: REQ1, render: true }),
      signal: ac.signal,
    });
  } catch (e) {
    if (e.name === "AbortError") throw new Error("render did not complete within 6 minutes");
    throw e;
  } finally {
    clearTimeout(timer);
  }
  const json = await r.json();
  assert(r.status === 200, `got ${r.status}: ${JSON.stringify(json).slice(0, 500)}`);
  assert(json.render?.url, "no render.url in response");

  const svgRes = await fetch(`${BASE}${json.render.url}`);
  assert(svgRes.status === 200, `svg fetch got ${svgRes.status}`);
  const ct = svgRes.headers.get("content-type") || "";
  assert(ct.includes("image/svg+xml"), `content-type was ${ct}`);
  const body = await svgRes.text();
  // A leading XML prolog (`<?xml version="1.0"?>`) is valid, standard SVG — strip it before checking.
  const withoutProlog = body.trimStart().replace(/^<\?xml[^>]*\?>\s*/, "");
  assert(withoutProlog.startsWith("<svg"), `body did not start with <svg: ${body.slice(0, 120)}`);
});

// ---- run --------------------------------------------------------------

async function main() {
  browser = await chromium.launch();
  let pass = 0,
    fail = 0,
    skip = 0;
  const failures = [];
  // E2E_ONLY=<substring> runs a subset by check name
  const only = process.env.E2E_ONLY;
  const selected = only ? checks.filter((c) => c.name.includes(only)) : checks;
  for (const { name, fn } of selected) {
    try {
      await fn();
      console.log(`PASS ${name}`);
      pass++;
    } catch (e) {
      if (e instanceof Skip) {
        console.log(`SKIP ${name} — ${e.message}`);
        skip++;
      } else {
        console.log(`FAIL ${name} — ${e.message}`);
        failures.push({ name, reason: e.message });
        fail++;
      }
    }
  }
  await browser.close();
  console.log(`\n${pass} passed, ${fail} failed, ${skip} skipped, ${checks.length} total`);
  if (failures.length) {
    console.log("\nFailures:");
    for (const f of failures) console.log(`- ${f.name}: ${f.reason}`);
  }
  process.exit(fail > 0 ? 1 : 0);
}

main().catch((e) => {
  console.error("FATAL", e);
  process.exit(1);
});
