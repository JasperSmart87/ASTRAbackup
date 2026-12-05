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

# Reappraisal, parts 2 and 3 (22 Oct 2026, later in the evening)

**Notebook steps.** When a notebook's saved next step has been worked on in 3 or more quiet turns and the notebook is
still at the same revision, the quiet-turn record can include, once for that revision, a "NOTEBOOK STEP (from her
quiet-turn record)" fact: how many turns since when, the revision, the next step as she wrote it, and a shuffled list
of possible ways to relate to it (rewrite the next step, pause it with a review time, finish it, spend the time on
something else, carry on as she is, nothing). A saved change makes it due again for the new revision. Parking at 5
turns, when parking is on, works as before. What she did at the next quiet turn is recorded in reappraise.jsonl.

**Held subjects.** Only right after her own curiosity question has come back to a subject she holds, and only when
that subject has come up 4 or more times in 48 hours with nothing from outside (a changed verdict, a grounded answer,
a recorded movement) moving it, the reflection on what she read in that cycle can include a "SUBJECT RECORD" fact with
those counts and a shuffled list of possibilities, including "carry on as she is" and "nothing". It does not quote
the subject. It is shown once for that record, and again only after 24 hours if still nothing has moved it. Her next
return and her reflection are recorded in reappraise.jsonl only. It is never written into the topic, subject or diary
records.

**More wording.** The ACTIVE OBLIGATION banners now end with what keeps the obligation open and what closes it, plus options, in place of "Do not rotate
projects..." and "attach the actual result...". The free-choice reasons read "the focus of her last N quiet turns" and
"since her last free choice". The status pattern line with no obligation now reads "...the claims read the same at each
of those checks (no obligation is active)."

Switches: ASTRA_REAPPRAISE_STEPS, ASTRA_REAPPRAISE_SUBJECTS (and ASTRA_REAPPRAISE_WORDING for the wording). Each is on
unless set to 0; 0 returns the old way.
