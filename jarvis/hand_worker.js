// jarvis/hand_worker.js -- hand tracking off the main thread, so the HUD keeps drawing while a slow CPU works.
// Classic worker on purpose: MediaPipe loads its wasm with importScripts, which module workers don't have.
// Pattern from damiansire/web-ar-hand-tracking and Krishna-44/neon-drift (both MIT): one frame in flight,
// frames arrive as transferable ImageBitmaps, GPU only when the worker really has WebGL2.
"use strict";
self.module = { exports: {} };
self.exports = self.module.exports;
importScripts("vendor/vision_bundle.cjs");
const { FilesetResolver, HandLandmarker } = self.module.exports;
let lmk = null;

// A software-only GPU (SwiftShader, llvmpipe) is slower than the CPU delegate, so it counts as no GPU.
function realGpu() {
  try {
    const gl = new OffscreenCanvas(1, 1).getContext("webgl2");
    if (!gl) return false;
    const ext = gl.getExtension("WEBGL_debug_renderer_info");
    const name = String(ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER));
    return !/swiftshader|llvmpipe|softpipe|software|microsoft basic render/i.test(name);
  } catch { return false; }
}

// First detect compiles kernels and can take seconds; pay it before saying ready.
function warmUp(m) {
  try {
    const c = new OffscreenCanvas(2, 2);
    if (!c.getContext("2d")) return;
    const b = c.transferToImageBitmap();
    try { m.detectForVideo(b, 1); } finally { b.close(); }
  } catch { /* warm-up is best effort */ }
}

async function init(numHands, forceCpu) {
  const files = await FilesetResolver.forVisionTasks(new URL("vendor/wasm", self.location.href).href);
  const opts = (delegate) => ({ baseOptions: { modelAssetPath: new URL("vendor/hand_landmarker.task", self.location.href).href, delegate },
    runningMode: "VIDEO", numHands });
  let delegate = !forceCpu && realGpu() ? "GPU" : "CPU", m;
  try { m = await HandLandmarker.createFromOptions(files, opts(delegate)); }
  catch (e) { if (delegate === "CPU") throw e; delegate = "CPU"; m = await HandLandmarker.createFromOptions(files, opts("CPU")); }
  warmUp(m);
  lmk = m;
  return delegate;
}

self.onmessage = async ({ data: m }) => {
  if (m.type === "init") {
    try { self.postMessage({ type: "ready", delegate: await init(m.numHands, m.forceCpu) }); }
    catch (e) { self.postMessage({ type: "init-error", message: String(e && e.message || e) }); }
  } else if (m.type === "frame") {
    const t0 = performance.now();
    try {
      const res = lmk ? lmk.detectForVideo(m.bitmap, m.ts) : { landmarks: [] };
      self.postMessage({ type: "result", hands: res.landmarks || [], ms: performance.now() - t0 });
    } catch (e) {
      self.postMessage({ type: "detect-error", message: String(e && e.message || e) });
    } finally {
      m.bitmap.close();
    }
  }
};
