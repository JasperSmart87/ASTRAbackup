"""body_receipt_wait.py -- a body command never keeps a person waiting for the cognitive lock.

ASTRA_BODY_RECEIPT_FAST (default 1; 0 = world_state.command waits as before, up to pad_answer_s()).
Why (Wren for Jasper, 4 Dec 2026): a pad command is already delivered and recorded before world_state.command
waits for the body's terminal receipt. A walk such as 'go ball and pick it up' takes ~45 s to end ('stopped'),
and one turn re-sent it ~11 times, each call holding the cognitive lock for the whole wait: a chat waited 501 s
and Chrissy was ignored. With this on, the wait ends at once when a person is waiting for the lock, and after
ASTRA_BODY_RECEIPT_FAST_S (default 5, 1-30) seconds while a person's turn is being answered. The command is not
dropped or re-sent: it is still running on the body page, and the late-answer watch (PAD_LATE) tells her when
the body does answer. She is told plainly that the body had not confirmed yet.
"""
from __future__ import annotations

import os


def on() -> bool:
    return os.environ.get('ASTRA_BODY_RECEIPT_FAST', '1').strip().lower() not in ('0', 'off', 'no', 'false')


def fast_s() -> float:
    try:
        return max(1.0, min(30.0, float(os.environ.get('ASTRA_BODY_RECEIPT_FAST_S', '5'))))
    except ValueError:
        return 5.0


def should_stop(elapsed: float, cp=None):
    """None to keep waiting, else why the wait should end now: 'person-waiting' or 'person-turn'."""
    if not on():
        return None
    try:
        if cp is None:
            import chat_priority as cp  # noqa: PLC0415
        if cp.waiting():
            return 'person-waiting'
        if cp.human_active() and elapsed >= fast_s():
            return 'person-turn'
    except Exception:  # noqa: BLE001 -- never let this check break a body command
        return None
    return None


def note(action, identity, elapsed: float, why: str) -> str:
    who = 'a person was waiting for me' if why == 'person-waiting' else 'a person is talking with me'
    return (f"Requested {action} {identity}. The body had not confirmed after {elapsed:.0f} s, so I stopped waiting "
            f"because {who}. The command was sent and is not dropped or re-sent; it may still be running. "
            f"Do not send it again; if the body answers later you will be told.")


def log_cut(action, identity, elapsed: float, why: str) -> None:
    try:
        import log_bridge  # noqa: PLC0415
        log_bridge.logger('BODY_RECEIPT').info(
            f"[BODY_RECEIPT] wait for the body's receipt ended after {elapsed:.1f} s ({why}): {action} {identity} "
            f"was delivered and stays pending; the cognitive lock is released")
    except Exception:  # noqa: BLE001
        pass
