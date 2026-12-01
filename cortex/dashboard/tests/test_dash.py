# C:\swarm\dashboard\tests\test_dash.py
import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
import dash_demo  # noqa: E402
import dash_probe as probe  # noqa: E402
import dash_server  # noqa: E402
from fakes import Fakes, free_port  # noqa: E402


def call(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


class Live(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.f = Fakes(cls.tmp.name)
        cls.s = probe.status(cls.f.cfg, cls.f.swarm)

    @classmethod
    def tearDownClass(cls):
        cls.f.close()
        cls.tmp.cleanup()

    def test_voice(self):
        v = self.s["voice"]
        self.assertEqual(v["src"], "live")
        self.assertEqual(v["state"], "listening")
        self.assertEqual(v["pending"], "Kill stack status?")
        self.assertEqual(v["stt"], ["remote", "local"])
        self.assertEqual(v["aria"], {"src": "live", "stt": "cpu", "tts": True})

    def test_nodes(self):
        n = {x["name"]: x for x in self.s["nodes"]["nodes"]}
        self.assertEqual(n["Cortex"]["src"], "live")
        self.assertTrue(n["Cortex"]["ports"]["JARVIS"])
        self.assertFalse(n["Cortex"]["ports"]["HUD"])
        self.assertFalse(n["Aria Base"]["ports"]["NEXUS"])
        self.assertEqual(n["S25"]["src"], "unset")

    def test_links(self):
        self.assertEqual(self.s["links"], {"jarvis": "live", "hud": "live"})

    def test_ollama_fit(self):
        o = {x["name"]: x for x in self.s["ollama"]["nodes"]}
        aria = o["Aria Base"]
        self.assertEqual((aria["budget_gb"], aria["budget_kind"]), (4.0, "VRAM"))
        fits = {m["name"]: m["fits"] for m in aria["models"]}
        self.assertEqual(fits, {"llama3.2:3b": True, "qwen2.5-coder:7b": False})  # 2.0*1.3<=4, 4.7*1.3>4
        self.assertEqual(o["Cortex"]["budget_kind"], "free RAM")
        self.assertEqual(o["Cortex"]["loaded"][0]["name"], "llama3.2:3b")
        self.assertEqual(o["S25"]["src"], "unset")

    def test_printers(self):
        p = {x["name"]: x for x in self.s["print"]["printers"]}
        e = p["Ender 3 Pro"]
        self.assertEqual((e["src"], e["state"], e["progress"], e["secs"]), ("live", "printing", 42, 1234))
        self.assertEqual(e["hotend"], [214.8, 215.0])
        self.assertEqual(p["Centauri Carbon"]["src"], "offline")
        self.assertEqual(p["Ender 3 V3 KE"]["src"], "unset")

    def test_swarm(self):
        sw = self.s["swarm"]
        a = {x["name"]: x for x in sw["agents"]}
        self.assertEqual(set(a), {"health-report", "ollama-ops", "mover", "stack-ops"})  # broken.json skipped
        self.assertEqual(a["health-report"]["runs"], 2)
        self.assertEqual(a["mover"]["mail"], 1)  # done/ not counted
        self.assertFalse(a["mover"]["last_ok"])
        self.assertEqual(sw["commands"], ["health report", "ollama status", "stack status"])  # thumbs_up reserved

    def test_memory(self):
        m = self.s["memory"]
        self.assertEqual(len(m["stars"]), 5)  # garbage lines skipped
        self.assertEqual(m["hubs"], sorted({"health-report", "ollama-ops", "mover", "stack-ops"}))

    def test_demo_has_same_shape(self):
        d = dash_demo.status()
        self.assertEqual(set(d), set(self.s))
        for k in ("voice", "nodes", "ollama", "print", "swarm", "memory"):
            self.assertTrue(set(self.s[k]) <= set(d[k]) | {"url", "dir", "error"}, k)


class Offline(unittest.TestCase):
    def test_everything_down_is_fast_and_labeled(self):
        dead = free_port()
        cfg = {"timeout_s": 1.0, "jarvis_url": f"http://127.0.0.1:{dead}", "voice_url": f"http://127.0.0.1:{dead}",
               "hud_url": f"http://127.0.0.1:{dead}",
               "nodes": [{"name": "Cortex", "role": "front end", "host": "127.0.0.1", "ports": {"Ollama": dead}},
                         {"name": "Aria Base", "role": "brain", "host": "", "ports": {"aria_voice": 8000, "Ollama": 11434}}],
               "printers": [{"name": "Ender", "url": f"http://127.0.0.1:{dead}"}]}
        t = time.time()
        s = probe.status(cfg, None)
        self.assertLess(time.time() - t, 3.0)
        self.assertEqual(s["voice"]["src"], "offline")
        self.assertEqual(s["voice"]["aria"]["src"], "unset")
        self.assertEqual(s["nodes"]["src"], "offline")
        self.assertEqual(s["ollama"]["nodes"][0]["src"], "offline")
        self.assertEqual(s["print"]["printers"][0]["src"], "offline")
        self.assertEqual(s["swarm"]["src"], "unset")
        self.assertEqual(s["memory"]["src"], "unset")
        self.assertEqual(s["links"], {"jarvis": "offline", "hud": "offline"})
        self.assertEqual((s["holocad"]["src"], s["cams"]["src"]), ("planned", "planned"))


class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.f = Fakes(cls.tmp.name)
        cls.audit = Path(cls.tmp.name) / "audit.jsonl"
        cls.dash = dash_server.Dash(cls.f.cfg, cls.f.swarm, audit=cls.audit, cooldown=0)
        cls.port = free_port()
        cls.srv = dash_server.serve(cls.dash, "127.0.0.1", cls.port)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.u = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.f.close()
        cls.tmp.cleanup()

    def post(self, body, **h):
        hdr = {"Content-Type": "application/json", "X-Jarvis": "1", **h}
        return call(self.u + "/api/run", json.dumps(body).encode(), hdr)

    def test_page_and_headers(self):
        code, h, b = call(self.u + "/")
        self.assertEqual(code, 200)
        self.assertIn(b"COMMAND DECK", b)
        self.assertIn("script-src 'self'", h["Content-Security-Policy"])
        self.assertEqual(h["X-Content-Type-Options"], "nosniff")
        for f in ("dash.js", "dash.css"):
            self.assertEqual(call(self.u + "/" + f)[0], 200)

    def test_static_whitelist(self):
        for p in ("/dash_server.py", "/../dash.json", "/web/dash.js", "/%2e%2e/dash.json", "/tests/fakes.py"):
            self.assertEqual(call(self.u + p)[0], 404, p)

    def test_status_route(self):
        code, _, b = call(self.u + "/api/status")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(b)["voice"]["src"], "live")
        c = json.loads(call(self.u + "/api/config")[2])
        self.assertEqual((c["demo"], c["poll_s"]), (False, 2))

    def test_bad_host(self):
        self.assertEqual(call(self.u + "/api/status", headers={"Host": "evil.example:8490"})[0], 403)

    def test_run_gates(self):
        self.assertEqual(call(self.u + "/api/run", b'{"command":"health report","yes":true}', {"Content-Type": "application/json"})[0], 403)
        self.assertEqual(self.post({"command": "health report", "yes": True}, **{"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.post({"command": "health report", "yes": True}, Origin="http://evil.example")[0], 403)
        self.assertEqual(self.post({"command": "health report"})[0], 400)  # no YES
        self.assertEqual(self.post({"command": "process mail", "yes": True})[0], 400)  # thumbs_up is reserved
        self.assertEqual(self.post({"command": "rm -rf /", "yes": True})[0], 400)

    def test_run_whitelisted(self):
        code, _, b = self.post({"command": "stack status", "yes": True}, Origin=self.u, **{"Sec-Fetch-Site": "same-origin"})
        self.assertEqual(code, 200, b)
        j = json.loads(b)
        self.assertIn("FAKE SWARM ran: stack status", j["output"])
        rec = json.loads(self.audit.read_text().splitlines()[-1])
        self.assertEqual((rec["src"], rec["cmd"], rec["ok"]), ("dash", "stack status", True))

    def test_bad_content_length(self):
        import http.client
        for n in ("-1", "abc"):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            c.putrequest("POST", "/api/run")
            for k, v in (("X-Jarvis", "1"), ("Content-Length", n)):
                c.putheader(k, v)
            c.endheaders()
            self.assertEqual(c.getresponse().status, 400, n)  # answers at once, no hung thread
            c.close()

    def test_probe_refuses_non_http(self):
        with self.assertRaises(ValueError):
            probe.get_json("file:///etc/passwd", 1)

    def test_audit_names_device(self):
        self.post({"command": "health report", "yes": True})
        rec = json.loads(self.audit.read_text().splitlines()[-1])
        self.assertEqual(rec["who"], "127.0.0.1")

    def test_cooldown(self):
        d = dash_server.Dash(self.f.cfg, self.f.swarm, audit=self.audit, cooldown=60)
        self.assertEqual(d.run("health report")[0], 200)
        self.assertEqual(d.run("health report")[0], 429)


class Bind(unittest.TestCase):
    def test_safe_bind(self):
        for h, ok in (("127.0.0.1", True), ("100.101.2.3", True), ("0.0.0.0", False), ("192.168.1.5", False),
                      ("aria-base", False), ("::", False), ("::1", True)):
            self.assertEqual(dash_server.safe_bind(h), ok, h)

    def test_main_refuses_any(self):
        with self.assertRaises(SystemExit):
            dash_server.main(["--host", "0.0.0.0", "--no-open"])

    def test_demo_run_never_executes(self):
        d = dash_server.Dash({}, None, demo=True)
        code, j = d.run("health report")
        self.assertEqual(code, 200)
        self.assertTrue(j["demo"])

    def test_check_prints(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fakes(tmp)
            try:
                cfgp = Path(tmp) / "dash.json"
                cfgp.write_text(json.dumps(f.cfg))
                dash_server.main(["--config", str(cfgp), "--swarm", str(f.swarm), "--check"])
            finally:
                f.close()


if __name__ == "__main__":
    unittest.main()
