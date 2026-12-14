# %USERPROFILE%\AISuite\jarvis2\hud_bridge.py
"""Jarvis 3D hand-motion HUD as a JARVIS page. Served by JARVIS (port 5055) at /hud/.

In app.py, just above `def main():`
    from hud_bridge import make_hud_blueprint  # HUD
    app.register_blueprint(make_hud_blueprint(guard=globals().get("guard")))  # HUD

python hud_bridge.py --fetch   download the hand-tracking libs into hud/vendor (~38 MB, once)
python hud_bridge.py --check   say whether the libs are in place
"""
import base64
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
HUD = HERE / "hud"
VENDOR = HUD / "vendor"
NPM = [  # (tarball, sha512 integrity, {member in tgz: saved name}) - same pins as the standalone HUD
    ("https://registry.npmjs.org/@mediapipe/tasks-vision/-/tasks-vision-0.10.14.tgz",
     "vOifgZhkndgybdvoRITzRkIueWWSiCKuEUXXK6Q4FaJsFvRJuwgg++vqFUMlL0Uox62U5aEXFhHxlhV7Ja5e3Q==",
     {"package/vision_bundle.mjs": "vision_bundle.mjs",
      "package/wasm/vision_wasm_internal.js": "wasm/vision_wasm_internal.js",
      "package/wasm/vision_wasm_internal.wasm": "wasm/vision_wasm_internal.wasm",
      "package/wasm/vision_wasm_nosimd_internal.js": "wasm/vision_wasm_nosimd_internal.js",
      "package/wasm/vision_wasm_nosimd_internal.wasm": "wasm/vision_wasm_nosimd_internal.wasm"}),
    ("https://registry.npmjs.org/three/-/three-0.160.0.tgz",
     "DLU8lc0zNIPkM7rH5/e1Ks1Z8tWCGRq6g8mPowdDJpw1CFBJMU7UoJjC6PefXW7z//SSl0b2+GCw14LB+uDhng==",
     {"package/build/three.module.js": "three.module.js"}),
]
MODEL = ("https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task",
         "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1")
TYPES = {".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript",
         ".wasm": "application/wasm", ".task": "application/octet-stream"}
STATIC = {"hand.html", "hand.js", "gestures.js", "cams.js"}
RESERVED = {"thumbs_up", "open"}  # YES / NO gestures, never commands


def _get(url, tries=8, wait=time.sleep):
    """Download with resume. A half file waits in vendor/.dl, so a drop or a rerun picks up where it stopped."""
    part = VENDOR / ".dl" / (url.rsplit("/", 1)[-1] + ".part")
    part.parent.mkdir(parents=True, exist_ok=True)
    for n in range(1, tries + 1):
        have = part.stat().st_size if part.exists() else 0
        req = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:  # nosec B310 - fixed https URLs above
                if r.status == 206:
                    total = int(r.headers.get("Content-Range", "/0").rsplit("/", 1)[-1] or 0)
                    mode = "ab"
                else:  # server sent the whole file
                    total, have, mode = int(r.headers.get("Content-Length") or 0), 0, "wb"
                with open(part, mode) as f:
                    while True:
                        chunk = r.read(65536)
                        if not chunk:
                            break
                        f.write(chunk)
            if total and part.stat().st_size < total:
                raise OSError(f"connection closed at {part.stat().st_size} of {total} bytes")
        except urllib.error.HTTPError as e:
            if e.code == 416 and have:  # nothing left to send: the half file is already whole
                pass
            elif n == tries:
                raise
            else:
                print(f"  try {n}/{tries} got HTTP {e.code}, retrying...", flush=True)
                wait(min(60, 5 * n))
                continue
        except (OSError, ValueError) as e:
            if n == tries:
                raise SystemExit(f"download stopped: {e}. Run it again and it resumes where it stopped.") from e
            print(f"  try {n}/{tries} dropped ({e}). Keeping {part.stat().st_size if part.exists() else 0} bytes, "
                  f"resuming...", flush=True)
            wait(min(60, 5 * n))
            continue
        data = part.read_bytes()
        part.unlink()  # our own temp file; the checked copy is what gets saved
        return data


def libs_ready():
    return VENDOR.joinpath("hand_landmarker.task").is_file() and VENDOR.joinpath("three.module.js").is_file()


def fetch(force=False):
    if libs_ready() and not force:
        return
    for url, integ, members in NPM:
        if not force and all(VENDOR.joinpath(n).exists() for n in members.values()):
            continue  # got this one on an earlier run
        print("fetch", url)
        data = _get(url)
        if base64.b64encode(hashlib.sha512(data).digest()).decode() != integ:
            sys.exit(f"integrity mismatch: {url}")
        with tarfile.open(fileobj=io.BytesIO(data)) as tf:
            for m, name in members.items():
                out = VENDOR / name
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(tf.extractfile(m).read())
    if not force and VENDOR.joinpath("hand_landmarker.task").exists():
        return
    print("fetch", MODEL[0])
    data = _get(MODEL[0])
    if hashlib.sha256(data).hexdigest() != MODEL[1]:
        sys.exit("integrity mismatch: hand model")
    VENDOR.joinpath("hand_landmarker.task").write_bytes(data)


