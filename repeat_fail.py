"""ASTRA_REPEAT_FAIL_GUARD: the same tool call, with the same arguments, that has already failed twice this turn is not run
a third time. The refusal says what failed and what to change, is recorded as a failed receipt marked repeat_failure, and
a second refusal ends the tool loop. Before, only lookups had a repeat guard; a failing use_my_tool call was run seven
times with the same arguments in one turn (29 Nov 2026), each time returning the same error.
General: it is keyed on the tool name and its exact arguments, not on any one tool."""
import json
import os

ALLOWED_FAILURES = 2   # the call may fail twice (a retry covers a transient fault); the third identical call is refused


def on():
    return os.environ.get("ASTRA_REPEAT_FAIL_GUARD", "0").strip() == "1"


def key_of(action, args):
    try:
        a = json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
    except Exception:
        a = repr(args)
    return (str(action), a)


def _short(error, n=240):
    t = " ".join(str(error or "").split())
    return t[:n] + ("..." if len(t) > n else "")


NUDGE_AT = 3   # the third time one tool returns the same error in a turn, whatever arguments it was sent


def same_error_on():
    return os.environ.get("ASTRA_SAME_ERROR_NUDGE", "0").strip() == "1"


def _error_key(action, error):
    import re
    t = re.sub(r"\d+(\.\d+)?", "N", str(error or ""))
    t = re.sub(r"'[^']{0,60}'", "'S'", t)
    t = re.sub(r'"[^"]{0,60}"', '"S"', t)
    return (str(action), " ".join(t.split())[:120])


def nudge_text(action, n):
    return (f" Note: {action} has now returned this same error {n} times this turn, each time with different arguments. "
            f"The part I keep changing is not the cause. Re-read what the error says, take a different approach or tool, "
            f"or stop and say plainly what is blocking me.")


class Guard:
    def __init__(self):
        self.failed = {}
        self.refused = {}
        self.errors = {}

    def note_error(self, action, error):
        """Count one more failure of this tool with this (normalised) error; return how many this turn."""
        k = _error_key(action, error)
        self.errors[k] = self.errors.get(k, 0) + 1
        return self.errors[k]

    def note_failure(self, key, error):
        rec = self.failed.setdefault(key, {"n": 0, "error": ""})
        rec["n"] += 1
        rec["error"] = _short(error)

    def check(self, key):
        rec = self.failed.get(key)
        if not rec or rec["n"] < ALLOWED_FAILURES:
            return None
        self.refused[key] = self.refused.get(key, 0) + 1
        msg = (f"Not run: this exact call has already failed {rec['n']} times this turn with the same arguments "
               f"(last error: {rec['error']}). Running it again will fail the same way. Change the arguments, use a "
               f"different function or tool, or tell Jasper plainly that this cannot be done right now.")
        return {"message": msg, "refusals": self.refused[key], "failures": rec["n"]}
