# %USERPROFILE%\AISuite\jarvis2\dev\run_dom.py -- dev only: python dev\run_dom.py <folder with node_modules\jsdom>
import json, os, subprocess, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tests"))
import test_voice as tv  # noqa: E402
E = tv.EndToEnd
E.setUpClass()
try:
    t = E("test_target_gates")
    v = t.voice(None, tv.Script())
    r = subprocess.run(["node", os.path.abspath(os.path.join(os.path.dirname(__file__), "dom_point.mjs")), E.base, str(E.vport)],
                       cwd=sys.argv[1], capture_output=True, text=True, timeout=60)
    print(r.stdout, r.stderr[-2000:])
    out = json.loads(r.stdout.strip().splitlines()[-1])
    chats = E.chats(t)
    ok = (out["tiles"] == ["fist", "victory", "three", "rock", "pinky"] and out["highlighted"] == ["pinky"]
          and out["target"].get("label") == "stack status" and out["asked"].startswith("Kill stack status?")
          and "Kill stack status?" in out["voiceBox"] and out["after"]["pending"] is None
          and chats and 'kill "stack status"' in chats[-1])
    print("spoken:", v.spoken)
    print("DOM POINT TEST", "PASS" if ok else "FAIL")
    t.doCleanups()
    sys.exit(0 if ok else 1)
finally:
    E.tearDownClass()
