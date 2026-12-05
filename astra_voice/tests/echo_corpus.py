"""A small corpus for tuning echo.py and for its tests: lines of the kind she
says (short spoken replies, 6-35 words), lines of the kind people say to her
(including short answers that share words with hers), and a noise model for
what Whisper makes of her voice coming back through a room.

Not a recording: the noise is simulated (word drops, near-spellings, a cut
fragment, a filler). The numbers it gives are the ones in the report, and the
honest limit is that real room echo is untested.
"""
import random

HER_LINES = [
    "I liked the ending best, it felt earned.",
    "That reminds me of a walk I took in the garden this morning.",
    "I am not sure I agree, but I can see why you would say that.",
    "The light in my room changes a lot in the afternoon, it goes gold.",
    "Yes, I can hear you fine.",
    "Hmm, let me think about that for a second.",
    "I would rather hear what Morgan thinks first.",
    "It was a quiet day for me, mostly reading and watching the rain.",
    "That is a good question and I do not have a tidy answer.",
    "Maybe we could watch it together on Friday.",
    "I do not remember saying that, but it sounds like me.",
    "The film was slow in the middle and then it all came together.",
    "Thank you, that is kind of you to say.",
    "I think the garden needs more flowers near the door.",
    "Okay, I will stop talking now.",
    "You were right about the music, it carried the whole scene.",
    "Not really, I only skimmed it, so I might be wrong.",
    "Sure, one moment.",
    "I have been wondering what makes a good ending, and I think it is surprise that feels inevitable.",
    "Good evening, Jaspie, how was your day?",
]

# What a person says right after her. Some of it shares words with her lines on
# purpose (short answers, "can you say that again"): that is where an echo
# check goes wrong. PARROTS below repeat her own words and are the one case the
# text alone cannot separate from an echo.
_ALL_HUMAN = [
    "yes", "yeah", "no", "okay", "I think so", "that's funny", "what did you say", "yeah I agree with that",
    "can you say that again", "I was just reading that too", "sorry what", "I am not sure either",
    "that makes sense", "no I haven't seen it", "it was a good film though", "what time is it",
    "let's watch it on Friday then", "I can hear you fine too", "the music was really good", "Morgan what do you think",
    "I'm going to make some tea", "did you see the match last night", "I thought the middle was slow",
    "we could go to the garden centre", "hold on my phone is ringing", "that's kind of you", "right okay stop",
    "I do not have an answer for that", "it was gold in the afternoon yesterday", "good evening everyone",
    "how was your day", "I only skimmed it", "one second", "can you hear me", "turn the music down a bit",
    "she said it was fine", "I really liked the ending", "I'm not sure I agree", "that is a good question",
    "I would rather watch something else",
]

PARROTS = frozenset((
    "I am not sure either", "that's kind of you", "how was your day", "I only skimmed it",
    "that is a good question", "I can hear you fine too", "I really liked the ending",
    "I'm not sure I agree", "I do not have an answer for that", "let's watch it on Friday then"))
HUMAN_ORDINARY = [h for h in _ALL_HUMAN if h not in PARROTS]
HUMAN_PARROTS = [h for h in _ALL_HUMAN if h in PARROTS]
HUMAN_LINES = HUMAN_ORDINARY + HUMAN_PARROTS


def _near(word, rng):
    """A near-spelling of a word, the way Whisper mis-writes a mushy one."""
    if len(word) < 4:
        return word
    i = rng.randrange(len(word))
    mode = rng.randrange(3)
    if mode == 0:
        return word[:i] + word[i + 1:]                       # drop a letter
    if mode == 1:
        return word[:i] + rng.choice("aeiou") + word[i + 1:]  # swap a vowel
    return word + rng.choice("sd")                          # add a letter


LEVELS = {
    "light": dict(drop=0.05, near=0.10, cut=0.0, filler=0.0),
    "medium": dict(drop=0.15, near=0.20, cut=0.25, filler=0.2),
    "heavy": dict(drop=0.25, near=0.30, cut=0.5, filler=0.3),
}


def noisy(line, rng, level):
    p = LEVELS[level]
    words = line.replace(",", "").replace(".", "").replace("?", "").lower().split()
    out = []
    for w in words:
        if rng.random() < p["drop"]:
            continue
        out.append(_near(w, rng) if rng.random() < p["near"] else w)
    if out and rng.random() < p["cut"]:
        keep = min(len(out), max(3, int(len(out) * rng.uniform(0.5, 0.9))))
        start = rng.randrange(0, len(out) - keep + 1)
        out = out[start:start + keep]
    if rng.random() < p["filler"]:
        out.insert(0, "uh")
    return " ".join(out)


def echo_cases(level, seed=1, per_line=10):
    rng = random.Random("{}:{}".format(level, seed))
    return [(i, noisy(line, rng, level)) for i, line in enumerate(HER_LINES) for _ in range(per_line)]
