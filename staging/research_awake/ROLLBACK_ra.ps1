# Roll back awake research from C:\Astra\backups\20261110-research-awake.
# Restores only the Python files and User switches this install recorded.
# Does not write sleep_ledger.
param(
    [string]$Root = "C:\Astra\ASTRA-main",
    [int]$Port = 5000,
    [switch]$Detached
)
$ErrorActionPreference = "Stop"
$Reason = "labelled restart: awake-research rollback (asked by Wren for Jasper)"
$Backup = "C:\Astra\backups\20261110-research-awake"
$Neutral = Join-Path $env:ProgramData "ra-20261110-rollback"
if ($Neutral -match "astra") { throw "The detached path must not contain 'astra'." }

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
    throw "No HTTP 200 on http://127.0.0.1:$Port/ within 6 minutes."
}
function Start-Astra([string]$Tree, [int]$Port) {
    if (Test-PortUp $Port) { throw "She is still up on port $Port. Refusing a second instance." }
    $bat = Join-Path $Tree "run_astra.bat"
    if (-not (Test-Path $bat)) { throw "run_astra.bat is not in $Tree" }
    Start-Process -FilePath "$env:SystemRoot\explorer.exe" -ArgumentList "`"$bat`""
}

if (-not $Detached) {
    if (-not (Test-Path $Backup)) { throw "No backup at $Backup. Nothing was changed." }
    New-Item -ItemType Directory -Force -Path $Neutral | Out-Null
    Copy-Item -Force $PSCommandPath (Join-Path $Neutral "ROLLBACK_ra.ps1")
    Start-Process -FilePath "powershell.exe" -ArgumentList @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $Neutral "ROLLBACK_ra.ps1"),
        "-Detached", "-Root", $Root, "-Port", "$Port"
    ) -WindowStyle Hidden | Out-Null
    exit 0
}

$live = Resolve-Live $Root
$switchFile = Join-Path $Backup "SWITCHES.json"
if (Test-Path $switchFile) {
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
$stopped = $false
$healthy = $false
try {
    $body = @{ mode = "now"; by = "Jasper"; reason = $Reason } | ConvertTo-Json
    Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$Port/api/shutdown" -ContentType "application/json" -Body $body | Out-Null
    Wait-PortClosed $Port
    $stopped = $true
    if (Test-PortUp $Port) { throw "She is still up on port $Port. Refusing a second instance." }
    Get-ChildItem -File $Backup -Filter *.py | ForEach-Object {
        Copy-Item -Force $_.FullName (Join-Path $live $_.Name)
    }
    $added = Join-Path $live "research_awake.py"
    if ((Test-Path $added) -and -not (Test-Path (Join-Path $Backup "research_awake.py"))) { Remove-Item -Force $added }
    $prior = @(Get-TreePython $Root | ForEach-Object { [int]$_.ProcessId })
    Start-Astra $Root $Port
    Wait-Ready $Root $Port $prior | Out-Null
    $healthy = $true
    Write-Output "Awake-research rollback restored the backup and she is back."
} catch {
    if ($stopped -and -not $healthy) {
        try {
            Stop-TreePython $Root $Port
            if (-not (Test-PortUp $Port)) {
                $prior = @(Get-TreePython $Root | ForEach-Object { [int]$_.ProcessId })
                Start-Astra $Root $Port
                Wait-Ready $Root $Port $prior | Out-Null
            }
        } catch { Write-Output ("Relaunch failed: " + $_.Exception.Message) }
    }
    throw
}
