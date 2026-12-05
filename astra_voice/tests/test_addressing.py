"""addressing.py: who a spoken line was said to.

The table below is 50 realistic lines, the kind Whisper writes (punctuation and
capitals included, and also the version with neither). It is the spec: a third
person mention ("did you see what Astra said") must NEVER come out as speech to
her, and nothing may claim more than 0.9.
"""
import random
from types import SimpleNamespace

import pytest

from astra_voice.addressing import (HER, MAX_CONFIDENCE, WHISPER_NEAR_MISSES, band, guess_addressee)

JASPIE, MORGAN, WILL = 111, 222, 333
P = {JASPIE: "Jaspie", MORGAN: "Morgan", WILL: "Will"}


def g(text, speaker=JASPIE, participants=P, aliases=("astra",), last=(), **kw):
    return guess_addressee(text, speaker, participants, aliases, last, **kw)


# (text, speaker, who, min_conf, max_conf, reason fragment)
NAMED = [
    # --- to her: her name spoken TO
    ("Astra, what did you make of the film?", JASPIE, HER, 0.8, 0.9, "name_in_first_words"),
    ("Hey Astra, can you hear me?", JASPIE, HER, 0.8, 0.9, "name_in_first_words"),
    ("Astra.", JASPIE, HER, 0.8, 0.9, "name_in_first_words"),
    ("Okay so Astra what do you think about that", JASPIE, HER, 0.8, 0.9, "name_in_first_words"),
    ("Hi Astra how was your day", MORGAN, HER, 0.8, 0.9, "name_in_first_words"),
    ("Astra, is it going to rain tomorrow?", JASPIE, HER, 0.8, 0.9, "name_in_first_words"),
    ("Astra can you hear me", JASPIE, HER, 0.8, 0.9, "name_in_first_words"),
    ("Astra is it going to rain tomorrow?", JASPIE, HER, 0.8, 0.9, "name_in_first_words"),
    ("Thanks a lot Astra", MORGAN, HER, 0.8, 0.9, "name_in_first_words"),
    ("Astra did you see that", JASPIE, HER, 0.8, 0.9, "name_in_first_words"),
    ("hey astra", MORGAN, HER, 0.8, 0.9, "name_in_first_words"),
    ("@Astra can you hear me", JASPIE, HER, 0.8, 0.9, "name_in_first_words"),
    ("Good night Astra", JASPIE, HER, 0.8, 0.9, "name_in_first_words"),
    ("Astra, Morgan wants to know if you're free", JASPIE, HER, 0.8, 0.9, "name_in_first_words"),
    ("What do you think, Astra?", JASPIE, HER, 0.8, 0.9, "name_at_end"),
    ("That was great, Astra", MORGAN, HER, 0.8, 0.9, "name_at_end"),
    ("You're so quiet today Astra", JASPIE, HER, 0.8, 0.9, "name_at_end"),
    ("So tell me, Astra, what do you actually think", JASPIE, HER, 0.6, 0.79, "name_between_commas"),
    # --- about her, to somebody else: LOW, and not her
    ("Did you see what Astra said?", JASPIE, None, 0.0, 0.3, "mentions_her_third_person"),
    ("I think Astra is listening", JASPIE, None, 0.0, 0.3, "mentions_her_third_person"),
    ("Does Astra know about this", MORGAN, None, 0.0, 0.3, "mentions_her_third_person"),
    ("Tell Astra I said hello", JASPIE, None, 0.0, 0.3, "mentions_her_third_person"),
    ("Astra said it was fine", JASPIE, None, 0.0, 0.3, "mentions_her_third_person"),
    ("Astra's room looks nice today", JASPIE, None, 0.0, 0.3, "mentions_her_third_person"),
    ("I was talking to Astra", MORGAN, None, 0.0, 0.3, "mentions_her_third_person"),
    ("Isn't it funny what Astra said about the film?", MORGAN, None, 0.0, 0.3, "mentions_her_third_person"),
    ("Can you ask Astra", MORGAN, None, 0.0, 0.3, "mentions_her_third_person"),         # "you" is there, but the name is asked ABOUT
    ("Did you tell Astra", MORGAN, None, 0.0, 0.3, "mentions_her_third_person"),
    ("I was talking to you about Astra", JASPIE, None, 0.0, 0.3, "mentions_her_third_person"),
    # --- to a participant
    ("Morgan, did you watch the film?", JASPIE, MORGAN, 0.7, 0.9, "participant_name_in_first_words"),
    ("Hey Morgan what are you up to", JASPIE, MORGAN, 0.7, 0.9, "participant_name_in_first_words"),
    ("What did you think, Morgan?", JASPIE, MORGAN, 0.6, 0.8, "participant_name_at_end"),
    ("Jaspie, ask Astra if she likes it", MORGAN, JASPIE, 0.7, 0.9, "participant_name_in_first_words"),
    ("Morgan, ask Astra if she likes it", JASPIE, MORGAN, 0.7, 0.9, "participant_name_in_first_words"),
    ("Will, can you pass that over?", JASPIE, WILL, 0.6, 0.9, "participant_name"),
    ("Hey Will how are you", JASPIE, WILL, 0.6, 0.9, "participant_name"),
    # --- a participant only mentioned
    ("Morgan said it was fine", JASPIE, None, 0.0, 0.3, "mentions_participant_third_person"),
    ("I told Morgan about it yesterday", JASPIE, None, 0.0, 0.3, "mentions_participant_third_person"),
    # --- no name at all, nothing before it
    ("the weather is nice today", JASPIE, None, 0.0, 0.0, "unclear"),
    ("it's getting late", MORGAN, None, 0.0, 0.0, "unclear"),
    ("I'm Jaspie by the way", JASPIE, None, 0.0, 0.0, "unclear"),                 # her own name is nobody's addressee
    ("Will you come to the cinema?", JASPIE, None, 0.0, 0.0, "unclear"),          # "will" is a verb here, not Will
    ("what time is it", JASPIE, None, 0.0, 0.0, "unclear"),                      # a question with no context, no t
    # --- names that are not names: URLs, other words
    ("check https://astra.example.com/page out", JASPIE, None, 0.0, 0.0, "unclear"),
    ("look at astra.py for that", JASPIE, None, 0.0, 0.0, "unclear"),
    ("Astraeus is a good book", JASPIE, None, 0.0, 0.0, "unclear"),
    ("the astra_bot token", JASPIE, None, 0.0, 0.0, "unclear"),
    # --- punctuation Whisper actually writes
    ("Astra-- what do you think", JASPIE, HER, 0.8, 0.9, "name_in_first_words"),
    ("Astra" + chr(0x2014) + "what do you think", JASPIE, HER, 0.8, 0.9, "name_in_first_words"),   # an em dash
    ("Astra... are you there", JASPIE, HER, 0.8, 0.9, "name_in_first_words"),
    ("  ASTRA, WAKE UP  ", MORGAN, HER, 0.8, 0.9, "name_in_first_words"),
]


