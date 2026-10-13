import os
import socket

import pytest


def test_loopback_is_allowed():
    a, b = socket.socketpair()
    a.close()
    b.close()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    t = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    t.sendto(b"x", s.getsockname())
    s.close()
    t.close()


def test_a_remote_connect_is_refused(refusals):
    with pytest.raises(OSError, match="network refused"):
        socket.create_connection(("203.0.113.9", 443), timeout=1)
    assert refusals
    refusals.clear()


def test_a_name_lookup_is_refused(refusals):
    with pytest.raises(OSError, match="network refused"):
        socket.getaddrinfo("discord.com", 443)
    assert refusals
    refusals.clear()


@pytest.mark.parametrize("port", [5000, 1234])
def test_her_services_are_refused_even_on_loopback(port, refusals):
    s = socket.socket()
    with pytest.raises(OSError, match="network refused"):
        s.connect(("127.0.0.1", port))
    s.close()
    assert refusals
    refusals.clear()


def test_a_swallowed_refusal_still_fails_the_test(tmp_path):
    """A library that catches the OSError must not hide the attempt: the fixture's teardown fails the test.
    Run in a child pytest (the failure is the point), with this folder's conftest copied next to the test."""
    import shutil
    import subprocess
    import sys
    shutil.copy(os.path.join(os.path.dirname(os.path.abspath(__file__)), "conftest.py"), str(tmp_path / "conftest.py"))
    (tmp_path / "test_swallow.py").write_text("\n".join([
        "import socket",
        "def test_swallows():",
        "    try:",
        "        socket.create_connection(('203.0.113.9', 443), timeout=1)",
        "    except OSError:",
        "        pass   # the library 'handled' it",
        "def test_clean():",
        "    pass",
        ""]))
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(tmp_path / "test_swallow.py")],
                       capture_output=True, text=True, cwd=str(tmp_path), timeout=120)
    out = r.stdout + r.stderr
    assert r.returncode == 1 and "network attempted during the test" in out and "203.0.113.9" in out
    # a failure in a fixture's TEARDOWN is reported as an error of the test that made the attempt (the run is red)
    assert "1 error" in out and "2 passed" in out and "ERROR test_swallow.py::test_swallows" in out
