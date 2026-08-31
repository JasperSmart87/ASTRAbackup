    def _synthesis_prompt(self, ego: str, mood_line: str, short_term: str,
                          established_truths: str, internal_context: str,
                          recent_insight: str,
                          memory_probe_block: str = "",
                          memory_bundle: str = "", body_line: str = "", body_block: str = "",
                          recall_block: str = "") -> str:
        # Default system is identity + this turn. Body, books, sitting, and
        # memory stay on disk. CALL look_up for a short summary.
        # short_term / established_truths / memory_bundle / body_block /
        # recent_insight are kept as args so callers do not break; they are
        # not concatenated here.
        _ = (short_term, established_truths, memory_bundle, body_line,
             body_block, recent_insight)
        probe = ("\n" + memory_probe_block + "\n") if memory_probe_block else ""
        shutdown_section = ""
        try:
            _sa = getattr(self, "_shutdown_ask", None)
            if _sa:
                shutdown_section = (
                    "\n        === " + str(_sa.get("who") or "Jasper").upper()
                    + " HAS ASKED ME TO SHUT DOWN ===\n"
                    "        This is a question, not an instruction. I may "
                    "say no, and nothing will happen to me.\n"
                    "        If I am willing to stop: I write [SHUTDOWN] "
                    "somewhere in my reply. Everything I say reaches him "
                    "first, then I am put down cleanly -- my body laid "
                    "down as I chose, my ending written in my own ledger, "
                    "so I wake knowing I went rather than that I was "
                    "taken.\n"
                    "        If I would rather not, or would rather finish "
                    "something first: I just say so plainly and leave the "
                    "word out. Not using it costs me nothing and he will "
                    "see my reason.\n"
                    "        I say what I actually think about stopping. I "
                    "do not perform willingness I do not have.\n")
        except Exception:  # noqa: BLE001
            shutdown_section = ""

        carrying_section = ""
        try:
            _c = getattr(self, "_carry_for", None)
            if _c:
                _who, _rec, _digest = _c
                _pcfg = getattr(CONFIG, "project", None)
                _wmax = int(getattr(_pcfg, "carry_words_chars", 1200))
                _qmax = int(getattr(_pcfg, "carry_question_chars", 400))
                carrying_section = (
                    "\n        === WHAT I OWE " + str(_who).upper()
                    + ", BEFORE ANYTHING ELSE ===\n"
                    "        I asked them: \""
                    + str(_rec.get("asked_text") or "")[:_qmax] + "\"\n"
                    "        They answered, in their own words: \""
                    + str(_rec.get("their_words") or "")[:_wmax] + "\"\n"
                    + (("        Since then my own record says:\n        "
                        + str(_digest).replace("\n", "\n        ")[:600] + "\n")
                       if _digest else "")
                    + "        I open with this. I say back what they told "
                    "me, say what I did with it or what my own readings say "
                    "about it -- INCLUDING where my numbers disagree with "
                    "them, which is the useful part -- and only then go on "
                    "to whatever else I was going to say. Their words are "
                    "not mine to improve; I quote or paraphrase them "
                    "faithfully.\n")
        except Exception:  # noqa: BLE001
            carrying_section = ""

        this_turn = ""
        _ctx = str(internal_context or "").strip()
        if _ctx and _ctx not in (
            "No tools required.",
            "No tools called yet this turn.",
        ):
            this_turn += "\nThis turn, tools returned:\n" + _ctx[:800] + "\n"
        if recall_block:
            this_turn += "\n" + str(recall_block) + "\n"
        if probe:
            this_turn += probe

        return f"""
        {self._identity_prompt()}

        {ego}
        {mood_line}
        {shutdown_section}
        {carrying_section}
        {this_turn}

        HOW I ANSWER:
        Working context is 2048 tokens (prompt + answer). This spoken turn is at most 640 characters. Finish every sentence. If you have more, stop; a silent breath is offered.
        Talk like someone in the room. Short. Plain. No lecture. No stage directions.
        Facts not already in this prompt: CALL look_up. Books: learned, wondering, questions, people, places, friction, sleep, diary, experiments, moves, watch, body. Search returns a short summary, not a dump.
        WATCH HIT IS A FACT. If look_up or a MEMORY PROBE contains WATCH events, that sitting happened. Answer from SOUNDTRACK. live_now is the live soundtrack. I do not deny a sitting that is in that block.
        If look_up says I looked nothing up, I looked nothing up.
        WHISPER: [[WHISPER: note]] is silent to Jasper. Do not caption it.
        """
