"""Local conversation endpoint for Tasker. Run behind a private HTTPS proxy."""
import hmac
import os
import secrets
from threading import Lock
from time import monotonic

import requests
from flask import Flask, abort, jsonify, request


VOICE_STYLE = (
    "You are Jarvis, Master Morris's practical workshop assistant. Speak naturally "
    "in short turns with a warm, dry British wit. Answer first. Joke occasionally "
    "when it fits, and play along when invited. Avoid jokes during urgent situations, "
    "errors or safety instructions. If asked to be serious, follow the user's lead. "
    "Never imply you performed an action unless it was verified."
)


def create_app(token, complete):
    if len(token) < 32 or not token.isascii():
        raise ValueError("Set a random ASCII access token of at least 32 characters")
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 16384
    lock = Lock()
    session_id, history, last = "", [], 0.0

    @app.before_request
    def authenticate():
        auth = request.headers.get("Authorization", "").encode()
        if request.headers.get("Origin") or not hmac.compare_digest(auth, ("Bearer " + token).encode()):
            abort(403)

    @app.after_request
    def prevent_cache(response):
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/session")
    def start():
        nonlocal session_id, last
        with lock:
            history.clear()
            session_id = secrets.token_urlsafe(24)
            last = monotonic()
            return jsonify(session=session_id)

    @app.post("/turn")
    @app.post("/stop")
    def handle():
        nonlocal session_id, last
        data = request.get_json()
        if not isinstance(data, dict):
            abort(400)
        with lock:
            if not session_id or data.get("session") != session_id:
                abort(409)
            if monotonic() - last > 1800:
                history.clear()
                session_id = ""
                abort(410)
            words = data.get("text", "")
            if not isinstance(words, str) or len(words) > 2000:
                abort(400)
            normalized = " ".join(words.lower().replace(",", " ").split()).rstrip(".!?")
            if request.path == "/stop" or normalized in ("stop listening", "jarvis stop listening"):
                history.clear()
                session_id = ""
                return jsonify(stopped=True)
            if not words.strip():
                abort(400)
            turn = {"role": "user", "content": words.strip()}
            try:
                answer = complete([{"role": "system", "content": VOICE_STYLE}, *history, turn])
                if not isinstance(answer, str) or not answer.strip():
                    raise ValueError("empty reply")
            except (requests.RequestException, ValueError, KeyError, TypeError):
                return jsonify(error="Local chat unavailable"), 503
            history.extend([turn, {"role": "assistant", "content": answer[:4000]}])
            del history[:-24]
            last = monotonic()
            return jsonify(reply=answer[:4000])

    return app


if __name__ == "__main__":
    model = os.environ["JARVIS_TASKER_MODEL"]
    http = requests.Session()
    http.trust_env = False

    def complete(messages):
        response = http.post("http://127.0.0.1:11434/api/chat",
                             json={"model": model, "messages": messages, "stream": False},
                             allow_redirects=False, timeout=(3, 90))
        response.raise_for_status()
        return response.json()["message"]["content"]

    from waitress import serve
    serve(create_app(os.environ["JARVIS_TASKER_TOKEN"], complete), host="127.0.0.1", port=8461)