@pytest.mark.parametrize("text,speaker,who,lo,hi,reason", NAMED, ids=[r[0][:40] for r in NAMED])
def test_named_lines(text, speaker, who, lo, hi, reason):
    got_who, conf, got_reason = g(text, speaker)
    assert got_who == who, (text, got_who, conf, got_reason)
    assert lo <= conf <= hi, (text, conf, got_reason)
    assert reason in got_reason, (text, got_reason)


def test_the_table_is_at_least_forty_lines():
    assert len(NAMED) >= 40


def test_known_ambiguity_is_resolved_toward_not_claiming():
    # "Astra is ..." with no comma and no question mark reads as a statement ABOUT
    # her; a missed vocative costs one unanswered line, a false one costs a reply
    # to somebody who was not asking her (and, in Stage 3, a spoken turn).
    who, conf, _ = g("Astra is it going to rain tomorrow")
    assert who is None and conf < 0.5


def test_third_person_mentions_are_never_to_her_and_never_above_low():
    for text, speaker, who, lo, hi, reason in NAMED:
        if reason == "mentions_her_third_person":
            got_who, conf, _ = g(text, speaker)
            assert got_who != HER
            assert conf < 0.5 and band(conf) == "low"


# ---------------------------------------------------------------- confidence
def test_nothing_claims_more_than_point_nine():
    for text, speaker, *_ in NAMED:
        assert g(text, speaker)[1] <= MAX_CONFIDENCE
    assert MAX_CONFIDENCE == 0.9


