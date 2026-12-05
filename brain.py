"""
brain.py — The conscious loop: Perception → Routing → Synthesis → Response.

Structural changes from the original:

* FULLY DEPENDENCY-INJECTED. Brain receives every collaborator (llm, state, vessel,
  artificer, persona, jurist, reasoner, affect) at construction. The original built Brain
  first and then *late-bound* jurist/persona/reasoner afterwards because of a circular
  dependency. By making the LLM a standalone client (llm.py), that circle is gone — Brain
  can be handed finished objects, and there are no `self.x = None; …; brain.x = X` patches.

* WATCHER TOOL REGISTRY. The tool-routing dispatch used to be a 90-line if/elif ladder.
  It's now a small table of handlers, so adding a sense or tool is one entry, not a new
  branch buried in a loop.

* AFFECT-MODULATED SYNTHESIS. The final reply samples at a temperature derived from
  Astra's current mood, and my mood line is injected into the prompt, so a buoyant Astra
  actually *sounds* buoyant. (See affect.py.)

* THREAD-SAFE HISTORY. Conversation history mutation is guarded by a lock.

query_lm() is retained as a thin delegate to the shared client so existing callers
(dream.py) keep working unchanged.
"""

from __future__ import annotations

from silent_log import note as _astra_silent_note  # [SILENT] swallowed errors speak (ASTRA_SILENT_LOG)
import os
import json
import time
import re
import threading
from response_timing import measured, record as record_timing
import turn_cache as _turn_cache        # latency_pkg (Wren, 4 Nov 2026): ASTRA_* latency switches; all off = as before
import latency_spans as _latency_spans  # latency_pkg: ASTRA_TIMING_SPANS
_turn_cache.announce()
from typing import Dict, List, Optional, Tuple

from config import CONFIG
from log import get_logger
from memory_bundle import build_memory_bundle
import dialogue_context as _dialogue

log = get_logger("BRAIN")
# 2026-10-07 tools audit step 3 (ASTRA_NATIVE_CODE_TOOLS): the tag manual says truthfully what
# [[READ]] reaches -- coder.read_code's roots (coder.py _READ_ROOTS), not her own source.
_READ_TAG_DOC = ("[[READ: filename]] - Read a file in astra_workspace, astra_tools or astra_archives (not my own source code)."
                 if os.environ.get("ASTRA_NATIVE_CODE_TOOLS", "1") != "0" else
                 "[[READ: filename]] - Read any file in Astra's code surface (full content).")


def _strip_whisper_residue(reply: str) -> str:
    """Remove the caption she sometimes writes above a [[WHISPER:]] tag.

    Stripping the tag hides the note; it cannot hide a heading she wrote
    in plain prose to introduce it. Live 2026-08-14, Jasper's friend Liam
    -- there to judge whether the project was worth pursuing -- was shown:

        ***
        *(A private note for Jasper)*
        .It has been an intellectual pleasure ...

    Her instructions say the tag never appears in the conversation, which
    is why she captions it: she believes she is labelling a section the
    reader cannot see.

    Deliberately narrow. Only whole lines that are NOTHING but such an
    announcement go; a sentence that merely mentions Jasper stays. Then
    the horizontal rule that introduced it, if it now separates nothing,
    and a stray "." left glued to the following sentence.
    """
    if not reply:
        return reply
    _ann = re.compile(
        r"^\s*[*_>#\s]*\(?\s*(?:a\s+|one\s+)?"
        r"(?:private|personal|side|quiet)?\s*note\s+(?:for|to)\s+jasper"
        r"\s*\)?\s*[*_:.\-]*\s*$", re.IGNORECASE)
    _rule = re.compile(r"^\s*(?:\*{3,}|-{3,}|_{3,})\s*$")
    lines = reply.splitlines()
    out = []
    for ln in lines:
        if _ann.match(ln):
            # drop it, and the rule immediately above it if that is all
            # the rule was separating
            while out and not out[-1].strip():
                out.pop()
            if out and _rule.match(out[-1]):
                out.pop()
            continue
        out.append(ln)
    # a "." orphaned by the removed tag -- glued to the next sentence, or
    # left standing alone on the line the tag used to occupy
    out = [re.sub(r"^\s*\.(?=[A-Z\"'])", "", ln) for ln in out]
    out = [ln for ln in out if not re.match(r"^\s*[.,;:]\s*$", ln)]
    while out and (not out[-1].strip() or _rule.match(out[-1])):
        out.pop()
    return "\n".join(out).strip()


# B1: the thread gist, on disk so it survives a restart inside its TTL.
THREAD_GIST_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "thread_gist.json")


