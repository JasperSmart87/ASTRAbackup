# Discord file tools (staged; installer not run here)

Jasper approved building and installing this (t1331u). This checkout is not her
Windows machine, so the installer was not run. `dialogue_context.py` is not in
the checkout. `install_dft.ps1` patches the live file after it finds
`_REMOTE_TOOLS`, and it writes the pre-image and target hashes it measured into
the backup folder.

`ASTRA_FILE_DISCORD_TOOLS` defaults off. When it is exactly `1`, Discord's
allowed set also includes:

- `read_document` when `ASTRA_FILE_READ` is exactly `1`
- `list_inbox` when any of the existing file intake switches is exactly `1`
- `fetch_file` when `ASTRA_FILE_FETCH` is exactly `1`

The tools are the ones she already has. Path containment, size and type limits,
and public-IP fetch are unchanged. A Discord read updates inbox unread and
coverage through the same `read_document` path as the dashboard. Nothing here
writes a sentence for her.

The three file-arrival switches are separate. Coverage is recorded when
`ASTRA_FILE_ARRIVAL_EVENT` or `ASTRA_FILE_READ_ROUTE` is on, as on the dashboard.

## Install (not run here)

Default root `C:\Astra\ASTRA-main`. Backup
`C:\Astra\backups\20261110-discord-file-tools`. Shutdown reason
`labelled restart: Discord file tools (asked by Wren for Jasper)`.
`$stopped` is set only after the port closes. Relaunch is `explorer.exe` on
`run_astra.bat`. Readiness waits up to 6 minutes: the new `python app.py`
process must exist and stay alive, and `http://127.0.0.1:5000/` must return
200. While that process is alive and still starting, the wait continues.
Rollback happens only if that process exits or the 6 minutes pass with no 200.
The process is stopped, via `/api/shutdown` when it answers, before the files
are restored and she is started again. `-DiscordFileTools` sets
`ASTRA_FILE_DISCORD_TOOLS=1` in User env before the relaunch. The script
detaches from `%ProgramData%\dft-20261110`. It does not write `sleep_ledger`.

`ROLLBACK_dft.ps1` restores the backup the same way and clears only
`ASTRA_FILE_DISCORD_TOOLS`.

## Tests

```text
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest staging.discord_file_tools.tests.test_discord_file_tools
```