def test_bands():
    assert band(0.9) == band(0.8) == "high"
    assert band(0.79) == band(0.5) == "medium"
    assert band(0.49) == band(0.0) == "low"
    assert band(None) == band("x") == "low"


# ---------------------------------------------------------------- aliases
def test_whisper_near_miss_is_a_weaker_alias_and_only_when_asked_for():
    assert g("Astro, are you there?")[0] is None                       # not a default alias
    who, conf, reason = g("Astro, are you there?", weak_aliases=WHISPER_NEAR_MISSES)
    assert who == HER and 0.5 <= conf <= 0.7 and reason == "alias_name_in_first_words"
    # the real name stays stronger
    assert g("Astra, are you there?")[1] > conf


def test_a_weak_alias_mentioned_in_the_third_person_claims_nothing():
    # "aster" is a flower: not a mention of her
    assert g("the aster is blooming", weak_aliases=WHISPER_NEAR_MISSES) == (None, 0.0, "unclear")


def test_extra_strong_alias():
    who, conf, _ = g("Hey Ash, you there?", aliases=("astra", "ash"))
    assert who == HER and conf >= 0.8


# ---------------------------------------------------------------- participants
def test_participants_may_have_several_spoken_forms_and_multiword_names():
    people = {MORGAN: ["Morgan Freeman", "mesx7235"], JASPIE: "Jaspie Smart", WILL: "Will"}
    assert g("Morgan, did you watch the film?", JASPIE, people)[0] == MORGAN
    assert g("Jaspie, ask him", MORGAN, people)[0] == JASPIE
    # only the FIRST word of a long name is a spoken form: "smart" is not Jaspie
    assert g("That was really smart, Morgan", JASPIE, people)[0] == MORGAN
    assert g("what a smart idea that was", MORGAN, people)[0] is None


def test_her_own_entry_in_participants_is_not_another_human():
    people = dict(P)
    people[999] = "Astra"
    # alone with her except for the entry that is her: a pause question is to her at 0.5
    only_me = {JASPIE: "Jaspie", 999: "Astra"}
    assert g("what is the capital of France?", JASPIE, only_me, t=50.0, her_id=999)[:2] == (HER, 0.5)
    assert g("what is the capital of France?", JASPIE, only_me, t=50.0)[:2] == (HER, 0.5)   # found by her name too
    assert g("Morgan, hi", JASPIE, people, her_id=999)[0] == MORGAN


def test_the_speaker_is_never_the_addressee():
    assert g("Jaspie, you idiot", JASPIE)[0] is None
    assert g("Jaspie, you idiot", MORGAN)[0] == JASPIE


def test_a_common_word_name_needs_a_comma_or_a_greeting():
    assert g("Will you pass the salt")[0] is None
    assert g("Will, you pass the salt")[0] == WILL
    assert g("Hey Will you pass the salt")[0] == WILL
    # a rarer name needs neither
    assert g("Morgan you pass the salt")[0] == MORGAN


def test_the_earliest_name_spoken_to_wins():
    assert g("Hey Astra, Morgan wants to know")[0] == HER
    assert g("Morgan and Astra, what do you think?")[0] == MORGAN         # one target; documented


def test_only_names_as_whole_words():
    people = {MORGAN: "Mor", WILL: "Wil"}
    assert g("Morgan, hello", JASPIE, people)[0] is None
    assert g("More coffee?", JASPIE, people)[0] is None


# ---------------------------------------------------------------- follow-ups
HER_LINE = {"who": HER, "t0": 95.0, "t1": 100.0, "to": JASPIE}


def test_a_question_straight_after_her_line_is_a_medium_follow_up():
    who, conf, reason = g("what do you mean by that?", last=[HER_LINE], t=102.0)
    assert (who, reason) == (HER, "follow_up_after_her_line")
    assert 0.5 <= conf <= 0.6 and band(conf) == "medium"


def test_a_statement_straight_after_her_line_is_weaker_than_a_question():
    q = g("what do you mean by that?", last=[HER_LINE], t=102.0)
    s = g("yes I did and it was great", last=[HER_LINE], t=102.0)
    assert s[0] == HER and s[1] < q[1] and band(s[1]) == "medium"


