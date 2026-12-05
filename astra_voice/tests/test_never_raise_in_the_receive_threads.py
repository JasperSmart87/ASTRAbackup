# -*- coding: utf-8 -*-
"""The two promises that keep a call from going silently deaf, tested by making them break.

A dead discord.py socket-reader thread (the reader callback raised) or an admit() that raised into it means no
more audio and no log line: the exact failure of voice-recv issue #51.  The code handles both (reader.callback,
DaveGuard.admit); until now no test made either raise, so deleting the handler passed all 595 tests (mutants
grd08/grd09 of the hygiene review survived)."""
import pytest

from astra_voice.recv.dave_guard import DaveGuard
from astra_voice.tests.test_recv_reader import SSRC1, U1, Rig, encrypt_stream, group  # noqa: F401  (group is a fixture)
from astra_voice.tests.recv_helpers import real_opus_frames


class _Hostile:
    """A packet whose attributes explode when the guard looks at them."""

    @property
    def version(self):
        raise RuntimeError("hostile packet")


def test_admit_never_raises_into_the_socket_thread():
    g = DaveGuard(state_provider=lambda: (None, 1), id_for_ssrc=lambda s: None)
    assert g.admit(_Hostile()) == []
    assert g.totals["internal_errors"] == 1


def test_admit_survives_a_broken_ssrc_lookup():
    class P:
        version, payload, decrypted_data, padding, ssrc, sequence = 2, 120, b"abc", False, 5, 1

    def boom(_ssrc):
        raise KeyError("lookup")
    g = DaveGuard(state_provider=lambda: (None, 1), id_for_ssrc=boom)
    assert g.admit(P()) == []
    assert g.totals["internal_errors"] == 1


def test_the_reader_callback_never_raises_into_discordpys_thread(group, monkeypatch):  # noqa: F811
    rig = Rig(group, mapping={SSRC1: U1})
    cts = encrypt_stream(group, U1, real_opus_frames(2, 440.0))

    def boom(_packet):
        raise RuntimeError("guard blew up")
    monkeypatch.setattr(rig.guard, "admit", boom)
    rig.send(SSRC1, 0, cts[0])                        # must not raise
    rig.send(SSRC1, 1, cts[1])                        # and the reader must still take the next datagram
    assert rig.guard.totals["internal_errors"] == 2
