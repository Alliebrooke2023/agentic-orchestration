# JARVIS voice + pointing — add-on for JARVIS (5055) and the /hud/

Say **"hey Jarvis"**, then your command. JARVIS answers out loud.
Point at a HUD panel and say **"that one"** / **"run that"** / **"kill that"**: JARVIS knows what "that" is.

## How it fits
```
mic -> voice_server.py (8460, Cortex)
        wake word   openWakeWord "hey_jarvis" (CPU, offline, model ships in the pip package)
        your words  faster-whisper on Aria Base (if set) -> faster-whisper base.en on Cortex
        "that"      GET 5055/voice/target  <- HUD posts the panel your index finger aims at
        risky words wait for YES (say "yes", thumbs-up, or tap YES in the HUD)
        text        POST 5055/api/chat (same X-Jarvis gate as the web page)
        reply       Kokoro on Aria Base -> Kokoro on Cortex -> Piper -> Windows voice -> printed
```
Offline first: with no internet and Aria Base off, it still works on Cortex alone.

## Install (Cortex, PowerShell)
```powershell
cd $env:USERPROFILE\Downloads
Expand-Archive .\jarvis_voice.zip -DestinationPath .\jarvis_voice -Force
powershell -ExecutionPolicy Bypass -File .\jarvis_voice\install_voice.ps1
```
It asks before each overwrite, pip install, download and app.py change. Deletes nothing.

Python: voice gets its own env, `.voice-venv` in your JARVIS folder, so JARVIS's own Python is untouched. The installer finds a Python 3.10 to 3.13 (py launcher, PATH, or the usual install folders, skipping the Microsoft Store stub). If there is none, it offers to install Python 3.12 for your user with winget. 3.14 is skipped: the speech libraries are not tested on it.

## Run
1. Start JARVIS the usual way.
2. Second window:
```powershell
cd $env:USERPROFILE\AISuite\jarvis2
.\start_voice.cmd
```
No window instead: double-click `start_voice_hidden.vbs`.
3. Open `http://127.0.0.1:5055/hud/` (phone: your JARVIS Tailscale address + `/hud/`).

## If it can't hear you
Windows Settings > Privacy & security > Microphone: turn on **Let desktop apps access your microphone**. Without it the mic records silence and nothing wakes.
Then `.\start_voice.cmd --devices`, pick your mic's number, and `.\start_voice.cmd --wake-test`.

## Try it
- "hey Jarvis, what time is it"
- Vision ON, point at the **stack status** panel (it glows amber), "hey Jarvis, run that" -> "Run stack status?" -> thumbs-up
- point at a panel, "hey Jarvis, kill that" -> "Kill stack status?" -> "yes"
- "hey Jarvis, delete the temp folder" -> asks YES first (risky word)
- After JARVIS asks "yes or no?", just say "yes" or "no". No "hey Jarvis" needed for that one answer. Anything else said then is ignored, never sent.
- If JARVIS itself asks for YES, a spoken "yes" sends YES back

## Switch brains, or type instead of talking
- "hey Jarvis, switch to local": goes to your local backend (Ollama) at once.
- "hey Jarvis, switch to cloud": asks YES first, because your prompts would then leave this PC. Picks OpenRouter, then Claude, OpenAI or Gemini, whichever your JARVIS has.
- "hey Jarvis, switch to <name>": any backend your JARVIS lists, by name.
- "hey Jarvis, what model are you on": says the backend in use and the others it has.
- Type instead of talk: `.\start_voice.cmd --type`. Same rules, replies printed. Works even before the speech libraries finish installing.

## Commands
```powershell
.\start_voice.cmd --check       # which engines are ready, is 5055 up
.\start_voice.cmd --devices     # list mics, put the number in voice.json "mic": {"device": 1}
.\start_voice.cmd --wake-test   # 15 s of wake scores, tune "threshold"
.\start_voice.cmd --say "JARVIS online"
.\start_voice.cmd --no-mic      # http only
.\start_voice.cmd --type        # type prompts to JARVIS in this window
.\.voice-venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v
node --test tests\point.test.mjs tests\gestures.test.mjs tests\cams.test.mjs tests\real_hands.test.mjs
```

## Aria Base (optional, better ears and voice)
Aria runs one small Python process, `aria_voice.py`, on port 8000. No Docker: on 16 GB of RAM, Docker's VM alone eats 2 to 4 GB.
Speech runs on Aria's CPU (`--cpu`), so all of the GTX's VRAM stays with Ollama. On Aria Base, PowerShell:
```powershell
cd $env:USERPROFILE\Downloads
Expand-Archive .\jarvis_voice.zip -DestinationPath .\jarvis_voice -Force
powershell -ExecutionPolicy Bypass -File .\jarvis_voice\install_aria_voice.ps1
$env:USERPROFILE\AISuite\aria_voice\start_aria_voice.cmd
```
It binds to Aria's Tailscale IP only and refuses `0.0.0.0`. Then on Cortex, in `voice.json`:
```json
"stt": {"remote": {"url": "http://<aria-tailscale-ip>:8000/v1/audio/transcriptions"}},
"tts": {"kokoro_remote": {"url": "http://<aria-tailscale-ip>:8000/v1/audio/speech"}}
```
Aria off = Cortex takes over in about 6 s, then skips Aria for 60 s.
GPU whisper later (only if the GTX has 8 GB VRAM or more): `pip install nvidia-cublas-cu12 nvidia-cudnn-cu12` on Aria, and drop `--cpu` from `start_aria_voice.cmd`.

## Files (in your JARVIS folder)
    voice_server.py      the 8460 server + mic loop
    aria_voice.py        Aria Base speech server (8000); here only so the tests can check it
    voice_engines.py     mic, wake word, recorder, STT, TTS, fallbacks
    voice_brain.py       "that" -> panel, YES gate, talks to 5055
    voice_bridge.py      5055 routes at /voice/ (target, state, confirm, point.js)
    add_voice.py         adds 2 lines to app.py (asks, keeps app.py.voice.bak, --undo)
    voice.json           settings
    voice\point.js       HUD pointing (served at /voice/point.js)
    hud\hand.html/js     HUD with panels + voice box (also has the fist/pinch and 4:3 camera fixes)
    logs\voice.jsonl     what voice heard and did (stays on Cortex)

## Safety
- 8460 listens on 127.0.0.1 only, POST needs `X-Jarvis: 1`, wrong Host header refused.
- The HUD sends only the panel id. The label comes from `hud\hud.json`, never from the page.
- HUD commands still run only what is in `hud.json`, with their own audit line.
- YES answers are audited as `voice confirm:yes/no`.
- Camera video and mic audio never leave Cortex unless you set an Aria url (then audio goes to Aria over Tailscale).

## Licenses
openWakeWord, faster-whisper, Kokoro, kokoro-onnx: Apache/MIT. Piper is GPL: it runs as a separate process, not inside JARVIS.