def test_the_follow_up_fades_with_the_gap_and_ends_at_twenty_seconds():
    near = g("what do you mean?", last=[HER_LINE], t=104.0)[1]
    later = g("what do you mean?", last=[HER_LINE], t=112.0)[1]
    assert near > later >= 0.5
    late_statement = g("yes I did", last=[HER_LINE], t=112.0)
    assert late_statement[0] == HER and band(late_statement[1]) == "low"
    gone = g("yes I did", last=[HER_LINE], t=130.0)
    assert gone == (None, 0.0, "unclear")


def test_a_long_speech_after_her_line_is_not_a_reply_to_her():
    text = " ".join(["and"] * 30)
    assert g(text, last=[HER_LINE], t=101.0) == (None, 0.0, "unclear")


def test_a_name_beats_the_follow_up():
    who, conf, reason = g("Morgan, what do you think?", last=[HER_LINE], t=101.0)
    assert (who, reason) == (MORGAN, "participant_name_in_first_words")


def test_third_person_mention_beats_the_follow_up():
    assert g("did you hear what Astra said?", last=[HER_LINE], t=101.0)[:1] == (None,)


def test_she_was_talking_to_somebody_else():
    line = dict(HER_LINE, to=MORGAN)
    who, conf, reason = g("what do you mean?", JASPIE, last=[line], t=101.0)
    assert who == HER and conf <= 0.3 and reason == "follow_up_after_her_line_to_other"
    # ... but it is straightforward when the speaker is the one she spoke to
    assert g("what do you mean?", MORGAN, last=[line], t=101.0)[2] == "follow_up_after_her_line"


def test_the_speakers_own_earlier_lines_do_not_hide_her_line():
    mine = {"who": JASPIE, "t0": 100.5, "t1": 101.5}
    who, conf, reason = g("so what do you think?", last=[HER_LINE, mine], t=102.0)
    assert (who, reason) == (HER, "follow_up_after_her_line")


def test_another_humans_line_after_hers_means_no_follow_up():
    morgan = {"who": MORGAN, "t0": 100.5, "t1": 101.5}
    assert g("what do you mean?", JASPIE, last=[HER_LINE, morgan], t=102.0)[0] is None


def test_a_line_that_began_before_her_line_is_not_a_reply_to_it():
    # e2e finding: STT lands a transcript after she has already begun speaking, so her LATER line is in the
    # log when the earlier human line is filed. The gap used to be clamped to 0 and read as "straight after".
    who, conf, reason = g("what do you mean by that?", last=[HER_LINE], t=90.0)
    assert reason == "question_after_pause" and conf == 0.3          # a question after a silence, at most
    assert g("yes I did and it was great", last=[HER_LINE], t=94.9) == (None, 0.0, "unclear")
    # one that begins while she is still speaking is a butting-in, as before
    assert g("what do you mean by that?", last=[HER_LINE], t=97.0)[0] == HER


def test_records_logged_out_of_time_order_are_read_oldest_first():
    morgan = {"who": MORGAN, "t0": 101.0, "t1": 102.0}
    # the log order is the order transcripts landed: Morgan's later line is filed before her earlier one
    assert g("what do you mean?", JASPIE, last=[morgan, HER_LINE], t=103.0)[0] is None
    assert g("what do you mean?", JASPIE, last=[HER_LINE, morgan], t=103.0)[0] is None


def test_a_later_line_of_hers_does_not_hide_the_pause_before_a_question():
    alone = {JASPIE: "Jaspie"}
    later = {"who": HER, "t0": 95.0, "t1": 100.0}
    assert g("what is the capital of France?", participants=alone, last=[later], t=50.0)[2] == \
        "question_after_pause_alone_with_her"


def test_without_a_time_the_follow_up_is_guessed_from_order_alone_and_weaker():
    who, conf, reason = g("what do you mean by that?", last=[HER_LINE])
    assert who == HER and conf == 0.5 and reason == "follow_up_after_her_line"
    assert g("yes I did", last=[HER_LINE])[1] < 0.5


