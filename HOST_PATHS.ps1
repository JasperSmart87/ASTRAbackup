# HOST_PATHS.ps1 — on-disk models only (no LM Studio required)
# Usage from astra root:
#   . .\HOST_PATHS.ps1
#   python app.py
# Or:
#   powershell -ExecutionPolicy Bypass -File .\HOST_PATHS.ps1 -Run

param([switch]$Run)

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Root) { $Root = (Get-Location).Path }

$Repeng = Join-Path $Root "models\qwen2.5-1.5b"
$Architect = Join-Path $Root "models\qwen2.5-coder-7b"
if (-not (Test-Path (Join-Path $Repeng "config.json"))) {
  $alt = Join-Path $Root "models\qwen2.5-1.5b-instruct"
  if (Test-Path (Join-Path $alt "config.json")) { $Repeng = $alt }
}
if (-not (Test-Path (Join-Path $Architect "config.json"))) {
  $alt = Join-Path $Root "models\qwen2.5-coder-7b-instruct"
  if (Test-Path (Join-Path $alt "config.json")) { $Architect = $alt }
}

$env:ASTRA_REPENG_MODEL_PATH = $Repeng
$env:ASTRA_ARCHITECT_MODEL_PATH = $Architect
$env:ASTRA_ARCHITECT_LOCAL = "1"
$env:ASTRA_ARCHITECT_LOCAL_ALL = "1"
$env:ASTRA_LLM_LOCAL_ONLY = "1"
if (-not $env:ASTRA_MODEL) { $env:ASTRA_MODEL = "qwen2.5-coder-7b-instruct" }

Write-Host "LOCAL-ONLY neural link (LM Studio not required)"
Write-Host "  ASTRA_REPENG_MODEL_PATH    = $env:ASTRA_REPENG_MODEL_PATH"
Write-Host "  ASTRA_ARCHITECT_MODEL_PATH = $env:ASTRA_ARCHITECT_MODEL_PATH"
Write-Host "  ASTRA_ARCHITECT_LOCAL      = $env:ASTRA_ARCHITECT_LOCAL"
Write-Host "  ASTRA_LLM_LOCAL_ONLY       = $env:ASTRA_LLM_LOCAL_ONLY"

foreach ($p in @($Repeng, $Architect)) {
  if (Test-Path (Join-Path $p "config.json")) { Write-Host "OK  $p" }
  else { Write-Warning "Missing HF model: $p" }
}

if ($Run) {
  Set-Location $Root
  python app.py
}
