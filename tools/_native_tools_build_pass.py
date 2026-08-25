"""Part B: the native-tools build, flag-gated OFF (plan
rustling-plotting-newt). config flag + llm.query_tools +
brain.query_lm_tools + the dream seam branch."""
import io
import py_compile

# ---------------- config.py: the kill-switch flag ---------------------------
p = "config.py"
s = io.open(p, encoding="utf-8-sig").read()
old = '        ("ASTRA_ACTOR_COUPLING", "1"),'
assert s.count(old) == 1
i = s.index(old)
line_end = s.index("\n", i)
s = (s[:line_end + 1]
     + '        ("ASTRA_DREAM_NATIVE_TOOLS", "0"),  # dream architect emits '
       'the command as a trained tool call; prose frame unchanged\n'
     + s[line_end + 1:])
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
py_compile.compile(p, doraise=True)
print("config: flag in")

# ---------------- llm.py: the lean tool path --------------------------------
p = "llm.py"
s = io.open(p, encoding="utf-8-sig").read()
old = ("    # ------------------------------------------------------------- helpers\n"
       "    @staticmethod\n"
       "    def _extract(response) -> Optional[str]:\n")
assert s.count(old) == 1
new_method = '''    # ------------------------------------------------------- native tools
    def query_tools(
        self,
        prompt: str,
        system: Optional[str] = None,
        tools: Optional[List[dict]] = None,
        temp: float = 0.4,
        max_tokens: Optional[int] = None,
    ):
        """One completion with native tool definitions. Returns
        (content_str, tool_calls_list). Deliberately LEAN: no cache,
        no speak-now retry, no type-fallback -- the dream cycle's own
        FAILED_PARSE/next-cycle semantics are the retry. Never raises.
        """
        _sys = system or self.cfg.system_prompt
        messages = [{"role": "system", "content": _sys},
                    {"role": "user", "content": prompt}]
        want = int(max_tokens or self.cfg.llm.max_tokens)
        try:
            import json as _json
            import token_account as _ta  # noqa: PLC0415
            # schemas are invisible to estimate_messages -- count them
            # here so cap_output sees the real prompt cost (plan A5)
            _schema_cost = _ta.estimate(_json.dumps(tools or []))
            messages, _pest = _ta.fit_messages(
                messages, reserve=max(_ta.RESERVE_MIN, min(want, 512)))
            _cap = _ta.cap_output(_pest + _schema_cost, want)
            want = max(_ta.RESERVE_MIN, _cap)
        except Exception:  # noqa: BLE001
            pass
        try:
            resp = self._client.chat.completions.create(
                model=_model_for(_prompt_type(_sys)),
                messages=messages,
                tools=tools or [],
                tool_choice="auto",
                max_tokens=want,
                temperature=temp,
            )
        except Exception as _e:  # noqa: BLE001
            log.warning(f"[LLM] tools call failed: {_e}")
            return "", []
        try:
            choice = resp.choices[0]
            message = getattr(choice, "message", None)
            content = str(getattr(message, "content", None) or "")
            calls = list(getattr(message, "tool_calls", None) or [])
            return _strip_thought_channel(content) or "", calls
        except Exception as _e:  # noqa: BLE001
            log.warning(f"[LLM] tools response unreadable: {_e}")
            return "", []

'''
s = s.replace(old, new_method + old)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
py_compile.compile(p, doraise=True)
print("llm: query_tools in")

# ---------------- brain.py: the thin wrapper --------------------------------
p = "brain.py"
s = io.open(p, encoding="utf-8-sig").read()
old = "    def query_lm(self, prompt: str, system: Optional[str] = None,"
assert s.count(old) == 1
i = s.index(old)
new_wrap = '''    def query_lm_tools(self, prompt, system=None, tools=None,
                       temp: float = 0.4, max_tokens=None):
        """Native-tools sibling of query_lm: same identity default,
        returns (content, tool_calls)."""
        return self.llm.query_tools(
            prompt, system=system or self._identity_prompt(),
            tools=tools, temp=temp, max_tokens=max_tokens)

'''
s = s[:i] + new_wrap + s[i:]
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
py_compile.compile(p, doraise=True)
print("brain: query_lm_tools in")

# ---------------- dream.py: the seam ----------------------------------------
p = "dream.py"
s = io.open(p, encoding="utf-8-sig").read()
old = '''        raw_response = self.brain.query_lm(step_prompt, system=_arch_system, temp=_arch_temp, max_tokens=8192)
'''
assert s.count(old) == 1
s = s.replace(old, '''        # ASTRA_DREAM_NATIVE_TOOLS (2026-08-25): the command arrives as
        # a trained tool call; the prose frame stays exactly as it was
        # (post-error gate, actor, goal_stack all read it). OFF -> the
        # prose path below is byte-identical.
        _native_calls = None
        if os.environ.get("ASTRA_DREAM_NATIVE_TOOLS", "0") == "1":
            try:
                import command_tools as _ct  # noqa: PLC0415
                try:
                    _tool_allowed = sorted(_all_verb_set)
                except NameError:
                    _tool_allowed = ["READ", "GREP", "DOCS", "HYPOTHESIZE",
                                     "EXPERIMENT", "RECORD", "WRITE",
                                     "PATCH", "CONTINUITY", "SELF_IMPROVE"]
                _tool_allowed = sorted(set(_tool_allowed) | {
                    "READ", "GREP", "DOCS", "DEBUG", "INSTALL", "FORGE",
                    "EXECUTE_TOOL", "SELF_IMPROVE", "CONTINUITY"})
                _tool_note = (
                    "\\n>>> COMMAND VIA TOOL CALL: keep the whole frame "
                    "(OBSERVATION..EXPECTED OUTCOME) as prose, but emit "
                    "the COMMAND itself ONLY as a tool call -- one call, "
                    "or several calls in order for a chain. Do not write "
                    "FINAL COMMAND as text.\\n")
                _content, _calls = self.brain.query_lm_tools(
                    step_prompt + _tool_note, system=_arch_system,
                    tools=_ct.schemas(_tool_allowed),
                    temp=_arch_temp, max_tokens=8192)
                raw_response = _content or ""
                _native_calls = _calls
                log.info(f"[TOOLS] architect returned "
                         f"{len(_calls)} tool call(s)")
            except Exception as _nte:  # noqa: BLE001
                log.warning(f"[TOOLS] native path failed, prose "
                            f"fallback: {_nte}")
                _native_calls = None
                raw_response = self.brain.query_lm(
                    step_prompt, system=_arch_system, temp=_arch_temp,
                    max_tokens=8192)
        else:
            raw_response = self.brain.query_lm(step_prompt, system=_arch_system, temp=_arch_temp, max_tokens=8192)
'''
)

old = '''        thought_frame = parse_thought_frame(raw_response)
        command = thought_frame.command
'''
assert s.count(old) == 1
s = s.replace(old, '''        thought_frame = parse_thought_frame(raw_response)
        command = thought_frame.command
        if _native_calls:
            try:
                import command_tools as _ct2  # noqa: PLC0415
                _tc_cmd = _ct2.calls_to_command(_native_calls)
                if _tc_cmd:
                    # prose FINAL COMMAND (if any) yields to the call
                    command = _tc_cmd
                    log.info("[TOOLS] " + _tc_cmd[:160])
            except Exception as _cce:  # noqa: BLE001
                log.warning(f"[TOOLS] reconstruction failed: {_cce}")
'''
)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
py_compile.compile(p, doraise=True)
print("dream: seam branched")
