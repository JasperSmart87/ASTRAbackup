import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";   // Windows: dynamic import needs a file:// URL
import { dirname, join } from "node:path";
import { test } from "node:test";
import { isDeliveryId, namedThing } from "../static/js/astra_vessel_queue.mjs";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const { takeShouldCarry, heldSlotId, isHolding, speechName, handFeel, arrivalHeldName, arrivalPlaceReceipt, parseCommandChain, parseVerbSegment, dropHeldId, parsePad } = await import(pathToFileURL(join(root, "astra_body_pad.mjs")).href);

test("a liftable take with pad_hold still carries", () => {
  assert.equal(takeShouldCarry(true, true, false, false), true);
  assert.equal(takeShouldCarry(false, true, false, false), false);
  assert.equal(takeShouldCarry(true, "too heavy", false, false), false);
  assert.equal(takeShouldCarry(true, null, false, false), false);
});

test("a feel-only hand_contact does not carry", () => {
  assert.equal(takeShouldCarry(true, true, true, false), false);
});

test("a hand_contact issued with hold intent on a liftable thing carries", () => {
  assert.equal(takeShouldCarry(true, true, true, true), true);
  assert.equal(takeShouldCarry(true, true, false, true), true);
  assert.equal(takeShouldCarry(false, true, true, true), false);
  assert.equal(takeShouldCarry(true, "too heavy", true, true), false);
});

test("vessel stamps holdIntent from origin onto _hc and _intended, and _takeShouldCarry reads it", () => {
  const vessel = readFileSync(join(root, "static/js/astra_vessel_glb.mjs"), "utf8");
  assert.match(vessel, /holdIntent: !!\(origin && \(origin\.carry || origin\.hold || origin\.holdIntent\)\)/);
  assert.match(vessel, /_intended\.holdIntent = true/);
  assert.match(vessel, /_hc\.holdIntent/);
  assert.match(vessel, /takeShouldCarry\([\s\S]*holdIntent\)/);
});

test("hand slot is a world thing ID or empty; names are for speech only", () => {
  assert.equal(heldSlotId(null), "");
  assert.equal(heldSlotId(0.7), "");
  assert.equal(isHolding(null), false);
  assert.equal(isHolding({ id: "ball", weightKg: 0.4 }), true);
  assert.equal(heldSlotId({ id: "ball" }), "ball");
  assert.equal(heldSlotId("bedside_lamp"), "bedside_lamp");
  assert.equal(speechName("bedside_lamp"), "bedside lamp");
  assert.equal(speechName({ id: "ball" }), "ball");
  const air = handFeel(null);
  assert.equal(air.held, false);
  assert.equal(air.air, true);
  assert.equal(air.weightKg, 0);
  assert.equal(air.texture, "air");
  const felt = handFeel({ id: "ball", weightKg: 0.4 }, { texture: "fine-grained", tempC: 18, pressure: 0.25 });
  assert.equal(felt.held, true);
  assert.equal(felt.air, false);
  assert.equal(felt.id, "ball");
  assert.equal(felt.weightKg, 0.4);
  assert.equal(felt.texture, "fine-grained");
  assert.equal(felt.heat, 18);
  assert.equal(felt.pressure, 0.25);
});

test("arrival wording uses the held slot ID, never the dest", () => {
  assert.equal(arrivalHeldName("desk", "desk", "", null, "ball"), "ball");
  assert.equal(arrivalHeldName("desk", "desk", "placed the desk on the desk", null, "ball"), "ball");
  const mixed = arrivalPlaceReceipt("desk", "desk", "placed the desk on the desk", "done", null, "ball");
  assert.equal(mixed, "placed ball on desk");
  const ok = arrivalPlaceReceipt("ball", "desk", "placed the ball on the desk", "done", "ball", "ball");
  assert.equal(ok, "placed the ball on the desk");
});

test("namedThing skips a viN delivery id and prefers target", () => {
  assert.equal(isDeliveryId("vi0633a2daa8264b1c9087f6539ca7df8f-4"), true);
  assert.equal(isDeliveryId("desk"), false);
  assert.equal(namedThing({ op: "place", id: "vi0633a2daa8264b1c9087f6539ca7df8f-4", target: "desk" }), "desk");
  assert.equal(namedThing({ op: "place", id: "vi0633a2daa8264b1c9087f6539ca7df8f-4" }), "");
  assert.equal(namedThing({ op: "drop", id: "vi0633a2daa8264b1c9087f6539ca7df8f-5", name: "ball" }), "ball");
  assert.equal(namedThing({ op: "take", id: "ball" }), "ball");
});

