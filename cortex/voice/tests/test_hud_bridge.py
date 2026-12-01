# %USERPROFILE%\AISuite\jarvis2\tests\test_hud_bridge.py
"""End-to-end: patch a copy of JARVIS app.py, start it as a real server, hit /hud/.
Run from the JARVIS folder:  python -m unittest discover -s tests -p "test_hud*.py" -v
Uses a stand-in core\\ (Guard/Orchestrator) and a fake swarm. Never touches your real app.py."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import add_hud  # noqa: E402

STUB_CORE = {
    "__init__.py": "",
    "backends.py": "BACKENDS = {'mock': None}\n",
    "guard.py": (
        "import json, os\n"
        "class Guard:\n"
        "    policy = {'tools': {}, 'paths': {}, 'commands': {}}\n"
        "    def audit(self, kind, name, ok):\n"
        "        with open(os.environ['AUDIT_FILE'], 'a') as f:\n"
        "            f.write(json.dumps([kind, name, ok]) + '\\n')\n"
        "    def tail(self, n): return []\n"
        "    def reload(self): pass\n"),
    "orchestrator.py": (
        "class _B: name = 'mock'\n"
        "class _R:\n"
        "    errors = []\n"
        "    def listing(self, g): return []\n"
        "class _L: items = []\n"
        "class Orchestrator:\n"
        "    def __init__(self, guard, backend='mock'):\n"
        "        self.backend, self.registry, self.lessons = _B(), _R(), _L()\n"
        "    def handle(self, msg): return {'reply': 'mock: ' + msg}\n"),
}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def call(url, body=None, headers=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


class Patcher(unittest.TestCase):
    def test_inserts_above_main_once(self):
        text = (SRC / "tests" / "fixture_app.py").read_text(encoding="utf-8")
        new = add_hud.patch_text(text)
        self.assertIn("make_hud_blueprint", new)
        self.assertLess(new.index("register_blueprint"), new.index("def main("))
        self.assertGreater(new.index("register_blueprint"), new.index("guard = Guard()"))
        self.assertEqual(add_hud.patch_text(new), new)  # second run changes nothing
        compile(new, "app.py", "exec")

    def test_refuses_non_jarvis(self):
        with self.assertRaises(ValueError):
            add_hud.patch_text("print('hi')\n")


class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        j = cls.tmp / "jarvis2"
        (j / "core").mkdir(parents=True)
        (j / "templates").mkdir()
        for name, body in STUB_CORE.items():
            (j / "core" / name).write_text(body)
        (j / "templates" / "index.html").write_text("<h1>JARVIS</h1>")
        shutil.copy(SRC / "tests" / "fixture_app.py", j / "app.py")
        shutil.copy(SRC / "hud_bridge.py", j)
        shutil.copy(SRC / "add_hud.py", j)
        shutil.copytree(SRC / "hud", j / "hud")
        sw = cls.tmp / "swarmhome" / "swarm"
        sw.mkdir(parents=True)
        (sw / "__init__.py").write_text("")
        (sw / "__main__.py").write_text("import sys; print('FAKE', ' '.join(sys.argv[1:]))")
        r = subprocess.run([sys.executable, str(j / "add_hud.py"), "--yes"], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        cls.audit = cls.tmp / "audit.jsonl"
        cls.port = free_port()
        env = dict(os.environ, JARVIS_PORT=str(cls.port), JARVIS_SWARM=str(sw.parent), AUDIT_FILE=str(cls.audit))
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
        cls.jdir = j

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(10)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_jarvis_still_works(self):
        self.assertEqual(call(self.base + "/")[0], 200)
        code, body, _ = call(self.base + "/api/chat", {"message": "hi"}, {"X-Jarvis": "1"})
        self.assertEqual((code, json.loads(body)["reply"]), (200, "mock: hi"))

    def test_hud_page_and_assets(self):
        self.assertEqual(call(self.base + "/hud")[0], 200)  # redirect followed to /hud/
        code, body, h = call(self.base + "/hud/")
        self.assertEqual(code, 200)
        self.assertIn(b"J.A.R.V.I.S // HAND LINK", body)
        self.assertEqual(h["X-Frame-Options"], "DENY")  # JARVIS headers still apply
        for f in ("hand.js", "gestures.js", "cams.js"):
            code, body, h = call(self.base + "/hud/" + f)
            self.assertEqual((code, h["Content-Type"].split(";")[0]), (200, "text/javascript"), f)
        self.assertIn(b'"X-Jarvis": "1"', call(self.base + "/hud/hand.js")[1])

    def test_config(self):
        c = json.loads(call(self.base + "/hud/config")[1])
        self.assertEqual(c["commands"]["fist"], "health report")
        self.assertTrue(c["swarm"])
        self.assertNotIn("thumbs_up", c["commands"])

    def test_vendor_served_when_present(self):
        vendor = SRC / "hud" / "vendor"
        if not (vendor / "hand_landmarker.task").is_file():
            self.skipTest("libs not fetched (python hud_bridge.py --fetch)")
        for f, ctype in [("three.module.js", "text/javascript"), ("vision_bundle.mjs", "text/javascript"),
                         ("wasm/vision_wasm_internal.wasm", "application/wasm"),
                         ("hand_landmarker.task", "application/octet-stream")]:
            code, body, h = call(self.base + "/hud/vendor/" + f)
            self.assertEqual((code, h["Content-Type"].split(";")[0]), (200, ctype), f)
            self.assertEqual(len(body), (vendor / f).stat().st_size, f)

    def test_traversal_blocked(self):
        for p in ["/hud/../app.py", "/hud/%2e%2e/app.py", "/hud/hud.json", "/hud/vendor/../../hud_bridge.py",
                  "/hud/vendor/%2e%2e/%2e%2e/app.py", "/hud/nope.js"]:
            self.assertEqual(call(self.base + p)[0], 404, p)

    def test_cmd_runs_whitelisted_and_audits(self):
        code, body, _ = call(self.base + "/hud/cmd", {"gesture": "fist"}, {"X-Jarvis": "1"})
        self.assertEqual(code, 200, body)
        self.assertIn("FAKE health report", json.loads(body)["output"])
        self.assertIn('["hud", "health report", true]', self.audit.read_text())

    def test_cmd_gates(self):
        self.assertEqual(call(self.base + "/hud/cmd", {"gesture": "fist"})[0], 403)  # no X-Jarvis
        self.assertEqual(call(self.base + "/hud/cmd", {"gesture": "fist"},
                              {"X-Jarvis": "1", "Sec-Fetch-Site": "cross-site"})[0], 403)
        for g in ("rm -rf", "thumbs_up", "open", ""):
            self.assertEqual(call(self.base + "/hud/cmd", {"gesture": g}, {"X-Jarvis": "1"})[0], 400, g)
        self.assertEqual(call(self.base + "/hud/cmd", ["x"], {"X-Jarvis": "1"})[0], 400)


if __name__ == "__main__":
    unittest.main()
