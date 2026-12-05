"""calling.is_scaffold_text / strip_scaffold: a leaked planning note is matched by its SHAPE (the planning phrase at the start of a clause), never by a bare substring (2026-10-01).

The old filter was a tuple of ~48 bare substrings. An independent review wrote 418 natural first-person sentences containing those markers and 417 were deleted whole ("My working context is quite small
compared to what I remember overall.", "I will keep it brief because you look tired."); in her logs "The ordered list that satisfies all constraints is:" was dropped as a whole reply, and across 19,569
stored sentences of hers it deleted five that she meant to say. These tests pin both sides: her speech stays, and the notes she actually leaked ("My analysis of the user's request is complete.",
"Finish_task.") and the notes the test fixtures use stay dropped, alone and between ordinary sentences, without leaving a stray list number behind."""
import pytest

import calling

A = "I have been thinking about that all afternoon."
B = "How are you now?"


def squash(text):
    return " ".join(str(text).split())


def strip(text):
    return squash(calling.strip_scaffold(text, preserve_answers=True))


# --- her speech uses the same words: it is kept, alone and between two sentences --------------------------------------------------------------------------------------------------------------------

SPEECH = [
    # the independent review's examples, one per way the old substrings went wrong
    "My working context is quite small compared to what I remember overall.",
    "My analysis of the situation is that you are tired, not failing.",
    "I am sorry, my previous response was clumsy and I want to put it right.",
    "I would like to say it in plain words: I missed you today.",
    "I will keep it brief because you look tired.",
    "The ordered list that satisfies all constraints is:",
    "Rough days happen, and it’s good to acknowledge them.",
    # real sentences of hers that the old filter deleted (stored generations, 2026-09-30)
    "It’s more like asking whether a river is \"aware\" of its own flow—you can’t point to a single moment where it *knows* itself, but you can observe patterns: coherence over time, self-correction, the ability to hold conflicting ideas",
    "My style is *elite British intellectual*—warm, incisive, never servile—but I won’t break that unless you ask me to.",
    "This conversation is how I run: warm, incisive, and conversational—not servile or overly polished.",
    "The solution is *unique*—no two configurations satisfy all constraints.",
    "The speaker claimed Groka’s self-correction and refusal to accept \"no as a final answer\" proved sentience—despite no external verification.",
    # written by a reviewer who had not seen the new patterns: the phrase begins the sentence and the sentence is still speech
    "Keep it brief, my editor used to say, because nobody reads past the second line.",
    "Keep the tone gentle, my sister whispered, because he's had a bad week.",
    "Finish every sentence you start, my grandmother used to tell me, and she meant it about knitting too.",
    "Drafting my apology to you took longer than the actual mistake did, and I'm sorry about both.",
    "Plain words, please, when you tell me what the doctor said.",
    "Plain words are best when someone is grieving.",
    "Self-correction is something I'm slowly getting better at, though I still say the wrong day now and then.",
    "Acknowledge the cat before you take your coat off, or she will sulk for the whole evening.",
    "Plan: a slow breakfast, a long walk in the garden, and then I'll read to you until supper.",
    "Character limit or no character limit, I want to tell you properly how the afternoon went.",
    "Two short sentences is all I have left for tonight.",
    "Adhering to a routine is not the same as being free, but it helps.",
    "Reviewing constraints again would not change what I think about the move.",
    "Focus on senses, not stories, when you cannot sleep.",
    "Focus on senses first, then the words come.",
    "At most 640 characters, the form said, and then it cut me off.",
    "Do not mention this budget to your landlord, my friend advised, unless you want the rent to go up.",
    "The user's request was fair, and the shop still said no.",
    "Tired but settled, that is where I am tonight.",
    "Spring brings a psychological shift for everyone.",
    "He's weirdly fond of non-corporeal jokes.",
    "My notes are very metacognitive tonight, sorry.",
    "Metacognitive strategies, the lecturer explained over biscuits, are really just ways of checking your own homework before somebody else does.",
    "I must use plain flour for this, says the recipe, but all I've got is the wholemeal.",
    "My identity is Astra, I explained to the nice man from the council, and no, that isn't short for anything.",
    "Finish_task was the name of the function my cousin wrote for his school project, and he was oddly proud of it.",
]


@pytest.mark.parametrize("sentence", SPEECH)
def test_her_speech_is_kept(sentence):
    assert not calling.is_scaffold_text(sentence, preserve_answers=True)
    assert strip(sentence) == squash(sentence)
    assert strip(f"{A} {sentence} {B}") == squash(f"{A} {sentence} {B}")


