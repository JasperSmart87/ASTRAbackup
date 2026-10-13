"""Scripting a synthetic call: who says which sentence when, plus the ground truth.

WHY a script and not random chatter: every Stage-0 claim ("every segment attributed to
the right account", "overlap gives two rows", "her own audio is not heard as a person")
is a statement about WHO spoke WHAT and WHEN, so the test must know the answer. A
Scenario is the answer sheet: each call to say()/clip()/echo()/her() adds one item to a
participant's timeline AND one Truth row. Rendering (render.py) turns the sheet into audio
and packets; scoring (score.py) compares what the segmenter produced with the sheet.

Times are seconds from the start of the call at the SENDER (before any network delay).
`t0`/`t1` of a Truth are the first and last instant of speech (the corpus is trimmed so a
scheduled start is the start of the voice).
"""
from __future__ import annotations

import dataclasses
import math
from typing import Dict, List, Optional, Sequence, Union

from . import clips as _clips
from . import corpus as _corpus

# Three "voices" from one Piper voice: the same samples played as if recorded at a different
# rate (lower = deeper and slower, higher = brighter and faster). Rates chosen so the
# 48 kHz conversion is a small rational ratio (320/147, 120/49, 40/21).
VOICE_RATES = {"a": 22050, "b": 19600, "c": 25200}


@dataclasses.dataclass
class Participant:
    user_id: int
    name: str
    gain_db: float = 0.0          # added to the corpus level (active speech RMS -23 dBFS)
    voice: str = "a"              # 'a' | 'b' | 'c'
    bot: bool = False             # another bot in the channel (must be dropped at frame level)
    noise_floor_db: float = -62.0     # white noise under everything this client sends
    vad: str = "dtx"              # 'dtx': client sends only while it hears speech (Discord's way)
                                  # 'continuous': every 20 ms frame, silence included (the pessimist)


@dataclasses.dataclass(frozen=True)
class Truth:
    user_id: int
    kind: str                     # 'speech' | 'clip' | 'echo' | 'her'
    ref: str                      # corpus id or clip name
    text: str                     # words said ('' for a clip)
    t0: float
    t1: float
    to: Optional[str]             # intended addressee: 'astra' | 'room' | a name | None
    bot: bool = False

    @property
    def speechlike(self) -> bool:
        """True where a transcript is expected: a person (or bot) speaking, or an echo of her."""
        return self.kind in ("speech", "echo")


@dataclasses.dataclass
class Item:
    user_id: int
    kind: str                     # 'speech' | 'clip' | 'echo'
    ref: str
    t0: float
    t1: float
    gain_db: float = 0.0
    delay_s: float = 0.0          # echo only
    noise_db: float = -55.0       # echo only
    rt60_s: float = 0.15          # echo only


UserRef = Union[int, str]


