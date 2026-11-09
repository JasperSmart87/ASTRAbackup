# Restore the preimage files and turn the new switches off.
# Does not change the watermark, sleep ledger, or pins.
# Run from the machine that has the patched copies, after Jasper says to roll back.

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$manifest = Join-Path $here "MANIFEST.json"
if (-not (Test-Path $manifest)) {
    Write-Error "MANIFEST.json is not next to this script."
}
$doc = Get-Content -Raw -Path $manifest | ConvertFrom-Json
$names = @(
    "ASTRA_INQUIRY_CHOICE",
    "ASTRA_INQUIRY_CHOICE_K",
    "ASTRA_INQUIRY_CHOICE_T",
    "ASTRA_INQUIRY_CHOICE_SNOOZE",
    "ASTRA_FAMILY_RETUNE",
    "ASTRA_FAMILY_RETUNE_BLOCK",
    "ASTRA_EVIDENCE_PENDING",
    "ASTRA_BIND_PROMPT",
    "ASTRA_JUDGE_COMPOUND",
    "ASTRA_INQUIRY_PER_PROJECT"
)
foreach ($name in $names) {
    [Environment]::SetEnvironmentVariable($name, $null, "User")
    Remove-Item "Env:$name" -ErrorAction SilentlyContinue
}
Write-Output "User-env switches cleared. Restore each patched file from preimage/ using the preimage_sha256 in MANIFEST.json."
Write-Output "ASTRA_PROJECT_CLAIM_BIND and ASTRA_ARCHIVE_GRACE were not changed."
foreach ($file in $doc.files.PSObject.Properties) {
    $row = $file.Value
    if ($row.patched) {
        Write-Output ("restore {0} to {1}" -f $file.Name, $row.preimage_sha256)
    }
}
