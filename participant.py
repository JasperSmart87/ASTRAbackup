import re
import time

_LAUGH = re.compile(
    r"\[?(laughter|laughing|chuckle|giggle)\]?|\b(ha(ha)+|hehe|lol)\b", re.I)
_ANIMAL = re.compile(
    r"\[?(dog|bark|woof|meow|cat|bird|animal|chirp)\]?", re.I)
_MUSIC = re.compile(r"\[?(music|singing)\]?", re.I)
_CLAP = re.compile(r"\[?(applause|clapping)\]?|\bclap", re.I)
_FILLER = re.compile(r"^(um+|uh+|erm+|mm+|hmm+|yeah|ok|oh)$", re.I)
_WORDS = re.compile(r"[a-zA-Z]{2,}")


class Participant:
    def __init__(self, wake_name="Astra", cooldown_s=3.5, attention_window_s=45.0):
        self.strict_name = wake_name.lower()
        self.aliases = ["ashtray", "astrid", "extra", "astro", "astera", "star"]
        self.cooldown_s = cooldown_s
        self.attention_window_s = attention_window_s
        self.last_spoke_ts = 0.0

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

    def should_respond(self, transcript: str):
        """YES = a person's words. SOUND = non-speech. NO = echo/filler/empty.

        No wake word. Echo of her own mouth is the cooldown only.
        """
        if not transcript:
            return "NO"
        now = time.time()
        t = transcript.lower().strip()
        if now - self.last_spoke_ts < self.cooldown_s:
            return "NO"
        if _FILLER.match(t):
            return "NO"
        if re.search(r"\b(goodbye|stop|that's all|go to sleep|dismissed)\b", t):
            return "EXIT"
        if self.sound_kind(t) and not _WORDS.search(re.sub(
                r"\[.*?\]|laughter|laughing|haha+|hehe|lol|bark|meow|woof",
                " ", t, flags=re.I)):
            return "SOUND"
        if len(t) > 2 and _WORDS.search(t):
            return "YES"
        if self.sound_kind(t):
            return "SOUND"
        return "NO"
