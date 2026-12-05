# Clear the file-reading switches and print the preimage hashes to restore.
# Does not write sleep_ledger. Library rollback is the freeze in
# C:\Astra\backups\20261109-fileread-libs (do not change other packages).

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$manifest = Join-Path $here "MANIFEST.json"
if (-not (Test-Path $manifest)) { Write-Error "MANIFEST.json is not next to this script." }
$doc = Get-Content -Raw -Path $manifest | ConvertFrom-Json
foreach ($name in @("ASTRA_FILE_FETCH","ASTRA_FILE_READ","ASTRA_FILE_INBOX_DISCORD","ASTRA_FILE_INBOX_UPLOAD")) {
    [Environment]::SetEnvironmentVariable($name, $null, "User")
    Remove-Item "Env:$name" -ErrorAction SilentlyContinue
}
Write-Output "File switches cleared."
foreach ($file in $doc.files.PSObject.Properties) {
    Write-Output ("restore {0} to {1}" -f $file.Name, $file.Value.preimage_sha256)
}
