// node --test jarvis/tests
import test from "node:test";
import assert from "node:assert/strict";
import { classify, FrameGate, handCount, Holder, Pacer, pinchInfo } from "../gestures.js";
import { makeHand, H } from "./fake_hands.mjs";

test("classifies static poses", () => {
  assert.equal(classify(makeHand(H("11111"))), "open");
  assert.equal(classify(makeHand(H("00000"))), "fist");
  assert.equal(classify(makeHand(H("10000"))), "thumbs_up");
  assert.equal(classify(makeHand(H("01000"))), "point");
  assert.equal(classify(makeHand(H("01100"))), "victory");
  assert.equal(classify(makeHand(H("01110"))), "three");
  assert.equal(classify(makeHand(H("01001"))), "rock");
  assert.equal(classify(makeHand(H("01111"))), "four");
});

test("pinch detected, fist is not a pinch", () => {
  assert.equal(classify(makeHand(H("00111"), { pinch: true })), "pinch");
  assert.equal(pinchInfo(makeHand(H("00000"))).pinching, false);
});

test("scale and position invariant", () => {
  for (const s of [0.08, 0.2, 0.4]) for (const ox of [0.2, 0.8]) {
    assert.equal(classify(makeHand(H("01100"), { s, ox })), "victory");
  }
});

test("holder fires once after hold, honors cooldown", () => {
  const h = new Holder(1000, 3000);
  assert.equal(h.update("fist", 0).fire, null);
  assert.equal(h.update("fist", 500).fire, null);
  assert.equal(h.update("fist", 1000).fire, "fist");
  assert.equal(h.update("fist", 1500).fire, null);
  h.update("victory", 1600);
  assert.equal(h.update("victory", 2700).fire, null); // cooldown
  assert.equal(h.update("victory", 4100).fire, "victory");
  h.update("pinch", 5000);
  assert.equal(h.update("pinch", 9000).fire, null);
  assert.equal(classify([]), "none");
});

test("holder ignores a short flicker: no restart, no second fire", () => {
  const h = new Holder(1000, 1500, 250);
  assert.equal(h.update("open", 0).fire, null);
  assert.equal(h.update("open", 1000).fire, "open");
  // a held palm misreads as unknown/four for a frame or two about once a second
  for (let t = 1023; t < 8000; t += 33) {
    const g = t % 1200 < 33 ? "unknown" : t % 1200 < 66 ? "four" : "open";
    assert.equal(h.update(g, t).fire, null, `refired at ${t}`);
  }
});

test("holder still switches to a real new gesture after the grace", () => {
  const h = new Holder(1000, 1500, 250);
  h.update("open", 0); h.update("open", 1000);
  let fired = null;
  for (let t = 3000; t <= 4300 && !fired; t += 33) fired = h.update("fist", t).fire;
  assert.equal(fired, "fist");
});

test("pacer spaces detection by recent cost, clamped", () => {
  const p = new Pacer(33, 250);
  assert.equal(p.ready(0), true);
  p.done(0, 80); // CPU model: 80 ms per frame
  assert.equal(p.gap, 120);
  assert.equal(p.ready(100), false);
  assert.equal(p.ready(120), true);
  for (let i = 0; i < 20; i++) p.done(0, 10); // fast GPU
  assert.equal(p.gap, 33);
  for (let i = 0; i < 40; i++) p.done(0, 900); // stall
  assert.equal(p.gap, 250);
  assert.ok(p.fps >= 1);
});

test("FrameGate keeps one frame in flight and drops a stalled one", () => {
  const g = new FrameGate(2000);
  assert.equal(g.take(0), true);
  assert.equal(g.take(100), false, "second frame waits");
  g.release();
  assert.equal(g.take(150), true);
  assert.equal(g.take(2100), false, "still under the stall limit");
  assert.equal(g.take(2150), true, "stalled frame dropped");
  assert.equal(g.stalls, 1);
});

test("handCount defaults to one hand, ?hands=2 opts into two", () => {
  assert.equal(handCount(""), 1);
  assert.equal(handCount("?test=1"), 1);
  assert.equal(handCount("?hands=2"), 2);
  assert.equal(handCount("?test=1&hands=2"), 2);
  assert.equal(handCount("?hands=22"), 1);
});
