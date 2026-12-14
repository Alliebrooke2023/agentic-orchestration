# %USERPROFILE%\AISuite\jarvis2\voice_server.py
"""JARVIS voice server, port 8460. Say "hey Jarvis", then your command. Replies are spoken.

python voice_server.py              run (mic + wake word + http://127.0.0.1:8460)
python voice_server.py --check      say which engines are ready
python voice_server.py --devices    list microphones (put the number in voice.json "mic.device")
python voice_server.py --say "hi"   test the voice
python voice_server.py --wake-test  listen 15 s and print wake scores
python voice_server.py --no-mic     no mic, http only (POST /text to type a command)
python voice_server.py --type       type to JARVIS in this window: same rules as voice (YES before risky words,
                                    "switch to local/cloud"). Needs no speech libraries, so it works before they install.
"""
import copy
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    import voice_engines as ve
except ImportError as _e:   # speech libraries not installed yet: --type and --check still work
    ve, VE_ERROR = None, _e
from voice_brain import Brain, Jarvis

HERE = Path(__file__).resolve().parent
DEFAULTS = {
    "jarvis_url": "http://127.0.0.1:5055",
    "listen": {"host": "127.0.0.1", "port": 8460},
    "mic": {"device": None},
    "wake": {"model": "hey_jarvis", "threshold": 0.5, "cooldown_s": 2.0, "chime": True, "follow_ups": 1},
    "record": {"max_s": 8, "silence_s": 0.9, "start_timeout_s": 4, "ratio": 3.0, "min_rms": 250},
    "stt": {"order": ["remote", "local"],
            "local": {"model": "base.en", "device": "cpu", "compute_type": "int8"},
            "remote": {"url": "", "model": "small.en", "timeout_s": 6}},
    "tts": {"order": ["kokoro_remote", "kokoro", "piper", "sapi", "print"],
            "kokoro_remote": {"url": "", "voice": "bm_george", "timeout_s": 6},
            "kokoro": {"model": "models/kokoro-v1.0.int8.onnx", "voices": "models/voices-v1.0.bin",
                       "voice": "bm_george", "lang": "en-gb"},
            "piper": {"model": "models/en_GB-alan-medium.onnx"}},
    "fallback_cooldown_s": 60,
    "point": {"fresh_s": 5},
    "confirm_s": 12,
    "risky": ["kill", "delete", "remove", "erase", "wipe", "format", "shutdown", "shut down", "reboot", "restart",
              "stop", "uninstall", "send", "pay", "buy", "push", "merge", "overwrite", "drop",
              "terminate", "destroy", "purge", "transfer", "publish", "deploy"],
    "yes_words": ["yes", "yeah", "yep", "yup", "do it", "confirm", "go ahead", "affirmative"],
    "no_words": ["no", "nope", "cancel", "stop", "never mind", "abort", "don't"],
    "log_file": "logs/voice.jsonl",
}


def merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_config(path=HERE / "voice.json"):
    p = Path(path)
    if not p.is_file():
        return copy.deepcopy(DEFAULTS)
    try:
        return merge(DEFAULTS, json.loads(p.read_text(encoding="utf-8")))
    except ValueError as e:
        sys.exit(f"voice.json is not valid JSON: {e}")


def make_stt(cfg, log=print):
    s, eng = cfg["stt"], {"local": lambda: ve.LocalSTT(**s["local"]), "remote": lambda: ve.RemoteSTT(**s["remote"])}
    skip = set() if s["remote"]["url"] else {"remote"}  # no remote url = not set up, stay quiet about it
    return ve.Chain([eng[n]() for n in s["order"] if n in eng and n not in skip], cfg["fallback_cooldown_s"], log)


def make_tts(cfg, log=print):
    t = cfg["tts"]
    eng = {"kokoro_remote": lambda: ve.KokoroRemote(**t["kokoro_remote"]),
           "kokoro": lambda: ve.KokoroLocal(**t["kokoro"], base=str(HERE)),
           "piper": lambda: ve.Piper(t["piper"]["model"], base=str(HERE)), "sapi": ve.Sapi, "print": ve.PrintTTS}
    skip = set() if t["kokoro_remote"]["url"] else {"kokoro_remote"}
    return ve.Chain([eng[n]() for n in t["order"] if n in eng and n not in skip], cfg["fallback_cooldown_s"], log)


