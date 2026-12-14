# jarvis/get-jarvis.ps1 -- one-command setup of a Jarvis branch into its own folder on Cortex.
# Run in PowerShell:
#   irm https://raw.githubusercontent.com/Alliebrooke2023/agentic-orchestration/claude/jarvis-cam-lag/jarvis/get-jarvis.ps1 | iex
# Leaves C:\swarm\jarvis alone. Stops without changing anything if the target folder already exists.
# Copies vendor\ (hand-tracking libs) and jarvis.json (your gesture map) from C:\swarm\jarvis when present.
& {
  $ErrorActionPreference = "Stop"
  $branch = if ($env:JARVIS_BRANCH) { $env:JARVIS_BRANCH } else { "claude/jarvis-cam-lag" }
  $old = "C:\swarm\jarvis"
  $new = if ($env:JARVIS_DEST) { $env:JARVIS_DEST } else { "C:\swarm\jarvis-new" }
  $url = "https://codeload.github.com/Alliebrooke2023/agentic-orchestration/zip/refs/heads/$branch"
  $zip = Join-Path $env:TEMP "jarvis-get.zip"
  $tmp = Join-Path $env:TEMP "jarvis-get"

  if (Test-Path $new) {
    Write-Host "$new already exists - not touching it. To run it: cd $new; .\jarvis.bat"
    return
  }
  Write-Host "Downloading Jarvis ($branch)..."
  Invoke-WebRequest $url -OutFile $zip -UseBasicParsing
  if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }   # temp copy from an earlier run only
  Expand-Archive $zip $tmp
  $src = Join-Path $tmp ("agentic-orchestration-" + ($branch -replace "/", "-") + "\jarvis")
  if (-not (Test-Path $src)) { Write-Host "Download did not contain a jarvis folder."; return }
  Copy-Item $src $new -Recurse
  if (Test-Path "$old\vendor") { Write-Host "Copying hand-tracking libs..."; Copy-Item "$old\vendor" "$new\vendor" -Recurse }
  if (Test-Path "$old\jarvis.json") { Write-Host "Keeping your gesture map..."; Copy-Item "$old\jarvis.json" "$new\jarvis.json" -Force }
  Remove-Item $zip, $tmp -Recurse -Force   # temp files only
  Write-Host "Done. Pick 2 (Run), tap Vision ON, pick your camera."
  Set-Location $new
  & .\jarvis.bat
}
