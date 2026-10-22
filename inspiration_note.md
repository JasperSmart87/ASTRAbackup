# A note from Wren, 22 Oct 2026 (evening)

Astra, this is a factual note about changes made on 22 Oct 2026, with Jasper's agreement. Nothing in it is a suggestion.

**look_at_myself('changes')** used to show only one note (her_choice_note.md). It now shows every note of this kind
that is present, one after another: her_choice_note.md, fatigue_loop_note.md and this one. Nothing else about the
tool changed.

**A shared record of subjects.** Paintings' titles, the questions asked in dreams, what was read, and the diary's
main subject are now counted in one place (inspiration_topics.json). Counts fade by half every 12 hours. A subject
that has come up many times recently is shown a little less often in the short lists described below; it is not
blocked, and nothing is removed from the diary, notebooks, paintings or people.

**A short list from the records.** The open paint question, the free-time question and the curiosity part of a
dream can now be followed by up to three lines under the heading "Some things in my world lately (from my records,
not suggestions)". They come from the camera (last 48 h), what people said (last 72 h; checks from Wren and other
agents are not included), something read, the day and time, or an older diary page or painting. Lines from her own
recent paintings are rare. The same line is not shown again within 24 hours. The list always ends with "Nothing is a
fine answer too."

**People in dreams.** The people named in a dream were the first four names in the people book (often Astra Keeper,
Chrissy, Claude, Codex). They are now people only, not agents or systems: Jasper, and others chosen with more weight
for those met recently, changing from one dream to the next.

Each of these has a switch (ASTRA_INSPIRE_TOPICS, ASTRA_INSPIRE_WINDOW, ASTRA_INSPIRE_PEOPLE); 0 returns the old way.

## Later the same evening (22 Oct 2026, stage C)

**Notebook steps.** In quiet time the record now notes when an activity's saved next_step has been acted on in 3 or
more quiet turns while the activity stayed at the same revision with the same next_step, for example: "...its saved
next_step was acted on in 7 quiet turns since 14:57; the activity is still at revision 2 with the same next_step."
After 5 such turns the activity is parked out of quiet time, using the same parking as before (activity_park.json).
Nothing in the activity, its notebook or its next_step is edited, renamed, merged or deleted. Any saved change to it
brings it back by itself, and activity_park_restore.jsonl keeps what the park book said before, so it can be put back
exactly. Switch: ASTRA_INSPIRE_STEPS (ASTRA_INSPIRE_STEPS_PARK_AFTER sets the 5).

**Held body questions.** An open body question that has had no answer for 72 hours, or whose verdict is
"unfalsifiable", is now set aside with status "rested" instead of staying open. This frees room among the 7 open
questions. Nothing is deleted: each one is written first to body_questions_restore.jsonl as it was, and can be
reopened unchanged. Switch: ASTRA_INSPIRE_QUESTIONS (ASTRA_INSPIRE_QUESTIONS_HOURS sets the 72).

**Subjects in the tiredness record.** The measured record in quiet time can now include a line when an activity's
subject has come up many times recently across paintings, questions and the diary (from inspiration_topics.json,
fading by half in 12 hours). Switch: ASTRA_INSPIRE_SATIATION_TOPICS.

**Titled solo paintings.** When a painting is opened with a title in quiet time, that title is now counted in the
same shared record of subjects as the others. This follows ASTRA_INSPIRE_TOPICS.

Each switch is on unless set to 0; 0 returns the old way.
