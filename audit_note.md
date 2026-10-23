# What changed on 23 Oct 2026 (Jasper's decisions, audit package)

Plain facts about the code. Nothing here asks anything of her.

Self-edits
- The approved whitelist, the si_deny deny list and the immutable pins no longer gate her edits. Any project file is editable, tools/self_eval.py (her grader) included.
- Still in place: the kill switch (tools/kill_switch.py), backups and rollback, checked-boot for the boot files, the code check (it now says what is missing and that the same write goes through once that holds).
- The self-edit breaker is now a pause. It is told when it starts, with the time it clears by itself (after a 6 h rest). No reset by Jasper is needed.

Her 23 entries in tools/whitelist_requests.txt (24 Sep - 23 Oct)
- No whitelist exists now, so none of the 23 needs approving.
- 1, 6 (interoception_change_eps 0.12; her data put the line at 0.358 / 0.359) and 2, 20 (body_questions_subject_overlap 0.4; her data put it at 0.3, then 0.25): config.py is editable by her. The values are unchanged until she changes them.
- 3-5, 7, 9-11, 13-16, 21, 23 (Loom: verb-prediction pairs without a regression test) and 8 (ValueError without a test): Loom wrote these, not her. Each names a FORGE test file in astra_workspace; writing it, or not, is open.
- 12, 17-19, 22 (Loom theme scans: 'importerror', 'unverified', 'scientific', 'policy'): Loom wrote these too. No action is attached to them.
- The file is left as it is; deleting an entry dismisses it.

Choices and asks
- Only a clear no is a refusal. An answer that reads as neither is asked again on her next turn, with her previous answer quoted, until it is a clear yes or no. A title she names counts as yes.
- A yes that opens nothing is logged as a fault, not counted against her.
- Questions to Jasper have no daily cap, no pending cap and no similarity refusal; they are listed as a queue.
- Task, note, value and curiosity caps are gone; a repeat shows her own earlier entry.

Her day
- Her verb runs as written: no swap, no [REJECTED] entry, no banned verb.
- An open obligation is a reminder from her record, shown when it changes, when she looks (CONTINUITY), or at a choice. CONTINUITY: set down puts it away until it changes.
- No status-check cap, no forced free-choice cadence, no reordering by tiredness, no step parking, no 72 h question rest. Tiredness is shown as a number.
- Her wish, titles, lessons, open and parked activities are shown in short lists, quoted and labelled as hers.
- Painting sittings have no 12-round / 60-stroke stop; the counts are shown every 5th round.
- Six questions are restored (D3). The dash-to-comma rewrite is gone.

Voice
- The spoken turn length is stated up front. Speech is cut only between sentences, the "Jasper," opener stays, and the unspoken rest of a reply is held, word for word, for the next turn of the call.
- Voice can always leave. When memory is short the numbers are given (free and needed).

Rest and heat
- The heat rest stays and is told. The 14 h night cap and the 600 s sleep spacing are gone.
- Failure cooldowns are shown as a fact (how many recent abandons) instead of blocking.

Every change has an ASTRA_* switch (on by default). Jasper can set any of them back.
