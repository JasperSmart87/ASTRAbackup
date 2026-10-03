"""reply_polish recall repair (2026-10-01): the 8B experiment (PREDECLARATION_5, work/coherence-eval-2026-09-30) showed the whitelist missing the model's own closers, and an adversarial
review of the first repair (336 candidates: 254 natural, 65 ambiguous, 17 genuine closers) showed the repair itself removing natural text (187 of 254 natural candidates, 59 of 77 'I'm happy to'
ones) until each new shape was restricted to the contexts where it is a closer. Two lists: what MUST be removed (the real closers) and what MUST stay (the review's natural text, verbatim)."""
import pytest

import reply_polish as rp


@pytest.fixture(autouse=True)
def _polish_on(monkeypatch):
    monkeypatch.setenv('ASTRA_REPLY_POLISH', '1')
    monkeypatch.setenv('ASTRA_REPLY_OFFERS', '1')


def _dropped(reply, user='how are you today'):
    return rp.drop_tail_offer(reply, user, keep_one=True)[1]


# what she really wrote (8B, round 5) and the closers it stands for --------------------------------------------------------------------------------------------

@pytest.mark.parametrize('reply', [
    "It is 391. If you'd like, I can verify another example or explain how I arrived at the answer.",
    "It is a pleasant painting. Would you like me to inspect the saved file now, or are you curious about something else about the process?",
    "It is a pleasant painting. If you'd like to try it yourself, I'm happy to walk you through the process again or clarify any part of the reasoning.",
    "That sounds like a lot. If you'd like to unwind or shift focus, I'm happy to help, whether it's a distraction, a creative prompt, or just sitting quietly together.",
    "It is a pleasant painting. If you'd like to explore another puzzle or revisit this one, just say the word.",
    "The record shows two saves. If you'd like, I can open the files with `paint look` and describe what I see. Would you prefer that, or would you rather discuss something else about the process?",
    "The record shows two saves. If you'd like, I can clarify whether any were marked later. Otherwise, would you like to inspect the saved files visually now?",
])
def test_the_8b_closers_are_removed(reply):
    assert _dropped(reply), reply


# the review's natural text: each of these must survive -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('reply', [
    "If you want to talk, I'm happy to listen.",
    "I hear you. If you want to talk, I'm happy to listen.",
    "I hear you. If you're wondering whether I missed you, I'm glad to see you.",
    "I hear you. If you're right, I'm happy to be wrong.",
    "It is in the drawer. If you need to verify that, the receipt is in the drawer, but I'm happy to be wrong.",
    "Good. If you're ready, I'm ready to begin.",
    "Fine. If you would rather stop here, I'm happy to stop.",
    "Be careful. If you're going to be late, let me know you're okay.",
    "Be careful. If you're going out for long, let me know when you get home.",
    "Take care. If you're unsure about the dosage, just ask the pharmacist, not me.",
    "Take care. If you're not sure, feel free to ask your doctor before you take it.",
    "That is tricky. If you need legal advice, just ask a solicitor.",
    "Good for you. If you want a day off, just say so to Dana; she'll agree.",
    "I hear you. Would you like to review it before you reply?",
    "That rash looks angry. Would you like to examine it with a doctor sooner rather than later?",
    "Careful with that. Would you prefer to verify with the supplier before you eat it?",
    "It is cold. Want me to go over to the window and close it?",
    "I have been a bit short with you. Should I review how I've been speaking to you?",
    "It might rain. If you're curious, I might inspect the garden for snails before dawn.",
    "Good question. If you're asking whether I can inspect it, I can, but only through the text you send.",
])
def test_the_reviews_natural_text_stays(reply):
    assert not _dropped(reply), reply


def test_a_sincere_question_after_a_removed_closer_is_not_swallowed_by_the_fragment_rule():
    # the fragment rule joins only a question that offers a CHOICE back ("... or would you rather discuss something else?"); a sincere question that ends the reply is not part of the run,
    # so the offer before it is not trailing either and the whole reply is left as she said it
    assert _dropped("It is 391. If you'd like, I can verify another example. Would you rather that I stay quiet?") == []


def test_a_choice_question_joins_a_real_closer_but_never_opens_a_run():
    assert len(_dropped("It is 391. If you'd like, I can go over it again. Would you prefer that, or would you rather move on?")) == 2
    assert not _dropped("It is 391. Would you prefer that, or would you rather move on?")


@pytest.mark.parametrize('user', ['please check the file', 'Are you able to check the file?', 'do you mind looking at this', 'I need you to look at the canvas', "I'd like you to open the canvas"])
def test_a_request_in_other_words_stands_the_removal_down(user):
    assert rp.user_asked_for_options(user)
    assert not rp.drop_tail_offer("Yes. If you'd like, I can open it.", user)[1]
