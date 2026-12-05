# Install the staged file-arrival package. Not run from this checkout.
# Does not write sleep_ledger. Does not overwrite app.py or templates/index.html
# (those carry ASTRA_UI_PLUS_MENU from 10 Nov 08:13).
# Backup: C:\Astra\backups\20261110-file-arrival
# The work runs from a detached copy whose path does not contain "astra".
param(
    [string]$Root = "C:\Astra\ASTRA-main",
    [int]$Port = 5000,
    [switch]$ArrivalEvent,
    [switch]$ReadRoute,
    [switch]$ClaimGround,
    [switch]$Detached
)
$ErrorActionPreference = "Stop"
$Reason = "labelled restart: file-arrival install"
$Backup = "C:\Astra\backups\20261110-file-arrival"
$Neutral = Join-Path $env:ProgramData "fa-20261110"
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
        if (Test-Path (Join-Path $candidate "memory_agent.py")) { return $candidate }
    }
    throw "memory_agent.py was not found under $Root"
}
function Test-PortUp([int]$Port) {
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $client.Connect("127.0.0.1", $Port)
        $client.Close()
        return $true
    } catch { return $false }
}
function Wait-Port([int]$Port, [bool]$Open, [int]$Seconds) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    do {
        $up = Test-PortUp $Port
        if ($up -eq $Open) { return }
        Start-Sleep -Milliseconds 400
    } while ((Get-Date) -lt $deadline)
    throw $(if ($Open) { "She did not come back on port $Port." } else { "She did not stop on port $Port." })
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
function Stop-TreePython([string]$Tree, [int]$Port, [string]$Why) {
    if (Test-Http200 $Port) {
        try {
            $body = @{ mode = "now"; by = "Jasper"; reason = $Why } | ConvertTo-Json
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
function Start-Astra([string]$Tree, [int]$Port) {
    if (Test-PortUp $Port) { throw "She is still up on port $Port. Refusing a second instance." }
    $bat = Join-Path $Tree "run_astra.bat"
    if (-not (Test-Path $bat)) { throw "run_astra.bat is not in $Tree" }
    # explorer.exe opens a fresh console for the logged-on user, so User env is inherited.
    Start-Process -FilePath "$env:SystemRoot\explorer.exe" -ArgumentList "`"$bat`""
}
function Set-ChosenSwitch([string]$Name, [bool]$On) {
    if ($On) { [Environment]::SetEnvironmentVariable($Name, "1", "User") }
}

if (-not $Detached) {
    New-Item -ItemType Directory -Force -Path $Neutral | Out-Null
    $here = Split-Path -Parent $MyInvocation.MyCommand.Path
    Copy-Item -Force $PSCommandPath (Join-Path $Neutral "install_fa.ps1")
    Copy-Item -Force (Join-Path $here "MANIFEST.json") (Join-Path $Neutral "MANIFEST.json")
    if (Test-Path (Join-Path $Neutral "patched")) { Remove-Item -Recurse -Force (Join-Path $Neutral "patched") }
    Copy-Item -Recurse -Force (Join-Path $here "patched") (Join-Path $Neutral "patched")
    $forward = @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $Neutral "install_fa.ps1"),
        "-Detached", "-Root", $Root, "-Port", "$Port"
    )
    if ($ArrivalEvent) { $forward += "-ArrivalEvent" }
    if ($ReadRoute) { $forward += "-ReadRoute" }
    if ($ClaimGround) { $forward += "-ClaimGround" }
    Start-Process -FilePath "powershell.exe" -ArgumentList $forward -WindowStyle Hidden | Out-Null
    exit 0
}

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$manifest = Get-Content -Raw -Path (Join-Path $here "MANIFEST.json") | ConvertFrom-Json
$live = Resolve-Live $Root
$payload = Join-Path $here "patched"
$map = @(
    @{ Name = "astra_discord.py"; Rel = "astra_discord.py" },
    @{ Name = "memory_agent.py"; Rel = "memory_agent.py" },
    @{ Name = "file_tools.py"; Rel = "file_tools.py" },
    @{ Name = "static/js/astra_file_button.js"; Rel = "static\js\astra_file_button.js" },
    @{ Name = "file_arrival.py"; Rel = "file_arrival.py" }
)
$check = @(
    @{ Name = "project_tools.py"; Rel = "project_tools.py" },
    @{ Name = "daily_tools.py"; Rel = "daily_tools.py" },
    @{ Name = "app.py"; Rel = "app.py" },
    @{ Name = "dream_exec.py"; Rel = "dream_exec.py" },
    @{ Name = "templates/index.html"; Rel = "templates\index.html" }
)
foreach ($item in ($map + $check)) {
    $row = Get-Row $manifest $item.Name
    $dest = Join-Path $live $item.Rel
    if ($item.Name -eq "file_arrival.py" -and -not (Test-Path $dest)) { continue }
    if (-not (Test-Path $dest)) { throw "Missing live file $dest" }
    $got = Get-Sha256 $dest
    if ($got -ne $row.preimage_sha256) { throw "Pre-image mismatch for $($item.Name): $got" }
}
if (Test-Path $Backup) { throw "Backup already exists: $Backup" }
New-Item -ItemType Directory -Force -Path $Backup | Out-Null
$copied = @()
$stopped = $false
$started = $false
$healthy = $false
try {
    foreach ($item in $map) {
        $dest = Join-Path $live $item.Rel
        $source = Join-Path $payload ($item.Name -replace "/", "\")
        if (-not (Test-Path $source)) { throw "Payload missing $source" }
        if (Test-Path $dest) {
            $kept = Join-Path $Backup $item.Rel
            New-Item -ItemType Directory -Force -Path (Split-Path -Parent $kept) | Out-Null
            Copy-Item -Force $dest $kept
        }
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dest) | Out-Null
        Copy-Item -Force $source $dest
        $copied += $item
        $want = (Get-Row $manifest $item.Name).target_sha256
        $got = Get-Sha256 $dest
        if ($got -ne $want) { throw "Target mismatch for $($item.Name): $got" }
    }
    $body = @{ mode = "now"; by = "Jasper"; reason = $Reason } | ConvertTo-Json
    Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$Port/api/shutdown" -ContentType "application/json" -Body $body | Out-Null
    Wait-Port $Port $false 360
    $stopped = $true
    if (Test-PortUp $Port) { throw "She is still up on port $Port. Refusing a second instance." }
    Set-ChosenSwitch "ASTRA_FILE_ARRIVAL_EVENT" $ArrivalEvent
    Set-ChosenSwitch "ASTRA_FILE_READ_ROUTE" $ReadRoute
    Set-ChosenSwitch "ASTRA_ACTION_CLAIM_GROUND" $ClaimGround
    $prior = @(Get-TreePython $Root | ForEach-Object { [int]$_.ProcessId })
    Start-Astra $Root $Port
    $started = $true
    try {
        Wait-Ready $Root $Port $prior | Out-Null
    } catch {
        Stop-TreePython $Root $Port $Reason
        throw
    }
    $healthy = $true
    Write-Output "File-arrival install is in place. She is back. The three switches were set only when their parameters were passed, and they are meant to go on together."
} catch {
    Write-Output ("Install failed: " + $_.Exception.Message)
    if ($started -and -not $healthy) { Stop-TreePython $Root $Port $Reason }
    foreach ($item in $copied) {
        $dest = Join-Path $live $item.Rel
        $kept = Join-Path $Backup $item.Rel
        if (Test-Path $kept) { Copy-Item -Force $kept $dest }
        elseif ($item.Name -eq "file_arrival.py" -and (Test-Path $dest)) { Remove-Item -Force $dest }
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
