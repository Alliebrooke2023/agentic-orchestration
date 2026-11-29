# %USERPROFILE%\Downloads\jarvis_dashboard\install.ps1
# Copies the JARVIS dashboard into C:\swarm\dashboard (or -Dest). Asks before every overwrite. Deletes nothing.
# No pip installs: Python stdlib only.
param([string]$Dest = "C:\swarm\dashboard")
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$Src = $PSScriptRoot

function Ask($q) { (Read-Host "$q (y/n)").Trim().ToLower() -eq "y" }

Write-Host "JARVIS dashboard installer"
Write-Host "From: $Src"
Write-Host "To:   $Dest"
if (-not (Ask "Install to ${Dest}?")) { Write-Host "Stopped. Nothing copied."; exit 0 }

$files = Get-ChildItem -Path $Src -Recurse -File | Where-Object {
  $_.FullName -notmatch '\\(evidence|__pycache__)\\' -and $_.Name -notlike '*.bak' -and $_.Name -ne "install.ps1" -and $_.Extension -ne ".pyc"
}
$copied = 0; $kept = 0
foreach ($f in $files) {
  $rel = $f.FullName.Substring($Src.Length).TrimStart('\')
  $to = Join-Path $Dest $rel
  New-Item -ItemType Directory -Force -Path (Split-Path $to) | Out-Null
  if (Test-Path $to) {
    if ((Get-FileHash $to).Hash -eq (Get-FileHash $f.FullName).Hash) { continue }
    $q = if ($rel -eq "dash.json") { "dash.json already exists (your IPs/settings). Overwrite it with the default?" } else { "Overwrite $rel ?" }
    if (-not (Ask $q)) { Write-Host "  kept yours: $rel"; $kept++; continue }
    $bak = "$to.$(Get-Date -Format yyyyMMdd-HHmmss).bak"
    Copy-Item $to $bak
    Write-Host "  backup: $bak"
  }
  Copy-Item $f.FullName $to -Force
  $copied++
}
Write-Host "Copied $copied file(s), kept $kept of yours."

$exe = $null; $pre = @()
if (Get-Command python -ErrorAction SilentlyContinue) { $exe = "python" }
elseif (Get-Command py -ErrorAction SilentlyContinue) { $exe = "py"; $pre = @("-3") }
if (-not $exe) { Write-Host "Python not found. Install Python 3.10+ then run start_dash.cmd."; exit 0 }

Push-Location $Dest
try {
  if (Ask "Run the tests now (about 10 s, uses fake servers only)?") {
    & $exe @pre -m unittest discover -s tests -p "test_*.py"
  }
  if (Ask "Check what the dashboard can reach now?") {
    & $exe @pre dash_server.py --check
  }
} finally { Pop-Location }

Write-Host ""
Write-Host "Done. Start it:"
Write-Host "  cd $Dest"
Write-Host "  .\start_dash.cmd"
Write-Host "Layout preview with fake data:  .\start_dash.cmd --demo"
Write-Host "Then set Aria Base / S25 Tailscale IPs and printer urls in dash.json."
