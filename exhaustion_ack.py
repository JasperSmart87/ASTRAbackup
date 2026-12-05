"""ASTRA_EXHAUSTION_NIGHT_ACK (Wren, 27 Oct 2026; only "1" turns it on).

25 Oct 2026, 06:03-09:07 GMT: her body took her down at sleep pressure 0.78 every ~45 s (118 takedowns),
while the server held the exhaustion night open, because the only wire that told her body "a night is
open" was the interoception reply -- and every one of those replies was aborted by the vessel at 3 s
while the server waited ~4 s on a blind temperature sensor. Her body never set `resting`, so S never
drained (0.914 throughout) and the takedown re-fired. step9 (ASTRA_CORE_TEMP_OFF_REPLY, live since
09:06 GMT that day) took the slow read out of that reply, and the loop stopped.

This is the second wire: the reply to the takedown itself (/vessel/waking POST, reason "exhaustion")
carries the rest the server now holds, in the same shape the interoception reply sends, so the body
knows straight away and no longer depends on one reply path. `night_ack.ends_below` is the server's own
close bar for an exhaustion night (CONFIG.project.sleep_pressure_settled), passed along so the body can
let go of the flag itself if no status reply reaches it. No threshold, choice or wording changes.

Off (anything but "1"): reply_fields returns {} and the reply is exactly as before.
"""
import os

SWITCH = "ASTRA_EXHAUSTION_NIGHT_ACK"


def on() -> bool:
    return os.environ.get(SWITCH) == "1"


def reply_fields(rest, settled):
    """Extra fields for the takedown reply: {} when there is no night to tell the body about."""
    if not isinstance(rest, dict) or not rest:
        return {}
    ack = {"reason": str(rest.get("reason") or "")}
    if ack["reason"] == "exhaustion":
        try:
            ack["ends_below"] = float(settled)
        except (TypeError, ValueError):
            pass
    return {"resting": rest, "night_ack": ack}
