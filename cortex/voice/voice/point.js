// %USERPROFILE%\AISuite\jarvis2\voice\point.js -- served at /voice/point.js. Point at a HUD panel, say "that one".
// Shows what voice heard, and a thumbs-up answers voice's YES question. Camera data never leaves the page:
// only the panel name you aim at is sent to JARVIS.

// tip = {x,y} in screen px. rects = [{id,left,top,right,bottom}]. Returns the id the finger is on (nearest centre wins).
export function hitTest(tip, rects, pad = 24) {
  if (!tip) return null;
  let best = null, bd = Infinity;
  for (const r of rects) {
    if (tip.x < r.left - pad || tip.x > r.right + pad || tip.y < r.top - pad || tip.y > r.bottom + pad) continue;
    const d = Math.hypot(tip.x - (r.left + r.right) / 2, tip.y - (r.top + r.bottom) / 2);
    if (d < bd) { bd = d; best = r.id; }
  }
  return best;
}

// Holds aim for `dwell` ms before it counts (no flicker), then re-sends every `keep` ms while you stay on it.
export class Aimer {
  constructor(dwell = 250, keep = 1500) { this.dwell = dwell; this.keep = keep; this.cand = null; this.since = 0; this.aimed = null; this.sent = 0; }
  update(id, now) {
    if (id !== this.cand) { this.cand = id; this.since = now; }
    if (id && now - this.since >= this.dwell) {
      const changed = id !== this.aimed;
      if (changed || now - this.sent >= this.keep) { this.aimed = id; this.sent = now; return { aimed: id, send: true }; }
    }
    return { aimed: this.aimed, send: false };
  }
}

export function smooth(prev, p, a = 0.45) {
  return prev && p ? { x: prev.x + (p.x - prev.x) * a, y: prev.y + (p.y - prev.y) * a } : p;
}

const ESC = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

function boot() {
  const $ = (id) => document.getElementById(id), base = new URL("../voice/", location.href);
  const post = (p, b) => fetch(new URL(p, base), { method: "POST", headers: { "Content-Type": "application/json", "X-Jarvis": "1" }, body: JSON.stringify(b) }).then((r) => r.json()).catch(() => ({}));
  const aimer = new Aimer(), reticle = document.createElement("div");
  reticle.id = "reticle"; document.body.appendChild(reticle);
  let tip = null, voice = { online: false }, aimedId = null;

  fetch(new URL("panels", base)).then((r) => r.json()).then(({ panels }) => {
    $("panels").innerHTML = panels.filter((p) => p.kind === "cmd")
      .map((p) => `<div class="pnl" data-id="${ESC(p.id)}"><small>${ESC(p.id)}</small>${ESC(p.label)}</div>`).join("");
  }).catch(() => { $("panels").textContent = "voice add-on not loaded"; });

  const rects = () => [...document.querySelectorAll(".pnl"), $("log")].filter(Boolean).map((el) => {
    const r = el.getBoundingClientRect(); return { id: el.dataset.id || "log", left: r.left, top: r.top, right: r.right, bottom: r.bottom };
  });
  function show(id) {
    aimedId = id;
    document.querySelectorAll(".pnl, #log").forEach((el) => el.classList.toggle("aim", (el.dataset.id || "log") === id));
  }

  addEventListener("jarvis:hands", (e) => {
    const d = e.detail, now = performance.now();
    if (d.gestures[0] === "point" && d.tip) {
      tip = smooth(tip, d.tip);
      reticle.style.display = "block"; reticle.style.transform = `translate(${tip.x - 14}px, ${tip.y - 14}px)`;
      const st = aimer.update(hitTest(tip, rects()), now);
      if (st.send) { show(st.aimed); post("target", { id: st.aimed }); }
    } else { tip = null; reticle.style.display = "none"; aimer.update(null, now); }
    // thumbs-up / open palm answer VOICE's question (only when the HUD isn't asking its own)
    if (d.fired && !d.hudPending && voice.pending && (d.fired === "thumbs_up" || d.fired === "open")) {
      post("confirm", { yes: d.fired === "thumbs_up" });
    }
  });

  async function poll() {
    try { voice = await (await fetch(new URL("state", base))).json(); } catch { voice = { online: false }; }
    if (aimedId && performance.now() - aimer.sent > 5000) show(null); // same 5 s window voice uses
    const box = $("voice");
    if (!voice.online) { box.innerHTML = `<div class="off">VOICE OFF · run voice_server.py</div>`; }
    else {
      box.innerHTML = `<div>VOICE // ${ESC(voice.state).toUpperCase()}${aimedId ? ` · aim: ${ESC(aimedId)}` : ""}</div>` +
        (voice.heard ? `<div>heard: “${ESC(voice.heard)}”</div>` : "") +
        (voice.reply ? `<div class="rep">${ESC(String(voice.reply).slice(0, 240))}</div>` : "") +
        (voice.pending ? `<div class="q">${ESC(voice.pending.question)}<br><button data-y="1">YES</button> <button data-y="0">NO</button> · or thumbs-up</div>` : "");
      box.querySelectorAll("button").forEach((b) => (b.onclick = () => post("confirm", { yes: b.dataset.y === "1" })));
    }
    setTimeout(poll, voice.pending ? 500 : 1000);
  }
  poll();
}

if (typeof document !== "undefined" && document.getElementById("panels")) boot();