class Voice:
    def __init__(self, cfg, source, wake, recorder, stt, tts, player, jarvis, log_path=None):
        self.cfg, self.source, self.wake, self.rec = cfg, source, wake, recorder
        self.stt, self.tts, self.player, self.state = stt, tts, player, "idle"
        self.log_path, self.say_lock, self.spoken = log_path, threading.Lock(), []
        self.brain = Brain(cfg, jarvis, self.say, log=self.log)

    def log(self, event, **kw):
        if not self.log_path:
            return
        try:
            os.makedirs(os.path.dirname(self.log_path) or ".", exist_ok=True)
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps({"ts": round(time.time(), 2), "event": event, **kw}, default=str) + "\n")
        except OSError:
            pass

    def say(self, text):
        with self.say_lock:
            prev, self.state = self.state, "speaking"
            self.spoken.append(text)
            try:
                audio, _ = self.tts.call("synth", text)
                if audio is not None:
                    self.player.play(*audio)
            except ve.Unavailable as e:
                print(f"JARVIS (no voice: {e}): {text}", flush=True)
            finally:
                if self.source:
                    self.source.drain()  # don't hear ourselves
                if self.wake:
                    self.wake.reset()
                self.state = prev if prev != "speaking" else "idle"

    def view(self):
        return {"state": self.state, **self.brain.view(), "tts": self.tts.names(), "stt": self.stt.names()}

    def heard_audio(self, audio, follow=False):
        self.state = "thinking"
        try:
            text, eng = self.stt.call("transcribe", audio)
        except ve.Unavailable as e:
            self.state = "idle"
            self.say("My ears aren't working. Check the speech to text setup.")
            return {"error": str(e)}
        self.log("heard", text=text, stt=eng)
        try:
            return self.brain.answer(text) if follow else self.brain.hear(text)
        finally:
            self.state = "idle"

    def listen_once(self, follow=False):
        self.state = "listening"
        audio = self.rec.record(lambda: self.source.read(timeout=1.0))
        if audio is None:
            self.state = "idle"
            return {"timeout": True}
        return self.heard_audio(audio, follow)

    def on_wake(self):
        if self.cfg["wake"]["chime"]:
            self.player.play(*ve.chime())
            self.source.drain()  # the chime itself is not your command
        out = self.listen_once()
        # JARVIS just asked "yes or no?": listen once more without making you say "hey Jarvis" again
        for _ in range(self.cfg["wake"]["follow_ups"]):
            if not self.brain.view()["pending"]:
                break
            out = {**out, "follow_up": self.listen_once(follow=True)}
        return out

    def run(self, stop=None):
        stop, last, thr = stop or threading.Event(), 0.0, self.cfg["wake"]["threshold"]
        results = []
        while not stop.is_set():
            f = self.source.read(timeout=1.0)
            if f is None:
                if self.source.finished:
                    break
                continue
            if self.state != "idle":
                continue
            self.rec.idle(f)
            s = self.wake.score(f)
            if s >= thr and time.time() - last > self.cfg["wake"]["cooldown_s"]:
                self.log("wake", score=round(s, 3))
                results.append(self.on_wake())
                last = time.time()
                self.wake.reset()
        return results