def test_a_question_after_a_pause():
    # others on the call: a weak guess
    who, conf, reason = g("what is the capital of France?", last=[{"who": MORGAN, "t0": 0, "t1": 10}], t=50.0)
    assert (who, reason) == (HER, "question_after_pause") and conf == 0.3
    # alone with her: a better one
    alone = {JASPIE: "Jaspie"}
    who, conf, reason = g("what is the capital of France?", participants=alone, t=50.0)
    assert (who, conf, reason) == (HER, 0.5, "question_after_pause_alone_with_her")


def test_a_question_straight_after_a_human_is_not_guessed_to_her():
    morgan = {"who": MORGAN, "t0": 8.0, "t1": 9.5}
    assert g("what do you mean?", last=[morgan], t=10.0) == (None, 0.0, "unclear")


def test_a_statement_after_a_pause_is_unclear():
    assert g("it is getting late", t=50.0) == (None, 0.0, "unclear")


def test_questions_without_a_question_mark_are_found():
    alone = {JASPIE: "Jaspie"}
    assert g("what is the capital of France", participants=alone, t=50.0)[2] == "question_after_pause_alone_with_her"
    assert g("so what is the capital of France", participants=alone, t=50.0)[2] == "question_after_pause_alone_with_her"
    assert g("isn't that odd", participants=alone, t=50.0)[0] == HER


def test_last_speakers_forms_tuples_objects_and_junk():
    as_tuple = (HER, 95.0, 100.0)
    as_obj = SimpleNamespace(user_id="astra", start=95.0, end=100.0)
    for rec in (as_tuple, as_obj, HER_LINE):
        assert g("what do you mean?", last=[rec], t=102.0)[0] == HER
    junk = [None, 5, "x", {}, {"who": None}, (), object(), {"who": HER, "t0": "bad", "t1": "bad"}]
    g("what do you mean?", last=junk, t=102.0)           # does not raise


def test_her_id_marks_her_records():
    rec = {"who": 999, "t0": 95.0, "t1": 100.0}
    assert g("what do you mean?", last=[rec], t=101.0, her_id=999)[0] == HER
    assert g("what do you mean?", last=[rec], t=101.0)[0] is None      # 999 is just somebody


# ---------------------------------------------------------------- purity and junk
def test_empty_and_junk_text():
    for text in ("", "   ", None, "...", "?!", "-", "<@123>", "https://x.y/z"):
        assert g(text)[0] is None
    assert g("")[2] == "empty" and g(None)[2] == "empty"
    for text in (5, 5.5, b"bytes", ["a"], object()):
        res = g(text)
        assert isinstance(res, tuple) and len(res) == 3


def test_it_is_pure_and_does_not_mutate_its_arguments():
    people = dict(P)
    last = [dict(HER_LINE)]
    before = (dict(people), [dict(x) for x in last])
    a = g("what do you mean?", participants=people, last=last, t=101.0)
    b = g("what do you mean?", participants=people, last=last, t=101.0)
    assert a == b
    assert (people, last) == before


def test_random_text_never_raises_and_stays_in_range():
    rng = random.Random(7)
    vocab = ["astra", "Astra,", "hey", "morgan", "Will", "you", "what", "?", "said", "to", "and", "the", "jaspie",
             "think", "is", "!", "...", "<@5>", "http://a.b", "ask", "tell", "thanks", ",", "@Astra", "ok"]
    for _ in range(600):
        text = " ".join(rng.choice(vocab) for _ in range(rng.randint(0, 14)))
        recs = [{"who": rng.choice([HER, JASPIE, MORGAN, None]), "t0": rng.random() * 50,
                 "t1": rng.random() * 50, "to": rng.choice([None, HER, MORGAN])} for _ in range(rng.randint(0, 4))]
        who, conf, reason = g(text, rng.choice([JASPIE, MORGAN]), last=recs, t=rng.choice([None, rng.random() * 60]))
        assert 0.0 <= conf <= MAX_CONFIDENCE
        assert who in (None, HER, JASPIE, MORGAN, WILL)
        assert isinstance(reason, str) and reason
        if who is None:
            assert conf < 0.5, (text, conf, reason)


def test_module_source_is_ascii():
    import astra_voice.addressing as m
    with open(m.__file__, "rb") as fh:
        data = fh.read()
    data.decode("ascii")
    assert b"\r" not in data
