"""arXiv refusal cooldown: after HTTP 403/429 stop asking arXiv, then allow one probe."""
import io
import os
import sys
import urllib.error

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dream_figures  # noqa: E402
import literature  # noqa: E402

ATOM = ('<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Gait of robots</title>'
        '<published>2024-01-02T00:00:00Z</published><id>http://arxiv.org/abs/1</id>'
        '<summary>It improved by 12 percent.</summary></entry></feed>')


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_ARXIV_COOLDOWN_FILE", str(tmp_path / "cool.json"))
    monkeypatch.delenv("ASTRA_ARXIV_COOLDOWN", raising=False)
    monkeypatch.setattr(literature, "_source_gap", lambda *a, **k: None)
    yield


def _http(code, headers=None):
    import email.message
    h = email.message.Message()
    for k, v in (headers or {}).items():
        h[k] = v
    return urllib.error.HTTPError("https://export.arxiv.org/x", code, "refused", h, None)


def _counting(monkeypatch, outcome):
    calls = []

    def fake(req, timeout=0):
        calls.append(1)
        if isinstance(outcome, BaseException):
            raise outcome
        return _Resp(outcome.encode())
    monkeypatch.setattr(literature.urllib.request, "urlopen", fake)
    return calls


def test_403_stops_literature_requests(monkeypatch):
    calls = _counting(monkeypatch, _http(403))
    assert literature._arxiv("robot gait study", 3) is None
    assert literature._arxiv("robot gait study", 3) is None
    assert literature._arxiv("robot gait study", 3) is None
    assert len(calls) == 1
    assert literature.arxiv_blocked_for() > 5 * 3600


def test_403_stops_dream_figures_requests(monkeypatch):
    calls = _counting(monkeypatch, _http(403))
    assert dream_figures._arxiv_fetch("robot gait study") is None
    assert dream_figures._arxiv_fetch("robot gait study") is None
    assert len(calls) == 1


def test_block_is_shared_between_both_paths(monkeypatch):
    calls = _counting(monkeypatch, _http(403))
    literature._arxiv("robot gait study", 3)
    dream_figures._arxiv_fetch("robot gait study")
    assert len(calls) == 1


def test_429_uses_retry_after_with_floor(monkeypatch):
    _counting(monkeypatch, _http(429, {"Retry-After": "30"}))
    literature._arxiv("robot gait study", 3)
    assert 800 < literature.arxiv_blocked_for() <= 900
    _counting(monkeypatch, _http(429, {"Retry-After": "1200"}))
    os.remove(literature._arxiv_cooldown_path())
    literature._arxiv("robot gait study", 3)
    assert 1100 < literature.arxiv_blocked_for() <= 1200


def test_other_failures_do_not_start_cooldown(monkeypatch):
    for exc in (_http(500), urllib.error.URLError("offline"), TimeoutError("slow")):
        calls = _counting(monkeypatch, exc)
        literature._arxiv("robot gait study", 3)
        literature._arxiv("robot gait study", 3)
        assert len(calls) == 2
        assert literature.arxiv_blocked_for() == 0


def test_expired_cooldown_allows_one_probe_and_success_clears(monkeypatch):
    _counting(monkeypatch, _http(403))
    literature._arxiv("robot gait study", 3)
    import json
    import time
    with open(literature._arxiv_cooldown_path(), "w") as fh:
        json.dump({"until": time.time() - 1}, fh)
    calls = _counting(monkeypatch, ATOM)
    out = literature._arxiv("robot gait study", 3)
    assert out and out[0]["title"] == "Gait of robots"
    assert len(calls) == 1
    assert literature.arxiv_blocked_for() == 0
    assert not os.path.exists(literature._arxiv_cooldown_path())


def test_expired_cooldown_probe_refused_again_restarts(monkeypatch):
    import json
    import time
    with open(literature._arxiv_cooldown_path(), "w") as fh:
        json.dump({"until": time.time() - 1}, fh)
    calls = _counting(monkeypatch, _http(403))
    literature._arxiv("robot gait study", 3)
    literature._arxiv("robot gait study", 3)
    assert len(calls) == 1
    assert literature.arxiv_blocked_for() > 5 * 3600


def test_switch_zero_restores_old_behaviour(monkeypatch):
    monkeypatch.setenv("ASTRA_ARXIV_COOLDOWN", "0")
    calls = _counting(monkeypatch, _http(403))
    literature._arxiv("robot gait study", 3)
    literature._arxiv("robot gait study", 3)
    dream_figures._arxiv_fetch("robot gait study")
    assert len(calls) == 3
    assert not os.path.exists(literature._arxiv_cooldown_path())


def test_corrupt_file_means_no_cooldown():
    with open(literature._arxiv_cooldown_path(), "w") as fh:
        fh.write("{not json")
    assert literature.arxiv_blocked_for() == 0
