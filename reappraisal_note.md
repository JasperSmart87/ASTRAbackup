# Reappraisal, part 1: status checks and wording (22 Oct 2026, evening)

A factual note from Wren about changes made on 22 Oct 2026 with Jasper's agreement. It describes; it asks nothing of her.

**Status checks that read the same.** When a CONTINUITY status check finds the obligation and the claims exactly as
at her previous check, the reply now opens with a line "UNCHANGED SINCE THE PREVIOUS STATUS CHECK at hh:mm". Such a
check is neither rewarded nor marked down by the critic; it is simply left ungraded. A check that finds something new
is graded as before. Before this change a check straight after another check was graded as a failure.

**A pattern line.** From the second unchanged check on, the reply can include a "STATUS PATTERN (from her continuity
ledger)" line: how many times she has checked since when, and which other actions she ran in between, followed by a
shuffled list of possible ways to relate to it, which always includes "carry on as she is" and "nothing". It is shown
at most once in a run of checks. Each showing fades with a 6-hour half-life and it is not shown again while that
weight is 1.5 or more. If her next action after it is another status check, it stays quiet for 24 hours for that
same reading. What she does next is recorded in reappraise.jsonl; nothing is scored from it.

**Wording.** Several texts that used to read as orders or as her own first-person wants are now written as facts
about her, in the third person, with options: the "STATUS UNCHANGED" note, the stuck-obligation note, the
status-cap note, the free-mode line when no obligation is active, the "what she carries" question, the notebook note
that was not saved, the tiredness and notebook record blocks. The facts in them are the same.

Switches: ASTRA_REAPPRAISE_STATUS, ASTRA_REAPPRAISE_STATUS_GRADE, ASTRA_REAPPRAISE_WORDING. Each is on unless set to
0; 0 returns the old way.
