# C:\swarm\dashboard\dash_server.py
"""JARVIS dashboard: one page, one panel per research idea. Stdlib only, offline.

python dash_server.py               serve on 127.0.0.1:8490 and open the browser
python dash_server.py --demo        fake data in every panel (stamped DEMO), to see the layout
python dash_server.py --check       print what it can reach, then exit
python dash_server.py --host 100.x.y.z   your Tailscale IP (phone access). Never 0.0.0.0.

Reads only: GET probes to hosts in dash.json, swarm files. The one write: Run buttons start a
swarm command from jarvis.json's whitelist, after YES on the page, with an audit line.
"""
import argparse
import ipaddress
import json
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import dash_probe as probe
import dash_demo

HERE = Path(__file__).resolve().parent
WEB = HERE / "web"
STATIC = {"dash.html": "text/html", "dash.js": "text/javascript", "dash.css": "text/css"}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; "
       "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def load_cfg(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def safe_bind(host):
    """127.0.0.1 or a Tailscale address (100.64.0.0/10) only."""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip in ipaddress.ip_network("100.64.0.0/10")


class Dash:
    def __init__(self, cfg, swarm_dir, demo=False, audit=HERE / "logs" / "dash_audit.jsonl", cooldown=3.0):
        self.cfg, self.swarm_dir, self.demo, self.audit_path = cfg, swarm_dir, demo, Path(audit)
        self.cooldown, self.last_run, self.lock = cooldown, 0.0, threading.Lock()
        self.cache, self.cache_t, self.clock = None, 0.0, threading.Lock()

    def status(self):
        if self.demo:
            return dash_demo.status()
        with self.clock:
            if self.cache is None or time.time() - self.cache_t > 2.0:
                self.cache, self.cache_t = probe.status(self.cfg, self.swarm_dir), time.time()
            return self.cache

    def audit(self, **rec):
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        with self.audit_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.time(), **rec}) + "\n")

    def run(self, cmd, who="local"):
        if self.demo:
            return 200, {"command": cmd, "output": "DEMO: nothing was run", "demo": True}
        allowed = probe.commands(self.swarm_dir)
        if cmd not in allowed:
            return 400, {"error": "not in jarvis.json", "allowed": allowed}
        if not self.swarm_dir:
            return 503, {"error": "swarm folder not found (use --swarm PATH)"}
        with self.lock:
            if time.time() - self.last_run < self.cooldown:
                return 429, {"error": "cooldown"}
            self.last_run = time.time()
        try:
            r = subprocess.run([sys.executable, "-m", "swarm", cmd], cwd=self.swarm_dir,  # nosec B603 - whitelisted
                               capture_output=True, text=True, timeout=180)
            out, ok = (r.stdout + r.stderr).strip()[-4000:], r.returncode == 0
        except subprocess.TimeoutExpired:
            out, ok = "swarm timed out", False
        self.audit(src="dash", cmd=cmd, ok=ok, who=who)  # which device pressed Run
        return 200, {"command": cmd, "output": out, "ok": ok}


def make_handler(dash, hosts):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body, ctype="application/json"):
            b = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text") else ""))
            self.send_header("Content-Length", str(len(b)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(b)

        def ok_host(self):  # DNS-rebinding guard
            if self.headers.get("Host") in hosts:
                return True
            self.send(403, {"error": "bad host"})
            return False

        def do_GET(self):
            if not self.ok_host():
                return
            path = self.path.split("?")[0].lstrip("/") or "dash.html"
            if path == "api/status":
                return self.send(200, dash.status())
            if path == "api/config":
                return self.send(200, {"demo": dash.demo, "poll_s": dash.cfg.get("poll_s", 5),
                                       "links": dash.cfg.get("links", {})})
            if path in STATIC:
                return self.send(200, (WEB / path).read_bytes(), STATIC[path])
            self.send(404, {"error": "not found"})

        def do_POST(self):
            if not self.ok_host():
                return
            if self.path != "/api/run":
                return self.send(404, {"error": "not found"})
            if self.headers.get("X-Jarvis") != "1" or self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
                return self.send(403, {"error": "missing X-Jarvis header"})
            origin = self.headers.get("Origin")
            if origin and origin.split("://", 1)[-1] not in hosts:
                return self.send(403, {"error": "bad origin"})
            if not ipaddress.ip_address(self.client_address[0]).is_loopback and dash.cfg.get("remote_run", True) is False:
                return self.send(403, {"error": "Run is off for other devices (remote_run false in dash.json)"})
            try:
                n = max(0, min(int(self.headers.get("Content-Length") or 0), 4096))  # bad or negative: read nothing
                b = json.loads(self.rfile.read(n) or b"{}")
                cmd, yes = str(b.get("command", "")), b.get("yes") is True
            except (ValueError, AttributeError):
                return self.send(400, {"error": "bad json"})
            if not yes:
                return self.send(400, {"error": "needs YES"})
            self.send(*dash.run(cmd, who=self.client_address[0]))
    return H


def serve(dash, host, port, extra_hosts=()):
    hosts = {f"{host}:{port}", *extra_hosts}
    if ipaddress.ip_address(host).is_loopback:
        hosts |= {f"127.0.0.1:{port}", f"localhost:{port}"}
    return ThreadingHTTPServer((host, port), make_handler(dash, hosts))


def check(dash):
    s = dash.status()
    print("voice 8460     :", s["voice"]["src"], "| aria ears:", s["voice"]["aria"]["src"])
    print("jarvis / hud   :", s["links"])
    for n in s["nodes"]["nodes"]:
        print(f"node {n['name']:<10}:", n["src"], {k: ("up" if v else "down") for k, v in n["ports"].items()})
    for n in s["ollama"]["nodes"]:
        print(f"ollama {n['name']:<8}:", n["src"], len(n["models"]), "models")
    for p in s["print"]["printers"]:
        print(f"printer {p['name']:<7}:", p["src"], p.get("state", ""))
    print("swarm          :", s["swarm"]["src"], s["swarm"].get("dir", ""), len(s["swarm"]["agents"]), "agents")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="dash_server")
    ap.add_argument("--config", default=str(HERE / "dash.json"))
    ap.add_argument("--host")
    ap.add_argument("--port", type=int)
    ap.add_argument("--swarm")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args(argv)
    cfg = load_cfg(a.config)
    host = a.host or cfg.get("listen", {}).get("host", "127.0.0.1")
    port = a.port or cfg.get("listen", {}).get("port", 8490)
    if not safe_bind(host):
        sys.exit(f"refusing to listen on {host}: use 127.0.0.1 or your Tailscale 100.x IP")
    dash = Dash(cfg, probe.find_swarm(a.swarm or cfg.get("swarm"), HERE), demo=a.demo)
    if a.check:
        return check(dash)
    srv = serve(dash, host, port, cfg.get("extra_hosts", []))
    url = f"http://{host}:{port}/"
    print(f"[dash] {url}  swarm: {dash.swarm_dir or 'NOT FOUND'}{'  DEMO DATA' if a.demo else ''}  (Ctrl+C to stop)")
    if not a.no_open:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
