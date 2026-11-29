// %USERPROFILE%\AISuite\jarvis2\dev\dom_point.mjs -- dev only: runs the real /hud/ page + /voice/point.js in jsdom
// against a live JARVIS. Fakes what hand.js would emit (finger tip + gestures). Needs: npm i jsdom
import { createRequire } from "node:module";
const { JSDOM } = createRequire(process.cwd() + "/")("jsdom"); // jsdom from the folder you run it in
const base = process.argv[2], wait = (ms) => new Promise((r) => setTimeout(r, ms));
const html = await (await fetch(base + "/hud/")).text();
const dom = new JSDOM(html.replace(/<script[^>]*><\/script>/g, ""), { url: base + "/hud/", pretendToBeVisual: true });
const w = dom.window;
Object.assign(globalThis, { document: w.document, location: w.location, addEventListener: w.addEventListener.bind(w), CustomEvent: w.CustomEvent });
const boxes = { fist: [1000, 60], victory: [1000, 120], three: [1000, 180], rock: [1000, 240], pinky: [1000, 300] };
w.HTMLElement.prototype.getBoundingClientRect = function () {
  const [l, t] = this.id === "log" ? [16, 600] : boxes[this.dataset.id] || [-999, -999];
  const [ww, hh] = this.id === "log" ? [1240, 160] : [220, 50];
  return { left: l, top: t, right: l + ww, bottom: t + hh, width: ww, height: hh };
};
const src = await (await fetch(base + "/voice/point.js")).text(); // the exact file JARVIS serves
await import("data:text/javascript;base64," + Buffer.from(src).toString("base64"));
await wait(400);
const out = { tiles: [...w.document.querySelectorAll(".pnl")].map((e) => e.dataset.id) };
const hands = (g, tip, fired = null) => w.dispatchEvent(new w.CustomEvent("jarvis:hands", { detail: { gestures: [g], tip, fired, hudPending: false } }));
for (let i = 0; i < 12; i++) { hands("point", { x: 1110, y: 325 }); await wait(40); } // aim at pinky ~0.5 s
await wait(300);
out.highlighted = [...w.document.querySelectorAll(".aim")].map((e) => e.dataset.id || e.id);
out.target = await (await fetch(base + "/voice/target")).json();
out.reticle = w.document.getElementById("reticle").style.display;
const said = await (await fetch(`http://127.0.0.1:${process.argv[3]}/text`, { method: "POST", headers: { "X-Jarvis": "1", "Content-Type": "application/json" }, body: JSON.stringify({ text: "Jarvis, kill that" }) })).json();
out.asked = said.asked;
await wait(1300); // HUD polls voice state
out.voiceBox = w.document.getElementById("voice").textContent;
hands("thumbs_up", null, "thumbs_up"); // what hand.js emits when a thumbs-up hold completes
await wait(800);
out.after = await (await fetch(base + "/voice/state")).json();
console.log(JSON.stringify(out));
process.exit(0);
