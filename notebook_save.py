"""ASTRA_NOTEBOOK_SAVE_FIX (Wren, 27 Oct 2026; only "1" turns it on).

Root cause (her notes refused at 09:06-09:07, 09:36 and 19:21-19:22 GMT on 27 Oct):
daily_tools._autonomous_notebook_progress refused a solo note once an activity had
three saves in a row with the same next_step field and a changed notebook. Her
activities never set the next_step field (it stays ''); she writes her next step
inside the notebook text. A note without a next_step argument counts as "the same
next step", so from the third save on EVERY note on that activity was refused and
dropped (both of her activities that morning), including her retries. Appends over
1500 characters were also refused by a separate limit after that.

With the switch on, nothing is refused for that reason: the note is saved, and the
receipt carries plain facts (how many saves in a row kept next_step the same; when
a save replaced the whole notebook text, which revision still holds the earlier
text). Every other check (revision, completed activity, 50000-character notebook
limit) is unchanged and still says why. Facts only; nothing is written in her voice,
and nothing suggests what she should do.
"""
import json
import os

SWITCH = "ASTRA_NOTEBOOK_SAVE_FIX"
APPEND_MAX = 50000          # the notebook's own limit in activities.change; was 1500 for an addition


def on():
    return os.environ.get(SWITCH, "0").strip() == "1"


def _same_next_step_run(current, db_rows):
    """Count of newest consecutive Astra saves that kept next_step the same and changed the notebook."""
    run = 0
    recent = [json.loads(r) for r in db_rows]
    for newer, older in zip(recent, recent[1:]):
        a, b = newer.get("snapshot") or {}, older.get("snapshot") or {}
        if (newer.get("action") != "save" or newer.get("actor") != "Astra"
                or a.get("next_step") != b.get("next_step") or a.get("notebook") == b.get("notebook")):
            break
        run += 1
    return run


def facts(current, args, activities):
    """Plain facts for the receipt of a solo append/save. Never raises; [] when nothing to say."""
    out = []
    try:
        if args.get("revision") != current.get("revision"):
            return out           # the store answers a stale revision itself
        proposed = args.get("next_step")
        keeps = not (isinstance(proposed, str) and proposed.strip() != current.get("next_step"))
        if keeps:
            with activities.database() as db:
                rows = [r["data"] for r in db.execute(
                    "SELECT data FROM events WHERE activity=? ORDER BY revision DESC LIMIT 12", (current["id"],))]
            run = _same_next_step_run(current, rows)
            if run == 3:   # said once, where the old guard first refused; not repeated on every later note
                ns = current.get("next_step") or ""
                out.append("Saved. The next_step field is %s and stayed the same over the last %d saved notes, "
                           "this one included; text written under a 'Next step' heading inside the notebook "
                           "does not change that field." % (repr(ns) if ns else "empty", run + 1))
        if args.get("action") == "save" and isinstance(args.get("notebook"), str):
            old = (current.get("notebook") or "").strip()
            new = args["notebook"].strip()
            if old and new != old and not new.startswith(old):
                out.append("This save replaced the whole notebook text (%d characters before, %d now). "
                           "The earlier text is kept in revision %d and can be brought back with "
                           "update_activity action restore, restore_revision %d."
                           % (len(old), len(new), current["revision"], current["revision"]))
    except Exception:  # noqa: BLE001 -- facts never block a save
        return out
    return out


def attach(item, notes):
    """The saved item, with the facts as 'note' when there are any (unchanged otherwise)."""
    if not notes or not isinstance(item, dict):
        return item
    prior = item.get("note")
    return dict(item, note=" ".join(([prior] if prior else []) + list(notes)))
