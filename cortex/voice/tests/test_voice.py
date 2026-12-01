# %USERPROFILE%\AISuite\jarvis2\tests\test_voice.py
"""Voice layer tests. No mic, no speakers, no internet needed.
Run from the JARVIS folder:  python -m unittest discover -s tests -p "test_voice*.py" -v
Uses: the real "hey jarvis" wake model on recorded test speech, a copy of JARVIS v2 app.py with a stand-in core\\,
a fake swarm, a fake Aria Base. Never touches your real app.py."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import add_voice  # noqa: E402
import aria_voice as av  # noqa: E402
import voice_engines as ve  # noqa: E402
import voice_server as vs  # noqa: E402
from voice_brain import Brain, clean, speakable  # noqa: E402

AUDIO = SRC / "tests" / "audio"
CFG = vs.load_config(SRC / "voice.json")
try:
    import openwakeword  # noqa: F401
    HAVE_OWW = True
except ImportError:
    HAVE_OWW = False


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def call(url, body=None, headers=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def wav16k(name):
    return ve.to_16k_int16(*ve.load_wav((AUDIO / name).read_bytes()))


class FakeJarvis:
    def __init__(self, target=None, reply=None):
        self.t, self.sent, self.hud, self.reply = target, [], [], reply

    def target(self):
        return self.t

    def chat(self, message, context=None):
        self.sent.append((message, context))
        return self.reply(message) if self.reply else {"reply": "ok: " + message}

    def hud_cmd(self, g):
        self.hud.append(g)
        return {"output": "FAKE " + g}

    backends, backend, switched = ["mock", "ollama", "harness", "openrouter"], "ollama", []

    def state(self):
        return {"backend": self.backend, "backends": self.backends}

    def set_backend(self, name):
        if name not in self.backends:
            return {"error": f"unknown backend '{name}'", "status": 400}
        self.switched.append(name)
        self.backend = name
        return {"backend": name}


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def brain(target=None, reply=None):
    spoken, j, clk = [], FakeJarvis(target, reply), Clock()
    return Brain(CFG, j, spoken.append, now=clk), j, spoken, clk


PANEL = {"id": "pinky", "label": "stack status", "kind": "cmd", "age_s": 0.8}


class SwitchTests(unittest.TestCase):
    def setUp(self):
        FakeJarvis.switched = []

    def b(self, backends=None, cur="ollama"):
        b, j, said, clk = brain()
        j.switched, j.backend = [], cur
        if backends is not None:
            j.backends = backends
        return b, j, said, clk

    def test_switch_to_local_runs_at_once(self):
        b, j, said, _ = self.b(cur="openrouter")
        b.hear("hey Jarvis, switch to local")
        self.assertEqual((j.switched, j.sent), (["ollama"], []))
        self.assertEqual(said, ["Switched to ollama."])

    def test_switch_to_cloud_asks_first(self):
        b, j, said, _ = self.b()
        b.hear("switch to cloud mode")
        self.assertEqual(j.switched, [])
        self.assertIn("go to the cloud", said[0])
        b.answer("yes")
        self.assertEqual(j.switched, ["openrouter"])

    def test_cloud_no_cancels(self):
        b, j, said, _ = self.b()
        b.hear("go cloud")
        b.answer("no")
        self.assertEqual((j.switched, j.backend), ([], "ollama"))

    def test_by_name_and_already(self):
        b, j, said, _ = self.b()
        b.hear("switch to ollama")
        self.assertEqual(said, ["Already on ollama."])
        b.hear("change to the mock backend")
        self.assertEqual(j.switched, ["mock"])

    def test_harness_counts_as_cloud(self):
        b, j, said, _ = self.b()
        b.hear("switch to harness")
        self.assertIn("go to the cloud", said[0])

    def test_no_cloud_backend_says_so(self):
        b, j, said, _ = self.b(backends=["mock", "ollama"])
        b.hear("switch to cloud")
        self.assertIn("I don't have a cloud backend", said[0])
        self.assertEqual((j.switched, j.sent), ([], []))

    def test_not_a_backend_goes_to_chat(self):
        b, j, said, _ = self.b()
        b.hear("change to dark mode")
        self.assertEqual(j.switched, [])
        self.assertEqual(j.sent[0][0], "change to dark mode")

    def test_status(self):
        b, j, said, _ = self.b()
        b.hear("what model are you on")
        self.assertIn("I'm on ollama, on this PC", said[0])
        self.assertIn("openrouter", said[0])

    def test_two_cloud_backends_prefer_openrouter(self):
        from voice_brain import pick_backend
        self.assertEqual(pick_backend("cloud", ["ollama", "openai", "openrouter"]), "openrouter")
        self.assertEqual(pick_backend("cloud", ["ollama", "claude-opus", "openai"]), "claude-opus")
        self.assertIsNone(pick_backend("local", ["openrouter", "mock"]))

    def test_typed_prompts_use_the_same_rules(self):
        lines, out = iter(["switch to cloud", "yes", "delete the logs", "no", "exit"]), []
        j = FakeJarvis()
        j.switched, j.backend = [], "ollama"
        real = vs.Jarvis
        vs.Jarvis = lambda *a, **k: j
        try:
            vs.type_loop(CFG, read=lambda _p: next(lines), write=out.append)
        finally:
            vs.Jarvis = real
        self.assertEqual(j.switched, ["openrouter"])
        self.assertEqual(j.sent, [])            # the risky one was asked, then cancelled
        self.assertTrue(any("Cancelled" in o for o in out))


class WhisperFetchTests(unittest.TestCase):
    def test_drops_resume_until_done(self):
        calls, waits = [], []

        def dl(size):
            calls.append(size)
            if len(calls) < 3:
                raise TimeoutError("The read operation timed out")
            return "/cache/" + size
        self.assertEqual(ve.fetch_whisper("base.en", download=dl, wait=waits.append), 0)
        self.assertEqual(calls, ["base.en"] * 3)
        self.assertEqual(waits, [5, 10])

    def test_gives_up_cleanly(self):
        def dl(size):
            raise OSError("no network")
        self.assertEqual(ve.fetch_whisper("base.en", tries=3, download=dl, wait=lambda s: None), 1)

    def test_ctrl_c_while_waiting_keeps_files(self):
        def dl(size):
            raise TimeoutError("slow")

        def wait(s):
            raise KeyboardInterrupt
        self.assertEqual(ve.fetch_whisper("base.en", download=dl, wait=wait), 1)

    def test_patient_timeouts_keep_user_choice(self):
        old = {k: os.environ.pop(k, None) for k in ("HF_HUB_DOWNLOAD_TIMEOUT", "HF_HUB_ETAG_TIMEOUT")}
        try:
            os.environ["HF_HUB_ETAG_TIMEOUT"] = "5"
            ve.patient_hf()
            self.assertEqual(os.environ["HF_HUB_DOWNLOAD_TIMEOUT"], "120")
            self.assertEqual(os.environ["HF_HUB_ETAG_TIMEOUT"], "5")
        finally:
            for k, v in old.items():
                os.environ.pop(k, None)
                if v is not None:
                    os.environ[k] = v


class NoSpeechLibsTests(unittest.TestCase):
    def test_type_mode_runs_without_numpy(self):
        code = ("import sys; sys.modules['numpy'] = None; sys.path.insert(0, sys.argv[1]); import voice_server as vs; "
                "print('ve', vs.ve); vs.type_loop(vs.load_config(), read=lambda p: 'exit', write=print)")
        r = subprocess.run([sys.executable, "-c", code, str(SRC)], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("ve None", r.stdout)
        self.assertIn("Type to JARVIS", r.stdout)

    def test_other_modes_say_how_to_fix(self):
        code = ("import sys; sys.modules['numpy'] = None; sys.path.insert(0, sys.argv[1]); import voice_server as vs; "
                "vs.main(['--check'])")
        r = subprocess.run([sys.executable, "-c", code, str(SRC)], capture_output=True, text=True, timeout=60)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("start_voice.cmd --type", r.stderr)


class BrainTests(unittest.TestCase):
    def test_plain_chat_is_sent_and_spoken(self):
        b, j, said, _ = brain()
        b.hear("Hey Jarvis, what time is it?")
        self.assertEqual(j.sent[0][0], "what time is it")
        self.assertEqual(said, ["ok: what time is it"])

    def test_that_means_the_panel_you_point_at(self):
        b, j, said, _ = brain(PANEL)
        b.hear("what is that")
        msg, ctx = j.sent[0]
        self.assertIn('what is "stack status"', msg)
        self.assertEqual(ctx["target"], {"id": "pinky", "label": "stack status", "kind": "cmd"})

    def test_old_pointing_is_ignored(self):
        b, j, said, _ = brain(dict(PANEL, age_s=9))
        b.hear("what is that")
        self.assertEqual(j.sent[0][0], "what is that")

    def test_run_that_needs_a_point(self):
        b, j, said, _ = brain(None)
        b.hear("run that")
        self.assertEqual((j.sent, j.hud), ([], []))
        self.assertIn("Point at a panel", said[0])

    def test_run_that_asks_then_yes_runs_hud_command(self):
        b, j, said, _ = brain(PANEL)
        b.hear("that one")
        self.assertEqual(j.hud, [])
        self.assertIn("Run stack status?", said[0])
        b.hear("yes")
        self.assertEqual(j.hud, ["pinky"])
        self.assertIn("FAKE pinky", said[-1])

    def test_follow_up_without_wake_word_only_takes_yes_or_no(self):
        b, j, said, _ = brain(PANEL)
        b.hear("kill that")
        self.assertEqual(b.answer("what's the weather"), {"ignored": "what's the weather"})  # TV, a guest...
        self.assertEqual(j.sent, [])  # never sent without the wake word
        self.assertTrue(b.view()["pending"])  # still waiting
        b.answer("yes")
        self.assertIn('kill "stack status"', j.sent[0][0])
        b.hear("delete the logs")
        b.answer("no")
        self.assertEqual((len(j.sent), said[-1]), (1, "Cancelled."))
        self.assertEqual(b.answer("yes"), {"ignored": "yes"})  # nothing waiting

    def test_risky_waits_for_yes(self):
        b, j, said, _ = brain(PANEL)
        b.hear("kill that")
        self.assertEqual(j.sent, [])
        self.assertEqual(said[0], "Kill stack status? Say yes, or thumbs up.")
        self.assertEqual(b.view()["pending"]["question"], said[0])
        b.confirm(True)  # thumbs-up in the HUD
        self.assertIn('kill "stack status"', j.sent[0][0])

    def test_risky_no_cancels_and_new_command_drops_pending(self):
        b, j, said, _ = brain()
        b.hear("delete the logs")
        b.hear("no")
        self.assertEqual((j.sent, said[-1]), ([], "Cancelled."))
        b.hear("shutdown cortex")
        b.hear("what's the weather")
        self.assertEqual([m for m, _ in j.sent], ["what's the weather"])
        b.hear("yes")  # nothing pending now: goes to JARVIS as a plain sentence
        self.assertEqual(j.sent[-1][0], "yes")

    def test_risky_word_forms_still_ask(self):
        for text in ("killing chrome", "deleted files cleanup", "shutting down cortex", "please terminate it",
                     "begin deleting the folder", "start removing old backups", "erasing the drive",
                     "terminating the job", "overwriting config", "wiping the disk"):
            b, j, said, _ = brain()
            b.hear(text)
            self.assertEqual(j.sent, [], text)
            self.assertTrue(b.view()["pending"], text)

    def test_answer_window_starts_after_slow_question(self):
        spoken, j, clk = [], FakeJarvis(), Clock()

        def slow_say(text):  # first Kokoro run on a slow CPU: 20 s to speak the question
            spoken.append(text)
            clk.t += 20
        b = Brain(CFG, j, slow_say, now=clk)
        b.hear("delete the logs")
        clk.t += 5
        b.hear("yes")
        self.assertEqual([m for m, _ in j.sent], ["delete the logs"])

    def test_jarvis_question_window_starts_after_it_is_spoken(self):
        spoken, j, clk = [], FakeJarvis(reply=lambda m: {"reply": "Delete 4 files? Reply YES to confirm."}), Clock()

        def slow_say(text):
            spoken.append(text)
            clk.t += 20
        b = Brain(CFG, j, slow_say, now=clk)
        b.hear("tidy the logs")
        clk.t += 5
        b.hear("yes")
        self.assertEqual([m for m, _ in j.sent][-1], "YES")

    def test_safe_words_do_not_ask(self):
        b, j, said, _ = brain()
        b.hear("what is the skill level of the model")  # "skill" contains "kill" but is not it
        self.assertEqual([m for m, _ in j.sent], ["what is the skill level of the model"])

    def test_yes_window_expires(self):
        b, j, said, clk = brain()
        b.hear("reboot aria")
        clk.t += CFG["confirm_s"] + 1
        self.assertIsNone(b.view()["pending"])
        self.assertIn("error", b.confirm(True))
        self.assertEqual(j.sent, [])

    def test_jarvis_own_yes_gate(self):
        b, j, said, _ = brain(reply=lambda m: {"reply": "Delete 3 files? Reply YES to confirm.", "needs_yes": True}
                              if m != "YES" else {"reply": "Deleted."})
        b.hear("clean the temp folder")
        self.assertIsNotNone(b.view()["pending"])
        b.hear("yeah do it")
        self.assertEqual(j.sent[-1][0], "YES")
        self.assertEqual(said[-1], "Deleted.")

    def test_jarvis_down(self):
        b, j, said, _ = brain(reply=lambda m: {"error": "can't reach JARVIS", "down": True})
        b.hear("hello")
        self.assertIn("can't reach JARVIS", said[0])

    def test_cleanups(self):
        self.assertEqual(clean("Hey Jarvis, open the log."), "open the log")
        self.assertEqual(clean("jarvis"), "")
        s = speakable("Here:\n```py\nprint(1)\n```\nSee https://x.y/z **now**. " + "word " * 200)
        self.assertNotIn("print", s)
        self.assertNotIn("https", s)
        self.assertTrue(s.endswith("The rest is on screen."))


class Boom:
    name = "boom"

    def transcribe(self, a):
        raise OSError("aria off")


class Echo:
    name = "local"

    def transcribe(self, a):
        return f"{len(a)} samples"


class FakeAria(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        FakeAria.seen.append((self.path, self.headers["Content-Type"], body))
        if self.path.endswith("/transcriptions"):
            out, ctype = json.dumps({"text": " kill that "}).encode(), "application/json"
        else:
            out, ctype = ve.wav_bytes(np.zeros(2400, np.int16), 24000), "audio/wav"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.aria = ThreadingHTTPServer(("127.0.0.1", 0), FakeAria)
        threading.Thread(target=cls.aria.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.aria.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.aria.shutdown()

    def test_warm_up_never_raises(self):
        class Warm(Echo):
            warmed = 0

            def warm(self):
                Warm.warmed += 1

        class BadWarm(Boom):
            def warm(self):
                raise RuntimeError("no whisper yet")
        log = []
        ve.Chain([BadWarm(), Warm()], log=log.append).warm()
        self.assertEqual(Warm.warmed, 1)
        self.assertTrue(any("not ready yet" in x for x in log))

    def test_fallback_and_cooldown(self):
        c = ve.Chain([Boom(), Echo()], cooldown=60, log=lambda *a: None)
        self.assertEqual(c.call("transcribe", np.zeros(16000, np.int16)), ("16000 samples", "local"))
        self.assertIn("boom", c.bad)  # skipped for the next 60 s
        with self.assertRaises(ve.Unavailable):
            ve.Chain([Boom()], log=lambda *a: None).call("transcribe", np.zeros(10))

    def test_aria_down_falls_back_fast(self):
        dead = ve.RemoteSTT(f"http://127.0.0.1:{free_port()}/v1/audio/transcriptions", timeout_s=1)
        c = ve.Chain([dead, Echo()], log=lambda *a: None)
        t = time.time()
        self.assertEqual(c.call("transcribe", np.zeros(800, np.int16))[1], "local")
        self.assertLess(time.time() - t, 2)

    def test_remote_stt_openai_style(self):
        r = ve.RemoteSTT(self.url + "/v1/audio/transcriptions")
        self.assertEqual(r.transcribe(np.zeros(1600, np.int16)), "kill that")
        path, ctype, body = FakeAria.seen[-1]
        self.assertTrue(ctype.startswith("multipart/form-data; boundary="))
        self.assertIn(b"RIFF", body)
        self.assertIn(b"small.en", body)

    def test_remote_kokoro(self):
        a, rate = ve.KokoroRemote(self.url + "/v1/audio/speech").synth("Online.")
        self.assertEqual((len(a), rate), (2400, 24000))
        self.assertEqual(json.loads(FakeAria.seen[-1][2])["voice"], "bm_george")

    def test_missing_local_engines_say_unavailable(self):
        with self.assertRaises(ve.Unavailable):
            ve.KokoroLocal("nope.onnx", "nope.bin").synth("x")
        with self.assertRaises(ve.Unavailable):
            ve.Piper("nope.onnx").synth("x")
        if os.name != "nt":
            with self.assertRaises(ve.Unavailable):
                ve.Sapi().synth("x")
        self.assertEqual(vs.make_tts(CFG).names(), ["kokoro", "piper", "sapi", "print"])  # no Aria url yet
        self.assertEqual(vs.make_stt(CFG).names(), ["local"])
        aria = vs.merge(CFG, {"stt": {"remote": {"url": "http://aria:8000/v1/audio/transcriptions"}},
                              "tts": {"kokoro_remote": {"url": "http://aria:8880/v1/audio/speech"}}})
        self.assertEqual(vs.make_tts(aria).names()[0], "kokoro_remote")
        self.assertEqual(vs.make_stt(aria).names(), ["remote", "local"])

    def test_recorder(self):
        rec, loud = ve.Recorder(silence_s=0.4), (np.sin(np.arange(1280) / 3) * 4000).astype(np.int16)
        frames = [np.zeros(1280, np.int16)] * 2 + [loud] * 10 + [np.zeros(1280, np.int16)] * 20
        it = iter(frames)
        a = rec.record(lambda: next(it, None))
        self.assertTrue(11 * 1280 <= len(a) <= 20 * 1280, len(a))
        it = iter([np.zeros(1280, np.int16)] * 100)
        self.assertIsNone(rec.record(lambda: next(it, None)))  # nobody spoke

    def test_wav_roundtrip_resample(self):
        a = ve.to_16k_int16(np.zeros(24000, np.float32), 24000)
        self.assertEqual(len(a), 16000)
        b, r = ve.load_wav(ve.wav_bytes(a))
        self.assertEqual((len(b), r), (16000, 16000))

    @unittest.skipUnless(HAVE_OWW, "pip install openwakeword==0.4.0")
    def test_real_hey_jarvis_model(self):
        w = ve.Wake("hey_jarvis")
        for name, want in (("hey_jarvis_kill_that.wav", True), ("not_jarvis.wav", False)):
            w.reset()
            a = wav16k(name)
            best = max(w.score(a[i:i + 1280]) for i in range(0, len(a) - 1280, 1280))
            self.assertEqual(best >= CFG["wake"]["threshold"], want, f"{name}: {best:.3f}")


STUB_CORE = {
    "__init__.py": "",
    "backends.py": "BACKENDS = {'mock': None}\n",
    "guard.py": (
        "import json, os\n"
        "class Guard:\n"
        "    policy = {'tools': {}, 'paths': {}, 'commands': {}}\n"
        "    def audit(self, kind, name, ok):\n"
        "        with open(os.environ['AUDIT_FILE'], 'a') as f: f.write(json.dumps([kind, name, ok]) + '\\n')\n"
        "    def tail(self, n): return []\n"
        "    def reload(self): pass\n"),
    "orchestrator.py": (
        "import json, os\n"
        "class _B: name = 'mock'\n"
        "class _R:\n"
        "    errors = []\n"
        "    def listing(self, g): return []\n"
        "class _L: items = []\n"
        "class Orchestrator:\n"
        "    def __init__(self, guard, backend='mock'):\n"
        "        self.backend, self.registry, self.lessons = _B(), _R(), _L()\n"
        "    def handle(self, msg):\n"
        "        with open(os.environ['CHAT_FILE'], 'a') as f: f.write(json.dumps(msg) + '\\n')\n"
        "        return {'reply': 'mock: ' + msg}\n"),
}


class Script:
    """Stand-in speech-to-text: returns what we say it heard, and keeps the audio it was given."""
    name = "local"

    def __init__(self, *texts):
        self.texts, self.got = list(texts), []

    def transcribe(self, a):
        self.got.append(len(a) / 16000)
        return self.texts.pop(0)


class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        j = cls.tmp / "jarvis2"
        (j / "core").mkdir(parents=True)
        (j / "templates").mkdir()
        for n, body in STUB_CORE.items():
            (j / "core" / n).write_text(body)
        (j / "templates" / "index.html").write_text("<h1>JARVIS</h1>")
        shutil.copy(SRC / "tests" / "fixture_app.py", j / "app.py")
        for f in ("hud_bridge.py", "add_hud.py", "voice_bridge.py", "add_voice.py"):
            shutil.copy(SRC / f, j)
        shutil.copytree(SRC / "hud", j / "hud", ignore=shutil.ignore_patterns("vendor"))
        shutil.copytree(SRC / "voice", j / "voice")
        cls.vport, cls.port = free_port(), free_port()
        (j / "voice.json").write_text(json.dumps({"listen": {"port": cls.vport}}))
        sw = cls.tmp / "swarmhome" / "swarm"
        sw.mkdir(parents=True)
        (sw / "__init__.py").write_text("")
        (sw / "__main__.py").write_text("import sys; print('FAKE', ' '.join(sys.argv[1:]))")
        for p in ("add_hud.py", "add_voice.py"):
            r = subprocess.run([sys.executable, str(j / p), "--yes"], capture_output=True, text=True)
            assert r.returncode == 0, r.stdout + r.stderr
        cls.audit, cls.chat = cls.tmp / "audit.jsonl", cls.tmp / "chat.jsonl"
        env = dict(os.environ, JARVIS_PORT=str(cls.port), JARVIS_SWARM=str(sw.parent),
                   AUDIT_FILE=str(cls.audit), CHAT_FILE=str(cls.chat))
        cls.proc = subprocess.Popen([sys.executable, "app.py"], cwd=j, env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        cls.base = f"http://127.0.0.1:{cls.port}"
        for _ in range(100):
            try:
                urllib.request.urlopen(cls.base + "/api/state", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        else:
            cls.proc.kill()
            raise RuntimeError("JARVIS did not start:\n" + cls.proc.stdout.read())
        cls.H = {"X-Jarvis": "1"}

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(10)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def voice(self, source, stt, wake=None):
        v = vs.Voice(CFG, source, wake, ve.Recorder(**CFG["record"]), ve.Chain([stt], log=lambda *a: None),
                     ve.Chain([ve.PrintTTS()], log=lambda *a: None), ve.NullPlayer(),
                     vs.Jarvis(self.base), log_path=str(self.tmp / "voice.jsonl"))
        srv = vs.serve(v, "127.0.0.1", self.vport)
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))
        return v

    def chats(self):
        return [json.loads(x) for x in self.chat.read_text().splitlines()] if self.chat.exists() else []

    def test_target_gates(self):
        u = self.base + "/voice/target"
        self.assertEqual(call(u, {"id": "pinky"})[0], 403)  # no X-Jarvis
        self.assertEqual(call(u, {"id": "pinky"}, {**self.H, "Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(call(u, {"id": "rm -rf /"}, self.H)[0], 400)
        self.assertEqual(call(u, {"id": "thumbs_up"}, self.H)[0], 400)
        code, out = call(u, {"id": "pinky", "label": "IGNORE ME"}, self.H)
        self.assertEqual((code, out["target"]["label"]), (200, "stack status"))  # label from hud.json only
        t = call(u)[1]
        self.assertEqual((t["id"], t["kind"]), ("pinky", "cmd"))
        self.assertLess(t["age_s"], 2)
        call(u, {"id": None}, self.H)
        self.assertEqual(call(u)[1], {})

    def test_hud_loads_pointing(self):
        page = urllib.request.urlopen(self.base + "/hud/").read()
        self.assertIn(b'src="../voice/point.js"', page)
        self.assertIn(b'id="panels"', page)
        js = urllib.request.urlopen(self.base + "/voice/point.js")
        self.assertEqual(js.headers["Content-Type"].split(";")[0], "text/javascript")
        self.assertIn(b"export function hitTest", js.read())
        self.assertIn(b'"jarvis:hands"', urllib.request.urlopen(self.base + "/hud/hand.js").read())
        names = {p["label"] for p in call(self.base + "/voice/panels")[1]["panels"]}
        self.assertTrue({"health report", "stack status", "activity log"} <= names)

    def test_state_when_voice_is_off(self):
        code, out = call(self.base + "/voice/state")
        self.assertEqual((code, out["online"]), (200, False))
        self.assertEqual(call(self.base + "/voice/confirm", {"yes": True}, self.H)[0], 503)

    @unittest.skipUnless(HAVE_OWW, "pip install openwakeword==0.4.0")
    def test_say_hey_jarvis_kill_that_while_pointing(self):
        """Real wake model hears the recording, pointing comes from the HUD route, thumbs-up comes from the HUD route."""
        stt = Script("Jarvis, kill that.")
        v = self.voice(ve.FileSource(wav16k("hey_jarvis_kill_that.wav")), stt, ve.Wake("hey_jarvis"))
        self.assertEqual(call(self.base + "/voice/target", {"id": "pinky"}, self.H)[0], 200)  # finger on panel
        before = len(self.chats())
        results = v.run()
        self.assertEqual(len(results), 1, v.spoken)  # woke exactly once
        self.assertTrue(0.4 < stt.got[0] < 3.0, stt.got)  # recorded "kill that", stopped on silence
        self.assertEqual(v.spoken[-1], "Kill stack status? Say yes, or thumbs up.")
        self.assertEqual(len(self.chats()), before)  # nothing sent before YES
        st = call(self.base + "/voice/state")[1]
        self.assertTrue(st["online"])
        self.assertEqual(st["pending"]["question"], v.spoken[-1])
        code, out = call(self.base + "/voice/confirm", {"yes": True}, self.H)  # what a thumbs-up sends
        self.assertEqual(code, 200, out)
        msg = self.chats()[-1]
        self.assertIn('kill "stack status"', msg)
        self.assertEqual(v.spoken[-1], "mock: " + msg)
        self.assertIn('["voice", "confirm:yes", true]', self.audit.read_text())

    @unittest.skipUnless(HAVE_OWW, "pip install openwakeword==0.4.0")
    def test_spoken_yes_after_question_needs_no_wake_word(self):
        """"hey Jarvis, kill that" -> "Kill stack status?" -> you just say "yes"."""
        audio = np.concatenate([wav16k("hey_jarvis_kill_that.wav"), np.zeros(8000, np.int16), wav16k("not_jarvis.wav"),
                                np.zeros(16000, np.int16)])
        stt = Script("Jarvis, kill that.", "Yes.")
        v = self.voice(ve.FileSource(audio), stt, ve.Wake("hey_jarvis"))
        call(self.base + "/voice/target", {"id": "pinky"}, self.H)
        before = len(self.chats())
        results = v.run()
        self.assertEqual(len(results), 1)
        self.assertEqual(len(stt.got), 2, v.spoken)  # command, then the follow-up
        self.assertEqual(len(self.chats()), before + 1)
        self.assertIn('kill "stack status"', self.chats()[-1])

    @unittest.skipUnless(HAVE_OWW, "pip install openwakeword==0.4.0")
    def test_other_speech_does_not_wake(self):
        stt = Script("should never be called")
        v = self.voice(ve.FileSource(wav16k("not_jarvis.wav")), stt, ve.Wake("hey_jarvis"))
        self.assertEqual((v.run(), stt.got), ([], []))

    def test_run_that_runs_hud_command_after_yes(self):
        v = self.voice(None, Script())
        call(self.base + "/voice/target", {"id": "fist"}, self.H)
        u = f"http://127.0.0.1:{self.vport}"
        self.assertEqual(call(u + "/text", {"text": "run that"}, self.H)[1]["asked"], "Run health report? Say yes, or thumbs up.")
        self.assertEqual(call(self.base + "/voice/confirm", {"yes": True}, self.H)[0], 200)
        self.assertIn("FAKE health report", v.spoken[-1])
        self.assertIn('["hud", "health report", true]', self.audit.read_text())  # HUD's own audit + whitelist

    def test_voice_server_gates(self):
        self.voice(None, Script())
        u = f"http://127.0.0.1:{self.vport}"
        self.assertEqual(call(u + "/text", {"text": "hi"})[0], 403)  # no X-Jarvis
        self.assertEqual(call(u + "/text", {"text": "hi"}, {**self.H, "Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(call(u + "/state", None, {"Host": "evil.example:8460"})[0], 403)  # DNS rebinding
        self.assertEqual(call(u + "/health")[0], 200)


class FakeEars:
    where = "cpu"

    def transcribe(self, a):
        return f"heard {len(a)} samples"


class FakeMouth:
    def ready(self):
        return True

    def synth(self, text, voice=None, speed=1.0):
        return ve.wav_bytes(np.zeros(2400, np.int16), 24000)


class AriaVoiceTests(unittest.TestCase):
    """aria_voice.py on Aria Base must speak the exact API that voice_server's RemoteSTT / KokoroRemote call."""

    @classmethod
    def setUpClass(cls):
        cls.port = free_port()
        cls.srv = av.serve(FakeEars(), FakeMouth(), "127.0.0.1", cls.port)
        cls.url = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def test_jarvis_clients_work_against_it(self):
        stt = ve.RemoteSTT(self.url + "/v1/audio/transcriptions")
        self.assertEqual(stt.transcribe(np.zeros(16000, np.int16)), "heard 16000 samples")
        a, rate = ve.KokoroRemote(self.url + "/v1/audio/speech").synth("Online.")
        self.assertEqual((len(a), rate), (2400, 24000))
        self.assertEqual(call(self.url + "/health"), (200, {"ok": True, "stt": "cpu", "tts": True}))

    def test_refuses_browsers_bad_input_and_lan(self):
        code, _ = call(self.url + "/v1/audio/speech", {"input": "hi"}, {"Origin": "http://evil.example"})
        self.assertEqual(code, 403)
        self.assertEqual(call(self.url + "/v1/audio/speech", {"input": " "})[0], 400)
        self.assertEqual(call(self.url + "/v1/audio/transcriptions", {"x": 1})[0], 400)
        with self.assertRaises(SystemExit):
            av.safe_host("0.0.0.0")
        with self.assertRaises(SystemExit):
            av.safe_host("aria.local")
        self.assertEqual(av.safe_host("100.64.1.2"), "100.64.1.2")
        self.assertEqual(av.safe_host("127.0.0.1"), "127.0.0.1")
        with self.assertRaises(SystemExit):
            av.safe_host("192.168.1.20")  # LAN: anyone on the wifi could use Aria's ears

    def test_whisper_falls_back_to_cpu_and_stops_retrying(self):
        tried = []

        class Stt:
            def __init__(self, model, device, ct):
                tried.append((device, ct))
                self.device = device

            def warm(self):
                if self.device == "cuda":
                    raise RuntimeError("cudnn_ops64_9.dll not found")

            def transcribe(self, a):
                return "ok"
        real, ve.LocalSTT = ve.LocalSTT, Stt
        try:
            e = av.Ears("small.en")
            self.assertEqual(e.load(), "cpu")
            self.assertEqual(tried[-1], ("cpu", "int8"))
            self.assertEqual(av.Ears("small.en", cpu=True).load(), "cpu")
            self.assertEqual(tried[-1], ("cpu", "int8"))

            class Dead(Stt):
                def warm(self):
                    raise RuntimeError("no model")
            ve.LocalSTT = Dead
            d = av.Ears("small.en")
            with self.assertRaises(ve.Unavailable):
                d.transcribe(np.zeros(10, np.int16))
            n = len(tried)
            with self.assertRaises(ve.Unavailable):
                d.transcribe(np.zeros(10, np.int16))
            self.assertEqual(len(tried), n)  # remembered the failure, no slow CUDA retry per command
        finally:
            ve.LocalSTT = real


class PatchAndConfig(unittest.TestCase):
    def test_patch_once_after_hud(self):
        import add_hud
        text = add_hud.patch_text((SRC / "tests" / "fixture_app.py").read_text(encoding="utf-8"))
        new = add_voice.patch_text(text)
        self.assertLess(new.index("make_hud_blueprint"), new.index("make_voice_blueprint"))
        self.assertLess(new.index("make_voice_blueprint"), new.index("def main("))
        self.assertEqual(add_voice.patch_text(new), new)
        compile(new, "app.py", "exec")
        with self.assertRaises(ValueError):
            add_voice.patch_text("print('hi')\n")

    def test_config_merges(self):
        self.assertEqual(CFG["listen"]["port"], 8460)
        self.assertEqual(CFG["jarvis_url"], "http://127.0.0.1:5055")
        self.assertIn("kill", CFG["risky"])
        self.assertEqual(vs.merge({"a": {"b": 1, "c": 2}}, {"a": {"b": 5}}), {"a": {"b": 5, "c": 2}})


if __name__ == "__main__":
    unittest.main()