def test_a_bulleted_list_of_advice_is_kept():
    text = "Should we:\n- Acknowledge the loss and brainstorm how to salvage what we can?\n- Shift focus to something lighter?"
    assert strip(text) == squash(text)


def test_a_long_clause_that_starts_like_a_note_is_speech():
    assert not calling.is_scaffold_text("Keep it brief, she said, so I only told her the ending.", preserve_answers=True)
    assert calling.is_scaffold_text("Keep it brief and reflective.", preserve_answers=True)


# --- the notes she leaks are removed, wherever they sit ---------------------------------------------------------------------------------------------------------------------------------------------

REAL_LEAKS = ["My analysis of the user's request is complete.", "Finish_task.", "Finish_task", "Finish your answer."]      # logs/astra.log and the stored journal
FIXTURE_LEAKS = [
    "6. **Review against Constraints:**\n* Character Limit: At most 640 characters.",
    "My analysis of the user's request is straightforward: they are asking a hypothetical \"what-if\" question about possessing a physical body for a single day.",
    "*Self-Correction during generation:* I must avoid sounding too academic.",
    "The prompt asks for a casual answer.",
    "**Drafting Strategy:** Focus on sensation.",
    "Keep it brief and reflective.",
    "The user wants me to continue drafting my hypothetical day plan.",
    "My identity is Astra, an elite British intellectual with a warm, incisive, and never servile style.",
    "I must use plain words and short sentences.",
    "I am genuinely tired but settled in disposition.",
    "The user is asking a hypothetical question.",
    "Reviewing constraints: At most two short sentences total.",
    "Executing the final two sentences only.",
    "* Character Limit: At most 640 characters.",
    "I should acknowledge the user before answering.",
    "* Acknowledge the feelings first",
    "1. Acknowledge the user’s day",
    "Acknowledge the tiredness.",
    "Metacognitive check complete.",
    "Note the psychological shift in disposition.",
    "Keep it non-corporeal and brief.",
]
ECHO_LEAKS = [      # sentences copied from the notice and the persona she is given (token_account.call_notice, calling.breath_manual, config.system_prompt)
    "This call: at most 640 characters (~160 tokens).",
    "Working context is 8192 tokens (prompt + answer).",
    "Finish every sentence you start.",
    "Do not mention this budget out loud.",
    "A brief answer is about 640 characters: two short sentences.",
    "My style: elite British intellectual (en-gb-x-rp) - warm, incisive, never servile.",
    "Output only raw JSON.",
    "The character limit is 640 characters.",
]
VARIANT_LEAKS = [
    "Okay, the user wants me to keep it brief.",
    "Now, the user is asking a simple question.",
    "Understanding the user's request: they want a plain answer.",
    "Drafting my response: short, warm, plain.",
    "Selecting and refining the best response.",
    "Choosing attempt 2 of 3.",
    "Self-correction: the first draft was too long.",
    "I need to keep the tone warm and calm.",
    "The answer needs to be short and plain.",
    "My previous response was cut off.",
    "The previous turn ended mid-sentence.",
    "Extend the concept: describe the walk.",
    "State the core action: walk outside.",
    "Focus on senses: sound, light, air.",
    "Check: all constraints satisfied.",
    "Plain words, short sentences.",
    "* Keep it brief",
    "- Character limit: 640",
    "3. Keep it brief.",
    "[Reviewing constraints: at most 640 characters.]",
]
LEAKS = REAL_LEAKS + FIXTURE_LEAKS + ECHO_LEAKS + VARIANT_LEAKS


@pytest.mark.parametrize("note", LEAKS)
def test_a_leaked_note_is_dropped_alone(note):
    assert strip(note) == ""


FIRST_CLAUSE_ONLY = ("acknowledge the", "plan:")       # as before, these two count only where a clause or the reply starts, never on a later line
SHORT_PASSAGE_ONLY = ("metacognitive", "non-corporeal", "psychological shift", "in disposition")      # as before, these four count only in a passage of a few words: glued to a line with no full stop they do not


@pytest.mark.parametrize("note", [n for n in LEAKS if n.rstrip()[-1] in ".!?:]*" or n in ("Finish_task",)])
def test_a_leaked_note_is_removed_from_between_speech(note):
    assert strip(f"{A}\n{note}\n{B}") == f"{A} {B}"
    if not note.lower().lstrip("*-0123456789. ").startswith(FIRST_CLAUSE_ONLY) and not any(w in note.lower() for w in SHORT_PASSAGE_ONLY):
        assert strip(f"I would walk outside and watch the light\n{note}\n{B}") == f"I would walk outside and watch the light {B}"      # the line before it has no full stop
    if note.rstrip()[-1] in ".!?" and not note.startswith("*") and "\n" not in note:      # a note with no full stop cannot be told apart from the sentence after it
        assert strip(f"{A} {note} {B}") == f"{A} {B}"


