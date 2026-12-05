import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";   // Windows: dynamic import needs a file:// URL
import { dirname, join } from "node:path";
import { test } from "node:test";
import { createRequire } from "node:module";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const { takeShouldCarry, grabHoldDecision } = await import(pathToFileURL(join(root, "astra_body_pad.mjs")).href);

test("a liftable take with pad_hold carries, a hand_contact does not", () => {
  assert.equal(takeShouldCarry(true, true, false), true);
  assert.equal(takeShouldCarry(true, true, true), false);
  assert.equal(takeShouldCarry(false, true, false), false);
  assert.equal(takeShouldCarry(true, "too heavy", false), false);
  assert.equal(takeShouldCarry(true, null, false), false);
});

test("grabHoldDecision for a liftable thing is still carry when pad_hold is on", () => {
  assert.equal(grabHoldDecision([], true, true).path, "carry");
});

test("every take-start path marks carry when takeShouldCarry is true", () => {
  const vessel = readFileSync(join(root, "static/js/astra_vessel_glb.mjs"), "utf8");
  assert.match(vessel, /function _markTakeCarry/);
  assert.match(vessel, /function _takeShouldCarry/);
  // Seek-plan take and the direct seen take both mark carry.
  const marks = vessel.split("if (verb === \"take\") _markTakeCarry(_intended, id);");
  assert.ok(marks.length >= 3, "expected two call sites (applySeekPlan and _doIntent)");
  assert.match(vessel, /import \{[^}]*takeShouldCarry[^}]*\} from "\/static\/js\/astra_body_pad.mjs"/);
});
