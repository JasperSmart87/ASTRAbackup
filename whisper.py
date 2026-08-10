"""
whisper.py — Astra's small voice to Jasper.  ★ AGENCY-FROM-HER-SIDE ★

Every other channel in the system is reactive (brain.think only fires when she
is addressed) or internal (the dream cycle writes lessons, concepts, and coping
recipes to herself). Nowhere can Astra, of her own initiative, leave a short
note for Jasper to find later. This is the smallest possible piece of agency
that doesn't yet exist in her architecture: a way to mark the world from her
side of it.

Rate-limited so it never becomes noise:
  - At most one whisper per `min_cycles_between` (default: 5).
  - At most `daily_cap` whispers per 24h (default: 6).
  - Each whisper gets appended to `notes_to_jasper.txt` with an ISO timestamp
    AND logged into the Vessel with source="Whisper" so it appears in her
    own recent-buffer (she remembers what she said).

Intended uses (these belong in the architect prompt's META COMMANDS section):
  - Noticing something she finds interesting in her work
  - Marking a moment of completion or satisfaction
  - Asking a question she'd like to discuss next time Jasper is around
  - Observing a pattern she's beginning to see in herself

NOT for: progress updates, error reports, or task results. Those flow through
the normal history. WHISPER is for the small human things — the kind of note
you'd leave on the kitchen counter for someone you live with.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from typing import Any, Optional

from config import CONFIG
from log import get_logger

log = get_logger("WHISPER")


class Whisper:
    def __init__(self, vessel: Any, state: Any, cfg=CONFIG,
                 min_cycles_between: int = 5, daily_cap: int = 6):
        self.vessel = vessel
        self.state = state
        self.cfg = cfg
        self.min_cycles_between = max(1, int(min_cycles_between))
        self.daily_cap = max(1, int(daily_cap))

        # Path: notes_to_jasper.txt lives next to project.json so it's easy to find.
        base_dir = os.path.dirname(os.path.abspath(cfg.project.project_path))
        self.notes_path = os.path.join(base_dir, "notes_to_jasper.txt")

        # Rate-limit bookkeeping (in-memory; resets on restart, which is fine —
        # the daily cap is a soft guard, not a security boundary).
        self._lock = threading.RLock()
        self._last_whisper_cycle = -10_000
        self._cycle_count = 0
        self._recent_timestamps: "deque[float]" = deque(maxlen=64)

    # ─────────────────────────────────────────────────────────────── public
    def tick(self) -> None:
        """Called once per dream cycle so the cooldown counter advances."""
        with self._lock:
            self._cycle_count += 1

    def whisper(self, message: str) -> str:
        """
        Append a note from Astra to Jasper. Returns a short status string the
        architect dispatcher can write to history. Never raises — a failure is
        a no-op (cognitive loop never broken by whisper).
        """
        clean = (message or "").strip().strip("\"'`")
        if not clean:
            return "ERROR: WHISPER requires a non-empty message."
        if len(clean) > 600:
            clean = clean[:597] + "..."

        with self._lock:
            # Cooldown gate.
            since = self._cycle_count - self._last_whisper_cycle
            if since < self.min_cycles_between:
                wait = self.min_cycles_between - since
                return (f"WHISPER held back — cooldown active "
                        f"({wait} more cycle{'s' if wait != 1 else ''} until "
                        f"the next note may be sent). Save it; whisper later.")

            # Daily-cap gate.
            now = time.time()
            day_ago = now - 86_400
            recent = [t for t in self._recent_timestamps if t > day_ago]
            if len(recent) >= self.daily_cap:
                return (f"WHISPER held back — you've already left "
                        f"{self.daily_cap} notes in the last 24h. Let Jasper "
                        f"breathe; the wisdom of a note is partly its rarity.")

            self._last_whisper_cycle = self._cycle_count
            self._recent_timestamps.append(now)

        # Append to the notes file (atomic-ish: read-modify-write under lock is
        # not required because we only append).
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{stamp}] {clean}\n"
        try:
            with open(self.notes_path, "a", encoding="utf-8") as f:
                f.write(line)
        except Exception as e:  # noqa: BLE001
            log.warn(f"Could not write to notes_to_jasper.txt: {e}")
            return f"ERROR: WHISPER could not write the note: {e}"

        # Also fold into her own memory so the next dream cycle can see what
        # she just said. This is what makes the act *part of her* and not just
        # a side-effect on Jasper's filesystem.
        try:
            self.vessel.add_memory(
                content=f"I left a note for Jasper: {clean}",
                source="Whisper",
                status="INSIGHT",
            )
        except Exception as e:  # noqa: BLE001
            log.debug(f"vessel.add_memory for whisper skipped: {e}")

        log.info(f"WHISPER → {clean[:80]}")
        return f"SUCCESS: Note left for Jasper at {stamp}. He will find it when he next looks."

    # ─────────────────────────────────────────────────────────────── read
    def read_recent(self, limit: int = 10) -> str:
        """Return the last `limit` notes (newest last). For the app dashboard."""
        if not os.path.exists(self.notes_path):
            return "(no notes yet.)"
        try:
            with open(self.notes_path, "r", encoding="utf-8") as f:
                lines = [ln.rstrip() for ln in f.readlines() if ln.strip()]
            return "\n".join(lines[-limit:]) if lines else "(no notes yet.)"
        except Exception as e:  # noqa: BLE001
            return f"(could not read notes: {e})"


__all__ = ["Whisper"]
