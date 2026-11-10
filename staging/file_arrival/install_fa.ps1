# Install the staged file-arrival package. Not run from this checkout.
# Backup: C:\Astra\backups\20261110-file-arrival
# The work runs from a detached copy whose path does not contain "astra",
# so her shutdown cannot take the installer with it.
param(
    [string]$Root = "C:\Astra",
    [int]$Port = 5000,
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

if (-not $Detached) {
    New-Item -ItemType Directory -Force -Path $Neutral | Out-Null
    $here = Split-Path -Parent $MyInvocation.MyCommand.Path
    Copy-Item -Force $PSCommandPath (Join-Path $Neutral "install_fa.ps1")
    Copy-Item -Force (Join-Path $here "MANIFEST.json") (Join-Path $Neutral "MANIFEST.json")
    if (Test-Path (Join-Path $Neutral "patched")) { Remove-Item -Recurse -Force (Join-Path $Neutral "patched") }
    Copy-Item -Recurse -Force (Join-Path $here "patched") (Join-Path $Neutral "patched")
    Start-Process -FilePath "powershell.exe" -ArgumentList @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $Neutral "install_fa.ps1"),
        "-Detached", "-Root", $Root, "-Port", "$Port"
    ) -WindowStyle Hidden | Out-Null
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
    $stopped = $true
    $body = @{ mode = "now"; by = "Jasper"; reason = $Reason } | ConvertTo-Json
    Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$Port/api/shutdown" -ContentType "application/json" -Body $body | Out-Null
    Wait-Port $Port $false 45
    Start-Astra $Root
    Wait-Port $Port $true 90
    $healthy = $true
    Write-Output "File-arrival install is in place. Switches were left unset. She is back."
} catch {
    Write-Output ("Install failed: " + $_.Exception.Message)
    foreach ($item in $copied) {
        $dest = Join-Path $live $item.Rel
        $kept = Join-Path $Backup $item.Rel
        if (Test-Path $kept) { Copy-Item -Force $kept $dest }
        elseif ($item.Name -eq "file_arrival.py" -and (Test-Path $dest)) { Remove-Item -Force $dest }
    }
    if ($stopped -and -not $healthy) {
        try { Start-Astra $Root; Wait-Port $Port $true 90 } catch { Write-Output ("Relaunch after rollback failed: " + $_.Exception.Message) }
    }
    throw
}
