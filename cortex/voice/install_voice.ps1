# %USERPROFILE%\Downloads\jarvis_voice\install_voice.ps1
# Adds "hey Jarvis" voice + HUD pointing to JARVIS (port 5055). Voice server runs on 8460.
# Asks before every overwrite, every pip install, every download and every app.py change. Deletes nothing.
param(
    [string]$Jarvis = "$env:USERPROFILE\AISuite\jarvis2"
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # Invoke-WebRequest is 10x slower with the progress bar on
$src = $PSScriptRoot

function Ask($q) { (Read-Host "$q (y/n)").Trim().ToLower() -eq "y" }

if (-not (Test-Path (Join-Path $Jarvis "app.py"))) {
    $Jarvis = Read-Host "No app.py in $Jarvis. Paste your JARVIS folder path"
    if (-not (Test-Path (Join-Path $Jarvis "app.py"))) { Write-Host "No app.py there either. Stopping." -ForegroundColor Red; exit 1 }
}
Write-Host "JARVIS folder: $Jarvis" -ForegroundColor Cyan

. (Join-Path $src "find_python.ps1")
$py = Get-VoicePython $Jarvis   # its own env (.voice-venv): finds Python 3.10-3.13, or offers to install 3.12
if (-not $py) { exit 1 }

$files = @(
    "voice_server.py", "voice_engines.py", "voice_brain.py", "voice_bridge.py", "add_voice.py", "voice.json", "aria_voice.py",
    "requirements-voice.txt", "find_python.ps1", "start_voice.cmd", "start_voice_hidden.vbs", "README_VOICE.md", "voice\point.js",
    "hud_bridge.py", "add_hud.py", "hud\hand.html", "hud\hand.js", "hud\gestures.js", "hud\cams.js", "hud\hud.json", "hud\package.json",
    "tests\test_voice.py", "tests\test_hud_bridge.py", "tests\fixture_app.py", "tests\point.test.mjs",
    "tests\gestures.test.mjs", "tests\cams.test.mjs", "tests\real_hands.test.mjs", "tests\real_hands.json",
    "tests\audio\hey_jarvis_kill_that.wav", "tests\audio\not_jarvis.wav",
    "dev\dom_point.mjs", "dev\run_dom.py"
)
foreach ($f in $files) {
    $from = Join-Path $src $f
    $to = Join-Path $Jarvis $f
    New-Item -ItemType Directory -Force -Path (Split-Path $to) | Out-Null
    if ((Test-Path $to) -and ((Get-FileHash $from).Hash -eq (Get-FileHash $to).Hash)) { Write-Host "  same  $f"; continue }
    if ((Test-Path $to) -and -not (Ask "$f already exists in JARVIS. Overwrite? (voice.json = your settings)")) {
        Write-Host "  kept old $f" -ForegroundColor Yellow
        continue
    }
    Copy-Item $from $to -Force
    Write-Host "  copied $f"
}
New-Item -ItemType Directory -Force -Path (Join-Path $Jarvis "models") | Out-Null

Push-Location $Jarvis
try {
    if (Ask "pip install voice libs into the voice env (openwakeword 0.4.0, faster-whisper, sounddevice, scipy, + flask for the self-tests)?") {
        if (-not (Invoke-VoicePip $py @("-r", "requirements-voice.txt", "flask"))) { throw "pip install failed. Nothing else was changed; run this again after fixing the error above." }
    }
    if (Ask "Install Kokoro voice (pip kokoro-onnx) and download its model files (~115 MB) to models\?") {
        if (-not (Invoke-VoicePip $py @("kokoro-onnx"))) { throw "pip install kokoro-onnx failed. Run this again; it reuses what already downloaded." }
        $rel = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
        # SHA-256 of the release files (checked 2026-11-29). A file that doesn't match is never used.
        $sha = @{ "kokoro-v1.0.int8.onnx" = "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb";
                  "voices-v1.0.bin"       = "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d" }
        foreach ($m in $sha.Keys) {
            $out = Join-Path "models" $m
            if (Test-Path $out) { Write-Host "  have $m"; continue }
            Write-Host "  downloading $m"
            $part = "$out.part"
            Save-VoiceFile "$rel/$m" $part
            if ((Get-FileHash $part -Algorithm SHA256).Hash -ne $sha[$m]) {
                Remove-Item $part -Force   # our own half-download, never your file
                throw "$m failed its hash check. Nothing was installed for it."
            }
            Move-Item $part $out
        }
    } else { Write-Host "Skipped. JARVIS will use the built-in Windows voice until Kokoro is set up." -ForegroundColor Yellow }
    if (Ask "Download the speech-to-text model now (whisper base.en, ~145 MB, once)?") {
        & $py -c "import sys, voice_engines as v; sys.exit(v.fetch_whisper('base.en'))"
        if ($LASTEXITCODE -ne 0) { Write-Host "  Speech-to-text model not finished. Typing still works: .\start_voice.cmd --type" -ForegroundColor Yellow }
    }
    & $py add_hud.py --check
    $hud = & $py -c "import add_hud,pathlib; print(add_hud.patched(pathlib.Path('app.py').read_text(encoding='utf-8')))"
    if ($hud -ne "True") { & $py add_hud.py }
    & $py -c "import hud_bridge,sys; sys.exit(0 if hud_bridge.libs_ready() else 1)"
    if ($LASTEXITCODE -ne 0 -and (Ask "HUD hand-tracking libs missing. Download now (~38 MB, hash-checked)?")) { & $py hud_bridge.py --fetch }
    & $py add_voice.py
    Write-Host "`nRunning voice + HUD tests..." -ForegroundColor Cyan
    & $py -m unittest discover -s tests -p "test_*.py" -v
    if (Get-Command node -ErrorAction SilentlyContinue) {
        node --test tests\point.test.mjs tests\gestures.test.mjs tests\cams.test.mjs tests\real_hands.test.mjs
    }
    Write-Host "`nEngine check:" -ForegroundColor Cyan
    & $py voice_server.py --check
}
finally { Pop-Location }

Write-Host "`nDone. Start JARVIS the usual way, then in a second window:" -ForegroundColor Green
Write-Host "  cd $Jarvis"
Write-Host "  .\start_voice.cmd                 (or double-click start_voice_hidden.vbs: no window)"
Write-Host "  open http://127.0.0.1:5055/hud/   point at a panel, say: hey Jarvis, run that"
Write-Host "Undo app.py change: $py add_voice.py --undo"
