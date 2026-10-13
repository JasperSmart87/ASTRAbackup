# -*- coding: utf-8 -*-
"""Two token paths the spike's own tests do not reach (hygiene review, mutants spk02 and spk05 survived).

1. The unexpected-error path: `except Exception` prints the error and calls log.exception(); a later edit that put
   the token into that message (it is a local of run(), one keystroke away) passed every test, because only the
   good run, the login failure and --check were checked for the sentinel.
2. The log level: discord.py logs the voice websocket frames at DEBUG, and the SESSION_DESCRIPTION frame carries
   the voice secret_key (discord/gateway.py: 'Voice websocket frame received: %s'). The spike pins the root logger
   to INFO with a comment saying never DEBUG; nothing enforced the comment."""
import logging
import os

from astra_voice.tests.test_spike import SENTINEL_TOKEN, run, world  # noqa: F401  (world is a fixture)
import astra_voice.spike.dave_receive_spike as spike


def _everything_the_run_left_behind(world, capsys):
    seen = capsys.readouterr().out
    for dp, _dn, fn in os.walk(world.out):
        for f in fn:
            with open(os.path.join(dp, f), "rb") as fh:
                seen += "\n" + fh.read().decode("latin-1")
    return seen


def test_the_token_is_not_written_when_the_run_dies_of_an_unexpected_error(world, capsys):  # noqa: F811
    async def boom(**_kw):
        raise RuntimeError("voice handshake exploded")
    world.chan.connect = boom
    code = run(world, "--seconds", "30")
    seen = _everything_the_run_left_behind(world, capsys)
    assert code == 5 and "the spike failed: RuntimeError" in seen          # the path really ran
    assert SENTINEL_TOKEN not in seen and "SENTINEL" not in seen
    assert world.vc.disconnected is False and world.closed                  # (never joined) but the client is closed


def test_the_root_logger_is_pinned_to_info_never_debug(tmp_path):
    root = logging.getLogger()
    old = root.level
    handler = None
    try:
        root.setLevel(logging.DEBUG)                                        # as a careless caller would leave it
        _log, handler = spike._log_setup(str(tmp_path))
        assert root.level == logging.INFO
        assert logging.getLogger("discord.gateway").getEffectiveLevel() >= logging.INFO
    finally:
        if handler is not None:
            root.removeHandler(handler)
            handler.close()
        root.setLevel(old)
