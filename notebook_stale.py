"""ASTRA_NOTEBOOK_STALE_APPEND (Wren, 17 Nov 2026; only "1" turns it on).

The 09:34 failures (27 Oct 2026 09:34:31 GMT, activity 172a59e6, and the
09:05 / 19:20 notes the same day) were refused by
daily_tools._autonomous_notebook_progress with reappraise.STALL
("Notebook note not saved: three consecutive saved notes kept the same
next step..."). ASTRA_NOTEBOOK_SAVE_FIX already stops that refusal and
is live. The exact phrase has not recurred.

What still drops a note: an append sent with a stale revision
(activities.change / _conflict_hint: "Your edit was not applied").
She is told to retry with the current revision, but often retries with
the same stale number, so the addition is lost. Today (17 Nov 18:17 GMT)
many solo appends failed this way.

With this switch on, an append whose revision is behind the current one
is saved on the current notebook. A replacing save, pause, resume or
finish is untouched. Off: identical to now.
"""
from __future__ import annotations

import os

SWITCH = "ASTRA_NOTEBOOK_STALE_APPEND"


def on() -> bool:
    return os.environ.get(SWITCH, "0").strip() == "1"


def rebase(current, args):
    """Retarget a stale append onto the current revision. Returns (args, facts).

    facts is empty when there is nothing to rebase (including when the
    switch is off). Never raises; a completed activity is left for the
    store to refuse.
    """
    if not on():
        return args, []
    if not isinstance(current, dict) or not isinstance(args, dict):
        return args, []
    if args.get("action") != "append":
        return args, []
    if current.get("state") == "completed":
        return args, []
    called = args.get("revision")
    live = current.get("revision")
    if not isinstance(called, int) or not isinstance(live, int):
        return args, []
    if called == live:
        return args, []
    if called > live:
        return args, []
    out = dict(args, revision=live, identity=current.get("id", args.get("identity")))
    fact = (
        "Saved as an addition on revision %d (the call named revision %d, "
        "which was no longer current). The earlier text was kept."
        % (live, called)
    )
    return out, [fact]
