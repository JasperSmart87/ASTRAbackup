# Clear the learning-progress switches and print the preimage hashes to restore.
# Does not change ASTRA_PROJECT_CLAIM_BIND, ASTRA_ARCHIVE_GRACE, the watermark, or sleep_ledger.

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$manifest = Join-Path $here "MANIFEST.json"
if (-not (Test-Path $manifest)) { Write-Error "MANIFEST.json is not next to this script." }
$doc = Get-Content -Raw -Path $manifest | ConvertFrom-Json
$names = @(
    "ASTRA_LEARNING_PROGRESS",
    "ASTRA_LEARNING_PROGRESS_RECALL",
    "ASTRA_LEARNING_PROGRESS_PROBE",
    "ASTRA_LEARNING_PROGRESS_REAPPRAISE",
    "ASTRA_CLAIM_CRITERION",
    "ASTRA_CLAIM_CRITERION_MIGRATE",
    "ASTRA_INQUIRY_SCOPE",
    "ASTRA_NOVELTY_INFORMATION_GAIN",
    "ASTRA_NOVELTY_IG_BLOCK",
    "ASTRA_INQUIRY_META"
)
foreach ($name in $names) {
    [Environment]::SetEnvironmentVariable($name, $null, "User")
    Remove-Item "Env:$name" -ErrorAction SilentlyContinue
}
Write-Output "New switches cleared. ASTRA_PROJECT_CLAIM_BIND and ASTRA_ARCHIVE_GRACE were not touched."
foreach ($file in $doc.files.PSObject.Properties) {
    Write-Output ("restore {0} to {1}" -f $file.Name, $file.Value.preimage_sha256)
}
