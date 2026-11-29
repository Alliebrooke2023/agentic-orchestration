# C:\swarm\dashboard\dash_probe.py
"""Read-only probes for the JARVIS dashboard. GET only, short timeouts, hosts come from dash.json only.
Each probe returns {"src": "live"|"offline"|"unset"|"planned"|"demo", ...}."""
import json
import os
import socket
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

OVERHEAD = 1.3  # model file size x1.3 for context/KV cache (same rule as swarm ollama-ops)


def get_json(url, timeout):
    if not str(url).lower().startswith(("http://", "https://")):  # no file:// or other schemes from dash.json
        raise ValueError(f"not an http url: {url!r}")
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "jarvis-dash"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # nosec B310 - urls from dash.json only
        return json.loads(r.read(1_000_000) or b"{}")


def tcp_up(host, port, timeout):
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def free_ram_gb():
    if os.name == "nt":
        import ctypes

        class MS(ctypes.Structure):
            _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong),
                        ("tot", ctypes.c_ulonglong), ("avail", ctypes.c_ulonglong),
                        ("a", ctypes.c_ulonglong), ("b", ctypes.c_ulonglong),
                        ("c", ctypes.c_ulonglong), ("d", ctypes.c_ulonglong),
                        ("e", ctypes.c_ulonglong)]
        m = MS()
        m.l = ctypes.sizeof(MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return round(m.avail / 1e9, 1)
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable"):
                    return round(int(line.split()[1]) / 1e6, 1)
    except OSError:
        pass
    return None


def _base(host, port):
    return f"http://{host}:{port}"


def is_local(host):
    return host in ("127.0.0.1", "localhost")


# ---------- panels

def voice(cfg, t):
    out = {"src": "offline", "url": cfg["voice_url"]}
    try:
        st = get_json(cfg["voice_url"] + "/state", t)
        out.update(src="live", state=st.get("state"), heard=st.get("heard"), reply=st.get("reply"),
                   pending=(st.get("pending") or {}).get("question"), stt=st.get("stt", []), tts=st.get("tts", []))
    except (OSError, ValueError):
        pass
    aria = node_by_role(cfg, "brain")
    port = aria and aria.get("ports", {}).get("aria_voice")
    if not aria or not aria.get("host") or not port:
        out["aria"] = {"src": "unset"}
    else:
        try:
            h = get_json(_base(aria["host"], port) + "/health", t)
            out["aria"] = {"src": "live", "stt": h.get("stt"), "tts": bool(h.get("tts"))}
        except (OSError, ValueError):
            out["aria"] = {"src": "offline"}
    return out


def node_by_role(cfg, role):
    return next((n for n in cfg.get("nodes", []) if n.get("role") == role), None)


def nodes(cfg, t):
    rows = []
    for n in cfg.get("nodes", []):
        if not n.get("host"):
            rows.append({"name": n["name"], "role": n.get("role"), "src": "unset", "ports": {}})
            continue
        ports = {k: tcp_up(n["host"], p, min(t, 0.8)) for k, p in n.get("ports", {}).items()}
        rows.append({"name": n["name"], "role": n.get("role"), "host": n["host"],
                     "src": "live" if any(ports.values()) else "offline", "ports": ports})
    return {"src": "live" if any(r["src"] == "live" for r in rows) else "offline", "nodes": rows}


def jarvis(cfg, t):
    out = {}
    for key, url, path in (("jarvis", cfg["jarvis_url"], "/api/state"), ("hud", cfg["hud_url"], "/config")):
        try:
            get_json(url + path, t)
            out[key] = "live"
        except urllib.error.HTTPError:
            out[key] = "live"  # it answered
        except (OSError, ValueError):
            out[key] = "offline"
    return out


def ollama(cfg, t):
    rows = []
    for n in cfg.get("nodes", []):
        port = n.get("ports", {}).get("Ollama")
        if not port:
            continue
        row = {"name": n["name"], "src": "unset", "models": [], "loaded": []}
        if n.get("host"):
            base = _base(n["host"], port)
            try:
                tags = get_json(base + "/api/tags", t).get("models", [])
                try:
                    ps = get_json(base + "/api/ps", t).get("models", [])
                except (OSError, ValueError):
                    ps = []
                row["src"] = "live"
                budget, kind = None, None
                if n.get("vram_gb"):
                    budget, kind = float(n["vram_gb"]), "VRAM"
                elif is_local(n["host"]):
                    budget, kind = free_ram_gb(), "free RAM"
                row["budget_gb"], row["budget_kind"] = budget, kind
                for m in tags:
                    gb = round(m.get("size", 0) / 1e9, 1)
                    d = m.get("details") or {}
                    row["models"].append({"name": m.get("name"), "gb": gb, "params": d.get("parameter_size"),
                                          "quant": d.get("quantization_level"),
                                          "fits": None if budget is None else gb * OVERHEAD <= budget})
                row["loaded"] = [{"name": m.get("name"), "gb": round(m.get("size", 0) / 1e9, 1),
                                  "vram_gb": round(m.get("size_vram", 0) / 1e9, 1)} for m in ps]
            except (OSError, ValueError):
                row["src"] = "offline"
        rows.append(row)
    return {"src": "live" if any(r["src"] == "live" for r in rows) else "offline", "nodes": rows}


PRINT_Q = "/printer/objects/query?print_stats&extruder&heater_bed&display_status"


def printers(cfg, t):
    rows = []
    for p in cfg.get("printers", []):
        if not p.get("url"):
            rows.append({"name": p["name"], "src": "unset"})
            continue
        try:
            s = get_json(p["url"].rstrip("/") + PRINT_Q, t)["result"]["status"]
            ps, ex, bed = s.get("print_stats", {}), s.get("extruder", {}), s.get("heater_bed", {})
            rows.append({"name": p["name"], "src": "live", "state": ps.get("state"), "file": ps.get("filename"),
                         "secs": round(ps.get("print_duration", 0)), "msg": ps.get("message", ""),
                         "progress": round(100 * (s.get("display_status", {}).get("progress") or 0)),
                         "hotend": [ex.get("temperature"), ex.get("target")],
                         "bed": [bed.get("temperature"), bed.get("target")]})
        except (OSError, ValueError, KeyError, TypeError):
            rows.append({"name": p["name"], "src": "offline"})
    return {"src": "live" if any(r["src"] == "live" for r in rows) else "offline", "printers": rows}


# ---------- swarm (reads files only)

def find_swarm(arg, here):
    arg = arg or os.environ.get("JARVIS_SWARM")
    for p in ([Path(arg)] if arg else []) + [here.parent / "swarm", here.parent, Path(r"C:\swarm")]:
        if (p / "swarm" / "__main__.py").exists():
            return p.resolve()
    return None


def read_memory(swarm_dir, limit=500):
    f = swarm_dir / "state" / "memory.jsonl"
    if not f.is_file():
        return []
    out = []
    for line in f.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]:
        try:
            r = json.loads(line)
            if isinstance(r, dict) and "agent" in r:
                out.append(r)
        except ValueError:
            pass
    return out


