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

test("requires a leading #", () => {
  assert.equal(parseHandoffHash(`handoff=${encodeURIComponent(JSON.stringify(payload))}`), null);
});

test("extra params tacked on after the payload break parsing (single-param format)", () => {
  const encoded = encodeURIComponent(JSON.stringify(payload));
  assert.equal(parseHandoffHash(`#handoff=${encoded}&other=1`), null);
});

test("rejects a message missing role or text, or with an invalid role", () => {
  const bad1 = { ...payload, messages: [{ text: "no role" }] };
  const bad2 = { ...payload, messages: [{ role: "user" }] };
  const bad3 = { ...payload, messages: [{ role: "admin", text: "bad role" }] };
  const okThenBad = { ...payload, messages: [{ role: "user", text: "fine" }, { role: "bot" }] };
  for (const bad of [bad1, bad2, bad3, okThenBad]) {
    assert.equal(parseHandoffHash(`#handoff=${encodeURIComponent(JSON.stringify(bad))}`), null);
  }
});

test("rejects a non-string question", () => {
  const bad = { ...payload, question: 42 };
  assert.equal(parseHandoffHash(`#handoff=${encodeURIComponent(JSON.stringify(bad))}`), null);
});

test("rejects v as a string instead of the number 1", () => {
  const bad = { ...payload, v: "1" };
  assert.equal(parseHandoffHash(`#handoff=${encodeURIComponent(JSON.stringify(bad))}`), null);
});

test("returns null instead of throwing on a malformed % escape", () => {
  assert.equal(parseHandoffHash("#handoff=%E0%A4%A"), null);
});

test("parses a very large payload", () => {
  const big = {
    ...payload,
    messages: Array.from({ length: 25 }, (_, i) => ({ role: i % 2 === 0 ? "user" : "bot", text: "x".repeat(5000) })),
  };
  const h = parseHandoffHash(`#handoff=${encodeURIComponent(JSON.stringify(big))}`);
  assert.equal(h?.messages.length, 25);
  assert.equal(h?.messages[0].text.length, 5000);
});

test("round-trips unicode, emoji and reserved characters in text", () => {
  const tricky = "emoji \u{1F600} unicode éè chars &<>\"'%#";
  const withTricky = { ...payload, question: tricky, messages: [{ role: "user", text: tricky }] };
  const h = parseHandoffHash(`#handoff=${encodeURIComponent(JSON.stringify(withTricky))}`);
  assert.equal(h?.question, tricky);
  assert.equal(h?.messages[0].text, tricky);
});
