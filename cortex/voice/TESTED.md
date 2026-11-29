# What was tested (Nov 29, 2026, v2, in a Linux container, Python 3.13, node 22)

## Passed
- 43 Python tests, 1 skipped (HUD vendor libs not fetched in the container). Log: evidence\test_log.txt
  - real openWakeWord "hey_jarvis" model on recorded test speech: fires on "hey Jarvis, kill that" (score 0.99), stays silent on other speech (0.00)
  - full flow on a copy of JARVIS v2 app.py (stand-in core): wake word -> recorder stops on silence -> "kill that" + HUD target -> asks "Kill stack status?" -> nothing sent -> thumbs-up route -> JARVIS gets `kill "stack status"` -> reply spoken -> audit line
  - "run that" on a HUD panel -> YES -> real /hud/cmd whitelist runs the fake swarm, HUD audit line written
  - Aria Base down -> falls back to Cortex in under 2 s, then skips Aria for 60 s
  - spoken "yes" right after "Kill stack status?" runs it with no second "hey Jarvis"; other speech in that window is ignored, never sent
  - chime is drained from the mic before recording; whisper warm-up runs at start and never crashes the server
  - aria_voice.py (new, no Docker): JARVIS's own STT and Kokoro clients work against it, it refuses 0.0.0.0, hostnames, browsers (Origin), empty input;
    whisper tries GPU then CPU int8, remembers a failure instead of retrying CUDA per command
  - aria_voice.py run for real with no models: /health says stt off, STT answers 503, Cortex falls back
  - gates: X-Jarvis header, cross-site, unknown panel ids, page-sent labels ignored, DNS-rebinding Host check
  - add_voice.py patch: once, after the HUD lines, above main(), compiles, --undo backup is app.py.voice.bak
- 13 node tests: pointing hit-test, aim hold/keep-alive, smoothing, gestures, cams, real-hand photos (fist is not a pinch)
- HUD page + the served point.js run in jsdom against live JARVIS + voice server: panels drawn from hud.json, aiming highlights
  the panel and posts the target, voice box shows the question, thumbs-up event answers it, JARVIS gets the message
- `voice_server.py --check`, and no mic present -> runs without ears, http still up, says so

## Not tested here
- real mic and speakers on Cortex (container has no audio device)
- real faster-whisper and Kokoro models (their download sites are blocked from the container); STT was a stand-in in the flow tests
- install_voice.ps1, install_aria_voice.ps1 (no PowerShell here), start_voice.cmd, start_voice_hidden.vbs, start_aria_voice.cmd
- real camera hand tracking driving point.js in Chrome (hand.js events were simulated)
- JARVIS's own YES reply format: voice treats `needs_yes: true` or "reply YES" in the text as a YES question (guess, check yours)
- aria_voice.py with real whisper small.en and Kokoro on Aria's CPU (models blocked here); GPU path untested (GTX model unknown)