class Scenario:
    def __init__(self, participants: Sequence[Participant], *, duration_s: Optional[float] = None, seed: int = 1):
        if not participants:
            raise ValueError("a call needs at least one participant")
        self.participants: Dict[int, Participant] = {}
        for p in participants:
            if p.user_id in self.participants:
                raise ValueError("duplicate user id %r" % (p.user_id,))
            if p.voice not in VOICE_RATES:
                raise ValueError("unknown voice %r" % (p.voice,))
            if p.vad not in ("dtx", "continuous"):
                raise ValueError("unknown vad mode %r" % (p.vad,))
            self.participants[p.user_id] = p
        self.duration_s = duration_s
        self.seed = int(seed)
        self.items: List[Item] = []
        self.truth: List[Truth] = []
        self._corpus = _corpus.load_corpus()

    # -- lookups

    def uid(self, who: UserRef) -> int:
        if isinstance(who, int):
            if who not in self.participants:
                raise KeyError("no participant with id %r" % (who,))
            return who
        for p in self.participants.values():
            if p.name.lower() == str(who).lower():
                return p.user_id
        raise KeyError("no participant named %r" % (who,))

    def _speech_len_s(self, sid: str, voice: str) -> float:
        u = self._corpus[sid]
        return len(u.pcm) / float(VOICE_RATES[voice])

    def total_duration(self) -> float:
        end = max([t.t1 for t in self.truth] + [0.0])
        end = max(end, max([i.t1 for i in self.items] + [0.0]))
        return self.duration_s if self.duration_s is not None else end + 2.0

    # -- scripting (each returns the END time of what it added, so calls chain)

    def say(self, who: UserRef, sid: str, at: float, to: Optional[str] = None, gain_db: float = 0.0) -> float:
        uid = self.uid(who)
        p = self.participants[uid]
        u = self._corpus[sid]
        if u.role != "human":
            raise ValueError("%s is one of HER lines; use her() and echo()" % sid)
        t1 = at + self._speech_len_s(sid, p.voice)
        self.items.append(Item(uid, "speech", sid, at, t1, gain_db))
        self.truth.append(Truth(uid, "speech", sid, u.text, at, t1, to if to is not None else u.to, p.bot))
        return t1

    def say_seq(self, who: UserRef, sids: Sequence[str], at: float, gap_s: float = 0.4,
                to: Optional[str] = None) -> float:
        """Several sentences by one person with short pauses (a monologue, to test the cap)."""
        t = at
        for k, sid in enumerate(sids):
            end = self.say(who, sid, t, to=to)
            t = end + gap_s
        return t - gap_s

    def clip(self, who: UserRef, name: str, at: float, gain_db: float = 0.0) -> float:
        uid = self.uid(who)
        spec = next(s for s in _clips.SPECS if s.name == name)
        t1 = at + spec.duration_s
        self.items.append(Item(uid, "clip", name, at, t1, gain_db))
        self.truth.append(Truth(uid, "clip", name, "", at, t1, None, self.participants[uid].bot))
        return t1

    def her(self, sid: str, at: float) -> float:
        """She speaks `sid` at `at`. It is in NO participant's stream (Discord does not send a bot its
        own audio back); it exists so echo() can feed it into a person's microphone."""
        u = self._corpus[sid]
        if u.role != "her":
            raise ValueError("%s is not one of her lines" % sid)
        t1 = at + len(u.pcm) / float(VOICE_RATES["a"])
        self.truth.append(Truth(0, "her", sid, u.text, at, t1, u.to, False))
        return t1

    def echo(self, who: UserRef, sid: str, her_at: float, delay_s: float = 0.2, gain_db: float = -14.0,
             noise_db: float = -55.0, rt60_s: float = 0.15) -> float:
        """Her line `sid` (spoken at `her_at`, see her()) leaks from `who`'s speakers into their
        microphone: delayed, quieter, low-passed, reverberant, with room noise. It is audio in
        THEIR stream and a person cannot be told from it by the segmenter."""
        uid = self.uid(who)
        u = self._corpus[sid]
        t0 = her_at + delay_s
        t1 = t0 + len(u.pcm) / float(VOICE_RATES["a"])
        self.items.append(Item(uid, "echo", sid, t0, t1, gain_db, delay_s=delay_s, noise_db=noise_db, rt60_s=rt60_s))
        self.truth.append(Truth(uid, "echo", sid, u.text, t0, t1, None, self.participants[uid].bot))
        return t1

    # -- views

    def speech_truth(self) -> List[Truth]:
        return [t for t in self.truth if t.speechlike]


# -- ready-made scripts used by the tests and by the calibration report

JASPIE, MORGAN, SAM, BOTTY = 1001, 1002, 1003, 1004


def three_speakers(*, vad: str = "dtx") -> Scenario:
    """Three people (two deep/bright voices), taking turns and then twice talking over each other,
    plus a bot in the channel. About 50 s. The workhorse scenario for attribution."""
    people = [
        Participant(JASPIE, "Jaspie", gain_db=0.0, voice="a", vad=vad),
        Participant(MORGAN, "Morgan", gain_db=-5.0, voice="b", vad=vad),
        Participant(SAM, "Sam", gain_db=-9.0, voice="c", vad=vad),
        Participant(BOTTY, "Botty", gain_db=-3.0, voice="a", bot=True, vad=vad),
    ]
    sc = Scenario(people, duration_s=None, seed=3)
    t = 1.0
    t = sc.say(JASPIE, "s01", t) + 1.6        # to Astra
    t = sc.say(MORGAN, "s02", t) + 1.2
    t = sc.say(SAM, "s03", t) + 1.4           # to Morgan
    t = sc.say(MORGAN, "s04", t) + 1.0
    t = sc.say(JASPIE, "s05", t) + 1.5
    t = sc.say(SAM, "s11", t) + 1.2           # "Yes."
    t = sc.say(BOTTY, "s09", t) + 1.0         # a bot talks
    # two people talking over each other for about 1.5 s
    a = t
    sc.say(JASPIE, "s08", a)
    sc.say(MORGAN, "s07", a + 0.7)
    t = a + 6.0
    t = sc.say(SAM, "s10", t) + 1.5
    t = sc.say(JASPIE, "s06", t) + 1.0
    return sc
