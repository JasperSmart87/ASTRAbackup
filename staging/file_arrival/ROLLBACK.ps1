# Short entry. The Windows rollback is ROLLBACK_fa.ps1.
# It restores C:\Astra\backups\20261110-file-arrival, clears only
# ASTRA_FILE_ARRIVAL_EVENT, ASTRA_FILE_READ_ROUTE, and ASTRA_ACTION_CLAIM_GROUND,
# and relaunches with run_astra.bat. It does not write sleep_ledger.
Write-Output "Run ROLLBACK_fa.ps1. This file does not change the live tree."
