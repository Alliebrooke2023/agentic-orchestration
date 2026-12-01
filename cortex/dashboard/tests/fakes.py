# C:\swarm\dashboard\tests\fakes.py
"""Fake backends for tests: voice 8460, aria_voice, Ollama, Moonraker, JARVIS, HUD, plus a fake swarm folder."""
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def serve(routes, port=None, host_check=False):
    port = port or free_port()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if host_check and self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
                return self.reply(403, {"error": "bad host"})
            body = routes.get(self.path)
            if body is None:
                return self.reply(404, {"error": "not found"})
            self.reply(200, body() if callable(body) else body)

        def reply(self, code, body):
            b = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port


VOICE = {"state": "listening", "heard": "hey jarvis <b>kill</b> that", "reply": "Kill stack status?",
         "pending": {"question": "Kill stack status?"}, "tts": ["kokoro_remote", "kokoro", "sapi", "print"],
         "stt": ["remote", "local"]}
TAGS = {"models": [
    {"name": "llama3.2:3b", "size": 2_000_000_000, "details": {"parameter_size": "3.2B", "quantization_level": "Q4_K_M"}},
    {"name": "qwen2.5-coder:7b", "size": 4_700_000_000, "details": {"parameter_size": "7.6B", "quantization_level": "Q4_K_M"}}]}
PS = {"models": [{"name": "llama3.2:3b", "size": 2_600_000_000, "size_vram": 2_600_000_000}]}
MOON = {"result": {"status": {
    "print_stats": {"state": "printing", "filename": "cable_clip.gcode", "print_duration": 1234.5, "message": ""},
    "extruder": {"temperature": 214.8, "target": 215.0}, "heater_bed": {"temperature": 60.2, "target": 60.0},
    "display_status": {"progress": 0.4213}}}}


class Fakes:
    """Start every fake; .cfg is a dash.json pointing at them."""

    def __init__(self, root):
        self.servers = []
        _, self.voice = self._add({"/state": VOICE, "/health": {"ok": True}}, host_check=True)
        _, self.aria_voice = self._add({"/health": {"ok": True, "stt": "cpu", "tts": True}})
        _, self.ollama = self._add({"/api/tags": TAGS, "/api/ps": PS, "/api/version": {"version": "0.9.0"}})
        _, self.moon = self._add({"/printer/objects/query?print_stats&extruder&heater_bed&display_status": MOON})
        _, self.jarvis = self._add({"/api/state": {"ok": True}})
        _, self.hud = self._add({"/config": {"commands": {}}})
        self.swarm = make_swarm(Path(root) / "swarm_root")
        dead = free_port()  # nothing listens here
        self.cfg = {
            "timeout_s": 1.0, "poll_s": 2,
            "jarvis_url": f"http://127.0.0.1:{self.jarvis}", "voice_url": f"http://127.0.0.1:{self.voice}",
            "hud_url": f"http://127.0.0.1:{self.hud}", "links": {"JARVIS": "http://127.0.0.1:5055/", "bad": "javascript:alert(1)"},
            "nodes": [
                {"name": "Cortex", "role": "front end", "host": "127.0.0.1",
                 "ports": {"JARVIS": self.jarvis, "Voice": self.voice, "Ollama": self.ollama, "HUD": dead}},
                {"name": "Aria Base", "role": "brain", "host": "127.0.0.1", "vram_gb": 4,
                 "ports": {"Ollama": self.ollama, "aria_voice": self.aria_voice, "NEXUS": dead}},
                {"name": "S25", "role": "pocket", "host": "", "ports": {"Ollama": 11434}}],
            "printers": [{"name": "Ender 3 Pro", "url": f"http://127.0.0.1:{self.moon}"},
                         {"name": "Centauri Carbon", "url": f"http://127.0.0.1:{dead}"},
                         {"name": "Ender 3 V3 KE", "url": ""}]}

    def _add(self, routes, host_check=False):
        srv, port = serve(routes, host_check=host_check)
        self.servers.append(srv)
        return srv, port

    def close(self):
        for s in self.servers:
            s.shutdown()
            s.server_close()


def make_swarm(root):
    root = Path(root)
    (root / "swarm").mkdir(parents=True, exist_ok=True)
    (root / "swarm" / "__init__.py").write_text("")
    (root / "swarm" / "__main__.py").write_text(
        "import sys\nprint('FAKE SWARM ran:', ' '.join(sys.argv[1:]))\n", encoding="utf-8")
    (root / "agents").mkdir(exist_ok=True)
    for n in ("health-report", "ollama-ops", "mover", "stack-ops"):
        (root / "agents" / f"{n}.json").write_text(json.dumps({"name": n, "role": f"{n} role", "status": "built"}))
    (root / "agents" / "broken.json").write_text("{not json")
    now = time.time()
    lines = [json.dumps({"t": now - 3600 * i, "task": f"task {i} <script>x</script>", "agent": a, "action": "x", "ok": i != 2})
             for i, a in enumerate(["health-report", "ollama-ops", "mover", "health-report", "stack-ops"])]
    (root / "state").mkdir(exist_ok=True)
    (root / "state" / "memory.jsonl").write_text("\n".join(lines + ["garbage line", "[1,2]"]) + "\n", encoding="utf-8")
    (root / "mailbox" / "mover" / "done").mkdir(parents=True, exist_ok=True)
    (root / "mailbox" / "mover" / "1_user.json").write_text("{}")
    (root / "mailbox" / "mover" / "done" / "0_user.json").write_text("{}")
    (root / "jarvis").mkdir(exist_ok=True)
    (root / "jarvis" / "jarvis.json").write_text(json.dumps({"commands": {
        "fist": "health report", "victory": "ollama status", "thumbs_up": "process mail", "pinky": "stack status"}}))
    return root
