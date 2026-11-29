# What was tested (Nov 29, 2026, Linux container, Python 3.13, node 22, Chrome headless 153)

## Passed
- 20 Python tests (evidence\test_log.txt), against fake voice 8460, fake aria_voice, fake Ollama, fake Moonraker,
  fake JARVIS/HUD and a fake swarm folder:
  - every panel reads LIVE with right values (voice YES question, port up/down, Ollama fit at 4 GB VRAM, print 42 %, temps)
  - dead hosts read OFFLINE, empty hosts NOT SET, all down returns in under 3 s
  - swarm: agents, runs, last result, pending mail (done\ not counted), broken agent json and junk memory lines skipped
  - Run: needs X-Jarvis, same-origin, YES; only jarvis.json commands; thumbs_up command refused; cooldown; audit line
  - wrong Host header 403, static whitelist (no .py/.json/traversal), CSP + nosniff headers
  - refuses 0.0.0.0 / LAN IPs / hostnames, allows 127.0.0.1 and 100.64.0.0/10
  - --demo never runs anything; --check prints
- Real browser (evidence\browser_log.txt, 57 checks, screenshots dash_*.png), desktop 1280 and phone 390:
  8 panels, stubs tagged PLANNED · MOCK, no console or CSP errors, no outside requests, no sideways scroll,
  memory map drawn, task text escaped, javascript: link dropped, YES box then fake swarm output, DEMO banner in --demo.

## Not tested here
- install.ps1 and start_dash.cmd (no PowerShell/Windows here)
- your real JARVIS, voice server, swarm, Ollama, printers, Tailscale (fakes only)
- Moonraker on the Ender 3 V3 KE (stock Creality OS may need a root/helper script)
- free-RAM read on Windows (same ctypes code as swarm ollama-ops, Linux path tested)
- Tailscale Serve (needs your ts.net name in extra_hosts)
