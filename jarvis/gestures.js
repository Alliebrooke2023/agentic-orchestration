// jarvis/gestures.js -- pure hand-gesture math. 21 MediaPipe landmarks {x,y,z}.
export const FINGERS = { thumb: [1, 2, 3, 4], index: [5, 6, 7, 8], middle: [9, 10, 11, 12], ring: [13, 14, 15, 16], pinky: [17, 18, 19, 20] };

export function dist(a, b) {
  return Math.hypot(a.x - b.x, a.y - b.y, (a.z || 0) - (b.z || 0));
}

// palm size: wrist -> middle-finger knuckle. Makes everything distance-independent.
export function handScale(lm) {
  return dist(lm[0], lm[9]) || 1e-6;
}

export function extended(lm) {
  const w = lm[0], s = handScale(lm), out = {};
  for (const [name, [, pip, , tip]] of Object.entries(FINGERS)) {
    if (name === "thumb") continue;
    out[name] = dist(w, lm[tip]) > dist(w, lm[pip]) * 1.15;
  }
  out.thumb = dist(lm[4], lm[9]) > s * 0.55 && dist(lm[4], lm[17]) > dist(lm[2], lm[17]) * 1.05;
  return out;
}

export function pinchInfo(lm) {
  const s = handScale(lm);
  const d = dist(lm[4], lm[8]) / s;
  // a fist also brings thumb near index: in a pinch the index tip stays out past its middle joint
  const indexOut = dist(lm[0], lm[8]) > s * 0.75 && dist(lm[0], lm[8]) > dist(lm[0], lm[6]) * 0.8;
  return {
    pinching: d < 0.28 && indexOut,
    strength: Math.max(0, Math.min(1, 1 - d / 0.6)),
    point: { x: (lm[4].x + lm[8].x) / 2, y: (lm[4].y + lm[8].y) / 2, z: ((lm[4].z || 0) + (lm[8].z || 0)) / 2 },
  };
}

export function classify(lm) {
  if (!lm || lm.length < 21) return "none";
  if (pinchInfo(lm).pinching) return "pinch";
  const e = extended(lm);
  const key = [e.index, e.middle, e.ring, e.pinky].map(Number).join("");
  if (key === "1111") return e.thumb ? "open" : "four";
  if (key === "0000") return e.thumb ? "thumbs_up" : "fist";
  return { "1000": "point", "1100": "victory", "1110": "three", "1001": "rock", "0001": "pinky" }[key] || "unknown";
}

// fires once when the same gesture is held `holdMs`; then waits `cooldownMs`.
// A different reading must last `graceMs` before it replaces the held gesture, so a one-frame
// flicker (open -> unknown -> open) neither restarts the hold nor fires the gesture again.
const NEUTRAL = ["none", "unknown", "pinch"];
export class Holder {
  constructor(holdMs = 1000, cooldownMs = 3000, graceMs = 250) {
    Object.assign(this, { holdMs, cooldownMs, graceMs, cur: "none", since: 0, last: -1e9, fired: false, cand: null, candSince: 0 });
  }
  update(g, now) {
    if (g === this.cur) this.cand = null;
    else {
      if (this.cand !== g) { this.cand = g; this.candSince = now; }
      if (NEUTRAL.includes(this.cur) || now - this.candSince >= this.graceMs) {
        this.cur = g; this.since = this.candSince; this.fired = false; this.cand = null;
      }
    }
    const held = now - this.since, progress = Math.min(1, held / this.holdMs);
    if (!this.fired && held >= this.holdMs && now - this.last >= this.cooldownMs && !NEUTRAL.includes(this.cur)) {
      this.fired = true; this.last = now;
      return { fire: this.cur, progress };
    }
    return { fire: null, progress: this.fired ? 1 : progress };
  }
}

// paces hand detection so a slow CPU model can't starve drawing and the video.
// Waits about 1.5x the recent detection time between runs, within [minMs, maxMs].
export class Pacer {
  constructor(minMs = 33, maxMs = 250) {
    Object.assign(this, { minMs, maxMs, avg: 0, n: 0, last: -1e9 });
  }
  get gap() {
    return Math.min(this.maxMs, Math.max(this.minMs, this.avg * 1.5));
  }
  ready(now) {
    return now - this.last >= this.gap;
  }
  done(start, end) {
    const cost = Math.max(0, end - start);
    this.avg = this.n ? this.avg * 0.8 + cost * 0.2 : cost;
    this.n += 1; this.last = start;
  }
  get fps() {
    return Math.round(1000 / Math.max(this.gap, this.avg));
  }
}
// One frame in flight to the tracking worker. A frame that never comes back (worker hung) is
// dropped after stallMs so tracking can't freeze silently; `stalls` counts those for the log.
export class FrameGate {
  constructor(stallMs = 2000) {
    Object.assign(this, { stallMs, busy: false, sentAt: 0, stalls: 0 });
  }
  take(now) {
    if (this.busy && now - this.sentAt >= this.stallMs) { this.busy = false; this.stalls += 1; }
    if (this.busy) return false;
    this.busy = true; this.sentAt = now; return true;
  }
  release() {
    this.busy = false;
  }
}
// ?hands=2 turns on two-hand zoom; one hand is the default because it is about half the work on CPU.
export function handCount(search) {
  return /(?:^|[?&])hands=2(?:&|$)/.test(search || "") ? 2 : 1;
}
