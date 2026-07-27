import assert from "node:assert/strict";
import test from "node:test";
import { safeNext } from "./safe-next.ts";
import { duration, shortSha, timeAgo } from "./format.ts";

test("safeNext keeps relative paths and rejects redirects off-origin", () => {
  assert.equal(safeNext("/app/runs/abc"), "/app/runs/abc");
  assert.equal(safeNext("/app?tab=runs"), "/app?tab=runs");
  assert.equal(safeNext(undefined), undefined);
  assert.equal(safeNext(""), undefined);
  assert.equal(safeNext("https://evil.example"), undefined);
  assert.equal(safeNext("//evil.example/app"), undefined);
  assert.equal(safeNext("/\\evil.example"), undefined);
  assert.equal(safeNext("javascript:alert(1)"), undefined);
  assert.equal(safeNext("/app\n"), "/app");
  assert.equal(safeNext("/ap\x00p"), undefined);
});

test("duration reads as an instrument, not as seconds", () => {
  assert.equal(duration(null), "—");
  assert.equal(duration(0), "0s");
  assert.equal(duration(59.4), "59s");
  assert.equal(duration(131), "2m11s");
  assert.equal(duration(3600), "1h00m");
  assert.equal(duration(3725), "1h02m");
});

test("shortSha truncates to the 7 chars the type test was sized for", () => {
  assert.equal(shortSha("c0ffee1234567890"), "c0ffee1");
  assert.equal(shortSha(null), "—");
});

test("timeAgo picks a unit instead of printing 4021 seconds", () => {
  const now = Date.now() / 1000;
  assert.equal(timeAgo(now - 5), "5 seconds ago");
  assert.equal(timeAgo(now - 4021), "1 hour ago");
  assert.equal(timeAgo(now - 86400 * 3), "3 days ago");
  assert.equal(timeAgo(null), "—");
});
