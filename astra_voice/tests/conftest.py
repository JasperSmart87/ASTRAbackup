# -*- coding: utf-8 -*-
"""astra_voice/tests/conftest.py -- no test may leave this machine, or touch HER services; a hung test dies loudly.

WHY (network): the suite imports discord.py, aiohttp and faster-whisper; one stray client.login(), one HTTP helper or
one model download in a test would be a request to Discord's gateway, to her dashboard (127.0.0.1:5000) or to LM
Studio (127.0.0.1:1234) from a test run, with whatever token is in the shell.  An audit hook sees every socket call,
including the ones libraries make through the C API of `socket`, and raising from it stops the call.

Allowed: AF_UNIX, loopback to ephemeral ports (asyncio's self-pipe socketpair, the UDP loopback of the pacing and
reader tests).  Refused with a clear error: any other address, any name lookup that is not loopback, and loopback
ports 5000 (her dashboard) and 1234 (LM Studio).  Opt out for one test with the `network` marker (none uses it).

WHY (hang watchdog): the hygiene review removed the spike's hard timeout on a copy and test_spike then ran forever
(no per-test timeout, and pytest-timeout is not installed in the voice venv).  faulthandler can do the same job
without a plugin: after HANG_S seconds one test is a crash (the process exits with code 1) and every thread's
stack is written to astra_voice_test_hang.txt in the temp folder, not an endless run.  The slowest honest test takes about
80 s; ASTRA_VOICE_TEST_HANG_S overrides the limit (default 900).

WHY (quiet_machine): three tests measure TIME (20 ms player jitter, end-of-speech to row).  On a busy machine the
number is the load, not the code (hygiene review: p99 25 ms and 171 ms and p95 2.29 s at about 100% CPU; p99
1.97 ms and 0.48 ms at 25-30%).  They skip, with the reason, above 50% CPU, and never pass silently.
ASTRA_VOICE_RT=1 forces them to run.
"""
import faulthandler
import os
import sys
import tempfile

import pytest

_LOOPBACK = {"127.0.0.1", "::1", "localhost", "", None, "0.0.0.0"}
_HERS = {5000, 1234}
_state = {"active": False, "refused": []}
HANG_S = float(os.environ.get("ASTRA_VOICE_TEST_HANG_S", "900"))


def _hook(event, args):
    if not _state["active"]:
        return
    if event in ("socket.connect", "socket.sendto"):
        addr = args[1]
        host = addr[0] if isinstance(addr, tuple) and addr else addr
        port = addr[1] if isinstance(addr, tuple) and len(addr) > 1 else None
        if isinstance(addr, (str, bytes)) and not isinstance(addr, tuple):
            return                                            # AF_UNIX path
    elif event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"):
        host, port = args[0], None
        if isinstance(host, bytes):
            host = host.decode("ascii", "replace")
        if host in ("localhost", "127.0.0.1", "::1", "", None):
            return
    else:
        return
    if host not in _LOOPBACK or (port in _HERS):
        _state["refused"].append("%s %s:%s" % (event, host, port))
        raise OSError("astra_voice test suite: network refused (%s %s:%s)" % (event, host, port))


sys.addaudithook(_hook)                                       # audit hooks cannot be removed: the flag turns it on and off


def pytest_configure(config):
    config.addinivalue_line("markers", "network: this test may open a socket to a non-loopback address (none should)")


@pytest.fixture
def refusals():
    """The refusals so far in this test; the trap's own self-check clears them after asserting on them."""
    return _state["refused"]


@pytest.fixture(autouse=True)
def _no_network(request):
    _state["active"] = request.node.get_closest_marker("network") is None
    yield
    _state["active"] = False
    # a library that swallowed the OSError would hide the attempt: fail the test that made it
    if _state["refused"]:
        bad, _state["refused"] = list(_state["refused"]), []
        pytest.fail("network attempted during the test: " + "; ".join(bad[:3]))


_hang_file = None


def hang_report_path():
    return os.path.join(tempfile.gettempdir(), "astra_voice_test_hang.txt")


@pytest.fixture(autouse=True)
def _hang_watchdog():
    # The report goes to a FILE: pytest redirects fd 2 and sys.stderr into its capture buffer, and a process that
    # exits from the watchdog never flushes that buffer, so a dump to stderr would be lost.
    global _hang_file
    try:
        if _hang_file is None:
            _hang_file = open(hang_report_path(), "w")
        faulthandler.dump_traceback_later(HANG_S, exit=True, file=_hang_file)
    except Exception:  # noqa: BLE001 - a stream faulthandler cannot use: run without the watchdog
        yield
        return
    yield
    try:
        faulthandler.cancel_dump_traceback_later()
    except Exception:  # noqa: BLE001
        pass


@pytest.fixture
def quiet_machine():
    """Skip (never silently pass) a timing test while the machine is busy; ASTRA_VOICE_RT=1 forces it."""
    if os.environ.get("ASTRA_VOICE_RT") == "1":
        return
    import psutil
    busy = psutil.cpu_percent(interval=1.0)
    if busy > 50.0:
        pytest.skip("CPU is %.0f%% busy: a timing test would measure the load; rerun on a quiet machine "
                    "(or ASTRA_VOICE_RT=1 to force)" % busy)


@pytest.fixture(autouse=True)
def _no_voice_hold(monkeypatch):
    """ASTRA_VOICE_FIRST (3 Dec 2026): the bridge's hold to her dashboard is a network call; in tests it is recorded
    on the runtime module (runtime._test_holds), never sent."""
    try:
        import astra_voice.runtime as _rt
    except Exception:  # noqa: BLE001 -- a test that cannot import the runtime does not use it
        yield
        return
    sent = []
    monkeypatch.setattr(_rt, "request_hold", lambda url, secret, body: sent.append(dict(body)) or {"accepted": True},
                        raising=False)
    monkeypatch.setattr(_rt, "_test_holds", sent, raising=False)
    yield
