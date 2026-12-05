import re
import time
import threading
from collections import deque
from difflib import SequenceMatcher

_LAUGH = re.compile(
    r"\[?(laughter|laughing|chuckle|giggle)\]?|\b(ha(ha)+|hehe|lol)\b", re.I)
_ANIMAL = re.compile(
    r"\[?(dog|bark|woof|meow|cat|bird|animal|chirp)\]?", re.I)
_MUSIC = re.compile(r"\[?(music|singing)\]?", re.I)
_CLAP = re.compile(r"\[?(applause|clapping)\]?|\bclap", re.I)
_FILLER = re.compile(r"^(um+|uh+|erm+|mm+|hmm+|yeah|ok|oh)$", re.I)
_WORDS = re.compile(r"[a-zA-Z]{2,}")
_REPLAY_WORDS = re.compile(r"[\w']+")
_EXIT_PHRASE = r"(?:goodbye|stop|that's all|go to sleep|dismissed)"


def _replays(transcript, references, now, max_age_s, min_words=5):
    """Match a recent recorded playback line, never a topic or one word."""
    words = _REPLAY_WORDS.findall(str(transcript or '').casefold())[:100]
    if len(words) < min_words:
        return False
    for row in references or ():
        if not isinstance(row, dict):
            continue
        stamp = row.get('at')
        if not isinstance(stamp, (int, float)) or isinstance(stamp, bool):
            continue
        if not 0 <= now - stamp <= max_age_s:
            continue
        if row.get('kind', 'transcript') != 'transcript':
            continue
        recorded = _REPLAY_WORDS.findall(str(row.get('text') or '').casefold())[:600]
        if len(recorded) < min_words:
            continue
        # A short soundtrack phrase inside a longer human request is not
        # enough evidence to discard the whole request.
        if len(words) > len(recorded) * 1.25:
            continue
        shorter, longer = (words, recorded) if len(words) <= len(recorded) else (recorded, words)
        if any(SequenceMatcher(None, shorter, longer[i:i + len(shorter)]).ratio() >= 0.86
               for i in range(len(longer) - len(shorter) + 1)):
            return True
    return False


class Participant:
    def __init__(self, wake_name="Astra", cooldown_s=3.5, attention_window_s=45.0):
        self.strict_name = wake_name.lower()
        self._exit_command = re.compile(
            rf"(?:(?:(?:hey|hi|okay|ok)\s+)?{re.escape(self.strict_name)}\s+"
            rf"(?:please\s+)?{_EXIT_PHRASE}|{_EXIT_PHRASE}\s+{re.escape(self.strict_name)})",
            re.I,
        )
        self.aliases = ["ashtray", "astrid", "extra", "astro", "astera", "star"]
        self.cooldown_s = cooldown_s
        self.attention_window_s = attention_window_s
        self.last_spoke_ts = 0.0
        self._own_played = deque(maxlen=12)
        self._own_played_lock = threading.Lock()
        self._heard_faces = deque(maxlen=8)   # build76 ASTRA_ROOM_ADDRESSEE: (text, face, at) when a line was heard
        self.last_addressee = None            # build76: the latest heard-line judgement (speaker not known yet)

    def note_own_playback(self, text: str, *, at=None):
        """Keep a bounded in-memory record after audio really played."""
        if len(_REPLAY_WORDS.findall(str(text or ''))) < 2:
            return
        with self._own_played_lock:
            self._own_played.append({'text': str(text),
                                     'at': time.time() if at is None else float(at)})

    def sound_kind(self, transcript: str):
        t = str(transcript or "")
        if _LAUGH.search(t):
            return "laughter"
        if _ANIMAL.search(t):
            return "an animal"
        if _MUSIC.search(t):
            return "music"
        if _CLAP.search(t):
            return "clapping"
        return None

    def _note_addressee(self, transcript, face, now):
        """build76 ASTRA_ROOM_ADDRESSEE (off = nothing): who this heard line was said to, from the words and the
        gaze, logged; the verdict of should_respond is never changed here."""
        try:
            import room_addressee  # noqa: PLC0415
            if not room_addressee.on():
                return
            snap = dict(face) if isinstance(face, dict) else None
            self._heard_faces.append((str(transcript), snap, now))
            j = room_addressee.judge(transcript, speaker=None, face=snap, now=now)
            room_addressee.log_shadow(j, transcript, speaker=None, intent="heard")
            self.last_addressee = j
        except Exception:  # noqa: BLE001
            pass

    def face_when_heard(self, transcript):
        """build76: the face snapshot taken when this line was heard (None if not kept)."""
        for text, face, _at in reversed(self._heard_faces):
            if text == str(transcript):
                return face
        return None

    def should_respond(self, transcript: str, *, playback=(), own_speech=(), watch_active=False, face=None):
        """A mic turn may be spoken to Astra; matching playback is not one.

        EXIT needs direct address and a standalone command. During Watch it
        is withheld because an ASR miss could otherwise terminate the app.
        """
        if not transcript:
            return "NO"
        now = time.time()
        t = transcript.lower().strip()
        if now - self.last_spoke_ts < self.cooldown_s:
            return "NO"
        exit_command = bool(self._exit_command.fullmatch(re.sub(r"[,.!?]+", " ", t).strip()))
        with self._own_played_lock:
            played = tuple(self._own_played)
        own_evidence = tuple(own_speech or ()) + played
        own_words = len(_REPLAY_WORDS.findall(t))
        own_echo = _replays(t, own_evidence, now,
                            6.0 if own_words < 5 else 30.0,
                            2 if own_words < 5 else 5)
        min_words = 2 if exit_command else 5
        # Watch captions are produced by a separate loopback/ASR worker and
        # can arrive several seconds after the mic transcript. Keep their
        # evidence live longer while Watch is active; ordinary mic evidence
        # remains on the shorter window.
        video_age = 30.0 if watch_active else 12.0
        video_echo = _replays(t, playback, now, video_age, min_words)
        if own_echo or video_echo or (watch_active and exit_command):
            return "NO"
        if _FILLER.match(t):
            return "NO"
        if exit_command:
            return "EXIT"
        if self.sound_kind(t) and not _WORDS.search(re.sub(
                r"\[.*?\]|laughter|laughing|haha+|hehe|lol|bark|meow|woof",
                " ", t, flags=re.I)):
            return "SOUND"
        if len(t) > 2 and _WORDS.search(t):
            self._note_addressee(transcript, face, now)   # build76 ASTRA_ROOM_ADDRESSEE: log only
            return "YES"
        if self.sound_kind(t):
            return "SOUND"
        return "NO"
