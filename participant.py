import re
import time

class Participant:
    def __init__(self, wake_name="Astra", cooldown_s=3.0, attention_window_s=7.0):
        self.strict_name = wake_name.lower()
        # Words the Whisper model frequently mistakes for "Astra"
        self.aliases = ["ashtray", "astrid", "extra", "astro", "astera", "star"]
        self.cooldown_s = cooldown_s
        self.attention_window_s = attention_window_s
        self.last_spoke_ts = 0.0

    def should_respond(self, transcript: str):
        """Returns 'YES', 'NO', 'CONFUSED', or 'EXIT'."""
        if not transcript:
            return "NO"

        # 1. Define time BEFORE using it
        now = time.time()
        t = transcript.lower().strip()
        
        # 2. Enforce cooldown (Prevents her from interrupting herself or echo-looping)
        if now - self.last_spoke_ts < self.cooldown_s:
            return "NO"

        # 3. Filler-only guard (Ignore "umm", "hmm", "yeah")
        filler_only = re.compile(r"^(um+|uh+|erm+|mm+|hmm+|yeah|ok|oh)$", re.I)
        if filler_only.match(t):
            return "NO"

        # 4. The Exit Rule (Graceful Departure)
        if re.search(r"\b(goodbye|stop|that's all|go to sleep|dismissed)\b", t):
            return "EXIT"

        # --- CONTEXT & TRIGGERS ---
        in_attention_window = (now - self.last_spoke_ts < self.attention_window_s)
        
        has_exact_name = re.search(r"\b" + re.escape(self.strict_name) + r"\b", t)
        alias_pattern = r"\b(" + "|".join(map(re.escape, self.aliases)) + r")\b"
        has_alias = re.search(alias_pattern, t)
        
        is_direct = re.match(r"^(hey|hello|hi|listen|so)\b", t, re.I)
        is_question = t.endswith("?") or re.match(r"^(can|could|would|what|why|how|when|where|who|are|is)\b", t, re.I)

        # --- THE DECISION TREE ---

        # 1. ALWAYS YES: Explicitly called by her exact name
        if has_exact_name:
            return "YES"
            
        # 2. ALWAYS YES: We are in an active, flowing conversation
        # (She will keep answering until you pause for more than 7 seconds)
        if in_attention_window and len(t) > 3:
            return "YES"
            
        # 3. ALWAYS YES: Directed speech / Questions
        if is_direct and is_question:
            return "YES"

        # 4. CONFUSED: Heard a phonetic alias, but not in an active conversation.
        # (E.g., You say "That's an extra large coffee" to someone else in the room).
        if has_alias and not in_attention_window:
            return "CONFUSED"

        # 5. DEFAULT: Ignore background chatter
        return "NO"