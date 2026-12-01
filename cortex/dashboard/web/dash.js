// C:\swarm\dashboard\web\dash.js -- JARVIS dashboard. Reads /api/status from its own server only. No outside calls.
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const TAGS = { live: "LIVE", offline: "OFFLINE", unset: "NOT SET", planned: "PLANNED · MOCK", demo: "DEMO" };
const ago = (t) => { if (!t) return "never"; const s = Math.max(0, Date.now() / 1000 - t);
  return s < 90 ? `${Math.round(s)}s ago` : s < 5400 ? `${Math.round(s / 60)}m ago` : s < 172800 ? `${Math.round(s / 3600)}h ago` : `${Math.round(s / 86400)}d ago`; };
const row = (k, v) => `<div class="row"><span class="k">${esc(k)}</span><span class="v">${v}</span></div>`;
const dot = (ok) => `<span class="dot ${ok === true ? "up" : ok === false ? "down" : ""}"></span>`;
let STATE = null, POLL = 5;

function setPanel(id, src, html) {
  const p = $("p-" + id), tag = p.querySelector(".tag");
  tag.className = "tag " + src; tag.textContent = TAGS[src] || src.toUpperCase();
  if (html !== undefined) p.querySelector(".body").innerHTML = html;
  p.querySelectorAll("[data-pct]").forEach((el) => { el.style.width = el.dataset.pct + "%"; }); // CSP-safe (no inline style)
}

