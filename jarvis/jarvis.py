# C:\swarm\jarvis\jarvis.py -- 3D hand-motion HUD for the swarm. Stdlib only.
"""python jarvis.py            fetch libs (first run), serve on 127.0.0.1:8481, open browser
python jarvis.py --fetch    only download libs into vendor/
python jarvis.py --no-open  serve without opening a browser"""
import argparse
import base64
import hashlib
import io
import json
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
VENDOR = HERE / "vendor"
NPM = [  # (tarball, sha512 integrity, {member in tgz: saved name})
    ("https://registry.npmjs.org/@mediapipe/tasks-vision/-/tasks-vision-0.10.14.tgz",
     "vOifgZhkndgybdvoRITzRkIueWWSiCKuEUXXK6Q4FaJsFvRJuwgg++vqFUMlL0Uox62U5aEXFhHxlhV7Ja5e3Q==",
     {"package/vision_bundle.mjs": "vision_bundle.mjs",
      "package/vision_bundle.cjs": "vision_bundle.cjs",  # classic build for hand_worker.js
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
TYPES = {".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".cjs": "text/javascript",
         ".wasm": "application/wasm", ".task": "application/octet-stream", ".json": "application/json"}
RESERVED = {"thumbs_up", "open"}
STATIC = {"hand.html", "hand.js", "hand_worker.js", "gestures.js", "cams.js"}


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


def fetch(force=False):
    need = ["hand_landmarker.task"] + [n for _, _, m in NPM for n in m.values()]
    if all(VENDOR.joinpath(n).exists() for n in need) and not force:  # also fills in files added later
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


def find_swarm(arg):
    for p in ([Path(arg)] if arg else []) + [HERE.parent / "swarm", HERE.parent, Path(r"C:\swarm")]:
        if (p / "swarm" / "__main__.py").exists():
            return p.resolve()
    return None


class App:
    def __init__(self, swarm_dir, cfg_path=HERE / "jarvis.json", cooldown=3.0):
        self.swarm_dir, self.cooldown, self.last, self.lock = swarm_dir, cooldown, 0.0, threading.Lock()
        cmds = json.loads(Path(cfg_path).read_text(encoding="utf-8"))["commands"]
        self.commands = {g: c for g, c in cmds.items() if g not in RESERVED}  # YES/NO gestures

    def run(self, gesture):
        cmd = self.commands.get(gesture)
        if not cmd:
            return 400, {"error": f"no command for '{gesture}'"}
        if not self.swarm_dir:
            return 503, {"error": "swarm folder not found (use --swarm PATH)"}
        with self.lock:
            if time.time() - self.last < self.cooldown:
                return 429, {"error": "cooldown"}
            self.last = time.time()
        try:
            r = subprocess.run([sys.executable, "-m", "swarm", cmd], cwd=self.swarm_dir,  # nosec B603 - whitelisted
                               capture_output=True, text=True, timeout=180)
            return 200, {"gesture": gesture, "command": cmd, "output": (r.stdout + r.stderr).strip()[-4000:]}
        except subprocess.TimeoutExpired:
            return 504, {"error": "swarm timed out", "command": cmd}


def body_len(headers, cap):
    """Content-Length as 0..cap. Bad or negative values read nothing instead of hanging the thread."""
    try:
        return max(0, min(int(headers.get("Content-Length") or 0), cap))
    except ValueError:
        return 0


def make_handler(app, port):
    allowed = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body, ctype="application/json"):
            if isinstance(body, dict):
                body = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def ok_host(self):  # DNS-rebinding guard: a web page that renames itself to 127.0.0.1 is refused
            if self.headers.get("Host") in hosts:
                return True
            self.send(403, {"error": "bad host"})
            return False

        def do_GET(self):
            if not self.ok_host():
                return
            path = self.path.split("?")[0].lstrip("/") or "hand.html"
            if path == "config":
                return self.send(200, {"commands": app.commands, "swarm": bool(app.swarm_dir)})
            f = (HERE / path).resolve()
            ok = path in STATIC or (f.is_relative_to(VENDOR.resolve()) and f.is_file())
            if not ok or f.suffix not in TYPES:
                return self.send(404, {"error": "not found"})
            self.send(200, f.read_bytes(), TYPES[f.suffix])

        def do_POST(self):
            if not self.ok_host():
                return
            if self.path != "/cmd":
                return self.send(404, {"error": "not found"})
            if self.headers.get("Origin") not in allowed:  # blocks other websites poking localhost
                return self.send(403, {"error": "bad origin"})
            try:
                n = body_len(self.headers, 4096)
                gesture = json.loads(self.rfile.read(n) or b"{}").get("gesture", "")
            except (ValueError, AttributeError):
                return self.send(400, {"error": "bad json"})
            self.send(*app.run(str(gesture)))
    return H


def serve(app, port, host="127.0.0.1"):
    return ThreadingHTTPServer((host, port), make_handler(app, port))


def main():
    ap = argparse.ArgumentParser(prog="jarvis")
    ap.add_argument("--port", type=int, default=8481)
    ap.add_argument("--swarm", help="folder that contains the swarm package (default: auto)")
    ap.add_argument("--fetch", action="store_true", help="re-download libs and exit")
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args()
    if a.fetch:
        return fetch(force=True)
    fetch()
    app = App(find_swarm(a.swarm))
    srv = serve(app, a.port)
    url = f"http://127.0.0.1:{a.port}/"
    print(f"[jarvis] {url}  swarm: {app.swarm_dir or 'NOT FOUND'}  (Ctrl+C to stop)")
    if not a.no_open:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
