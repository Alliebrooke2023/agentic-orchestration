# C:\swarm\dashboard\dev\run_browser.py
"""Start fake backends + the dashboard, then drive it in a real browser (dev/browser_test.mjs).
python dev/run_browser.py        (needs node, Playwright, and JARVIS_CHROME=path to Chrome if Playwright has none)"""
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import dash_server  # noqa: E402
from fakes import Fakes, free_port  # noqa: E402


def run(mode, fakes):
    dash = dash_server.Dash(fakes.cfg if mode == "live" else {}, fakes.swarm, demo=mode == "demo",
                            audit=Path(tempfile.gettempdir()) / "dash_test_audit.jsonl", cooldown=0)
    port = free_port()
    srv = dash_server.serve(dash, "127.0.0.1", port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    out = ROOT / "evidence"
    out.mkdir(exist_ok=True)
    try:
        return subprocess.run(["node", str(HERE / "browser_test.mjs"), f"http://127.0.0.1:{port}/", mode,
                               str(out / f"dash_{mode}.png")], cwd=ROOT).returncode
    finally:
        srv.shutdown()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        f = Fakes(tmp)
        try:
            codes = [run("live", f), run("demo", f)]
        finally:
            f.close()
    sys.exit(max(codes))