// ---- panels
function voice(v) {
  if (v.src === "offline") return setPanel("voice", "offline", row("voice 8460", '<span class="warn">not running</span>') +
    row("start", "start_voice.cmd in your JARVIS folder") + aria(v.aria));
  let h = `<div class="big">${esc(v.state || "idle")}</div>`;
  if (v.pending) h += row("asking", `<span class="warn">${esc(v.pending)}</span> say yes / thumbs-up`);
  h += row("heard", esc(v.heard || "—")) + row("reply", esc(v.reply || "—"));
  h += row("ears", (v.stt || []).map((e) => `<span class="chip">${esc(e)}</span>`).join("→ "));
  h += row("voice", (v.tts || []).map((e) => `<span class="chip">${esc(e)}</span>`).join("→ "));
  setPanel("voice", v.src, h + aria(v.aria));
}
function aria(a) {
  if (!a || a.src === "unset") return row("Aria ears", '<span class="dim">set Aria Base host in dash.json</span>');
  if (a.src === "offline") return row("Aria ears", `${dot(false)}<span class="warn">down, Cortex base.en takes over</span>`);
  return row("Aria ears", `${dot(true)}whisper on ${esc(a.stt)} · Kokoro ${a.tts ? "ready" : "off"}`);
}
function nodes(n) {
  const h = n.nodes.map((x) => {
    if (x.src === "unset") return row(x.name, `<span class="dim">${esc(x.role)} · set its Tailscale IP in dash.json</span>`);
    const chips = Object.entries(x.ports).map(([k, up]) => `<span class="chip ${up ? "up" : "down"}">${dot(up)}${esc(k)}</span>`).join("");
    return row(x.name, `${dot(x.src === "live" || x.src === "demo")}<span class="dim">${esc(x.role)} · ${esc(x.host)}</span><br>${chips}`);
  }).join("");
  setPanel("nodes", n.src, h);
}
const VRAM_TIP = "fits by VRAM: 4 GB → 3B q4 · 6 GB → 7B q4 short ctx · 8 GB+ → 7-8B q4";
function ollama(o) {
  const h = o.nodes.map((n) => {
    if (n.src === "unset") return row(n.name, '<span class="dim">host not set</span>');
    if (n.src === "offline") return row(n.name, `${dot(false)}<span class="warn">Ollama down</span>`);
    const budget = n.budget_gb == null ? `<span class="dim">${n.name === "Aria Base" ? "set vram_gb in dash.json · " + VRAM_TIP : "fit unknown"}</span>`
      : `${esc(n.budget_kind)} ${n.budget_gb} GB (needs size ×1.3)`;
    const ms = n.models.map((m) => `<div>${m.fits === true ? '<span class="fit">✔</span>' : m.fits === false ? '<span class="nofit">✖</span>' : "·"} ${esc(m.name)} <span class="dim">${m.gb} GB ${esc(m.quant || "")}</span></div>`).join("");
    const ld = n.loaded.length ? n.loaded.map((m) => `${esc(m.name)} ${m.gb} GB${m.vram_gb ? ` (${m.vram_gb} on GPU)` : ""}`).join(", ") : '<span class="dim">none</span>';
    return row(n.name, `${dot(true)}${n.models.length} models · ${budget}${ms}<div class="dim">loaded: ${ld}</div>`);
  }).join("");
  setPanel("ollama", o.src, h || row("Ollama", '<span class="dim">no node has an Ollama port</span>'));
}
function swarm(s) {
  if (s.src === "unset") return setPanel("swarm", "unset", row("swarm", "folder not found. Install next to C:\\swarm or set \"swarm\" in dash.json"));
  const h = s.agents.map((a) => row(a.name, `${a.last_t ? dot(a.last_ok) : dot(null)}${a.runs} runs · last ${ago(a.last_t)}${a.mail ? ` · <span class="warn">${a.mail} mail</span>` : ""}`)).join("");
  const btns = s.commands.map((c) => `<button data-cmd="${esc(c)}">${esc(c)}</button>`).join("");
  setPanel("swarm", s.src, (h || row("agents", '<span class="dim">none in agents\\</span>')) + `<div class="cmds">${btns}</div>`);
}
function printers(p) {
  const h = p.printers.map((x) => {
    if (x.src === "unset") return row(x.name, '<span class="dim">set "url": "http://printer-ip:7125" in dash.json</span>');
    if (x.src === "offline") return row(x.name, `${dot(false)}<span class="warn">Moonraker not answering</span>`);
    const st = String(x.state || "?"), bad = st === "error" || st === "cancelled";
    const t = (a) => `${a[0] == null ? "?" : Math.round(a[0])}/${a[1] == null ? "?" : Math.round(a[1])}°`;
    return row(x.name, `${dot(!bad)}<span class="${bad ? "bad" : ""}">${esc(st)}</span> ${esc(x.file || "")}` +
      (st === "printing" || st === "paused" ? `<div class="bar"><i data-pct="${Math.min(100, x.progress | 0)}"></i></div>${x.progress | 0}% · ${Math.round((x.secs || 0) / 60)} min` : "") +
      `<div class="dim">hotend ${t(x.hotend)} · bed ${t(x.bed)}</div>` + (x.msg ? `<div class="bad">${esc(x.msg)}</div>` : ""));
  }).join("");
  setPanel("print", p.src, h + row("next", '<span class="dim">auto-pause (obico) + "why did it die" (klipper-doctor): planned</span>'));
}
function memory(m) {
  if (m.src === "unset") return setPanel("memory", "unset", row("memory", "no swarm memory found"));
  const bad = m.stars.filter((s) => !s.ok).length;
  setPanel("memory", m.src, row("stars", `${m.stars.length} memories · ${bad} rated bad · ${m.hubs.length} agents`) +
    row("source", `${esc(m.source)} · mem0: planned`) + `<div id="memsel" class="dim">tap a star</div>`);
}
function stubs() {
  setPanel("holocad", "planned", row("say", '<input disabled value="make a 40 mm cable clip, 3 mm thick">') +
    row("pipeline", "build123d script → STL → hand spin → pinch → OrcaSlicer → YES → print") + row("state", '<span class="dim">mock hologram, not wired</span>'));
  setPanel("cams", "planned", row("plan", "Frigate (low fps, 2 cams) + Moondream via Ollama, swipe to change cam") +
    row("state", '<span class="dim">mock tiles, not wired · heaviest, built last</span>'));
}

