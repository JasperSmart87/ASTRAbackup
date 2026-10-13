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
$bridgeModule = 'astra_discord'
$bridgeArguments = @()
Push-Location -LiteralPath $astraRoot
try {
    if ($env:ASTRA_DISCORD_VOICE -eq '1') {
        $voicePython = Join-Path (Split-Path $astraRoot -Parent) 'venv-voice\Scripts\python.exe'
        if (-not (Test-Path -LiteralPath $voicePython)) { $voicePython = 'C:\Astra\venv-voice\Scripts\python.exe' }
        if (Test-Path -LiteralPath $voicePython) {
            & $voicePython -m astra_voice --check
            if ($LASTEXITCODE -eq 3) { exit 3 }
            if ($LASTEXITCODE -eq 0) {
                $bridgePython = $voicePython
                $pythonPrefix = @()
                $bridgeModule = 'astra_voice'
                $bridgeArguments = @('--run')
            } else {
                Write-Output '[Discord] Voice preflight failed; checking the text bridge.'
            }
        } else { Write-Output '[Discord] Voice environment unavailable; checking the text bridge.' }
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
