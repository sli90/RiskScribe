import { test } from "node:test";
import assert from "node:assert/strict";

class FakeStorage {
  private map = new Map<string, string>();
  getItem(key: string) {
    return this.map.has(key) ? this.map.get(key)! : null;
  }
  setItem(key: string, value: string) {
    this.map.set(key, value);
  }
  removeItem(key: string) {
    this.map.delete(key);
  }
}

(globalThis as unknown as { localStorage: FakeStorage }).localStorage = new FakeStorage();

const { recordHistory, refreshPendingRenders, unseenRenderedCount, markHistorySeen, SEEN_KEY, loadHistory } =
  await import("./history.ts");

function reset() {
  (globalThis as unknown as { localStorage: FakeStorage }).localStorage = new FakeStorage();
}

test("refreshPendingRenders flips rendering -> rendered when the file exists", async () => {
  reset();
  recordHistory("req a", { status: "rendering", renderUrl: "/x/a.svg" });
  const changed = await refreshPendingRenders(async () => ({ ok: true }) as Response);
  assert.equal(changed, true);
  assert.equal(loadHistory()[0].status, "rendered");
});

test("refreshPendingRenders leaves a fresh rendering entry alone when the file is missing", async () => {
  reset();
  recordHistory("req b", { status: "rendering", renderUrl: "/x/b.svg" });
  const changed = await refreshPendingRenders(async () => ({ ok: false }) as Response);
  assert.equal(changed, false);
  assert.equal(loadHistory()[0].status, "rendering");
});

test("refreshPendingRenders marks render_failed after 20 minutes of no file", async () => {
  reset();
  recordHistory("req c", { status: "rendering", renderUrl: "/x/c.svg" });
  const list = loadHistory();
  list[0].ts = Date.now() - 21 * 60_000;
  localStorage.setItem("clearvis-history", JSON.stringify(list));
  const changed = await refreshPendingRenders(async () => {
    throw new Error("network down");
  });
  assert.equal(changed, true);
  assert.equal(loadHistory()[0].status, "render_failed");
});

test("refreshPendingRenders returns false when nothing is pending", async () => {
  reset();
  recordHistory("req d", { status: "rendered", renderUrl: "/x/d.svg" });
  const changed = await refreshPendingRenders(async () => ({ ok: true }) as Response);
  assert.equal(changed, false);
});

test("recordHistory keeps decoratedUrl across a later patch that omits it", () => {
  reset();
  recordHistory("req f", { status: "rendered", renderUrl: "/x/f.svg", decoratedUrl: "/x/f.png" });
  recordHistory("req f", { status: "rendered", renderUrl: "/x/f.svg" });
  assert.equal(loadHistory()[0].decoratedUrl, "/x/f.png");
});

test("unseenRenderedCount counts only rendered entries newer than the seen mark; markHistorySeen zeroes it", () => {
  reset();
  localStorage.setItem(SEEN_KEY, String(Date.now() - 1000));
  recordHistory("req e", { status: "rendered" });
  assert.equal(unseenRenderedCount(), 1);
  markHistorySeen();
  assert.equal(unseenRenderedCount(), 0);
});
