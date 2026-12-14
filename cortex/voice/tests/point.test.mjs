// %USERPROFILE%\AISuite\jarvis2\tests\point.test.mjs  -- node --test tests\point.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { hitTest, Aimer, smooth } from "../voice/point.js";

const R = [
  { id: "fist", left: 1000, top: 60, right: 1220, bottom: 110 },
  { id: "pinky", left: 1000, top: 120, right: 1220, bottom: 170 },
  { id: "log", left: 16, top: 600, right: 1264, bottom: 780 },
];

test("finger on a panel picks it", () => {
  assert.equal(hitTest({ x: 1100, y: 140 }, R), "pinky");
  assert.equal(hitTest({ x: 400, y: 700 }, R), "log");
});
test("near the edge still counts, nearest centre wins between two", () => {
  assert.equal(hitTest({ x: 990, y: 80 }, R), "fist"); // 10 px outside, inside the 24 px pad
  assert.equal(hitTest({ x: 1100, y: 114 }, R), "fist"); // the gap between fist and pinky, closer to fist
  assert.equal(hitTest({ x: 1100, y: 117 }, R), "pinky");
});
test("empty space and no hand pick nothing", () => {
  assert.equal(hitTest({ x: 500, y: 300 }, R), null);
  assert.equal(hitTest(null, R), null);
});
test("aim must hold 250 ms, then re-sends every 1.5 s, and stays after the hand drops", () => {
  const a = new Aimer(250, 1500);
  assert.deepEqual(a.update("fist", 0), { aimed: null, send: false });
  assert.deepEqual(a.update("pinky", 100), { aimed: null, send: false }); // jitter resets the hold
  assert.deepEqual(a.update("pinky", 300), { aimed: null, send: false });
  assert.deepEqual(a.update("pinky", 360), { aimed: "pinky", send: true });
  assert.deepEqual(a.update("pinky", 900), { aimed: "pinky", send: false });
  assert.deepEqual(a.update("pinky", 1900), { aimed: "pinky", send: true }); // keep-alive
  assert.deepEqual(a.update(null, 2000), { aimed: "pinky", send: false });
  a.update("fist", 2100);
  assert.deepEqual(a.update("fist", 2400), { aimed: "fist", send: true });
});
test("smoothing moves part way", () => {
  assert.deepEqual(smooth({ x: 0, y: 0 }, { x: 100, y: 10 }, 0.5), { x: 50, y: 5 });
  assert.deepEqual(smooth(null, { x: 3, y: 4 }), { x: 3, y: 4 });
});
