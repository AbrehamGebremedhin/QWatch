import assert from "node:assert/strict";
import test from "node:test";
import { areaSet, encodeAreas } from "./areas.ts";

const ALL = ["authentication", "checkout", "catalogue"];

test("an empty enabled_areas means every area, not none", () => {
  assert.deepEqual([...areaSet("", ALL)].sort(), [...ALL].sort());
  assert.deepEqual([...areaSet("checkout", ALL)], ["checkout"]);
  assert.deepEqual([...areaSet("checkout,,", ALL)], ["checkout"]);
});

test("encodeAreas collapses a full selection back to the engine's 'all'", () => {
  assert.equal(encodeAreas(new Set(ALL), ALL), "");
  assert.equal(encodeAreas(new Set(["checkout", "authentication"]), ALL),
    "authentication,checkout");   // plan order, not click order
  assert.equal(encodeAreas(new Set(["gone", "checkout"]), ALL), "checkout");
});

test("an empty selection is refused, never encoded as '' (which means ALL)", () => {
  assert.equal(encodeAreas(new Set(), ALL), null);
  assert.equal(encodeAreas(new Set(["not-an-area"]), ALL), null);
});

test("round trip: what we store is what the switches read back", () => {
  for (const chosen of [["checkout"], ["authentication", "catalogue"], ALL]) {
    const stored = encodeAreas(new Set(chosen), ALL);
    assert.notEqual(stored, null);
    assert.deepEqual([...areaSet(stored!, ALL)].sort(), [...chosen].sort());
  }
});
