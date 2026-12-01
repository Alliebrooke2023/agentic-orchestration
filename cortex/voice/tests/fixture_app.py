# %USERPROFILE%\AISuite\jarvis2\tests\fixture_app.py -- copy of JARVIS v2 app.py (Sep 26 build), used only by the tests
"""app.py - JARVIS web server. Port 5055, localhost only. Tailscale Serve is the door."""
import hmac
import os
import sys
import time

from flask import Flask, jsonify, render_template, request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.backends import BACKENDS  # noqa: E402
from core.guard import Guard  # noqa: E402
from core.orchestrator import Orchestrator  # noqa: E402

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
guard = Guard()
jarvis = Orchestrator(guard, backend=os.environ.get("JARVIS_BACKEND", "mock"))
PIN = os.environ.get("JARVIS_PIN", "")
_fails = {"n": 0, "until": 0.0}


@app.before_request
def csrf_gate():
    # Browsers can't add custom headers cross-site without CORS, which we never enable.
    if request.method == "POST" and request.headers.get("X-Jarvis") != "1":
        return jsonify(error="missing X-Jarvis header"), 403


@app.after_request
def headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


def body():
    return request.get_json(silent=True) or {}


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/state")
def state():
    p = guard.policy
    return jsonify(
        backend=jarvis.backend.name, backends=list(BACKENDS),
        agents=jarvis.registry.listing(guard), agent_errors=jarvis.registry.errors,
        lessons=jarvis.lessons.items, pin_set=bool(PIN),
        policy={"tools": p["tools"], "paths": p["paths"], "commands": p["commands"]})


@app.post("/api/chat")
def chat():
    msg = str(body().get("message", "")).strip()
    if not msg:
        return jsonify(error="empty message"), 400
    return jsonify(jarvis.handle(msg))


@app.post("/api/backend")
def backend():
    try:
        jarvis.set_backend(str(body().get("name", "")))
    except KeyError as e:
        return jsonify(error=str(e)), 400
    return jsonify(backend=jarvis.backend.name)


@app.post("/api/reload")
def reload():
    guard.reload()
    jarvis.registry.reload()
    return state()


@app.post("/api/lesson/delete")
def lesson_delete():
    try:
        idx = int(body().get("index", -1))
    except (TypeError, ValueError):
        return jsonify(error="index must be a number"), 400
    jarvis.lessons.remove(idx)
    return jsonify(lessons=jarvis.lessons.items)


@app.get("/api/audit")
def audit():
    return jsonify(audit=guard.tail(80))


@app.post("/api/policy")
def policy():
    if not PIN:
        return jsonify(error="web policy edits off. Set JARVIS_PIN or use cli.py"), 403
    if time.time() < _fails["until"]:
        return jsonify(error="locked out, try later"), 429
    b = body()
    if not hmac.compare_digest(str(b.get("pin", "")), PIN):
        _fails["n"] += 1
        if _fails["n"] >= 5:
            _fails["n"], _fails["until"] = 0, time.time() + 300
        guard.audit("policy", "bad_pin", False)
        return jsonify(error="bad pin"), 401
    _fails["n"] = 0
    try:
        guard.set_flag(str(b.get("section")), str(b.get("name")), bool(b.get("on")))
    except ValueError as e:
        return jsonify(error=str(e)), 400
    return state()


def main():
    host = os.environ.get("JARVIS_HOST", "127.0.0.1")
    if host not in ("127.0.0.1", "localhost") and os.environ.get("JARVIS_ALLOW_LAN") != "1":
        sys.exit("Refusing to bind off-localhost. Use tailscale serve, or set JARVIS_ALLOW_LAN=1.")
    port = int(os.environ.get("JARVIS_PORT", "5055"))
    print(f"JARVIS on http://{host}:{port}  backend={jarvis.backend.name}")
    app.run(host=host, port=port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
