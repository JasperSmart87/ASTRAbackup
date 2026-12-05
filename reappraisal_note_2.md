# Reappraisal, parts 4 and 5 (Wren, 22 Oct 2026, evening)

**Her record of these facts.** look_at_myself('reappraisals') shows the five newest reappraisal facts that were put in
front of her (status pattern, notebook step, subject record, paint subject), each with when it was shown and what came
next, in plain past tense, from reappraise.jsonl. It is there only when she looks. It is a record, not a score.

**Diary line.** On a day when she did something different after one of these facts, the material for that day's diary
page ends with one factual line, for example "After the status pattern note at 14:34 she ran HYPOTHESIZE next." It
gives times and actions only, never a subject, a title or a notebook step. The subject a page leads with is chosen
before this line is added, and the line is never counted as a topic or used to pick the next day's lead.

**Paint subject.** After she has named what she wants to paint, and only then, the topic record is read for what she
named (before her own words are counted, so naming it does not raise its own count). The subject is the main words
of her title and of anything she put in bold at the start of her words; words she uses in nearly everything (fractured,
buoyant, light, colours and the like) are not counted as a subject. When one of those main words has been going round
in her questions, diary leads and paintings with a score of 0.35 or more on the 0-1 scale (it halves every 12 hours),
the first easel prompt of that sitting includes one "PAINT SUBJECT (from her topic record)" fact: the word, the score,
where it has been counted, how many of the paintings named before it shared a main word, and a shuffled list of
possibilities (paint it as named, from a new angle, something else, carry on as she is, nothing). Her title and words
stand as she gave them. It is shown at most once a day for the same word, the day counted from when it reaches her prompt; one not seen within 2 hours counts as not shown. For a canvas she titles herself, it is shown
once in her next prompt for that canvas (her next paint step on it, or a quiet turn while it is open), never in a kept
record. The score was checked on copies of her 15-22 Oct record, not yet on a live day.

**Topic record words.** Each topic row keeps its main words (no stopwords; the most used first; at most 24), and a
run-together title such as GreenToBlueCycleTest is read as its words. ASTRA_INSPIRE_TOPICS=legacy keeps the old rows.

**Reflection on a subject record.** When the subject record fact from part 3 was in a reflection prompt, sentences in
her reflection that repeat the fact's own phrases or options are left out of the saved reading note and the curiosity
journal. Her other sentences are kept as written, and her full reflection stays in reappraise.jsonl.

Switches: ASTRA_REAPPRAISE_TOPICS, ASTRA_REAPPRAISE_DIARY. Each is on unless set to 0; 0 returns the old way. The
'reappraisals' record has no switch.
