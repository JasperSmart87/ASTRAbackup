"""ASTRA_SILENT_CATCHES (2026-10-13): four silent catches now log [SILENT] with a traceback;
control flow unchanged."""
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE if (HERE / "dream.py").exists() else HERE.parent
sys.path.insert(0, str(ROOT))

import silent_log
import web_answer as w


class _LLM:
    def query(self, *a, **k):
        return '{"excerpts": []}'


def test_empty_report_failure_is_logged_and_flow_kept(monkeypatch):
    calls = []
    monkeypatch.setattr(silent_log, "note", lambda *a, **k: calls.append((a, k)))
    monkeypatch.setattr(w, "_empty_report", lambda *a, **k: 1 / 0)
    out = w.answer(_LLM(), "slime mould", [{"final_url": "https://x", "text": "abc"}])
    assert out == "I read web pages, but could not extract a supported answer to that question."
    assert any(a[0] == "web_answer.answer.empty_report" and k.get("tb") for a, k in calls)


def test_switch_off_logs_nothing(monkeypatch):
    calls = []
    monkeypatch.setenv("ASTRA_SILENT_CATCHES", "0")
    monkeypatch.setattr(silent_log, "note", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(w, "_empty_report", lambda *a, **k: 1 / 0)
    w.answer(_LLM(), "slime mould", [{"final_url": "https://x", "text": "abc"}])
    assert not calls


def test_sites_wired():
    d = (ROOT / "dream.py").read_text(encoding="utf-8")
    a = (ROOT / "daily_agenda.py").read_text(encoding="utf-8")
    s = (ROOT / "web_answer.py").read_text(encoding="utf-8")
    assert 'dream._advance_project.run8_gates' in d and 'tb=True' in d
    assert "daily_agenda.solo_facts" in a
    assert "web_answer.answer.picker_log" in s and "web_answer.answer.empty_report" in s