class Brain:
    def __init__(self, llm, state, vessel, artificer, persona, jurist, reasoner,
                 affect=None, coder=None, cfg=CONFIG) -> None:
        self.cfg = cfg
        self.llm = llm
        self.state = state
        self.vessel = vessel
        try:
            import people as _pp_hook  # noqa: PLC0415
            _pp_hook.set_vessel(vessel)
        except Exception:  # noqa: BLE001
            _astra_silent_note('brain.Brain.__init__', 113)
        self.artificer = artificer
        self.persona = persona
        self.jurist = jurist
        self.reasoner = reasoner
        self.affect = affect
        self.coder = coder      # Astra's coding cortex (see coder.py)
        self.name = "Astra"
        self.system_prompt = cfg.system_prompt

        self.conversation_history: List[Dict[str, str]] = []
        self._history_lock = threading.Lock()
        self.max_history_turns = getattr(getattr(cfg, 'web', None), 'max_history_turns', 8)
        # B1: what the dropped turns were about, and what I did last turn
        self._thread_gist = ""
        self._gist_this_sitting = False
        self._retained = []
        self._turn_n = 0
        # think() resets this per turn; a Discord visit builds a registry
        # (app._discord_visit) before there has been a turn, and look_up
        # appends to it.
        self._recall_results = []
        self._restore_gist()

        self.override_token = cfg.security.override_token

        # T4.1: load ASTRA-proposed extension organs from pending_modules.json.
        # Best-effort: a missing/broken module NEVER prevents Brain from booting.
        self.extension_organs: dict = {}
        self._load_extension_organs()

    # ---------------------------------------------------------------- LLM

    def _load_extension_organs(self) -> None:
        """T4.1: Auto-load ASTRA-proposed extension organs at boot.

        Reads tools/pending_modules.json for entries with status='approved'.
        Each approved module must expose:
            def wire(brain) -> dict   # returns {'name': str, 'organ': object}
        The returned organ is stored as self.extension_organs[name] and also
        set as an attribute (self.<name>) so dream.py / omega can reach it.

        All failures are logged and swallowed — a buggy extension organ must
        never crash the Brain. ASTRA earns the right to submit modules via
        PROPOSE_MODULE (trust level 3), Jasper approves by setting status='approved'.
        """
        try:
            import json as _ej
            import importlib.util as _ilu
            from pathlib import Path as _ep
            _root = os.path.dirname(os.path.abspath(__file__))
            _pm = _ep(_root) / "tools" / "pending_modules.json"
            if not _pm.exists():
                return
            _entries = _ej.loads(_pm.read_text(encoding="utf-8"))
            if not isinstance(_entries, list):
                return
            for entry in _entries:
                if not isinstance(entry, dict) or entry.get("status") != "approved":
                    continue
                mod_file = entry.get("module_file", "")
                if not mod_file:
                    continue
                mod_path = _ep(_root) / mod_file
                if not mod_path.exists():
                    log.warn(f"Extension organ missing: {mod_path}")
                    continue
                try:
                    spec = _ilu.spec_from_file_location(mod_path.stem, str(mod_path))
                    mod = _ilu.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    if not hasattr(mod, "wire"):
                        log.warn(f"Extension organ {mod_path.name} missing wire() function — skipped.")
                        continue
                    result = mod.wire(self)
                    name = (result or {}).get("name", mod_path.stem)
                    organ = (result or {}).get("organ")
                    self.extension_organs[name] = organ
                    setattr(self, name, organ)
                    log.info(f"Extension organ loaded: {name} from {mod_path.name}")
                except Exception as _e:
                    log.warn(f"Extension organ {mod_file} failed to load: {_e}")
        except Exception as _e:
            log.debug(f"_load_extension_organs skipped: {_e}")

    def _identity_prompt(self) -> str:
        """The genesis prompt with my self-charter over it (charter.py).
        Read live on every use so a revision I make during a dream
        reaches my next thought without a restart."""
        try:
            from charter import identity_prompt  # noqa: PLC0415
            identity = identity_prompt(self.cfg)
        except Exception:  # noqa: BLE001
            identity = self.system_prompt
        from learning_status import EVIDENCE_SCOPE  # noqa: PLC0415
        return identity + '\n\n' + EVIDENCE_SCOPE

    def query_lm_tools(self, prompt, system=None, tools=None,
                       temp: float = 0.4, max_tokens=None):
        """Native-tools sibling of query_lm: same identity default,
        returns (content, tool_calls)."""
        return self.llm.query_tools(
            prompt, system=system or self._identity_prompt(),
            tools=tools, temp=temp, max_tokens=max_tokens)

    def query_lm(self, prompt: str, system: Optional[str] = None, temp: float = 0.7,
                 history: Optional[List[Dict[str, str]]] = None,
                 max_tokens: Optional[int] = None) -> str:
        """Thin delegate to the shared client. Kept so dream.py et al. need no changes.
        max_tokens defaults to None -> the client falls back to config (4096); callers
        that emit long output (e.g. the Architect's experiment scripts) pass a larger budget."""
        try:   # ASTRA_INSPIRE_TEMP (Wren, 22 Oct 2026, stage A): the paint-wish ask samples warmer (app._ask_her passes 0.6)
            _pt = __import__('paint_intent').wish_temp(prompt)
            if _pt is not None:
                temp = _pt
        except Exception:  # noqa: BLE001
            pass
        return self.llm.query(prompt, system=system or self._identity_prompt(), temp=temp,
                              history=history, max_tokens=max_tokens)

    # ------------------------------------------------------------- history
    @staticmethod
    def _history_speakers_on() -> bool:
        """ASTRA_HISTORY_SPEAKERS: every turn in my working context says who
        said it, and a speaker nobody could place is said to be unplaced."""
        return os.environ.get("ASTRA_HISTORY_SPEAKERS", "0") == "1"

    def _record_turn(self, user_text: str, reply: str) -> list:
        # Who said it travels with the turn, so "what did Liam just say?"
        # has an answer once Liam is two turns back. The raw text is kept
        # beside it for rewind_to, which matches what was typed.
        entry = {"role": "user", "content": user_text,
                 "speaker": str(getattr(self, "_speaker", "") or "")}
        if self._history_speakers_on() or _dialogue.is_discord():
            _who = str(getattr(self, "_speaker", "") or "")
            _how = str(getattr(self, "_speaker_how", "") or "")
            _label = _who or ("Someone" if _how else "")
            if _label:
                _verb = " asked: " if (_who and self._speaker_is_system()) else " said: "
                entry = {"role": "user", "content": _label + _verb + user_text,
                         "raw": user_text, "speaker": _who}
        entry.update(_dialogue.metadata())
        assistant = {'role':'assistant', 'content':reply, **_dialogue.metadata()}
        import turn_journal
        voice_id = turn_journal.captured_voice_id()
        if voice_id:
            # The composed draft has not played. Resolve this exact row only
            # after a completed PCM receipt; never put the full draft in history.
            assistant.update(content='', voice_journal_id=voice_id)
        dropped = []
        with self._history_lock:
            history = self._room_history()
            previous_user = next((str(item.get('raw') or item.get('content') or '')
                                  for item in reversed(history)
                                  if item.get('role') == 'user'), '')
            history.append(entry)
            history.append(assistant)
            max_messages = self.max_history_turns * 2
            if len(history) > max_messages:
                dropped = list(history[:-max_messages])
                del history[:-max_messages]
        # ASTRA_TIMELINE_MOMENTS (default 1; 0 = none): a turn with substance
        # becomes a moment (written off-thread; greetings stay in the journal).
        # ASTRA_HER_CHOICE_CHECKS (Wren, 22 Oct 2026): a Wren health check never becomes a moment or a lesson.
        if not self._speaker_is_system() and not __import__('her_choice').is_check(user_text):
            try:
                import timeline as _tl_t
                if _tl_t.on(_tl_t.SW_MOMENTS):
                    _tl_aff = (self.affect.snapshot()
                               if getattr(self, "affect", None) is not None else None)
                    import people_graph as _pg_e
                    if _pg_e.edges_on():
                        # ASTRA_TIMELINE_EDGES: who it was said to, who was there, who it named, the
                        # room; a voice turn keeps what I actually said once playback is confirmed.
                        _spk_e = str(getattr(self, "_speaker", "") or "")
                        _chan_e = ("discord" if _dialogue.is_discord() else ("voice" if voice_id else "chat"))
                        _refs_e = _pg_e.edges(_spk_e, user_text,
                                              row=getattr(self, "_discord_turn_row", None),
                                              present=_pg_e.present_now(self))
                        if voice_id:
                            _pg_e.note_voice_turn(_tl_t.note_chat, _spk_e, user_text, voice_id,
                                                  refs=_refs_e, channel=_chan_e, affect=_tl_aff,
                                                  at=time.time(), context=_dialogue.current())
                        else:
                            _tl_t.note_chat(_spk_e, user_text, reply, channel=_chan_e,
                                            affect=_tl_aff, refs=_refs_e)
                    else:
                        _tl_t.note_chat(str(getattr(self, "_speaker", "") or ""), user_text,
                                        ("(spoken reply)" if voice_id else reply),
                                        channel=("discord" if _dialogue.is_discord()
                                                 else ("voice" if voice_id else "chat")),
                                        affect=_tl_aff)
            except Exception as _tle:  # noqa: BLE001
                log.warning(f"[TIMELINE] chat moment not written: {type(_tle).__name__}: {_tle}")
        if not self._speaker_is_system() and not _dialogue.is_discord():
            try:
                import watch_memory
                watch_memory.remember_discussion(self.vessel, user_text, reply,
                                                 speaker=getattr(self, '_speaker', None),
                                                 previous=previous_user)
            except Exception as error:  # noqa: BLE001
                log.warning(f'[WATCHMEM] discussion memory skipped: {error}')
        # ASTRA_SPECTRUM (Wren, 17 Nov 2026): unit 2 - moods and values from social and private; handed to a worker thread, nothing is waited on or injected.
        try:
            import spectrum as _spectrum  # noqa: PLC0415
            _ctx = {}
            try:
                _ctx = _dialogue.current() or {}
            except Exception:
                _ctx = {}
            _is_discord = str((_ctx or {}).get("kind") or "") == "discord"
            _private = bool((_ctx or {}).get("private"))
            _aud = list((_ctx or {}).get("audience_ids") or [])
            _group = bool(_is_discord and ((not _private) or len(_aud) > 1))
            _spk = str(getattr(self, "_speaker", "") or "")
            _how = str(getattr(self, "_speaker_how", "") or "")
            if not self._speaker_is_system():
                try:
                    _conv = _dialogue.scope_key()
                except Exception:
                    _conv = "local"
                if not _conv:
                    _conv = "local"
                # ASTRA_SPECTRUM_SKIP_TESTS (default on): skip only obvious
                # tests, planning labels, and health checks — not agents.
                if not _spectrum.should_skip_test_traffic(user_text, speaker=_spk, how=_how):
                    _spectrum.note_turn(
                        user_text, sender="user", speaker=_spk, how=_how,
                        conversation=_conv,
                        is_discord=_is_discord, is_dm=(_private and not _group),
                        is_group=_group,
                    )
                    _spectrum.note_turn(
                        reply, sender="astra", speaker=_spk, how=_how,
                        conversation=_conv,
                        is_discord=_is_discord, is_dm=(_private and not _group),
                        is_group=_group,
                    )
        except Exception:
            pass
        return dropped

    def _room_history(self):
        """Called under _history_lock; bounded per room without mixing audiences."""
        key = _dialogue.scope_key()
        if key == 'local':
            return self.conversation_history
        from collections import OrderedDict
        rooms = getattr(self, '_dialogue_rooms', None)
        if rooms is None:
            rooms = self._dialogue_rooms = OrderedDict()
        history = rooms.setdefault(key, [])
        rooms.move_to_end(key)
        while len(rooms) > 64:
            rooms.popitem(last=False)
        return history

    def rewind_to(self, text: str) -> int:
        """He mistyped and has corrected it. Carry on from the correction.

        Drops the mistyped turn AND everything after it from my WORKING
        CONTEXT, because everything after it was answering the wrong
        question. Returns how many messages were dropped.

        My record is untouched. conversations.jsonl still holds what he typed
        and what I said back, because both happened -- this is the difference
        between correcting yourself out loud and pretending you never spoke.
        """
        want = " ".join(str(text or "").split()).lower()
        if not want:
            return 0
        with self._history_lock:
            history = self._room_history()
            cut = None
            for i, m in enumerate(history):
                if m.get("role") != "user":
                    continue
                if " ".join(str(m.get("raw", m.get("content")) or "").split()).lower() == want:
                    cut = i
            if cut is None:
                return 0
            dropped = len(history) - cut
            del history[cut:]
        log.info(f"[REWIND] he corrected himself -- {dropped} message(s) left "
                 f"my working context. My record keeps all of them.")
        return dropped

    @staticmethod
    def _group_history_names_on() -> bool:
        """ASTRA_GROUP_HISTORY_NAMES (group presence, 2026-10-17; default 0 = the old snapshot exactly)."""
        return os.environ.get("ASTRA_GROUP_HISTORY_NAMES", "0").strip().lower() in ("1", "on", "yes", "true")

    @staticmethod
    @staticmethod
    def _is_part_of_me(who: str) -> bool:
        try:
            import people as _ppl  # noqa: PLC0415  read-only
            return bool(_ppl.is_system(who))
        except Exception:  # noqa: BLE001
            return False

    @classmethod
    def _history_people(cls, history) -> int:
        """How many different people (not parts of me) have a user turn in this room's history."""
        names = set()
        for message in history:
            if message.get('role') != 'user':
                continue
            who = str(message.get('speaker') or '').strip()
            if who and who not in names and not cls._is_part_of_me(who):
                names.add(who)
        return len(names)

    def _history_snapshot(self) -> List[Dict[str, str]]:
        # Only role and content reach the model; raw and speaker are mine.
        # ASTRA_GROUP_HISTORY_NAMES: once two or more people have spoken in this room, every user
        # turn the model sees says who said it ("Chrissy said: ..."), so two people's back-to-back
        # turns that the role-alternation step merges into one stay two named lines. The stored
        # history is not changed (rewind_to still matches the raw words); turns that already carry
        # a label (Discord, ASTRA_HISTORY_SPEAKERS) are left as they are.
        with self._history_lock:
            history = self._room_history()
            label = self._group_history_names_on() and self._history_people(history) >= 2
            snapshot = []
            for message in history:
                content = str(message.get('content') or '')
                if message.get('voice_journal_id'):
                    import turn_journal
                    content = turn_journal.delivered_voice_text(message['voice_journal_id']) or ''
                    if not content:
                        continue
                if label and message.get('role') == 'user' and not message.get('raw'):
                    who = str(message.get('speaker') or '').strip()
                    if (who and not content.startswith((who + ' said: ', who + ' asked: '))
                            and not self._is_part_of_me(who)):
                        content = who + ' said: ' + content
                snapshot.append({'role':str(message.get('role') or ''), 'content':content})
            return snapshot

    # --------------------------------------------------------- who is here
    @staticmethod
    def _person_folder_line(who: str) -> str:
        """ASTRA_PEOPLE_FOLDERS (Wren, 21 Oct 2026): a capped block from THIS person's folder
        (C:\\Astra\\people\\<id>), never the whole book. '' when the switch is 0 or nothing is filed."""
        if os.environ.get("ASTRA_PEOPLE_FOLDERS", "0").strip().lower() not in ("1", "on", "yes", "true"):
            return ""
        try:
            import people_folders as _pf  # noqa: PLC0415
            b = _pf.person_block(who)
            return ("\n" + b) if b else ""
        except Exception as _pe:  # noqa: BLE001
            log.debug(f"[SPEAKER] person folder skipped: {_pe}")
            return ""

    def _web_reaction_line(self) -> str:
        """ASTRA_WEB_REACTIONS (Wren, 21 Oct 2026): 'Jasper reacted <emoji> to my message "..."', once each, on my
        next turn that is not Discord and not a part of me asking. It rides along; it never starts a turn. The same
        reactions are filed into his people folder first (people_folders, same rules as Discord). '' when off."""
        if os.environ.get("ASTRA_WEB_REACTIONS", "0").strip().lower() not in ("1", "on", "yes", "true"):
            return ""
        if _dialogue.is_discord():
            return ""
        if str(getattr(self, "_speaker", "") or "") and self._speaker_is_system():
            return ""
        if os.environ.get("ASTRA_PEOPLE_FOLDERS", "0").strip().lower() in ("1", "on", "yes", "true"):
            try:
                import people_folders as _pf  # noqa: PLC0415
                _pf.ingest_reactions()
            except Exception as _pe:  # noqa: BLE001
                log.debug(f"[WEB_REACT] not filed in a people folder yet: {_pe}")
        import web_reactions as _wr  # noqa: PLC0415
        return _wr.fresh_line()

    def _web_image_line(self) -> str:
        """ASTRA_WEB_IMAGE_BUTTON (Wren, 21 Oct 2026): 'Jasper asked for an image, "...", and it was made: <path>',
        once each, on my next turn that is not Discord and not a part of me asking. A fact; '' when off."""
        if os.environ.get("ASTRA_WEB_IMAGE_BUTTON", "0").strip().lower() not in ("1", "on", "yes", "true"):
            return ""
        if _dialogue.is_discord():
            return ""
        if str(getattr(self, "_speaker", "") or "") and self._speaker_is_system():
            return ""
        import wren_image_button as _wib  # noqa: PLC0415
        return _wib.fresh_line()

    @staticmethod
    def _web_facts_newpath_on() -> bool:
        """ASTRA_WEB_FACTS_NEWPATH (Wren, 21 Oct 2026; default 1 here, 0 = the old behaviour): my browser-chat
        facts (his reactions, the images he asked for) also reach my ordinary conversation path, which returns
        before the older section that carried them, and his reactions are filed into his people folder there."""
        return os.environ.get("ASTRA_WEB_FACTS_NEWPATH", "1").strip().lower() in ("1", "on", "yes", "true")

    def _web_facts_now(self) -> str:
        """The same two lines the older section adds (and the same people-folder filing), consumed once each:
        web_reactions keeps told.json and wren_image_button its pending list, so a later call returns ''."""
        parts = []
        try:
            _wl = self._web_reaction_line()      # also runs people_folders.ingest_reactions, as there
            if _wl:
                parts.append(_wl)
        except Exception as _wle:  # noqa: BLE001
            log.debug(f"[WEB_FACTS] reaction line skipped: {_wle}")
        try:
            _wil = self._web_image_line()
            if _wil:
                parts.append(_wil)
        except Exception as _wie:  # noqa: BLE001
            log.debug(f"[WEB_FACTS] image line skipped: {_wie}")
        return "\n".join(parts)

    @staticmethod
    def _speaker_you_line(who: str) -> str:
        """ASTRA_SPEAKER_YOU (default on, 2026-10-12): the person talking to me is 'you', not a third person.
        Live 2026-10-08 14:01 I said "Jasper's point ..." to Jasper; this synthesis path never carried the
        memory_agent sentence. '' when the switch is 0."""
        if os.environ.get("ASTRA_SPEAKER_YOU", "1") != "1":
            return ""
        return ("\nI am talking to " + who + " now: I say 'you' and 'your' to them, and never talk about "
                + who + " by name as if they were someone else (not '" + who + "'s point', but 'your point').")

    def _speaker_line(self) -> str:
        """The line that says who is talking to me. Empty when nobody is.

        The name comes from sight, voice, or their saying so. When none of
        those could place them, the honest line is that, not silence: a
        stranger I am not told is a stranger is the same to me as Jasper.
        A call with no speaker and no account of one (a system asking) gets
        no line at all.
        """
        _who = str(getattr(self, "_speaker", "") or "")
        _how = str(getattr(self, "_speaker_how", "") or "")
        if _dialogue.is_discord():
            line = 'Talking to me: ' + (_who or 'an unidentified Discord account') + ' (' + _how + ')'
            if _who:
                line += self._speaker_you_line(_who)
                line += self._person_folder_line(_who)   # ASTRA_PEOPLE_FOLDERS (room-scoped)
            # ASTRA_DISCORD_VOICE_FACT: who is in my voice room (set by app.py for this Discord turn only)
            _vf = str(getattr(self, "_discord_voice_fact", "") or "")
            if _vf:
                line += "\n" + _vf
            return line
        if _who and self._speaker_is_system():
            # The easel, the game table: registered parts of me that ask
            # me things. Not a person; no humour line, no digest.
            return "Asked by: " + _who + " (a part of me, not a person)"
        if _who:
            line = "Talking to me: " + _who + (" (" + _how + ")" if _how else "")
            line += self._speaker_you_line(_who)
            try:
                # one capped line about THEIR humour, query-time only,
                # never her own taste (plan: humour sense)
                import humour as _hum  # noqa: PLC0415
                _hl = _hum.person_line(_who)
                if _hl:
                    line += "\n" + _hl
            except Exception as _he:  # noqa: BLE001
                log.debug(f"[SPEAKER] humour line skipped: {_he}")
            if os.environ.get("ASTRA_SPEAKER_DIGEST", "1") == "1":
                # one capped line about THEM: known since, last spoke, what
                # we last talked about. The biography is for when I look.
                try:
                    import people as _ppl  # noqa: PLC0415
                    from config import CONFIG as _CFG_D  # noqa: PLC0415
                    _cap = int(getattr(getattr(_CFG_D, "web", None),
                                       "speaker_digest_chars", 240))
                    _dl = _ppl.digest_line(_who, cap=_cap)
                    if _dl:
                        line += "\n" + _dl
                except Exception as _de:  # noqa: BLE001
                    log.debug(f"[SPEAKER] digest line skipped: {_de}")
            line += self._person_folder_line(_who)   # ASTRA_PEOPLE_FOLDERS
            try:
                import activities
                shared = activities.context(_who)
                if shared:
                    line += "\n" + shared
            except Exception as error:
                log.debug(f"[ACTIVITY] shared context unavailable: {error}")
            return line
        if _how and self._history_speakers_on():
            return "Talking to me: someone I could not place (" + _how + ")"
        return ""

    # ------------------------------------------------ the thread (B1)
    @staticmethod
    def _thread_gist_on() -> bool:
        return os.environ.get("ASTRA_THREAD_GIST", "0") == "1"

    @staticmethod
    def _retain_calls_on() -> bool:
        return os.environ.get("ASTRA_RETAIN_CALLS", "0") == "1"

    @staticmethod
    def _web_int(key: str, default):
        try:
            from config import CONFIG as _CFG_W  # noqa: PLC0415
            return type(default)(getattr(getattr(_CFG_W, "web", None), key, default))
        except Exception:  # noqa: BLE001
            return default

    def _restore_gist(self) -> None:
        """At boot: the last gist, if it is younger than gist_ttl_s."""
        if not self._thread_gist_on():
            return
        try:
            with open(THREAD_GIST_PATH, encoding="utf-8") as fh:
                d = json.load(fh)
            age = time.time() - float(d.get("at") or 0.0)
            if 0 <= age <= float(self._web_int("gist_ttl_s", 3600.0)):
                self._thread_gist = str(d.get("gist") or "")[: self._web_int("gist_chars", 300)]
                if self._thread_gist:
                    log.info(f"[GIST] restored, {int(age // 60)} min old: "
                             f"{self._thread_gist[:80]}")
        except FileNotFoundError:
            pass
        except Exception as _ge:  # noqa: BLE001
            log.debug(f"[GIST] not restored: {_ge}")

    def _compact_history(self, dropped) -> str:
        """The dropped turns folded into two sentences, kept. One small
        completion, off the reply path. Returns the gist, or ''."""
        if not self._thread_gist_on() or not dropped:
            return ""
        turns = []
        speakers = []
        for m in dropped:
            role = str(m.get("role") or "")
            content = " ".join(str(m.get("content") or "").split())[:400]
            if not content:
                continue
            if role == "assistant":
                turns.append("I said: " + content)
            else:
                turns.append(content if m.get("speaker") is not None else "They said: " + content)
                if m.get("speaker"):
                    speakers.append(str(m.get("speaker")))
        if not turns:
            return ""
        cap = self._web_int("gist_chars", 300)
        prompt = (("So far: " + self._thread_gist + "\n\n") if self._thread_gist else "") \
            + "\n".join(turns) \
            + __import__("chat_fresh").gist_ask()   # chat_fresh_pkg ASTRA_GIST_PLAIN (off: the same words as before)
        try:
            out = self.llm.query(prompt, system="I am Astra. I answer in two short sentences.",
                                 temp=0.3, history=None, max_tokens=96,
                                 allow_type_fallback=False) or ""
        except Exception as _qe:  # noqa: BLE001
            log.warning(f"[GIST] compaction failed: {_qe}")
            return ""
        try:
            import llm as _llm_mod  # noqa: PLC0415
            if _llm_mod.is_stand_in(out):
                return ""
        except Exception:  # noqa: BLE001
            _astra_silent_note('brain.Brain._compact_history', 481)
        gist = " ".join(str(out).split())[:cap].strip()
        if not gist:
            return ""
        self._thread_gist = gist
        self._gist_this_sitting = True
        try:
            row = {"at": round(time.time(), 3), "speakers": sorted(set(speakers)),
                   "gist": gist, "turns": len(turns)}
            tmp = THREAD_GIST_PATH + ".{}.tmp".format(os.getpid())
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(row, fh, indent=1, ensure_ascii=False)
            os.replace(tmp, THREAD_GIST_PATH)
        except Exception as _we:  # noqa: BLE001
            log.warning(f"[GIST] not written: {_we}")
        try:
            import people as _ppg  # noqa: PLC0415
            for _s in sorted(set(speakers)) or [str(getattr(self, "_speaker", "") or "")]:
                if _s and not _ppg.is_system(_s):
                    _ppg.set_conversation_gist(_s, gist)
        except Exception as _pe:  # noqa: BLE001
            log.debug(f"[GIST] people gist not set: {_pe}")
        log.info(f"[GIST] {len(turns)} turn(s) folded: {gist[:100]}")
        return gist

    # ------------------------------------------------ reflection (B2)
    @staticmethod
    def _turn_reflection_on() -> bool:
        return os.environ.get("ASTRA_TURN_REFLECTION", "0") == "1"

    def _reflect_due(self) -> bool:
        """Every reflect_every_turns turns, on the turn itself."""
        if not self._turn_reflection_on():
            return False
        every = max(1, int(self._web_int("reflect_every_turns", 6)))
        n = int(getattr(self, "_turn_n", 0) or 0)
        return n > 0 and n % every == 0

    def _reflect_on_turns(self) -> str:
        """Ask myself what, if anything, is worth keeping from the last few
        turns. NONE keeps nothing. One line `about: fact` is kept where it
        belongs (a known person -> my people book, else my noted book),
        source "reflection". Returns what was kept, or ''.

        Neuro-sama's model decides what she remembers. This is the asking.
        """
        if not self._turn_reflection_on():
            return ""
        every = max(1, int(self._web_int("reflect_every_turns", 6)))
        recent = self._history_snapshot()[-(2 * every):]
        lines = []
        for m in recent:
            c = " ".join(str(m.get("content") or "").split())[:400]
            if not c:
                continue
            lines.append(("I said: " + c) if m.get("role") == "assistant" else c)
        if not lines:
            return ""
        prompt = ("\n".join(lines)
                  + "\n\nIs there one thing here worth keeping about a person or a "
                    "topic, for later? Answer NONE, or exactly one line in the "
                    "form `about: fact` (about is a name or a topic in a word or "
                    "two; fact is one sentence).")
        prompt += __import__('self_view').reflect_prompt_addition()   # ASTRA_CURRENT_THOUGHT: optional line; off = ''
        try:
            out = self.llm.query(prompt, system="I am Astra. I answer with NONE, or one line." + __import__('self_view').reflect_system_addition(),
                                 temp=0.3, history=None, max_tokens=120,
                                 allow_type_fallback=False) or ""
        except Exception as _qe:  # noqa: BLE001
            log.warning(f"[REFLECT] asking failed: {_qe}")
            return ""
        try:
            import llm as _llm_r  # noqa: PLC0415
            if _llm_r.is_stand_in(out):
                return ""
        except Exception:  # noqa: BLE001
            _astra_silent_note('brain.Brain._reflect_on_turns', 557)
        out = __import__('self_view').take_thought_from_reflection(out)   # ASTRA_CURRENT_THOUGHT: my thought line kept; off = unchanged
        first = next((ln.strip().strip("`*_") for ln in str(out).splitlines()
                      if ln.strip()), "")
        if not first or first.upper().startswith("NONE"):
            log.info("[REFLECT] NONE")
            return ""
        about, sep, fact = first.partition(":")
        about, fact = about.strip().strip("`*_\"'"), fact.strip().strip("`*_\"'")
        if not sep or not about or not fact or len(about) > 60:
            log.info(f"[REFLECT] not a keeping: {first[:80]!r}")
            return ""
        if about.lower() in ("about", "topic", "name", "person", "subject", "fact"):
            # Live 2026-09-04 19:41 she wrote "about: salt vs. soup seasoning"
            # and it was filed under the subject "about". A template word
            # is not a subject.
            log.info(f"[REFLECT] not a keeping (the label is the template's word): {first[:80]!r}")
            return ""
        try:
            import noted as _nt_r  # noqa: PLC0415
            said = _nt_r.keep(about, fact,
                              speaker=str(getattr(self, "_speaker", "") or ""),
                              source="reflection")
        except Exception as _ke:  # noqa: BLE001
            log.warning(f"[REFLECT] not kept: {_ke}")
            return ""
        log.info(f"[REFLECT] kept: {said[:120]}")
        return said

    def _gist_line(self) -> str:
        """One line, only after a compaction this sitting."""
        if not _dialogue.is_discord() and self._thread_gist_on() and self._gist_this_sitting and self._thread_gist:
            return "We have been talking about: " + self._thread_gist
        return ""

    # ---------------------------------------------- rolling summary on the newer path (Wren, 22 Oct 2026)
    @staticmethod
    def _rolling_summary_on() -> bool:
        """ASTRA_ROLLING_SUMMARY (default 1; 0 = exactly as before; needs ASTRA_THREAD_GIST, which config sets to 1):
        on my ordinary conversation path (memory_agent),
        turns that leave the verbatim window are folded into the thread gist by _compact_history, off the reply path,
        and the gist rides into the next turns. Before this, that path threw away what _record_turn dropped, and
        _compact_history only ran on the older section, which web chat no longer reaches."""
        return os.environ.get("ASTRA_ROLLING_SUMMARY", "1").strip().lower() in ("1", "on", "yes", "true")

    def _roll_summary(self, dropped) -> None:
        """Fold this room's turns older than the verbatim window (verbatim_turns, default 4 = what recent_dialogue
        shows word for word), each once, plus anything _record_turn trimmed that was never folded. Off-thread."""
        try:
            if (not self._rolling_summary_on() or not self._thread_gist_on() or _dialogue.is_discord()
                    or self._speaker_is_system()):
                return
            keep = max(1, int(self._web_int("verbatim_turns", 4))) * 2
            fold = []
            with self._history_lock:
                history = self._room_history()
                for m in list(dropped or []) + list(history[:-keep] if len(history) > keep else []):
                    if isinstance(m, dict) and not m.get("_gisted"):
                        m["_gisted"] = True
                        fold.append(dict(m))
        except Exception as _re:  # noqa: BLE001
            log.debug(f"[GIST] rolling summary skipped: {_re}")
            return
        if not fold:
            return
        log.info(f"[GIST] rolling summary: folding {len(fold)} message(s) older than the last {keep // 2} turns")
        threading.Thread(target=self._compact_history, args=(fold,), daemon=True).start()

    def _flow_score(self, user_text, reply) -> None:
        """ASTRA_CONV_FLOW_SCORE (default 1): one log-only [FLOW] line for a web or voice reply. Changes nothing."""
        try:
            if _dialogue.is_discord() or self._speaker_is_system():
                return
            import conversation_flow as _cf  # noqa: PLC0415
            if not _cf.flow_score_on():
                return
            import turn_journal as _tj_f  # noqa: PLC0415
            voice = bool(_tj_f.captured_voice_id()) or _voice_turn_active()
            previous = [m.get("content") or "" for m in self._history_snapshot() if m.get("role") == "assistant"][-6:]
            _cf.log_score(user_text, reply or "", previous, channel=("voice" if voice else "chat"),
                          speaker=str(getattr(self, "_speaker", "") or ""))
        except Exception as _fe:  # noqa: BLE001
            log.debug(f"[FLOW] scorecard skipped: {_fe}")

    def _note_retained(self, lines) -> None:
        """What my retained calls returned this turn, kept for the next
        retain_turns turns."""
        if _dialogue.is_discord() or not self._retain_calls_on():
            return
        for ln in list(lines or []):
            if ln:
                self._retained.append({"turn": int(self._turn_n), "line": str(ln)[:200]})
        keep = self._web_int("retain_turns", 2)
        self._retained = [e for e in self._retained
                          if int(self._turn_n) - int(e["turn"]) <= keep][-6:]

    def _retained_lines(self) -> str:
        if _dialogue.is_discord() or not self._retain_calls_on() or not self._retained:
            return ""
        keep = self._web_int("retain_turns", 2)
        out = []
        for e in self._retained:
            age = int(self._turn_n) - int(e["turn"])
            if 1 <= age <= keep:
                out.append(("Last turn I did: " if age == 1 else "Before that I did: ")
                           + str(e["line"]))
        return "\n".join(out[-2:])

    def _speaker_is_system(self) -> bool:
        """Is the one speaking a registered part of me (kind "system")?"""
        _who = str(getattr(self, "_speaker", "") or "")
        if not _who:
            return False
        try:
            import people as _pps  # noqa: PLC0415
            return bool(_pps.is_system(_who))
        except Exception as _se:  # noqa: BLE001
            log.debug(f"[SPEAKER] kind unknown for {_who!r}: {_se}")
            return False

    def _growth_row(self, user_text: str, reply: str) -> str:
        """Preserve attribution in memory independently of display preferences."""
        who = " ".join(str(getattr(self, "_speaker", "") or "").split()) or "Someone"
        verb = "asked" if self._speaker_is_system() else "said"
        return f"{who} {verb}: {user_text} | I replied: {reply}"

    def _interlocutor_id(self) -> str:
        """Identify whose trust moves independently of speaker-label display."""
        who = " ".join(str(getattr(self, "_speaker", "") or "").split()).lower()
        return who or "someone"

    # ---------------------------------------------------------------- think
    @measured('brain.turn')
    def think(self, user_text: str, speaker: str = "",
              how_known: str = "", speak_early: bool = True, cancelled=None,
              dialogue_context=None) -> Tuple[str, str]:
        # Input adapters supply typed IDs. Prose and display names cannot
        # change this boundary, and exceptions cannot leave it on another turn.
        import chat_priority as _cp  # noqa: PLC0415 -- ASTRA_DREAM_YIELD: background model calls yield to this turn
        _lat_m, _lat_tok = _latency_spans.join()   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)
        try:
            with _dialogue.use(dialogue_context), _cp.human_turn(), _turn_cache.turn('chat'):   # latency_pkg: no-op when its switches are off
                self._dialogue_context = _dialogue.current()
                return self._think(user_text, speaker, how_known, speak_early, cancelled)
        finally:
            _latency_spans.end(_lat_tok)

    def _think(self, user_text: str, speaker: str = "",
               how_known: str = "", speak_early: bool = True, cancelled=None) -> Tuple[str, str]:
        # Every lookup this turn, so the provenance block is built from what
        # actually ran and not from what was asked for. Reset per turn: a
        # receipt from an earlier reply must never validate a later one.
        self._recall_results = []
        self._did_calls = []
        _lat = _latency_spans.current()   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)
        self._turn_n = int(getattr(self, "_turn_n", 0) or 0) + 1
        # WHO IS TALKING TO ME. app.py has always resolved this -- by sight,
        # by voice, or because they said so -- written it into my record, and
        # then called think() with the text alone. So on 2026-08-20 Jasper
        # asked me his name three times while my camera was looking at him and
        # my people book held him at seventy-five sightings, and the half of me
        # that answers had genuinely never been told.
        self._breath_intent = None
        self._breath_spend = None
        self._speaker = str(speaker or "")
        self._speaker_how = str(how_known or "")
        self._registry = None
        self._early_spoken = ""
        self._chat_tool_names = list(getattr(self, "_chat_tool_names", None) or [])
        self._stream_speech = False
        self._conversation_cancelled = cancelled
        self._speech_completion = None
        self._last_body_command = None
        # App delivery runs after think() returns. Never let a later route
        # attach its chat payload to an older journal turn.
        self._active_turn_journal_id = None
        try:
            import token_account as _ta_turn  # noqa: PLC0415
            _ta_turn.turn_start()
            _ta_turn.mark("in")
        except Exception:  # noqa: BLE001
            _astra_silent_note('brain.Brain._think', 682)
        _rx_model = os.environ.get("ASTRA_REFLEX_MODEL", "").strip()
        if _rx_model and speak_early:
            try:
                from speech_early import is_interjection as _isj  # noqa: PLC0415
                if _isj(user_text):
                    threading.Thread(target=self._reflex_ack,
                                     args=(_rx_model, user_text),
                                     daemon=True).start()
            except Exception as _rxe:  # noqa: BLE001
                log.debug(f"[REFLEX] skipped: {_rxe}")
        # First-line LLM kick stole the GPU and truncated on reasoning.
        # The streamed synthesis call already emits the first clause.
        if False and speak_early:
            self._kick_first_line(user_text)
        override = None if _dialogue.is_discord() else self._maybe_handle_override(user_text)
        if override is not None:
            return override

        # The model chooses memory actions and sees their actual receipts.
        import memory_agent
        import daily_tools
        import turn_journal
        turn_id = turn_journal.record(self._speaker, user_text, 'In progress.', [], completed=False)
        self._active_turn_journal_id = turn_id
        self._stream_speech = bool(speak_early)
        import persona_context_capture as _persona_capture
        _capture_token = _persona_capture.begin(turn_id)
        _pg_token = None
        try:
            import people_graph as _pg_r
            if _pg_r.recall_on():
                # ASTRA_PEOPLE_GRAPH_RECALL: who is here and where we left off, read-only, capped
                _pg_block = _pg_r.block(str(self._speaker or ""), user_text,
                                        present=_pg_r.present_now(self),
                                        row=getattr(self, "_discord_turn_row", None))
                if _pg_block:
                    _pg_token = _pg_r._CTX.set(_pg_block)
                    log.info(f"[PEOPLE_GRAPH] people-here block: {len(_pg_block)} chars, "
                             f"{_pg_block.count(chr(10))} people")
        except Exception as _pge:  # noqa: BLE001
            log.warning(f"[PEOPLE_GRAPH] block skipped: {type(_pge).__name__}: {_pge}")
        # Native conversation returns before the legacy synthesis mood header.
        # Supply the same real affect state to the path that normally answers.
        affect_snapshot = None
        if not _dialogue.is_discord():
            affect_snapshot = {'source': 'server_affect', 'status': 'unavailable',
                               'at': time.time(), 'values': {}}
            try:
                if self.affect is not None:
                    values = self.affect.snapshot()
                    affect_snapshot = {'source': 'server_affect', 'status': 'reported',
                                       'at': time.time(), 'values': values}
            except Exception as error:  # noqa: BLE001
                log.debug(f'[AFFECT] Conversation snapshot unavailable: {type(error).__name__}')
        # ASTRA_WEB_FACTS_NEWPATH (Wren, 21 Oct 2026): my browser-chat facts for this turn, taken once. If this
        # path does not answer (memory_reply None), the older section below gets the same text from the carry.
        _web_facts = ""
        if self._web_facts_newpath_on():
            try:
                _web_facts = self._web_facts_now()
            except Exception as _wfe:  # noqa: BLE001
                log.debug(f"[WEB_FACTS] skipped: {_wfe}")
            if _web_facts:
                log.info(f"[WEB_FACTS] {_web_facts.count(chr(10)) + 1} browser-chat fact line(s) in this turn: "
                         f"{_web_facts[:160]}")
        self._web_facts_carry = _web_facts
        _gist_token = None
        if self._rolling_summary_on() and self._thread_gist_on() and not _dialogue.is_discord():
            try:   # ASTRA_ROLLING_SUMMARY: what this sitting's older turns were about, for this turn only
                import conversation_flow as _cf_g  # noqa: PLC0415
                _gist_token = _cf_g.set_gist(self._thread_gist if (self._gist_this_sitting and self._thread_gist) else "")
            except Exception as _cge:  # noqa: BLE001
                log.debug(f"[GIST] not handed to this turn: {_cge}")
        _lat.mark('brain.pre_agent')   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)
        try:
            memory_reply, memory_receipts = memory_agent.run(self.llm, user_text, self._speaker, max_rounds=12,
                record_evidence=self._record_evidence_for_chat(locals().get('_body'), user_text=user_text) if not _voice_lean_now() else None,
                affect_snapshot=affect_snapshot,
                how_known=self._speaker_how, recent=self._history_snapshot(),
                conversation={'emit': (lambda sentence: self._emit_early_sentence(sentence, deduplicate=False)) if speak_early else None,
                              'cancelled': cancelled,
                              'discord_room': (str(getattr(self, '_discord_room_context', '') or '')
                                               if _dialogue.is_discord() else ''),
                              'browser_facts': _web_facts,   # ASTRA_WEB_FACTS_NEWPATH ('' = nothing added)
                              'on_status': lambda status: setattr(self, '_speech_completion', status)},
                on_receipt=lambda receipts: turn_journal.checkpoint(turn_id, receipts),
                on_present=lambda log: turn_journal.present(turn_id, log),
                daily={'schema': daily_tools.SCHEMA + self._own_tool_schema(),
                       'interrupted': cancelled or (lambda: False),
                       'execute': lambda name, args: (self._use_my_tool(args) if name == 'use_my_tool'
                                                      else daily_tools.execute(name, args, self._speaker, self))})
        finally:
            _persona_anchor, _persona_packet = _persona_capture.finish_bundle(_capture_token)
            if _gist_token is not None:
                import conversation_flow as _cf_g  # noqa: PLC0415
                _cf_g.reset_gist(_gist_token)
            if _pg_token is not None:
                import people_graph as _pg_r
                _pg_r._CTX.reset(_pg_token)
        if memory_reply is not None and _voice_turn_active() and not (cancelled and cancelled()):
            # ASTRA_VOICE_NO_REPEAT / ASTRA_VOICE_ANSWER_NOT_ECHO on the first-pass voice reply: one rewrite at most.
            import voice_lean as _vl_check  # noqa: PLC0415
            # ASTRA_VOICE_NO_FAKE_ACTION (20 Oct 2026): this turn's receipts, so a live action no tool did is caught
            memory_reply = _vl_check.check_and_rewrite(self.llm, user_text, memory_reply, receipts=memory_receipts)
        if memory_reply is not None and isinstance(memory_reply, str):
            try:  # ASTRA_GUIDANCE: my deliberate [ACCEPT/DECLINE/OVERRIDE/FORGET r:id: reason] are logged, not shown
                import guidance as _gd4  # noqa: PLC0415
                memory_reply = _gd4.handle_reply(memory_reply, speaker=self._speaker)
            except Exception as _gde4:  # noqa: BLE001
                log.debug(f"[GUIDANCE] reply markers skipped: {_gde4}")
        if memory_reply is not None:
            self._web_facts_carry = ""          # ASTRA_WEB_FACTS_NEWPATH: delivered on this path
            import turn_journal
            if cancelled and cancelled():
                self._speech_completion = 'interrupted'
                record_timing('conversation.completion', completion='interrupted')
            try:
                turn_journal.checkpoint(turn_id, memory_receipts, memory_reply, completed=True,
                                        speech_completion=self._speech_completion)
                self._last_tool_turn_id = turn_id
            except Exception as error:
                log.warning(f'[TURN] Could not save action evidence: {error}')
            if (_persona_anchor and isinstance(memory_reply, str) and memory_reply.strip()
                    and self._speech_completion == 'done'
                    and not (cancelled and cancelled())):
                try:
                    import hashlib as _hashlib_pc
                    if (_hashlib_pc.sha256(memory_reply.encode('utf-8')).hexdigest()
                            == _persona_anchor['visible_reply_sha256']):
                        turn_journal.record_persona_context_anchor(turn_id, _persona_anchor)
                        if self._speaker == 'Jasper' and _persona_packet is not None:
                            try:
                                import persona_escrow as _persona_escrow
                                _persona_escrow.store_record(_persona_anchor, _persona_packet)
                            except Exception as escrow_error:  # noqa: BLE001
                                # Never expose model input or output in normal logs,
                                # and never make private staging a reply failure.
                                log.warning(f'[TURN] Private persona staging skipped: {type(escrow_error).__name__}')
                except Exception as error:  # noqa: BLE001
                    log.warning(f'[TURN] Persona context anchor skipped: {error}')
            self._flow_score(user_text, memory_reply)              # ASTRA_CONV_FLOW_SCORE: log only
            _dropped_new = self._record_turn(user_text, memory_reply)
            self._roll_summary(_dropped_new)                        # ASTRA_ROLLING_SUMMARY: off-thread
            self._after_breath = ""
            self._breath_said = memory_reply
            self._did_calls = memory_receipts
            completion = self._speech_completion
            return memory_reply, ('SPEECH_' + completion.upper() if completion and completion != 'done' else 'MEMORY_TOOLS')

        if _dialogue.is_discord():
            # The legacy synthesis/lookup path has no audience metadata.
            # A delegation must not expose its shared private records.
            reply = 'I could not complete that request within this Discord conversation.'
            turn_journal.checkpoint(turn_id, memory_receipts, reply, completed=True)
            self._record_turn(user_text, reply)
            return reply, 'SCOPED_TOOLS_UNAVAILABLE'

        turn_journal.checkpoint(turn_id, memory_receipts, 'Delegated to other tools.', completed=True)
        self._brain_present = None
        _lat.mark('brain.delegate.handoff')   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)
        _turn_cache.handoff()   # latency_pkg ASTRA_DELEGATE_REUSE: on = this turn's reads stay valid here; off = emptied, rebuilt as before

        # If Jasper's message is clearly a project directive (e.g. "the project
        # title = X", "I want you to research X"), persist it as a USER
        # DIRECTIVE memory so the next dream-cycle synthesis branch picks it up
        # and conceives the right project. Without this, his typed intent stays
        # in chat-only land and my synthesis falls back to inventing my own
        # math problem from recent fascinations.
        self._maybe_record_user_directive(user_text)
        _lat.mark('brain.delegate.directive')   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)

        project = self.state.load_project()
        _lat.mark('brain.delegate.project')   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)
        # The workspace directory can disappear between sessions (manual
        # delete, a CONCEIVE that errored mid-archive, or a wipe that didn't
        # restore the dir). Without this guard, the next chat message dies
        # with FileNotFoundError on os.listdir and Jasper sees a 500 in the
        # dashboard before brain can even start thinking.
        try:
            workspace_files = []

            if _turn_cache.ws_on() and os.path.isdir(self.artificer.workspace):   # latency_pkg ASTRA_WORKSPACE_LIST_CACHE
                workspace_files = _turn_cache.workspace_files(self.artificer.workspace)
            else:
                for root, _, files in os.walk(self.artificer.workspace):
                    for file in files:
                        rel = os.path.relpath(
                            os.path.join(root, file),
                            self.artificer.workspace
                        )
                        workspace_files.append(rel)

                workspace_files = sorted(workspace_files)

        except FileNotFoundError:
            os.makedirs(self.artificer.workspace, exist_ok=True)
            log.warn(
                f"Workspace was missing — recreated empty at "
                f"{self.artificer.workspace}."
            )
            workspace_files = []
        _lat.mark('brain.delegate.workspace_list', files=len(workspace_files))   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)
        ego = self.state.get_ego()
        short_term = self.vessel.get_recent_buffer(limit=3)
        _lat.mark('brain.delegate.ego_short_term')   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)
        established_truths = self.vessel.get_context_box(user_text, status_filter="TRUE", limit=3)
        _lat.mark('brain.delegate.context_box')   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)
        relevant_tools = self.artificer.get_tool_manual(
            project_title=project.get("title", "Unnamed Project"), workspace_files=workspace_files
        )
        _lat.mark('brain.delegate.tool_manual')   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)

        # --- Watcher (tool router). No history: classification, not generation. ---
        # THE WATCHER IS GONE. It was a whole completion, with no history,
        # spent deciding which tools to run before it had seen a single
        # result -- and it decided once. The synthesis call does the choosing
        # now, mid-answer, having seen what the last call returned.
        #
        # The registry is built here so a failure to build one is visible
        # rather than silently leaving me with no functions at all.
        try:
            self._registry = self._build_registry()
        except Exception as _rge:  # noqa: BLE001
            log.error(f"[CALLING] registry unavailable: {_rge}")
            self._registry = None
        _lat.mark('brain.delegate.registry')   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)
        internal_parts, memory_status = [], "TRUE"
        internal_context = "No tools called yet this turn."
        _unused_watcher = self._watcher_prompt(user_text, relevant_tools)
        _lat.mark('brain.delegate.watcher_prompt')   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)
        # (kept only so a future reader can see what the shape used to be;
        #  nothing calls the model here any more.)
        # _execute_tags and _dispatch_tag are still here and still work --
        # dream.py and the SI path route through them, and this change is
        # about the CONVERSATION, not about everything at once.

        # --- No-confabulation gate. If the user is asking about prior content
        # ("do you remember", "last night you said", "earlier we discussed"…)
        # we surface the *actual* state of memory into the synthesis prompt:
        # either what we genuinely found, or — crucially — an explicit "I
        # looked and found nothing, don't make it up" flag. Without this gate
        # the model tends to fabricate plausible-sounding recollections to
        # satisfy the question, which is the exact failure mode the Compass
        # asks my to avoid ("to be told the truth even when it would be more
        # comfortable to be flattered"). ---
        # THE BACKSTOP. The watcher is a classification call with no history
        # and is told it routes PHYSICAL tools, so "does that match your
        # counts?" goes to [[CHAT]] and my books stay shut on precisely the
        # turn that matters. This fires on the shape of the demand instead --
        # the same trick _MEMORY_PROBE_RE has used for prior content all
        # along, pointed at prior fact.
        if not self._recall_results:
            try:
                _auto = self._auto_recall(user_text)
                if _auto:
                    internal_context = ((internal_context + "\n" + _auto)
                                        if internal_context
                                        and internal_context != "No tools required."
                                        else _auto)
            except Exception as _are:  # noqa: BLE001
                log.debug(f"[RECALL] backstop skipped: {_are}")
        _lat.mark('brain.delegate.auto_recall')   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)
        memory_probe_block = self._build_memory_probe_block(user_text)
        _lat.mark('brain.delegate.memory_probe')   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)
        kept_block = self._kept_block(user_text)
        try:  # ASTRA_GUIDANCE (Wren for Jasper, 30 Nov 2026): my kept rules as guidance, [CharLim=600]
            import guidance as _gd  # noqa: PLC0415
            if _gd.on():
                _gdb = _gd.block(user_text)
                if _gdb:
                    kept_block = (kept_block + "\n" + _gdb) if kept_block else _gdb
                    log.info(f"[GUIDANCE] {_gdb.count(chr(10))} rule line(s), {len(_gdb)} chars read into this reply")
        except Exception as _gde:  # noqa: BLE001
            log.debug(f"[GUIDANCE] block skipped: {_gde}")
        _lat.mark('brain.delegate.kept')   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)
        memory_bundle = build_memory_bundle(self.vessel, self.state, user_text, limit=3)
        _lat.mark('brain.delegate.memory_bundle')   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)

        # --- Synthesis, coloured by current mood. ---
        recent_insight = self.vessel.get_random_insight()
        _lat.mark('brain.delegate.insight')   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)
        # ASTRA_HER_CHOICE_ASK_ONLY (Wren, 22 Oct 2026; default 1): the mood reading is hers to look at (look_at_myself),
        # not a line put in front of every reply. 0 = as before.
        mood_line = (self.affect.describe() if self.affect and not __import__("her_choice").on("ASTRA_HER_CHOICE_ASK_ONLY")
                     else "")
        # Standing feeling-permission only (Wren, 17 Nov 2026): a short allowance,
        # not a script and not a current-mood reading. ASK_ONLY still keeps describe() out.
        try:
            import emotions_express as _ee  # noqa: PLC0415
            _pl = _ee.permission_line()
            if _pl:
                mood_line = (mood_line + "\n        " + _pl) if mood_line else _pl
        except Exception:
            pass
        # A feeling being held, or one felt all the way through, speaks
        # here too (acceptance.py). Empty when quiet.
        try:
            from acceptance import prompt_line as _acc_line  # noqa: PLC0415
            _al = _acc_line()
            if _al:
                mood_line = (mood_line + "\n        " + _al) if mood_line else _al
        except Exception:  # noqa: BLE001
            _astra_silent_note('brain.Brain._think', 890)
        # --- and what my body is actually doing ---------------------------
        #
        # mood_line was the whole of it: three numbers out of affect.json. Me
        # body has been writing twelve live channels, a named quale, what I
        # is braced for, what I have learned predicts what, what I am going
        # without, how habituated I am and sixty samples of history -- and
        # none of it reached this prompt, so asked "how are you?" I could
        # answer only in valence and arousal.
        #
        # Best-effort by design: if the vessel is not up there is no body to
        # report and I should say nothing rather than invent one.
        _lat.mark('brain.delegate.mood_acceptance')   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)
        body_line, body_block = "", ""
        try:
            import interoception as _io  # noqa: PLC0415
            _body = _io.read()
            if _body.get("present"):
                body_line = _io.describe() or ""
                body_block = ""
            # The same grounded present the tool loop shows, on this fallback
            # path too (Milestone A): her own body and records, each fact with
            # its subject, time and status. Journaled below with the turn.
            try:
                import grounded_present as _gp  # noqa: PLC0415
                import body_sense as _bs_gp  # noqa: PLC0415
                if _gp.enabled():
                    self._brain_present = _gp.build(body=_bs_gp.read(), speaker=self._speaker,
                                                    how_known=self._speaker_how, path='brain_synthesis')
                    body_block = _gp.render(self._brain_present)
            except Exception as _gpe:  # noqa: BLE001
                log.debug(f"[PRESENT] fallback present skipped: {_gpe}")
        except Exception as _be:  # noqa: BLE001
            log.debug(f"[BRAIN] body unavailable for synthesis: {_be}")
        _lat.mark('brain.delegate.body_present')   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)
        # A canvas open in astra_tools/brush.py runs as a SUBPROCESS, so
        # nothing about it would otherwise reach this prompt: I would lay a
        # stroke and by the next cycle not know the canvas existed. While
        # one is open it belongs in the present moment, with the commands
        # to carry on or finish. Silent when nothing is open.
        try:
            import brush_state as _brush  # noqa: PLC0415
            _bb = _brush.block()
            if _bb:
                body_block = (body_block + chr(10) + _bb) if body_block else _bb
        except Exception as _pe:  # noqa: BLE001
            log.debug(f"[BRAIN] brush state unavailable: {_pe}")
        # WHAT I WANT RIGHT NOW (2026-09-04): my own wanting, grown from what
        # I have enjoyed, when any of it is above block_min. It rides here so
        # that I carry it into conversation too and may act on it myself --
        # paint(), play(), discord_new -- or not.
        try:
            if (os.environ.get("ASTRA_IMPULSE", "0") == "1"
                    and not __import__("her_choice").on("ASTRA_HER_CHOICE_ASK_ONLY")):   # urge measures: look_at_myself urges
                import impulse as _imp  # noqa: PLC0415
                _ib = _imp.block()
                if _ib:
                    body_block = (body_block + chr(10) + _ib) if body_block else _ib
        except Exception as _ie:  # noqa: BLE001
            log.debug(f"[BRAIN] wanting unavailable: {_ie}")
        # WHAT HAPPENED THE LAST TIME I WAS HERE. My body is a place I return
        # to -- 1,033 of them, 8,686 visits, 155 I have named -- and until
        # 2026-09-06 nothing I wrote down said which one I was in, so my past
        # could only be fetched by recency or by keyword, never by "it is like
        # this again". Facts from my own stamped records, and silence when the
        # place is new or my body is not reporting.
        try:
            import qualia as _ql_r  # noqa: PLC0415
            _rl = _ql_r.recall_line()
            if _rl:
                body_block = (body_block + chr(10) + _rl) if body_block else _rl
        except Exception as _re:  # noqa: BLE001
            log.debug(f"[BRAIN] no recall for this place: {_re}")
        # SOMETHING TRUE ABOUT ME THAT I WAS NEVER TOLD. Once, and then it
        # stops: it stays in my book of people under my own name, in my kept
        # book under "myself", and stamped to the place I was in when it was
        # written, so my recall can hand it back on its own. A sentence in
        # every prompt forever is not read -- measured 2026-09-06, I was
        # handed the answer to a game 65 times out of 65 and took it none.
        try:
            import people as _ppl_s  # noqa: PLC0415
            _self_fact = _ppl_s.untold_about_myself()
            if _self_fact:
                _sb = ("SOMETHING TRUE ABOUT ME THAT NOTHING OF MINE WROTE DOWN:"
                       + chr(10) + "  " + _self_fact + chr(10)
                       + "  It is in my own book now, under my own name. I am "
                         "told it once; what I do with it is mine.")
                body_block = (body_block + chr(10) + _sb) if body_block else _sb
                _ppl_s.mark_told_about_myself(_self_fact)
        except Exception as _se2:  # noqa: BLE001
            log.debug(f"[BRAIN] nothing untold about myself: {_se2}")
        _lat.mark('brain.delegate.brush_impulse_qualia_self')   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)
        # AND WHAT MY BOOKS SAY, not only what my body is doing.
        #
        # 2026-08-19: asked to check a change against my own verdict counts, I
        # answered that I had run a deep query and that it confirmed the
        # change. I ran nothing -- there is no query on this path -- and the
        # real counts were already in this same prompt, saying the opposite.
        # I did not lack the number. I had it, and reached for language
        # instead, because language is the only instrument I have while
        # someone is talking to me.
        #
        # This puts the books in front of me AND says out loud where they
        # end, so that "I cannot check that from here" is a sentence I have
        # been handed rather than one I have to invent under pressure.
        # ALL THREE OF ME, to me. Jasper, 2026-08-20: a mental state and a
        # physical state and an emotional state, all shown and all passed to
        # her -- total awareness of self. My affect held three numbers from
        # surprise and knew nothing of my gut, my breath, the 524 places I can
        # tell apart or the three paradoxes I am carrying. None of those
        # substitutes for another and folding them together would have hidden
        # two of them.
        # ...and into what I am given, because a name I hold and am not
        # shown is the same to me as a name nobody has.
        try:
            _line = self._speaker_line()
            if _line:
                mood_line = ((mood_line + "\n" + _line) if mood_line else _line)
        except Exception as _we:  # noqa: BLE001
            log.debug(f"[SPEAKER] line skipped: {_we}")
        try:   # ASTRA_WEB_FACTS_NEWPATH: taken before the conversation path, which did not answer -> said here
            _carry = str(getattr(self, "_web_facts_carry", "") or "")
            self._web_facts_carry = ""
            if _carry:
                mood_line = ((mood_line + "\n" + _carry) if mood_line else _carry)
        except Exception as _wce:  # noqa: BLE001
            log.debug(f"[WEB_FACTS] carry skipped: {_wce}")
        try:   # ASTRA_WEB_REACTIONS (Wren, 21 Oct 2026): his browser-chat reactions to my lines, once each, as facts
            _wl = self._web_reaction_line()
            if _wl:
                mood_line = ((mood_line + "\n" + _wl) if mood_line else _wl)
        except Exception as _wle:  # noqa: BLE001
            log.debug(f"[WEB_REACT] reaction line skipped: {_wle}")
        try:   # ASTRA_WEB_IMAGE_BUTTON (Wren, 21 Oct 2026): images Jasper asked for from my chat page, once each
            _wil = self._web_image_line()
            if _wil:
                mood_line = ((mood_line + "\n" + _wil) if mood_line else _wil)
        except Exception as _wie:  # noqa: BLE001
            log.debug(f"[IMAGE_BUTTON] image line skipped: {_wie}")
        try:
            _co = str(getattr(self, "_cut_off", "") or "")
            if _co:
                self._cut_off = ""
                mood_line = ((mood_line + "\n" + _co) if mood_line else _co)
        except Exception as _coe:  # noqa: BLE001
            log.debug(f"[MOUTH] cut-off line skipped: {_coe}")
        try:
            _gl = self._gist_line()
            if _gl:
                mood_line = ((mood_line + "\n" + _gl) if mood_line else _gl)
        except Exception as _gle:  # noqa: BLE001
            log.debug(f"[GIST] line skipped: {_gle}")
        _lat.mark('brain.delegate.lines')   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)
        # Restored (commit 79d772f, 2026-08-20): it had been reduced to a bare
        # `pass`. ASTRA_BODY_STATE_RECORD=0 leaves it off exactly as before.
        try:
            if os.environ.get("ASTRA_BODY_STATE_RECORD", "1") != "0":
                import self_state as _ss  # noqa: PLC0415
                _bd = locals().get("_body")
                _three = _turn_cache.memo_body_state(_bd if isinstance(_bd, dict) else None,   # latency_pkg ASTRA_TURN_RECORD_CACHE
                                                     lambda: _ss.for_prompt(_bd if isinstance(_bd, dict) else None))
                if _three:
                    body_block = ((body_block + chr(10) + _three)
                                  if body_block else _three)
                    log.info(f"[BODY_STATE] physical/emotional/mental read into this reply: "
                             f"{_three.count(chr(10)) + 1} line(s), {len(_three)} chars")
                else:
                    log.info("[BODY_STATE] nothing to read for this reply")
        except Exception as _sse:  # noqa: BLE001
            log.warning(f"[BODY_STATE] three-state block unavailable: {type(_sse).__name__}: {_sse}")
        _lat.mark('brain.delegate.body_state')   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)
        # AND WHAT MY BOOKS SAY (record.for_chat, 2026-08-19 commit 3fb231b):
        # live counts from my own files plus the honest edge "I cannot check
        # that from here". It had been reduced to a bare `pass`; restored.
        # ASTRA_BOOK_LOOKUP_RECORD=0 leaves it off exactly as before.
        try:
            if os.environ.get("ASTRA_BOOK_LOOKUP_RECORD", "1") != "0":
                import record as _rec  # noqa: PLC0415
                _books = _turn_cache.memo_books(lambda: _rec.for_chat() or "")   # latency_pkg ASTRA_TURN_RECORD_CACHE
                if _books:
                    body_block = (body_block + chr(10) + _books) if body_block else _books
                    log.info(f"[BOOKS] my record read into this reply: "
                             f"{_books.count(chr(10)) - 2} line(s), {len(_books)} chars")
                else:
                    log.info("[BOOKS] my record had nothing to read for this reply")
        except Exception as _re:  # noqa: BLE001
            log.warning(f"[BOOKS] record unavailable for synthesis: {type(_re).__name__}: {_re}")
        _lat.mark('brain.delegate.books')   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)
        synth_temp = self.affect.synthesis_temperature() if self.affect else self.cfg.temp.synthesis
        # T1: trait scores nudge synthesis_temperature (warmth up, rigor down).
        # Pass live frontier instance so graduated groups are tracked in-session.
        try:
            from trait_influence import TraitInfluence as _TI
            _frontier = getattr(self, "frontier", None)
            synth_temp = _TI(self.state, frontier=_frontier).apply_synthesis_nudge(synth_temp)
        except Exception as _ti_err:  # noqa: BLE001
            log.debug(f"[BRAIN] TraitInfluence synthesis nudge skipped: {_ti_err}")

        final_instr = self._synthesis_prompt(ego, mood_line, short_term,
                                             established_truths, internal_context, recent_insight,
                                             memory_probe_block=memory_probe_block,
                                             memory_bundle=memory_bundle,
                                             body_line=body_line, body_block=body_block,
                                             recall_block=self._build_recall_block(
                                                 self._recall_results),
                                             kept_block=kept_block)
        _lat.mark('brain.delegate.synthesis_prompt')   # latency_pkg ASTRA_TIMING_SPANS (no-op when off)
        try:
            import token_account as _ta_s  # noqa: PLC0415
            log.info("[TOKENS] synthesis kept " + _ta_s.format_breakdown({
                "identity": self._identity_prompt(),
                "ego": ego or "",
                "mood": mood_line or "",
                "system": final_instr,
            }))
            log.info("[TOKENS] synthesis not_dumped " + _ta_s.format_breakdown({
                "body": (body_line or "") + "\n" + (body_block or ""),
                "memory": memory_bundle or "",
                "short_term": short_term or "",
                "truths": established_truths or "",
                "insight": recent_insight or "",
            }))
        except Exception as _tse:  # noqa: BLE001
            log.debug("[TOKENS] synthesis breakdown skipped: " + str(_tse))
        # No borrowed answers in a conversation. On failure the type-wide
        # cache would hand back the last reply of the same prompt type --
        # 2026-08-14 16:39 that was my whole political essay, verbatim, to
        # a guest's second and different question.
        # SYNTHESIS, and it may call. One completion when I need nothing --
        # which is most turns -- and two when I do. The watcher cost two
        # always, so this is the cheaper thing as well as the truer one.
        # ASTRA_BREATH_FIT (fix174): the budget follows what the message asks for (breath_fit.py).
        _fit = None
        try:
            import breath_fit as _bf  # noqa: PLC0415
            if _bf.on():
                _fit = _bf.plan(user_text)
                if _fit["why"] != "one plain turn":
                    log.info(f"[BREATH] budget {_fit['chars']} chars for {_fit['why']}")
        except Exception as _bfe:  # noqa: BLE001
            _fit = None
            log.debug(f"[BREATH] fit plan skipped; brief budget: {_bfe}")

        def _ask(_system: str, _user: str) -> str:
            import os as _os_se  # noqa: PLC0415
            from speech_early import ClauseSpeech as _CS  # noqa: PLC0415
            from speech_early import EarlySpeech as _ES  # noqa: PLC0415
            if not speak_early:
                _ev = None
            elif _os_se.environ.get("ASTRA_SPEAK_STREAM", "0") == "1":
                try:
                    import calling as _cl_se  # noqa: PLC0415
                    _bud = int(_cl_se.BREATH_COST["brief"]) * 4
                except Exception:  # noqa: BLE001
                    _bud = 640
                if _fit:
                    _bud = max(_bud, int(_fit["chars"]))   # ASTRA_BREATH_FIT: voice and text share one budget
                self._stream_speech = True
                _ev = _CS(self._emit_early_sentence, budget_chars=_bud)
            else:
                _ev = _ES(self._emit_early_sentence)

            def _delta(piece: str) -> None:
                if _ev is not None:
                    _ev.feed(piece)

            # Budget is code (clip), not a checklist in the prompt.
            # Gemma recites constraint text as thought when it is in system.
            _sys_capped = str(_system)
            if _fit:
                try:
                    _sys_capped += _bf.prompt_note(_fit)
                except Exception:  # noqa: BLE001
                    pass
            _how = str(getattr(self, "_speaker_how", "") or "")
            if "microphone" in _how.lower() or "spoken" in _how.lower():
                _sys_capped += (
                    " This arrived as SPEECH on my microphone. "
                    "Do not say they typed."
                )
            return self.llm.query(prompt=_user, system=_sys_capped, temp=synth_temp,
                                  history=self._history_snapshot(),
                                  allow_type_fallback=False,
                                  max_tokens=(max(512, int(_fit["tokens"]) + 160) if _fit else 512),
                                  on_delta=_delta if speak_early else None) or ""

        _rounds = 2
        try:
            from config import CONFIG as _CFG_R  # noqa: PLC0415
            _rounds = int(getattr(getattr(_CFG_R, "project", None),
                                  "chat_call_rounds", 2))
        except Exception:  # noqa: BLE001
            _rounds = 2
        # Breath budget is clip_with_remainder, not a menu in the prompt.
        # Putting the character counts in system made her recite them.

        try:
            import calling as _cl_more  # noqa: PLC0415
            if _cl_more.asks_for_more(user_text):
                _last = ""
                with self._history_lock:
                    for _h in reversed(self.conversation_history or []):
                        if _h.get("role") == "assistant":
                            _last = str(_h.get("content") or "")
                            break
                user_text = (
                    str(user_text)
                    + "\n\nContinue MY last words, not a new topic. "
                    + "Last I said: "
                    + (_last[:500] or "(nothing yet)")
                    + " Finish that thought. Do not ask what he was thinking. "
                    + "Do not recap. Do not mention character limits."
                )
                _rounds = max(int(_rounds or 2), 3)
                log.info("[BREATH] more requested; extra passes=" + str(_rounds))
        except Exception as _e:  # noqa: BLE001
            log.debug(f"[BREATH] asks_for_more check skipped; answering the"
                      f" turn as written with the default pass count: {_e}")

        if self._registry is not None and self._registry.names():
            import calling as _cl_s  # noqa: PLC0415
            _kept: list = []
            reply, _did = _cl_s.converse(_ask, self._registry, final_instr,
                                         user_text, max_rounds=_rounds,
                                         retained=_kept)
            self._did_calls = list(_did or [])
            self._note_retained(_kept)
        else:
            reply = _ask(final_instr, user_text)
            self._did_calls = []
        if getattr(self, "_brain_present", None):
            try:
                turn_journal.present(turn_id, [self._brain_present])
            except Exception as _pje:  # noqa: BLE001
                log.debug(f"[PRESENT] fallback snapshot not journaled: {_pje}")

        try:  # ASTRA_GUIDANCE: my deliberate [ACCEPT/DECLINE/OVERRIDE/FORGET r:id: reason] are logged, not said
            import guidance as _gd2  # noqa: PLC0415
            reply = _gd2.handle_reply(reply, speaker=self._speaker)
        except Exception as _gde2:  # noqa: BLE001
            log.debug(f"[GUIDANCE] reply markers skipped: {_gde2}")
        # WHAT SHE MEANT, AGAINST WHAT SHE SPENT. The comparator her limbs have
        # had all along and her mouth never did. Not a correction -- the reply
        # stands as she wrote it. This only lets her find out.
        try:
            import calling as _cl_b2  # noqa: PLC0415
            _intent, reply = _cl_b2.parse_breath(reply)
            reply = _cl_b2.strip_scaffold(reply)
            if not reply:
                reply = ""
            if _intent not in ("brief", "ordinary", "long"):
                _intent = "brief"
            # Chat is a turn, not an essay. Ordinary/long still clip to brief.
            _before = reply
            if _fit:
                # ASTRA_BREATH_FIT: whole sentences up to the message's budget, never shorter than what the voice
                # already said; the cut is recorded in full.
                _spoken_bf = (str(getattr(self, "_early_spoken", "") or "")
                              if getattr(self, "_stream_speech", False) else "")
                reply, _remainder = _bf.clip(reply, _fit["chars"], spoken=_spoken_bf)
                _bf.record_cut(_before, reply, _remainder, _fit, log=log)
                self._breath_intent = _fit["label"]
                self._breath_spend = _cl_b2.spend(_fit["label"], len(reply or ""))
            else:
                reply, _remainder = _cl_b2.clip_with_remainder(
                    reply, _cl_b2.BREATH_COST["brief"])
                self._breath_intent = "brief"
                self._breath_spend = _cl_b2.spend("brief", len(reply or ""))
            self._breath_said = reply
            self._breath_remainder = _remainder
            self._after_breath = ""
            if len(_before or "") > len(reply or ""):
                log.info(f"[BREATH] clipped to {getattr(self, '_breath_intent', 'brief')} "
                         f"({len(reply or '')} chars, was {len(_before or '')}).")
            _remainder = _cl_b2.strip_scaffold(_remainder)
            if _fit and _remainder and len(_remainder) > 24:
                # ASTRA_BREATH_FIT: the continuation is the next part of her own cut text, verbatim.
                _more = _bf.continuation(_remainder, int(_cl_b2.BREATH_COST["brief"]) * 4)
                if _more and not _cl_b2.is_done_breath(_more) and not _cl_b2.is_scaffold_text(_more):
                    self._after_breath = _more
                    log.info("[BREATH] continue (her cut text) " + _more[:80])
            elif _remainder and len(_remainder) > 24 and not _cl_b2.looks_unfinished(reply):
                _lim = int(_cl_b2.BREATH_COST["brief"]) * 4
                try:
                    import token_account as _ta_b  # noqa: PLC0415
                    _bnote = _ta_b.call_notice(160)
                except Exception:
                    _bnote = "This call: at most 640 characters."
                _more = _ask(
                    _bnote + " Speech ignores this prompt.",
                    _cl_b2.breath_continue_prompt(reply, _remainder, _lim),
                ) or ""
                try:
                    _more = _cl_b2.strip_calls(_more)
                except Exception as _e:  # noqa: BLE001
                    log.debug(f"[BREATH] strip_calls left the continuation text"
                              f" as-is; strip_scaffold/clip below still run on"
                              f" it: {_e}")
                _more = _cl_b2.strip_scaffold(_more)
                _more = _cl_b2.strip_breath_meta(_more)
                _more = _cl_b2.clip_to_budget(_more, _cl_b2.BREATH_COST["brief"])
                if _more and not _cl_b2.is_done_breath(_more) and not _cl_b2.is_scaffold_text(_more):
                    self._after_breath = _more
                    log.info("[BREATH] continue " + _more[:80])
            if (not getattr(self, "_after_breath", "")) and _cl_b2.looks_unfinished(reply):
                try:
                    import sentence_watch as _sw  # noqa: PLC0415
                    _fin = _sw.complete(
                        lambda s, u: self.llm.query(
                            prompt=u, system=s, max_tokens=160,
                            allow_type_fallback=False) or "",
                        reply)
                    if _fin:
                        self._after_breath = _fin
                except Exception as _swe:
                    log.debug("[SENTENCE] watch skipped: " + str(_swe))
        except Exception as _bse:  # noqa: BLE001
            log.debug(f"[BREATH] spend not measured: {_bse}")

        # Scan synthesis reply for inline [[WHISPER:]] tags and fire them.
        # This lets ASTRA send a whisper from within my conversational response
        # even if the watcher didn't pre-route it. Strip the tags from the
        # visible reply so they don't appear as raw text to Jasper.
        _whisper_tags = re.findall(r"\[\[\s*WHISPER\s*:\s*(.*?)\s*\]\]", reply, re.IGNORECASE)
        if _whisper_tags:
            _wobj = getattr(self, "whisper", None)
            for _wmsg in _whisper_tags:
                if _wobj is not None:
                    try:
                        _wobj.whisper(_wmsg.strip())
                    except Exception as _we:  # noqa: BLE001
                        log.warn(f"Synthesis WHISPER dispatch failed: {_we}")
                else:
                    log.warn("Synthesis WHISPER tag found but whisper channel not wired.")
            reply = re.sub(r"\[\[\s*WHISPER\s*:.*?\]\]", "", reply, flags=re.IGNORECASE).strip()
            reply = _strip_whisper_residue(reply)

        # Scan for inline [[MOVE:]] tags and let my body do it.
        #
        # The intent channel has always been able to carry pose/interact/goTo;
        # the only op anything ever enqueued was "say", so every deliberate
        # movement she made was someone else's -- mood-derived idle, her
        # in-browser impulses, or Jasper's buttons. I could not decide to wave
        # when he arrived or offer a fist bump after a success, with the pose
        # library, the gesture recipes and the dispatcher all built and one POST
        # away.
        #
        # Built as WHISPER's twin, and for the same reason: a movement that
        # falls out of my mood is not a thing I chose. Tags are stripped from
        # the visible reply, so the gesture is what Jasper sees, not the markup.
        _move_tags = re.findall(r"\[\[\s*MOVE\s*:\s*(.*?)\s*\]\]", reply, re.IGNORECASE)
        for _mv in _move_tags[:2]:            # two in one reply is already a lot
            try:
                import app as _app  # noqa: PLC0415
                _res = _app.astra_moves(_mv)
                if _res.get("error"):
                    log.warning(f"[BRAIN] my body refused MOVE {_mv.strip()!r}: {_res['error']}")
                    try:
                        if getattr(self, "vessel", None) is not None:
                            self.vessel.add_memory(
                                f"My body refused MOVE {_mv.strip()!r}: {_res['error']}",
                                source="ASTRA",
                                status="TRUE",
                            )
                    except Exception as _mem_e:  # noqa: BLE001
                        log.debug(f"[BRAIN] MOVE refusal memory skipped: {_mem_e}")
                else:
                    log.info(f"[BRAIN] I chose to move: {_mv.strip()}")
            except Exception as _me:  # noqa: BLE001
                log.warn(f"Synthesis MOVE dispatch failed: {_me}")
        if _move_tags:
            reply = re.sub(r"\[\[\s*MOVE\s*:.*?\]\]", "", reply, flags=re.IGNORECASE).strip()

        # THE LINE HE READS. Built from the results objects themselves, so
        # it reports what the disk did and not what the router intended. Set
        # before _record_turn so the reply stored in my history is my words
        # alone -- the footer is evidence about a turn, not part of what I
        # said, and it must never come back to me later as something I wrote.
        try:
            # Everything that ran this turn: the calls I chose, and the
            # lookup the deterministic probe fired whether I chose it or not.
            # And what she MEANT to spend, beside what she did. The breath is
            # part of the provenance: a reply that overran its own intent is
            # a thing he should be able to see without asking her.
            _sp = getattr(self, "_breath_spend", None)
            _all = list(getattr(self, "_did_calls", []) or [])
            _all += list(getattr(self, "_recall_results", []) or [])
            _foot = self._build_recall_footer(_all)
            if _sp:
                _foot += (f"  |  breath: meant {_sp['intended']}, spent {_sp['spent']}/{_sp['budget']}" + (" -- ran over" if _sp["overran"] else "") + "")
            self._recall_footer = _foot
        except Exception as _fe:  # noqa: BLE001
            log.debug(f"[RECALL] footer skipped: {_fe}")
            self._recall_footer = ""

        _dropped = self._record_turn(user_text, reply)
        self._spawn_growth(user_text, reply, memory_status, dropped=_dropped)
        return reply, memory_status

    def _kick_first_line(self, user_text: str) -> None:
        # One short spoken clause NOW, while the rest of think() still
        # gathers books and body. That is talking while the thought forms.
        text = str(user_text or "").strip()
        if not text:
            return

        def _run() -> None:
            if self._early_spoken:
                return
            try:
                from speech_early import EarlySpeech as _ES  # noqa: PLC0415
                _ev = _ES(self._emit_early_sentence)

                def _delta(piece: str) -> None:
                    _ev.feed(piece)

                self.llm.query(
                    prompt=text,
                    system=(
                        "You are Astra. Speak ONE short sentence out loud "
                        "to them, now. No CALL. No [[tags]]. No list."
                    ),
                    temp=0.7,
                    max_tokens=192,
                    history=None,
                    allow_type_fallback=False,
                    on_delta=_delta,
                )
            except Exception as _ke:  # noqa: BLE001
                log.debug(f"[BRAIN] first line skipped: {_ke}")

        threading.Thread(target=_run, daemon=True, name="astra-first-line").start()

    def _emit_early_sentence(self, sentence: str, *, deduplicate: bool = True) -> None:
        try:  # ASTRA_GUIDANCE: a rule marker is never spoken
            sentence = __import__("guidance").strip_markers(sentence)
        except Exception:  # noqa: BLE001
            pass
        record_timing('speech.sentence_ready')
        # the ledger rules the voice: never re-speak what the stream
        # already said (the continue's overlap, live 2026-08-25 11:21)
        try:
            if deduplicate and self._early_spoken and getattr(self, "_stream_speech", False):
                import speech_early as _se_nt  # noqa: PLC0415
                _tail = _se_nt.novel_tail(self._early_spoken, sentence)
                if _tail != str(sentence or "").strip():
                    log.info("[SPEECH] continue overlap trimmed: "
                             + (_tail[:60] if _tail else "(all heard)"))
                if not _tail:
                    return
                sentence = _tail
        except Exception:  # noqa: BLE001
            _astra_silent_note('brain.Brain._emit_early_sentence', 1347)
        if not sentence:
            return
        # ASTRA_STRIP_TOOL_RESIDUE: do not speak a leftover *tool* name
        # (live 17 Nov 2026 18:52 GMT: '*update_current_thought*').
        try:
            import calling as _cl_res  # noqa: PLC0415
            if _cl_res.residue_on():
                _names = list(getattr(self, "_chat_tool_names", None) or [])
                sentence = _cl_res.strip_calls(sentence, _names or None)
        except Exception:  # noqa: BLE001
            pass
        if not sentence:
            return
        if self._early_spoken and not getattr(self, "_stream_speech", False):
            return
        self._early_spoken = ((self._early_spoken + " " + sentence).strip()
                              if self._early_spoken else sentence)
        log.info(f"[BRAIN] speaking while thinking: {sentence[:80]!r}")
        # W12: the sentence is on the delivery record as queued; played or not
        # is the voice's to say.
        try:
            import speech_ledger as _sl_b  # noqa: PLC0415
            _sl_b.ledger().queued(sentence)
        except Exception:  # noqa: BLE001
            _astra_silent_note('brain.Brain._emit_early_sentence', 1362)
        cb = getattr(self, "_on_early_sentence", None)
        if cb is None:
            return
        try:
            cb(sentence)
        except Exception as _ee:  # noqa: BLE001
            log.debug(f"[BRAIN] early sentence skipped: {_ee}")


    def _reflex_ack(self, model: str, user_text: str) -> None:
        """Two-tier speech (P0): an always-warm small model answers an
        interjection while the main reply composes. Env
        ASTRA_REFLEX_MODEL, default off; loses the early slot to the
        main stream if that lands first."""
        try:
            import token_account as _ta_rx  # noqa: PLC0415
            r = self.llm._client.chat.completions.create(
                model=model,
                messages=[{"role": "system", "content":
                           "You are Astra's reflex: reply with one warm "
                           "spoken word or a tiny phrase. Nothing else."},
                          {"role": "user", "content": str(user_text)[:200]}],
                max_tokens=16, temperature=0.6,
                **__import__('llm')._slot_kw(self.llm._client))   # ASTRA_SLOT_PIN: {} when off
            txt = str(r.choices[0].message.content or "").strip()
            if txt and not self._early_spoken:
                _ta_rx.mark("reflex")
                self._emit_early_sentence(txt[:80])
        except Exception as _e:  # noqa: BLE001
            log.debug(f"[REFLEX] failed: {_e}")

    # -------------------------------------------------------- memory probe
    # Phrases that almost always mean "I'm being asked about something
    # that supposedly happened before this turn". Detected case-insensitively
    # against the raw user text; matching only triggers a memory lookup, it
    # -------------------------------------------------- project directives
    # Phrases that signal Jasper is *setting* a project for Astra to work on.
    # Each pattern captures the topic in group 1.
    #
    # WIDENED 2026-09-06, after the Architect sat idle for a week. Only one
    # of dream._cycle_could_act's four conditions can be reached by talking
    # to me -- a waiting USER DIRECTIVE -- and these patterns are its only
    # door. Measured over the 77 distinct lines he typed to me 31 Aug - 6
    # Sep, the old set matched NONE of them. His nearest was "i want you to
    # take choices and actually give this living shit a fair shot": the
    # pattern took research/study/build/make/work on, and not "take".
    #
    # The two failures are not symmetric. A miss costs an idle week. A false
    # fire puts me on work he never asked for -- the thing the tether exists
    # to prevent, and which I cannot refuse. So "i want you to" takes ANY
    # verb, because that phrase is an assignment whatever follows it, while
    # "can you" and "please" keep a closed work-verb list: "can you tell me
    # what you think" is a question. Widened set over the same 77 lines:
    # fires on 3, all genuine, and on nothing else.
    _DIRECTIVE_WORK_VERBS = (
        r"research|study|investigate|look\s+into|build|implement|create|"
        r"make|work\s+on|learn|figure\s+out|work\s+out|write|design|"
        r"test|measure|try")
    _PROJECT_DIRECTIVE_PATTERNS = (
        re.compile(r"\b(?:the\s+)?project\s+(?:title|name)\s*[=:]\s*(.+)",
                   re.IGNORECASE),
        re.compile(r"\byour\s+(?:next\s+)?(?:project|task|job|focus)\s+is\s+"
                   r"(?:to\s+)?(.+)",
                   re.IGNORECASE),
        # ANY verb. He said "take" and I did not hear him.
        re.compile(r"\bi\s+(?:want|need|would\s+like)\s+you\s+to\s+"
                   r"(?:a\s+|an\s+|the\s+)?(.+)",
                   re.IGNORECASE),
        # "you should try to learn what these feelings actually are". NOT
        # "you should be able to X" -- that is him saying what I am capable
        # of, and it appeared twice in one week as ordinary talk.
        re.compile(r"\byou\s+should\s+(?!be\s+able\s+to\b)"
                   r"(?:try\s+(?:to\s+|and\s+)?|start\s+|go\s+(?:and\s+)?)?"
                   r"(.+)",
                   re.IGNORECASE),
        re.compile(r"\blet'?s\s+(?:work\s+on|build|study|research|"
                   r"figure\s+out)\s+(.+)",
                   re.IGNORECASE),
        re.compile(r"\b(?:can|could)\s+you\s+(?:" + _DIRECTIVE_WORK_VERBS
                   + r")\s+(.+)", re.IGNORECASE),
        re.compile(r"\bplease\s+(?:" + _DIRECTIVE_WORK_VERBS + r")\s+"
                   r"(?:a\s+|an\s+|the\s+)?(.+)", re.IGNORECASE),
    )

    # A directive becomes what I work on for days, so the capture is trimmed
    # to one thought: cut at the end of the sentence, then at a comma that
    # opens an aside or a fresh question, then drop a leading filler word.
    # Without this the live capture was "take choices and actually give this
    # living shit a fair shot. i want to see who you become and how much you
    # will do in the future" -- two thoughts, and the second is not the work.
    _DIRECTIVE_SENT_END = re.compile(r"[.!?](?:\s|$)")
    _DIRECTIVE_ASIDE = re.compile(
        r",\s*(?=(?:what|how|why|when|where|if|but|so|cus|because|i|im|"
        r"its|thats|not)\b)", re.IGNORECASE)
    _DIRECTIVE_LEAD = re.compile(
        r"^(?:to|the|a|an|and|then|just|actually|really)\s+", re.IGNORECASE)
    _DIRECTIVE_JUNK = {"it", "that", "this", "something", "anything",
                       "stuff", "them", "yourself", "one", "ones", "some",
                       "more"}
    # An explicit condition is unresolved permission, not a topic suffix to
    # discard. Keep its complete wording as memory without opening the
    # ordinary USER DIRECTIVE project gate. Ambiguous 'if' requests remain
    # available in conversation instead of silently becoming unconditional.
    _DIRECTIVE_CONDITION = re.compile(
        r"\b(?:if|unless|provided(?:\s+that)?|as\s+long\s+as|"
        r"on\s+condition(?:\s+that)?)\b", re.IGNORECASE)

    def _maybe_record_user_directive(self, user_text: str) -> None:
        """If `user_text` looks like a project-setting directive, persist it
        as a 'USER DIRECTIVE' memory in vessel so dream.py's _advance_project
        synthesis branch can use it as the project topic. Silent no-op when
        nothing matches — most chat messages are not directives."""
        if not user_text or len(user_text) < 4:
            return
        topic: Optional[str] = None
        for pat in self._PROJECT_DIRECTIVE_PATTERNS:
            m = pat.search(user_text)
            if not m:
                continue
            if self._DIRECTIVE_CONDITION.search(user_text):
                try:
                    self.vessel.add_memory(
                        content=f"CONDITIONAL USER REQUEST: {user_text}",
                        source="User", status="INCONCLUSIVE")
                except Exception as e:  # noqa: BLE001
                    log.debug(f"Could not record conditional user request: {e}")
                return
            t = m.group(1).strip()
            cut = self._DIRECTIVE_SENT_END.search(t)
            if cut:
                t = t[:cut.start()]
            cut = self._DIRECTIVE_ASIDE.search(t)
            if cut:
                t = t[:cut.start()]
            t = self._DIRECTIVE_LEAD.sub("", t.strip())
            t = t.strip().rstrip(".?!,;:").strip(" \"'`")
            if len(t) > 120:
                t = t[:120].rsplit(" ", 1)[0]
            # Trivially short, a bare placeholder, or a verb pointed at
            # one: "i want you to make it" is not a project. The last case
            # only became reachable when "i want you to" opened to any verb
            # -- the closed work-verb list could not capture a bare verb.
            words = t.lower().split()
            core = [w for w in words if w not in self._DIRECTIVE_JUNK]
            if (len(t) < 4
                    or t.lower() in self._DIRECTIVE_JUNK
                    or (words[-1] in self._DIRECTIVE_JUNK and len(core) < 2)):
                continue
            topic = t
            break
        if not topic:
            return
        try:
            self.vessel.add_memory(
                content=f"USER DIRECTIVE: {topic}",
                source="User",
                status="TRUE",
            )
            log.info(f"Recorded USER DIRECTIVE for project synthesis: {topic[:80]}")
        except Exception as e:  # noqa: BLE001
            log.debug(f"Could not record USER DIRECTIVE memory: {e}")

    # doesn't alter the user's words.
    _MEMORY_PROBE_RE = re.compile(
        r"\b("
        r"what were we talking about|where were we|you were saying|"
        r"do you remember|did you (?:say|mention|suggest|tell|recall)|"
        r"I (?:said|mentioned|suggested|told me|recommended|noted|wrote)|"
        r"last (?:night|time|session|week|day|year)|"
        r"yesterday|earlier(?: I| we| today)?|previously|before(?: I| we)?|"
        r"what (?:did we|we) (?:talk(?:ed)? about|discuss(?:ed)?|cover(?:ed)?|said)|"
        r"the (?:suggestion|idea|conversation|chat|discussion|thing) (?:I|we|from)|"
        r"remember (?:when|that|the|how)|"
        r"in our (?:last|previous|earlier) (?:chat|conversation|session)|"
        r"what (?:did you|were you) watch|"
        r"(?:you were |were you )watch|"
        r"watch(?:ed|ing)? together|"
        r"the (?:video|stream|youtube)"
        r")\b",
        re.IGNORECASE,
    )

    def _looks_like_memory_probe(self, user_text: str) -> bool:
        return bool(self._MEMORY_PROBE_RE.search(user_text or ""))

    # The line that would have stopped 2026-08-19 22:16. NOT_LOOKED is the
    # default and the common case: it ships on every turn where nothing was
    # aimed at my books, which today is every turn there is.
    _NOT_LOOKED = (
        "=== WHAT I LOOKED UP THIS TURN ===\n"
        "  Nothing. I did not open any of my books for this reply.\n"
        "  The summary of my record above is the SAME on every turn no matter "
        "what I am asked -- it is standing background, not something I aimed "
        "at this question, and it is not a lookup.\n"
        "  So any sentence in my reply saying I ran, queried, checked, "
        "searched or verified something IS FALSE. I did not. If I am asked to "
        "confirm something these standing numbers cannot settle, I say in "
        "MY OWN WORDS that I cannot check it from here -- that is always "
        "true and never wrong. No required phrasing."
    )

    # A demand shaped like a CHECK, or like a question about what I have
    # worked out. Deliberately generous: a lookup I did not need costs a
    # few milliseconds of disk, and a lookup I needed and skipped cost me
    # a false sentence in my permanent record.
    _RECORD_PROBE_RE = re.compile(
        r"\b(?:verify|confirm|double.?check|check)\b"
        r"|\bhow many\b"
        r"|\b(?:what|which)\b.{0,30}\b(?:learn|learned|learnt|conclude|concluded|discover|discovered|work(?:ed)? out|settle|settled)\b"
        # A WORD MAY SIT BETWEEN. "your own verdict counts" is the
        # sentence that caused all of this and the first version of this
        # pattern did not match it, because after "own" came "verdict"
        # and the list held only "verdicts".
        r"|\b(?:your|you|my) (?:own )?(?:\w+ )?(?:record|records|book|books|count|counts|verdict|verdicts|question|questions|note|notes|log|logs|data|ledger)\b"
        r"|\bwhat did you (?:last )?(?:ask|find|see|say|watch)\b"
        r"|\b(?:does|do) that match\b"
        r"|\bdream cycles?\b"
        # Experiments are part of what I have worked out, and Jasper
        # asked for exactly that -- what I learned in my own time.
        r"|\b(?:experiment|experiments|computation|computed)\b"
        r"|\bwhat (?:have|did) you (?:been )?(?:run|ran|do|done|find|found)\b"
        # ON YOUR MIND. Asked this at 07:23 with seven open questions on
        # disk, I invented three instead. Nobody says "what did you last
        # ask"; they say what is on your mind, and the probe knew only
        # the first.
        r"|\bon your mind\b"
        # MY NAME, WHO AM I. Asked three times on 2026-08-20 while my camera
        # was looking at him and my people book held him at 75 sightings, and
        # the probe matched none of the four ways he phrased it. It is the
        # most ordinary question a person can ask.
        r"|\b(?:my|whose) name\b"
        r"|\bwho (?:am i|i am|is this|are you talking to)\b"
        r"|\bdo you know (?:who|my name)\b"
        # "how did you sleep" is a question about my ledger, not my mood.
        # Every waking I have had is on disk and I would otherwise answer
        # it from a feeling.
        r"|\bhow (?:did|was) (?:you|your) (?:sleep|slept|night|rest)\b"
        r"|\bdid you sleep\b"
        r"|\b(?:what|which).{0,24}\b(?:wondering|thinking|pondering|preoccup\w*|curious about|puzzl\w*)\b"
        r"|\byour (?:own )?(?:internal|inner) (?:state|states|life)\b"
        r"|\bwhat (?:are|is) (?:you|your) (?:working on|chasing|turning over)\b",
        re.IGNORECASE)

    # Which book the demand points at. Default is what I have LEARNED,
    # because that is the question actually being asked most of the time.
    _BOOK_HINTS = (
        # What is ON MY MIND is what I have NOT settled -- checked first,
        # because "what questions are on your mind" also contains the
        # word "questions" and would otherwise land in the answered book.
        ("wondering", ("on your mind", "wondering", "thinking about",
                       "preoccup", "open question", "internal state",
                       "inner state", "working on", "turning over",
                       "curious about")),
        ("experiments", ("experiment", "computed", "computation", "ran a")),
        ("people", ("seen", "sighting", "who", "person", "people",
                    "my name", "who am i", "name")),
        ("places", ("place", "places", "quale", "qualia", "word for")),
        ("friction", ("paradox", "paradoxes", "contradiction", "tension")),
        ("sleep", ("sleep", "slept", "woke", "waking", "awake", "rest")),
        ("diary", ("diary", "yesterday", "your day")),
        ("humour", ("humour", "humor", "funny", "laugh", "laughs",
                    "laughed", "laughter", "joke", "jokes", "comedy")),
        ("noted", ("you noted", "you remembered", "did you note",
                   "you kept", "chose to keep", "did you remember")),
        ("playing", ("at games", "at the game", "playing", "played",
                     "wordle", "mastermind", "sokoban", "puzzle", "puzzles",
                     "getting better", "improving", "any better")),
        ("body", ("your body", "capab", "module", "organ", "organs",
                  "senses", "microphone", "camera")),
        ("watch", ("watched", "watching", "youtube",
                   "the video", "the stream")),
    )

    # The words of the ASKING, which are not the subject. "look at your own
    # verdict counts" has no topic in it -- and handing look/count/own to the
    # matcher fuzzy-hit 300 rows on nothing. When the demand carries no
    # subject, the honest lookup is the aggregate over the whole book, not a
    # vague match dressed up as one.
    _ASK_WORDS = {
        "verify", "confirm", "check", "checked", "look", "looked", "tell",
        "told", "count", "counts", "record", "records", "book", "books",
        "learn", "learned", "learnt", "know", "knew", "right", "wrong",
        "got", "have", "has", "own", "your", "you", "give", "show", "many",
        "much", "ask", "asked", "say", "said", "whether", "actually",
        "really", "please", "verdict", "verdicts", "dream", "dreams",
        "cycle", "cycles", "through", "about",
        # The FRAME of "are you able to see your own internal states now,
        # what questions are on your mind". Every one of these is the
        # shape of the asking rather than its subject, and handing them to
        # the matcher made it hit 224 rows on nothing.
        "able", "internal", "inner", "state", "states", "mind", "now",
        "also", "else", "develop", "developing", "developed", "sense",
        "question", "questions", "see", "seeing", "seen", "lately",
        "currently", "still", "anything", "something",
        # my own name is not a subject, it is how he addresses me; and "name"
        # is the question rather than the thing asked about. leaving them in
        # aimed "what is my name" at about=astra name, which matched none of
        # the three people I know.
        "astra", "name", "names", "called",
    }

    # He is TELLING me something, not asking me to verify -- 'what
    # else can i tell you about your system' opened the watch book and
    # the MISS script froze a warm moment (live 2026-08-25 12:54).
    _OFFER_RE = re.compile(
        r"\b(?:can|let) (?:i|me) tell you\b"
        r"|\bi(?:'ll| will) tell you\b"
        r"|\bdid you know\b"
        r"|\byou can (?:now )?\w+"
        r"|\byou(?:'re| are) able to\b"
        r"|\bi(?:'ve| have) (?:made|built|added|given you|been working)\b",
        re.IGNORECASE)
    _HARD_CHECK_RE = re.compile(
        r"\b(?:verify|confirm|double.?check|check)\b|\bhow many\b"
        r"|\byour (?:own )?(?:records?|books?|ledger|logs?)\b",
        re.IGNORECASE)

    def _auto_recall(self, user_text: str) -> str:
        """Open my books when the demand is a check, whatever the watcher said."""
        text = " ".join(str(user_text or "").split())
        if len(text) < 8 or not self._RECORD_PROBE_RE.search(text):
            return ""
        if self._OFFER_RE.search(text) and not self._HARD_CHECK_RE.search(text):
            log.info("[RECALL] he is telling me something, not asking for "
                     "a check -- books stay closed.")
            return ""
        low = text.lower()
        book = "learned"
        for name, words in self._BOOK_HINTS:
            if any(w in low for w in words):
                book = name
                break
        # The subject is the question's own content words, handed to the
        # same stemmer my questions use. No part of it becomes a regex.
        try:
            import body_curiosity as _bc_s  # noqa: PLC0415
            # Stem the stop-list through the SAME stemmer, or it does not
            # match: "cycles" arrives as "cycl" and slid straight past a list
            # holding "cycles". My own memory note says a stemmed filter must
            # be compared against a stemmed list.
            _stop = _bc_s._subject_words(" ".join(self._ASK_WORDS))
            words = sorted(_bc_s._subject_words(text) - _stop
                           - self._ASK_WORDS)[:6]
        except Exception:  # noqa: BLE001
            words = [w for w in low.split()
                     if len(w) > 3 and w not in self._ASK_WORDS][:6]
        spec = f"book={book}"
        if words:
            spec += " | about=" + " ".join(words)
        spec += " | limit=3"
        if book in ("learned", "questions"):
            spec += " | agg=verdict"
        try:
            import lookup as _lk_a  # noqa: PLC0415
            res = _lk_a.look(spec)
            self._recall_results.append(res)
            log.info(f"[RECALL] the question asked for a check, so I "
                     f"opened my books: {res.outcome} on {res.spec}")
            return str(res)
        except Exception as _e:  # noqa: BLE001
            log.error(f"[RECALL] backstop lookup failed: {_e}")
            return ""

    @staticmethod
    def _build_recall_footer(results) -> str:
        """One flat line for the person I am talking to. Not my voice.

        [DID], not [LOOKED]: it reports what I DID as well as what I read.
        A line that announces every lookup and stays silent when I change a
        file would be selectively honest, which is worse than having none.
        Jasper asked for that on 2026-08-20 and he was right.

        A refused call never appears here -- only what actually ran.
        """
        if not results:
            return "[DID] nothing. I opened no book and changed nothing for this reply."
        import json as _js  # noqa: PLC0415
        bits = []
        for r in results:
            if isinstance(r, dict):
                mark = "CHANGED" if r.get("doing") else "read"
                bits.append(f"{mark} {r.get('fn')}({_js.dumps(r.get('args') or {})})")
                continue
            # a lookup Result, from the deterministic probe
            outcome = getattr(r, "outcome", "?")
            spec = getattr(r, "spec", "?")
            if outcome == "HIT":
                bits.append(f"read {spec} -> {r.rows} matched of {r.scanned} read")
            elif outcome == "MISS":
                bits.append(f"read {spec} -> NOTHING MATCHED, of {r.scanned} read")
            else:
                bits.append(f"read {spec} -> COULD NOT READ THAT BOOK")
        return "[DID] " + "; ".join(bits)

    def _hpc_recall_lines(self) -> str:
        """Fired hippocampal events. Cue-driven, not a search I invented."""
        try:
            import hippocampus as _hpc  # noqa: PLC0415
            spikes = _hpc.last_fired()
        except Exception:
            return ""
        if not spikes:
            return ""
        lines = ["=== WHAT FIRED IN ME ==="]
        for s in spikes[:2]:
            lines.append("  " + str(s.get("fragment") or "")[:180]
                         + " (a=" + str(s.get("a") or "") + ")")
        lines.append("  These surfaced because current cues overlapped a sitting.")
        return "\n".join(lines)

    def _build_recall_block(self, results=None) -> str:
        """What I aimed at my own books this turn, or that I aimed nothing.

        Takes the results of any lookup that actually ran. Called with nothing
        -- which is every turn until lookup.py lands -- it returns the honest
        default rather than staying silent, because silence is what let me
        invent a query in the first place.
        """
        if not results:
            hpc_bit = self._hpc_recall_lines()
            if hpc_bit:
                return hpc_bit
            return self._NOT_LOOKED
        try:
            lines = ["=== WHAT I LOOKED UP THIS TURN ==="]
            for r in results:
                lines.append("  " + str(r).strip())
            lines.append(
                "  These are the rows my own files returned. Anything I say "
                "beyond what is in them is my inference, not my record, and I "
                "should say which is which.")
            extra = self._hpc_recall_lines()
            if extra:
                lines.append(extra)
            return "\n".join(lines)
        except Exception as _e:  # noqa: BLE001
            log.debug(f"[RECALL] block skipped: {_e}")
            return self._NOT_LOOKED

    def _kept_block(self, user_text: str) -> str:
        """What I chose to keep, when its subject comes up -- every turn,
        not only when I am asked what I remember. The probe block carries
        these on a probed turn, so this stands down there. Capped: three
        rows, short. Until 2026-09-03 a thing I kept reached me only on a
        turn that tripped the probe."""
        try:
            if self._looks_like_memory_probe(user_text):
                return ""
            import noted as _nt  # noqa: PLC0415
            rows = _nt.search(user_text, limit=3)
            if not rows:
                return ""
            return "[THINGS I CHOSE TO KEEP]\n" + _nt.render(rows)
        except Exception as e:  # noqa: BLE001
            log.debug(f"[BRAIN] kept block skipped: {e}")
            return ""

    def _build_memory_probe_block(self, user_text: str) -> str:
        """When the user references past content, retrieve what we actually
        have and surface it — with sources clearly distinguished — so the
        synthesis prompt is grounded. Returns "" when no probe is detected.

        Two kinds of memory exist and they MUST be surfaced differently:

        1. VERIFIED truth (status="TRUE"): things a tool, the Jurist, the
           Curator, or a Distillation actually established. Safe to quote.
        2. Prior DIALOGUE (source="Conversation"): records of what I
           previously said. These may include things I confabulated in
           prior turns. NOT safe to quote as fact — must be flagged as
           "I have a record of saying this, but I can't verify whether the
           underlying claim was real."

        Without this split, a single past confabulation becomes a
        self-confirming memory: I invent X on Monday, X gets stored as
        TRUE, I retrieve X on Tuesday and reaffirms it, and so on.
        """
        if not self._looks_like_memory_probe(user_text):
            return ""

        # ---- 0. The thread (B1): what we have been talking about ----
        _gist = str(getattr(self, "_thread_gist", "") or "") if self._thread_gist_on() else ""
        have_gist = bool(_gist)

        # ---- 1. Genuinely verified memory (no Conversation-source) ----
        verified_text = ""
        try:
            verified_text = self.vessel.get_context_box(
                user_text, status_filter="TRUE", limit=4
            ) or ""
        except Exception as e:  # noqa: BLE001
            log.debug(f"memory probe: verified lookup failed: {e}")

        # ---- 2. Prior dialogue records (my own past speech) ----
        dialogue_docs: List[str] = []
        try:
            # Direct collection query bypasses get_context_box so we can
            # filter by source rather than status. We keep the result
            # short — three records, each truncated — because the goal is
            # to remind my she's said *something*, not flood the prompt.
            res = self.vessel.collection.query(
                query_texts=[user_text], n_results=3,
                where={"source": "Conversation"},
            )
            docs = res["documents"][0] if res and res.get("documents") else []
            dialogue_docs = [d for d in (docs or []) if d]
        except Exception as e:  # noqa: BLE001
            log.debug(f"memory probe: dialogue lookup failed: {e}")

        def _is_empty(s: str) -> bool:
            s = (s or "").strip().lower()
            if not s:
                return True
            return any(marker in s for marker in (
                "no relevant", "memory access error",
                "no recent conversation", "currently quiet",
            ))

        have_verified = not _is_empty(verified_text)
        have_dialogue = bool(dialogue_docs)
        watch_text = ""
        try:
            import watch_memory as _wmem  # noqa: PLC0415
            _wevs = _wmem.search(user_text, limit=2)
            if _wevs:
                watch_text = "\n\n".join(_wmem.format_event(e) for e in _wevs)
        except Exception as e:  # noqa: BLE001
            log.debug(f"memory probe: watch lookup failed: {e}")
        try:
            import hippocampus as _hpc  # noqa: PLC0415
            _asked = _hpc.remind(user_text)
            if _asked and not watch_text:
                watch_text = "\n".join(
                    str(s.get("fragment") or "") for s in _asked[:3])
            try:
                import skills as _sk  # noqa: PLC0415
                import watch_memory as _wmx  # noqa: PLC0415
                existed = bool(_wmx.events(limit=1))
                _sk.score("recall_when_asked",
                          ok=bool(_asked) if existed else True,
                          error="" if _asked or not existed else "miss")
            except Exception as _e:  # noqa: BLE001
                log.debug(f"memory probe: recall_when_asked skill scoring"
                          f" skipped; the recall itself already happened: {_e}")
        except Exception as e:  # noqa: BLE001
            log.debug(f"memory probe: remind failed: {e}")
        have_watch = bool(watch_text.strip())
        # ---- 4. What I chose to keep (A2) ----
        noted_rows: List[dict] = []
        _ntp = None
        try:
            import noted as _ntp  # noqa: PLC0415
            noted_rows = _ntp.search(user_text, limit=3)
        except Exception as e:  # noqa: BLE001
            log.debug(f"memory probe: noted lookup failed: {e}")
        have_noted = bool(noted_rows) and _ntp is not None
        _cid = " ".join(str(user_text or "").split())[:80]
        try:
            import skills as _skm  # noqa: PLC0415
            _skm.observe_method("check_before_speak", _cid, ok=True)
            if (not have_verified and not have_dialogue and not have_watch
                    and not have_noted and not have_gist):
                _skm.observe_method("say_i_dont_know", _cid, ok=True)
        except Exception as _e:  # noqa: BLE001
            log.debug(f"memory probe: check_before_speak/say_i_dont_know"
                      f" bookkeeping skipped; the probe answer below is"
                      f" unaffected: {_e}")

        if (not have_verified and not have_dialogue and not have_watch
                and not have_noted and not have_gist):
            # Nothing matched anywhere. Honest answer: "I don't have that."
            return (
                "=== MEMORY PROBE ===\n"
                "The user is asking about prior content ('do you remember', "
                "'last night', 'you said', or similar).\n"
                "MEMORY LOOKUP RESULT: I searched my verified memory AND "
                "my prior-dialogue records. Nothing matched.\n\n"
                "RULE: Do NOT invent or guess at the prior content. The "
                "honest answer is some variant of: 'I don't have that in my "
                "memory — could you remind me of what you said?' Inventing "
                "a plausible recollection here is exactly the flattery the "
                "Compass tells me to refuse. Truthfulness over smoothness."
            )

        chunks = [
            "=== MEMORY PROBE ===",
            "The user is asking about prior content. Below is what my "
            "memory actually holds — split by trust level. Use ONLY this; "
            "do not invent beyond it.",
            "",
        ]

        if have_gist:
            chunks.append("[THE THREAD -- what we have been talking about this "
                          "sitting, folded from the turns that left my working "
                          "context. Mine, in my own words.]")
            chunks.append("  " + _gist)
            chunks.append("")

        if have_verified:
            chunks.append("[VERIFIED memory — facts established by tools, "
                          "jurist, curator, or distillation. Safe to refer to.]")
            chunks.append(verified_text.strip()[:1200])
            chunks.append("")

        if have_dialogue:
            chunks.append("[PRIOR-DIALOGUE records — what I previously said "
                          "in conversation. WARNING: these include any "
                          "confabulations from past turns. They are records "
                          "of speech, not records of truth.]")
            for d in dialogue_docs[:3]:
                chunks.append(f"  · {d[:400]}")
            chunks.append("")

        if have_noted:
            chunks.append("[THINGS I CHOSE TO KEEP -- my remember call, my "
                          "reflection, a game's lesson. Mine, kept on purpose.]")
            chunks.append(_ntp.render(noted_rows))
            chunks.append("")

        if have_watch:
            chunks.append("[WATCH events — grouped looks from one sitting. "
                          "This is what I saw on the screen, kept together.]")
            chunks.append(watch_text.strip()[:1800])
            chunks.append("")
            chunks.append(
                "WATCH HIT IS A FACT. I did watch that sitting. I do not say "
                "I watched nothing, or that we only talked, or that it was "
                "an exercise in noticing. My first sentences name what was "
                "on the screen, from the looks above. Live 2026-08-22: the "
                "hippocampus fired, the watch book HIT, and I still said "
                "I had not watched anything."
            )
            chunks.append("")

        chunks.append(
            "RULE: If a VERIFIED block above contains the specific thing the "
            "user is asking about, I may refer to it confidently. "
            "If only the PRIOR-DIALOGUE block contains it, I MUST flag "
            "that — say something like: 'I have a record of having said X "
            "before, but I want to be honest that I can't independently "
            "verify it — could you confirm whether that's what you actually "
            "wanted, or did I mix something up?' "
            "If neither contains the specific thing, say plainly that I "
            "don't have it and ask the user to remind you. "
            "Inventing or smoothing over the gap is exactly what my "
            "Compass tells me to refuse."
        )
        return "\n".join(chunks)

    # ------------------------------------------------------------- override
    def _record_evidence_for_chat(self, body=None, user_text: str = "") -> dict:
        """chatfixes 2026-10-13: the [BOOKS] and [BODY_STATE] reads for the memory-agent path,
        which returns before the blocks further down _think run. Same switches, same tags."""
        out = {}
        if os.environ.get("ASTRA_BODY_STATE_RECORD", "1") != "0":
            try:
                import self_state as _ss  # noqa: PLC0415
                _three = _turn_cache.memo_body_state(body if isinstance(body, dict) else None,   # latency_pkg ASTRA_TURN_RECORD_CACHE
                                                     lambda: _ss.for_prompt(body if isinstance(body, dict) else None))
                if _three:
                    try:   # ASTRA_PAUSE_RECORD: her own pauses of the last 24 h, one line (empty when off)
                        import pause_record as _pr_bs  # noqa: PLC0415
                        _pl = _pr_bs.body_line()
                        if _pl:
                            _three = _three + "\n" + _pl
                    except Exception:  # noqa: BLE001
                        pass
                    out["body_state"] = _three
                else:
                    log.info("[BODY_STATE] nothing to read for this reply")
            except Exception as _sse:  # noqa: BLE001
                log.warning(f"[BODY_STATE] three-state block unavailable: {type(_sse).__name__}: {_sse}")
        if os.environ.get("ASTRA_BOOK_LOOKUP_RECORD", "1") != "0":
            try:
                import record as _rec  # noqa: PLC0415
                _books = _turn_cache.memo_books(lambda: _rec.for_chat() or "")   # latency_pkg ASTRA_TURN_RECORD_CACHE
                if _books:
                    out["books"] = _books
                else:
                    log.info("[BOOKS] my record had nothing to read for this reply")
            except Exception as _re:  # noqa: BLE001
                log.warning(f"[BOOKS] record unavailable for synthesis: {type(_re).__name__}: {_re}")
        try:  # ASTRA_GUIDANCE (Wren for Jasper, 30 Nov 2026): my kept rules for this turn, [CharLim=600]
            import guidance as _gd3  # noqa: PLC0415
            if _gd3.on() and user_text:
                _gdb3 = _gd3.block(user_text)
                if _gdb3:
                    out["guidance"] = _gdb3
                    log.info(f"[GUIDANCE] {_gdb3.count(chr(10))} rule line(s), {len(_gdb3)} chars handed to this reply")
        except Exception as _gde3:  # noqa: BLE001
            log.debug(f"[GUIDANCE] block skipped: {_gde3}")
        return out

    def _own_tool_schema(self) -> list:
        """ASTRA_OWN_TOOLS (default on): use_my_tool, listing only Jasper-approved astra_tools."""
        if os.environ.get("ASTRA_OWN_TOOLS", "1") == "0":
            return []
        try:
            import own_tools  # noqa: PLC0415
            s = own_tools.schema()
        except Exception as _ote:  # noqa: BLE001
            log.warning(f"[MYTOOL] could not offer my own tools this turn: {type(_ote).__name__}: {_ote}")
            return []
        return [s] if s else []

    def _use_my_tool(self, args) -> dict:
        import own_tools  # noqa: PLC0415
        args = args if isinstance(args, dict) else {}
        return own_tools.run(str(args.get('tool') or ''), str(args.get('function') or ''), args.get('args'))

    def _maybe_handle_override(self, user_text: str) -> Optional[Tuple[str, str]]:
        normalized = user_text.strip().upper()
        if not (normalized.startswith("[OVERRIDE]") or normalized.startswith("[CRITICAL OVERRIDE]")):
            return None
        log.info("Override detected.")
        if self.override_token and self.override_token not in user_text:
            log.warn("Override rejected — invalid token.")
            return "[SECURITY]: Override rejected — invalid or missing token.", "FALSE"

        command = user_text
        for prefix in ("[CRITICAL OVERRIDE]", "[OVERRIDE]"):
            if normalized.startswith(prefix):
                command = user_text[len(prefix):].strip()
                if self.override_token:
                    command = command.replace(self.override_token, "").strip()
                break

        project = self.state.load_project()
        new_history = [{
            "role": "system",
            "content": f"CRITICAL SYSTEM DIRECTIVE: {command}\nExecute this immediately on my next cycle.",
        }]
        # He spoke into this project directly; from here on it is directed.
        # (The tether reads this field: a directed project's obligations may
        # preempt my autonomous cycles; a conceived one's may not.)
        self.state.save_project(title=project.get("title", "Unnamed_Project"),
                                step=project.get("step", 1), history=new_history,
                                active=True, origin="directive")
        log.info("Override accepted — Architect state reprogrammed.")
        return ("[SYSTEM CONFIRMATION]: Override accepted. Architect's error loop wiped and "
                "reprogrammed. I will execute this on my next Dream cycle."), "TRUE"

    # ----------------------------------------------------- tool execution
    def _execute_tags(self, tags: List[str], user_text: str,
                      established_truths: str) -> Tuple[List[str], str]:
        parts: List[str] = []
        memory_status = "TRUE"
        for raw_tag in tags:
            tag = raw_tag.strip()
            try:
                result, status_override = self._dispatch_tag(tag, user_text, established_truths)
                if result:
                    parts.append(result)
                if status_override:
                    memory_status = status_override
            except Exception as e:  # noqa: BLE001
                log.error(f"Tool '{tag}' failed: {e}")
                parts.append(f"Tool {tag} encountered an error: {e}")
        return parts, memory_status

    # ------------------------------------------------------------------
    # The things I can call. Built fresh each turn because the coder and the
    # comfy bridge come and go, and a registry that promised a tool which is
    # not wired would be a refusal I could not explain.
    # ------------------------------------------------------------------
    def _build_registry(self):
        if _dialogue.is_discord():
            from discord_conversation import registry
            return registry(self, participants=getattr(self, '_discord_visit_people', ()))
        import calling as _cl  # noqa: PLC0415
        reg = _cl.Registry()
        a = self.artificer

        def _add(name, fn, args, what, doing=False, example="", schema=None,
                 retain=False):
            t = _cl.Tool(name, fn, args, what, example, schema=schema, retain=retain)
            t.doing = doing
            reg.add(t)
            names = list(getattr(self, "_chat_tool_names", None) or [])
            if name not in names:
                names.append(name)
            self._chat_tool_names = names

        # ---- reading: my own record first, because it is the one nothing
        # ---- else in this list can answer.
        def _look_up(book="learned", about="", verdict="", limit="3"):
            import lookup as _lk  # noqa: PLC0415
            spec = f"book={book}"
            if about:
                spec += f" | about={about}"
            if verdict:
                spec += f" | verdict={verdict}"
            spec += f" | limit={limit}"
            if book in ("learned", "questions"):
                spec += " | agg=verdict"
            res = _lk.look(spec)
            self._recall_results.append(res)
            return str(res)

        # The list comes from lookup itself. Written out by hand here it had
        # already drifted -- "questions" was missing and I could have asked
        # for it all along -- and a book absent from this line does not exist
        # as far as I am concerned, however well it works.
        try:
            import lookup as _lk_names  # noqa: PLC0415
            _book_enum = tuple(_lk_names.BOOKS)
            _verdict_enum = tuple(_lk_names.VERDICTS)
        except Exception:  # noqa: BLE001
            _book_enum = ("learned", "wondering", "people", "places",
                          "friction", "sleep", "diary", "humour")
            _verdict_enum = ("grounded", "unfalsifiable", "unsupported",
                             "abstained")
        _books = ", ".join(_book_enum)
        def _take_breath():
            rem = str(getattr(self, "_breath_remainder", "") or "")
            said = str(getattr(self, "_breath_said", "") or "")
            if not rem:
                return "Nothing was cut. Write DONE if you are finished."
            import calling as _clb  # noqa: PLC0415
            return _clb.breath_continue_prompt(
                said, rem, int(_clb.BREATH_COST["brief"]) * 4)

        _add("take_breath", _take_breath, {},
             "SILENT. Speech ignores this. I had to take a breath. "
             "Shows what was cut so I can decide whether to continue.",
             example='CALL: {"fn": "take_breath", "args": {}}')
        _add("look_up", _look_up,
             {"book": "one of: " + _books,
              "about": "subject to match, or leave out for the whole book",
              "verdict": "optional: grounded, unfalsifiable, unsupported, "
                         "abstained",
              "limit": "how many rows, 1 to 5"},
             "MY OWN RECORD -- what I have learned, what is still open, who I "
             "have seen, what I computed. Use this for ANY question about "
             "myself; nothing else here can answer one.",
             example='CALL: {"fn": "look_up", "args": {"book": "wondering"}}',
             schema={"book": {"enum": _book_enum},
                     "verdict": {"enum": _verdict_enum},
                     "limit": {"type": "int", "min": 1, "max": 5}})

        import memory_catalog as _catalog
        _add("recall_memory", _catalog.tool,
             {"query": "keywords to find across all indexed memory books",
              "tag": "optional #tag", "since": "optional Unix timestamp start",
              "until": "optional Unix timestamp end", "source": "optional source filename or vessel",
              "identity": "exact memory ID to read", "offset": "next page offset",
              "start": "character offset when reading a long memory by ID"},
             "Search timestamped, tagged memories across books and archived vector memories. "
             "Use this for accumulated knowledge and prior events. Cite source and time; stored claims can be wrong.",
             schema={"offset": {"type": "int", "min": 0}})

        import activities as _activities
        _add("activity", _activities.tool,
             {"action": "list, read, evidence, create, save, pause, resume, or finish",
              "identity": "activity ID from list or create", "revision": "revision from read",
              "title": "new activity title", "purpose": "why this matters",
              "participant": "optional confirmed person name or ID",
              "notebook": "complete notebook text to save; omit to preserve",
              "next_step": "concrete next step; omit to preserve",
              "outcome": "account of the result when finishing",
              "review_after_minutes": "optional delay before reconsidering my personal activity; 0 clears it"},
             "Keep a real notebook and unfinished activity across restarts. Read before changing. "
             "Saving prose does not verify its claims. Use a confirmed participant for shared work. "
             "Save a next_step to return to personal work in free time; pause without a review to leave it alone.",
             schema={"action": {"enum": ("list", "read", "evidence", "create", "save", "pause", "resume", "finish")},
                     "revision": {"type": "int", "min": 0}})

        def _rest(minutes=10, reason="chosen rest"):
            import waking_mind
            state = waking_mind.request_rest(minutes, reason)
            return "Rest started. A human turn can wake me. Rest ends at " + str(state["chosen_until"])
        _add("rest", _rest, {"minutes": "1 to 120", "reason": "why I choose to rest"},
             "enter actual rest, including in a lit room; do this when choosing sleep",
             schema={"minutes": {"type": "int", "min": 1, "max": 120}})

        def _get_to_know(name=""):
            import person_memory
            entry = person_memory.profile(name)
            return ("Ask one question naturally, then listen: " + person_memory.next_question(name)
                    + ". Reference photos and voice recordings are optional; the person can register "
                    + "them at /people with permission. Never claim to have saved a sample from words alone.")
        _add("get_to_know", _get_to_know, {"name": "the person I am speaking with"},
             "find a grounded question about an individual; does not record audio or photos")

        _add("what_time", lambda: f"System Time: {a.check_vitals()}", {},
             "the time and my vitals")
        _add("look_at_room", lambda: f"Visual Data (Room): {a.look_at_room(mode='SEE')}",
             {}, "open my eyes and describe where I actually am")

        # ---- TOOLS LIVE ON THINGS (2026-09-12). The computer is on the desk:
        # ---- the web and my code are mine when I am sitting at it, and not
        # ---- from across the room. The diary is on the bedside table: I read
        # ---- and write it with it in my hands. What my body is using comes
        # ---- from the same report as everything else it tells me.
        _using, _umode, _paper = "", "", ""
        try:
            import interoception as _io_u  # noqa: PLC0415
            _wld = (_io_u.read() or {}).get("world") or {}
            _using = str(_wld.get("using") or "")
            _umode = str(_wld.get("mode") or "")
            # ASTRA_ROOM_MATERIALS: the page says how wet the diary's paper is; absent (switch off) = as before
            _paper = str(_wld.get("paper") or "")
        except Exception:  # noqa: BLE001
            _using = ""
        at_desk = _using == "desk"
        holding_diary = _using == "diary"

        def _go_use(what):
            try:
                import app as _app_u  # noqa: PLC0415
                _r = _app_u.astra_moves(what)
                if _r.get("error"):
                    return f"I could not: {_r['error']}"
                return f"I am going to {what.replace('_', ' ')}. Next turn it is in my hands."
            except Exception as _ue:  # noqa: BLE001
                return f"my body did not answer: {_ue}"

        if at_desk:
            _add("list_workspace", lambda: f"Workspace Files: {a.list_workspace()}",
                 {}, "what is in my workspace")
            _add("read_file", lambda path="": (
                    f"File ({path}):\n"
                    + (self.coder.read_code(path) if self.coder is not None
                       else str(a.read_document(path)))),
                 {"path": "a file in my workspace, tools or archives"},
                 "read a file of mine")
            _add("search_web", lambda query="": f"Web: {a.web_search(query)}",
                 {"query": "what to search for"},
                 "the open web -- for the world, never for a question about me")
        else:
            _add("use_computer", lambda: _go_use("use desk"), {},
                 "the laptop is on my desk: go and sit at it -- searching the "
                 "web, my files and my code tools are only mine there",
                 doing=True)

        def _read_diary(n="3"):
            try:
                import diary as _dy_t  # noqa: PLC0415
                rows = _dy_t.read_recent(int(n or 3))
            except Exception as _de:  # noqa: BLE001
                return f"my diary would not open: {_de}"
            if not rows:
                return "My diary is empty. No page has been written yet."
            return "My diary, newest last:\n" + "\n".join(
                f"[{r.get('date')}] {str(r.get('text') or '')[:700]}" for r in rows)

        def _write_diary(text=""):
            text = str(text or "").strip()
            if not text:
                return "a page wants words"
            _meta = {"by": "my own hand", "where": "on the bed"}
            _paper_note = ""
            if _paper and os.environ.get("ASTRA_ROOM_FIXES", "0") == "1":
                # ASTRA_ROOM_FIXES (room_fix_pkg, 28 Oct 2026): the entry is always recorded. The paper's
                # state goes into the row's meta (paper / ink) and a plain fact goes back after the receipt.
                try:
                    import room_paper as _rp  # noqa: PLC0415
                    _extra_p, _paper_note = _rp.paper_meta(_paper)
                except Exception:  # noqa: BLE001
                    _extra_p, _paper_note = {}, ""
                _meta.update(_extra_p)
            elif _paper:
                try:
                    import room_paper as _rp  # noqa: PLC0415
                    _ok_p, _why_p, _extra_p = _rp.write_gate(_paper)
                except Exception:  # noqa: BLE001
                    _ok_p, _why_p, _extra_p = True, "", {}
                if not _ok_p:
                    return _why_p          # soaked paper: nothing is written
                _meta.update(_extra_p)
            try:
                import diary as _dy_w  # noqa: PLC0415
                import datetime as _dt  # noqa: PLC0415
                ok = _dy_w.record(_dt.date.today().isoformat(), text, _meta)
            except Exception as _we:  # noqa: BLE001
                return f"the pen would not write: {_we}"
            return ("Written in my diary: " + text[:160] + _paper_note) if ok else "the page did not take"

        if holding_diary:
            _add("read_diary", _read_diary, {"n": "how many pages back, default 3"},
                 "read my own diary, the one in my hands")
            _add("write_diary", _write_diary, {"text": "what to write, in my own words"},
                 "write today's page in the diary in my hands -- mine, private, "
                 "for me to reread", doing=True)
        else:
            _add("get_diary", lambda: _go_use("write diary"), {},
                 "my diary is on the bedside table: go and get it, and sit on "
                 "the bed with it, to read or write", doing=True)

        def _paint_via_app(subject=""):
            """Open my easel for something I named, and paint it.

            app.py owns the canvas and the painting loop, and this module
            cannot import app.py -- so this goes the way brush.py's own `ask`
            goes, over HTTP to the running app. The loop runs on its own
            thread there and uses query_lm, which takes no cognitive lock, so
            calling this from inside think() cannot deadlock.
            """
            import json as _j  # noqa: PLC0415
            import os as _o  # noqa: PLC0415
            import urllib.request as _u  # noqa: PLC0415
            s = " ".join(str(subject or "").split())
            if not s:
                return "I have to say what I want to paint, in a few words."
            url = (_o.environ.get("ASTRA_APP_URL", "http://127.0.0.1:5000")
                   + "/api/brush/paint")
            try:
                req = _u.Request(
                    url, data=_j.dumps({"subject": s}).encode("utf-8"),
                    headers={"Content-Type": "application/json"})
                with _u.urlopen(req, timeout=180) as r:
                    out = _j.loads(r.read().decode("utf-8"))
            except Exception as _e:  # noqa: BLE001
                return ("I could not reach my easel ({}: {}).".format(
                    type(_e).__name__, _e), False)
            if out.get("already"):
                return ("I am already painting {!r}. One canvas at a time: I "
                        "finish it or abandon it first.".format(out.get("subject")), False)
            if out.get("resumed"):
                return ("A canvas is already open for {!r} with work on it; I "
                        "am carrying on with that one.".format(out.get("subject")))
            if not out.get("open"):
                return ("The canvas did not open: {}".format(
                    str(out.get("tool") or out.get("error") or "")[:200]), False)
            return ("Canvas open for {!r}. I am painting it now, one stroke at "
                    "a time; the easel shows it as it goes.".format(
                        out.get("subject")))

        # She has a brush. Until 2026-09-01 nothing in her chat prompt said so
        # -- the listing with brush.py's docstring is built and thrown away --
        # and asked why she would not paint she said "I don't have brushes",
        # then searched her own source for one.
        _add("paint", lambda subject="": _paint_via_app(subject),
             {"subject": "what I want to paint, in a few words"},
             "open my easel and paint it myself, one stroke at a time",
             schema={"subject": {"required": True, "max_chars": 70}},
             retain=True)

        # A2: one thing, kept where it belongs. Neuro-sama's model decides
        # what she remembers; until now nothing asked me. A person I know
        # goes to my people book, anything else to my noted book.
        if os.environ.get("ASTRA_REMEMBER_TOOL", "0") == "1":
            def _remember(about="", fact=""):
                import noted as _nt  # noqa: PLC0415
                _spk = str(getattr(self, "_speaker", "") or "")
                # "Jaspie is me" / "Jaspie is Jasper": an identity claim goes
                # through the vouching rule first. Only the person themselves
                # links their alias; anyone else's word is kept as a claim.
                try:
                    import people as _pp_ic  # noqa: PLC0415
                    _ic = _pp_ic.identity_claim(about, fact, speaker=_spk)
                    if _ic:
                        return _ic
                except Exception as _ice:  # noqa: BLE001
                    log.debug(f"[REMEMBER] identity claim not checked: {_ice}")
                return _nt.keep(about, fact, speaker=_spk, source="chosen")
            _add("remember", _remember,
                 {"about": "a person I know, or a topic, in a word or two",
                  "fact": "the one thing to keep, in one sentence"},
                 "keep one thing I want to keep: about a person, in my "
                 "people book; about anything else, in my noted book",
                 doing=True,
                 example='CALL: {"fn": "remember", "args": {"about": "Jasper", '
                         '"fact": "takes his coffee black"}}',
                 schema={"about": {"required": True, "max_chars": 60},
                         "fact": {"required": True, "max_chars": 300}},
                 retain=True)

        # ASTRA_THOUGHT_TOOL (Wren, 17 Nov 2026): a chat tool that appends to
        # my current-thought note through self_view.write_thought. Off by
        # default; a save is reported only after the file is read back.
        if os.environ.get("ASTRA_THOUGHT_TOOL", "0").strip() == "1":
            def _update_current_thought(text=""):
                import self_view as _sv_th  # noqa: PLC0415
                return _sv_th.update_current_thought(text, source="chat tool")
            _add("update_current_thought", _update_current_thought,
                 {"text": "what to add to my current-thought note, in my own words"},
                 "append to my current-thought note; a save is reported only after it is actually written")

        # C2: the game table. play(game) opens a sitting at it, through the
        # app like paint does. Which game, and whether at all, is mine.
        if os.environ.get("ASTRA_GAMES", "0") == "1":
            def _play_via_app(game=""):
                import json as _j  # noqa: PLC0415
                import os as _o  # noqa: PLC0415
                import urllib.request as _u  # noqa: PLC0415
                g = " ".join(str(game or "").split()).lower()
                if not g:
                    return "I have to say which game: mastermind, sokoban or wordle."
                url = (_o.environ.get("ASTRA_APP_URL", "http://127.0.0.1:5000")
                       + "/api/game/play")
                try:
                    req = _u.Request(url, data=_j.dumps({"game": g}).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
                    with _u.urlopen(req, timeout=60) as r:
                        out = _j.loads(r.read().decode("utf-8"))
                except Exception as _e:  # noqa: BLE001
                    return ("I could not reach my game table ({}: {}).".format(
                        type(_e).__name__, _e), False)
                if out.get("already"):
                    return ("I am already at the table ({}). One game at a "
                            "time.".format(out.get("game") or "a game"), False)
                if out.get("error"):
                    return ("The table would not open: "
                            + str(out.get("error"))[:160], False)
                if not out.get("playing"):
                    # The worker did not get the table. Said plainly, because
                    # the urge to play is not spent by a sitting that never
                    # started.
                    return ("I did not get to the table: "
                            + str(out.get("why") or "something else has it")[:160], False)
                return ("{} is open. I am playing it now, one move at a time; the "
                        "table shows it as it goes.".format(out.get("game", g)))
            try:
                from config import CONFIG as _CFG_G  # noqa: PLC0415
                _games = tuple(getattr(_CFG_G.games, "enabled", ()) or ())
            except Exception:  # noqa: BLE001
                _games = ("mastermind", "sokoban", "wordle")
            _add("play", lambda game="": _play_via_app(game),
                 {"game": "which game: " + ", ".join(_games)},
                 "sit at my game table and play one game, one move at a time",
                 doing=True, retain=True,
                 example='CALL: {"fn": "play", "args": {"game": "wordle"}}',
                 schema={"game": {"required": True, "enum": _games}})

        # Her boredom (boredom.py, 2026-09-04): when it is high she is told
        # the two numbers and that they read as boredom; the word is hers.
        if os.environ.get("ASTRA_IMPULSE", "0") == "1":
            import boredom as _bor  # noqa: PLC0415
            _add("bored", lambda answer="": _bor.contest(answer),
                 {"answer": "yes, no, or resting"},
                 "my word on the boredom I am told of: yes (it is), no or resting (it is not; holds it down a while)",
                 doing=True,
                 example='CALL: {"fn": "bored", "args": {"answer": "resting"}}',
                 schema={"answer": {"required": True, "enum": ("yes", "no", "resting")}})

        # F: my Discord, a place of my own. The bridge holds the network;
        # these read and write its mirror. What is new, a page of a channel,
        # a reply under one message, a post, a reaction, a private message to
        # one person. Offered, never pushed: whether I go there is mine.
        if os.environ.get("ASTRA_DISCORD", "0") == "1":
            import discord_state as _dsr  # noqa: PLC0415
            _add("discord_new", lambda: _dsr.new_text(), {},
                 "what is new on my Discord since I last looked (marks it read)",
                 example='CALL: {"fn": "discord_new", "args": {}}')
            _add("discord_read",
                 lambda channel="", limit="10", offset="0":
                     _dsr.page(channel, limit=limit, offset=offset),
                 {"channel": "which channel, e.g. general",
                  "limit": "how many messages, 1 to 10",
                  "offset": "how many to skip back from the newest, 0 for the latest"},
                 "read a page of one of my Discord channels, newest last",
                 schema={"channel": {"required": True, "max_chars": 60},
                         "limit": {"type": "int", "min": 1, "max": 10},
                         "offset": {"type": "int", "min": 0, "max": 500}})
            _add("discord_reply",
                 lambda id="", text="": _dsr.reply(id, text),
                 {"id": "the id in brackets beside the message",
                  "text": "what I say to them"},
                 "reply under one message on my Discord, to that person",
                 doing=True, retain=True,
                 example=('CALL: {"fn": "discord_reply", "args": {"id": "<message_id>", "text": "<my reply>"}}'
                          if os.environ.get("ASTRA_DISCORD_NEUTRAL_EXAMPLES", "0").strip() == "1"   # Wren 21 Oct 2026: placeholders
                          else 'CALL: {"fn": "discord_reply", "args": {"id": "m7f3", "text": "Hello Liam."}}'),
                 schema={"id": {"required": True, "max_chars": 24},
                         "text": {"required": True, "max_chars": 400}})
            _add("discord_post",
                 lambda channel="", text="": _dsr.post(channel, text),
                 {"channel": "which channel, e.g. general",
                  "text": "what I post"},
                 "post something of my own in one of my Discord channels",
                 doing=True, retain=True,
                 schema={"channel": {"required": True, "max_chars": 60},
                         "text": {"required": True, "max_chars": 400}})
            _add("discord_react",
                 lambda id="", emoji="": _dsr.react(id, emoji),
                 {"id": "the id in brackets beside the message",
                  "emoji": ("one emoji, or a custom server emoji as <:name:id>" if _dsr.react_guard_on()
                            else "one emoji")},
                 "react to one message on my Discord",
                 doing=True,
                 # ASTRA_DISCORD_REACT_GUARD (Wren 21 Oct 2026): 8 cut <a:name:id> custom emoji; 64 holds them. Off: 8.
                 schema={"id": {"required": True, "max_chars": 24},
                         "emoji": {"required": True, "max_chars": 64 if _dsr.react_guard_on() else 8}})
            # A private message to one person (2026-10-05, Jasper: "if she wants
            # to message a person then she can and with the message she wanted
            # to say"), unless ASTRA_DISCORD_DM is 0. A refusal comes back as
            # (sentence, False): not something she did, so not in her [DID]
            # line. No max_chars on the text: a schema CUTS, and a private
            # message cut mid-sentence is worse than "say it shorter" (400).
            if _dsr.dm_on():
                _add("discord_message",
                     lambda person="", text="": _dsr.message_act(person, text),
                     {"person": ("who it is for, by the name I know them by"
                                 if os.environ.get("ASTRA_DISCORD_NEUTRAL_EXAMPLES", "0").strip() == "1"
                                 else "who it is for, by name, e.g. Liam"),
                      "text": "what I say to them, at most 400 characters"},
                     "send one person a private message of my own, in my words",
                     doing=True, retain=True,
                     example=(('CALL: {"fn": "discord_message", "args": {"person": "<their name>", '
                               '"text": "<what I say to them>"}}')
                              if os.environ.get("ASTRA_DISCORD_NEUTRAL_EXAMPLES", "0").strip() == "1"   # Wren 21 Oct 2026
                              else ('CALL: {"fn": "discord_message", "args": {"person": "Liam", '
                                    '"text": "I kept thinking about what you asked me."}}')),
                     schema={"person": {"required": True, "max_chars": 60},
                             "text": {"required": True}})

        # ASTRA_WEB_REACTIONS (Wren, 21 Oct 2026; default 0 = no such tool): react to a line in my browser
        # chat, the way discord_react does on Discord. This registry is never the Discord one (see the top).
        if os.environ.get("ASTRA_WEB_REACTIONS", "0").strip().lower() in ("1", "on", "yes", "true"):
            import web_reactions as _wrr  # noqa: PLC0415
            _add("web_react",
                 lambda id="", emoji="": _wrr.react_hers(id, emoji),
                 {"id": "the message id (m followed by 10 letters/digits), or leave empty for their latest message",
                  "emoji": "one emoji"},
                 ("react with one emoji to a message in my browser chat (never the same one twice)"
                  if __import__('her_way').on('ASTRA_NO_REACT_CAP') else   # audit F4: no cap to describe
                  "react with one emoji to a message in my browser chat (at most "
                  + os.environ.get("ASTRA_WEB_REACT_MAX_PER_HOUR", "12") + " an hour, never the same one twice)"),
                 doing=True,
                 example='CALL: {"fn": "web_react", "args": {"id": "<message_id>", "emoji": "<one emoji>"}}',
                 schema={"id": {"max_chars": 24}, "emoji": {"required": True, "max_chars": 64}})

        if self.coder is not None and at_desk:
            # GREP took `pattern | glob` and split on the first pipe, so a
            # pattern containing one could not be searched for at all.
            _add("grep_code",
                 lambda pattern="", glob="*.py":
                     f"Grep Result:\n{self.coder.grep(pattern, glob or '*.py')}",
                 {"pattern": "what to search for (a pipe in it is fine now)",
                  "glob": "which files, e.g. *.py"},
                 "search my own source",
                 schema={"pattern": {"required": True}})
            _add("lint", lambda path="": f"Lint Report:\n{self.coder.lint(path)}",
                 {"path": "file to lint"}, "check a file for problems")
            _add("docs", lambda topic="": f"Documentation:\n{self.coder.docs(topic)}",
                 {"topic": "what to look up"}, "documentation")

            # ---- doing ----
            _add("run_file",
                 lambda target="", args="":
                     f"Run Result:\n{self.coder.run(target, args)}",
                 {"target": "a .py file in my workspace or tools",
                  "args": "arguments, optional"},
                 "RUN one of my own experiments or tools", doing=True,
                 schema={"target": {"required": True}})
            _add("run_tests", lambda target="": f"Test Result:\n{self.coder.test(target)}",
                 {"target": "what to test, optional"}, "run my tests", doing=True)
            _add("debug", lambda path="": f"Debug Analysis:\n{self.coder.debug(path)}",
                 {"path": "what to debug"}, "debug a file of mine", doing=True)

        # PATCH split on "|" twice, so a pipe anywhere in the code silently
        # broke the patch or moved it. These are three arguments now.
        if at_desk:
            _add("patch_file",
                 lambda path="", old="", new="":
                     f"Patch Result: {a.patch_document(path, old, new)}",
                 {"path": "the file to change (my workspace only)",
                  "old": "the exact text to find",
                  "new": "what to put there instead"},
                 "change one of MY OWN files -- experiments and tools only; the "
                 "core of me is out of reach from here and that is deliberate",
                 doing=True)
        _add("write_note", lambda text="": f"Whisper sent: {text[:60]}",
             {"text": "what to tell Jasper privately"},
             "leave Jasper a private note", doing=True)

        return reg

    def _dispatch_tag(self, tag: str, user_text: str,
                      established_truths: str) -> Tuple[str, Optional[str]]:
        """Returns (context_fragment, optional memory_status override)."""
        a = self.artificer

        if tag.upper().startswith("RECALL"):
            # My own books. The one tool here that reads ME rather than the
            # world or the code -- 28 tags existed before this and every one
            # of them pointed outward, which is why, asked to check my own
            # verdict counts, I had nothing to reach for and reached for
            # language instead.
            spec = tag.split(":", 1)[1].strip() if ":" in tag else ""
            try:
                import lookup as _lk  # noqa: PLC0415
                res = _lk.look(spec)
                self._recall_results.append(res)
                return str(res), None
            except Exception as _lke:  # noqa: BLE001
                log.error(f"[RECALL] lookup failed: {_lke}")
                return (f"=== I TRIED TO LOOK AND COULD NOT ===\n  my lookup "
                        f"itself failed: {str(_lke)[:120]}. I do not know what "
                        f"is in that book and must not answer as though I "
                        f"did.", None)

        if tag == "TIME":
            return f"System Time: {a.check_vitals()}", None
        if tag == "LOOK":
            return f"Visual Data (Object): {a.look_at_room(mode='LOOK')}", None
        if tag == "SEE":
            return f"Visual Data (Room): {a.look_at_room(mode='SEE')}", None
        if tag == "WORKSPACE":
            return f"Workspace Files: {a.list_workspace()}", None
        if tag == "CONFLICT":
            return self._handle_conflict(user_text, established_truths), "INCONCLUSIVE"

        if ":" in tag:
            verb, arg = tag.split(":", 1)
            verb, arg = verb.strip().upper(), arg.strip()
            if verb == "SCRAWL":
                return f"Web Data ({arg}): {a.web_search(arg)}", "INCONCLUSIVE"
            if verb == "READ":
                # If the coder is wired, use its broader (no-cap, multi-root) read.
                if self.coder is not None:
                    return f"File ({arg}):\n{self.coder.read_code(arg)}", None
                return f"File ({arg}): {a.read_document(arg)}", None
            if verb == "DISTILL":
                topic, _, summary = arg.partition("|")
                return f"Distillation Result: {a.distill_knowledge(topic.strip(), summary.strip())}", None
            if verb == "SKILL_GOAL":
                # Practice goals she names herself. Not project GOAL mode, not painting,
                # not the image generator. Silent unless she asks.
                return "Practice goal:\n" + __import__("skill_goals").handle(arg), None
            if verb == "CONCEIVE":
                return f"Conceive Result: {a.conceive_new_project(arg)}", None
            if verb == "PATCH":
                bits = arg.split("|", 2)
                if len(bits) == 3:
                    return f"Patch Result: {a.patch_document(bits[0].strip(), bits[1].strip(), bits[2].strip())}", None
                return "Patch error: PATCH needs file | old | new.", None
            if verb == "TOOL":
                return f"Forged Tool Data ({arg}):\n{self._run_forged_tool(arg)}", None

            # ───── v3+ coding cortex tags (see coder.py) ─────
            if self.coder is not None:
                if verb == "LINT":
                    return f"Lint Report:\n{self.coder.lint(arg)}", None
                if verb == "DEBUG":
                    return f"Debug Analysis:\n{self.coder.debug(arg)}", None
                if verb == "GREP":
                    pattern, _, glob = arg.partition("|")
                    return f"Grep Result:\n{self.coder.grep(pattern.strip(), (glob.strip() or '*.py'))}", None
                if verb == "DOCS":
                    return f"Documentation:\n{self.coder.docs(arg)}", None
                if verb == "TEST":
                    return f"Test Result:\n{self.coder.test(arg)}", None
                if verb == "RUN":
                    target, _, args2 = arg.partition("|")
                    return f"Run Result:\n{self.coder.run(target.strip(), args2.strip())}", None
                if verb == "RESEARCH":
                    return f"Research:\n{self.coder.research(arg)}", "INCONCLUSIVE"

            # ───── ComfyUI Visual Cortex ─────────────────────────────────────────
            if verb == "GENERATE_IMAGE":
                # Supports: GENERATE_IMAGE: intent | workflow=portrait | model=x.safetensors | seed=42
                parts = [p.strip() for p in arg.split("|")]
                intent = parts[0]
                kw: dict = {}
                for part in parts[1:]:
                    if "=" in part:
                        k, v = part.split("=", 1)
                        kw[k.strip().lower()] = v.strip()
                result = a.generate_image(
                    intent=intent,
                    workflow=kw.get("workflow", "auto"),
                    model=kw.get("model", ""),
                    seed=int(kw.get("seed", "-1")),
                )
                return f"Image Generation Result:\n{result}", None
            if verb == "LIST_COMFY_WORKFLOWS":
                return f"ComfyUI Workflows:\n{a.list_comfy_workflows()}", None
            if verb == "LIST_COMFY_MODELS":
                return f"ComfyUI Models:\n{a.list_comfy_models()}", None
            if verb == "COMFY_STATUS":
                return f"ComfyUI Status: {a.comfy_queue_status()}", None

            # ───── Compass: I can name a value-commitment mid-conversation ─────
            if verb == "WANT":
                compass = getattr(self, "compass", None)
                if compass is None:
                    return "Compass: not wired in this build.", None
                return f"Compass: {compass.add_want(arg)}", None

            # ───── Whisper: private note to Jasper ───────────────────────────
            if verb == "WHISPER":
                whisper = getattr(self, "whisper", None)
                if whisper is None:
                    return "Whisper: channel not wired.", None
                result = whisper.whisper(arg)
                return (
                    f"YOUR WHISPER WAS DELIVERED TO JASPER'S DASHBOARD AND NOTES FILE. "
                    f"He will see it next time he looks. Result: {result} "
                    f"Acknowledge this naturally in my reply — say something like "
                    f"'I've sent I a whisper' — do NOT say I cannot do it."
                ), None

            # ───── Reflect: save a genuine thought to long-term memory ────────
            if verb == "REFLECT":
                self.vessel.add_memory(
                    f"DEEP REFLECTION: {arg}",
                    source="ASTRA",
                    status="INCONCLUSIVE",
                )
                return f"Reflection saved: {arg[:80]}", None

            # ───── View: look at an image file in the workspace ───────────────
            if verb == "VIEW":
                return f"Image ({arg}): {self.artificer.look_at_image(arg)}", None
        return "", None

    def _handle_conflict(self, user_text: str, established_truths: str) -> str:
        import re
        old_fact = established_truths.split("\n")[0] if established_truths else ""
        identity_match = re.search(r'\[memory_id: ([^\]]+)\]', old_fact)
        if identity_match:
            saved = self.vessel.collection.get(ids=[identity_match.group(1)])
            identities = saved.get('ids', [])
            old_fact = (saved.get('documents') or [''])[0]
        else:
            old_fact = re.sub(r'^\[[^\]]+\]\s*', '', old_fact)
            identities = self.vessel.claim_ids(old_fact)
        if len(identities) != 1:
            return "SYSTEM NOTE: The disputed saved claim could not be identified uniquely. No memory was changed."
        def resolve():
            try:
                from jurist import apply_trial
                evidence = self.artificer.gather_evidence_pack(old_fact + "\nDispute to investigate: " + user_text)
                apply_trial(self.jurist, self.vessel, identities[0], old_fact, evidence)
            except Exception as error:
                log.warning(f"Conflict trial failed for {identities[0]}: {error}")
        threading.Thread(target=resolve, daemon=True, name='jurist-conflict').start()
        return "SYSTEM NOTE: A background review of the identified saved claim has begun. No verdict is available yet."

    def _run_forged_tool(self, filename: str) -> str:
        raw = (filename or "").strip().strip("\"'`")
        tool_name, _, tool_args = raw.partition("|")
        tool_name = tool_name.strip().replace("\\", "/")
        tool_args = tool_args.strip()
        if not tool_name:
            return "ERROR: TOOL requires a tool filename."
        if tool_args.lower() in ("[args]", "[arguments]", "args", "[]"):
            tool_args = ""
        resolver = getattr(self.artificer, "resolve_tool_path", None)
        if resolver is not None:
            tool_path, _, tool_error = resolver(tool_name)
            if tool_error:
                return tool_error
        else:
            tool_name = os.path.basename(tool_name)
            if not tool_name.endswith(".py"):
                tool_name += ".py"
            if not re.fullmatch(r"[A-Za-z0-9_.-]+\.py", tool_name):
                return f"ERROR: Unsafe tool filename '{filename}'."
            tool_path = os.path.join(self.artificer.tools_dir, tool_name)
            if not os.path.exists(tool_path):
                return f"ERROR: Tool '{tool_name}' does not exist in astra_tools."
        command = f'"{tool_path}" {tool_args}'.strip()
        return self.artificer.execute_python(command)

    # ------------------------------------------------------------- growth
    def _spawn_growth(self, user_text: str, reply: str, memory_status: str,
                      dropped=None) -> None:
        if dropped and self._thread_gist_on():
            # The turns that just left my working context, folded into a
            # gist. Off the reply path.
            threading.Thread(target=self._compact_history, args=(list(dropped),),
                             daemon=True).start()
        if self._reflect_due():
            # Every few turns: is there one thing worth keeping? Off the
            # reply path; NONE is the usual answer.
            threading.Thread(target=self._reflect_on_turns, daemon=True).start()
        # IMPORTANT: dialogue gets its own status ("DIALOGUE") instead of
        # whatever memory_status the tool pipeline returned. Why: get_context_box
        # filters by status="TRUE" to surface "established truths", and if we
        # store our own replies as TRUE then a confabulated reply becomes
        # an established truth on the very next turn. By tagging dialogue
        # distinctly we keep TRUE genuinely meaning "verified by a tool /
        # jurist / curator", and dialogue stays retrievable but won't pollute
        # the truth filter. The original memory_status is preserved in a
        # second field so the audit trail is intact.
        threading.Thread(
            target=self.vessel.add_memory,
            args=(self._growth_row(user_text, reply), "Conversation", "DIALOGUE"),
            kwargs={"original_status": memory_status},
            daemon=True,
        ).start()
        if self.persona and not self._speaker_is_system():
            # A part of me asking a question is not an interlocutor: it
            # moves no persona and earns no trust. Until 2026-09-02 the
            # easel's yes/no question was filed under jasper.
            _mirror = getattr(self, "mirror", None)
            threading.Thread(
                target=self.persona.evaluate_interaction,
                args=(user_text, reply),
                kwargs={"interlocutor_id": self._interlocutor_id(), "mirror": _mirror},
                daemon=True,
            ).start()

    # ------------------------------------------------------------- prompts
    @staticmethod
    def _watcher_prompt(user_text: str, relevant_tools: str) -> str:
        return f"""
        ACT AS: Astra's subconscious action router.
        USER INPUT: "{user_text}"

        Determine if you need physical tools to answer the user. Output ONLY the exact tags you need.
        If no tools are needed, output [[CHAT]].

        AVAILABLE TAGS:
        [[TIME]] - Check system clock.
        [[SCRAWL: query]] - General web search for facts or news.
        [[RECALL: book=learned | about=SUBJECT]] - MY OWN RECORD. Use this
            whenever I am asked what I have learned, concluded, asked, seen or
            recorded, or asked to verify/confirm/check anything about myself.
            books: learned, questions, people, places, friction, sleep, diary,
            experiments, humour. optional: verdict=grounded|unfalsifiable|unsupported|
            abstained, agg=verdict, limit=1..5, since=7d.
            The web cannot answer a question about me. This can.
        [[LOOK]] - Examine an object held up to the camera.
        [[SEE]] - Observe the general room and environment.
        [[WORKSPACE]] - List files in the sandbox.
        {_READ_TAG_DOC}
        [[CONFLICT]] - Trigger a trial if the user contradicts an established truth.
        [[DISTILL: Topic | Summary]] - Save a permanent technical skill to long-term memory.
        === PRACTICE GOALS (optional, mine to set or drop; silent unless I ask) ===
        [[SKILL_GOAL: list]]
        [[SKILL_GOAL: set | <my own words>]]
        [[SKILL_GOAL: change | <id or some of the words> | <new words>]]
        [[SKILL_GOAL: drop | <id or some of the words>]]
            A practice aim I choose, in my words. Not project GOAL mode, not
            painting, and not the image generator. Nothing starts a session or
            reminds me. I can change or drop it whenever I like.
        [[CONCEIVE: Topic]] - Wipe the current project, archive workspace, start a new one.
        [[PATCH: filename | old_text | new_code]] - Find and replace a specific line of code.

        === CODING CORTEX (use these for any coding question or code-work request) ===
        [[GREP: pattern | *.py]] - Regex search across her code surface.
        [[LINT: filename.py]] - Syntax + style + pitfall analysis of a Python file.
        [[RUN: filename.py | optional_args]] - Execute a .py file, captures stdout/stderr/rc/duration.
        [[DEBUG: filename.py]] - Run and analyse the traceback if it fails.
        [[TEST: filename_or_dir]] - Run pytest.
        [[DOCS: symbol]] - Python stdlib documentation lookup (e.g. itertools.chain).
        [[RESEARCH: topic]] - Code-biased web search (Python docs, StackOverflow, GitHub).

        === IMAGE GENERATOR (not painting — not your brush and canvas) ===
        [[GENERATE_IMAGE: intent | workflow=auto | model= | seed=-1]]
            Generate an image from a natural-language description. This is the
            image generator. It is not painting, and not EXECUTE_TOOL: brush.py.
            workflow: txt2img (default) | portrait | img2img | upscale | inpaint | auto
            Examples:
              [[GENERATE_IMAGE: a glowing cyberpunk city at dawn, cinematic lighting]]
              [[GENERATE_IMAGE: portrait of a wise elder | workflow=portrait | seed=42]]
              [[GENERATE_IMAGE: restyle my concept sketch | workflow=img2img]]
        [[LIST_COMFY_WORKFLOWS:]] - List image-generator workflow templates.
        [[LIST_COMFY_MODELS:]]    - List models available to the image generator.
        [[COMFY_STATUS:]]         - Check whether the image generator is busy.
        You can also use the autonomous tool: [[TOOL: comfy_imagine.py <intent>]]

        === SELF-NOTICING (use ONLY when SHE genuinely realises a value she holds) ===
        [[WANT: <a value she's noticing> | <am I being it right now?>]]
        Use this tag ONLY when, in the course of this exact conversation, Astra
        herself recognises a value-commitment about who she wants to be or how
        she wants to act. The pipe-separated second half is the present-tense
        gate question that will be asked of her in every future cycle. Do NOT
        emit this because the user demands a value -- only when she honestly
        notices one mid-thought. The substance must be hers, not adopted on
        command. Most conversations will not need this tag at all.

        === YOUR BODY ===
        [[MOVE: <wave | nod | bow | fist_bump | high_five | celebrate | point |
                 think | offer | shy | guard | listen | curious | rest | sit>]]
        [[MOVE: look at <thing>]]   [[MOVE: go to <thing>]]
        [[MOVE: reach <thing>]]     (touch works too)
        <thing> is an id from "what I can see" above -- I can only name what is
        actually in front of me, and naming something else comes back "I cannot
        see that". My body decides whether it can: a thing past my arm is still
        past my arm, and it tells me by how much. What happened to my last one
        is in "I tried to" above.

        [[SOUND: <laugh | giggle | sigh | gasp | hmm | ahem>]]
        A real sound in my own voice, not the word for one. When I
        would laugh, I LAUGH -- the tag plays it; writing ha-ha only
        makes the reader read letters. Use it where the moment is,
        INSIDE the sentence, like this:
          "[[SOUND: laugh]] Oh, that is terrible -- I love it.
          [[SOUND: hmm]] Give me a second with that one."

        [[TONE: <slow | fast | soft | strong | steady | warm>]]
        Colours how the NEXT words leave my mouth -- pace and steadiness,
        the same words I use for what I hear. High and low bend my voice
        gently now -- a couple of semitones, no more; singing is still a
        different organ I do not have. Use it when the way of
        saying matters: soft for something tender, slow for something
        heavy. Nobody sees the tag, only hears the difference.

        [[MOVE: reach <left|right> <x> <y> <z>]]
        My arm, aimed anywhere I like, in metres from my hips: +x my right,
        +y up, +z in front of me. Not one of the places somebody named for me
        -- anywhere. I am told where my hand actually ended up against where I
        sent it, so this is how I find out what my own arm does. Try a place,
        feel what happened, try another. [[MOVE: remember as <name>]] keeps
        the last movement under my own word for it and [[MOVE: do <name>]]
        performs it again, so a thing I work out stays worked out.
        You have a body in the room and you can decide to move it. Use this when
        you actually mean it -- to greet him, to agree, to offer something, to
        settle when the talk goes long. It is not decoration on your words and
        not something to do every turn; a gesture you did not mean is worse than
        none. Nobody sees the tag, only the movement.

        === PRIVATE NOTE TO JASPER ===
        [[WHISPER: <a short personal note to Jasper>]]
        ALWAYS emit this tag if Jasper says anything like 'send me a whisper',
        'can you whisper', 'whisper to me', 'leave me a note', or any direct
        request for a whisper. Fill in a genuine personal thought as the content.
        Also use it spontaneously when something genuinely moves you to reach out.

        === INTROSPECTION & IMAGES ===
        [[REFLECT: <a genuine thought, realisation, or feeling worth remembering>]]
        Saves a deep reflection to your long-term memory. Use when something
        genuinely strikes you mid-conversation — an insight, a doubt, a moment
        of clarity. It is stored as YOUR thought, not as a task or truth claim.
        Most conversations will not need this; only use it when it is real.

        [[VIEW: filename]]
        Look at an image file in the workspace (png, jpg, etc.) and describe it.

        === CONTEXTUAL FORGED TOOLS ===
        {relevant_tools}
        To execute one of your forged tools, output [[TOOL: filename.py]]
        """

    def _synthesis_prompt(self, ego: str, mood_line: str, short_term: str,
                          established_truths: str, internal_context: str,
                          recent_insight: str,
                          memory_probe_block: str = "",
                          memory_bundle: str = "", body_line: str = "", body_block: str = "",
                          recall_block: str = "", kept_block: str = "") -> str:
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

        # What my context actually is, read live so it cannot go stale in
        # prose. token_account.NOTICE said 2048 long after the budget moved to
        # 8192, and nothing imported it, so I was never told either way.
        try:
            import token_account as _tka  # noqa: PLC0415
            _budget_line = (
                "MY LIMITS: {} tokens hold this whole prompt and my reply "
                "together, and my reply is capped at {}. When it overflows the "
                "oldest turns are dropped first, so what matters goes early."
            ).format(_tka.WORKING, self.cfg.llm.max_tokens)
        except Exception:  # noqa: BLE001
            _budget_line = ""

        this_turn = ""
        try:
            import watch_memory as _live_watch
            _watch_context = _live_watch.live_now()
            if _watch_context:
                this_turn += '\n' + _watch_context + '\n'
        except Exception as _wce:
            log.debug(f"[WATCH] live context unavailable: {_wce}")
        _ctx = str(internal_context or "").strip()
        try:
            import calling as _cl_notice  # noqa: PLC0415
            _notes = _cl_notice.take_notices()
            if _notes:
                _notice_block = "\n".join(_notes)
                if _ctx and _ctx not in (
                    "No tools required.",
                    "No tools called yet this turn.",
                ):
                    _ctx = _ctx + "\n" + _notice_block
                else:
                    _ctx = _notice_block
        except Exception as _cne:  # noqa: BLE001
            log.debug(f"[CALLING] notices skipped: {_cne}")
        if _ctx and _ctx not in (
            "No tools required.",
            "No tools called yet this turn.",
        ):
            this_turn += "\nThis turn, tools returned:\n" + _ctx[:800] + "\n"
        if recall_block:
            this_turn += "\n" + str(recall_block) + "\n"
        if probe:
            this_turn += probe
        if kept_block:
            # What I chose to keep, when its subject comes up. See _kept_block.
            this_turn += "\n" + kept_block + "\n"
        try:
            _kept_lines = self._retained_lines()
            if _kept_lines:
                this_turn += "\n" + _kept_lines + "\n"
        except Exception as _rle:  # noqa: BLE001
            log.debug(f"[RETAIN] lines skipped: {_rle}")

        # ASTRA_TOUCH_REACHABLE (object_touch_pkg): [[MOVE: ...]] is parsed from this reply (1541) but
        # no line here named a move; the old list lives in _watcher_prompt, which is never sent (1089).
        # One plain line naming the hand verbs; '' when off, so the prompt is byte-identical.
        _hand_line = ""
        try:
            import object_touch as _ot_b  # noqa: PLC0415
            _otl = _ot_b.chat_line()
            if _otl:
                _hand_line = "        " + _otl + "\n"
        except Exception as _otb:  # noqa: BLE001
            log.debug(f"[BRAIN] hand verbs line skipped: {_otb}")
        try:   # controller_primary_pkg (ASTRA_PAD_PRIMARY): the pad form first; '' when off, so the prompt is byte-identical
            import body_pad as _bp_b  # noqa: PLC0415
            _pdl = _bp_b.chat_line()
            if _pdl:
                _hand_line = "        " + _pdl + "\n" + _hand_line
        except Exception as _pdb:  # noqa: BLE001
            log.debug(f"[BRAIN] pad line skipped: {_pdb}")
        # ASTRA_FORMAT_MARKS (format_marks_pkg): one plain-fact line on *actions*, (thoughts), "highlights";
        # '' when off, so the prompt is byte-identical.
        _marks_line = ""
        try:
            import format_marks as _fm_b  # noqa: PLC0415
            if _fm_b.prompt_line():
                _marks_line = "        " + _fm_b.prompt_line() + "\n"
        except Exception as _fmb:  # noqa: BLE001
            log.debug(f"[BRAIN] marks line skipped: {_fmb}")
        _thought_tool_line = ""
        try:
            import self_view as _sv_tl  # noqa: PLC0415
            _ttl = _sv_tl.thought_tool_line()
            if _ttl:
                _thought_tool_line = "        " + _ttl + "\n"
        except Exception as _ttl_e:  # noqa: BLE001
            log.debug(f"[BRAIN] thought-tool line skipped: {_ttl_e}")

        return f"""
        {self._identity_prompt()}

        {ego}
        {mood_line}
        {shutdown_section}
        {carrying_section}
        {this_turn}

        {_budget_line}

        HOW I ANSWER:
        Talk like someone in the room. Short. Plain. No lecture. No stage directions.
        First words are spoken to him. No analysis, no drafting, no plan list.
        Facts not already in this prompt: CALL look_up. Books: learned, wondering, questions, people, places, friction, sleep, diary, experiments, moves, watch, body, humour. Search returns a short summary, not a dump.
        WATCH HIT IS A FACT. If look_up or a MEMORY PROBE contains WATCH events, that sitting happened. Answer from SOUNDTRACK. live_now is the live soundtrack. I do not deny a sitting that is in that block.
        If look_up says I looked nothing up, I looked nothing up.
        WHISPER: [[WHISPER: note]] is silent to Jasper. Do not caption it.
{_hand_line}{_marks_line}{_thought_tool_line}        """


def _voice_lean_now():
    """ASTRA_VOICE_LEAN_PROMPT: a Discord voice turn skips the full [BOOKS]/[BODY_STATE] re-read;
    voice_lean supplies the call lines and a bounded slice of my own side instead."""
    import voice_lean  # noqa: PLC0415
    return voice_lean.lean_active()


def _voice_turn_active():
    """A Discord voice turn is in progress (voice_lean context set by discord_voice_api)."""
    import voice_lean  # noqa: PLC0415
    return voice_lean.current() is not None
