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
