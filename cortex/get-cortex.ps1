# cortex/get-cortex.ps1 -- one command sets up all three on Cortex: hand HUD, "hey Jarvis" voice, dashboard.
# Run in PowerShell:
#   irm https://raw.githubusercontent.com/Alliebrooke2023/agentic-orchestration/claude/jarvis-cam-lag/cortex/get-cortex.ps1 | iex
# Asks y/n before each part. Each installer then asks again before every overwrite, pip install and download.
# Deletes nothing of yours: only its own temp files in %TEMP%. Leaves C:\swarm\jarvis alone.
& {
  $ErrorActionPreference = "Stop"
  $ProgressPreference = "SilentlyContinue"   # downloads are 10x slower with the progress bar on
  $branch = if ($env:JARVIS_BRANCH) { $env:JARVIS_BRANCH } else { "claude/jarvis-cam-lag" }
  $url = "https://codeload.github.com/Alliebrooke2023/agentic-orchestration/zip/refs/heads/$branch"
  $zip = Join-Path $env:TEMP "cortex-get.zip"
  $tmp = Join-Path $env:TEMP "cortex-get"
  $ps = (Get-Process -Id $PID).Path           # same PowerShell you're in, for the child installers
  function Ask($q) { (Read-Host "$q (y/n)").Trim().ToLower() -eq "y" }
  function Get-Zip($from, $to) {
    # The zip is ~1.2 MB, but slow or dropping internet can still time it out. 3 tries with a 5-minute
    # limit each, then Windows' own curl.exe, which retries by itself. Returns $true when the zip arrived.
    for ($try = 1; $try -le 3; $try++) {
      try { Invoke-WebRequest $from -OutFile $to -UseBasicParsing -TimeoutSec 300 -ErrorAction Stop; return $true }
      catch { Write-Host "  download try $try of 3 failed: $($_.Exception.Message)" -ForegroundColor Yellow; Start-Sleep -Seconds (5 * $try) }
    }
    if (Get-Command curl.exe -ErrorAction SilentlyContinue) {
      Write-Host "  trying Windows curl.exe instead..." -ForegroundColor Yellow
      $ErrorActionPreference = "Continue"
      & curl.exe -fsSL --retry 5 --retry-delay 5 --connect-timeout 30 --max-time 600 -o $to $from
      if ($LASTEXITCODE -eq 0 -and (Test-Path $to)) { return $true }
    }
    return $false
  }
  function Run-Installer($file, $argList) {
    # -ExecutionPolicy Bypass only for this one child process. Your machine's policy is not changed.
    & $ps -NoProfile -ExecutionPolicy Bypass -File $file @argList
    if ($LASTEXITCODE -ne 0) { Write-Host "  that part stopped (exit $LASTEXITCODE). Going on." -ForegroundColor Yellow }
  }

  Write-Host "Downloading the Cortex stack ($branch)..." -ForegroundColor Cyan
  if (-not (Get-Zip $url $zip)) {
    Write-Host "Couldn't download from GitHub. This PC's internet looks slow or down right now. Nothing was changed; run the same command again when it's back." -ForegroundColor Red; return
  }
  if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }   # temp copy from an earlier run only
  Expand-Archive $zip $tmp
  $root = Join-Path $tmp ("agentic-orchestration-" + ($branch -replace "/", "-"))
  if (-not (Test-Path "$root\cortex\voice") -or -not (Test-Path "$root\jarvis")) {
    Write-Host "Download didn't have the jarvis and cortex folders. Stopping." -ForegroundColor Red; return
  }

  # ---- 1/3 hand HUD (standalone, http://127.0.0.1:8481)
  $old = "C:\swarm\jarvis"
  $new = if ($env:JARVIS_DEST) { $env:JARVIS_DEST } else { "C:\swarm\jarvis-new" }
  $hud = $false
  if (Test-Path $new) {
    Write-Host "1/3 Hand HUD: $new already exists, not touching it." -ForegroundColor Yellow; $hud = $true
  } elseif (Ask "1/3 Hand HUD: put the new tracker in ${new}?") {
    Copy-Item "$root\jarvis" $new -Recurse
    if (Test-Path "$old\vendor") { Write-Host "  copying hand-tracking libs from $old"; Copy-Item "$old\vendor" "$new\vendor" -Recurse }
    if (Test-Path "$old\jarvis.json") { Write-Host "  keeping your gesture map"; Copy-Item "$old\jarvis.json" "$new\jarvis.json" -Force }
    $hud = $true
  }

  # ---- 2/3 voice ("hey Jarvis", port 8460) into your JARVIS app (port 5055)
  if (Ask "2/3 Voice: add 'hey Jarvis' to your JARVIS app?") {
    $j = "$env:USERPROFILE\AISuite\jarvis2"
    if (-not (Test-Path "$j\app.py")) { $j = (Read-Host "No app.py in $j. Paste your JARVIS folder (blank = skip voice)").Trim('" ') }
    if ($j -and (Test-Path "$j\app.py")) { Run-Installer "$root\cortex\voice\install_voice.ps1" @("-Jarvis", $j) }
    else { Write-Host "  skipped voice (no JARVIS app.py found)." -ForegroundColor Yellow }
  }

  # ---- 3/3 dashboard (http://127.0.0.1:8490)
  if (Ask "3/3 Dashboard: set it up in C:\swarm\dashboard?") {
    Run-Installer "$root\cortex\dashboard\install.ps1" @("-Dest", "C:\swarm\dashboard")
  }

  Set-Location $env:USERPROFILE
  Remove-Item $zip, $tmp -Recurse -Force   # temp files only
  Write-Host ""
  Write-Host "Start them:" -ForegroundColor Cyan
  Write-Host "  HUD:        cd $new; .\jarvis.bat   (pick 2, tap Vision ON)"
  Write-Host "  Voice:      start_voice.cmd in your JARVIS folder, then say 'hey Jarvis'"
  Write-Host "  Dashboard:  C:\swarm\dashboard\start_dash.cmd   (http://127.0.0.1:8490)"
  if ($hud -and (Ask "Start the hand HUD now?")) { Set-Location $new; & .\jarvis.bat }
}
