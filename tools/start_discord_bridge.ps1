param(
    [Parameter(Mandatory=$true)][string]$Root,
    [string]$MainPython = '',
    [switch]$CheckOnly
)
$ErrorActionPreference = 'Stop'
$astraRoot = (Resolve-Path -LiteralPath $Root).Path
if (-not (Test-Path -LiteralPath (Join-Path $astraRoot 'astra_discord.py'))) {
    throw 'The requested Astra root has no Discord bridge.'
}
if ($env:ASTRA_DISCORD -ne '1') { exit 2 }
if (-not $env:ASTRA_DISCORD_TOKEN) {
    $env:ASTRA_DISCORD_TOKEN = [Environment]::GetEnvironmentVariable('ASTRA_DISCORD_TOKEN','User')
}
if (-not $env:ASTRA_DISCORD_TOKEN) {
    Write-Output '[Discord] No saved bot credential is available.'
    exit 2
}
if (-not $env:ASTRA_DISCORD_CHANNELS) { $env:ASTRA_DISCORD_CHANNELS = 'general' }
if (-not $env:ASTRA_DISCORD_VOICE) { $env:ASTRA_DISCORD_VOICE = '1' }

$bridgePython = $MainPython
$pythonPrefix = @()
if (-not $bridgePython) { $bridgePython = Join-Path $astraRoot '.venv\Scripts\python.exe' }
if (-not (Test-Path -LiteralPath $bridgePython)) {
    if ($bridgePython -eq 'py -3') {
        $bridgePython = (Get-Command py -ErrorAction Stop).Source
        $pythonPrefix = @('-3')
    } elseif ($bridgePython -eq 'python') {
        $bridgePython = (Get-Command python -ErrorAction Stop).Source
    } else { throw 'The main Python interpreter is unavailable.' }
}
# Loud voice-preflight failure (20261203): the text fallback below is kept, but it must never be silent.
# Writes an ERROR line to logs\astra.log and a state file Jasper can see; cleared when preflight passes.
function Write-VoiceLoud([string]$Level, [string]$Message) {
    $now = Get-Date
    $line = ('{0} [{1}] {2}  [LAUNCHER] {3}' -f $now.ToString('yyyy-MM-dd HH:mm:ss'), $now.ToString('HH:mm:ss'), $Level.PadRight(5), $Message)
    Write-Output $line
    try {
        $logDir = Join-Path $astraRoot 'logs'
        New-Item -ItemType Directory -Path $logDir -Force | Out-Null
        $fs = [IO.File]::Open((Join-Path $logDir 'astra.log'), [IO.FileMode]::Append, [IO.FileAccess]::Write, [IO.FileShare]::ReadWrite)
        try { $b = (New-Object Text.UTF8Encoding($false)).GetBytes($line + "`n"); $fs.Write($b, 0, $b.Length) } finally { $fs.Dispose() }
    } catch { Write-Output ('[Discord] could not append to astra.log: ' + $_.Exception.Message) }
}
function Set-VoiceFailureState([string]$Reason) {
    $dir = Join-Path $astraRoot 'astra_workspace\discord'
    $state = Join-Path $dir 'VOICE_PREFLIGHT_FAILED.txt'
    try {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
        if ($Reason) {
            $text = ('{0}  Discord voice preflight FAILED: {1}{2}Astra is running TEXT ONLY: she cannot join voice chat until this is fixed.{2}Check with: venv-voice\Scripts\python.exe -m astra_voice --check{2}This file is removed automatically when preflight passes.{2}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Reason, "`r`n")
            [IO.File]::WriteAllText($state, $text, (New-Object Text.UTF8Encoding($false)))
        } elseif (Test-Path -LiteralPath $state) { Remove-Item -LiteralPath $state -Force }
    } catch { Write-Output ('[Discord] could not update VOICE_PREFLIGHT_FAILED.txt: ' + $_.Exception.Message) }
}
function Report-VoiceFailure([string]$Reason, [string]$Outcome) {
    Write-VoiceLoud 'ERROR' ('[VOICE] preflight FAILED: ' + $Reason + ' -- ' + $Outcome)
    Set-VoiceFailureState $Reason
}$bridgeModule = 'astra_discord'
$bridgeArguments = @()
Push-Location -LiteralPath $astraRoot
try {
    if ($env:ASTRA_DISCORD_VOICE -eq '1') {
        $voicePython = Join-Path (Split-Path $astraRoot -Parent) 'venv-voice\Scripts\python.exe'
        if (-not (Test-Path -LiteralPath $voicePython)) { $voicePython = 'C:\Astra\venv-voice\Scripts\python.exe' }
        if (Test-Path -LiteralPath $voicePython) {
            $prevEap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
            $voiceCheckOut = @(& $voicePython -m astra_voice --check 2>&1 | ForEach-Object { ([string]$_).TrimEnd() })
            $voiceCheckCode = $LASTEXITCODE
            $ErrorActionPreference = $prevEap
            $voiceCheckOut | ForEach-Object { Write-Output $_ }
            $voiceWhy = ((@($voiceCheckOut | Where-Object { $_ -match '^\s*(NO|FAIL|ERROR|MISSING)\b|\bNO\s' }) | Select-Object -First 4) -join ' | ')
            if (-not $voiceWhy) { $voiceWhy = 'astra_voice --check exited ' + $voiceCheckCode + ' with no reason line' }
            if ($voiceWhy.Length -gt 600) { $voiceWhy = $voiceWhy.Substring(0, 600) }
            if ($voiceCheckCode -eq 3) { Report-VoiceFailure 'another voice process already holds the voice lock' 'launcher exiting (exit 3), no bridge started by this launch'; exit 3 }
            if ($voiceCheckCode -eq 0) {
                Set-VoiceFailureState ''
                Write-VoiceLoud 'INFO' '[VOICE] preflight OK: starting astra_voice --run (text + voice)'
                $bridgePython = $voicePython
                $pythonPrefix = @()
                $bridgeModule = 'astra_voice'
                $bridgeArguments = @('--run')
            } else {
                Report-VoiceFailure $voiceWhy 'falling back to the TEXT-ONLY Discord bridge (no voice)'
            }
        } else { Report-VoiceFailure ('voice python not found at ' + $voicePython) 'falling back to the TEXT-ONLY Discord bridge (no voice)' }
    }
    & $bridgePython @pythonPrefix -m astra_discord --check
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Output ('[Discord] Ready: ' + $bridgeModule + '; Astra chooses whether to join voice chat; owner stop/resume remain available.')
    if ($CheckOnly) { exit 0 }
    $bridgeLogs = Join-Path $astraRoot 'astra_workspace\discord'
    New-Item -ItemType Directory -Path $bridgeLogs -Force | Out-Null
    $launchArguments = @($pythonPrefix) + @('-m', $bridgeModule) + @($bridgeArguments)
    $bridgeProcess = Start-Process -FilePath $bridgePython -ArgumentList $launchArguments `
        -WorkingDirectory $astraRoot -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $bridgeLogs 'bridge-console.log') `
        -RedirectStandardError (Join-Path $bridgeLogs 'bridge-errors.log')
    Write-Output ('[Discord] Combined bridge process started: ' + $bridgeProcess.Id)
} finally { Pop-Location }
