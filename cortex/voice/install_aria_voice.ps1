# %USERPROFILE%\Downloads\jarvis_voice\install_aria_voice.ps1
# Run this ON ARIA BASE. Sets up aria_voice.py (whisper ears + Kokoro voice for JARVIS) on port 8000.
# No Docker: on a 16 GB box Docker's VM alone takes 2-4 GB. Asks before every copy, pip install and download.
param(
    [string]$Dest = "$env:USERPROFILE\AISuite\aria_voice"
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # Invoke-WebRequest is 10x slower with the progress bar on
$src = $PSScriptRoot
function Ask($q) { (Read-Host "$q (y/n)").Trim().ToLower() -eq "y" }

Write-Host "Aria voice folder: $Dest" -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path (Join-Path $Dest "models") | Out-Null
. (Join-Path $src "find_python.ps1")
$py = Get-VoicePython $Dest   # its own env (.voice-venv): finds Python 3.10-3.13, or offers to install 3.12
if (-not $py) { exit 1 }

foreach ($f in @("aria_voice.py", "voice_engines.py")) {
    $to = Join-Path $Dest $f
    if ((Test-Path $to) -and ((Get-FileHash (Join-Path $src $f)).Hash -eq (Get-FileHash $to).Hash)) { Write-Host "  same  $f"; continue }
    if ((Test-Path $to) -and -not (Ask "$f already exists. Overwrite?")) { Write-Host "  kept old $f"; continue }
    Copy-Item (Join-Path $src $f) $to -Force
    Write-Host "  copied $f"
}

Push-Location $Dest
try {
    if (Ask "pip install faster-whisper, kokoro-onnx, numpy, scipy?") {
        if (-not (Invoke-VoicePip $py @("faster-whisper>=1.1,<2", "kokoro-onnx", "numpy", "scipy"))) { throw "pip install failed. Run this again after fixing the error above." }
    }
    if (Ask "Download Kokoro voice files (~115 MB) to models\?") {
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
    }
    if (Ask "Download whisper small.en (~480 MB, once)?") {
        & $py -c "import sys, voice_engines as v; sys.exit(v.fetch_whisper('small.en'))"
        if ($LASTEXITCODE -ne 0) { Write-Host "  Speech-to-text model not finished. Typing still works: .\start_voice.cmd --type" -ForegroundColor Yellow }
    }
    $ip = ""
    if (Get-Command tailscale -ErrorAction SilentlyContinue) { $ip = (& tailscale ip -4 | Select-Object -First 1).Trim() }
    if (-not $ip) { $ip = Read-Host "Aria's Tailscale IP (run: tailscale ip -4)" }
    $cmd = Join-Path $Dest "start_aria_voice.cmd"
    $body = "@echo off`r`nrem $cmd`r`ncd /d `"%~dp0`"`r`n`"%~dp0.voice-venv\Scripts\python.exe`" aria_voice.py --host $ip --cpu %*`r`n"
    if (-not (Test-Path $cmd) -or (Ask "start_aria_voice.cmd exists. Rewrite it for ${ip}?")) {
        Set-Content -Path $cmd -Value $body -Encoding ASCII -NoNewline
        Write-Host "  wrote start_aria_voice.cmd (binds $ip only)"
    }
    & $py aria_voice.py --check --cpu
}
finally { Pop-Location }

Write-Host "`nDone. Start it:" -ForegroundColor Green
Write-Host "  $Dest\start_aria_voice.cmd"
Write-Host "Then on Cortex, voice.json:"
Write-Host "  stt.remote.url         http://${ip}:8000/v1/audio/transcriptions"
Write-Host "  tts.kokoro_remote.url  http://${ip}:8000/v1/audio/speech"
Write-Host "Windows firewall: allow python on port 8000 for the Tailscale network only, if it asks."