function render(s) {
  STATE = s;
  for (const [k, f] of [["voice", voice], ["nodes", nodes], ["ollama", ollama], ["swarm", swarm], ["print", printers], ["memory", memory]]) {
    try { f(s[k]); } catch (e) { setPanel(k, "offline", row("error", esc(e.message))); }
  }
  $("clock").textContent = "updated " + new Date(s.t * 1000).toLocaleTimeString();
  $("clock").className = "dim";
}

// ---- YES gate for swarm commands
let pendingCmd = null;
function ask(cmd) { pendingCmd = cmd; $("askq").textContent = `Run "${cmd}"?`; $("ask").classList.add("on"); }
function closeAsk() { pendingCmd = null; $("ask").classList.remove("on"); }
async function runPending() {
  const cmd = pendingCmd; closeAsk(); if (!cmd) return;
  show(`running ${cmd} …`);
  try {
    const r = await fetch("api/run", { method: "POST", headers: { "Content-Type": "application/json", "X-Jarvis": "1" }, body: JSON.stringify({ command: cmd, yes: true }) });
    const j = await r.json(); show(j.output ?? j.error ?? JSON.stringify(j));
  } catch (e) { show("failed: " + e.message); }
}
function show(t) { $("out").hidden = false; $("out").textContent = t + "\n\n(tap to close)"; }
$("out").addEventListener("click", () => { $("out").hidden = true; });
$("yes").addEventListener("click", runPending);
$("no").addEventListener("click", closeAsk);
addEventListener("keydown", (e) => { if (e.key === "Escape") closeAsk(); });
$("grid").addEventListener("click", (e) => { const b = e.target.closest("button[data-cmd]"); if (b) ask(b.dataset.cmd); });

// ---- canvases
const C = "#3df2ff", W = "#ffb547", P = "#b38cff";
function hash(s) { let h = 2166136261; for (const c of String(s)) h = Math.imul(h ^ c.charCodeAt(0), 16777619); return (h >>> 0) / 4294967296; }
let memPts = [];
function drawMemory(t) {
  const cv = $("memc"), g = cv.getContext("2d"), m = STATE && STATE.memory; g.clearRect(0, 0, cv.width, cv.height);
  if (!m || !m.hubs.length) { g.fillStyle = "#5d8790"; g.font = "13px monospace"; g.fillText("no memories yet", 20, 30); return; }
  const cx = cv.width / 2, cy = cv.height / 2, R = Math.min(cx, cy) * 0.62, hub = {};
  m.hubs.forEach((h, i) => { const a = (i / m.hubs.length) * Math.PI * 2 + t * 0.00005; hub[h] = [cx + Math.cos(a) * R * 1.35, cy + Math.sin(a) * R]; });
  memPts = [];
  const now = Date.now() / 1000;
  m.stars.forEach((s, i) => {
    const [hx, hy] = hub[s.agent] || [cx, cy], a = hash(s.task + i) * 6.283 + t * 0.0002 * (0.5 + hash(i)), d = 12 + hash(i + s.task) * 34;
    const x = hx + Math.cos(a) * d, y = hy + Math.sin(a) * d * 0.7, age = Math.min(1, (now - (s.t || now)) / 604800);
    g.globalAlpha = 0.35 + 0.65 * (1 - age); g.strokeStyle = "#0d3940"; g.beginPath(); g.moveTo(hx, hy); g.lineTo(x, y); g.stroke();
    g.fillStyle = s.ok ? C : W; g.beginPath(); g.arc(x, y, s.ok ? 3 : 4, 0, 6.283); g.fill(); memPts.push([x, y, s]);
  });
  g.globalAlpha = 1; g.font = "11px monospace";
  for (const [h, [x, y]] of Object.entries(hub)) { g.fillStyle = C; g.beginPath(); g.arc(x, y, 4, 0, 6.283); g.fill(); g.fillStyle = "#bfefff"; g.fillText(h, x + 6, y - 6); }
}
$("memc").addEventListener("click", (e) => {
  const cv = $("memc"), r = cv.getBoundingClientRect(), x = ((e.clientX - r.left) * cv.width) / r.width, y = ((e.clientY - r.top) * cv.height) / r.height;
  let best = null, bd = 400; for (const p of memPts) { const d = (p[0] - x) ** 2 + (p[1] - y) ** 2; if (d < bd) { bd = d; best = p[2]; } }
  const el = $("memsel"); if (el && best) el.innerHTML = `${esc(best.agent)}: ${esc(best.task)} · ${best.ok ? "good" : '<span class="warn">bad</span>'} · ${ago(best.t)}`;
});
// cable clip: C-shaped ring extruded 3 mm, drawn as a wireframe
const CLIP = (() => { const v = []; for (let i = 0; i <= 24; i++) { const a = 0.6 + (i / 24) * (Math.PI * 2 - 1.2);
  for (const r of [1, 1.35]) for (const z of [-0.3, 0.3]) v.push([Math.cos(a) * r, Math.sin(a) * r, z]); } return v; })();
