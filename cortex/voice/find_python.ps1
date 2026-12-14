# cortex/voice/find_python.ps1 -- finds or sets up the Python that voice runs on. Dot-source it, then call Get-VoicePython.
# Voice needs Python 3.10 to 3.13 (the speech libraries are not tested on 3.14).
# It gets its own env (.voice-venv) so JARVIS's own Python and packages stay untouched.
# Skips the Microsoft Store "python" stub, which only opens the Store.
# Native commands inside functions go to Out-Host, so only the path comes back from Get-VoicePython.

function Get-PyInfo($exe, $pre) {
    # Returns @{ Ver; Path } for a Python that really runs, else $null.
    $ErrorActionPreference = "Continue"
    try {
        $out = & $exe @pre -c "import sys; print('%d.%d|%s' % (sys.version_info[0], sys.version_info[1], sys.executable))" 2>$null
        if ($LASTEXITCODE -eq 0 -and "$out" -match '^(\d+\.\d+)\|(.+)$') { return @{ Ver = [version]$Matches[1]; Path = $Matches[2].Trim() } }
    } catch { }
    return $null
}

function Test-VoiceVer($info) { $info -and $info.Ver -ge [version]"3.10" -and $info.Ver -lt [version]"3.14" }

function Find-BasePython {
    $c = @()
    foreach ($m in "3.12", "3.13", "3.11", "3.10") { $c += @{ Exe = "py"; Pre = @("-$m") } }   # Windows py launcher
    $c += @{ Exe = "python"; Pre = @() }
    $c += @{ Exe = "python3"; Pre = @() }
    foreach ($m in "312", "313", "311", "310") {
        $c += @{ Exe = "$env:LOCALAPPDATA\Programs\Python\Python$m\python.exe"; Pre = @() }   # python.org / winget, per user
        $c += @{ Exe = "$env:ProgramFiles\Python$m\python.exe"; Pre = @() }                    # python.org, all users
    }
    foreach ($x in $c) {
        if (-not (Get-Command $x.Exe -ErrorAction SilentlyContinue)) { continue }
        $info = Get-PyInfo $x.Exe $x.Pre
        if (Test-VoiceVer $info) { return $info }
        if ($info) { Write-Host "  skipping Python $($info.Ver) at $($info.Path) (voice needs 3.10 to 3.13)" }
    }
    return $null
}

function Install-Python312 {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Write-Host "winget isn't on this PC. Get Python 3.12 from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), then run this again." -ForegroundColor Yellow
        return $null
    }
    & winget install -e --id Python.Python.3.12 --scope user | Out-Host   # winget shows its own terms; answer them yourself
    return Find-BasePython
}

function Invoke-VoicePip($py, [string[]]$pkgs) {
    # pip install into the voice env, built for slow or dropping internet (tested down to ~30 kB/s):
    # - first brings pip itself up to date, because pip 25.1+ can RESUME a half-downloaded file
    #   instead of starting a 37 MB wheel over after every stall;
    # - 2-minute read timeout, 10 retries per connection, 30 resumes per file, wheels first;
    # - the whole install tried up to 5 times. Finished files stay in pip's cache between tries and runs.
    # Returns $true when pip finished. Output goes to the screen, not the return value.
    $ErrorActionPreference = "Continue"   # pip's warnings on stderr are not failures; the exit code decides
    $env:PIP_DISABLE_PIP_VERSION_CHECK = "1"
    $net = @("--timeout", "120", "--retries", "10")
    if (-not ((& $py -m pip install --help) -match "--resume-retries")) {
        Write-Host "  updating pip first, so slow downloads can resume instead of restarting..."
        for ($try = 1; $try -le 3; $try++) {
            & $py -m pip install --quiet @net --upgrade pip | Out-Host
            if ($LASTEXITCODE -eq 0) { break }
        }
    }
    if ((& $py -m pip install --help) -match "--resume-retries") { $net += @("--resume-retries", "30") }
    else { Write-Host "  pip couldn't update; going on without resume (big files restart if the connection stalls)." -ForegroundColor Yellow }
    for ($try = 1; $try -le 5; $try++) {
        if ($try -gt 1) { Write-Host "  pip try $try of 5 (the connection dropped; finished files are kept)..." -ForegroundColor Yellow }
        & $py -m pip install @net --prefer-binary @pkgs | Out-Host
        if ($LASTEXITCODE -eq 0) { return $true }
    }
    Write-Host "  pip still couldn't finish. The internet on this PC is very slow or dropping. Run this again: it reuses everything already downloaded." -ForegroundColor Red
    return $false
}

function Save-VoiceFile($url, $out) {
    # Download with 3 tries, for slow links. Writes only $out.
    for ($try = 1; $try -le 3; $try++) {
        try { Invoke-WebRequest $url -OutFile $out -UseBasicParsing -TimeoutSec 600 -ErrorAction Stop; return }
        catch { if ($try -eq 3) { throw }; Write-Host "  download dropped, try $($try + 1) of 3..." -ForegroundColor Yellow }
    }
}

function Get-VoicePython($dir) {
    # Returns the path to .voice-venv\Scripts\python.exe in $dir, making it if needed (asks first). $null = stop.
    $venv = Join-Path $dir ".voice-venv"
    $vpy = Join-Path $venv "Scripts\python.exe"
    $have = if (Test-Path $vpy) { Get-PyInfo $vpy @() } else { $null }
    if (Test-VoiceVer $have) { Write-Host "python: $vpy ($($have.Ver), voice env)"; return $vpy }
    if ($have) { Write-Host "  $venv has Python $($have.Ver), which voice can't use. Not touching it: rename or remove that folder yourself, then run this again." -ForegroundColor Yellow; return $null }

    $base = Find-BasePython
    if (-not $base) {
        Write-Host "No Python 3.10 to 3.13 found on this PC." -ForegroundColor Yellow
        if (Ask "Install Python 3.12 for your user with winget (~25 MB, from Microsoft's package source)?") { $base = Install-Python312 }
        if (-not $base) { Write-Host "No usable Python, so voice can't install yet. Nothing was changed." -ForegroundColor Red; return $null }
    }
    Write-Host "found Python $($base.Ver): $($base.Path)"
    if (-not (Ask "Make a separate Python env for voice at ${venv}? (JARVIS's own Python stays as it is)")) {
        Write-Host "Stopped. Nothing was changed."; return $null
    }
    & $base.Path -m venv $venv | Out-Host
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $vpy)) { Write-Host "Couldn't make $venv." -ForegroundColor Red; return $null }
    $ErrorActionPreference = "Continue"
    & $vpy -m pip install --quiet --timeout 120 --retries 10 --upgrade pip | Out-Host   # nice to have; if a slow link stops it, voice still installs
    Write-Host "python: $vpy ($($base.Ver), voice env)"
    return $vpy
}