def commands(swarm_dir):
    f = swarm_dir and swarm_dir / "jarvis" / "jarvis.json"
    try:
        cmds = json.loads(f.read_text(encoding="utf-8"))["commands"]
        return sorted({str(c) for g, c in cmds.items() if g not in ("thumbs_up", "open")})
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return ["health report", "ollama status", "process mail", "stack status", "sunshine status"]


def swarm(swarm_dir):
    if not swarm_dir:
        return {"src": "unset", "agents": []}
    mem = read_memory(swarm_dir)
    pending = {}
    mb = swarm_dir / "mailbox"
    if mb.is_dir():
        for d in mb.iterdir():
            if d.is_dir():
                pending[d.name] = len(list(d.glob("*.json")))
    agents = []
    for f in sorted((swarm_dir / "agents").glob("*.json")):
        try:
            a = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        name = str(a.get("name", f.stem))
        last = next((r for r in reversed(mem) if r.get("agent") == name), None)
        agents.append({"name": name, "role": a.get("role", ""), "status": a.get("status", ""),
                       "runs": sum(1 for r in mem if r.get("agent") == name),
                       "last_t": last and last.get("t"), "last_ok": last and bool(last.get("ok")),
                       "mail": pending.get(name, 0)})
    return {"src": "live", "dir": str(swarm_dir), "agents": agents, "commands": commands(swarm_dir)}


def memory_map(swarm_dir, max_stars=150):
    if not swarm_dir:
        return {"src": "unset", "hubs": [], "stars": []}
    mem = read_memory(swarm_dir)[-max_stars:]
    hubs = sorted({str(r["agent"]) for r in mem})
    stars = [{"agent": str(r["agent"]), "task": str(r.get("task", ""))[:80], "ok": bool(r.get("ok")),
              "t": r.get("t")} for r in mem]
    return {"src": "live", "hubs": hubs, "stars": stars, "source": "swarm state/memory.jsonl",
            "mem0": "planned"}


def status(cfg, swarm_dir):
    t = float(cfg.get("timeout_s", 1.5))
    jobs = {"voice": lambda: voice(cfg, t), "nodes": lambda: nodes(cfg, t), "links": lambda: jarvis(cfg, t),
            "ollama": lambda: ollama(cfg, t), "print": lambda: printers(cfg, t),
            "swarm": lambda: swarm(swarm_dir), "memory": lambda: memory_map(swarm_dir)}
    with ThreadPoolExecutor(max_workers=len(jobs)) as ex:
        futs = {k: ex.submit(f) for k, f in jobs.items()}
        out = {}
        for k, fu in futs.items():
            try:
                out[k] = fu.result()
            except Exception as e:  # one broken probe never kills the page
                out[k] = {"src": "offline", "error": type(e).__name__}
    out["holocad"] = {"src": "planned"}
    out["cams"] = {"src": "planned"}
    out["t"] = time.time()
    return out
