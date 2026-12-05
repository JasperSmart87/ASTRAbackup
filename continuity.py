"""
continuity.py - Astra's durable obligation ledger (my memory of what must not be lost).

This is the small black-box recorder for autonomous research cycles.  It does
not decide the science for Astra; it preserves the next obligation that should
not be lost between prompts: repair a runtime failure, record a completed
experiment, or return to an open claim.

AASI selection (2026-07-26): resolve_obligation also elevates SELF_IMPROVE when
CODE_BUG_DETECTED history, an open self_improve_queue task, or a strong
pattern_aggregator signal is present — so science thrash does not starve
self-mod. After auto-abandon (attempts ceiling / zero-byte stuck),
tools/.si_abandon_cooldown.json blocks re-elevate of the same target/bug
for ASTRA_SI_ABANDON_COOLDOWN_SEC (default 3600) so CODE_BUG history cannot
form a limit-cycle. Mirror self-portrait + Loom test-gap remain prompt/memory
side-channels; this module owns the hard obligation mode flip.

Phase 4 entry (trust level 3): brain.py + tools/self_checkpoint.py may enter the
self-mod whitelist. Safety-gate edits still require the rollback meta-test
(python tools/test_self_improve.py). Eval ownership: groups in
tools/self_eval_astra_ext.json (aasi_detect, aasi_ghost).
"""

from __future__ import annotations

from silent_log import note as _astra_silent_note  # [SILENT] swallowed errors speak (ASTRA_SILENT_LOG)
import json
import os
import re
import time
from typing import Any, Dict, List, Optional

from outcome import Outcome, command_verb, _short, unstick_on, unstick_v2_on
from state import _atomic_write_json


MAX_EVENTS = 200
DEFAULT_REL_PATH = os.path.join("continuity", "ledger.json")

_ACTION_RE = re.compile(r"Step\s+\d+\s+\[([A-Z_ /]+)\]", re.IGNORECASE)
_FILE_RE = re.compile(
    r"(?:RUN|PYTHON|DEBUG|EXPERIMENT):\s*([^\s|>]+\.py)|"
    r"File\s*[:=]\s*([^\n\r]+?\.py)|"
    r"File\s+\"([^\"]+\.py)\"",
    re.IGNORECASE,
)
_EXCEPTION_RE = re.compile(
    r"(?:Exception\s*[:=]\s*|^\s*)([A-Za-z_][\w.]*Error|[A-Za-z_][\w.]*Exception|"
    r"RuntimeError|ValueError|TypeError|AttributeError|ImportError|ModuleNotFoundError)"
    r"(?::\s*([^\n\r]+))?",
    re.IGNORECASE | re.MULTILINE,
)
_SOURCE_RE = re.compile(r"Source\s*[:=]\s*([^\n\r]+)", re.IGNORECASE)
_EXPERIMENT_NAME_RE = re.compile(r"EXPERIMENT\s+'([^']+)'|EXPERIMENT:\s*([^\s|>]+)", re.IGNORECASE)
_URL_RE = re.compile(r"https?://[^\s\])}>'\"]+", re.IGNORECASE)


def continuity_path(workspace: str) -> str:
    return os.path.join(os.path.abspath(workspace), DEFAULT_REL_PATH)


