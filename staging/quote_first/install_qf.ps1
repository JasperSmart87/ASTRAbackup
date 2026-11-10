# Install quote-first reads. Not run from this checkout.
# Does not write sleep_ledger. Hash check aborts before shutdown. Shutdown is the next call.
# Backup: C:\Astra\backups\20261110-quote-first
param(
    [string]$Root = "C:\Astra\ASTRA-main",
    [int]$Port = 5000,
    [switch]$QuoteFirst,
    [switch]$NoBlank,
    [switch]$Detached
)
$ErrorActionPreference = "Stop"
$Reason = "labelled restart: quote-first reads (asked by Wren for Jasper)"
$Backup = "C:\Astra\backups\20261110-quote-first"
$Neutral = Join-Path $env:ProgramData "qf-20261110"
if ($Neutral -match "astra") { throw "The detached path must not contain 'astra'." }

function Get-Sha256([string]$Path) {
    return (Get-FileHash -Algorithm SHA256 -Path $Path).Hash.ToLowerInvariant()
}
function Get-CheckSha($Row, [string]$Path) {
    if ($Row.normalize_newlines) {
        $text = [System.IO.File]::ReadAllText($Path).Replace("`r`n", "`n")
        $sha = [System.Security.Cryptography.SHA256]::Create()
        $bytes = [System.Text.Encoding]::UTF8.GetBytes($text)
        return ([BitConverter]::ToString($sha.ComputeHash($bytes)) -replace '-', '').ToLowerInvariant()
    }
    return Get-Sha256 $Path
}
function Get-Row($Manifest, [string]$Name) {
    $prop = $Manifest.files.PSObject.Properties | Where-Object { $_.Name -eq $Name }
    if (-not $prop) { throw "MANIFEST has no $Name" }
    return $prop.Value
}
function Test-Allowed($Row, [string]$Got) {
    if ($Row.live_prefix) { return $Got.StartsWith([string]$Row.live_prefix) }
    $allowed = @()
    if ($Row.preimage_sha256) { $allowed += [string]$Row.preimage_sha256 }
    return $allowed -contains $Got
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

if (-not $Detached) {
    New-Item -ItemType Directory -Force -Path $Neutral | Out-Null
    $here = Split-Path -Parent $MyInvocation.MyCommand.Path
    Copy-Item -Force $PSCommandPath (Join-Path $Neutral "install_qf.ps1")
    Copy-Item -Force (Join-Path $here "MANIFEST.json") (Join-Path $Neutral "MANIFEST.json")
    Copy-Item -Force (Join-Path $here "read_quotes.py") (Join-Path $Neutral "read_quotes.py")
    New-Item -ItemType Directory -Force -Path (Join-Path $Neutral "integrate") | Out-Null
    Copy-Item -Force (Join-Path $here "integrate\apply_quote_first.py") (Join-Path $Neutral "integrate\apply_quote_first.py")
    $forward = @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $Neutral "install_qf.ps1"),
        "-Detached", "-Root", $Root, "-Port", "$Port"
    )
    if ($QuoteFirst) { $forward += "-QuoteFirst" }
    if ($NoBlank) { $forward += "-NoBlank" }
    Start-Process -FilePath "powershell.exe" -ArgumentList $forward -WindowStyle Hidden | Out-Null
    exit 0
}

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$manifest = Get-Content -Raw -Path (Join-Path $here "MANIFEST.json") | ConvertFrom-Json
$live = Resolve-Live $Root
$names = @(
    "memory_agent.py", "file_arrival.py", "research_awake.py", "live_gaps.py", "file_tools.py",
    "research_request.py", "daily_agenda.py", "dream_exec.py", "activity_review.py", "url_tools.py"
)
foreach ($name in $names) {
    $dest = Join-Path $live $name
    if (-not (Test-Path $dest)) { throw "Missing live file $dest" }
    $got = Get-CheckSha (Get-Row $manifest $name) $dest
    if (-not (Test-Allowed (Get-Row $manifest $name) $got)) {
        throw "Pre-image mismatch for ${name}: $got"
    }
}
$quoteTarget = [string](Get-Row $manifest "read_quotes.py").target_sha256
$quoteDest = Join-Path $live "read_quotes.py"
$quoteExisted = Test-Path $quoteDest
if ($quoteExisted -and (Get-Sha256 $quoteDest) -ne $quoteTarget) {
    throw "read_quotes.py is already present and is not this package."
}
if (Test-Path $Backup) { throw "Backup already exists: $Backup" }
$patchNames = @("memory_agent.py", "file_arrival.py")
$copied = @()
$createdQuote = $false
$stopped = $false
$started = $false
$healthy = $false
try {
    $body = @{ mode = "now"; by = "Jasper"; reason = $Reason } | ConvertTo-Json
    Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$Port/api/shutdown" -ContentType "application/json" -Body $body | Out-Null
    Wait-PortClosed $Port
    $stopped = $true
    if (Test-PortUp $Port) { throw "She is still up on port $Port. Refusing a second instance." }
    New-Item -ItemType Directory -Force -Path $Backup | Out-Null
    foreach ($name in $patchNames) {
        Copy-Item -Force (Join-Path $live $name) (Join-Path $Backup $name)
        $copied += $name
    }
    if ($quoteExisted) {
        Copy-Item -Force $quoteDest (Join-Path $Backup "read_quotes.py")
    } else {
        Set-Content (Join-Path $Backup "CREATED.txt") "read_quotes.py" -Encoding ascii
        $createdQuote = $true
    }
    foreach ($name in $patchNames) {
        & (Get-AstraPython $Root) (Join-Path $here "integrate\apply_quote_first.py") --patch (Join-Path $live $name) (Join-Path $here "MANIFEST.json")
        if ($LASTEXITCODE -ne 0) { throw "Anchor patch failed for $name." }
        $want = (Get-Row $manifest $name).target_sha256
        $got = Get-Sha256 (Join-Path $live $name)
        if ($got -ne $want) { throw "Target mismatch for ${name}: $got" }
    }
    Copy-Item -Force (Join-Path $here "read_quotes.py") $quoteDest
    $gotQuote = Get-Sha256 $quoteDest
    if ($gotQuote -ne $quoteTarget) { throw "Target mismatch for read_quotes.py: $gotQuote" }
    $switchState = @{}
    foreach ($pair in @(
        @{ Name = "ASTRA_READ_QUOTE_FIRST"; On = [bool]$QuoteFirst },
        @{ Name = "ASTRA_NO_BLANK_REPLY"; On = [bool]$NoBlank }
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
    Write-Output "Quote-first install is in place. She is back. New switches stay off unless their parameters were passed."
} catch {
    Write-Output ("Install failed: " + $_.Exception.Message)
    if ($started -and -not $healthy) { Stop-TreePython $Root $Port }
    Restore-RecordedSwitches $Backup
    foreach ($name in $copied) {
        $kept = Join-Path $Backup $name
        if (Test-Path $kept) { Copy-Item -Force $kept (Join-Path $live $name) }
    }
    $keptQuote = Join-Path $Backup "read_quotes.py"
    if (Test-Path $keptQuote) { Copy-Item -Force $keptQuote $quoteDest }
    elseif ($createdQuote -and (Test-Path $quoteDest)) { Remove-Item -Force $quoteDest }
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
