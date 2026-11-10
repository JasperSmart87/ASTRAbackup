# Quote-first reads

Staged only. Nothing here was installed.

The live read-retest files are the pre-images: `file_arrival.py` `23dc39c6`, `memory_agent.py` `3caf764f`, `live_gaps.py` `7e11d925`. `ASTRA_CLAIM_LOCUS_SUPPORT`, `ASTRA_CLAIM_ALREADY_HAVE`, `ASTRA_CLAIM_TITLE_MATCH`, and `ASTRA_READ_DETAIL_GROUND` are already on. This package does not turn them off.

Two switches, each default off. The installer does not enable them unless `-QuoteFirst` or `-NoBlank` is passed.

- `ASTRA_READ_QUOTE_FIRST` — when a question is about a document she has just read, the reply evidence gets exact passages from those same receipts. Each passage carries its page and the numbered heading above it in the read text. The section number is that heading, not a guess from the question. She answers in her own words from those notes. The notes are put first in the reply evidence, with the latest read first. They are not a second store and they do not spend another research step. A question word that is not in the read is listed as `not_in_this_read`. If no passage overlaps the question, `no_supporting_passage` is true, and the pages already read are listed so she can read further herself.
- `ASTRA_NO_BLANK_REPLY` — a check that would replace her answer with an empty reply keeps the answer she already had. The log line names the check that flagged it. No sentence is written for her.

Claim and read-detail decisions now log through `log.get_logger`, the logger that reaches `astra.log`. Each of `ASTRA_CLAIM_ATTEMPT_MATCH`, `ASTRA_CLAIM_LOCUS_GROUND`, `ASTRA_CLAIM_LOCUS_SUPPORT`, `ASTRA_CLAIM_ALREADY_HAVE`, `ASTRA_CLAIM_TITLE_MATCH`, `ASTRA_CLAIM_RECEIPT_MATCH`, `ASTRA_READ_DETAIL_GROUND`, and `ASTRA_READ_SUFFICIENCY` logs `fired`, `passed`, or `skipped` with a reason. That logging is not behind a switch. The stdlib logger on `file_arrival` was why none of those lines appeared.

`install_qf.ps1` was not run. It checks hashes, then calls `/api/shutdown` immediately with reason `labelled restart: quote-first reads (asked by Wren for Jasper)`. Rollback is `ROLLBACK_qf.ps1`, reason `labelled restart: quote-first rollback (asked by Wren for Jasper)`. Rollback deletes `read_quotes.py` when this install created it.

```text
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest staging.quote_first.tests.test_quote_first
```
