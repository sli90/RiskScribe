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