function drawCad(t) {
  const cv = $("cadc"), g = cv.getContext("2d"), cx = cv.width / 2, cy = cv.height / 2, ry = t * 0.0006, rx = 0.5;
  g.clearRect(0, 0, cv.width, cv.height);
  const pr = ([x, y, z]) => { const x1 = x * Math.cos(ry) + z * Math.sin(ry), z1 = -x * Math.sin(ry) + z * Math.cos(ry);
    const y1 = y * Math.cos(rx) - z1 * Math.sin(rx), z2 = y * Math.sin(rx) + z1 * Math.cos(rx), k = (cv.height * 0.6) / (3.5 + z2); return [cx + x1 * k, cy + y1 * k]; };
  const p = CLIP.map(pr); g.strokeStyle = P; g.globalAlpha = 0.85; g.beginPath();
  for (let i = 0; i < p.length; i++) { const n = i + 4; if (n < p.length) { g.moveTo(...p[i]); g.lineTo(...p[n]); } if (i % 4 < 3 && i % 2 === 0) { g.moveTo(...p[i]); g.lineTo(...p[i + 1]); } if (i % 4 === 0) { g.moveTo(...p[i]); g.lineTo(...p[i + 2]); } }
  g.stroke(); g.globalAlpha = 1; g.fillStyle = P; g.font = "11px monospace"; g.fillText("MOCK · 40 mm cable clip", 10, 18);
}
function drawCams(t) {
  const cv = $("camc"), g = cv.getContext("2d"), w = cv.width / 2, h = cv.height / 2; g.clearRect(0, 0, cv.width, cv.height);
  for (let i = 0; i < 4; i++) { const x = (i % 2) * w, y = Math.floor(i / 2) * h; g.strokeStyle = "#2a4a52"; g.strokeRect(x + 2, y + 2, w - 4, h - 4);
    const sy = y + ((t * 0.03 + i * 23) % h); g.fillStyle = "#3df2ff14"; g.fillRect(x + 2, sy, w - 4, 3);
    g.fillStyle = P; g.font = "11px monospace"; g.fillText(`CAM ${i + 1} · not wired`, x + 10, y + 18); }
}
function frame(t) { try { drawMemory(t); drawCad(t); drawCams(t); } catch (e) { /* never stop the loop */ } requestAnimationFrame(frame); }

// ---- boot
async function poll() {
  try { const r = await fetch("api/status", { cache: "no-store" }); if (!r.ok) throw new Error(r.status); render(await r.json()); }
  catch (e) { $("clock").textContent = "dashboard server not answering"; $("clock").className = "warn"; }
  setTimeout(poll, POLL * 1000);
}
(async () => {
  try {
    const c = await (await fetch("api/config")).json(); POLL = Math.max(2, c.poll_s || 5); $("demo").hidden = !c.demo;
    $("links").innerHTML = Object.entries(c.links || {}).filter(([, u]) => /^https?:\/\//.test(u)).map(([k, u]) => `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(k)}</a>`).join("");
  } catch (e) { /* poll shows the error */ }
  stubs(); poll(); requestAnimationFrame(frame);
})();
window.__dash = { render, state: () => STATE };
