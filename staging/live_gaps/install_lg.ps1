# Install the live-gaps package. Not run from this checkout.
# Does not write sleep_ledger.
# Backup: C:\Astra\backups\20261110-live-gaps
param(
    [string]$Root = "C:\Astra\ASTRA-main",
    [int]$Port = 5000,
    [switch]$PageArgs,
    [switch]$ReceiptMatch,
    [switch]$UrlFetch,
    [switch]$ResearchFetch,
    [switch]$Deviate,
    [switch]$Detached
)
$ErrorActionPreference = "Stop"
$Reason = "labelled restart: paging, document fetch, and claim criterion (asked by Wren for Jasper)"
$Backup = "C:\Astra\backups\20261110-live-gaps"
$Neutral = Join-Path $env:ProgramData "lg-20261110"
if ($Neutral -match "astra") { throw "The detached path must not contain 'astra'." }

function Get-Sha256([string]$Path) {
    return (Get-FileHash -Algorithm SHA256 -Path $Path).Hash.ToLowerInvariant()
}
function Get-Row($Manifest, [string]$Name) {
    $prop = $Manifest.files.PSObject.Properties | Where-Object { $_.Name -eq $Name }
    if (-not $prop) { throw "MANIFEST has no $Name" }
    return $prop.Value
}
function Resolve-Live([string]$Root) {
    foreach ($candidate in @($Root, (Join-Path $Root "src"))) {
        if (Test-Path (Join-Path $candidate "dream_exec.py")) { return $candidate }
    }
    throw "dream_exec.py was not found under $Root"
}
function Test-PortUp([int]$Port) {
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $client.Connect("127.0.0.1", $Port)
        $client.Close()
        return $true
    } catch { return $false }
}
function Wait-PortClosed([int]$Port) {
    $deadline = (Get-Date).AddMinutes(6)
    do {
        if (-not (Test-PortUp $Port)) { return }
        Start-Sleep -Milliseconds 400
    } while ((Get-Date) -lt $deadline)
    throw "She did not stop on port $Port."
}
function Get-TreePython([string]$Tree) {
    $needle = $Tree.TrimEnd('\')
    @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        $_.Name -match '^(python|pythonw)\.exe$' -and $_.CommandLine -and
        $_.CommandLine -like '*app.py*' -and $_.CommandLine -like "*$needle*"
    })
}
function Test-Http200([int]$Port) {
    try {
        $resp = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/" -UseBasicParsing -TimeoutSec 4
        return [int]$resp.StatusCode -eq 200
    } catch { return $false }
}
function Stop-TreePython([string]$Tree, [int]$Port) {
    if (Test-Http200 $Port) {
        try {
            $body = @{ mode = "now"; by = "Jasper"; reason = $Reason } | ConvertTo-Json
            Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$Port/api/shutdown" -ContentType "application/json" -Body $body -TimeoutSec 15 | Out-Null
        } catch {}
    }
    $deadline = (Get-Date).AddSeconds(45)
    do {
        $procs = @(Get-TreePython $Tree)
        if (-not $procs) { return }
        if (-not (Test-Http200 $Port)) {
            foreach ($proc in $procs) { Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue }
        }
        Start-Sleep -Milliseconds 400
    } while ((Get-Date) -lt $deadline)
}
function Wait-Ready([string]$Tree, [int]$Port, [int[]]$Already) {
    $deadline = (Get-Date).AddMinutes(6)
    $seen = $null
    while ((Get-Date) -lt $deadline) {
        $procs = @(Get-TreePython $Tree | Where-Object { $Already -notcontains [int]$_.ProcessId })
        if ($seen -and -not ($procs | Where-Object { [int]$_.ProcessId -eq $seen })) {
            throw "The new process $seen exited before HTTP 200."
        }
        if (-not $seen -and $procs) { $seen = [int]$procs[0].ProcessId }
        if ($seen -and (Test-Http200 $Port)) { return $seen }
        Start-Sleep -Seconds 2
    }
    if ($seen) { throw "The new process $seen was still alive but HTTP 200 did not arrive within 6 minutes." }
    throw "No new process answered HTTP 200 on http://127.0.0.1:$Port/ within 6 minutes."
}
function Get-AstraPython([string]$Tree) {
    $venv = Join-Path $Tree ".venv\Scripts\python.exe"
    if (Test-Path $venv) { return $venv }
    return "python"
}
function Restore-RecordedSwitches([string]$BackupDir) {
    $switchFile = Join-Path $BackupDir "SWITCHES.json"
    if (-not (Test-Path $switchFile)) { return }
    $saved = Get-Content -Raw $switchFile | ConvertFrom-Json
    foreach ($prop in $saved.PSObject.Properties) {
        if ([string]::IsNullOrEmpty([string]$prop.Value)) {
            [Environment]::SetEnvironmentVariable($prop.Name, $null, "User")
            Remove-Item "Env:$($prop.Name)" -ErrorAction SilentlyContinue
        } else {
            [Environment]::SetEnvironmentVariable($prop.Name, [string]$prop.Value, "User")
        }
    }
}
function Start-Astra([string]$Tree, [int]$Port) {
    if (Test-PortUp $Port) { throw "She is still up on port $Port. Refusing a second instance." }
    $bat = Join-Path $Tree "run_astra.bat"
    if (-not (Test-Path $bat)) { throw "run_astra.bat is not in $Tree" }
    Start-Process -FilePath "$env:SystemRoot\explorer.exe" -ArgumentList "`"$bat`""
}
function Set-ChosenSwitch([string]$Name, [bool]$On) {
    if ($On) { [Environment]::SetEnvironmentVariable($Name, "1", "User") }
}

if (-not $Detached) {
    New-Item -ItemType Directory -Force -Path $Neutral | Out-Null
    $here = Split-Path -Parent $MyInvocation.MyCommand.Path
    Copy-Item -Force $PSCommandPath (Join-Path $Neutral "install_lg.ps1")
    Copy-Item -Force (Join-Path $here "MANIFEST.json") (Join-Path $Neutral "MANIFEST.json")
    if (Test-Path (Join-Path $Neutral "patched")) { Remove-Item -Recurse -Force (Join-Path $Neutral "patched") }
    Copy-Item -Recurse -Force (Join-Path $here "patched") (Join-Path $Neutral "patched")
    New-Item -ItemType Directory -Force -Path (Join-Path $Neutral "integrate") | Out-Null
    Copy-Item -Force (Join-Path $here "integrate\apply_live_gaps.py") (Join-Path $Neutral "integrate\apply_live_gaps.py")
    $forward = @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $Neutral "install_lg.ps1"),
        "-Detached", "-Root", $Root, "-Port", "$Port"
    )
    if ($PageArgs) { $forward += "-PageArgs" }
    if ($ReceiptMatch) { $forward += "-ReceiptMatch" }
    if ($UrlFetch) { $forward += "-UrlFetch" }
    if ($ResearchFetch) { $forward += "-ResearchFetch" }
    if ($Deviate) { $forward += "-Deviate" }
    Start-Process -FilePath "powershell.exe" -ArgumentList $forward -WindowStyle Hidden | Out-Null
    exit 0
}

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$manifest = Get-Content -Raw -Path (Join-Path $here "MANIFEST.json") | ConvertFrom-Json
$live = Resolve-Live $Root
$map = @(
    @{ Name = "live_gaps.py"; Rel = "live_gaps.py" },
    @{ Name = "file_arrival.py"; Rel = "file_arrival.py" },
    @{ Name = "file_tools.py"; Rel = "file_tools.py" },
    @{ Name = "learning_progress.py"; Rel = "learning_progress.py" },
    @{ Name = "dream_exec.py"; Rel = "dream_exec.py" }
)
$check = @(@{ Name = "daily_tools.py"; Rel = "daily_tools.py" })
foreach ($item in ($check + ($map | Where-Object { $_.Name -ne "live_gaps.py" }))) {
    $row = Get-Row $manifest $item.Name
    $dest = Join-Path $live $item.Rel
    if (-not (Test-Path $dest)) { throw "Missing live file $dest" }
    $got = Get-Sha256 $dest
    if ($got -ne $row.preimage_sha256) { throw "Pre-image mismatch for $($item.Name): $got" }
}
if (Test-Path $Backup) { throw "Backup already exists: $Backup" }
New-Item -ItemType Directory -Force -Path $Backup | Out-Null
foreach ($name in @("url_tools.py", "research_loop.py")) {
    $dest = Join-Path $live $name
    if (-not (Test-Path $dest)) { throw "Missing live file $dest" }
    $got = Get-Sha256 $dest
    $want = (Get-Row $manifest $name).preimage_sha256
    if ($got -ne $want) { throw "Pre-image mismatch for ${name}: $got" }
}
$copied = @()
$stopped = $false
$started = $false
$healthy = $false
try {
    $body = @{ mode = "now"; by = "Jasper"; reason = $Reason } | ConvertTo-Json
    Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$Port/api/shutdown" -ContentType "application/json" -Body $body | Out-Null
    Wait-PortClosed $Port
    $stopped = $true
    if (Test-PortUp $Port) { throw "She is still up on port $Port. Refusing a second instance." }
    foreach ($item in $map) {
        $dest = Join-Path $live $item.Rel
        $source = Join-Path (Join-Path $here "patched") $item.Name
        if (-not (Test-Path $source)) { throw "Payload missing $source" }
        if (Test-Path $dest) {
            Copy-Item -Force $dest (Join-Path $Backup $item.Rel)
        }
        Copy-Item -Force $source $dest
        $copied += $item.Name
        $want = (Get-Row $manifest $item.Name).target_sha256
        $got = Get-Sha256 $dest
        if ($got -ne $want) { throw "Target mismatch for $($item.Name): $got" }
    }
    foreach ($name in @("url_tools.py", "research_loop.py")) {
        $dest = Join-Path $live $name
        Copy-Item -Force $dest (Join-Path $Backup $name)
        & (Get-AstraPython $Root) (Join-Path $here "integrate\apply_live_gaps.py") --patch $dest
        if ($LASTEXITCODE -ne 0) { throw "Anchor patch failed for $name. Nothing else will be left half-applied." }
        $copied += $name
    }
    $switchState = @{}
    foreach ($pair in @(
        @{ Name = "ASTRA_FILE_PAGE_ARGS"; On = [bool]$PageArgs },
        @{ Name = "ASTRA_CLAIM_RECEIPT_MATCH"; On = [bool]$ReceiptMatch },
        @{ Name = "ASTRA_FILE_URL_FETCH"; On = [bool]$UrlFetch },
        @{ Name = "ASTRA_FILE_RESEARCH_FETCH"; On = [bool]$ResearchFetch },
        @{ Name = "ASTRA_CLAIM_CRITERION_DEVIATE"; On = [bool]$Deviate }
    )) {
        if (-not $pair.On) { continue }
        $switchState[$pair.Name] = [Environment]::GetEnvironmentVariable($pair.Name, "User")
        [Environment]::SetEnvironmentVariable($pair.Name, "1", "User")
    }
    $switchState | ConvertTo-Json | Set-Content (Join-Path $Backup "SWITCHES.json") -Encoding ascii
    $prior = @(Get-TreePython $Root | ForEach-Object { [int]$_.ProcessId })
    Start-Astra $Root $Port
    $started = $true
    try { Wait-Ready $Root $Port $prior | Out-Null } catch { Stop-TreePython $Root $Port; Restore-RecordedSwitches $Backup; throw }
    $healthy = $true
    Write-Output "Live-gaps install is in place. She is back. Switches were set only when their parameters were passed."
} catch {
    Write-Output ("Install failed: " + $_.Exception.Message)
    if ($started -and -not $healthy) { Stop-TreePython $Root $Port }
    Restore-RecordedSwitches $Backup
    foreach ($name in $copied) {
        $dest = Join-Path $live $name
        $kept = Join-Path $Backup $name
        if (Test-Path $kept) { Copy-Item -Force $kept $dest }
        elseif ($name -eq "live_gaps.py" -and (Test-Path $dest)) { Remove-Item -Force $dest }
    }
    if ($stopped -and -not $healthy) {
        try {
            if (-not (Test-PortUp $Port)) {
                $prior = @(Get-TreePython $Root | ForEach-Object { [int]$_.ProcessId })
                Start-Astra $Root $Port
                Wait-Ready $Root $Port $prior | Out-Null
            }
        } catch { Write-Output ("Relaunch after rollback failed: " + $_.Exception.Message) }
    }
    throw
}
