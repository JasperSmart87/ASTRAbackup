# Roll back the quote-first install from C:\Astra\backups\20261110-quote-first.
# Restores only the Python files and User switches this install recorded.
# Removes read_quotes.py when this install created it.
# Does not write sleep_ledger. Shutdown is the next call after the backup check.
param(
    [string]$Root = "C:\Astra\ASTRA-main",
    [int]$Port = 5000,
    [switch]$Detached
)
$ErrorActionPreference = "Stop"
$Reason = "labelled restart: quote-first rollback (asked by Wren for Jasper)"
$Backup = "C:\Astra\backups\20261110-quote-first"
$Neutral = Join-Path $env:ProgramData "qf-20261110-rollback"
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

if (-not $Detached) {
    if (-not (Test-Path $Backup)) { throw "No backup at $Backup" }
    New-Item -ItemType Directory -Force -Path $Neutral | Out-Null
    Copy-Item -Force $PSCommandPath (Join-Path $Neutral "ROLLBACK_qf.ps1")
    $forward = @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $Neutral "ROLLBACK_qf.ps1"),
        "-Detached", "-Root", $Root, "-Port", "$Port"
    )
    Start-Process -FilePath "powershell.exe" -ArgumentList $forward -WindowStyle Hidden | Out-Null
    exit 0
}

if (-not (Test-Path $Backup)) { throw "No backup at $Backup" }
$live = Resolve-Live $Root
try {
    $body = @{ mode = "now"; by = "Jasper"; reason = $Reason } | ConvertTo-Json
    Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$Port/api/shutdown" -ContentType "application/json" -Body $body | Out-Null
    Wait-PortClosed $Port
    foreach ($name in @("memory_agent.py", "file_arrival.py")) {
        $kept = Join-Path $Backup $name
        if (Test-Path $kept) { Copy-Item -Force $kept (Join-Path $live $name) }
    }
    $created = Join-Path $Backup "CREATED.txt"
    $quote = Join-Path $live "read_quotes.py"
    if (Test-Path (Join-Path $Backup "read_quotes.py")) {
        Copy-Item -Force (Join-Path $Backup "read_quotes.py") $quote
    } elseif ((Test-Path $created) -and (Test-Path $quote)) {
        Remove-Item -Force $quote
    }
    Restore-RecordedSwitches $Backup
    $prior = @(Get-TreePython $Root | ForEach-Object { [int]$_.ProcessId })
    Start-Astra $Root $Port
    Wait-Ready $Root $Port $prior | Out-Null
    Write-Output "Quote-first rollback is in place. She is back."
} catch {
    Write-Output ("Rollback failed: " + $_.Exception.Message)
    throw
}
