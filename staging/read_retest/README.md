# Read retest

Staged only. Nothing here was installed.

The live read-ground package `4e46b4f5` is the pre-image. These repairs sit on top of it.

The `fetch_file` crash has no switch. `read_url` on a PDF calls `live_gaps.from_unsupported` without `workspace`, and `fetch_file` requires that argument. `fetch_document` now resolves `workspace_dir()` before the call. A missing workspace returns a failed save instead of `TypeError`.

Four switches, each default off:

- `ASTRA_CLAIM_LOCUS_SUPPORT` — a cited locus that is in the read is unsupported when the sentence's content words sit beside a different locus. "Section 4" on a later page does not cover Theorem 1.
- `ASTRA_CLAIM_ALREADY_HAVE` — offering to fetch or verify a document this turn already fetched or read is unsupported.
- `ASTRA_CLAIM_TITLE_MATCH` — a starred or quoted title that is not in the read text is unsupported.
- `ASTRA_READ_DETAIL_GROUND` — a specific word of eight letters or more that is not in this turn's read text is unsupported when an unread document link is still in the receipts. This is separate from `ASTRA_READ_SUFFICIENCY`, which is already on live.

They read the same receipt list as the earlier checks. One revision pass, then her words stand.

`From the page I just read` is not written by this package, by `ASTRA_FILE_LINK_TEXT`, or by the file tools. That switch only appends `->` and the link target to page text. The phrase is her wording.

`reply_complete` is false unless `conversation_reply.finish` returns status `done`. An ordinary chat reply is generated at 192 tokens. A fragment after the last sentence is held back. Without a final `DONE`, the status is `complete_without_done`. If continuations run out while a fragment remains, the status is `limit`. Either one makes `reply_complete` false. The cap is the existing reply path, not a sentence inserted here.

`install_rrt.ps1` was not run. It checks hashes, then calls `/api/shutdown` immediately with reason `labelled restart: locus support and pdf workspace (asked by Wren for Jasper)`. The new switches stay off unless `-LocusSupport`, `-AlreadyHave`, `-TitleMatch`, or `-DetailGround` is passed. Rollback is `ROLLBACK_rrt.ps1`.

```text
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest staging.read_retest.tests.test_read_retest
```
