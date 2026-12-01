# C:\swarm\dashboard\dash_demo.py
"""Fake data for --demo. Every panel is stamped src "demo" so the page labels it DEMO. Not your machines."""
import math
import time


def status():
    now = time.time()
    k = int(now) % 60
    agents = ["router", "mover", "blueprinter", "handoff", "ollama-ops", "sunshine-ops", "stack-ops",
              "health-report", "mailbox"]
    tasks = ["health report", "ollama status", "sort inbox", "stack status", "sunshine status",
             "process mail", "write blueprint for print forge", "handoff", "ollama ram fit", "move stl files"]
    stars = [{"agent": agents[i % len(agents)], "task": tasks[i % len(tasks)], "ok": i % 7 != 3,
              "t": now - (40 - i) * 900} for i in range(40)]
    return {
        "t": now,
        "voice": {"src": "demo", "state": ["idle", "listening", "thinking", "speaking"][k // 15],
                  "heard": "hey jarvis, run that", "reply": "Running stack status.", "pending": None,
                  "stt": ["remote", "local"], "tts": ["kokoro_remote", "kokoro", "piper", "sapi", "print"],
                  "aria": {"src": "demo", "stt": "cpu", "tts": True}},
        "links": {"jarvis": "demo", "hud": "demo"},
        "nodes": {"src": "demo", "nodes": [
            {"name": "Cortex", "role": "front end", "host": "127.0.0.1", "src": "demo",
             "ports": {"JARVIS": True, "Voice": True, "HUD": True, "Ollama": True}},
            {"name": "Aria Base", "role": "brain", "host": "100.64.0.2", "src": "demo",
             "ports": {"Ollama": True, "Hivemind": True, "Aria": True, "NEXUS": False, "aria_voice": True}},
            {"name": "S25", "role": "pocket", "host": "100.64.0.3", "src": "demo", "ports": {"Ollama": k < 40}}]},
        "ollama": {"src": "demo", "nodes": [
            {"name": "Cortex", "src": "demo", "budget_gb": 3.1, "budget_kind": "free RAM", "models": [
                {"name": "qwen2.5:1.5b-instruct-q4_K_M", "gb": 1.0, "params": "1.5B", "quant": "Q4_K_M", "fits": True},
                {"name": "llama3.2:3b", "gb": 2.0, "params": "3.2B", "quant": "Q4_K_M", "fits": True},
                {"name": "qwen2.5-coder:7b", "gb": 4.7, "params": "7.6B", "quant": "Q4_K_M", "fits": False}],
             "loaded": [{"name": "llama3.2:3b", "gb": 2.6, "vram_gb": 0.0}]},
            {"name": "Aria Base", "src": "demo", "budget_gb": 6.0, "budget_kind": "VRAM", "models": [
                {"name": "qwen2.5:7b", "gb": 4.7, "params": "7.6B", "quant": "Q4_K_M", "fits": True},
                {"name": "moondream:1.8b", "gb": 1.7, "params": "1.8B", "quant": "Q4_0", "fits": True}],
             "loaded": []},
            {"name": "S25", "src": "demo", "budget_gb": None, "budget_kind": None, "models": [
                {"name": "qwen2.5:0.5b", "gb": 0.4, "params": "0.5B", "quant": "Q4_K_M", "fits": None}],
             "loaded": []}]},
        "print": {"src": "demo", "printers": [
            {"name": "Ender 3 Pro", "src": "demo", "state": "printing", "file": "cable_clip_40mm.gcode",
             "secs": 1840 + k, "msg": "", "progress": 42 + k // 6, "hotend": [214.6, 215], "bed": [60.1, 60]},
            {"name": "Centauri Carbon", "src": "demo", "state": "standby", "file": "", "secs": 0, "msg": "",
             "progress": 0, "hotend": [24.0, 0], "bed": [23.5, 0]},
            {"name": "Ender 3 V3 KE", "src": "demo", "state": "error", "file": "skull_mount.gcode", "secs": 610,
             "msg": "Heater extruder not heating at expected rate", "progress": 8,
             "hotend": [round(150 + 5 * math.sin(now), 1), 220], "bed": [65.0, 65]}]},
        "swarm": {"src": "demo", "dir": r"C:\swarm", "commands": sorted(
            ["health report", "ollama status", "sunshine status", "process mail", "stack status"]),
            "agents": [{"name": a, "role": "demo agent", "status": "built", "runs": 3 + i,
                        "last_t": now - i * 1300, "last_ok": i != 4, "mail": 1 if a == "mover" else 0}
                       for i, a in enumerate(agents)]},
        "memory": {"src": "demo", "hubs": agents, "stars": stars, "source": "demo", "mem0": "planned"},
        "holocad": {"src": "planned"},
        "cams": {"src": "planned"},
    }
