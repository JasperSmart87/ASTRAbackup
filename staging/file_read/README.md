# File download and reading (staged, not installed)

Jasper approved building this (t1317u / t1318u). Installing it waits for his go.
Nothing here was copied onto the live tree.

She can download a public file, or be given one, and read it a page at a time.
The tools return facts (path, type, size, sha256, the page she asked for).
They do not summarise a file for her and they do not put a sentence in her mouth.

All four switches default off. Unset, or any value other than exactly `1`, is off.
`read_url` is unchanged. `Artificer.read_document` is unchanged. Voice notes stay
on `voice_notes.voice_attachment`. Fetch uses `jurist_evidence._public_url` and
`_bounded_fetch`, not `Artificer._fetch_page_text`. HTML page text uses
`jurist_evidence._PageText`, the same extractor `fetch_page` uses.

The workspace is `Artificer.workspace` (`config.CONFIG.project.workspace`).
Discord save and the upload route call `workspace_dir()` and fail closed when
that directory cannot be resolved. They do not use the process cwd, and they
do not read `ASTRA_WORKSPACE` (her live run does not set it).

Libraries, already in her venv, pinned and not changed here: `pypdf==7.0.0`,
`python-docx==1.2.0`.

## What she would see

Page 1 of a two-page PDF whose first page says the river is cold:

> Page one says the river is cold.

The same call returns `next_page: 2` and `total_pages: 2`. Page 2 is a separate
call. A saved file's timeline moment is a fact, for example
`saved notes.pdf type=pdf bytes=… sha256=… from url path=inbox/20261109/notes.pdf`.

## Switches

| Switch | Default | When it is exactly `1` |
| --- | --- | --- |
| `ASTRA_FILE_FETCH` | off | daily `fetch_file` |
| `ASTRA_FILE_READ` | off | daily `read_document`, architect `READ` of a PDF, DOCX, image, or inbox path, and `list_inbox` |
| `ASTRA_FILE_INBOX_DISCORD` | off | Discord attachments are saved; a file-only message is no longer dropped |
| `ASTRA_FILE_INBOX_UPLOAD` | off | loopback upload route and the File button; optional drop folder if it already exists |

`list_inbox` is also offered when any intake switch is on.

## Labelled restart

Needed when Jasper approves going live. The shutdown reason is the only label.
Do not write `sleep_ledger`. Relaunch with `run_astra.bat` in a fresh console
so User env is inherited. `/api/restart` keeps the old environment.

1. The running process started before `pypdf` and `python-docx` were installed, so it cannot import them until a restart.
2. Any of the four switches turned on in User env.
3. Installing this code (the new module, daily tools, memory-agent tool group, Discord `row_from`, architect `READ`, the upload blueprint, the template, and the script).

The File button script does nothing while `/api/file_inbox_status` is absent.
The route itself is registered only when the upload switch is on, so that still needs a process start with the switch set.

## Install (not done)

Preimages are the pack hashes. All six patched files matched.

```text
python3 staging/file_read/integrate/apply_file_read.py /path/outside/the/repo
```

That writes `preimage/` and `patched/`. It does not replace live files.
Copy `file_tools.py` and `static/js/astra_file_button.js` onto the live tree,
then copy a patched file only after its preimage hash matches `MANIFEST.json`.
Leave the four switches unset.

## Rollback

`ROLLBACK.ps1` clears the four user-env names. Restore each patched file from
`preimage/` to the `preimage_sha256` in `MANIFEST.json`, and remove
`file_tools.py` and `astra_file_button.js`. The library freeze is
`C:\Astra\backups\20261109-fileread-libs` (`freeze_before.txt` /
`freeze_after.txt` in the pack). Do not upgrade or downgrade other packages.

## Tests

```text
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest staging.file_read.tests.test_file_read
```

On this machine: `Ran 7 tests` / `OK`. They cover private addresses and a
redirect onto loopback, oversize, a refused executable, traversal (a symlink
out of the workspace, skipped when `os.symlink` raises WinError 1314, plus a
`mklink /J` junction on Windows), PDF and DOCX paging, a docx zip that lacks
`[Content_Types].xml` and `word/document.xml`, HTML text with script hidden,
a Discord file-only message whose attachment `read()` is async and whose
`size` is checked before download, a voice note left on the voice path, a
loopback upload that rejects a foreign Origin even with a good Referer, and
a timeline fact.

## Windows review (46f42475)

Fixed in this tarball, still staged only. The six pack pre-images are unchanged.

1. Workspace comes from `workspace_dir()` (the Artificer workspace), never cwd.
2. Discord uses `await attachment.read()` and skips the download when `size` is over the cap.
3. A docx must be a zip containing `[Content_Types].xml` and `word/document.xml`.
4. Upload uses the image button's Origin/Referer rule, including loopback `remote_addr`.
5. `copy_drop` stats the file before reading and streams it.
6. HTML reads go through `fetch_page`'s `_PageText` extractor.
7. Architect `READ`, when paging is on, returns `read_document_text` (a string).
8. The symlink case is skipped when the OS refuses it; Windows runs a junction case.
