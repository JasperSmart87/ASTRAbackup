# Roll back the file-arrival install from C:\Astra\backups\20261110-file-arrival.
# Does not clear the four file-read switches. Does not write sleep_ledger.
param(
    [string]$Root = "C:\Astra",
    [int]$Port = 5000,
    [switch]$Detached
)
$ErrorActionPreference = "Stop"
$Reason = "labelled restart: file-arrival rollback"
$Backup = "C:\Astra\backups\20261110-file-arrival"
$Neutral = Join-Path $env:ProgramData "fa-20261110-rollback"
if ($Neutral -match "astra") { throw "The detached path must not contain 'astra'." }

function Wait-Port([int]$Port, [bool]$Open, [int]$Seconds) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    do {
        $up = $false
        try {
            $client = New-Object System.Net.Sockets.TcpClient
            $client.Connect("127.0.0.1", $Port)
            $client.Close()
            $up = $true
        } catch { $up = $false }
        if ($up -eq $Open) { return }
        Start-Sleep -Milliseconds 400
    } while ((Get-Date) -lt $deadline)
    throw $(if ($Open) { "She did not come back on port $Port." } else { "She did not stop on port $Port." })
}
function Start-Astra([string]$Root) {
    $bat = Join-Path $Root "run_astra.bat"
    if (-not (Test-Path $bat)) { throw "run_astra.bat is not in $Root" }
    Start-Process -FilePath "cmd.exe" -ArgumentList @("/c", "`"$bat`"") -WorkingDirectory $Root | Out-Null
}
function Resolve-Live([string]$Root) {
    foreach ($candidate in @($Root, (Join-Path $Root "src"))) {
        if (Test-Path (Join-Path $candidate "memory_agent.py")) { return $candidate }
    }
    throw "memory_agent.py was not found under $Root"
}

if (-not $Detached) {
    if (-not (Test-Path $Backup)) { throw "No backup at $Backup. Nothing was changed." }
    New-Item -ItemType Directory -Force -Path $Neutral | Out-Null
    Copy-Item -Force $PSCommandPath (Join-Path $Neutral "ROLLBACK_fa.ps1")
    Start-Process -FilePath "powershell.exe" -ArgumentList @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $Neutral "ROLLBACK_fa.ps1"),
        "-Detached", "-Root", $Root, "-Port", "$Port"
    ) -WindowStyle Hidden | Out-Null
    exit 0
}

if (-not (Test-Path $Backup)) { throw "No backup at $Backup. She was not stopped." }
$live = Resolve-Live $Root
foreach ($name in @("ASTRA_FILE_ARRIVAL_EVENT", "ASTRA_FILE_READ_ROUTE", "ASTRA_ACTION_CLAIM_GROUND")) {
    [Environment]::SetEnvironmentVariable($name, $null, "User")
    Remove-Item "Env:$name" -ErrorAction SilentlyContinue
}
$stopped = $false
$healthy = $false
try {
    Get-ChildItem -Recurse -File $Backup | ForEach-Object {
        $rel = $_.FullName.Substring($Backup.Length).TrimStart("\")
        $dest = Join-Path $live $rel
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dest) | Out-Null
        Copy-Item -Force $_.FullName $dest
    }
    $added = Join-Path $live "file_arrival.py"
    $kept = Join-Path $Backup "file_arrival.py"
    if ((Test-Path $added) -and -not (Test-Path $kept)) { Remove-Item -Force $added }
    $stopped = $true
    $body = @{ mode = "now"; by = "Jasper"; reason = $Reason } | ConvertTo-Json
    Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$Port/api/shutdown" -ContentType "application/json" -Body $body | Out-Null
    Wait-Port $Port $false 45
    Start-Astra $Root
    Wait-Port $Port $true 90
    $healthy = $true
    Write-Output "File-arrival rollback restored the backup and she is back. The three new switches are unset."
} catch {
    if ($stopped -and -not $healthy) {
        try { Start-Astra $Root; Wait-Port $Port $true 90 } catch { Write-Output ("Relaunch failed: " + $_.Exception.Message) }
    }
    throw
}
