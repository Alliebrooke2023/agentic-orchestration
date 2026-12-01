# JARVIS Command Deck — one dashboard for the research ideas

One page, one panel per idea, in the order they were rated. Same cyan/amber look as the Jarvis HUD.
Own small server on **127.0.0.1:8490**. Python stdlib only, offline, no pip.
JARVIS (5055), the voice server (8460) and the HUD (8481) are not changed.

## Panels
| Panel | Rating | Data |
|---|---|---|
| Voice + pointing | ★9 | LIVE from voice server 8460 `/state` (state, heard, reply, YES question, ears/voice chain) + Aria ears `aria_voice` `/health` |
| Nodes over Tailscale | ★8 | LIVE port checks: Cortex, Aria Base, S25 (phone ears) |
| Ollama models + fit | — | LIVE `/api/tags` + `/api/ps` per node. Fit = size ×1.3 vs free RAM (Cortex) or `vram_gb` (Aria) |
| Swarm agents | — | LIVE from `C:\swarm` files: agents, runs, last result, pending mail. Run buttons = jarvis.json commands, YES first |
| Print Forge | ★7 | LIVE Moonraker 7125 per printer: state, %, temps, error text |
| Memory constellation | ★7 | LIVE star map of swarm `state\memory.jsonl` (cyan good, amber bad). Tap a star. mem0 later |
| Holo-CAD | ★6 | PLANNED · MOCK spinning clip, not wired |
| Camera wall | ★5 | PLANNED · MOCK tiles, not wired |

Tags on every panel: **LIVE**, **OFFLINE** (not answering), **NOT SET** (fill dash.json), **PLANNED · MOCK**, **DEMO**.
Nothing fake ever shows as LIVE. `--demo` fills every panel with fake data, stamped DEMO.

## Install (Cortex, PowerShell)
```powershell
cd $env:USERPROFILE\Downloads
Expand-Archive .\jarvis_dashboard.zip -DestinationPath . -Force
powershell -ExecutionPolicy Bypass -File .\jarvis_dashboard\install.ps1
```
Goes to `C:\swarm\dashboard` (next to your swarm). Other folder: add `-Dest D:\path`.
Asks before every overwrite (keeps a dated .bak), asks before tests. Deletes nothing.

## Run
```powershell
cd C:\swarm\dashboard
.\start_dash.cmd
```
Opens http://127.0.0.1:8490/

```powershell
.\start_dash.cmd --demo                # see the layout with fake data
.\start_dash.cmd --check               # print what it reaches, exit
.\start_dash.cmd --host 100.x.y.z      # your Cortex Tailscale IP, for the S25
```

## Set it up (dash.json)
- Aria Base `"host"`: its Tailscale IP. `"vram_gb"`: your GTX VRAM (unlocks the fit check).
- S25 `"host"`: its Tailscale IP (Termux Ollama on 11434).
- Printers `"url"`: `http://<printer-ip>:7125`. Empty = NOT SET.
- `"links"`: buttons in the top bar.
- Swarm somewhere else: `"swarm": "D:\\path"` or `$env:JARVIS_SWARM`.
- Tailscale Serve name: add `"your-name.ts.net"` to `"extra_hosts"`.

## Safety
- Binds 127.0.0.1 or a Tailscale 100.x IP only. Refuses 0.0.0.0 and LAN IPs.
- Wrong Host header refused (DNS rebinding). Strict CSP, no CDNs, no outside calls.
- Probes are GET only, to hosts in dash.json only. Swarm is read from files.
- Run buttons: only commands in `C:\swarm\jarvis\jarvis.json` (thumbs_up/open reserved), YES box first,
  `X-Jarvis` header + same-origin check, 3 s cooldown, audit line in `logs\dash_audit.jsonl`.

## Tests
```powershell
python -m unittest discover -s tests -p "test_*.py" -v
python dev\run_browser.py      # needs node + Playwright; JARVIS_CHROME=path\to\chrome.exe
```

## Files
    dash_server.py   server, routes, YES-gated run
    dash_probe.py    read-only probes (voice, nodes, Ollama, Moonraker, swarm, memory)
    dash_demo.py     --demo data
    dash.json        your settings
    web\             dash.html, dash.js, dash.css
    tests\           fakes + 20 tests
    dev\             real-browser test
    start_dash.cmd   launcher
