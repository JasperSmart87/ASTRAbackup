# Install Discord file tools. Not run from this checkout.
# Live dialogue_context.py is not in the staging checkout; this step patches
# the file on the machine, after checking it still gates Discord with _REMOTE_TOOLS.
# Does not write sleep_ledger.
# Backup: C:\Astra\backups\20261110-discord-file-tools
param(
    [string]$Root = "C:\Astra\ASTRA-main",
    [int]$Port = 5000,
    [switch]$DiscordFileTools,
    [switch]$Detached
)
$ErrorActionPreference = "Stop"
$Reason = "labelled restart: Discord file tools (asked by Wren for Jasper)"
$Backup = "C:\Astra\backups\20261110-discord-file-tools"
$Neutral = Join-Path $env:ProgramData "dft-20261110"
if ($Neutral -match "astra") { throw "The detached path must not contain 'astra'." }

function Get-Sha256([string]$Path) {
    return (Get-FileHash -Algorithm SHA256 -Path $Path).Hash.ToLowerInvariant()
}
function Resolve-Live([string]$Root) {
    foreach ($candidate in @($Root, (Join-Path $Root "src"))) {
        if (Test-Path (Join-Path $candidate "dialogue_context.py")) { return $candidate }
    }
    throw "dialogue_context.py was not found under $Root"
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
function Start-Astra([string]$Tree, [int]$Port) {
    if (Test-PortUp $Port) { throw "She is still up on port $Port. Refusing a second instance." }
    $bat = Join-Path $Tree "run_astra.bat"
    if (-not (Test-Path $bat)) { throw "run_astra.bat is not in $Tree" }
    Start-Process -FilePath "$env:SystemRoot\explorer.exe" -ArgumentList "`"$bat`""
}

if (-not $Detached) {
    New-Item -ItemType Directory -Force -Path $Neutral | Out-Null
    $here = Split-Path -Parent $MyInvocation.MyCommand.Path
    foreach ($name in @("install_dft.ps1", "discord_file_tools.py")) {
        Copy-Item -Force (Join-Path $here $name) (Join-Path $Neutral $name)
    }
    $apply = Join-Path $Neutral "integrate"
    New-Item -ItemType Directory -Force -Path $apply | Out-Null
    Copy-Item -Force (Join-Path $here "integrate\apply_discord_file_tools.py") (Join-Path $apply "apply_discord_file_tools.py")
    $forward = @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $Neutral "install_dft.ps1"),
        "-Detached", "-Root", $Root, "-Port", "$Port"
    )
    if ($DiscordFileTools) { $forward += "-DiscordFileTools" }
    Start-Process -FilePath "powershell.exe" -ArgumentList $forward -WindowStyle Hidden | Out-Null
    exit 0
}

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$live = Resolve-Live $Root
$target = Join-Path $live "dialogue_context.py"
$module = Join-Path $live "discord_file_tools.py"
if (Test-Path $Backup) { throw "Backup already exists: $Backup" }
New-Item -ItemType Directory -Force -Path $Backup | Out-Null
Copy-Item -Force $target (Join-Path $Backup "dialogue_context.py")
$before = Get-Sha256 $target
Set-Content -Path (Join-Path $Backup "PREIMAGE_SHA256.txt") -Value $before -Encoding ascii
$raw = Get-Content -Raw -Path $target
if ($raw -notmatch '_REMOTE_TOOLS') { throw "Live dialogue_context.py has no _REMOTE_TOOLS. Nothing was changed." }
if ($raw -match '_file_discord_names') { throw "Live dialogue_context.py is already patched." }
$copied = $false
$stopped = $false
$started = $false
$healthy = $false
try {
    Copy-Item -Force (Join-Path $here "discord_file_tools.py") $module
    $copied = $true
    & python (Join-Path $here "integrate\apply_discord_file_tools.py") $target
    if ($LASTEXITCODE -ne 0) { throw "The dialogue_context.py patch failed." }
    $after = Get-Sha256 $target
    if ($after -eq $before) { throw "dialogue_context.py did not change." }
    Set-Content -Path (Join-Path $Backup "TARGET_SHA256.txt") -Value $after -Encoding ascii
    $body = @{ mode = "now"; by = "Jasper"; reason = $Reason } | ConvertTo-Json
    Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$Port/api/shutdown" -ContentType "application/json" -Body $body | Out-Null
    Wait-PortClosed $Port
    $stopped = $true
    if (Test-PortUp $Port) { throw "She is still up on port $Port. Refusing a second instance." }
    if ($DiscordFileTools) { [Environment]::SetEnvironmentVariable("ASTRA_FILE_DISCORD_TOOLS", "1", "User") }
    $prior = @(Get-TreePython $Root | ForEach-Object { [int]$_.ProcessId })
    Start-Astra $Root $Port
    $started = $true
    try {
        Wait-Ready $Root $Port $prior | Out-Null
    } catch {
        Stop-TreePython $Root $Port
        throw
    }
    $healthy = $true
    Write-Output "Discord file tools are in place. She is back. Pre-image $before target $after."
} catch {
    Write-Output ("Install failed: " + $_.Exception.Message)
    if ($started -and -not $healthy) { Stop-TreePython $Root $Port }
    if (Test-Path (Join-Path $Backup "dialogue_context.py")) {
        Copy-Item -Force (Join-Path $Backup "dialogue_context.py") $target
    }
    if ($copied -and -not (Test-Path (Join-Path $Backup "discord_file_tools.py")) -and (Test-Path $module)) {
        Remove-Item -Force $module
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