def find_swarm(arg=None):
    arg = arg or os.environ.get("JARVIS_SWARM")
    for p in ([Path(arg)] if arg else []) + [HERE.parent / "swarm", HERE.parent, Path(r"C:\swarm")]:
        if (p / "swarm" / "__main__.py").exists():
            return p.resolve()
    return None


class Runner:
    """Runs only the swarm commands listed in hud/hud.json. One at a time, with a cooldown."""

    def __init__(self, swarm_dir, cfg_path=HUD / "hud.json", cooldown=3.0, guard=None):
        self.swarm_dir, self.cooldown, self.guard = swarm_dir, cooldown, guard
        self.last, self.lock = 0.0, threading.Lock()
        cmds = json.loads(Path(cfg_path).read_text(encoding="utf-8"))["commands"]
        self.commands = {g: c for g, c in cmds.items() if g not in RESERVED}

    def _audit(self, name, ok):
        try:
            if self.guard is not None:
                self.guard.audit("hud", name, ok)  # lands in JARVIS logs\audit.jsonl
        except Exception:  # noqa: BLE001 - audit must never break the HUD
            pass

    def run(self, gesture):
        cmd = self.commands.get(gesture)
        if not cmd:
            self._audit(f"gesture:{gesture[:40]}", False)
            return 400, {"error": f"no command for '{gesture[:40]}'"}
        if not self.swarm_dir:
            return 503, {"error": "swarm folder not found (set JARVIS_SWARM)"}
        with self.lock:
            if time.time() - self.last < self.cooldown:
                return 429, {"error": "cooldown"}
            self.last = time.time()
        self._audit(cmd, True)
        try:
            r = subprocess.run([sys.executable, "-m", "swarm", cmd], cwd=self.swarm_dir,  # nosec B603 - whitelisted
                               capture_output=True, text=True, timeout=180)
            return 200, {"gesture": gesture, "command": cmd, "output": (r.stdout + r.stderr).strip()[-4000:]}
        except subprocess.TimeoutExpired:
            return 504, {"error": "swarm timed out", "command": cmd}


def make_hud_blueprint(guard=None, swarm_dir=None, cooldown=3.0, cfg_path=HUD / "hud.json"):
    from flask import Blueprint, Response, jsonify, redirect, request

    bp = Blueprint("hud", __name__, url_prefix="/hud")
    runner = Runner(swarm_dir or find_swarm(), cfg_path=cfg_path, cooldown=cooldown, guard=guard)
    bp.runner = runner

    def _file(f):
        resp = Response(f.read_bytes(), mimetype=TYPES[f.suffix])
        resp.headers["Cache-Control"] = "no-cache" if f.parent == HUD else "max-age=86400"
        return resp

    @bp.get("")
    def root():
        return redirect(request.script_root + "/hud/", code=308)  # relative paths need the slash

    @bp.get("/")
    def page():
        return _file(HUD / "hand.html")

    @bp.get("/config")
    def config():
        return jsonify(commands=runner.commands, swarm=bool(runner.swarm_dir), libs=libs_ready())

    @bp.get("/<path:path>")
    def static(path):
        f = (HUD / path).resolve()
        ok = path in STATIC or (f.is_relative_to(VENDOR.resolve()) and f.is_file())
        if not ok or f.suffix not in TYPES or not f.is_file():
            return jsonify(error="not found"), 404
        return _file(f)

    @bp.post("/cmd")
    def cmd():
        # JARVIS's own gate already demands X-Jarvis: 1 on every POST. This repeats it in case it's missing,
        # and also turns away any browser that says the request came from another site.
        if request.headers.get("X-Jarvis") != "1":
            return jsonify(error="missing X-Jarvis header"), 403
        if request.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
            return jsonify(error="cross-site"), 403
        b = request.get_json(silent=True)
        if not isinstance(b, dict):
            return jsonify(error="bad json"), 400
        code, out = runner.run(str(b.get("gesture", "")))
        return jsonify(out), code

    return bp


def main():
    if "--fetch" in sys.argv:
        fetch(force=True)
        print("hud libs ready")
    elif "--check" in sys.argv:
        print("hud libs:", "ready" if libs_ready() else "MISSING (run: python hud_bridge.py --fetch)")
        print("swarm:", find_swarm() or "not found (gesture commands off)")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