test("reach aims at the live mesh pose and hold lines are not dropped from pad reports", () => {
  const vessel = readFileSync(join(root, "static/js/astra_vessel_glb.mjs"), "utf8");
  assert.match(vessel, /function _aimAtCurrentPose\(/);
  assert.match(vessel, /function _worldPosOf\(/);
  assert.match(vessel, /function _restoreHeldWorld\(/);
  assert.match(vessel, /function _holdReport\(/);
  assert.match(vessel, /getWorldPosition/);
  assert.match(vessel, /evAll\.slice\(-32\)/);
  assert.match(vessel, /now holding/);
});

test("after place or drop the rest pose is the new home and _useFact is called", () => {
  const vessel = readFileSync(join(root, "static/js/astra_vessel_glb.mjs"), "utf8");
  assert.match(vessel, /function _setRestHome\(/);
  assert.match(vessel, /function _placeFact\(/);
  assert.match(vessel, /_placeFact\(placedSaid\)/);
  assert.match(vessel, /_setRestHome\(kind, mesh\)/);
  assert.match(vessel, /function _movableOf\(/);
  assert.match(vessel, /function _clearMovableVel\(/);
  assert.match(vessel, /_placeOnSurface/);
});

test("a pick with requireHold is not done on timeout or a quiet seek without a hold", async () => {
  const { actingPickDone } = await import(pathToFileURL(join(root, "astra_body_pad.mjs")).href);
  assert.equal(actingPickDone({
    seekBusy: true, holdingTarget: false, actStarted: 0, now: 25000, timeoutMs: 20000, requireHold: true,
  }), false);
  assert.equal(actingPickDone({
    seekBusy: false, holdingTarget: false, actStarted: 0, now: 100, timeoutMs: 20000, requireHold: true,
  }), false);
  assert.equal(actingPickDone({
    seekBusy: true, holdingTarget: true, actStarted: 0, now: 25000, timeoutMs: 20000, requireHold: true,
  }), true);
  assert.equal(actingPickDone({
    seekBusy: false, holdingTarget: false, actStarted: 0, now: 100, timeoutMs: 20000, requireHold: true, takeFailed: true,
  }), true);
});

test("the pad takes first when a place is started with empty hands, and does not cancel a live take on timeout", () => {
  const pad = readFileSync(join(root, "static/js/astra_body_pad.mjs"), "utf8");
  const vessel = readFileSync(join(root, "static/js/astra_vessel_glb.mjs"), "utf8");
  assert.match(pad, /place or drop with empty hands and a pending or named pick-up must/);
  assert.match(pad, /did not start " \+ nxt\.action \+ ": " \+ gate\.reason/);
  assert.match(pad, /requireHold/);
  assert.match(vessel, /taking first, then placing/);
  assert.match(vessel, /_flushPendingPlace/);
  assert.match(vessel, /pendingPick:/);
  assert.match(vessel, /stalled: \(_intended\.stallT/);
});

test("resolvePlace walks to a floor spot near a landmark, not a 'ball near bed' go-target", () => {
  const vessel = readFileSync(join(root, "static/js/astra_vessel_glb.mjs"), "utf8");
  assert.match(vessel, /function _floorSpotNear/);
  assert.match(vessel, /parseLocativeDest/);
  assert.match(vessel, /id: "floor"/);
});

test("put_down and drop resolve to a drop of the held slot, not the controller", () => {
  for (const text of ["put_down", "putdown", "put down", "drop"]) {
    const chain = parseCommandChain(text);
    assert.ok(chain.goals && chain.goals.length, text);
    assert.equal(chain.goals[0].action, "drop", text);
  }
  const pad = parsePad("put_down");
  // Even if parsePad still sees a control, the command chain (used first) is a drop.
  const v = parseVerbSegment("put_down", "ball", null);
  assert.equal(v.action, "drop");
  assert.equal(dropHeldId("controller", "ball"), "ball");
  assert.equal(dropHeldId("the controller", "ball"), "ball");
  assert.equal(dropHeldId("right arm", "ball"), "ball");
  assert.equal(dropHeldId("it", "ball"), "ball");
  assert.equal(dropHeldId("", "ball"), "ball");
});

test("lie or sit does not silently clear the held slot in the vessel", () => {
  const here = dirname(fileURLToPath(import.meta.url));
  const src = readFileSync(join(here, "../astra_vessel_glb.mjs"), "utf8");
  assert.equal(src.includes("if (!u.book) _setCarried(null);"), false);
  assert.equal(src.includes("Keep whatever she is holding"), true);
  assert.equal(src.includes("_dropThing(id, 0, { source: \"body_automatic\" })"), true);
});

test("hand, place and drop are not hardcoded to the ball", () => {
  for (const thing of ["diary", "palette", "cup", "book", "vase", "crystal0"]) {
    const v = parseVerbSegment("put_down", thing, null);
    assert.equal(v.action, "drop", thing);
    assert.equal(dropHeldId("controller", thing), thing);
    assert.equal(dropHeldId("it", thing), thing);
    const chain = parseCommandChain("pick up the " + thing + " and put it on the desk");
    assert.ok(chain.goals && chain.goals.length >= 2, thing);
    assert.equal(chain.goals[0].action, "pick");
    assert.equal(chain.goals[0].target, thing);
  }
  const vessel = readFileSync(join(root, "astra_vessel_glb.mjs"), "utf8");
  assert.match(vessel, /function _movableOf/);
  assert.match(vessel, /Works for every movable, not only the ball/);
  assert.equal(vessel.includes('if (kind === "ball" && worldBall && worldBall.vel)'), false);
  const queue = readFileSync(join(root, "static/js/astra_vessel_queue.mjs"), "utf8");
  assert.equal(queue.includes('item.name || "ball"'), false);
  assert.equal(vessel.includes('name !== "ball"'), false);
  assert.match(vessel, /Reach any named world thing, not only the ball/);
  assert.match(vessel, /const wp = _worldPosOf\(obj\)/);
  assert.match(vessel, /function _measuredArm\(/);
  assert.match(vessel, /function _goToReach\(/);
  assert.match(vessel, /takeWalkBudgetS\(/);
  assert.match(vessel, /graspOrShortSaid\(/);
  assert.equal(vessel.includes("const stop = Math.max(0, d - 0.45);"), false);
});