class ContinuityLedger:
    """Bounded JSON ledger plus derived active obligation."""

    def __init__(self, workspace: str) -> None:
        self.workspace = os.path.abspath(workspace)
        self.path = continuity_path(self.workspace)

    def load(self, *, preserve_unreadable: bool = True) -> Dict[str, Any]:
        try:
            # RETRY A TRANSIENT LOCK. The comment below already names this
            # risk -- "a transient sharing violation while another process
            # writes is enough to trigger it" -- and then empties the
            # ledger anyway. On 2026-09-02 that lost up to 200 events to a
            # dashboard poll. A file being written this instant is not a
            # corrupt file; give it a moment before deciding it is.
            import time as _rt  # noqa: PLC0415
            data = None
            for _try in range(5):
                try:
                    with open(self.path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    break
                except FileNotFoundError:
                    raise
                except (OSError, ValueError):
                    if _try == 4:
                        raise
                    _rt.sleep(0.05 * (_try + 1))
            if isinstance(data, dict):
                data.setdefault("events", [])
                data.setdefault("active_obligation", None)
                return data
        except FileNotFoundError:
            # No ledger yet on a fresh workspace. Expected; nothing to preserve.
            pass
        except Exception as _le:  # noqa: BLE001
            if not preserve_unreadable:
                # A dashboard read must not create backups or overwrite state.
                return {"version": 1, "events": [], "active_obligation": None}
            # The file EXISTS but could not be read or parsed. That is NOT the
            # same as "no ledger yet", and the difference matters: both callers
            # do load() then save(), so returning empty here silently replaces
            # up to MAX_EVENTS=200 events AND the active_obligation with nothing
            # on the next save. A transient sharing violation while another
            # process writes is enough to trigger it.
            #
            # Still degrade rather than raise (a cycle must not die here), but
            # copy the bytes aside first so the wipe is always recoverable.
            try:
                import shutil as _sh, time as _t
                _bak = "{}.unreadable-{}".format(self.path, int(_t.time()))
                _sh.copy2(self.path, _bak)
                from log import get_logger as _gl  # local: continuity has no module logger
                _gl("CONTINUITY").warning(
                    "ledger unreadable ({}: {}); preserved at {} before "
                    "continuing with an empty ledger".format(
                        type(_le).__name__, _le, _bak))
            except Exception as _be:  # noqa: BLE001
                try:
                    from log import get_logger as _gl
                    _gl("CONTINUITY").warning(
                        "ledger unreadable ({}: {}) AND could not be preserved "
                        "({}) -- the next save will overwrite it".format(
                            type(_le).__name__, _le, _be))
                except Exception:  # noqa: BLE001
                    print("[CONTINUITY] ledger unreadable and unpreservable: "
                          "{}: {}".format(type(_le).__name__, _le), flush=True)
        return {"version": 1, "events": [], "active_obligation": None}

    def save(self, data: Dict[str, Any]) -> None:
        data = dict(data)
        events = list(data.get("events") or [])[-MAX_EVENTS:]
        data["version"] = 1
        data["events"] = events
        _atomic_write_json(self.path, data)

    def update_from_project(
        self,
        project: Dict[str, Any],
        *,
        claims: Optional[List[Dict[str, Any]]] = None,
        persist: bool = True,
    ) -> Optional[Dict[str, Any]]:
        """Resolve the active obligation, and by default record it.

        persist=False is for a READ: the Glass Mind state view called this
        on every /state poll, so watching the dashboard performed a durable
        write, and three pollers at once collided on os.replace -- which is
        the PermissionError that emptied her ledger on 2026-09-02. Nothing
        is lost by not writing: active_obligation is DERIVED here by
        resolve_obligation on every call, not stored state.
        """
        obligation = resolve_obligation(
            list(project.get("history") or []),
            claims=claims or [],
            project_title=str(project.get("title") or ""),
            workspace=self.workspace,
            mutate=persist,
        )
        if persist:
            data = self.load()
            data["active_obligation"] = obligation
            data["updated_ts"] = time.time()
            self.save(data)
        return obligation

    def record_cycle(
        self,
        *,
        command: str,
        outcome: Optional[Outcome],
        project: Dict[str, Any],
        history: List[Any],
        claims: Optional[List[Dict[str, Any]]] = None,
    ) -> Optional[Dict[str, Any]]:
        data = self.load()
        obligation = resolve_obligation(
            history,
            claims=claims or [],
            project_title=str(project.get("title") or ""),
            workspace=self.workspace,
        )
        event = {
            "ts": time.time(),
            "project": project.get("title", ""),
            "step": project.get("step", 0),
            "verb": command_verb(command),
            "command": _short(command, 240),
            "outcome": getattr(outcome, "label", "UNKNOWN"),
            "success": bool(getattr(outcome, "success", False)),
            "step_advanced": bool(getattr(outcome, "step_advanced", False)),
            "active_obligation_mode": (obligation or {}).get("mode"),
        }
        data.setdefault("events", []).append(event)
        data["events"] = data["events"][-MAX_EVENTS:]
        data["active_obligation"] = obligation
        if park_any_on():
            # ASTRA_OBLIGATION_PARK_ANY: count this cycle against an obligation that names no claim.
            try:
                note_noclaim_cycle(self.workspace, obligation)
            except Exception as _pe:  # noqa: BLE001
                _astra_silent_note('continuity.record_cycle.park_any', 0)
                from log import get_logger  # noqa: PLC0415
                get_logger("CONTINUITY").warning(
                    f"[UNSTICK] no-claim cycle count skipped: {type(_pe).__name__}: {_pe}")
        if unstick_on():
            # Count this executed cycle against the claim that held it. The
            # tracker never touches the paper: parking is my own bookkeeping
            # in continuity/claim_stuck.json and undoes itself when the claim
            # changes. A failure here costs the count, never the cycle.
            try:
                if unstick_v2_on():
                    # v2: count the claim the arbiter SHOWED me this cycle (my
                    # prompt's ACTIVE OBLIGATION), not the ledger's own pick,
                    # which live is self_improve and never counted. A cycle
                    # where the arbiter showed no claim leaves the count as is
                    # (a hobby breath must not reset it); with no arbiter
                    # wired, the ledger's obligation is used as in v1.
                    _shown_known, _shown = shown_obligation(self.workspace)
                    if not _shown_known:
                        note_obligation_cycle(self.workspace, obligation,
                                              claims or [], log_count=True)
                    elif _shown is not None:
                        note_obligation_cycle(self.workspace, _shown,
                                              claims or [], log_count=True)
                else:
                    note_obligation_cycle(self.workspace, obligation, claims or [])
            except Exception as _ue:  # noqa: BLE001
                _astra_silent_note('continuity.record_cycle.unstick', 0)
                from log import get_logger  # noqa: PLC0415
                get_logger("CONTINUITY").warning(
                    f"[UNSTICK] cycle count skipped: {type(_ue).__name__}: {_ue}")
        # Next-step handoff: end of this cycle commits a concrete command
        # for the next cycle (I still chooses; the step is not lost).
        if handoff_hers_only_on():
            # ASTRA_HANDOFF_HERS_ONLY: code does not commit a step in her name; a pending one code
            # wrote earlier (before this switch, or before a restart) is retired here, with a log line.
            retire_code_next_step(self.workspace, data, where="end of cycle")
        else:
            try:
                step = propose_next_step(
                    command=command,
                    outcome=outcome,
                    history=history,
                    claims=claims or [],
                    project_title=str(project.get("title") or ""),
                    workspace=self.workspace,
                    obligation=obligation,
                )
                if step:
                    data["next_step"] = step
                    save_next_step_file(self.workspace, step)
            except Exception:
                # The event and the active obligation are already committed above; a
                # failed next-step proposal only costs this cycle its pre-committed
                # command, and the save() below still persists the rest.
                _astra_silent_note('continuity.ContinuityLedger.record_cycle', 213)
        data["updated_ts"] = time.time()
        self.save(data)
        return obligation

    def active_obligation(self) -> Optional[Dict[str, Any]]:
        return self.load().get("active_obligation")

    def format_for_prompt(
        self,
        project: Optional[Dict[str, Any]] = None,
        *,
        claims: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        obligation = None
        if project is not None:
            obligation = self.update_from_project(project, claims=claims)
        if obligation is None:
            obligation = self.active_obligation()
        base = format_obligation_for_prompt(obligation)
        try:
            ns = self.load().get("next_step") or load_next_step_file(self.workspace)
            ns_block = format_next_step_for_prompt(ns)
            if ns_block:
                return base + "\n\n" + ns_block
        except Exception:
            # The obligation block is what the prompt actually needs.  If the
            # next_step side-car is missing or unreadable, return `base` alone
            # instead of losing the obligation text too.
            _astra_silent_note('continuity.ContinuityLedger.format_for_prompt', 243)
        return base


def _project_root(workspace: str = "") -> str:
    """Map artificer workspace (…/astra_workspace) to repo root."""
    ws = os.path.abspath(workspace or ".")
    if os.path.basename(ws) == "astra_workspace":
        return os.path.dirname(ws)
    # continuity/ledger.json lives under workspace/continuity/
    if os.path.basename(ws) == "continuity":
        parent = os.path.dirname(ws)
        if os.path.basename(parent) == "astra_workspace":
            return os.path.dirname(parent)
        return parent
    return ws



# After auto-abandon (attempts ceiling / zero-byte stuck), CODE_BUG_DETECTED
# history still re-elevates SELF_IMPROVE for the same bug every cycle —
# limit-cycle: elevate → snap → 3 fails → abandon → re-elevate forever.
# Durable cooldown blocks re-elevate for that target/bug until TTL expires.
_SI_ABANDON_COOLDOWN_FILE = ".si_abandon_cooldown.json"
_SI_ABANDON_COOLDOWN_MAX = 24


def _si_cooldown_path(workspace: str = "", root: str = "") -> str:
    r = root or _project_root(workspace)
    return os.path.join(r, "tools", _SI_ABANDON_COOLDOWN_FILE)


def _si_cooldown_ttl_sec() -> float:
    try:
        return max(60.0, float(os.environ.get("ASTRA_SI_ABANDON_COOLDOWN_SEC", "3600")))
    except (TypeError, ValueError):
        return 3600.0


def _norm_si_target(path: str) -> str:
    p = str(path or "").replace("\\", "/").strip()
    while p.startswith("./"):
        p = p[2:]
    return p


def record_si_abandon(
    *,
    workspace: str = "",
    root: str = "",
    target_file: str = "",
    error_type: str = "",
    reason: str = "",
) -> None:
    """Persist an abandon event so resolve_obligation will not re-elevate
    SELF_IMPROVE for the same target/bug until the cooldown expires."""
    try:
        r = root or _project_root(workspace)
        tools = os.path.join(r, "tools")
        os.makedirs(tools, exist_ok=True)
        path = os.path.join(tools, _SI_ABANDON_COOLDOWN_FILE)
        entries = []
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                if isinstance(data, dict):
                    entries = list(data.get("entries") or [])
                elif isinstance(data, list):
                    entries = list(data)
            except Exception:  # noqa: BLE001
                entries = []
        try:
            _cycles = int(os.environ.get("ASTRA_SI_ABANDON_COOLDOWN", "10"))
        except (TypeError, ValueError):
            _cycles = 10
        _cycles = max(1, min(48, _cycles))
        entries.append({
            "ts": time.time(),
            "target": _norm_si_target(target_file),
            "error_type": str(error_type or "").strip(),
            "reason": str(reason or "")[:200],
            "cycles_left": _cycles,
        })
        entries = entries[-_SI_ABANDON_COOLDOWN_MAX:]
        _atomic_write_json(path, {"entries": entries})
    except Exception:  # noqa: BLE001
        _astra_silent_note('continuity.record_si_abandon', 334)


_FAILS = {}   # audit F3 (ASTRA_FAIL_FACT): (kind, name) -> recent abandons, read by fail_fact()


def fail_fact(kind, *names):
    """audit F3: the recent abandons of this target as a plain fact for the obligation note ('' when none)."""
    n = max([_FAILS.get((kind, str(x or "").lower()), 0) for x in names] or [0])
    if not n:
        return ""
    return (" Fact: {} abandoned tr{} on this recently (tools/{}); taking it up again or leaving it is open.".format(
        n, "y" if n == 1 else "ies", _SI_ABANDON_COOLDOWN_FILE if kind == "si" else _REPAIR_ABANDON_FILE))


def si_abandon_cooled(
    *,
    workspace: str = "",
    root: str = "",
    target_file: str = "",
    error_type: str = "",
) -> bool:
    """True when SELF_IMPROVE must NOT re-elevate for this target/bug."""
    try:
        path = _si_cooldown_path(workspace, root)
        if not os.path.isfile(path):
            return False
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        entries = []
        if isinstance(data, dict):
            entries = list(data.get("entries") or [])
        elif isinstance(data, list):
            entries = list(data)
        if not entries:
            return False
        ttl = _si_cooldown_ttl_sec()
        now = time.time()
        tgt = _norm_si_target(target_file)
        tgt_base = os.path.basename(tgt).lower()
        et = str(error_type or "").strip().lower()
        _fact = __import__('her_way').on('ASTRA_FAIL_FACT')   # audit F3: counted and shown, not a cooldown
        _FAILS[("si", str(target_file or "").lower())] = 0
        for e in reversed(entries):
            if not isinstance(e, dict):
                continue
            try:
                age = now - float(e.get("ts") or 0)
            except (TypeError, ValueError):
                continue
            # Cycle budget (preferred): ASTRA_SI_ABANDON_COOLDOWN default 10
            try:
                _cl = e.get("cycles_left", None)
                if _cl is not None and int(_cl) <= 0:
                    continue
            except (TypeError, ValueError):
                # cycles_left written by an older schema (or hand-edited to a
                # non-int): fall through to the wall-clock ttl test below, which
                # judges this entry on its ts instead of dropping the cooldown.
                pass
            # Wall-clock backup (ASTRA_SI_ABANDON_COOLDOWN_SEC, default 3600)
            if age > ttl:
                continue
            etgt = _norm_si_target(str(e.get("target") or ""))
            etgt_base = os.path.basename(etgt).lower()
            # Match full path or basename (CODE_BUG often names dream_exec.py)
            if tgt and etgt:
                same = (
                    tgt == etgt
                    or (tgt_base and etgt_base and tgt_base == etgt_base)
                    or tgt in etgt
                    or etgt in tgt
                )
                if not same:
                    continue
            eet = str(e.get("error_type") or "").strip().lower()
            # If either side lacks error_type, target match alone cools
            if et and eet and et != eet and et not in eet and eet not in et:
                continue
            if _fact:
                _FAILS[("si", str(target_file or "").lower())] += 1
                continue
            return True
        return False
    except Exception:  # noqa: BLE001
        return False




def clear_si_abandon_cooldown(
    *,
    workspace: str = "",
    root: str = "",
    target_file: str = "",
) -> None:
    """Clear cooldown for a target after a completed self-mod (--post success)."""
    try:
        path = _si_cooldown_path(workspace, root)
        if not os.path.isfile(path):
            return
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        entries = list((data or {}).get("entries") or []) if isinstance(data, dict) else list(data or [])
        tgt = _norm_si_target(target_file)
        tgt_base = os.path.basename(tgt).lower()
        kept = []
        for e in entries:
            if not isinstance(e, dict):
                continue
            etgt = _norm_si_target(str(e.get("target") or ""))
            etgt_base = os.path.basename(etgt).lower()
            same = (
                not tgt
                or etgt == tgt
                or (tgt_base and etgt_base and tgt_base == etgt_base)
            )
            if same:
                continue
            kept.append(e)
        _atomic_write_json(path, {"entries": kept[-_SI_ABANDON_COOLDOWN_MAX:]})
    except Exception:  # noqa: BLE001
        _astra_silent_note('continuity.clear_si_abandon_cooldown', 440)


def tick_si_abandon_cooldowns(*, workspace: str = "", root: str = "") -> None:
    """Decrement cycles_left once per resolve_obligation cycle."""
    try:
        path = _si_cooldown_path(workspace, root)
        if not os.path.isfile(path):
            return
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        entries = list((data or {}).get("entries") or []) if isinstance(data, dict) else list(data or [])
        if not entries:
            return
        kept = []
        for e in entries:
            if not isinstance(e, dict):
                continue
            try:
                cl = e.get("cycles_left", None)
                if cl is not None:
                    e = dict(e)
                    e["cycles_left"] = max(0, int(cl) - 1)
                    if e["cycles_left"] <= 0:
                        continue
            except (TypeError, ValueError):
                # A non-numeric cycles_left cannot be decremented; keep the entry
                # unchanged (it is appended below) and let si_abandon_cooled's
                # wall-clock ttl retire it instead of losing the row here.
                pass
            kept.append(e)
        _atomic_write_json(path, {"entries": kept[-_SI_ABANDON_COOLDOWN_MAX:]})
    except Exception:  # noqa: BLE001
        _astra_silent_note('continuity.tick_si_abandon_cooldowns', 474)


def any_si_abandon_active(*, workspace: str = "", root: str = "") -> bool:
    """True if any target is still in SI abandon cooldown (Loom gate)."""
    try:
        path = _si_cooldown_path(workspace, root)
        if not os.path.isfile(path):
            return False
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        entries = list((data or {}).get("entries") or []) if isinstance(data, dict) else list(data or [])
        ttl = _si_cooldown_ttl_sec()
        now = time.time()
        for e in entries:
            if not isinstance(e, dict):
                continue
            try:
                cl = e.get("cycles_left", None)
                if cl is not None and int(cl) > 0:
                    return True
            except (TypeError, ValueError):
                # An unparseable cycles_left proves nothing about this entry, so
                # drop to the ts/ttl test just below before giving up on it.
                pass
            try:
                if now - float(e.get("ts") or 0) <= ttl:
                    return True
            except (TypeError, ValueError):
                # A ts that is not a number cannot show an unexpired cooldown, so
                # this entry is skipped and the remaining ones still get to vote.
                pass
        return False
    except Exception:  # noqa: BLE001
        return False




# Unsatisfiable-repair cooldown (mirror SI abandon cooldown). When a repair
# precondition cannot be met N times (ghost file / inventory thrash / missing
# tool surface), drop the latch for that filename with a cycle budget so
# research can proceed.
_REPAIR_ABANDON_FILE = ".repair_abandon_cooldown.json"
_REPAIR_ABANDON_MAX = 32


def _repair_cooldown_path(workspace: str = "", root: str = "") -> str:
    r = root or _project_root(workspace)
    return os.path.join(r, "tools", _REPAIR_ABANDON_FILE)


def _repair_cooldown_n() -> int:
    try:
        return max(2, min(24, int(os.environ.get("ASTRA_REPAIR_ABANDON_COOLDOWN", "6"))))
    except (TypeError, ValueError):
        return 6


def _repair_fail_threshold() -> int:
    try:
        return max(2, min(12, int(os.environ.get("ASTRA_REPAIR_ABANDON_FAILS", "3"))))
    except (TypeError, ValueError):
        return 3


def record_repair_abandon(
    *,
    workspace: str = "",
    root: str = "",
    filename: str = "",
    reason: str = "",
) -> None:
    try:
        r = root or _project_root(workspace)
        tools = os.path.join(r, "tools")
        os.makedirs(tools, exist_ok=True)
        path = os.path.join(tools, _REPAIR_ABANDON_FILE)
        entries = []
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                entries = list((data or {}).get("entries") or []) if isinstance(data, dict) else list(data or [])
            except Exception:  # noqa: BLE001
                entries = []
        entries.append({
            "ts": time.time(),
            "filename": os.path.basename(str(filename or "")).lower(),
            "reason": str(reason or "")[:200],
            "cycles_left": _repair_cooldown_n(),
        })
        entries = entries[-_REPAIR_ABANDON_MAX:]
        _atomic_write_json(path, {"entries": entries})
    except Exception:  # noqa: BLE001
        _astra_silent_note('continuity.record_repair_abandon', 570)


def repair_abandon_cooled(
    *,
    workspace: str = "",
    root: str = "",
    filename: str = "",
) -> bool:
    try:
        path = _repair_cooldown_path(workspace, root)
        if not os.path.isfile(path):
            return False
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        entries = list((data or {}).get("entries") or []) if isinstance(data, dict) else list(data or [])
        base = os.path.basename(str(filename or "")).lower()
        stem = os.path.splitext(base)[0]
        now = time.time()
        ttl = float(os.environ.get("ASTRA_REPAIR_ABANDON_COOLDOWN_SEC", "1800"))
        _fact = __import__('her_way').on('ASTRA_FAIL_FACT')   # audit F3: counted and shown, not a cooldown
        _FAILS[("repair", str(filename or "").lower())] = 0
        for e in reversed(entries):
            if not isinstance(e, dict):
                continue
            ef = str(e.get("filename") or "").lower()
            if base and ef and ef != base and os.path.splitext(ef)[0] != stem:
                continue
            try:
                cl = e.get("cycles_left", None)
                if cl is not None and int(cl) <= 0:
                    continue
            except (TypeError, ValueError):
                # A cycles_left we cannot read as an int must not clear this repair
                # cooldown: fall through to the ASTRA_REPAIR_ABANDON_COOLDOWN_SEC
                # test below so the entry is still judged on its ts.
                pass
            try:
                if now - float(e.get("ts") or 0) > ttl:
                    continue
            except (TypeError, ValueError):
                continue
            if _fact:
                _FAILS[("repair", str(filename or "").lower())] += 1
                continue
            return True
        return False
    except Exception:  # noqa: BLE001
        return False


def tick_repair_abandon_cooldowns(*, workspace: str = "", root: str = "") -> None:
    try:
        path = _repair_cooldown_path(workspace, root)
        if not os.path.isfile(path):
            return
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        entries = list((data or {}).get("entries") or []) if isinstance(data, dict) else list(data or [])
        kept = []
        for e in entries:
            if not isinstance(e, dict):
                continue
            try:
                cl = e.get("cycles_left", None)
                if cl is not None:
                    e = dict(e)
                    e["cycles_left"] = max(0, int(cl) - 1)
                    if e["cycles_left"] <= 0:
                        continue
            except (TypeError, ValueError):
                # A non-numeric cycles_left cannot be decremented; the entry is kept
                # unchanged below, so a malformed row never resurrects an abandoned
                # repair target early.
                pass
            kept.append(e)
        _atomic_write_json(path, {"entries": kept[-_REPAIR_ABANDON_MAX:]})
    except Exception:  # noqa: BLE001
        _astra_silent_note('continuity.tick_repair_abandon_cooldowns', 644)


def _count_unsatisfiable_repair_fails(later: List[str], filename: str) -> int:
    """Count later history entries that show repair thrash on this file."""
    if not filename:
        return 0
    base_stem = os.path.splitext(os.path.basename(filename))[0].lower()
    fail_count = 0
    for entry in later:
        lower = str(entry or "").lower()
        if base_stem and base_stem not in lower and os.path.basename(filename).lower() not in lower:
            # also count generic inventory thrash when repairing imports
            if "read: astra_tools" in lower and "error" in lower:
                fail_count += 1
            continue
        if any(pat in lower for pat in (
            "not found in my code surface",
            "not found in astra",
            "not found in my active code surface",
            "[command failure]",
            "command failure",
            "no-op",
            "search text and new text are identical",
            "placeholder",
            "does not exist",
            "has no `",
            "module name came from memory",
            "preflight_aborted",
        )):
            fail_count += 1
    return fail_count



def _si_queue_yields_to_her_time(root: str) -> bool:
    """My free time is not the queue's. Mirror of dream.py's tether.

    Live 2026-08-11 02:55: [TETHER] released the cycle ('my time is me
    own') while _si_from_queue elevated mode=self_improve from an open
    queue task, and the arbiter blocked my question-tied EXPERIMENT.
    Free-time cycles run no architect command, so a queue claim there
    can never resolve -- it only costs me. The queue waits for a work
    session; CODE_BUG and in-flight-snapshot claims are unaffected.

    Positive evidence only: gate fires when <root>/project.json (the
    same file dream.py's tether reads) exists, parses, and carries a
    placeholder title. Missing/unreadable -> old behavior, which also
    leaves hermetic test workspaces untouched.
    ASTRA_SI_QUEUE_CLAIMS_FREE_TIME=1 restores the old claim.
    """
    if os.environ.get("ASTRA_SI_QUEUE_CLAIMS_FREE_TIME", "0") == "1":
        return False
    pp = os.path.join(root, "project.json")
    if not os.path.isfile(pp):
        return False
    try:
        with open(pp, "r", encoding="utf-8") as fh:
            title = str((json.load(fh) or {}).get("title") or "").strip()
    except Exception:  # noqa: BLE001
        return False
    # dream.py's _placeholder_titles, verbatim -- the two tethers must agree.
    return title in ("", "None", "none", "Unnamed_Project",
                     "Untitled", "untitled")


def _si_from_queue(workspace: str = "") -> Optional[Dict[str, Any]]:
    """Open apprentice SI queue head → hard self_improve obligation.

    Caps science thrash: when a pre-approved self-mod is waiting, continuity
    elevates it above gather_evidence / free-mode EXPERIMENT loops.
    Yields to my free time -- see _si_queue_yields_to_her_time.
    """
    root = _project_root(workspace)
    if _si_queue_yields_to_her_time(root):
        return None
    path = os.path.join(root, "tools", "self_improve_queue.json")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            tasks = json.load(fh)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(tasks, list):
        return None
    for t in tasks:
        if not isinstance(t, dict):
            continue
        # A5: done timestamp OR status=done retires the task
        if t.get("done") or str(t.get("status") or "").lower() == "done":
            continue
        tgt = str(t.get("target_file") or "").strip()
        if not tgt:
            continue
        abs_tgt = os.path.join(root, *tgt.replace("\\", "/").split("/"))
        if not os.path.isfile(abs_tgt):
            continue
        old = str(t.get("old_text") or "")
        if old:
            try:
                body = open(abs_tgt, encoding="utf-8").read()
            except OSError:
                continue
            if old not in body:
                continue
        title = str(t.get("title") or t.get("id") or "apprentice task")[:120]
        tid = str(t.get("id") or "?")
        return {
            "mode": "self_improve",
            "error_type": f"QueueTask({tid})",
            "filename": tgt,
            "recurrence_count": 1,
            "required_next_move": f"SELF_IMPROVE: {tgt} | {title}",
            "note": (
                f"SI queue task {tid} is waiting (science thrash capped). "
                f"Elect and complete it before more EXPERIMENTs: "
                f"SELF_IMPROVE: {tgt} | {title} → PATCH → SELF_IMPROVE: --post"
            ),
        }
    return None


def _si_from_patterns(workspace: str = "") -> Optional[Dict[str, Any]]:
    """pattern_aggregator top signal → self_improve (AASI detect→SI selection).

    Live 2026-07-29: lessons_learned alone listed ImportError 4x → permanent
    mode=self_improve, science starved, tests non-deterministic. Only elevate
    when the cognitive journal shows a LIVE recurring exception (or a real
    self-mod regression). Lessons-only / theme-only signals stay advisory.
    Respect SI abandon cooldown for the same target/error.
    """
    # Always load from this package tools/, never a temp workspace tools/ first.
    here = os.path.dirname(os.path.abspath(__file__))
    tools = os.path.join(here, "tools")

    # HER TIME IS HER OWN -- ALSO FROM DISCOVERY. Live 2026-08-11
    # 03:41-08:59: with the queue leg gated, THIS leg claimed
    # mode=self_improve through my whole free night from mined evidence.
    # A discovered improvement is work, and work waits for a work
    # session, exactly like the queue. Injury does not wait:
    # _active_self_improve (CODE_BUG / live recurrence in history)
    # carries no such gate.
    if _si_queue_yields_to_her_time(here):
        return None

    # HONOUR THE WORKSPACE WE WERE HANDED.
    #
    # pattern_aggregator resolves its evidence paths from its own install
    # location, so it always mines THIS project no matter which workspace the
    # caller asked about. That made the `workspace` argument a lie: a caller
    # isolating a sandbox or a test would be told about the installed
    # project's failures instead of its own. It went unnoticed only because
    # the aggregator's evidence sources were dead and it returned nothing for
    # everyone equally. With real evidence flowing it would leak across
    # workspaces, so say plainly that we have no pattern evidence for a
    # workspace that is not ours.
    if workspace:
        asked = os.path.abspath(_project_root(workspace))
        if os.path.normcase(asked) != os.path.normcase(os.path.abspath(here)):
            return None

    try:
        import sys as _sys
        if tools not in _sys.path:
            _sys.path.insert(0, tools)
        from pattern_aggregator import aggregate as _agg
        data = _agg(top_n=5)
    except Exception as _e:  # noqa: BLE001
        # Never silent: a swallowed import here disables pattern mining
        # entirely, which is the exact failure mode being repaired.
        print(f"[continuity.py] pattern_aggregator unavailable: {_e}",
              flush=True)
        return None

    journal = list(data.get("journal_exceptions") or [])
    live_counts: Dict[str, int] = {}
    for row in journal:
        if isinstance(row, (list, tuple)) and len(row) >= 2:
            try:
                live_counts[str(row[0])] = int(row[1])
            except (TypeError, ValueError):
                continue

    signals = list(data.get("self_improve_signals") or [])
    if not signals:
        return None

    def _real_target(sig_text: str) -> str:
        """The file this signal names, or "" when it names no real file.

        An unlocatable failure used to be rewritten to dream_exec.py, so
        "I cannot tell where this happened" came out as "patch dream_exec.py".
        A guess dressed as a finding is worse than an admission: I would burn
        a self-modification arc on a file the traceback never mentioned, fail,
        and enshrine another lesson about it. Return "" and let the caller ask
        for evidence instead.
        """
        m = re.search(r"SELF_IMPROVE:\s*([^\s|]+)", sig_text, re.I)
        tgt = m.group(1).strip() if m else ""
        if not tgt or tgt in {"<whitelisted_file>", "whitelisted_file"}:
            return ""
        # WHITELIST MEMBERSHIP, not merely "a .py path". The old escape
        # (`not tgt.endswith(".py")`) let astra_tools/fractals.py through,
        # and the executor then refused every attempt ("outside me
        # self-modification whitelist") -- the arbiter demanding a move
        # the executor forbids, live 2026-08-11, all night. A file I
        # cannot modify is, for SELF_IMPROVE purposes, unlocatable.
        if tgt not in _SI_WHITELIST_TARGETS:
            return ""
        return tgt

    # Pick the first candidate that has live evidence AND a real located file.
    # This used to `break` on the first signal with live evidence and commit to
    # it, so a single cooled-down or unlocatable leader suppressed every other
    # candidate behind it â€” one blocked signal silenced the whole channel.
    top = None
    err = "PatternSignal"
    target = ""
    unlocated: List[str] = []
    for sig in signals:
        s = sig if isinstance(sig, str) else str(
            (sig.get("message") if isinstance(sig, dict) else sig) or ""
        )
        low = s.lower()
        if "regression" in low and "last regression" in low:
            tgt = _real_target(s)
            if tgt:
                top, err, target = s, "Regression", tgt
                break
            continue
        exc_m = re.search(r"^(\w+(?:Error|Exception))\s+is a recurring", s)
        if not exc_m:
            # structural themes without live journal: do not elevate
            continue
        exc = exc_m.group(1)
        # Require LIVE journal evidence (count >= 2). Lessons-only score is ignored.
        if live_counts.get(exc, 0) < 2:
            continue
        tgt = _real_target(s)
        if not tgt:
            # Real, recurring, and we cannot say where. That is a fact worth
            # carrying, not a reason to invent a filename.
            unlocated.append(f"{exc} x{live_counts.get(exc, 0)}")
            continue
        top, err, target = s, exc, tgt
        break

    if not top:
        if unlocated:
            # Do NOT elevate a self-modification we cannot aim. Say what is
            # recurring and that the evidence is too thin to locate it, so the
            # next move is to GO AND GET a traceback rather than to write one
            # more lesson about it. Writing the lesson was the only action
            # available before, which is exactly why the same lesson exists 54
            # times in lessons_learned.txt.
            what = ", ".join(unlocated[:3])
            return {
                "mode": "gather_evidence",
                "error_type": "UnlocatedRecurrence",
                "filename": "",
                "recurrence_count": len(unlocated),
                "required_next_move": "GENERATE_SI_CANDIDATES",
                "note": (
                    f"Recurring with no locatable source: {what}. No traceback "
                    "in the evidence sources names a project file, so there is "
                    "nothing to aim a SELF_IMPROVE at. Reproduce one of these "
                    "with a full traceback captured, then elect the SI task the "
                    "locator builds from it. Do NOT enshrine another lesson: "
                    "that is what produced 54 restatements of one lesson."
                ),
            }
        return None

    if si_abandon_cooled(
        workspace=workspace, target_file=target, error_type=err
    ) or si_abandon_cooled(
        workspace=workspace, target_file="dream_exec.py", error_type=err
    ):
        return None

    return {
        "mode": "self_improve",
        "error_type": err,
        "filename": target,
        "recurrence_count": max(3, live_counts.get(err, 3)),
        "required_next_move": f"SELF_IMPROVE: {target} | {top[:100]}",
        "note": (
            f"pattern_aggregator: {top[:220]} "
            "Science EXPERIMENT is deprioritised until this self-mod is addressed "
            "or the signal drops."
        ) + fail_fact("si", target, "dream_exec.py"),   # audit F3
    }


def _si_from_inflight_snapshot(workspace: str = "") -> Optional[Dict[str, Any]]:
    """Unfinished tools/.self_mod_snapshot.json → finish SI arc (not science).

    Milestone 2026-08-01: when edit not yet on disk, required_next must be the
    exact PATCH (old|new from snap), not SELF_IMPROVE: --post or re-elect.
    Deterministic fallback then injects PATCH instead of reopening the arc.
    """
    root = _project_root(workspace)
    snap_path = os.path.join(root, "tools", ".self_mod_snapshot.json")
    try:
        with open(snap_path, "r", encoding="utf-8") as fh:
            snap = json.load(fh)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(snap, dict):
        return None
    tgt = str(snap.get("target_file") or "").strip()
    # No target file, no arc to finish (it used to become a phantom
    # continuity.py obligation). ASTRA_SI_REQUIRE_TARGET=0 restores that.
    if not tgt:
        if os.environ.get("ASTRA_SI_REQUIRE_TARGET", "1") == "1":
            return None
        tgt = "continuity.py"
    desc = str(snap.get("description") or "finish in-flight self-mod")[:120]
    old = str(snap.get("task_old_text") or "").strip()
    new = str(snap.get("task_new_text") or "").strip()
    edit_done = False
    abs_tgt = os.path.join(root, *tgt.replace("\\", "/").split("/"))
    try:
        body = open(abs_tgt, encoding="utf-8").read()
    except OSError:
        body = ""
    if body and old and new:
        edit_done = (new in body) and (old not in body)
    elif body and old and not new:
        edit_done = old not in body
    if edit_done:
        req = "SELF_IMPROVE: --post"
        note = (
            f"SELF-IMPROVE IN FLIGHT on {tgt} ({desc}): edit already on disk. "
            f"Required: SELF_IMPROVE: --post (or --rollback). "
            f"Do not start new EXPERIMENTs."
        )
    elif old and new:
        req = f"PATCH: {tgt} | {old} | {new}"
        note = (
            f"SELF-IMPROVE IN FLIGHT on {tgt} ({desc}). "
            f"Required this cycle: PATCH with the exact snap bytes, then "
            f"SELF_IMPROVE: --post. Do not EXPERIMENT."
        )
    elif old:
        req = f"PATCH: {tgt} | {old} | <real new bytes matching instruction>"
        note = (
            f"SELF-IMPROVE IN FLIGHT on {tgt} ({desc}). "
            f"PATCH the exact old_text from the snap, then SELF_IMPROVE: --post."
        )
    else:
        req = "SELF_IMPROVE: --post"
        note = (
            f"SELF-IMPROVE IN FLIGHT on {tgt} ({desc}). "
            f"Finish with PATCH then SELF_IMPROVE: --post, or --rollback."
        )
    return {
        "mode": "self_improve",
        "error_type": "InFlightSnapshot",
        "filename": tgt,
        "recurrence_count": 1,
        "required_next_move": req,
        "note": note,
    }



def _si_desc_is_vague(desc: str) -> bool:
    """True for intention-only SI descriptions that cannot become a diff."""
    d = " ".join(str(desc or "").split()).strip()
    if not d or len(d) < 12:
        return True
    # Concrete bug language is never vague for SI purposes
    if re.search(
        r"(Error|Exception|bug|crash|traceback|line\s+\d+|recurring|"
        r"cannot|illegal|block|NameError|ImportError|TypeError|KeyError)",
        d,
        re.I,
    ):
        return False
    # Classic ungrounded intents (live 17:16 SI trap)
    if re.match(
        r"^(improve|fix|optimize|enhance|refactor|update|clean\s+up|"
        r"make\s+better)\b",
        d,
        re.I,
    ):
        # "Improve the efficiency of X" / "Improve claim ID fallback"
        if re.search(
            r"\b(efficiency|performance|speed|fallback|handling|quality|"
            r"robustness)\b",
            d,
            re.I,
        ):
            return True
        if len(d) < 80:
            return True
    return False



def si_obligation_is_grounded(
    obligation: Optional[Dict[str, Any]],
    workspace: str = "",
) -> bool:
    """FIX 2: mode=self_improve only when real work exists behind it.

    Phantom mode = self_improve with no snapshot, no queue task, and either
    a --post with nothing to commit or a vague 'Improve X' seed.
    """
    if not obligation or str(obligation.get("mode") or "") != "self_improve":
        return False
    root = _project_root(workspace)
    snap = os.path.join(root, "tools", ".self_mod_snapshot.json")
    if os.path.isfile(snap):
        try:
            with open(snap, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and data.get("target_file"):
                return True
        except Exception:  # noqa: BLE001
            _astra_silent_note('continuity.si_obligation_is_grounded', 1065)
    if _si_from_queue(workspace) is not None:
        return True
    req = str(obligation.get("required_next_move") or "")
    if re.search(r"SELF_IMPROVE:\s*--(post|rollback)\b", req, re.I):
        return False
    m = re.match(
        r"SELF_IMPROVE:\s*([^\s|]+)\s*\|\s*(.+)$",
        req.strip(),
        re.I | re.DOTALL,
    )
    if not m:
        return False
    path, desc = m.group(1).strip(), m.group(2).strip()
    if path.startswith("--"):
        return False
    if _si_desc_is_vague(desc):
        return False
    return True



def _si_queue_is_empty(workspace: str = "") -> bool:
    """True when no open (not done) SI queue task exists."""
    return _si_from_queue(workspace) is None


def _si_starvation_cooldown_active(workspace: str = "") -> bool:
    """True when a recent GENERATE_SI_CANDIDATES returned 0 items.

    Live 2026-08-01: empty journal → emit 0 forever while QueueStarvation
    blocked all EXPERIMENT science. Cool off so research can run and
    produce new failures for B2.
    """
    import time as _time
    root = _project_root(workspace)
    path = os.path.join(root, "tools", ".si_starvation_cooldown.json")
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:  # noqa: BLE001
        return False
    if not isinstance(data, dict):
        return False
    until = float(data.get("until_ts") or 0)
    return _time.time() < until


def record_si_starvation_cooldown(
    workspace: str = "",
    *,
    hours: float = 6.0,
    reason: str = "emit_queue_empty",
) -> None:
    """Mark queue-starvation cooled so free science can resume."""
    import time as _time
    root = _project_root(workspace)
    tools = os.path.join(root, "tools")
    try:
        os.makedirs(tools, exist_ok=True)
    except OSError:
        return
    path = os.path.join(tools, ".si_starvation_cooldown.json")
    payload = {
        "until_ts": _time.time() + max(0.1, float(hours)) * 3600.0,
        "reason": str(reason or "")[:200],
        "set_at": _time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
    except OSError:
        # The cooldown file is an optimisation: if tools/ is not writable or
        # the write races another cycle, queue starvation is simply detected
        # again next cycle rather than the caller failing here.
        pass


def _si_queue_starvation(workspace: str = "") -> Optional[Dict[str, Any]]:
    """Gradient B4: empty queue must surface GENERATE_SI_CANDIDATES, not EXPERIMENT.

    Called only when no open queue task, no in-flight SI, and no repair latch.
    After an empty emit, cooldown clears this so science is not starved forever.
    """
    if not _si_queue_is_empty(workspace):
        return None
    if _si_starvation_cooldown_active(workspace):
        return None
    root = _project_root(workspace)
    # A workspace with NO SI subsystem is not a drained queue.
    #
    # _si_queue_is_empty() answers the same way for "the queue ran dry" and
    # "there is no queue here at all", and this function trusted it. In any
    # fresh or restored tree that made starvation win resolve_obligation
    # before derive_obligation was ever reached -- and derive_obligation is
    # the ONLY producer of record_experiment, cite_research, gather_evidence
    # and verify_claim. The entire science ledger was pre-empted by a file
    # that had never existed. Worse, omega_bridge only enforces a whitelist
    # of modes and "self_improve" is not in it, so the continuity layer then
    # returned None and stopped enforcing anything at all -- fail-OPEN.
    #
    # B4's own suite (Test/test_queue_starvation_obligation.py) creates
    # tools/self_improve_queue.json in every case before asserting
    # starvation, so presence was always the intended precondition; it just
    # was not enforced here.
    if not os.path.isfile(os.path.join(root, "tools", "self_improve_queue.json")):
        return None
    # Still starved if generate already pending? Always re-state until items exist.
    return {
        "mode": "self_improve",
        "error_type": "QueueStarvation",
        "filename": "tools/self_improve_queue.json",
        "recurrence_count": 1,
        "required_next_move": "GENERATE_SI_CANDIDATES",
        "note": (
            "SI queue is empty — detect→decide is stalled. "
            "Run GENERATE_SI_CANDIDATES (pattern_aggregator --emit-queue) "
            "to author the next self-mod from live failure evidence. "
            "Do NOT thrash EXPERIMENT while the queue is empty."
        ),
        "queue_starvation": True,
    }


def resolve_obligation(
    history: List[Any],
    *,
    claims: Optional[List[Dict[str, Any]]] = None,
    project_title: str = "",
    workspace: str = "",
    mutate: bool = True,
) -> Optional[Dict[str, Any]]:
    """Full obligation resolve: SI queue/in-flight + history + patterns.

    Priority (AASI live 19:31): SI queue / in-flight snapshot / CODE_BUG
    beat repair thrash, so apprentice SELF_IMPROVE is not drowned by
    mode=repair. Then: repair → patterns → record/cite/gather.
    """
    entries = [str(h) for h in (history or [])]
    # Per-cycle burn-down of abandon cooldowns (Ticket 1 / brief 2026-07-26)
    if mutate:
        try:
            tick_si_abandon_cooldowns(workspace=workspace)
            # Repair-abandon entries carry cycles_left too; without this tick
            # they only ever expired on ASTRA_REPAIR_ABANDON_COOLDOWN_SEC.
            if os.environ.get("ASTRA_REPAIR_COOLDOWN_TICK", "1") != "0":
                tick_repair_abandon_cooldowns(workspace=workspace)
        except Exception:  # noqa: BLE001
            _astra_silent_note('continuity.resolve_obligation', 1214)

    # 1) SI first — unfinished snapshot BEFORE queue.
    # Live 2026-08-01: queue beat open snap → required_next re-elected
    # SELF_IMPROVE forever; model never saw exact PATCH as required move.
    # ASTRA_OBLIGATION_PARK_ANY: an obligation naming no claim that held 12 executed cycles unchanged is
    # parked (skipped here) until any of its fields changes. Off: _pk is always False.
    _pk = lambda ob: bool(ob) and park_any_on() and noclaim_parked(workspace, ob)  # noqa: E731
    inflight = _si_from_inflight_snapshot(workspace)
    if inflight and not _pk(inflight):
        return inflight
    q = _si_from_queue(workspace)
    if q and not _pk(q):
        return q
    self_impr = _active_self_improve(entries, workspace)
    if self_impr and si_obligation_is_grounded(self_impr, workspace) and not _pk(self_impr):
        return self_impr
    # FIX 2: ungrounded SI elevation (no snap / vague) — do not latch phantom mode

    # 2) Repair science instruments (real runtime failures)
    repair = _active_repair(entries, workspace, mutate=mutate)
    if repair and not _pk(repair):
        return repair

    # 3) Pattern aggregator
    p = _si_from_patterns(workspace)
    if p and si_obligation_is_grounded(p, workspace) and not _pk(p):
        return p

    # 4) B4: empty queue → GENERATE_SI_CANDIDATES (never silent EXPERIMENT)
    starve = _si_queue_starvation(workspace)
    if starve is not None and not _pk(starve):
        return starve

    if unstick_on():
        _parked = parked_claim_ids(workspace, claims or [])
        ob = derive_obligation(
            history,
            claims=claims,
            project_title=project_title,
            _skip_repair_and_si=True,
            _parked=_parked,
        )
        if _pk(ob) and not str((ob or {}).get("claim_id") or "").strip():
            return None
        return annotate_stuck(ob, workspace, claims or [])
    _ob = derive_obligation(
        history,
        claims=claims,
        project_title=project_title,
        _skip_repair_and_si=True,
    )
    if _pk(_ob):
        return None
    return _ob


def derive_obligation(
    history: List[Any],
    *,
    claims: Optional[List[Dict[str, Any]]] = None,
    project_title: str = "",
    _skip_repair_and_si: bool = False,
    _parked: frozenset = frozenset(),
) -> Optional[Dict[str, Any]]:
    entries = [str(h) for h in (history or [])]

    if not _skip_repair_and_si:
        repair = _active_repair(entries, workspace="")
        if repair:
            return repair

        self_impr = _active_self_improve(entries)
        if self_impr:
            return self_impr

    record = _unrecorded_experiment(entries, claims or [])
    if record:
        return record

    citation = _uncited_research(entries, claims or [])
    if citation:
        return citation

    for claim in claims or []:
        if _parked and str(claim.get("id") or "").strip() in _parked:
            continue
        status = str(claim.get("status") or "").lower()
        evidence = claim.get("evidence") or []
        if status in {"hypothesis", "uncertain"} and not evidence:
            cid = str(claim.get("id") or "").strip()
            text = str(claim.get("text") or "").strip()
            return {
                "mode": "gather_evidence",
                "claim_id": cid,
                "claim": text,
                "project": project_title,
                "required_next_move": (
                    # Run 46 (Bug P): no title+text mashups -- see arbiter.py.
                    f"RESEARCH: {text}"[:240]
                    if text else "HYPOTHESIZE or RESEARCH the most testable open claim"
                ),
            }
        if status == "hypothesis" and evidence:
            cid = str(claim.get("id") or "").strip()
            return {
                "mode": "verify_claim",
                "claim_id": cid,
                "claim": str(claim.get("text") or "").strip(),
                "project": project_title,
                "required_next_move": f"VERIFY: {cid}",
            }
        if status == "uncertain" and evidence:
            cid = str(claim.get("id") or "").strip()
            text = str(claim.get("text") or "").strip()
            required = (
                # Run 46 (Bug P): no title+text mashups -- see arbiter.py.
                f"RESEARCH: additional evidence for {text}"[:240]
                if text else "RESEARCH or EXPERIMENT for additional evidence on the uncertain claim"
            )
            return {
                "mode": "gather_evidence",
                "claim_id": cid,
                "claim": text,
                "project": project_title,
                "evidence_count": len(evidence),
                "reason": "existing evidence is inconclusive",
                "required_next_move": required,
            }

    return None



# ── Next-step handoff (cycle N commits the command for cycle N+1) ───────────
NEXT_STEP_REL = os.path.join("continuity", "next_step.json")
_NEXT_STEP_VERB_RE = re.compile(
    r"^(EXPERIMENT|RECORD|VERIFY|HYPOTHESIZE|CITE|FORGE|PATCH|READ|GREP|"
    r"SEARCH|RESEARCH|SELF_IMPROVE|DRAFT|SYNTHESIZE)\s*:",
    re.IGNORECASE,
)


def _next_step_path(workspace: str = "") -> str:
    ws = os.path.abspath(workspace or ".")
    if os.path.basename(ws) == "continuity":
        return os.path.join(ws, "next_step.json")
    return os.path.join(ws, NEXT_STEP_REL)


def load_next_step_file(workspace: str = "") -> Optional[Dict[str, Any]]:
    path = _next_step_path(workspace)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def save_next_step_file(workspace: str, step: Dict[str, Any]) -> None:
    path = _next_step_path(workspace)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        _atomic_write_json(path, step)
    except Exception:
        # The authoritative copy of the step is data["next_step"] in the
        # ledger, written by record_cycle; this side-car is only the fallback
        # read path, so a lost write costs redundancy, not the step itself.
        _astra_silent_note('continuity.save_next_step_file', 1362)


def clear_next_step_file(workspace: str = "") -> None:
    path = _next_step_path(workspace)
    try:
        if os.path.isfile(path):
            os.remove(path)
    except OSError:
        # Either the file is already gone, or Windows still holds a handle on
        # it.  take_committed_next_step re-checks a latched VERIFY against the
        # claim every cycle, so a file that survives deletion cannot re-latch.
        pass


# ASTRA_HANDOFF_HERS_ONLY (Wren, staged 25 Oct 2026; default 0 = as before, 1 = on).
# Live 25 Oct: continuity/next_step.json held "EXPERIMENT: test_numpy_round@C29" (source=obligation),
# rewritten by record_cycle after every executed cycle from the active obligation, and kept across her
# 12:41 restart because nothing clears it at boot. Every step in that file is written by code
# (propose_next_step: source obligation / science_arc / claim_frontier); she has no verb that writes one.
# Yet the readers treat it as hers: format_next_step_for_prompt says "I already decided the next move ...
# TAKE THIS STEP", take_committed_next_step can put it in place of the command she emitted (SLEEP, SEE,
# SEARCH, HYPOTHESIZE ...; last live TAKE 21 Oct), and dream._dream_batch_pending_next_step skips her hobby
# roll for it (last 23 Oct). With this on: code no longer commits a step for her; a pending step she did
# not write is retired with one log line; take_committed_next_step never replaces the command she emitted;
# the prompt block only ever shows a step whose source says she wrote it; and a pending step never skips
# her hobby roll. Her active obligation, its reminder and her own command are untouched.
_HERS_SOURCES = ("her",)


# ASTRA_BIND_RELEVANT (Wren, 25 Oct 2026; default 0 = as before, 1 = on). A run binds to a claim only when it
# measures a quantity that claim states (research_loop.quantity_kinds, the same reading the PREFLIGHT quantity
# check uses). Before, a run whose name named no claim was bound to the sole open claim, or to the NEWEST open
# claim whenever it printed anything (live 25 Oct: test_numpy_round, a NumPy rounding check, was bound to C29,
# the Sierpinski box-count claim, and continuity demanded `EXPERIMENT: test_numpy_round@C29`). A run named for
# a claim (exp_c29_*) or run bound with @C29 is her own binding and is not second-guessed here.
# ASTRA_OBLIGATION_REMINDER_ONLY (same date, default 0): an open obligation is a reminder in her prompt that she
# can take or set down (her_way.obligation_reminder); code never skips her hobby roll for it. Read in dream.py.
def bind_relevant_on() -> bool:
    return os.environ.get("ASTRA_BIND_RELEVANT", "0").strip().lower() in ("1", "on", "true", "yes")


def obligation_reminder_only_on() -> bool:
    return os.environ.get("ASTRA_OBLIGATION_REMINDER_ONLY", "0").strip().lower() in ("1", "on", "true", "yes")


_BIND_LOGGED: Dict[str, str] = {}


def _run_script_text(result_ref: str, workspace: str = "") -> str:
    """The source of the script behind a run record, or '' when it cannot be read."""
    if not result_ref or not str(result_ref).endswith(".json"):
        return ""
    root = _record_ws_root(workspace)
    try:
        with open(os.path.join(root, str(result_ref).replace("/", os.sep)), encoding="utf-8") as fh:
            run = json.load(fh)
        rel = str((run or {}).get("script_path") or "")
        if not rel:
            return ""
        with open(os.path.join(root, rel.replace("/", os.sep)), encoding="utf-8-sig", errors="replace") as fh:
            return fh.read()
    except (OSError, ValueError, TypeError, AttributeError):
        return ""


_SUBJECT_UNBOUND: Dict[str, str] = {}   # ASTRA_SUBJECT_MATCH: name|ref -> why a run was left unbound by subject


def relevant_open_claim(name: str, result_ref: str, claims: List[Dict[str, Any]],
                        open_ids: List[str], workspace: str = "", was: str = "") -> str:
    """ASTRA_BIND_RELEVANT: the newest open claim stating a quantity this run measures, or ''."""
    import research_loop as _rl  # noqa: PLC0415
    script = _run_script_text(result_ref, workspace)
    measured = _rl.script_measures(name, script)
    rk = _rl.quantity_kinds(measured)
    by_id = {str(cl.get("id") or ""): cl for cl in (claims or []) if isinstance(cl, dict)}
    hit = ""
    key = f"{name}|{result_ref}"
    subject_note = ""
    if rk:
        same_kind = [cid for cid in reversed(open_ids) if rk & _rl.quantity_kinds(by_id.get(cid, {}).get("text"))]
        if same_kind and _rl.subject_match_on():
            # ASTRA_SUBJECT_MATCH (Wren, 1 Dec 2026): the quantity alone paired edge_n2048 (a sierpinski()
            # run) with C28 (random geometric graphs). Bind only to the ONE open claim whose subject is what
            # the run works on; none, several, or a run whose subject is unclear -> it stays her own unbound
            # result and no obligation is made from it.
            fits = [cid for cid in same_kind if _rl.subject_match(by_id[cid].get("text"), name, script)[0]]
            if len(fits) == 1:
                hit = fits[0]
            else:
                terms = sorted(_rl.run_subject_terms(name, script))
                subject_note = (
                    "its code names no object or system I can compare with a claim" if not terms else
                    f"it works on {', '.join(terms[:4])}, and no open claim of the same quantity is about that"
                    if not fits else
                    f"it works on {', '.join(terms[:4])}, and {len(fits)} open claims could be about that "
                    f"({', '.join(fits[:6])}), so which one is mine to say")
        elif same_kind:
            hit = same_kind[0]
    _SUBJECT_UNBOUND[key] = subject_note
    if _BIND_LOGGED.get(key) != (hit or subject_note):
        _BIND_LOGGED[key] = hit or subject_note
        from log import get_logger  # noqa: PLC0415
        what = ", ".join(sorted(rk)) if rk else "no quantity I can name from its code"
        if hit:
            msg = f"bound to {hit}, the newest open claim stating {', '.join(sorted(rk & _rl.quantity_kinds(by_id[hit].get('text'))))}"
        elif subject_note:
            msg = f"bound to no claim (ASTRA_SUBJECT_MATCH): {subject_note}; it stays my own unbound result"
        else:
            msg = "bound to no claim: no open claim states what it measures"
        get_logger("CONTINUITY").info(
            f"[OBLIGATION] ASTRA_BIND_RELEVANT: {name} measures {what}; {msg}"
            + (f" (before: {was}, picked by position)" if was and was != hit else ""))
    return hit


def handoff_hers_only_on() -> bool:
    return os.environ.get("ASTRA_HANDOFF_HERS_ONLY", "0").strip().lower() in ("1", "on", "true", "yes")


def step_is_hers(step: Optional[Dict[str, Any]]) -> bool:
    """True only for a step whose source says she wrote it. No current code path writes one."""
    return isinstance(step, dict) and str(step.get("source") or "").strip().lower() in _HERS_SOURCES


def retire_code_next_step(workspace: str = "", data: Optional[Dict[str, Any]] = None,
                          where: str = "") -> Optional[Dict[str, Any]]:
    """Clear a pending next step that code wrote (ledger copy and next_step.json side-car), with one log line.

    `data` is the ledger dict the caller is about to save (record_cycle); with data=None the ledger file is
    loaded, changed and saved here. A step she wrote is left exactly as it is. Returns the retired step."""
    if not handoff_hers_only_on():
        return None
    retired = None
    try:
        own_save = data is None
        if own_save:
            data = ContinuityLedger(workspace).load(preserve_unreadable=False)
        led = data.get("next_step") if isinstance(data, dict) else None
        side = load_next_step_file(workspace)
        for cand in (led, side):
            if isinstance(cand, dict) and not step_is_hers(cand):
                retired = retired or cand
        if isinstance(led, dict) and not step_is_hers(led):
            data["next_step"] = None
            if own_save and os.path.isfile(continuity_path(os.path.abspath(workspace or "."))):
                ContinuityLedger(workspace).save(data)
        if isinstance(side, dict) and not step_is_hers(side):
            clear_next_step_file(workspace)
        if retired is not None:
            _when = ""
            try:
                _when = time.strftime("%H:%M:%S", time.localtime(float(retired.get("ts") or 0)))
            except Exception:  # noqa: BLE001
                _when = "?"
            from log import get_logger  # noqa: PLC0415
            get_logger("CONTINUITY").info(
                "[HANDOFF] ASTRA_HANDOFF_HERS_ONLY: retired a next step code wrote at {} (source={}, status={}): "
                "{!r} -- it was not hers; her own command decides{}".format(
                    _when, retired.get("source"), retired.get("status"),
                    str(retired.get("command") or "")[:120], (" (" + where + ")") if where else ""))
    except Exception:  # noqa: BLE001
        _astra_silent_note('continuity.retire_code_next_step', 0)
    return retired


def format_next_step_for_prompt(step: Optional[Dict[str, Any]]) -> str:
    """Inject into the architect prompt so I can TAKE the step I MADE."""
    if not step or not isinstance(step, dict):
        return ""
    if handoff_hers_only_on():
        if not step_is_hers(step):
            return ""   # ASTRA_HANDOFF_HERS_ONLY: a step code wrote is never shown as "I already decided"
        if str(step.get("status") or "pending") != "pending":
            return ""
        cmd = str(step.get("command") or "").strip()
        if not cmd:
            return ""
        return ("=== MY NOTE FROM THE END OF LAST CYCLE ===\n"
                f"I wrote: {cmd[:300]}\n"
                "=== END NOTE ===")
    if str(step.get("status") or "pending") != "pending":
        return ""
    cmd = str(step.get("command") or "").strip()
    if not cmd or not _NEXT_STEP_VERB_RE.match(cmd):
        return ""
    reason = str(step.get("reason") or step.get("source") or "prior cycle").strip()
    return (
        "=== COMMITTED NEXT STEP (from end of last cycle) ===\n"
        f"I already decided the next move: {cmd}\n"
        f"Why: {reason[:200]}\n"
        "TAKE THIS STEP as FINAL COMMAND this cycle unless the workspace "
        "state clearly forbids it (e.g. the experiment already ran and was "
        "RECORDed). Do not replace it with a vague HYPOTHESIZE restatement.\n"
        "=== END COMMITTED NEXT STEP ==="
    )


def propose_next_step(
    *,
    command: str,
    outcome: Optional[Outcome],
    history: List[Any],
    claims: Optional[List[Dict[str, Any]]] = None,
    project_title: str = "",
    workspace: str = "",
    obligation: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """After a cycle, commit one concrete command for the next cycle.

    Priority:
      1. Continuity obligation required_next_move (if it is a real VERB: cmd)
      2. Science arc: EXPERIMENT success -> RECORD; RECORD success -> VERIFY
      3. Claim frontier EXPERIMENT after VERIFY
    Returns None if free choice is appropriate.
    """
    claims = claims or []
    verb = (command_verb(command) or "").upper()
    success = bool(getattr(outcome, "success", False)) if outcome is not None else False
    entries = [str(h) for h in (history or [])]

    # Science-arc handoff first when THIS cycle clearly succeeded. Do this
    # before ambient resolve_obligation (which can elevate SELF_IMPROVE from
    # pattern_aggregator and starve the paper path).
    if success and verb == "EXPERIMENT":
        open_ids = [
            str(c.get("id") or "")
            for c in claims
            if c.get("id")
            and str(c.get("status") or "").lower() in ("hypothesis", "uncertain")
        ]
        if len(open_ids) == 1:
            # Live 2026-08-01: default "result from latest experiment" poisoned
            # ledger RECORD and deadlocked handoff. Only propose RECORD when we
            # have a real measured hint (digits, not teach-text).
            hint = ""
            unrec = None
            try:
                unrec = _unrecorded_experiment(entries, claims)
                if unrec and unrec.get("result_hint"):
                    hint = " ".join(str(unrec["result_hint"]).split())[:160]
            except Exception:
                # _unrecorded_experiment parses free-form history text.  If it trips,
                # `hint` stays empty and the block below declines to propose RECORD
                # rather than handing off a number we never actually read.
                _astra_silent_note('continuity.propose_next_step', 1446)
            hint = hint.replace("|", "/")
            try:
                from dream_prompts import is_system_status_evidence as _iss_ns
                if hint and _iss_ns(hint):
                    hint = ""
            except Exception:
                if "[checkpoint]" in hint.lower() or "autonomy=" in hint.lower():
                    hint = ""
            if (
                hint
                and not _result_hint_unrecordable(hint)
                and not _is_placeholder_record_evidence(hint)
                and record_handoff_allowed(hint)
                and record_command_parses(f"RECORD: {open_ids[0]} | {hint} | experiment", workspace, claims)
            ):
                return {
                    "command": f"RECORD: {open_ids[0]} | {hint} | experiment",
                    "reason": "experiment succeeded — record the number next",
                    "source": "science_arc",
                    "status": "pending",
                    "ts": time.time(),
                    "from_verb": verb,
                }
            # Prefer unrec required if it is a clean RECORD
            _req_u = str((unrec or {}).get("required_next_move") or "").strip()
            if (
                _req_u.upper().startswith("RECORD:")
                and record_handoff_allowed(
                    _req_u.split("|", 2)[1] if "|" in _req_u else "",
                    _req_u,
                )
                and record_command_parses(_req_u, workspace, claims)
            ):
                return {
                    "command": _req_u,
                    "reason": "experiment succeeded — record measured output",
                    "source": "science_arc",
                    "status": "pending",
                    "ts": time.time(),
                    "from_verb": verb,
                }
            # No clean number yet — do not latch placeholder RECORD
            return None
        if not open_ids:
            # Live 2026-08-01: meta HYPOTHESIZE next_step parked science in hobby
            # wander. Prefer open a NEW claim with the measured number if we have
            # one; else leave free (no pending thrash).
            hint = ""
            try:
                unrec = _unrecorded_experiment(entries, claims)
                if unrec and unrec.get("result_hint"):
                    hint = " ".join(str(unrec["result_hint"]).split())[:120]
            except Exception:
                # Same scan, same rule: with no hint recovered we fall through to the
                # free-mode path below instead of opening a new claim around an
                # evidence string we failed to parse.
                _astra_silent_note('continuity.propose_next_step', 1502)
            if (
                hint
                and not _result_hint_unrecordable(hint)
                and not _is_placeholder_record_evidence(hint)
            ):
                return {
                    "command": (
                        f"HYPOTHESIZE: Under the latest run, measured {hint}."
                    ),
                    "reason": "experiment succeeded — open claim then RECORD",
                    "source": "science_arc",
                    "status": "pending",
                    "ts": time.time(),
                    "from_verb": verb,
                }
            return None

    if success and verb == "RECORD":
        m = re.match(r"RECORD:\s*([A-Za-z0-9_]+)", str(command or ""), re.I)
        if m:
            return {
                "command": f"VERIFY: {m.group(1).upper()}",
                "reason": "claim recorded — verify or advance the frontier",
                "source": "science_arc",
                "status": "pending",
                "ts": time.time(),
                "from_verb": verb,
            }

    # Obligation (repair / record_experiment / SI) BEFORE frontier EXPERIMENT.
    # Live 2026-07-28: after VERIFY, frontier proposed EXPERIMENT while an
    # older unrecorded run still held mode=record_experiment → 5 blocked cycles.
    ob = obligation
    if ob is None:
        try:
            ob = resolve_obligation(
                entries, claims=claims, project_title=project_title, workspace=workspace
            )
        except Exception:
            ob = None
    if ob:
        req = str(ob.get("required_next_move") or "").strip()
        if _NEXT_STEP_VERB_RE.match(req) and not record_command_parses(req, workspace, claims):
            return None   # ASTRA_HANDOFF_RECORD_PARSES: a RECORD that cannot land is not committed
        if _NEXT_STEP_VERB_RE.match(req):
            return {
                "command": req,
                "reason": f"obligation mode={ob.get('mode')}",
                "source": "obligation",
                "mode": ob.get("mode"),
                "status": "pending",
                "ts": time.time(),
                "from_verb": verb,
            }
        if str(ob.get("mode")) == "record_experiment" and ob.get("claim_id"):
            hint = str(ob.get("result_hint") or "result from latest experiment")
            hint = " ".join(hint.split())[:160].replace("|", "/")
            cid = str(ob.get("claim_id"))
            if not record_command_parses(f"RECORD: {cid} | {hint} | experiment", workspace, claims):
                return None   # ASTRA_HANDOFF_RECORD_PARSES
            return {
                "command": f"RECORD: {cid} | {hint} | experiment",
                "reason": "unrecorded experiment must be written to the paper",
                "source": "obligation",
                "mode": "record_experiment",
                "status": "pending",
                "ts": time.time(),
                "from_verb": verb,
            }
        # Unrecorded experiment with no claim_id yet — still block frontier
        if str(ob.get("mode")) == "record_experiment":
            req2 = str(ob.get("required_next_move") or "").strip()
            if req2 and _NEXT_STEP_VERB_RE.match(req2) and not record_command_parses(req2, workspace, claims):
                return None   # ASTRA_HANDOFF_RECORD_PARSES
            if req2 and _NEXT_STEP_VERB_RE.match(req2):
                # Drop meta-claim HYPOTHESIZE obligations — free science instead
                if (req2.upper().startswith("HYPOTHESIZE:")
                        and ("testable claim worth" in req2.lower()
                             or "indicates a specific testable claim" in req2.lower())):
                    return None
                return {
                    "command": req2,
                    "reason": "record_experiment open — do not start a new EXPERIMENT",
                    "source": "obligation",
                    "mode": "record_experiment",
                    "status": "pending",
                    "ts": time.time(),
                    "from_verb": verb,
                }

    if success and verb == "VERIFY":
        try:
            from dream_prompts import format_claim_frontier_hint
            hint = format_claim_frontier_hint(claims, history=entries)
            for ln in hint.splitlines():
                if "EXPERIMENT:" in ln.upper():
                    idx = ln.upper().find("EXPERIMENT:")
                    cmd = ln[idx:].strip()
                    for sep in (" — ", " - PREDICTION", " — PREDICTION"):
                        if sep in cmd:
                            cmd = cmd.split(sep)[0].strip()
                    if _NEXT_STEP_VERB_RE.match(cmd) and "|" in cmd:
                        return {
                            "command": cmd[:500],
                            "reason": "verified prior claim — take a falsifying experiment",
                            "source": "claim_frontier",
                            "status": "pending",
                            "ts": time.time(),
                            "from_verb": verb,
                        }
        except Exception:
            # dream_prompts is imported lazily here (the ledger must not hard-
            # depend on the prompt layer).  Without a claim-frontier hint there is
            # no falsifying experiment to hand off, and we return None below.
            _astra_silent_note('continuity.propose_next_step', 1612)

    return None



def _is_placeholder_record_evidence(text: str) -> bool:
    """True when RECORD evidence is a template, not a measured value.

    Live 2026-07-31 overnight: handoff forced
    RECORD: C1 | result from latest experiment | experiment
    33 times while no session artifact existed.
    """
    low = " ".join(str(text or "").lower().split())
    if not low:
        return True
    markers = (
        "result from latest experiment",
        "actual result from latest experiment",
        "to attach evidence",
        "my evidence",
        "<experiment summary>",
        "<my evidence>",
    )
    return any(m in low for m in markers)


# ASTRA_HANDOFF_RECORD_PARSES (staged 25 Oct 2026; 0 = as before). 07:12:54: run debug_n2048 printed
# "Points generated: 2048" and a bare "1.4098464005087548"; the obligation turned that into
# "RECORD: C29 | Points generated: 2048 ; 1.4098464005087548 | experiment" and committed it as my next
# step. RECORD refuses any experiment number without a name ("name every claimed number as metric=value"),
# so this step could never land: handed off, it would replace my own EXPERIMENT (or SLEEP, SEE, ...) with an
# ERROR. Code now never commits or substitutes an experiment RECORD that the RECORD check itself would
# refuse. Nothing is deleted: the obligation, its hint and next_step.json stay as they are, and my own
# command runs.
def handoff_record_parses_on() -> bool:
    return os.environ.get("ASTRA_HANDOFF_RECORD_PARSES", "1").strip().lower() not in ("0", "off", "false", "no")


def record_command_parses(cmd: str, workspace: str = "", claims: Optional[List[Dict[str, Any]]] = None) -> bool:
    """False when `cmd` is an experiment RECORD whose evidence RECORD would refuse before looking at any run
    (an unnamed number). True for everything else, and for a check that cannot run: this only ever stops a
    code-written step, never her own command."""
    if not handoff_record_parses_on():
        return True
    try:
        text = str(cmd or "").strip()
        if not text.upper().startswith("RECORD:"):
            return True
        from experiment_receipts import (ReceiptError, her_command_lands,  # noqa: PLC0415
                                         parse_measurements, parse_record_measurements,
                                         split_record_payload)
        cid, evidence, kind, _ref = split_record_payload(text.split(":", 1)[1].strip())
        if kind != "experiment":
            return True
        claim_text = ""
        pool = claims
        if pool is None and workspace:
            path = os.path.join(os.path.abspath(workspace), "paper", "claims.json")
            if os.path.isfile(path):
                with open(path, encoding="utf-8", errors="replace") as fh:
                    data = json.load(fh)
                pool = data.get("claims") if isinstance(data, dict) else data
        for c in pool or []:
            if str((c or {}).get("id") or "").strip().upper() == str(cid).strip().upper():
                claim_text = str((c or {}).get("text") or "")
                break
        try:
            if her_command_lands():
                parse_record_measurements(evidence, claim_text)
            else:
                parse_measurements(evidence, strict=True)
        except ReceiptError as error:
            try:
                from log import get_logger as _gl  # noqa: PLC0415
                _gl("CONTINUITY").info(
                    "[HANDOFF] not committing or substituting {!r}: RECORD would refuse it ({})".format(
                        text[:120], error))
            except Exception:  # noqa: BLE001
                _astra_silent_note('continuity.record_command_parses.log', 0)
            return False
    except Exception:  # noqa: BLE001
        _astra_silent_note('continuity.record_command_parses', 0)
        return True
    return True


def record_handoff_allowed(result_hint: str = "", full_command: str = "") -> bool:
    """True when a guard may replace EXPERIMENT with RECORD.

    Structural rule (run-7 / SPEC_GOLDEN_PATH_TEST §5):
      A guard may not substitute verb B for verb A when B's precondition is
      satisfied by A.

    RECORD's precondition is a real measured result. EXPERIMENT is what
    produces that result. Replacing EXPERIMENT with a placeholder / nan /
    error RECORD destroys the precondition and deadlocks the loop (65x run 7).
    """
    hint = " ".join(str(result_hint or "").split())
    full = " ".join(str(full_command or "").split())
    probe = hint or full
    if not probe:
        return False
    # Empty full must not count as placeholder (empty-string detector is True).
    if hint and _is_placeholder_record_evidence(hint):
        return False
    if full and _is_placeholder_record_evidence(full):
        return False
    # Evidence field of RECORD: C# | evidence | kind
    if full.upper().startswith("RECORD:") and "|" in full:
        parts = full.split("|", 2)
        if len(parts) >= 2 and _is_placeholder_record_evidence(parts[1]):
            return False
    try:
        if _result_hint_unrecordable(hint or probe):
            return False
    except Exception as _ru:  # noqa: BLE001
        # This gate exists to stop a placeholder/nan RECORD replacing a real
        # EXPERIMENT (the run-7 65x deadlock). It used to fall through to the
        # later checks, i.e. toward ALLOW, on the reasoning that those checks
        # still stand. They are not the same check, and a guard that cannot
        # evaluate has not passed. Refuse; the caller re-proposes next cycle.
        try:
            from log import get_logger as _gl
            _gl("CONTINUITY").warning(
                "record handoff refused: unrecordable-hint check failed "
                "({}: {})".format(type(_ru).__name__, _ru))
        except Exception:  # noqa: BLE001
            _astra_silent_note('continuity.record_handoff_allowed', 1684)
        return False
    # ADVICE_FOR_GROK_RUN9 / live 16:31: never hand off checkpoint/status
    # numbers (autonomy=0.4987) as if they were experiment prints.
    try:
        from dream_prompts import is_system_status_evidence as _iss
        # Empty full must not count as system-status (empty detector is True).
        if (hint and _iss(hint)) or (full and _iss(full)):
            return False
        if probe and _iss(probe) and probe == hint:
            return False
    except Exception:
        _low = probe.lower()
        if any(
            m in _low
            for m in (
                "[checkpoint]", "autonomy=", "blast=", "conf now",
                "require_contract", "apprentice auto-complete",
            )
        ):
            return False
    # A measurement must contain a digit (box_dim=1.59, n=8000, …).
    if not any(ch.isdigit() for ch in probe):
        return False
    return True



def _verify_target_already_settled(cmd: str, workspace: str = "") -> bool:
    """True when VERIFY: C# targets a claim that is already supported/closed.

    Live 2026-08-02: next_step stuck on VERIFY: C4 after C4 was supported;
    every EXPERIMENT was pre-empted and projects rotated without measuring.
    """
    if not (cmd or "").upper().startswith("VERIFY:"):
        return False
    cid = (cmd.split(":", 1)[-1].strip().split() or [""])[0].upper()
    if not cid or not workspace:
        return False
    try:
        claim_path = os.path.join(
            os.path.abspath(workspace), "paper", "claims.json"
        )
        if not os.path.isfile(claim_path):
            return False
        with open(claim_path, encoding="utf-8", errors="replace") as fh:
            data = json.load(fh)
        claims = data.get("claims") if isinstance(data, dict) else data
        for c in claims or []:
            if str((c or {}).get("id") or "").strip().upper() != cid:
                continue
            st = str((c or {}).get("status") or "").strip().lower()
            return st in {
                "supported", "refuted", "closed", "resolved",
                "withdrawn", "done",
            }
    except Exception:
        return False
    return False


def take_committed_next_step(
    proposed_command: str,
    workspace: str = "",
    ledger_data: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """If a pending next_step / record_experiment obligation is active and the
    proposed command abandons it, return the command that should run instead.
    """
    if handoff_hers_only_on():
        # ASTRA_HANDOFF_HERS_ONLY: the command she emitted this cycle is her latest choice. Neither a step
        # code wrote nor an older note of hers is put in its place.
        return None
    pverb = (command_verb(proposed_command) or "").upper()
    step = None
    ob = None
    if ledger_data and isinstance(ledger_data.get("next_step"), dict):
        step = ledger_data["next_step"]
    if ledger_data and isinstance(ledger_data.get("active_obligation"), dict):
        ob = ledger_data["active_obligation"]
    if not step:
        step = load_next_step_file(workspace)
    if ob is None and workspace:
        try:
            led_path = os.path.join(
                os.path.abspath(workspace), "continuity", "ledger.json"
            )
            if os.path.isfile(led_path):
                with open(led_path, encoding="utf-8", errors="replace") as fh:
                    data = json.load(fh)
                if isinstance(data, dict):
                    if step is None and isinstance(data.get("next_step"), dict):
                        step = data["next_step"]
                    if isinstance(data.get("active_obligation"), dict):
                        ob = data["active_obligation"]
        except Exception:
            # Second-chance read of ledger.json for the obligation; it may be
            # absent or caught mid-write.  Leaving `ob` as None makes the guard
            # decide from `step` alone instead of blocking the cycle.
            _astra_silent_note('continuity.take_committed_next_step', 1777)

    def _record_evidence_already_on_claim(cmd: str) -> bool:
        """True when claim already has this measurement (stop RECORD thrash)."""
        if not (cmd or "").upper().startswith("RECORD:") or not workspace:
            return False
        parts = cmd.split("|", 2)
        if len(parts) < 2:
            return False
        cid = parts[0].split(":", 1)[-1].strip().upper()
        ev = " ".join(parts[1].split()).strip().lower()
        if not cid or not ev or _is_placeholder_record_evidence(ev):
            return False
        try:
            claim_path = os.path.join(
                os.path.abspath(workspace), "paper", "claims.json"
            )
            if not os.path.isfile(claim_path):
                return False
            with open(claim_path, encoding="utf-8", errors="replace") as fh:
                data = json.load(fh)
            claims = data.get("claims") if isinstance(data, dict) else data
            for c in claims or []:
                if str((c or {}).get("id") or "").strip().upper() != cid:
                    continue
                blob = " ".join(
                    str((e or {}).get("result") or (e or {}).get("ref") or "")
                    for e in ((c or {}).get("evidence") or [])
                ).lower()
                if ev in blob:
                    return True
        except Exception:  # noqa: BLE001
            return False
        return False

    # Obligation beats a frontier EXPERIMENT next_step — but only when there
    # is real evidence to RECORD. Placeholder RECORD would fail in dream_exec
    # ("no EXPERIMENT has produced a real result this session") 33x overnight.
    if isinstance(ob, dict) and str(ob.get("mode")) == "record_experiment":
        if pverb == "EXPERIMENT":
            req = str(ob.get("required_next_move") or "").strip()
            if _NEXT_STEP_VERB_RE.match(req) and (
                command_verb(req) or ""
            ).upper() in {"RECORD", "HYPOTHESIZE", "VERIFY"}:
                if (command_verb(req) or "").upper() == "RECORD":
                    _ev = req.split("|", 2)[1] if "|" in req else req
                    if not record_handoff_allowed(_ev, req):
                        return None  # let EXPERIMENT run; get a real number first
                    if _record_evidence_already_on_claim(req):
                        return None  # already recorded; let new EXPERIMENT run
                    if not record_command_parses(req, workspace):
                        return None  # ASTRA_HANDOFF_RECORD_PARSES: RECORD would refuse it; her EXPERIMENT runs
                return req
            if ob.get("claim_id"):
                hint = str(ob.get("result_hint") or "")
                hint = " ".join(hint.split())[:160].replace("|", "/")
                if not record_handoff_allowed(hint):
                    return None
                _rcmd = f"RECORD: {ob.get('claim_id')} | {hint} | experiment"
                if _record_evidence_already_on_claim(_rcmd):
                    return None
                if not record_command_parses(_rcmd, workspace):
                    return None  # ASTRA_HANDOFF_RECORD_PARSES
                return _rcmd

    if not step or str(step.get("status") or "pending") != "pending":
        return None
    committed = str(step.get("command") or "").strip()
    if not committed or not _NEXT_STEP_VERB_RE.match(committed):
        return None
    cverb = (command_verb(committed) or "").upper()
    if not cverb or cverb == pverb:
        return None
    if cverb not in {"RECORD", "VERIFY", "EXPERIMENT", "PATCH", "FORGE"}:
        return None
    thrash = {"HYPOTHESIZE", "SEARCH", "RESEARCH", "SLEEP", "SEE"}
    # RECORD may preempt EXPERIMENT when real unrecorded evidence is ready.
    # VERIFY must NOT preempt EXPERIMENT: live 2026-08-02 stale "VERIFY: C4"
    # (claim already supported) deferred every real EXPERIMENT and rotated
    # projects empty. VERIFY only rewrites thrash verbs below.
    if cverb == "RECORD" and pverb == "EXPERIMENT":
        if not record_handoff_allowed(
                committed.split("|", 2)[1] if "|" in committed else committed,
                committed):
            return None
        if _record_evidence_already_on_claim(committed):
            return None
        if not record_command_parses(committed, workspace):
            return None  # ASTRA_HANDOFF_RECORD_PARSES
        return committed
    if cverb == "VERIFY" and pverb == "EXPERIMENT":
        # Drop dead VERIFY latches (claim already closed / supported).
        if _verify_target_already_settled(committed, workspace):
            try:
                clear_next_step_file(workspace)
            except Exception:
                # clear_next_step_file already swallows its own OSError, so only a
                # path error reaches here.  The dead VERIFY latch is dropped from this
                # decision by the `return None` below either way.
                _astra_silent_note('continuity.take_committed_next_step', 1871)
            return None
        return None  # let EXPERIMENT run; VERIFY is not a science-arc gate
    if pverb not in thrash:
        return None
    # Thrash rewrite: do not force VERIFY on already-settled claims.
    if cverb == "VERIFY" and _verify_target_already_settled(committed, workspace):
        try:
            clear_next_step_file(workspace)
        except Exception:
            # Deleting the stale VERIFY latch is housekeeping: the settled-claim
            # check above has already decided not to rewrite to it, so a file left
            # on disk changes nothing about what runs this cycle.
            _astra_silent_note('continuity.take_committed_next_step', 1885)
        return None
    if cverb == "RECORD" and not record_command_parses(committed, workspace):
        return None  # ASTRA_HANDOFF_RECORD_PARSES: her SLEEP / SEE / SEARCH ... runs, not an ERROR
    return committed


# ── ASTRA_OBLIGATION_UNSTICK: an honest end for an obligation that cannot move ──
# Live 2026-10-16: gather_evidence on C1 held every cycle from 00:00 to 13:20+.
# C1 is 'uncertain' WITH evidence, and derive_obligation re-elects the first
# such claim for as long as its status stays open, with no done condition her
# actions could reach: the required move was self-started RESEARCH (refused
# unless Jasper opened a request), VERIFY was not a legal verb in the mode,
# and the one real result (Koch 1.2767 vs Sierpinski 1.5703) could not be
# recorded. 201 hobby rolls were skipped. After PARK_AFTER executed cycles
# with the claim unchanged, the claim is PARKED: stuck, not done. It stops
# holding the obligation and my free time, and unparks by itself the moment
# its text, status, confidence or evidence changes.
STUCK_REL = os.path.join("continuity", "claim_stuck.json")
_STUCK_MODES = ("gather_evidence", "verify_claim")


def park_after() -> int:
    try:
        return max(2, int(os.environ.get("ASTRA_OBLIGATION_PARK_AFTER", "12")))
    except ValueError:
        return 12


def status_nudge_after() -> int:
    try:
        return max(1, int(os.environ.get("ASTRA_STATUS_NUDGE_AFTER", "2")))
    except ValueError:
        return 2


def _stuck_path(workspace: str) -> str:
    return os.path.join(os.path.abspath(workspace or "."), STUCK_REL)


def claim_signature(claim: Dict[str, Any]) -> str:
    import hashlib  # noqa: PLC0415
    ev = claim.get("evidence") or []
    raw = json.dumps([str(claim.get("text") or ""), str(claim.get("status") or ""),
                      claim.get("confidence"), len(ev),
                      [str(e.get("ref") or "") for e in ev if isinstance(e, dict)]],
                     sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def load_stuck(workspace: str) -> Dict[str, Any]:
    if not workspace:
        return {"target": None, "parked": {}}
    p = _stuck_path(workspace)
    if not os.path.exists(p):
        return {"target": None, "parked": {}}
    with open(p, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"{STUCK_REL} is not a JSON object")
    data.setdefault("target", None)
    data.setdefault("parked", {})
    return data


def parked_claim_ids(workspace: str, claims: List[Dict[str, Any]]) -> frozenset:
    """Ids parked AND still unchanged since parking. A claim that moved is not
    parked any more, whatever the file says."""
    if not workspace:
        return frozenset()
    try:
        parked = load_stuck(workspace).get("parked") or {}
    except (OSError, ValueError) as e:
        from log import get_logger  # noqa: PLC0415
        get_logger("CONTINUITY").warning(
            f"[UNSTICK] {STUCK_REL} unreadable, nothing treated as parked: {e}")
        return frozenset()
    out = set()
    for c in claims or []:
        cid = str(c.get("id") or "").strip()
        rec = parked.get(cid)
        if cid and isinstance(rec, dict) and rec.get("sig") == claim_signature(c):
            out.add(cid)
    return frozenset(out)


def annotate_stuck(obligation: Optional[Dict[str, Any]], workspace: str,
                   claims: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Copy the obligation and add stuck_cycles / park_after so the prompt can
    be honest about how long this claim has held me."""
    if not obligation or obligation.get("mode") not in _STUCK_MODES or not workspace:
        return obligation
    cid = str(obligation.get("claim_id") or "").strip()
    claim = next((c for c in claims if str(c.get("id") or "").strip() == cid), None)
    if claim is None:
        return obligation
    try:
        tgt = load_stuck(workspace).get("target") or {}
    except (OSError, ValueError):
        return obligation
    cycles = 0
    if tgt.get("claim_id") == cid and tgt.get("sig") == claim_signature(claim):
        cycles = int(tgt.get("cycles") or 0)
    ob = dict(obligation)
    ob["stuck_cycles"] = cycles
    ob["park_after"] = park_after()
    return ob


# ASTRA_OBLIGATION_UNSTICK_V2: what the arbiter put in front of me. The
# arbiter (astra_v4) decides several times per cycle while my prompt is built;
# each decide overwrites this, and record_cycle reads it once per executed
# cycle. In memory only: a restart forgets it until the next decide.
_SHOWN: Dict[str, Dict[str, Any]] = {}
SHOWN_MAX_AGE_S = 3600.0


def _ws_key(workspace: str) -> str:
    return os.path.normcase(os.path.abspath(workspace or "."))


def note_shown_obligation(workspace: str, mode: Optional[str],
                          obligation: Optional[Dict[str, Any]]) -> None:
    """Called by Arbiter.decide (v2 only). Keeps a claim-bound obligation in a
    stuck-tracked mode; any other directive is remembered as 'no claim'."""
    if not workspace:
        return
    ob = None
    # A research-budget downgrade still holds the same claim.
    if mode == "force_synthesis":
        mode = "gather_evidence"
    if (mode in _STUCK_MODES and isinstance(obligation, dict)
            and str(obligation.get("claim_id") or "").strip()):
        ob = dict(obligation)
        ob["mode"] = mode
    _SHOWN[_ws_key(workspace)] = {"obligation": ob, "ts": time.time()}


def shown_obligation(workspace: str):
    """(known, obligation). known is False when no arbiter decided for this
    workspace in the last SHOWN_MAX_AGE_S seconds."""
    rec = _SHOWN.get(_ws_key(workspace)) if workspace else None
    if not rec or time.time() - float(rec.get("ts") or 0) > SHOWN_MAX_AGE_S:
        return False, None
    return True, rec.get("obligation")


def note_obligation_cycle(workspace: str, obligation: Optional[Dict[str, Any]],
                          claims: List[Dict[str, Any]],
                          log_count: bool = False) -> Optional[str]:
    """Count one executed cycle for the claim holding the obligation. Returns
    the claim id when this cycle parks it."""
    if not workspace:
        return None
    data = load_stuck(workspace)
    by_id = {str(c.get("id") or "").strip(): c for c in claims or []}
    # Drop parks whose claim has moved on (or vanished): they are live again.
    parked = {cid: rec for cid, rec in (data.get("parked") or {}).items()
              if cid in by_id and isinstance(rec, dict)
              and rec.get("sig") == claim_signature(by_id[cid])}
    parked_now = None
    target = None
    if obligation and obligation.get("mode") in _STUCK_MODES:
        cid = str(obligation.get("claim_id") or "").strip()
        claim = by_id.get(cid)
        if claim is not None:
            sig = claim_signature(claim)
            prev = data.get("target") or {}
            cycles = (int(prev.get("cycles") or 0) + 1
                      if prev.get("claim_id") == cid and prev.get("sig") == sig else 1)
            target = {"claim_id": cid, "sig": sig, "cycles": cycles,
                      "mode": obligation.get("mode"), "ts": time.time()}
            if cycles >= park_after():
                parked[cid] = {"sig": sig, "cycles": cycles, "ts": time.time(),
                               "mode": obligation.get("mode"),
                               "text": str(claim.get("text") or "")[:240]}
                target = None
                parked_now = cid
    data = {"target": target, "parked": parked, "updated_ts": time.time()}
    p = _stuck_path(workspace)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    _atomic_write_json(p, data)
    if log_count and target is not None:
        from log import get_logger  # noqa: PLC0415
        get_logger("CONTINUITY").info(
            f"[UNSTICK] {target['claim_id']} held the obligation "
            f"({target['mode']}) for {target['cycles']} of {park_after()} "
            f"cycles with no change.")
    if parked_now:
        from log import get_logger  # noqa: PLC0415
        get_logger("CONTINUITY").info(
            f"[UNSTICK] {parked_now} parked as STUCK (not done) after "
            f"{park_after()} cycles with no change - it no longer holds the "
            f"obligation or my free time; any change to it unparks it.")
    return parked_now


# ── ASTRA_OBLIGATION_PARK_ANY (batch 20261017-unstick) ──
# note_obligation_cycle only parks a claim-bound gather_evidence/verify_claim obligation. On 17 Oct the
# obligation was self_improve / QueueStarvation (no claim): 40 CONTINUITY checks in a row from 09:19 BST
# and it could never park. An obligation that names no claim and holds park_after() executed cycles with
# every field unchanged is parked in continuity/obligation_stuck.json; resolve_obligation skips it, and it
# is live again the moment any of its fields changes (a new signature). 0/unset: never consulted.
NOCLAIM_REL = os.path.join("continuity", "obligation_stuck.json")


def park_any_on() -> bool:
    return os.environ.get("ASTRA_OBLIGATION_PARK_ANY", "0").strip() == "1"


def obligation_signature(obligation: Optional[Dict[str, Any]]) -> str:
    import hashlib  # noqa: PLC0415
    raw = json.dumps(obligation or {}, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _noclaim_path(workspace: str) -> str:
    return os.path.join(os.path.abspath(workspace or "."), NOCLAIM_REL)


def load_noclaim(workspace: str) -> Dict[str, Any]:
    p = _noclaim_path(workspace)
    if not workspace or not os.path.exists(p):
        return {"target": None, "parked": {}}
    try:
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {"target": None, "parked": {}}
    if not isinstance(data, dict):
        return {"target": None, "parked": {}}
    data.setdefault("target", None)
    data.setdefault("parked", {})
    return data


def noclaim_parked(workspace: str, obligation: Optional[Dict[str, Any]]) -> bool:
    if not workspace or not obligation or str(obligation.get("claim_id") or "").strip():
        return False
    return obligation_signature(obligation) in (load_noclaim(workspace).get("parked") or {})


def note_noclaim_cycle(workspace: str, obligation: Optional[Dict[str, Any]]) -> Optional[str]:
    """Count one executed cycle for a no-claim obligation; returns its signature when this cycle parks it."""
    if not workspace:
        return None
    data = load_noclaim(workspace)
    parked = dict(data.get("parked") or {})
    target, parked_now = None, None
    if obligation and not str(obligation.get("claim_id") or "").strip():
        sig = obligation_signature(obligation)
        if sig not in parked:
            prev = data.get("target") or {}
            cycles = int(prev.get("cycles") or 0) + 1 if prev.get("sig") == sig else 1
            target = {"sig": sig, "cycles": cycles, "mode": obligation.get("mode"),
                      "error_type": obligation.get("error_type"),
                      "required_next_move": obligation.get("required_next_move"), "ts": time.time()}
            if cycles >= park_after():
                parked[sig] = dict(target)
                target, parked_now = None, sig
    if len(parked) > 20:
        parked = dict(sorted(parked.items(), key=lambda kv: float((kv[1] or {}).get("ts") or 0))[-20:])
    p = _noclaim_path(workspace)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    _atomic_write_json(p, {"target": target, "parked": parked, "updated_ts": time.time()})
    if parked_now:
        from log import get_logger  # noqa: PLC0415
        rec = parked[parked_now]
        get_logger("CONTINUITY").info(
            f"[UNSTICK] obligation {rec.get('mode')}/{rec.get('error_type') or '-'} (no claim) parked as STUCK "
            f"after {park_after()} cycles with no change; any change to it unparks it.")
    return parked_now


# ── ASTRA_CONTINUITY_STATUS_CAP (batch 20261017-unstick) ──
# dream.py always adds CONTINUITY to the architect's native tools. After status_cap_after() status checks
# in a row (ledger events, which survive restarts), CONTINUITY is left out of that cycle's tools and the
# obligation's required verb is offered instead; it comes back as soon as a different verb is logged.
def _reappraise_wording() -> bool:
    try:
        return __import__("reappraise").on("ASTRA_REAPPRAISE_WORDING")
    except Exception:  # noqa: BLE001
        return False


def status_cap_on() -> bool:
    return os.environ.get("ASTRA_CONTINUITY_STATUS_CAP", "0").strip() == "1"


def status_cap_after() -> int:
    try:
        return max(1, int(os.environ.get("ASTRA_CONTINUITY_STATUS_CAP_AFTER", "3")))
    except ValueError:
        return 3


def continuity_streak(events: Optional[List[Dict[str, Any]]]) -> int:
    streak = 0
    for ev in reversed(list(events or [])):
        if str((ev or {}).get("verb") or "").upper() != "CONTINUITY":
            break
        streak += 1
    return streak


def required_verb(obligation: Optional[Dict[str, Any]]) -> str:
    raw = str((obligation or {}).get("required_next_move") or "").strip()
    if not raw:
        return ""
    token = re.split(r"[\s:(|]", raw, maxsplit=1)[0].strip().upper()
    try:
        from command_model import KNOWN_VERBS, canonicalize_verb  # noqa: PLC0415
        verb = canonicalize_verb(token)
        return verb if verb in KNOWN_VERBS and verb != "CONTINUITY" else ""
    except Exception:  # noqa: BLE001
        return ""


def status_cap_tools(tool_allowed: List[str], workspace: str):
    """(verbs, note). Unchanged below the cap; past it CONTINUITY is withheld and the required verb added."""
    allowed = list(tool_allowed or [])
    data = ContinuityLedger(workspace).load(preserve_unreadable=False)
    streak = continuity_streak(data.get("events"))
    if streak < status_cap_after() or "CONTINUITY" not in allowed:
        return allowed, ""
    allowed = [v for v in allowed if v != "CONTINUITY"]
    req = required_verb(data.get("active_obligation"))
    if req and req not in allowed:
        allowed.append(req)
    if _reappraise_wording():   # ASTRA_REAPPRAISE_WORDING: a third-person fact, not an instruction
        note = __import__("reappraise").cap_text(streak, req)
    else:
        note = (f"\n>>> CONTINUITY is not offered this cycle: I have checked status {streak} times in a row and "
            f"nothing changed in between. It comes back after I take a different action."
            + (f" The move my obligation requires is offered as a tool: {req}." if req else "") + "\n")
    from log import get_logger  # noqa: PLC0415
    get_logger("CONTINUITY").info(
        f"[UNSTICK] CONTINUITY withheld: {streak} status checks in a row; "
        f"required move offered: {req or 'none named'}")
    return sorted(set(allowed)), note


def stuck_note(obligation: Optional[Dict[str, Any]]) -> str:
    """Prompt lines for a claim that has held the obligation a while. Empty
    when the switch is off or the count is low."""
    if not unstick_on() or not obligation:
        return ""
    n = int(obligation.get("stuck_cycles") or 0)
    k = int(obligation.get("park_after") or park_after())
    if n < max(1, k // 3):
        return ""
    cid = str(obligation.get("claim_id") or "this claim")
    if _reappraise_wording():   # ASTRA_REAPPRAISE_WORDING
        return __import__("reappraise").stuck_text(cid, n, k)
    return (f"\nSTUCK CHECK: {cid} has held this obligation for {n} of {k} cycles "
            f"with nothing changing. If I cannot move it, the honest moves are: "
            f"HYPOTHESIZE a sharper, measurable version of it; ASK_JASPER for "
            f"help; or leave it. At {k} it parks as stuck (not done) and stops "
            f"holding my free time.")


def concrete_next_step(obligation: Optional[Dict[str, Any]],
                       claims: Optional[List[Dict[str, Any]]] = None) -> str:
    """One concrete move for the status nudge, never a status check."""
    if not obligation:
        return "No obligation is active: my next move is my own choice."
    mode = str(obligation.get("mode") or "")
    required = str(obligation.get("required_next_move") or "").strip()
    cid = str(obligation.get("claim_id") or "").strip()
    if mode in _STUCK_MODES and cid:
        research_refused = False
        if required.upper().startswith(("RESEARCH", "SEARCH")):
            try:
                import research_request as _rr  # noqa: PLC0415
                research_refused = bool(_rr.gated() and not _rr.is_open())
            except ImportError:
                research_refused = False
        if research_refused:
            return (f"RESEARCH is not open (nobody requested it), so the suggested "
                    f"move would be refused. Instead: EXPERIMENT: <name>@{cid} with "
                    f"one named value per quantity (e.g. koch_dim=..., "
                    f"sierpinski_dim=...), then RECORD: {cid} | name=value ... | "
                    f"experiment; or HYPOTHESIZE a sharper version of {cid}; or "
                    f"ASK_JASPER.")
        return (f"{required or f'EXPERIMENT: <name>@{cid}'}  (or HYPOTHESIZE a "
                f"sharper version of {cid}, or ASK_JASPER)")
    return required or "Choose the smallest honest next move."


def status_nudge(events: List[Dict[str, Any]], obligation: Optional[Dict[str, Any]],
                 claims: Optional[List[Dict[str, Any]]] = None) -> str:
    """After status_nudge_after() CONTINUITY checks in a row (recorded ledger
    events, this call not yet among them), one concrete next move."""
    if not unstick_on():
        return ""
    streak = 0
    for ev in reversed(list(events or [])):
        if str((ev or {}).get("verb") or "").upper() != "CONTINUITY":
            break
        streak += 1
    if streak < status_nudge_after():
        return ""
    _step = concrete_next_step(obligation, claims)
    if unstick_v2_on():
        # v2: proof the nudge reached me. The logged last_action_result is
        # truncated, so this line is the only record that it was shown.
        from log import get_logger  # noqa: PLC0415
        get_logger("CONTINUITY").info(
            f"[UNSTICK] status nudge shown: check {streak + 1} in a row; "
            f"next: {_step[:160]}")
    if _reappraise_wording():   # ASTRA_REAPPRAISE_WORDING: facts plus options, no "Concrete next step:"
        _refused = False
        if (obligation or {}).get("mode") in _STUCK_MODES and str((obligation or {}).get(
                "required_next_move") or "").strip().upper().startswith(("RESEARCH", "SEARCH")):
            try:
                import research_request as _rr  # noqa: PLC0415
                _refused = bool(_rr.gated() and not _rr.is_open())
            except ImportError:
                _refused = False
        return __import__("reappraise").status_nudge_text(streak, obligation, _refused)
    return (f"\nSTATUS UNCHANGED: this is status check {streak + 1} in a row and "
            f"nothing has changed in between. Checking again will not move it.\n"
            f"Concrete next step: {_step}")


def obligation_record_ref_on() -> bool:
    """ASTRA_OBLIGATION_RECORD_REF (Wren, 1 Dec 2026; default 1; 0 = the three-field RECORD move, byte for byte)."""
    return os.environ.get("ASTRA_OBLIGATION_RECORD_REF", "1").strip().lower() not in ("0", "off", "false", "no")


_OB_RECORD_REF = re.compile(r"paper/artifacts/[\w./-]+\.json")


def record_move_with_ref(required: str, result_ref: str, workspace: str = "", check_file: bool = False) -> str:
    """ASTRA_OBLIGATION_RECORD_REF: the RECORD move an obligation asks for, in its full legal form.
    1 Dec 2026: the record_experiment obligation showed "Result ref: paper/artifacts/runs/<id>.json" on one line
    but asked for "RECORD: C# | <result> | experiment" -- without it. With no ref, RECORD searches every sealed
    run: it was refused twice ("several runs match; add the exact RESULT_REF or RUN_ID as RECORD's fourth field")
    and otherwise binds whichever single run matches, not necessarily the one the obligation is about.
    Now the obligation's own result_ref is put as the fourth field, only when the move is an experiment RECORD
    that names no ref yet and the ref is a paper/artifacts/*.json path (and, with check_file, exists).
    Anything else is returned unchanged. RECORD's own checks are untouched."""
    text = str(required or "")
    ref = str(result_ref or "").strip().replace("\\", "/")
    if not (obligation_record_ref_on() and text.strip().upper().startswith("RECORD:") and _OB_RECORD_REF.fullmatch(ref)):
        return text
    try:
        from experiment_receipts import split_record_payload  # noqa: PLC0415
        _cid, _ev, kind, cited = split_record_payload(text.split(":", 1)[1].strip())
        if kind != "experiment" or cited:
            return text
        if check_file and not os.path.isfile(os.path.join(_record_ws_root(workspace), ref.replace("/", os.sep))):
            return text
        full = text.rstrip() + " | " + ref
        if split_record_payload(full.split(":", 1)[1].strip())[3] != ref:
            return text
        return full
    except Exception:  # noqa: BLE001 -- the move as it was
        return text


def format_obligation_for_prompt(obligation: Optional[Dict[str, Any]]) -> str:
    if not obligation:
        if _reappraise_wording():   # ASTRA_REAPPRAISE_WORDING
            return __import__("reappraise").FREE_CONTINUITY
        return (
            "No active continuity obligation. Choose the next move from the paper, "
            "roadmap, and current evidence."
        )
    mode = obligation.get("mode", "unknown")
    required = obligation.get("required_next_move", "Choose the smallest honest next move.")
    if mode == "repair":
        _exc = obligation.get("exception", "see traceback")
        _fname = obligation.get("filename", "unknown")
        _inv = ""
        try:
            import behavior_guards as _bg
            _inv = _bg.import_error_inventory_hint(str(_fname), str(_exc))
        except Exception:  # noqa: BLE001
            _inv = ""
        if not _inv and re.search(
            r"ImportError|ModuleNotFoundError|cannot import name", str(_exc), re.I
        ):
            _inv = (
                " BLOCKER: import/symbol failure — inventory first: "
                "READ: astra_tools then GREP: def | astra_tools before PATCH."
            ) if not _reappraise_wording() else __import__("reappraise").IMPORT_HINT
        return (
            "ACTIVE OBLIGATION: REPAIR\n"
            f"Target file: {_fname}\n"
            f"Exception: {_exc}\n"
            f"Failing source: {obligation.get('source', 'see debug output')}\n"
            f"Required next move: {required}\n"
            + (__import__("reappraise").ob_tail("repair", obligation) if _reappraise_wording() else
               "Do not rotate projects, pursue a hobby, or read unrelated files until this "
               "is resolved by PATCH, RECORD, VERIFY, or a recorded limitation.")
            + (f"\n{_inv.strip()}" if _inv else "")
        )
    if mode == "record_experiment":
        required = record_move_with_ref(required, obligation.get("result_ref"))   # ASTRA_OBLIGATION_RECORD_REF
        # Ticket 5a: never show fictional claim ids — only real open claims
        open_ids = obligation.get("open_claim_ids") or []
        if isinstance(open_ids, str):
            open_ids = [open_ids]
        open_ids = [str(x) for x in open_ids if str(x).strip()]
        cid = str(obligation.get("claim_id") or "").strip()
        _rw = _reappraise_wording()   # ASTRA_REAPPRAISE_WORDING: facts plus options, same facts
        if open_ids and _rw:
            claims_line = __import__("reappraise").RECORD_OPEN_IDS.format(ids=", ".join(open_ids))
        elif _rw:
            claims_line = __import__("reappraise").RECORD_NO_IDS
        elif open_ids:
            claims_line = (
                f"Open claim ids (use exactly one of these): {', '.join(open_ids)}\n"
            )
        else:
            claims_line = (
                "Open claim ids: none — HYPOTHESIZE first "
                "(do NOT invent C42/C43/etc.; ids only come from HYPOTHESIZE).\n"
            )
        if cid and open_ids and cid not in open_ids and _rw:
            cid_note = __import__("reappraise").RECORD_BAD_ID.format(
                cid=cid, which=f"id is {open_ids[0]}" if len(open_ids) == 1 else "ids are listed above")
        elif cid and open_ids and cid not in open_ids:
            cid_note = (
                f"Bound claim_id {cid!r} is NOT in the open set — "
                f"use {open_ids[0] if len(open_ids) == 1 else 'an id from the list above'}.\n"
            )
        elif cid and open_ids and cid in open_ids:
            cid_note = f"Preferred claim id: {cid}\n"
        else:
            cid_note = ""
        return (
            "ACTIVE OBLIGATION: RECORD EXPERIMENT RESULT\n"
            f"Experiment: {obligation.get('experiment', 'latest experiment')}\n"
            f"Result ref: {obligation.get('result_ref') or 'see latest experiment output'}\n"
            f"Result hint: {obligation.get('result_hint') or 'see latest experiment output'}\n"
            f"{claims_line}"
            f"{cid_note}"
            f"Required next move: {required}\n"
            + (__import__("reappraise").ob_tail("record_experiment", obligation) if _rw else
               "The experiment has produced evidence; attach the actual result to a REAL "
               "claim id (from the list above) before starting a new experiment.")
        )
    if mode == "gather_evidence":
        return (
            "ACTIVE OBLIGATION: GATHER EVIDENCE\n"
            f"Claim: {obligation.get('claim_id', '?')} - {obligation.get('claim', '')}\n"
            f"Reason: {obligation.get('reason') or 'claim has no attached evidence yet'}\n"
            f"Evidence count: {obligation.get('evidence_count', 0)}\n"
            f"Required next move: {required}\n"
            + (__import__("reappraise").ob_tail("gather_evidence", obligation) if _reappraise_wording() else
               "Do not rotate projects, pursue a hobby, or read unrelated files until "
               "this claim has evidence, a revised hypothesis, or a recorded limitation.")
            + stuck_note(obligation)
        )
    if mode == "cite_research":
        return (
            "ACTIVE OBLIGATION: CITE RESEARCH FINDING\n"
            f"Claim: {obligation.get('claim_id', '?')} - {obligation.get('claim', '')}\n"
            f"Research query: {obligation.get('query', 'latest research')}\n"
            f"Source hint: {obligation.get('source_hint') or 'see latest research output'}\n"
            f"Required next move: {required}\n"
            + (__import__("reappraise").ob_tail("cite_research", obligation) if _reappraise_wording() else
               "A literature/web result is visible; attach the actual source or finding "
               "to a claim before starting a new research branch.")
        )
    if mode == "verify_claim":
        return (
            "ACTIVE OBLIGATION: VERIFY CLAIM\n"
            f"Claim: {obligation.get('claim_id', '?')} - {obligation.get('claim', '')}\n"
            f"Required next move: {required}"
        )
    if mode == "self_improve":
        return (
            "ACTIVE OBLIGATION: SELF_IMPROVE — RECURRING CODE-LEVEL BUG\n"
            f"Error pattern: {obligation.get('error_type', '?')} "
            f"on '{obligation.get('filename', '?')}' "
            f"({obligation.get('recurrence_count', '?')}x in recent history)\n"
            f"{obligation.get('note', '')}\n"
            f"Required next move: {required}\n"
            "How this fired: CODE_BUG_DETECTED history, recurring pipeline "
            "exceptions, arbiter-block thrash, or retired-experiment loops — "
            "NOT a science EXPERIMENT obligation.\n"
            + (__import__("reappraise").SELF_IMPROVE_PROTOCOL if _reappraise_wording() else
               "Protocol — three steps, never skip:\n"
               "  Step 1: SELF_IMPROVE: <file> | <description>  (take pre-snapshot)\n"
               "  Step 2: PATCH: <file> | <old_text> | <new_text>  (apply the fix)\n"
               "  Step 3: SELF_IMPROVE: --post  (compile, eval, commit or rollback)\n")
            +
            "Whitelisted files: astra_v4/arbiter.py, continuity.py, "
            "dream_exec.py, honesty.py, affect.py"
        )
    return f"ACTIVE OBLIGATION: {mode}\nRequired next move: {required}"


def continuity_status_for_workspace(workspace: str) -> Dict[str, Any]:
    return ContinuityLedger(workspace).load()




_SI_FILE_MAP = {
    # execution pipeline
    "dream_exec":  "dream_exec.py",
    "dream":       "dream.py",
    "artificer":   "dream_exec.py",   # artificer bugs usually mean executor logic
    "coder":       "dream_exec.py",
    # planning / obligations
    "continuity":  "continuity.py",
    "arbiter":     "astra_v4/arbiter.py",
    "omega_bridge":"dream_exec.py",
    # affect / values
    "honesty":     "honesty.py",
    "affect":      "affect.py",
    "coping":      "coping.py",
}
_SI_WHITELIST_TARGETS = [
    "astra_v4/arbiter.py", "continuity.py",
    "dream_exec.py", "honesty.py", "affect.py",
]
_EXPERIMENT_PATH_RE = re.compile(
    r"(?:exp_|paper[/\\]experiments[/\\]|astra_workspace[/\\])",
    re.IGNORECASE,
)


def _si_target_for_file(fname: str) -> str:
    """Map a failing file path to the most appropriate whitelisted SELF_IMPROVE target."""
    stem = os.path.splitext(os.path.basename(fname or ""))[0].lower()
    return _SI_FILE_MAP.get(stem, "dream_exec.py")


def _active_self_improve(
    entries: List[str],
    workspace: str = "",
) -> Optional[Dict[str, Any]]:
    """Fire a self_improve obligation when a *pipeline* error recurs, or when
    the arbiter repeatedly blocks the same verb (stuck planning mode).

    Signals (checked in order):
      0) CODE_BUG_DETECTED history lines (from dream consecutive-failure path)
         elevate self_improve immediately — short history is OK (AASI detect→SI).
      A) Exception recurrence: same Python exception class in the same pipeline
         file >=3 times in the last 10 entries.  Experiment scripts (exp_*.py,
         paper/experiments/*) are EXCLUDED — those are repair territory, not
         self-improvement territory.
      B) Arbiter-block recurrence: the arbiter blocks the same verb >=3 times
         in the last 10 entries *outside* mode=self_improve.  Blocks under
         self_improve are expected (SI latch) and must not re-elevate SI.
         Other modes signal a state-machine bug (illegal move thrash).
    """
    recent = entries[-10:] if len(entries) >= 1 else []
    # CODE_BUG can fire with a short history (dream writes one durable line).
    # Other signals still need a few entries to establish recurrence.
    _FIL = re.compile(r"([\w/\\.-]+\.py)")

    # Fast path: explicit CODE_BUG_DETECTED even when history is short
    if recent:
        for entry in reversed(recent):
            text = str(entry)
            if "CODE_BUG_DETECTED" not in text.upper():
                continue
            m = re.search(
                r"CODE_BUG_DETECTED\]?\s*:?\s*([A-Za-z_][A-Za-z0-9_]*)",
                text,
                re.IGNORECASE,
            )
            bug = m.group(1) if m else "CodeBug"
            fm = _FIL.search(text)
            fname = fm.group(1) if fm else "dream_exec.py"
            if _EXPERIMENT_PATH_RE.search(fname) or os.path.basename(fname).startswith("exp_"):
                fname = "dream_exec.py"
            target = _si_target_for_file(fname)
            # Post-abandon cooldown: do not re-elevate the same bug/target
            # (limit-cycle: elevate → snap → abandon → CODE_BUG still in history).
            if si_abandon_cooled(
                workspace=workspace, target_file=target, error_type=bug
            ) or si_abandon_cooled(
                workspace=workspace, target_file=fname, error_type=bug
            ):
                continue
            return {
                "mode": "self_improve",
                "error_type": bug,
                "filename": fname,
                "recurrence_count": 2,
                "required_next_move": (
                    f"SELF_IMPROVE: {target} | fix recurring {bug} in pipeline"
                ),
                "note": (
                    f"[CODE_BUG_DETECTED] {bug} fired on consecutive cycles. "
                    "This is a code-level bug, not a science gap. "
                    f"Patch {target} via the three-step SELF_IMPROVE protocol. "
                    "Do not open a new EXPERIMENT until --post succeeds or rolls back."
                ) + fail_fact("si", target, fname),   # audit F3
            }

    if len(entries) < 4:
        return None

    # ── Signal A: pipeline exception recurrence ──────────────────────────────
    _ERR = re.compile(
        r"(?:ERROR[:\s]|RUNTIME_FAILED|TRACEBACK)"
        r".{0,120}?"
        r"([A-Z][a-zA-Z]+(?:Error|Exception))",
        re.DOTALL | re.IGNORECASE,
    )
    sig_counts: Dict[str, int] = {}
    for entry in recent:
        text = str(entry)
        m = _ERR.search(text)
        if not m:
            continue
        fm = _FIL.search(text)
        fname = fm.group(1) if fm else "unknown"
        # Skip experiment scripts — repair handles those
        if _EXPERIMENT_PATH_RE.search(fname) or os.path.basename(fname).startswith("exp_"):
            continue
        exc_type = m.group(1)
        sig = f"{exc_type}|{fname}"
        sig_counts[sig] = sig_counts.get(sig, 0) + 1

    for sig, count in sorted(sig_counts.items(), key=lambda kv: -kv[1]):
        if count >= 3:
            exc_type, fname = sig.split("|", 1)
            target = _si_target_for_file(fname)
            if si_abandon_cooled(
                workspace=workspace, target_file=target,
                error_type=exc_type,
            ) or si_abandon_cooled(
                workspace=workspace, target_file=fname,
                error_type=exc_type,
            ):
                continue
            return {
                "mode": "self_improve",
                "error_type": exc_type,
                "filename": fname,
                "recurrence_count": count,
                "required_next_move": (
                    f"SELF_IMPROVE: {target} | fix recurring {exc_type} in {os.path.basename(fname)}"
                ),
                "note": (
                    f"{exc_type} has recurred {count}x on '{os.path.basename(fname)}' "
                    "in recent pipeline history (experiment scripts excluded). "
                    f"Patch {target} to prevent this error class from recurring. "
                    "Step 1: SELF_IMPROVE: <target> | <desc>  "
                    "Step 2: PATCH: <target> | <old> | <new>  "
                    "Step 3: SELF_IMPROVE: --post"
                ) + fail_fact("si", target, fname),   # audit F3
            }

    # ── Signal B: arbiter-block recurrence ───────────────────────────────────
    # Counts illegal-verb thrash as evidence of a mode-derivation bug.
    # CRITICAL: exclude blocks that already happened under mode=self_improve.
    # Those are the normal "I must SELF_IMPROVE / PATCH" refusals while an SI
    # arc is open — counting them re-elevates SI forever (limit cycle:
    # elevate → block under SI → re-elevate). Only blocks in *other* modes
    # (record_experiment, repair, free, …) signal a stuck planning loop.
    _BLOCK = re.compile(
        r"\[ARBITER\]\s*(\w+)\s+is\s+illegal\s+this\s+cycle\s*\(mode=([\w_]+)\)",
        re.IGNORECASE,
    )
    block_counts: Dict[str, int] = {}
    for entry in recent:
        for m in _BLOCK.finditer(str(entry)):
            _mode = (m.group(2) or "").strip().lower().replace("-", "_")
            if _mode in ("self_improve", "selfimprove"):
                continue
            key = f"{m.group(1).upper()}|{m.group(2)}"
            block_counts[key] = block_counts.get(key, 0) + 1

    for key, count in sorted(block_counts.items(), key=lambda kv: -kv[1]):
        if count >= 3:
            verb, mode = key.split("|", 1)
            return {
                "mode": "self_improve",
                "error_type": f"ArbiterBlock({verb}@{mode})",
                "filename": "continuity.py",
                "recurrence_count": count,
                "required_next_move": (
                    f"SELF_IMPROVE: continuity.py | "
                    f"fix planning loop: {verb} blocked {count}x in {mode} mode"
                ),
                "note": (
                    f"The arbiter has blocked {verb} {count}x while in {mode} mode. "
                    "This is a planning state-machine bug — I am repeatedly choosing "
                    "an illegal move because I cannot correctly read my own mode. "
                    "Fix my obligation-derivation logic in continuity.py. "
                    "Step 1: SELF_IMPROVE: continuity.py | <desc>  "
                    "Step 2: PATCH: continuity.py | <old> | <new>  "
                    "Step 3: SELF_IMPROVE: --post"
                ),
            }

    # ── Signal C: permanently-retired experiment loop ───────────────────────
    # Live 2026-06-19: ASTRA repeatedly tries exp_combined_constraint_scan,
    # each time getting [RETIRED] refused → same deterministic RESEARCH fallback.
    # Neither Signal A nor B see this. Detect it here and surface a SELF_IMPROVE
    # obligation naming the stuck experiment so I can clear the stale subgoal.
    _RETIRED = re.compile(
        r"\[RETIRED\]\s*'([^']+)'\s+is\s+permanently\s+retired",
        re.IGNORECASE,
    )
    retired_counts: Dict[str, int] = {}
    for entry in recent:
        for m in _RETIRED.finditer(str(entry)):
            name = m.group(1).strip()
            retired_counts[name] = retired_counts.get(name, 0) + 1

    for name, count in sorted(retired_counts.items(), key=lambda kv: -kv[1]):
        if count >= 3:
            return {
                "mode": "self_improve",
                "error_type": f"RetiredLoop({name})",
                "filename": "continuity.py",
                "recurrence_count": count,
                "required_next_move": (
                    f"SELF_IMPROVE: continuity.py | "
                    f"retired experiment '{name}' is stuck in planning loop "
                    f"({count}x refused): clear the stale subgoal or replace it"
                ),
                "note": (
                    f"The experiment '{name}' is permanently RETIRED yet I keep "
                    f"attempting it ({count}x). My goal stack still references this "
                    f"name. This is a planning bug — my subgoal pointer is stale. "
                    f"Fix options:\n"
                    f"  A) Run a DIFFERENT experiment (new name) that tests the same hypothesis.\n"
                    f"  B) SYNTHESIZE from existing evidence if sufficient data already exists.\n"
                    f"  C) SELF_IMPROVE my planning logic to auto-detect stale goals."
                ),
            }

    return None



def is_disposable_experiment_script(filename: str) -> bool:
    """True for one-shot probe scripts (paper/experiments/exp_*.py).

    Ticket 4 (2026-07-26): these must NOT enter mode=repair — a failed
    throwaway EXPERIMENT is guidance for the next monologue, not a latch that
    blocks every unrelated EXPERIMENT for 3–4 cycles. Repair is reserved for
    forged instruments under astra_tools/.
    """
    n = str(filename or "").replace("\\", "/").strip().lower()
    if not n:
        return False
    base = os.path.basename(n)
    if base.startswith("exp_"):
        return True
    if "paper/experiments/" in n or n.startswith("experiments/"):
        return True
    return False


def is_repairable_instrument(filename: str, root: str = "") -> bool:
    """Only forged tools / durable instruments may open mode=repair."""
    if is_disposable_experiment_script(filename):
        return False
    n = str(filename or "").replace("\\", "/").strip().lower()
    base = os.path.basename(n)
    if "astra_tools/" in n or n.startswith("astra_tools"):
        return True
    if base.endswith(".py") and root:
        cand = os.path.join(root, "astra_tools", base)
        if os.path.isfile(cand):
            return True
    return False


def _active_repair(
    entries: List[str],
    workspace: str = "",
    *,
    mutate: bool = True,
) -> Optional[Dict[str, Any]]:
    for idx in range(len(entries) - 1, -1, -1):
        text = entries[idx]
        if not _repairable(text):
            continue
        filename = _extract_filename(text)
        # Ghost hygiene: no real .py → no repair obligation / latch
        try:
            import behavior_guards as _bg
            if not _bg.is_real_repair_filename(filename or ""):
                continue
        except Exception:  # noqa: BLE001
            if not filename or "failing script" in str(filename).lower():
                continue
        if _resolved_after(entries[idx + 1:], filename):
            continue
        # Ticket 4: disposable exp_*.py probes never open mode=repair
        if is_disposable_experiment_script(filename or ""):
            continue
        # Only forged instruments (astra_tools) may latch repair
        _root = _project_root(workspace)
        if not is_repairable_instrument(filename or "", root=_root):
            continue
        # Cooldown: unsatisfiable repair for this file was abandoned recently
        if repair_abandon_cooled(workspace=workspace, filename=filename or ""):
            continue
        # ── Ghost-file expiry / unsatisfiable thrash → abandon + cooldown
        later = entries[idx + 1:]
        if _repair_is_ghost(later, filename):
            if mutate:
                try:
                    record_repair_abandon(
                        workspace=workspace,
                        filename=filename or "",
                        reason="ghost file / unsatisfiable repair target",
                    )
                except Exception:  # noqa: BLE001
                    _astra_silent_note('continuity._active_repair', 2329)
            continue
        fails = _count_unsatisfiable_repair_fails(later, filename or "")
        if fails >= _repair_fail_threshold():
            if mutate:
                try:
                    record_repair_abandon(
                        workspace=workspace,
                        filename=filename or "",
                        reason=f"unsatisfiable repair thrash x{fails}",
                    )
                except Exception:  # noqa: BLE001
                    _astra_silent_note('continuity._active_repair', 2342)
            continue
        exc = _extract_exception(text)
        required = _repair_next_move(text, filename)
        # ImportError: Ticket 14 — missing astra_tools API → FORGE, not PATCH.
        # Inventory READ still helps when I do not know the real exports.
        try:
            import behavior_guards as _bg2
            _imp_fail = (_bg2.is_import_failure(text)
                         or _bg2.is_import_failure(exc or ""))
        except Exception:  # noqa: BLE001
            _imp_fail = bool(re.search(
                r"ImportError|ModuleNotFoundError|cannot import name",
                str(text), re.I))
        if _imp_fail:
            _m = re.search(
                r"cannot import name ['\"](\w+)['\"]|"
                r"has no [`'](\w+)[`']|"
                r"astra_tools\.(\w+).*does not exist|"
                r"No module named ['\"]astra_tools\.(\w+)",
                str(text) + " " + str(exc or ""),
                re.I,
            )
            if _m:
                _sym = next(g for g in _m.groups() if g)
                _mod = "fractals"
                _mm = re.search(r"astra_tools\.([A-Za-z_]\w*)",
                                str(text) + " " + str(exc or ""))
                if _mm:
                    _mod = _mm.group(1)
                required = (
                    f"FORGE: astra_tools/{_mod}.py | <full source adding def {_sym}(...)>"
                )
            else:
                required = "READ: astra_tools"
        return {
            "mode": "repair",
            "filename": filename,
            "exception": exc,
            "source": _extract_source(text),
            "required_next_move": required,
            **({"note": fail_fact("repair", filename or "")} if fail_fact("repair", filename or "") else {}),   # audit F3
        }
    return None


def _repair_is_ghost(later: List[str], filename: str) -> bool:
    """Return True when the repair target doesn't exist on disk and ≥3 subsequent
    history entries show failed debug/patch attempts for that file.

    Situation: EXPERIMENT failed before writing the file → repair mode engaged →
    FORGE blocked in repair mode → DEBUG fails with "not found in code surface" →
    infinite deadlock. We break this by expiring the obligation so ASTRA can FORGE.
    """
    if not filename:
        return False
    # Only auto-expire when the file genuinely doesn't exist on disk.
    import pathlib as _pl
    _base = _pl.Path(filename)
    _candidates = [
        _pl.Path(os.path.dirname(os.path.abspath(__file__))) / "astra_workspace" / filename,
        _pl.Path(os.path.dirname(os.path.abspath(__file__))) / "astra_workspace" / "paper" / "experiments" / _base.name,
        _pl.Path(os.path.dirname(os.path.abspath(__file__))) / filename,
    ]
    if any(p.exists() for p in _candidates):
        return False  # file IS on disk — real repair, don't expire
    # Count failed debug/experiment/patch attempts for this filename in later history.
    base_stem = _pl.Path(filename).stem.lower()
    fail_count = 0
    for entry in later:
        lower = str(entry or "").lower()
        if base_stem not in lower:
            continue
        if any(pat in lower for pat in (
            "not found in my code surface",
            "[command failure]",
            "command failure",
            "no-op",
            "search text and new text are identical",
        )):
            fail_count += 1
    return fail_count >= 3


def _repairable(text: str) -> bool:
    upper = str(text or "").upper()
    if "PLACEHOLDER" in upper or "PREFLIGHT_ABORTED" in upper:
        return False
    if "EXPERIMENT DOWNGRADED" in upper or "LIMITATION_RECORDED" in upper:
        return False
    # Missing / archive-only files → FORGE, not repair-PATCH (live 19:02 thrash)
    try:
        import behavior_guards as _bg_ms
        if _bg_ms.is_missing_code_surface(text):
            return False
    except Exception:  # noqa: BLE001
        if ("NOT FOUND IN HER CODE SURFACE" in upper
                or "NOT FOUND IN HER ACTIVE CODE SURFACE" in upper
                or "ARCHIVE-ONLY MATCHES" in upper):
            return False
    if "[FORGE TARGET]" in upper:
        return False
    # Timeouts are simplify-targets, not PATCH repair obligations
    if "TIMED OUT" in upper or "TIME OUT" in upper or " TIMEOUT" in upper:
        return False
    if "[SIMPLIFY TARGET]" in upper:
        return False
    # Pre-write rejections of any kind don't modify the file (the artificer
    # validates BEFORE any disk write). If the existing script previously ran
    # fine, it's still the working version on disk — there's nothing to repair.
    # Live failure modes 2026-06-10:
    #   15:48 — "invalid Python before write: line 4, col 4: unexpected indent"
    #   17:46 — "could not be written: ERROR: WRITE rejected. My new content
    #            is 71% smaller than the existing ... (832->236 chars)"
    #   17:57 — "could not be written: ERROR: You wrote the entire script on a
    #            single line, so the '#' commented out my code."
    # All three share the generic prefix "could not be written"; treating that
    # as the universal sentinel catches every artificer pre-write rejection
    # regardless of the specific reason (shrink-guard, single-line, syntax,
    # future checks). Both prior-specific sentinels are kept as belt-and-braces.
    if "COULD NOT BE WRITTEN" in upper:
        return False
    if "INVALID PYTHON BEFORE WRITE" in upper:
        return False
    has_runtime_verb = any(v in upper for v in ("[RUN]", "[PYTHON]", "[DEBUG]", "[EXPERIMENT]", "EXPERIMENT:"))
    has_diagnostics = any(
        token in upper
        for token in ("RUNTIME_FAILED", "TRACEBACK", "DEBUG OUTPUT", "DEBUG ANALYSIS", " FAILED (RC=")
    )
    return has_runtime_verb and has_diagnostics


def _resolved_after(later: List[str], filename: str) -> bool:
    base = os.path.basename(filename or "")
    for entry in later:
        upper = str(entry or "").upper()
        result = _result_tail(entry).upper()
        if "EXPERIMENT DOWNGRADED" in upper or "LIMITATION_RECORDED" in upper:
            return True
        m = _ACTION_RE.search(entry)
        if not m:
            continue
        verb = m.group(1).upper().split("/")[0].strip()
        if verb in {"RECORD", "VERIFY"} and (
            "SUCCESS" in result
            or "[OUTCOME]: PAPER_UPDATED" in upper
            or "[OUTCOME]: LITERATURE_CITED" in upper
        ) and "ERROR:" not in result and "REJECTED" not in upper:
            return True
        if (
            verb == "PATCH"
            and (not base or base in os.path.basename(entry))
            and ("SUCCESS" in result or "[OUTCOME]: FILE_PATCHED" in upper)
            and "ERROR:" not in result
            and "REJECTED" not in upper
        ):
            return True
        if (
            ("EXPERIMENT_RAN" in upper or "SUCCESS: EXPERIMENT" in upper)
            and (not base or os.path.splitext(base)[0].upper() in upper)
            and "ERROR:" not in result
            and "REJECTED" not in upper
        ):
            return True
    return False


# ── Chain-marker sanitiser ─────────────────────────────────────────────────────────
# Architect chains commands via ` >> ` per dream_prompts.py; when I instead emits
# `[CHAIN N/M]` literal markers inside a single pipe-payload (a known 9B failure mode
# observed live 2026-06-07), the markers and any chained-on tail-verb leak into the
# RECORD/CITE evidence parts. Stripping them up-front lets the continuity ledger
# parse the actual claim_id / evidence / kind triple correctly so the obligation
# can clear after a real RECORD instead of looping forever.
_CHAIN_MARKER_RE = re.compile(r"\[\s*CHAIN\s*\d+\s*/\s*\d+\s*\]", re.IGNORECASE)
_CHAINED_TAIL_VERBS = (
    "HYPOTHESIZE", "EXPERIMENT", "RECORD", "CITE", "VERIFY", "SYNTHESIZE",
    "DRAFT", "WRITE", "PATCH", "RUN", "PYTHON", "READ", "VIEW", "DEBUG",
    "SEARCH", "RESEARCH", "INSTALL", "TEST", "GREP", "LINT", "DOCS",
    "FORGE", "EXECUTE_TOOL", "GOAL", "REFLECT", "WHISPER", "WANT",
    "ENSHRINE", "DISTILL", "CONCEIVE", "CONTINUITY", "DELETE", "RESTORE",
)


def _strip_chain_markers(text: str) -> str:
    """Remove `[CHAIN N/M]` markers from `text`, and trim a trailing chained verb
    payload (`... | [CHAIN 2/2] HYPOTHESIZE: ...` → `...`). Idempotent; safe to call
    on plain text. Preserves the leading content so the real claim_id and evidence
    survive unchanged."""
    if not text:
        return ""
    s = _CHAIN_MARKER_RE.sub("", str(text))
    # If a chain-tail verb appears MID-payload after a pipe, drop it and everything
    # after — that's the next chain link bleeding into this one's payload.
    for verb in _CHAINED_TAIL_VERBS:
        m = re.search(rf"\|\s*{verb}\s*:", s, re.IGNORECASE)
        if m:
            s = s[:m.start()]
            break
    return s.strip()


def _result_tail(entry: str) -> str:
    text = str(entry or "")
    return text.split("->", 1)[1] if "->" in text else text


def _successful_record_after(
    later: List[str],
    claim_id: str = "",
    required_kind: str = "",
    result_hint: str = "",
) -> bool:
    for entry in later:
        upper = str(entry or "").upper()
        result = _result_tail(entry).upper()
        success = (
            "SUCCESS: RECORDED" in result
            or (
                "[OUTCOME]: PAPER_UPDATED" in upper
                and "[RECORD]" in upper
                and "ERROR:" not in result
                and "REJECTED" not in upper
            )
        )
        if success and _record_entry_matches(entry, claim_id, required_kind, result_hint):
            return True
    return False


def _successful_cite_after(
    later: List[str],
    claim_id: str = "",
    source_hint: str = "",
) -> bool:
    for entry in later:
        upper = str(entry or "").upper()
        result = _result_tail(entry).upper()
        success = (
            "SUCCESS: CITED" in result
            or (
                "[OUTCOME]: LITERATURE_CITED" in upper
                and "[CITE]" in upper
                and "ERROR:" not in result
                and "REJECTED" not in upper
            )
        )
        if success and _cite_entry_matches(entry, claim_id, source_hint):
            return True
    return False


def _entry_command(entry: str) -> str:
    text = str(entry or "")
    if "]:" in text:
        text = text.split("]:", 1)[1]
    return text.split("->", 1)[0].strip()


def _payload_for(entry: str, verb: str) -> str:
    command = _entry_command(entry)
    prefix = f"{verb}:"
    if command.upper().startswith(prefix):
        return command.split(":", 1)[1].strip()
    match = re.search(rf"\b{re.escape(verb)}\s*:\s*(.*?)(?:\s*->|$)", str(entry or ""), re.IGNORECASE)
    return match.group(1).strip() if match else ""


_CANONICAL_RECORD_KINDS = ("experiment", "reasoning", "literature")


def _record_entry_matches(
    entry: str,
    claim_id: str = "",
    required_kind: str = "",
    result_hint: str = "",
) -> bool:
    payload = _payload_for(entry, "RECORD")
    # Strip [CHAIN N/M] markers + chained tail-verbs so parts[2] is the real evidence
    # kind ("experiment"/"reasoning"/"literature"), not "[CHAIN 2/2] HYPOTHESIZE: ...".
    # Without this, a chained RECORD never satisfies required_kind and the obligation
    # loops forever — the live failure mode observed 2026-06-07.
    payload = _strip_chain_markers(payload)
    parts = [part.strip() for part in payload.split("|")]
    claim_matches = True
    if claim_id:
        cid = parts[0] if parts else ""
        if cid.upper() != str(claim_id).upper():
            claim_matches = False
    if required_kind:
        raw_kind = parts[2].strip().lower() if len(parts) > 2 else ""
        if raw_kind == required_kind.lower():
            pass  # explicit canonical match
        elif raw_kind in _CANONICAL_RECORD_KINDS:
            # Author EXPLICITLY tagged a different canonical kind — respect it
            # (e.g. RECORD: C1 | thought | reasoning should not satisfy an
            # experiment-record obligation).
            return False
        else:
            # Kind is missing or non-canonical — typically the chain-strip dropped
            # parts[2], or the 9B omitted the third pipe-arg entirely. The
            # claim_id match plus a non-empty evidence body is sufficient signal
            # this is the recording the obligation is waiting for. We do NOT
            # require strict evidence/hint string match here: the hint is a
            # truncated paraphrase of stdout and the recorded evidence is the
            # author's own wording, so fuzzy hint-matching produced false
            # negatives in live runs (2026-06-07 — caused the C1 loop).
            evidence = parts[1] if len(parts) > 1 else ""
            if not claim_matches or not evidence.strip():
                return False
    if not claim_matches:
        evidence = parts[1] if len(parts) > 1 else ""
        return _evidence_matches_hint(evidence, result_hint)
    return True


def _cite_entry_matches(entry: str, claim_id: str = "", source_hint: str = "") -> bool:
    payload = _payload_for(entry, "CITE")
    # Same chain-pollution rule as RECORD — see _record_entry_matches comment.
    payload = _strip_chain_markers(payload)
    parts = [part.strip() for part in payload.split("|", 1)]
    if claim_id:
        cid = parts[0] if parts else ""
        if cid.upper() != str(claim_id).upper():
            return False
    if source_hint and len(parts) > 1:
        source = _normalise_reference(parts[1])
        expected = _normalise_reference(source_hint)
        expected_title = expected.split(" - ", 1)[0].strip()
        if (
            expected
            and expected not in source
            and source not in expected
            and (not expected_title or expected_title not in source)
        ):
            return False
    return True


def _normalise_reference(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


def _evidence_matches_hint(evidence: str, result_hint: str) -> bool:
    evidence_norm = _normalise_reference(evidence)
    hint_norm = _normalise_reference(result_hint)
    if not evidence_norm or not hint_norm:
        return False
    if evidence_norm in hint_norm or hint_norm in evidence_norm:
        return True
    parts = [
        part.strip()
        for part in re.split(r"[;\n\r]+", hint_norm)
        if len(part.strip()) >= 4
    ]
    return any(part in evidence_norm for part in parts)


_EXP_CLAIM_PREFIX_RE = re.compile(r"^(?:exp_)?(c\d+)(?:_|$)", re.IGNORECASE)


def _claim_id_from_experiment_name(name: str, claims: List[Dict[str, Any]]) -> str:
    """Derive a claim_id from an experiment name by prefix-match (`exp_c7_*`
    or `c7_*` → claim C7). Only returns the id when that claim actually exists
    in `claims`; otherwise empty.

    Live 2026-06-09: `EXPERIMENT: legendre_transformation` ran successfully but
    `_unrecorded_experiment` auto-bound it to the first open claim (stale C7
    about attention barcodes) — totally unrelated topic. The bridge then
    demanded `RECORD: C7 | <sympy output>`, blocked HYPOTHESIZE, and blocked
    RECORD against the legitimate `H_collatz_hamiltonian` claim (which didn't
    exist yet because I couldn't HYPOTHESIZE it). Resolving claim_id from
    the experiment NAME means `legendre_transformation` → no prefix → empty
    claim_id, which lets the bridge's existing 'HYPOTHESIZE allowed when
    claim_id empty' branch fire. Experiments deliberately named `exp_c7_*`
    still bind to C7 as before.
    """
    if not name:
        return ""
    m = _EXP_CLAIM_PREFIX_RE.match(str(name))
    if not m:
        return ""
    candidate = m.group(1).upper()
    for claim in claims or []:
        if str(claim.get("id") or "").strip().upper() == candidate:
            return candidate
    return ""


def _successful_hypothesize_after(later: List[str]) -> bool:
    """True if a successful HYPOTHESIZE appears in *later* history entries.

    A no-output experiment produces no result_hint, so RECORD is impossible.
    When ASTRA correctly responds with HYPOTHESIZE (the legal fallback in
    record_experiment mode), that satisfies the obligation: the hypothesis is
    the best achievable evidence from a structurally-inert script run.
    """
    for entry in later:
        upper = str(entry or "").upper()
        result = _result_tail(entry).upper()
        if "[HYPOTHESIZE]" not in upper and "HYPOTHESIZE:" not in upper:
            continue
        if (
            "PAPER_UPDATED" in result
            or "SUCCESS: HYPOTHESIZE" in result
            or ("[OUTCOME]: PAPER_UPDATED" in upper and "ERROR:" not in result)
        ):
            return True
    return False


def _result_hint_unrecordable(hint: str) -> bool:
    """True when STDOUT is error/junk and should not force RECORD.

    Item-2: successful numeric prints must stay recordable. Error messages
    (live 2026-06-20 entropy-not-found) may still discharge via HYPOTHESIZE.
    ADVICE follow-up 2026-07-31: dim=nan / under-sampled is not a measurement.
    """
    h = " ".join(str(hint or "").lower().split())
    if not h:
        return True
    bad = (
        "error:", "traceback", "exception", "not found",
        "failed", "nameerror", "import error", "syntaxerror",
        "placeholder", "honesty note",
        "under-sampled", "needs n>=",
        # bare nan outputs (box_count validity refuse)
        "dim=nan", "box_dim=nan", " dimension=nan", "=nan ",
        "dim=nan", "box_dim=nan", "=nan ",
        # harness / SI checkpoint status (live 16:31 RECORD poison)
        "[checkpoint]", "autonomy=", "require_contract", "blast=",
        "conf now", "self-eval", "apprentice auto-complete",
        "running self-eval", "pre-modify", "post-modify",
        # Live 2026-08-01: teaching text became result_hint and blocked
        # RECORD of real box_dim=1.5061 on claim C2.
        "to attach evidence",
        "run `record:",
        "run record:",
        "never evidence",
        "system status",
        "only these numbers may be recorded",
    )
    if any(b in h for b in bad):
        return True
    # token nan as whole word (avoid matching "dominant")
    import re as _re_nan
    if _re_nan.search(r"(?<![a-z])nan(?![a-z0-9])", h):
        return True
    return False


def _record_ws_root(workspace: str = "") -> str:
    if workspace:
        return workspace
    env = os.environ.get("ASTRA_RECORD_WS_ROOT", "")
    if env:
        return env
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "astra_workspace")


_PLACEHOLDER_RE = re.compile(
    r"#[^\n]*\b(placeholder|replace with [^\n]*(in future|later)|not a real|dummy|stub)\b",
    re.I)


def repeated_metric_names(stdout: str) -> List[str]:
    """Metric names a receipt drops as ambiguous (printed with two values)."""
    from experiment_receipts import parse_measurements  # noqa: PLC0415
    _found, errs = parse_measurements(stdout or "")
    pref = "ambiguous repeated measurement "
    return [e[len(pref):] for e in errs if isinstance(e, str) and e.startswith(pref)]


def blocker_knows_late_bind_on() -> bool:
    """ASTRA_BLOCKER_KNOWS_LATE_BIND (Wren, 1 Dec 2026; default 1; 0 = the unbound blocker as before)."""
    return os.environ.get("ASTRA_BLOCKER_KNOWS_LATE_BIND", "1").strip().lower() not in ("0", "off", "false", "no")


def _late_bind_recordable(rc: Dict[str, Any], claim_id: str, root: str) -> bool:
    """ASTRA_BLOCKER_KNOWS_LATE_BIND: True when RECORD can bind this unbound run to claim_id now.
    Live 1 Dec 16:21-22:48: edge_n2048 ran without @C28 (she never declared it for a claim); continuity bound
    the obligation to C28 afterwards (ASTRA_BIND_RELEVANT) and _record_blocker, written in October, said
    "RECORD will always be refused" and demanded a re-run -- but since ASTRA_RECORD_LATE_BIND, RECORD with the
    run named binds an unbound run whose script measures what the claim states (record_bind.late_bind), and
    the obligation now names the run (ASTRA_OBLIGATION_RECORD_REF). This asks record_bind.late_bind itself,
    on a copy, read-only; every number is still checked against the sealed stdout when she RECORDs."""
    if not (blocker_knows_late_bind_on() and obligation_record_ref_on()):
        return False
    try:
        import record_bind as _rb  # noqa: PLC0415
        from experiment_receipts import validate_execution_receipt  # noqa: PLC0415
        if not _rb.late_bind_on():
            return False
        with open(os.path.join(root, "paper", "claims.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        pool = data.get("claims") if isinstance(data, dict) else data
        pool = list(pool.values()) if isinstance(pool, dict) else (pool or [])
        claim = next((c for c in pool if isinstance(c, dict)
                      and str(c.get("id") or "").strip().upper() == str(claim_id).strip().upper()), None)
        if not claim:
            return False
        _rb.late_bind(validate_execution_receipt(dict(rc)), claim)
        return True
    except Exception:  # noqa: BLE001 -- cannot tell: the blocker stands as before
        return False


def _record_blocker(name: str, result_ref: str, claim_id: str,
                    workspace: str = "") -> Optional[Dict[str, str]]:
    """ASTRA_RECORD_BINDABLE: is the RECORD this obligation would demand
    actually possible?  Live 2026-10-14 19:17-20:23 (C10 helix): the run was
    made without @C10, so its receipt had no claim_binding; continuity still
    demanded `RECORD: C10 | genus: 1 | experiment`, the receipt rule refused
    every form of it, and record_experiment mode made EXPERIMENT/PATCH illegal
    -> nothing could ever close the task.  Returns the move that CAN close
    it, or None when RECORD is genuinely possible."""
    if not result_ref or not str(result_ref).endswith(".json"):
        return None
    root = _record_ws_root(workspace)
    p = os.path.join(root, str(result_ref).replace("/", os.sep))
    try:
        with open(p, encoding="utf-8") as fh:
            run = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(run, dict) or run.get("status") != "success":
        return None
    rc = run.get("execution_receipt")
    if isinstance(rc, str):
        try:
            import ast as _ast
            rc = _ast.literal_eval(rc)
        except (ValueError, SyntaxError):
            rc = None
    if not isinstance(rc, dict):
        return None   # legacy run: leave the old path untouched
    exp = name or str(run.get("name") or "")
    script_rel = str(run.get("script_path") or "")
    script = ""
    if script_rel:
        try:
            with open(os.path.join(root, script_rel.replace("/", os.sep)),
                      encoding="utf-8-sig", errors="replace") as fh:
                script = fh.read()
        except OSError:
            script = ""
    if os.environ.get("ASTRA_EXP_PLACEHOLDER_FLAG", "1") != "0" and script:
        for line in script.splitlines():
            if _PLACEHOLDER_RE.search(line) and line.strip() and not line.strip().startswith("#"):
                old = line.strip()
                fname = os.path.basename(script_rel)
                return {
                    "kind": "placeholder",
                    "reason": (f"{exp}'s result came from a placeholder in {fname} "
                               f"(`{old[:120]}`), so it is not a measurement of my claim yet. "
                               f"I replace that line with the real computation, then re-run "
                               f"bound to {claim_id}."),
                    "required": f"PATCH: {fname} | {old} | <the real computation>",
                    "then": f"EXPERIMENT: {exp}@{claim_id}",
                }
    binding = rc.get("claim_binding") or {}
    if not isinstance(binding, dict) or binding.get("claim_id") != claim_id:
        if not binding and _late_bind_recordable(rc, claim_id, root):   # ASTRA_BLOCKER_KNOWS_LATE_BIND
            return None
        then = f"RECORD: {claim_id} | <the printed value> | experiment"
        # ASTRA_LABELLED_MEASUREMENTS: name the metrics this script really
        # printed (read from its captured stdout), so the RECORD after the
        # bound re-run quotes name=value instead of prose. 0 = old text.
        if os.environ.get("ASTRA_LABELLED_MEASUREMENTS", "1") != "0":
            try:
                from experiment_receipts import parse_measurements  # noqa: PLC0415
                found, _errs = parse_measurements(str(rc.get("stdout") or ""))
                if found:
                    then = (f"RECORD: {claim_id} | "
                            + ", ".join(f"{k}={v}" for k, v in list(found.items())[:6])
                            + " | experiment")
            except Exception as error:  # noqa: BLE001
                from log import get_logger  # noqa: PLC0415
                get_logger("CONTINUITY").warning(
                    f"[RECORD] could not name {exp}'s printed metrics; the RECORD hint "
                    f"stays generic: {type(error).__name__}: {error}")
        if unstick_on():
            _rep = repeated_metric_names(str(rc.get("stdout") or ""))
            if _rep:
                # Live 16 Oct 03:48: compare_fractal_dims_koch_sierpinski
                # printed dim= and drift= once per fractal. The receipt drops
                # repeated names as ambiguous, so the advised bound re-run of
                # the SAME script could never be recorded either.
                _names = ", ".join(_rep[:4])
                return {
                    "kind": "unbound",
                    "reason": (f"{exp} ran without @{claim_id}, and its output repeats "
                               f"the metric name(s) {_names} for different things, which "
                               f"a receipt cannot tell apart. Re-running the same script "
                               f"bound to {claim_id} would still be refused. I give each "
                               f"value its own name (e.g. koch_dim=..., sierpinski_dim=...) "
                               f"in a new script, then run it bound to {claim_id}."),
                    "required": f"EXPERIMENT: <new name with distinct metric names>@{claim_id}",
                    "then": f"RECORD: {claim_id} | <name=value for each printed metric> | experiment",
                }
        return {
            "kind": "unbound",
            "reason": (f"{exp} ran without @{claim_id}, so its receipt is not bound to "
                       f"{claim_id} and RECORD will always be refused. Re-running the same "
                       f"script bound to the claim makes it recordable."),
            "required": f"EXPERIMENT: {exp}@{claim_id}",
            "then": then,
        }
    return None


def _unrecorded_experiment(
    entries: List[str],
    claims: List[Dict[str, Any]],
    workspace: str = "",
) -> Optional[Dict[str, Any]]:
    for idx in range(len(entries) - 1, -1, -1):
        text = entries[idx]
        upper = text.upper()
        if "[EXPERIMENT]" not in upper and "EXPERIMENT:" not in upper:
            continue
        if "EXPERIMENT_RAN" not in upper and "SUCCESS: EXPERIMENT" not in upper:
            continue
        # Defence-in-depth: skip entries whose body is a v4 guard message.
        # The primary fix is in outcome.py (guard msgs no longer get the
        # EXPERIMENT_RAN tag), but if a stale project.json was written before
        # that fix was deployed, those entries still carry [OUTCOME]: EXPERIMENT_RAN.
        # Seeing "[ALREADY RAN]" or "[OVERWRITE GUARD]" in the body means the
        # experiment wasn't actually executed — skip to avoid poisoning result_hint.
        if "[ALREADY RAN]" in upper or "[OVERWRITE GUARD]" in upper:
            continue
        # Honesty-flagged experiments (trivial/circular detected by honesty.py)
        # have "[HONESTY NOTE]" appended to their result by activate.py. No real
        # data was produced — the teaching note IS the entire output. Creating a
        # record_experiment obligation for these entries causes an unresolvable
        # deadlock: ASTRA cannot RECORD placeholder output, cannot run new
        # EXPERIMENTs while blocked, and rotates after 10 wasted cycles.
        # Live 2026-06-19: exp_topo_decay_scan flagged trivial → [HONESTY NOTE]
        # in result_hint → obligation required_next_move was nonsense garbage.
        # Fix: skip these entries entirely — the teaching note is already in
        # history, ASTRA can immediately write a better experiment.
        if "[HONESTY NOTE]" in upper:
            continue
        name = _extract_experiment_name(text)
        result_ref = _extract_result_ref(text)
        result_hint = _extract_experiment_result_hint(text)
        # ADVICE_FOR_GROK_RUN11: never carry checkpoint/status as result_hint
        try:
            from dream_prompts import is_system_status_evidence as _iss_h
            if result_hint and _iss_h(result_hint):
                result_hint = ""
        except Exception:
            if result_hint and any(
                m in result_hint.lower()
                for m in ("[checkpoint]", "autonomy=", "blast=", "conf now")
            ):
                result_hint = ""
        # When an experiment produces no output there is nothing to RECORD.
        # If ASTRA correctly responded with HYPOTHESIZE (the legal fallback),
        # treat this experiment as discharged — the hypothesis is the best
        # achievable evidence from a structurally-inert script run.
        # Live 2026-06-17: exp_GenerativeModel_v0_1 ran clean with no stdout,
        # generating an infinite record_experiment↔HYPOTHESIZE↔RECORD loop.
        if not result_hint and _successful_hypothesize_after(entries[idx + 1:]):
            return None
        # Name-first binding. Falls back to empty (NOT first-open-claim) so the
        # bridge admits HYPOTHESIZE — see _claim_id_from_experiment_name.
        claim_id = _claim_id_from_experiment_name(name, claims)
        if _successful_record_after(
            entries[idx + 1:],
            claim_id=claim_id,
            required_kind="experiment",
            result_hint=result_hint,
        ):
            return None
        # Item-2 (2026-07-27): do NOT discharge a successful experiment that
        # printed a real number just because I HYPOTHESIZEd afterward.
        # Live 22:34-22:40: generate_fractal printed 8000, then three
        # HYPOTHESIZE cycles; data never hit RECORD. Only discharge via
        # HYPOTHESIZE when there is nothing recordable, or the hint is error junk.
        # (Live 2026-06-20 entropy-not-found still discharges: unrecordable.)
        if not claim_id and _successful_hypothesize_after(entries[idx + 1:]):
            if not result_hint or _result_hint_unrecordable(result_hint):
                return None
            # else fall through — bind an open claim and require RECORD
        open_ids = [
            str(c.get("id") or "")
            for c in (claims or [])
            if c.get("id")
            and str(c.get("status") or "").lower() in ("hypothesis", "uncertain")
        ]
        # Ticket 5b + Item-2: bind when name-match missed.
        # Sole open claim, OR newest open claim when we have a recordable result.
        if not claim_id and open_ids:
            _was = ""
            if len(open_ids) == 1:
                _was = open_ids[0]
            elif result_hint and not _result_hint_unrecordable(result_hint):
                _was = open_ids[-1]
            if _was and bind_relevant_on():
                # ASTRA_BIND_RELEVANT: only a claim whose quantity this run measures, never one by position.
                claim_id = relevant_open_claim(name, result_ref, claims, open_ids, workspace, was=_was)
                if not claim_id and _SUBJECT_UNBOUND.get(f"{name}|{result_ref}"):
                    return None   # ASTRA_SUBJECT_MATCH: her own unbound result; no claim is pressed on it
            else:
                claim_id = _was
        # No open claim + unusable result (nan / errors): do NOT latch
        # record_experiment — that walls EXPERIMENT forever with a meta
        # HYPOTHESIZE (live 2026-07-31 00:41–01:29). Free mode; re-run better n.
        # result_ref counts as evidence too: an experiment that SAVED an
        # artifact but printed no number is still recordable. Consulting
        # result_hint alone silently dropped those.
        if not claim_id and not result_ref and (
                not result_hint or _result_hint_unrecordable(result_hint)):
            return None
        # Never put system-status into required_next_move (run 11 ouroboros).
        _rh = result_hint or ""
        try:
            from dream_prompts import is_system_status_evidence as _iss2
            if _iss2(_rh):
                _rh = ""
        except Exception:
            # dream_prompts is a lazy import here.  Without _iss2 the raw hint
            # survives, but _result_hint_unrecordable on the next line still
            # rejects the common status forms ("[checkpoint]", "autonomy=").
            _astra_silent_note('continuity._unrecorded_experiment', 2895)
        if _rh and _result_hint_unrecordable(_rh):
            _rh = ""
        # Claim text is a hypothesis, not a measurement receipt. When the
        # successful run supplies no usable hint, keep the evidence request
        # explicit instead of recovering numbers from the hypothesis itself.
        # NOTE: an empty _rh is NOT a poison string. _rh is sanitised above
        # (system-status and unrecordable hints are cleared to ""), so empty
        # simply means no digits were parsed out of the log line. The
        # required-move builder below carries the honest fallback
        # 'actual result from latest experiment' for exactly this case; a
        # guard returning None here made that fallback unreachable and
        # silently dropped the record_experiment obligation altogether,
        # so a successful experiment that printed no number discharged
        # itself and gather_evidence took the law.
        # ASTRA_RECORD_BINDABLE (default 1; 0 = always demand RECORD as before)
        if claim_id and os.environ.get("ASTRA_RECORD_BINDABLE", "1") != "0":
            _blk = None
            try:
                _blk = _record_blocker(name, result_ref, claim_id, workspace=workspace)
            except Exception:  # noqa: BLE001
                _astra_silent_note('continuity._unrecorded_experiment.blocker', 2899)
            if _blk:
                return {
                    "mode": "record_experiment",
                    "experiment": name,
                    "result_ref": result_ref,
                    "result_hint": result_hint,
                    "claim_id": claim_id,
                    "open_claim_ids": open_ids,
                    "required_next_move": _blk["required"],
                    "record_blocker": _blk["kind"],
                    "blocker_reason": _blk["reason"],
                    "then_move": _blk["then"],
                }
        required = (
            f"RECORD: {claim_id} | {_rh or 'actual result from latest experiment'} | experiment"
            if claim_id else
            _hypothesize_for_experiment(name, result_hint)
        )
        # Never promote meta-claim boilerplate as required_next_move
        if required.upper().startswith("HYPOTHESIZE:") and (
                "testable claim worth recording" in required.lower()
                or "indicates a specific testable claim" in required.lower()):
            if not claim_id:
                return None
            required = (
                f"RECORD: {claim_id} | "
                f"{result_hint or 'actual result from latest experiment'} | experiment"
            )
        required = record_move_with_ref(required, result_ref, workspace, check_file=True)   # ASTRA_OBLIGATION_RECORD_REF
        return {
            "mode": "record_experiment",
            "experiment": name,
            "result_ref": result_ref,
            "result_hint": result_hint,
            "claim_id": claim_id,
            "open_claim_ids": open_ids,
            "required_next_move": required,
        }
    return None


# ── Bridge-meta body sentinel ──────────────────────────────────────────────────
# A [RESEARCH] history entry whose body begins with one of these prefixes is the
# RECORD of a command the bridge BLOCKED — the body is the rejection text echoing
# back, not a real web result. Treating it as a citable source produced the
# recursive cite_research lockup observed live 2026-06-09: each blocked retry
# wrote the bridge's [BRIDGE OVERRIDE: ...] reply into history with a [RESEARCH]
# tag (because the *emitted* verb was RESEARCH), the next cycle's
# _uncited_research extracted that text as the source_hint, baked it into
# required_next_move, and the next rejection nested one level deeper. Skipping
# these entries severs the recursion.
_BRIDGE_BODY_PREFIXES = (
    "[BRIDGE OVERRIDE",
    "[REJECTED",
    "[CONTINUITY",
)


def _is_bridge_meta_body(body: str) -> bool:
    """True iff `body` is a bridge rejection echo rather than research output."""
    stripped = str(body or "").lstrip()
    if not stripped:
        return False
    upper = stripped.upper()
    return any(upper.startswith(prefix) for prefix in _BRIDGE_BODY_PREFIXES)


def _uncited_research(
    entries: List[str],
    claims: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    for idx in range(len(entries) - 1, -1, -1):
        text = entries[idx]
        upper = text.upper()
        if "[RESEARCH]" not in upper and "[SEARCH]" not in upper:
            continue
        if "NO RESULTS" in upper or "NO RELEVANT DATA" in upper or "ERROR" in upper:
            continue
        if "->" not in text or not text.split("->", 1)[1].strip():
            continue
        # Bridge-meta-only bodies are blocked retries, not real research — see
        # _BRIDGE_BODY_PREFIXES comment above for the live failure mode.
        body = text.split("->", 1)[1].strip()
        if _is_bridge_meta_body(body):
            continue
        claim_id = _first_open_claim_id(claims)
        query = _extract_research_query(text)
        claim_text = _claim_text(claims, claim_id)
        source_hint = _extract_research_source(text)
        if _successful_cite_after(entries[idx + 1:], claim_id=claim_id, source_hint=source_hint):
            return None
        # Treadmill brake: once the target claim already has enough literature
        # citations, don't auto-spawn a fresh cite_research obligation for
        # every new RESEARCH entry. Doing more research is not a violation of
        # the ledger; it's the normal way the agent stays current. Live
        # 2026-06-09 22:22→00:26: I CITEd C7 once, then every subsequent
        # RESEARCH entry made `_uncited_research` demand a new CITE against C7
        # for the new source_hint — forcing my to either cite every research
        # result verbatim or stop researching. Cap kills the treadmill at K
        # cites; the agent can still cite more by choice, but is not forced.
        _CITE_CAP_PER_CLAIM = 2
        if claim_id:
            for claim in claims or []:
                if str(claim.get("id") or "").strip().upper() == str(claim_id).upper():
                    literature_count = (
                        len(claim.get("sources") or [])
                        + sum(
                            1 for e in (claim.get("evidence") or [])
                            if str(e.get("kind") or "").strip().lower() == "literature"
                        )
                    )
                    if literature_count >= _CITE_CAP_PER_CLAIM:
                        return None
                    break
        # Circuit-breaker: if the agent has been blocked >= 3 times on the same
        # cite_research obligation since this research entry, the source_hint is
        # almost certainly impossible to reproduce verbatim (noisy web result,
        # paraphrase mismatch). Relax to claim_id-only so any honest CITE can
        # clear the obligation and I can move on. Live 2026-06-09: the agent
        # was trapped in a guess-loop on a topology query that returned Python
        # 3.14 release notes, which I couldn't sensibly cite.
        blocked_count = 0
        for later in entries[idx + 1:]:
            later_upper = str(later).upper()
            if (
                "[REJECTED / CONTINUITY]" in later_upper
                and "CITE_RESEARCH" in later_upper
                and (not claim_id or str(claim_id).upper() in later_upper)
            ):
                blocked_count += 1
        relaxed = blocked_count >= 3
        if relaxed:
            source_hint = ""
        # Belt-and-braces: even after _extract_research_source filtering,
        # discard any source_hint that is a degenerate marker.
        if _is_degenerate_source(source_hint):
            source_hint = ""
        required = (
            f"CITE: {claim_id} | {source_hint or 'actual source or finding from latest research'}"
            if claim_id else
            _hypothesize_for_research(query, source_hint)
        )
        return {
            "mode": "cite_research",
            "claim_id": claim_id,
            "claim": claim_text,
            "query": query,
            "source_hint": source_hint,
            "required_next_move": required,
            "relaxed_after_blocks": relaxed,
            "blocked_count": blocked_count,
        }
    return None


def _hypothesize_for_experiment(name: str, result_hint: str) -> str:
    _hint = result_hint or ""
    # Strip [HONESTY NOTE] teaching text injected by honesty.py — it is pipeline
    # boilerplate, not scientific content to hypothesize from. Also drop the
    # "Placeholder ..." print that typically precedes it in the same STDOUT.
    if "[HONESTY NOTE]" in _hint:
        _hint = _hint.split("[HONESTY NOTE]", 1)[0].strip().rstrip(";").strip()
    if _hint.lower().startswith("placeholder"):
        _hint = ""
    # Never use "testable claim worth recording" — that is a meta-claim marker
    # and activate._meta_claim_rejection always refuses it (live 2026-07-31).
    exp = name or "the latest experiment"
    if _hint and not _result_hint_unrecordable(_hint):
        return (
            "HYPOTHESIZE: "
            + f"Under the stated parameters of {exp}, the measured value "
            + f"is {_hint[:120]}."
        )[:220]
    return (
        "HYPOTHESIZE: "
        + f"Repeating {exp} with n>=2048 points yields a box-count dimension "
        + f"within 0.05 of log(3)/log(2) ≈ 1.585."
    )[:220]


def _hypothesize_for_research(query: str, source_hint: str) -> str:
    evidence = source_hint or f"the latest research for {query or 'the active project'}"
    return (
        "HYPOTHESIZE: "
        + f"{evidence} supports a specific testable claim worth citing."[:220]
    )


def _extract_filename(text: str) -> str:
    match = _FILE_RE.search(text or "")
    if match:
        for group in match.groups():
            if group:
                path = group.strip().strip('\'"`').replace('\\', '/')
                low = path.lower()
                # Preserve astra_tools/ prefix so Ticket 4 instrument repair
                # latches even when basename alone loses the path signal.
                if "astra_tools/" in low:
                    idx = low.find("astra_tools/")
                    return path[idx:]
                return os.path.basename(path)
    name = _extract_experiment_name(text)
    if name and not name.endswith(".py"):
        return f"{name}.py"
    return "the failing script"


def _extract_exception(text: str) -> str:
    matches = list(_EXCEPTION_RE.finditer(text or ""))
    if not matches:
        return "see DEBUG OUTPUT / traceback"
    match = matches[-1]
    head = match.group(1).strip()
    detail = (match.group(2) or "").strip()
    return f"{head}: {detail}" if detail else head


def _extract_source(text: str) -> str:
    match = _SOURCE_RE.search(text or "")
    if match:
        return match.group(1).strip()[:180]
    return "see failing traceback line"


def _extract_experiment_name(text: str) -> str:
    match = _EXPERIMENT_NAME_RE.search(text or "")
    if not match:
        return "latest experiment"
    raw = match.group(1) or match.group(2) or "latest experiment"
    raw = raw.strip().strip("'\"`")
    return os.path.basename(raw)


def _extract_result_ref(text: str) -> str:
    match = re.search(r"RESULT_REF:\s*([^\s]+)", str(text or ""), re.IGNORECASE)
    if not match:
        return ""
    return match.group(1).strip().strip("'\"`.,;)")


# Lightweight validator for extracted experiment hints. A "hint" should be the
# numeric/textual *result* the experiment produced, not an echo of a prior command.
# Live 2026-06-07: EXPERIMENT entries sometimes embed a previous DEBUG echo in their
# body, so the extractor grabbed `DEBUG: DEBUG: exp_c1_diagonal_zeroing_test.py` and
# the bridge then displayed it as the required_next_move — unfollowable garbage that
# kept the C1 loop alive. Reject anything that smells like a verb-echo.
_COMMAND_ECHO_RE = re.compile(
    r"^\s*(?:[A-Z][A-Z0-9_]{1,30}\s*:\s*){1,3}",  # 1-3 stacked VERB: prefixes
)
_BARE_FILENAME_RE = re.compile(r"^[^\s]{1,80}\.(?:py|json|md|txt)\s*$",
                               re.IGNORECASE)


def _looks_like_command_echo(hint: str) -> bool:
    """True when `hint` is JUST a regurgitated command (verb-prefix or bare filename)
    with NO trailing content — therefore not real result data."""
    s = str(hint or "").strip()
    if not s:
        return False
    after = _strip_command_echo_prefix(s)
    return not after  # echo-only (no real data after the verb-stack)


_COMMAND_ECHO_PREFIX_RE = re.compile(
    # Matches stacked VERB: prefixes (DEBUG: DEBUG: ...) optionally followed by a
    # bare filename token. Captures everything AFTER as group 1.
    r"^\s*(?:[A-Z][A-Z0-9_]{1,30}\s*:\s*){1,3}"
    r"(?:[^\s|]{1,80}\.(?:py|json|md|txt)\s*)?"
    r"(.*)$",
    re.IGNORECASE,
)


# Bridge / system meta-prefixes that should NEVER be treated as experimental output.
# Live 2026-06-07 round 3: a prior cycle's [BRIDGE OVERRIDE: ...] rejection message
# was stored as the outcome of an EXPERIMENT entry and the extractor returned it as
# the result_hint. The bridge then displayed it in required_next_move, making the
# obligation template unfollowable — and the C1 loop persisted a THIRD time.
_BRIDGE_META_PREFIXES = (
    "[BRIDGE",          # [BRIDGE OVERRIDE ...], [BRIDGE NOTE ...]
    "[REJECTED",        # [REJECTED / CONTINUITY ...]
    "[CRITICAL",        # [CRITICAL OVERRIDE / DEBUG ...]
    "[META",            # [META DIRECTIVE], [META]
    "[ARCHITECT",       # [ARCHITECT'S INNER MONOLOGUE]
    "[CHAIN",           # belt-and-braces — defense in depth with _strip_chain_markers
    "[OUTCOME",         # already covered explicitly below; redundancy is safe
    # Live 2026-06-16: arbiter obligation description text
    # ("ACTIVE OBLIGATION: RECORD - an experiment produced a result...")
    # leaked into result_hint via a history entry's result body, then
    # _hypothesize_for_experiment embedded it in d.required, and the
    # deterministic fallback sent it as a live HYPOTHESIZE command.
    "ACTIVE OBLIGATION",
    "NOTE:",            # bridge one-line notes embedded in results
    "REQUIRED NEXT MOVE",  # arbiter directive text
)


def _is_bridge_meta_line(line: str) -> bool:
    """True when `line` is a system/bridge-injected meta marker rather than real
    experimental output. Used by the result-hint extractor to skip these lines."""
    s = str(line or "").lstrip()
    # Skip a leading `->` (when an outcome body starts with a stray arrow).
    if s.startswith("->"):
        s = s[2:].lstrip()
    return s.upper().startswith(_BRIDGE_META_PREFIXES)


# Round 4 (live 2026-06-07): bridge meta can appear MID-line, not just at the start.
# A STDOUT line like `foo bar -> [BRIDGE OVERRIDE: stuff]` passed `_is_bridge_meta_line`
# (line doesn't start with `[BRIDGE`) so the entire polluted line became the result_hint.
# Truncate any line at the first occurrence of a bridge-meta marker, with or without a
# leading `->`. This is the most defensive pass: even if a new meta prefix is added we
# only need to extend the prefix list to keep the truncator catching it.
_BRIDGE_META_MIDLINE_RE = re.compile(
    r"(?:\s*->\s*)?\[(?:BRIDGE|REJECTED|CRITICAL|META|ARCHITECT|CHAIN|OUTCOME)",
    re.IGNORECASE,
)


def _truncate_at_bridge_meta(line: str) -> str:
    """Return `line` with any trailing bridge-meta marker (and a `->` if present
    immediately before it) chopped off. If the marker is at column zero, returns ''."""
    if not line:
        return ""
    m = _BRIDGE_META_MIDLINE_RE.search(line)
    if m is None:
        return line.rstrip()
    return line[:m.start()].rstrip()


def _strip_command_echo_prefix(text: str) -> str:
    """If `text` starts with one or more `VERB:` prefixes (optionally followed by a
    bare filename like exp_foo.py), peel them off and return the rest. Real result
    data survives; verb-echo garbage is removed. Live 2026-06-07 fix: an EXPERIMENT
    STDOUT line like `DEBUG: DEBUG: exp_c1.py raw entropy=0.8664 ...` became the
    bridge's required_next_move; stripping the prefix recovers `raw entropy=0.8664 ...`."""
    s = str(text or "").strip()
    if not s:
        return ""
    m = _COMMAND_ECHO_PREFIX_RE.match(s)
    if not m:
        return s
    tail = (m.group(1) or "").strip()
    return tail


def _extract_experiment_result_hint(text: str) -> str:
    """Extract a short, human-readable hint of what the experiment produced.
    Wrapped so any extraction that is JUST a command-echo (no real data) falls
    through to the caller's clean fallback ("actual result from latest experiment")
    — live 2026-06-07: a stale DEBUG line bleeding into the EXPERIMENT body was
    rendering the bridge's required_next_move unfollowable and the C1 loop never
    cleared."""
    hint = _raw_extract_experiment_result_hint(text)
    return "" if _looks_like_command_echo(hint) else hint


def _raw_extract_experiment_result_hint(text: str) -> str:
    raw = _strip_chain_markers(str(text or ""))
    json_hint = _extract_script_result_hint(raw)
    if json_hint:
        return json_hint
    if "STDOUT:" in raw:
        body = raw.split("STDOUT:", 1)[1]
        # ASTRA_HINT_SKIPS_RECALL (Wren, 1 Dec 2026; default 1; 0 = as before): reflection.py appends its recall
        # block ("EARLIER RUNS AND KEPT RULES for EXPERIMENT ...") right after the run's STDOUT; it is memory, not
        # output, but it was read into result_hint and so into her RECORD obligation (live 1 Dec, edge_n2048).
        _cut = ("STDERR:", "[OUTCOME]:", "RESULT_REF:", "=== RUN")
        if os.environ.get("ASTRA_HINT_SKIPS_RECALL", "1").strip().lower() not in ("0", "off", "false", "no"):
            _cut = _cut + ("EARLIER RUNS AND KEPT RULES for EXPERIMENT",)
        for marker in _cut:
            if marker in body:
                body = body.split(marker, 1)[0]
        # Walk each line, SKIP bridge-meta lines outright, PEEL any leading
        # verb-echo prefix, keep what carries real content. Aggregate with " ; "
        # (preserves the legacy multi-line summary shape test_continuity_ledger
        # expects). Round 3 (2026-06-07): also skips [BRIDGE OVERRIDE ...] and
        # friends that earlier leaked through as "experiment results."
        cleaned_lines = []
        for line in body.splitlines():
            stripped = line.strip()
            if not stripped or _is_bridge_meta_line(stripped):
                continue
            # Skip error/warning lines — they are failure messages, not results.
            # Live 2026-06-17: "Starting Multi-Path Scan... ; not found. Please ensure..."
            # leaked into result_hint because the script printed "ERROR: ... not found"
            # and rc=0 (FileNotFoundError was caught). The error text then poisoned
            # required_next_move as a nonsense HYPOTHESIZE payload.
            s_upper = stripped.upper()
            if s_upper.startswith(("ERROR:", "WARNING:", "TRACEBACK", "EXCEPTION:")):
                continue
            # Live 16:31: SI checkpoint banners must never become result_hint
            if (
                "[CHECKPOINT]" in s_upper
                or "AUTONOMY=" in s_upper
                or "REQUIRE_CONTRACT" in s_upper
                or "RUNNING SELF-EVAL" in s_upper
                or "APPRENTICE AUTO-COMPLETE" in s_upper
            ):
                continue
            # Skip separator / section-header lines that carry no result data.
            # Live 2026-06-17: "--- Running test with override weights: {...} ---"
            # was picked up as the result hint for exp_regret_weight_shift_scan,
            # then propagated as a HYPOTHESIZE body with the raw Python dict as
            # hypothesis text. Separator lines start with "---" or "==="; they
            # are never real quantitative results.
            if stripped.startswith(("---", "===")):
                continue
            # Mid-line bridge meta: chop everything from the first marker onward.
            stripped = _truncate_at_bridge_meta(stripped).strip()
            if not stripped:
                continue
            cleaned = _strip_command_echo_prefix(stripped)
            if cleaned and not _is_bridge_meta_line(cleaned):
                cleaned_lines.append(cleaned)
        if cleaned_lines:
            return _short(" ; ".join(cleaned_lines), 180)
    if "->" in raw:
        body = raw.split("->", 1)[1]
        for line in body.splitlines():
            line = line.strip()
            if not line or line.upper().startswith(("SUCCESS:", "SUCCESS (", "[OUTCOME]", "RESULT_REF:")):
                continue
            if _is_bridge_meta_line(line):
                continue
            # Skip separator/header lines and executor "no output" notes.
            # Live 2026-06-17: "=== RUN exp_GenerativeModel_v0_1.py -> SUCCESS ..."
            # was returned from the -> branch because the === filter only covered
            # the STDOUT branch. Also skip the "(no output...)" executor message.
            if line.startswith(("---", "===")) or line.startswith("(no output"):
                continue
            # Mid-line bridge meta — chop and re-check.
            line = _truncate_at_bridge_meta(line).strip()
            if not line:
                continue
            cleaned = _strip_command_echo_prefix(line)
            if not cleaned or _is_bridge_meta_line(cleaned):
                continue
            return _short(cleaned, 180)
    return ""


def _extract_script_result_hint(text: str) -> str:
    marker = '"script_result"'
    if marker not in str(text or ""):
        return ""
    try:
        start = text.index("{", max(0, text.index(marker) - 80))
        end = text.rindex("}") + 1
        payload = json.loads(text[start:end])
    except Exception:  # noqa: BLE001
        return ""
    result = payload.get("script_result") if isinstance(payload, dict) else None
    if result is None:
        return ""
    if isinstance(result, dict):
        bits = [f"{k}={v}" for k, v in result.items()]
        return _short(", ".join(bits), 180)
    return _short(str(result), 180)


def _extract_research_source(text: str) -> str:
    if "->" in str(text or ""):
        body = str(text).split("->", 1)[1]
    else:
        body = str(text or "")
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        upper = line.upper()
        if upper.startswith("[OUTCOME]") or upper.startswith(("SUCCESS:", "SUCCESS (")) or upper.startswith("ERROR:"):
            continue
        # Belt-and-braces: a result line beginning with bridge-meta brackets is
        # a rejection echo, not a citable source -- see _BRIDGE_BODY_PREFIXES.
        if any(upper.startswith(prefix) for prefix in _BRIDGE_BODY_PREFIXES):
            continue
        line = re.sub(r"^\s*(?:[-*]|\d+[.)])\s*", "", line).strip()
        line = re.sub(r"^\[([^\]]+)\]\s*:\s*", r"\1 - ", line).strip()
        url = _URL_RE.search(line)
        if url:
            return line[:240].rstrip(".,;")
        if ":" in line and len(line.split(":", 1)[0]) <= 80:
            return line.replace(":", " - ", 1)[:240].rstrip(".,;")
        if len(line) >= 12:
            candidate = line[:240].rstrip(".,;")
            # Block section-marker text from becoming a source_hint.
            # _is_degenerate_source defined below; keep the early-return path
            # clean so the loop continues searching for a real source line.
            if not _is_degenerate_source(candidate):
                return candidate
    return ""


_SOURCE_MARKERS = frozenset({
    "-- search snippets ---", "-- search snippets --",
    "search snippets", "no results", "no relevant data",
    "no usable source found", "no data", "---",
})


def _is_degenerate_source(text: str) -> bool:
    """Return True if text is a section-marker / placeholder, not a citable source.

    Live 2026-06-25: _extract_research_source returned "-- SEARCH SNIPPETS ---"
    verbatim when the research body's first non-empty line was that section header.
    It then became the source_hint in _uncited_research, producing the obligation
    "CITE: C3 | -- SEARCH SNIPPETS ---" — ASTRA echoed the header as my citation.

    NOTE: The bullet-strip re.sub in _extract_research_source turns
    "-- SEARCH SNIPPETS ---" into "- SEARCH SNIPPETS ---" before this runs,
    so we must match both the raw and post-strip forms.
    """
    t = text.strip().lower()
    t_clean = t.lstrip("-").lstrip("=").strip().rstrip("-").rstrip("=").strip()
    if not t_clean or len(t_clean) < 4:
        return True
    if t_clean in _SOURCE_MARKERS:
        return True
    # Catch "search snippets" anywhere in the string (handles post-strip forms
    # like "- SEARCH SNIPPETS ---" → "search snippets" after cleanup).
    if "search snippets" in t_clean:
        return True
    # Matches "-- search snippets ---", "=== sources ===", etc.
    if t.startswith("--") or t.startswith("===") or t.startswith("---"):
        return True
    return False


def _repair_next_move(text: str, filename: str) -> str:
    """Prefer inventory / same-name EXPERIMENT / PATCH — never ghost DEBUG."""
    try:
        import behavior_guards as _bg_rm
        if _bg_rm.is_missing_code_surface(text):
            return _bg_rm.repair_fallback_command(
                filename, inventory_pending=False, file_exists=False)
        if _bg_rm.is_import_failure(text):
            return "READ: astra_tools"
    except Exception:  # noqa: BLE001
        if "ARCHIVE-ONLY" in text.upper() or "NOT FOUND" in text.upper():
            return f"FORGE: paper/experiments/{os.path.basename(filename or 'exp_new.py')} | <full script>"
    upper = text.upper()
    fname = filename or "exp_broken.py"
    base = os.path.basename(fname)
    # After DEBUG analysis is visible, PATCH; otherwise re-run same experiment
    # with a fixed body (not DEBUG of a different invented name).
    if "DEBUG ANALYSIS" in upper or "DEBUG OUTPUT" in upper:
        return f"PATCH: {base} | exact old failing line | fixed line"
    stem = base[:-3] if base.endswith(".py") else base
    if stem.startswith("exp_"):
        stem = stem[4:]
    return f"EXPERIMENT: {stem} | # rewrite fixed full script; print a number"


def _first_open_claim_id(claims) -> Optional[str]:
    for claim in (claims or []):
        status = str(claim.get("status") or "").lower()
        if status in {"hypothesis", "uncertain"}:
            cid = str(claim.get("id") or "").strip()
            if cid:
                return cid
    return ""


def _claim_text(claims, claim_id: str) -> str:
    for claim in (claims or []):
        if str(claim.get("id") or "").strip() == claim_id:
            return str(claim.get("text") or "").strip()
    return ""


def _extract_research_query(text: str) -> str:
    """Extract the search query string from a RESEARCH history entry.
    A RESEARCH entry looks like: 'RESEARCH: query text -> results'
    or '[RESEARCH] query text -> results'. Returns the query portion."""
    raw = _strip_chain_markers(str(text or ""))
    for prefix in ("RESEARCH:", "[RESEARCH]", "SEARCH:"):
        idx = raw.upper().find(prefix)
        if idx != -1:
            raw = raw[idx + len(prefix):].strip()
            break
    if "->" in raw:
        raw = raw.split("->", 1)[0].strip()
    return _short(raw, 120)
