# Cortex stack: hand HUD + voice + dashboard

One command in PowerShell on Cortex sets up all three. It asks y/n before each part,
and each installer asks again before every overwrite, pip install and download.

```powershell
irm https://raw.githubusercontent.com/Alliebrooke2023/agentic-orchestration/claude/jarvis-cam-lag/cortex/get-cortex.ps1 | iex
```

- **Hand HUD** goes to `C:\swarm\jarvis-new` (from `jarvis/`). Start: `jarvis.bat`, pick 2.
- **Voice** (`voice/`) goes into your JARVIS folder (the one with `app.py`). Start: `start_voice.cmd`.
- **Dashboard** (`dashboard/`) goes to `C:\swarm\dashboard`. Start: `start_dash.cmd`, then http://127.0.0.1:8490.

## Security notes

- Every server binds to 127.0.0.1 by default. The dashboard and Aria voice also accept a
  Tailscale address (100.64.0.0/10) and refuse 0.0.0.0 and LAN addresses.
- Every server checks the `Host` header (DNS rebinding) and refuses cross-site POSTs.
- Commands only run from the whitelist in `jarvis.json` / `hud.json`, after a YES.
- Voice asks YES before risky words (kill, delete, shutdown, send, pay...), in any form (killing, deleted).
- Downloads are hash-checked: MediaPipe and three.js (npm sha512), the hand model and the Kokoro
  voice files (sha256). A file that fails is never used.
- Anyone on your tailnet can view the dashboard when it listens on your Tailscale IP. Set
  `"remote_run": false` in `dash.json` to keep the Run buttons working on Cortex only.