def make_handler(voice, port):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, obj):
            b = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(b)

        def _ok_host(self):  # blocks DNS-rebinding pages
            if self.headers.get("Host") not in hosts:
                self._send(403, {"error": "bad host"})
                return False
            return True

        def do_GET(self):
            if not self._ok_host():
                return
            if self.path == "/health":
                return self._send(200, {"ok": True, "state": voice.state})
            if self.path == "/state":
                return self._send(200, voice.view())
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._ok_host():
                return
            if self.headers.get("X-Jarvis") != "1" or self.headers.get("Sec-Fetch-Site", "none") not in ("none", "same-origin"):
                return self._send(403, {"error": "missing X-Jarvis header"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n < 0 or n > 16384:
                return self._send(413, {"error": "too big"})
            try:
                b = json.loads(self.rfile.read(n) or b"{}")
                assert isinstance(b, dict)
            except (ValueError, AssertionError):
                return self._send(400, {"error": "bad json"})
            if self.path == "/confirm":
                return self._send(200, voice.brain.confirm(bool(b.get("yes"))))
            if self.path == "/text":
                return self._send(200, voice.brain.hear(str(b.get("text", ""))[:500]))
            if self.path == "/speak":
                threading.Thread(target=voice.say, args=(str(b.get("text", ""))[:1000],), daemon=True).start()
                return self._send(200, {"ok": True})
            self._send(404, {"error": "not found"})

    return H


def serve(voice, host, port):
    srv = ThreadingHTTPServer((host, port), make_handler(voice, port))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def check(cfg):
    import importlib.util as u
    ok = lambda b: "ready" if b else "MISSING"  # noqa: E731
    print("python:", sys.version.split()[0])
    for mod in ("numpy", "sounddevice", "openwakeword", "faster_whisper", "kokoro_onnx", "scipy"):
        print(f"  {mod:15}", ok(u.find_spec(mod)))
    try:
        print("wake model:", ve.find_wake_model(cfg["wake"]["model"]))
    except Exception as e:  # noqa: BLE001
        print("wake model: MISSING", e)
    k = cfg["tts"]["kokoro"]
    print("kokoro files:", ok(all((HERE / p).is_file() for p in (k["model"], k["voices"]))))
    print("piper voice:", ok((HERE / cfg["tts"]["piper"]["model"]).is_file()))
    print("windows voice (sapi):", ok(os.name == "nt"))
    print("JARVIS 5055:", "up" if not Jarvis(cfg["jarvis_url"], 2)._call("/api/state", None, 2).get("down") else "DOWN")
    for name, url in (("Remote STT", cfg["stt"]["remote"]["url"]), ("Remote TTS", cfg["tts"]["kokoro_remote"]["url"])):
        print(f"{name}:", url or "off (no url in voice.json)")


def type_loop(cfg, read=input, write=print):
    """Typed prompts to JARVIS through the same Brain as voice. Replies are printed. Ctrl+C or 'exit' quits."""
    brain = Brain(cfg, Jarvis(cfg["jarvis_url"]), lambda t: write(f"JARVIS: {t}"))
    write(f"Type to JARVIS ({cfg['jarvis_url']}). 'switch to local', 'switch to cloud', 'what model'. 'exit' quits.")
    while True:
        try:
            line = read("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if line.lower() in ("exit", "quit"):
            break
        if line:
            brain.hear(line[:500])


def main(argv=None):
    argv, cfg = sys.argv[1:] if argv is None else argv, load_config()
    if "--type" in argv:
        return type_loop(cfg)
    if ve is None:
        if "--check" in argv:
            print("python:", sys.version.split()[0])
        sys.exit(f"speech libraries aren't installed yet ({VE_ERROR}). Run install_voice.ps1 again, "
                 "or use: start_voice.cmd --type")
    if "--check" in argv:
        return check(cfg)
    if "--devices" in argv:
        import sounddevice as sd
        return print(sd.query_devices())
    tts, stt = make_tts(cfg), make_stt(cfg)
    if "--say" in argv:
        v = Voice(cfg, None, None, None, stt, tts, ve.Player(), Jarvis(cfg["jarvis_url"]))
        return v.say(" ".join(argv[argv.index("--say") + 1:]) or "JARVIS voice online.")
    if "--wake-test" in argv:
        mic, w, end = ve.Mic(cfg["mic"]["device"]), ve.Wake(cfg["wake"]["model"]), time.time() + 15
        print("say 'hey Jarvis' a few times...")
        while time.time() < end:
            f = mic.read()
            if f is not None and (s := w.score(f)) > 0.1:
                print(f"score {s:.2f}", "WAKE" if s >= cfg["wake"]["threshold"] else "")
        return mic.close()
    src = wake = None
    if "--no-mic" not in argv:
        try:
            src, wake = ve.Mic(cfg["mic"]["device"]), ve.Wake(cfg["wake"]["model"], cfg["wake"]["threshold"])
        except Exception as e:  # noqa: BLE001 - keep the http side up so the HUD can show it
            print(f"[voice] mic or wake word not ready ({e}). Running without ears. Fix it, then restart.")
            src = wake = None
    voice = Voice(cfg, src, wake, ve.Recorder(**cfg["record"]), stt, tts, ve.Player(), Jarvis(cfg["jarvis_url"]),
                  log_path=str(HERE / cfg["log_file"]))
    host, port = cfg["listen"]["host"], cfg["listen"]["port"]
    if host not in ("127.0.0.1", "localhost"):
        sys.exit("voice server only binds to 127.0.0.1. JARVIS (5055) is the door.")
    serve(voice, host, port)
    threading.Thread(target=stt.warm, daemon=True).start()  # load whisper now, not on your first command
    print(f"JARVIS voice on http://{host}:{port}  stt={stt.names()} tts={tts.names()}  -> {cfg['jarvis_url']}")
    try:
        if src:
            print("say 'hey Jarvis'...  (Ctrl+C to stop)")
            voice.run()
        else:
            threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        if src:
            src.close()


if __name__ == "__main__":
    main()
