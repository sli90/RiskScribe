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

test("whitespace-only query returns null without calling fetch", async () => {
  let calls = 0;
  globalThis.fetch = (async () => { calls++; return new Response("{}", { status: 200 }); }) as typeof fetch;
  assert.equal(await fetchKgContext("   "), null);
  assert.equal(calls, 0);
});

test("fetch throwing (network error) yields null and is not cached", async () => {
  let calls = 0;
  globalThis.fetch = (async () => { calls++; throw new Error("network down"); }) as typeof fetch;
  assert.equal(await fetchKgContext("flood risk in Selma"), null);
  await fetchKgContext("flood risk in Selma");
  assert.equal(calls, 2);
});

test("an already-aborted signal yields null, not a thrown exception", async () => {
  globalThis.fetch = (async (_url: string, init: RequestInit) => {
    if (init.signal?.aborted) throw new DOMException("Aborted", "AbortError");
    return new Response("{}", { status: 200 });
  }) as typeof fetch;
  const controller = new AbortController();
  controller.abort();
  assert.equal(await fetchKgContext("aborted query", controller.signal), null);
});

test("ok response with a non-JSON body yields null and is not cached", async () => {
  let calls = 0;
  globalThis.fetch = (async () => { calls++; return new Response("not json", { status: 200 }); }) as typeof fetch;
  assert.equal(await fetchKgContext("bad json query"), null);
  await fetchKgContext("bad json query");
  assert.equal(calls, 2);
});

test("a response with an empty evidence array is still cached (it's a valid answer)", async () => {
  let calls = 0;
  globalThis.fetch = (async () => {
    calls++;
    return new Response(JSON.stringify({ concepts: [], matched_classes: [], evidence: [], graph_paths: [] }), { status: 200 });
  }) as typeof fetch;
  const first = await fetchKgContext("empty evidence query");
  assert.deepEqual(first?.evidence, []);
  await fetchKgContext("empty evidence query");
  assert.equal(calls, 1);
});

test("the cache key is the exact query string — trailing-space variants are different keys", async () => {
  let calls = 0;
  globalThis.fetch = (async () => {
    calls++;
    return new Response(JSON.stringify({ concepts: [], matched_classes: [], evidence: [], graph_paths: [] }), { status: 200 });
  }) as typeof fetch;
  await fetchKgContext("cache key query");
  await fetchKgContext("cache key query ");
  assert.equal(calls, 2);
});

test("an empty MAP_URL disables the client: null returned and fetch never called", async () => {
  delete process.env.NEXT_PUBLIC_MAP_URL;
  const disabledModule: typeof import("./kg.ts") = await import(new URL("./kg.ts?nomap", import.meta.url).href);
  let calls = 0;
  globalThis.fetch = (async () => { calls++; return new Response("{}", { status: 200 }); }) as typeof fetch;
  assert.equal(await disabledModule.fetchKgContext("any query"), null);
  assert.equal(calls, 0);
});
