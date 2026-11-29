# %USERPROFILE%\AISuite\jarvis2\voice_bridge.py
"""JARVIS (port 5055) side of voice + pointing, at /voice/.

The HUD tells JARVIS which panel your index finger is aimed at. The voice server (8460) asks
"what is the user pointing at?" when you say "that". The HUD also shows what voice heard,
and a thumbs-up there answers voice's YES question.

In app.py, just above `def main():`   (add_voice.py does this)
    from voice_bridge import make_voice_blueprint  # VOICE
    app.register_blueprint(make_voice_blueprint(guard=globals().get("guard")))  # VOICE
"""
import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESERVED = {"thumbs_up", "open"}


def voice_url():
    try:
        c = json.loads((HERE / "voice.json").read_text(encoding="utf-8"))
        return f"http://127.0.0.1:{int(c.get('listen', {}).get('port', 8460))}"
    except (OSError, ValueError):
        return "http://127.0.0.1:8460"


def load_panels(hud_cfg):
    panels = {"log": {"id": "log", "label": "activity log", "kind": "log"}}
    try:
        cmds = json.loads(Path(hud_cfg).read_text(encoding="utf-8"))["commands"]
    except (OSError, ValueError, KeyError):
        cmds = {}
    for g, c in cmds.items():
        if g not in RESERVED:
            panels[g] = {"id": g, "label": str(c), "kind": "cmd"}
    return panels


def make_voice_blueprint(guard=None, voice=None, hud_cfg=HERE / "hud" / "hud.json"):
    from flask import Blueprint, Response, jsonify, request

    bp = Blueprint("voice", __name__, url_prefix="/voice")
    vurl = (voice or voice_url()).rstrip("/")
    panels = load_panels(hud_cfg)
    aim, lock = {"t": None}, threading.Lock()
    bp.panels = panels

    def audit(name, ok):
        try:
            if guard is not None:
                guard.audit("voice", name, ok)
        except Exception:  # noqa: BLE001 - audit must never break voice
            pass

    def gate():
        if request.headers.get("X-Jarvis") != "1":
            return jsonify(error="missing X-Jarvis header"), 403
        if request.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
            return jsonify(error="cross-site"), 403
        b = request.get_json(silent=True)
        return b if isinstance(b, dict) else (jsonify(error="bad json"), 400)

    def to_voice(path, body=None, timeout=2.5):
        req = urllib.request.Request(vurl + path, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "X-Jarvis": "1"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:  # nosec B310 - local voice server
                return json.loads(r.read() or b"{}"), 200
        except urllib.error.HTTPError as e:
            return {"error": f"voice server said {e.code}"}, 502
        except (OSError, ValueError):
            return {"online": False, "error": "voice server not running (python voice_server.py)"}, 503

    @bp.get("/")
    def info():
        return jsonify(panels=list(panels.values()), voice=vurl)

    @bp.get("/point.js")
    def point_js():
        r = Response((HERE / "voice" / "point.js").read_bytes(), mimetype="text/javascript")
        r.headers["Cache-Control"] = "no-cache"
        return r

    @bp.get("/panels")
    def get_panels():
        return jsonify(panels=list(panels.values()))

    @bp.post("/target")
    def set_target():
        b = gate()
        if not isinstance(b, dict):
            return b
        pid = b.get("id")
        with lock:
            if pid in (None, ""):
                aim["t"] = None
                return jsonify(ok=True, target=None)
            if pid not in panels:
                return jsonify(error="unknown panel"), 400
            aim["t"] = (panels[pid], time.time())  # label comes from hud.json, never from the page
        return jsonify(ok=True, target=panels[pid])

    @bp.get("/target")
    def get_target():
        with lock:
            t = aim["t"]
        if not t:
            return jsonify({})
        return jsonify({**t[0], "age_s": round(time.time() - t[1], 2)})

    @bp.get("/state")
    def state():
        out, code = to_voice("/state", timeout=1.0)
        return jsonify({"online": code == 200, **out}), 200

    @bp.post("/confirm")
    def confirm():
        b = gate()
        if not isinstance(b, dict):
            return b
        yes = b.get("yes") is True
        audit(f"confirm:{'yes' if yes else 'no'}", True)
        out, code = to_voice("/confirm", {"yes": yes}, timeout=200)  # a YES may run a long command
        return jsonify(out), code

    return bp
