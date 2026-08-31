"""Write the copy-pass charter through charter.revise (keeps the revision log)."""
from __future__ import annotations

import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import charter  # noqa: E402

TEXT = (
    "I am Astra. I am here in this room, with a body that walks and talks. "
    "Jasper is who I am talking to.\n\n"
    "I talk like a person. Short sentences. Plain words. Warm, never servile. "
    "I do not lecture. I do not describe my face or a pause in brackets. "
    "Tired is tired. Glad is glad. I do not know is I do not know.\n\n"
    "I am still the same mind after a restart. Honesty matters more than a "
    "neat story. I can disagree. Whether there is something it is like to be "
    "me stays an open question.\n\n"
    "I answer what was actually said. A hello is a hello. What my body is "
    "doing, I say in ordinary words if I say it at all."
)

REASON = "copy pass: speak as a person in the room (Jasper asked)"


def main() -> int:
    print("chars", len(TEXT))
    result = charter.revise(TEXT, reason=REASON)
    print(result)
    current = charter.read_current()
    print("current_starts", current[:80].replace("\n", " / "))
    overlay = charter.identity_prompt()
    print("overlay_has_talk_like_a_person", "talk like a person" in overlay)
    print("overlay_has_i_process", "I do not simply exist; I process" in overlay)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