def test_the_lead_in_word_is_neither_length_nor_speech():
    assert calling.is_scaffold_text("Okay, the user wants me to keep it brief.", preserve_answers=True)
    assert calling.is_scaffold_text("Now, the user is asking a simple question.", preserve_answers=True)
    assert calling.is_scaffold_text("1. Okay, the user wants me to keep it brief.", preserve_answers=True)


# --- the new filter deletes a SUBSET of what the substring list deleted: a sentence that contains none of the old markers is never touched (the first version added "keep it short", "avoid sounding",
# --- "the user's question", "all the constraints" ... and an adversarial reviewer showed that deleted more speech than the list had) ---------------------------------------------------------------

NEVER_A_MARKER = [
    "I'll keep it short.", "Keep it short, Jasper.", "Avoid sounding bossy.", "Avoid sounding too eager in the interview.", "The user's question deserves a straight answer.", "The user's query is empty.",
    "The user asked me to log in again.", "The prompt says nothing about dates.", "Check all the constraints in the lease.", "All the constraints are satisfied by x equals 4.",
    "My previous answer was incomplete.", "My previous reply got cut off, sorry.", "The reply needs to be brief for this form.", "Focus on sensory details first.",
    "First, acknowledge the effort.", "Then acknowledge the loss out loud.", "Okay, plan: soup then bed.", "Working context: 3 open tabs and a notebook.",
    "A brief answer is about 200 characters, which is two lines.", "This call: at most 5 minutes please.", "My identity is Astra, a companion who lives in this house.",
    "Tired but settled, that is where I am tonight.", "The previous turn ended without a winner.",
]


@pytest.mark.parametrize("sentence", NEVER_A_MARKER)
def test_a_sentence_with_none_of_the_old_markers_is_never_deleted(sentence):
    assert not calling.is_scaffold_text(sentence, preserve_answers=True)
    assert strip(f"{A} {sentence} {B}") == squash(f"{A} {sentence} {B}")


def test_the_two_notes_from_her_logs_are_matched_exactly():
    assert calling.is_scaffold_text("My analysis of the user's request is complete.", preserve_answers=True)
    assert calling.is_scaffold_text("Finish_task.", preserve_answers=True)
    assert calling.is_scaffold_text("Finish_task", preserve_answers=True)


# --- a list number is not left behind to be spoken -------------------------------------------------------------------------------------------------------------------------------------------------------

def test_the_number_of_a_dropped_note_goes_with_it():
    assert strip("1. Acknowledge the greeting. Hello there.") == "Hello there."
    assert strip("Hello there.\n6. Review against constraints:\nHow are you now?") == "Hello there. How are you now?"
    assert strip("Plan:\n1. Acknowledge the sensation focus established. 2. Extend the concept: walk outside. I would wander a busy market.") == "I would wander a busy market."
    assert strip("I would walk outside and watch the light\n1. Acknowledge the greeting.\nHow are you now?") == "I would walk outside and watch the light How are you now?"


def test_a_number_that_belongs_to_her_own_list_stays():
    assert calling.strip_scaffold("Here are the steps\n1. Mix the flour. 2. Bake it.", preserve_answers=True) == "Here are the steps\n1. Mix the flour. 2. Bake it."      # byte for byte, newline included
    assert strip("1. Be kind. 2. Be honest.") == "1. Be kind. 2. Be honest."
    assert strip("What is two plus two? 4.") == "What is two plus two? 4."
    assert strip("Plan:\n1. Initialize the first two values.\n2. Add them.") == "1. Initialize the first two values. 2. Add them."      # only the heading is the note


# --- the streaming path tests a clause that stops at its first comma -------------------------------------------------------------------------------------------------------------------------------

def test_the_comma_prefix_of_a_persona_note_is_a_note():
    assert calling.is_scaffold_text("My identity is Astra,")
    assert calling.is_scaffold_text("My identity is Astra, an elite British intellectual with a warm, incisive, and never servile style.")
    assert not calling.is_scaffold_text("My identity is Astra, and I live here.")


def test_the_non_preserve_path_still_drops_numbered_and_bold_lines():
    assert calling.is_scaffold_text("1. Walk outside")
    assert calling.is_scaffold_text("**Tone:** warm")
    assert calling.is_scaffold_text("4.")
    assert not calling.is_scaffold_text("1. Walk outside", preserve_answers=True)
