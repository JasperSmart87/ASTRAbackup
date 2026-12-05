"""ASTRA_THOUGHT_TOOL (Wren, 17 Nov 2026): chat tool that appends to the current-thought note.

Writes only under a temp ASTRA_CURRENT_THOUGHT_PATH; never the live note.
"""
import json
from pathlib import Path

import pytest

import self_view as sv

TOOL_LINE = (
    "I can update my current-thought note in conversation with "
    "update_current_thought. A successful write is reported only after it has been saved."
)


@pytest.fixture
def thought_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_CURRENT_THOUGHT_PATH", str(tmp_path / "current_thought.json"))
    monkeypatch.setenv("ASTRA_CURRENT_THOUGHT", "1")
    monkeypatch.setenv("ASTRA_THOUGHT_TOOL", "0")
    return tmp_path


def history_rows(tmp_path):
    hp = tmp_path / "current_thought_history.jsonl"
    if not hp.exists():
        return []
    return [json.loads(line) for line in hp.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_switch_off_line_empty(thought_dir, monkeypatch):
    monkeypatch.setenv("ASTRA_THOUGHT_TOOL", "0")
    assert sv.thought_tool_on() is False
    assert sv.thought_tool_line() == ""


def test_switch_off_behaviour_unchanged(thought_dir, monkeypatch):
    monkeypatch.setenv("ASTRA_THOUGHT_TOOL", "0")
    out = sv.update_current_thought("a new line I wanted kept")
    assert "not saved" in out.lower()
    assert sv.read_thought() is None
    assert history_rows(thought_dir) == []
    assert sv.write_thought("solo note", "solo") is True
    d = sv.read_thought()
    assert d and d["text"] == "solo note"
    item = sv.thought_item("test")
    assert item["my_current_thought_note"]["text"] == "solo note"


def test_brain_source_gates_tool_and_prompt_line():
    brain = Path(sv.__file__).resolve().parent / "brain.py"
    src = brain.read_text(encoding="utf-8")
    assert 'if os.environ.get("ASTRA_THOUGHT_TOOL", "0").strip() == "1":' in src
    assert "_sv_th.update_current_thought" in src
    assert 'thought_tool_line()' in src
    assert "{_hand_line}{_marks_line}{_thought_tool_line}" in src


def test_write_persists_and_thought_item_returns_new_text(thought_dir, monkeypatch):
    monkeypatch.setenv("ASTRA_THOUGHT_TOOL", "1")
    assert sv.thought_tool_line() == TOOL_LINE
    out = sv.update_current_thought("The feelings plan lives in this note.")
    assert out.startswith("Saved:")
    assert "The feelings plan lives in this note." in out
    d = sv.read_thought()
    assert "(saved " + d["at_gmt"] + ")" in out
    assert d["text"] == "The feelings plan lives in this note."
    assert d["source"] == "chat tool"
    item = sv.thought_item("test")
    assert "The feelings plan lives in this note." in item["my_current_thought_note"]["text"]
    rows = history_rows(thought_dir)
    assert len(rows) == 1
    assert rows[0]["text"] == "The feelings plan lives in this note."


def test_append_persists_and_history_is_appended(thought_dir, monkeypatch):
    monkeypatch.setenv("ASTRA_THOUGHT_TOOL", "1")
    first = sv.update_current_thought("First kept thought.")
    assert first.startswith("Saved:")
    second = sv.update_current_thought("An added thought about the feelings plan.")
    assert second.startswith("Appended:")
    assert "An added thought about the feelings plan." in second
    d = sv.read_thought()
    assert "(saved " + d["at_gmt"] + ")" in second
    assert "First kept thought." in d["text"]
    assert "An added thought about the feelings plan." in d["text"]
    item = sv.thought_item("test")
    assert "An added thought about the feelings plan." in item["my_current_thought_note"]["text"]
    rows = history_rows(thought_dir)
    assert len(rows) == 2
    assert rows[0]["text"] == "First kept thought."
    assert "First kept thought." in rows[1]["text"]
    assert "An added thought about the feelings plan." in rows[1]["text"]


def test_failed_write_reports_failure(thought_dir, monkeypatch):
    monkeypatch.setenv("ASTRA_THOUGHT_TOOL", "1")
    monkeypatch.setattr(sv, "write_thought", lambda text, source: False)
    out = sv.update_current_thought("this must not be claimed as saved")
    assert out == "The current-thought note was not saved."
    assert sv.read_thought() is None
    assert history_rows(thought_dir) == []


def test_failed_write_when_store_switch_off(thought_dir, monkeypatch):
    monkeypatch.setenv("ASTRA_THOUGHT_TOOL", "1")
    monkeypatch.setenv("ASTRA_CURRENT_THOUGHT", "0")
    out = sv.update_current_thought("would be written if the store were on")
    assert out == "The current-thought note was not saved."
    assert not (thought_dir / "current_thought.json").exists()
    assert history_rows(thought_dir) == []


def test_claimed_write_without_readback_reports_failure(thought_dir, monkeypatch):
    monkeypatch.setenv("ASTRA_THOUGHT_TOOL", "1")
    monkeypatch.setattr(sv, "write_thought", lambda text, source: True)
    out = sv.update_current_thought("claimed but never written")
    assert out == "The current-thought note was not saved."


def test_empty_text_does_not_write(thought_dir, monkeypatch):
    monkeypatch.setenv("ASTRA_THOUGHT_TOOL", "1")
    out = sv.update_current_thought("   ")
    assert "not saved" in out.lower()
    assert sv.read_thought() is None


def test_under_soft_cap_has_no_over_or_cut_note(thought_dir, monkeypatch):
    monkeypatch.setenv("ASTRA_THOUGHT_TOOL", "1")
    out = sv.update_current_thought("A short complete thought.")
    assert out.startswith("Saved:")
    assert "nothing cut" not in out
    assert "cut at" not in out
    assert "over 500" not in out
    d = sv.read_thought()
    assert "(saved " + d["at_gmt"] + ")" in out
    assert d["text"] == "A short complete thought."


def test_soft_cap_over_500_is_not_cut(thought_dir, monkeypatch):
    monkeypatch.setenv("ASTRA_THOUGHT_TOOL", "1")
    words = " ".join("w%d" % i for i in range(600))
    out = sv.update_current_thought(words)
    assert "over 500 words" in out
    assert "nothing cut" in out
    assert "cut at" not in out
    assert out.startswith("Saved ")
    d = sv.read_thought()
    assert "(saved " + d["at_gmt"] + ")" in out
    assert len(d["text"].split()) == 600
    assert "w599" in d["text"]


def test_hard_ceiling_finishes_the_sentence(thought_dir, monkeypatch):
    monkeypatch.setenv("ASTRA_THOUGHT_TOOL", "1")
    prefix = " ".join("w%d" % i for i in range(850))
    sentence = "The end of the thought is here."
    extra = " " + " ".join("over%d" % i for i in range(80))
    text = prefix + " " + sentence + extra
    assert len(text.split()) > sv.THOUGHT_HARD_CEILING_WORDS
    out = sv.update_current_thought(text)
    assert "cut at the %d-word ceiling" % sv.THOUGHT_HARD_CEILING_WORDS in out
    assert "sentence end" in out
    assert "nothing cut" not in out
    d = sv.read_thought()
    assert "(saved " + d["at_gmt"] + ")" in out
    body = d["text"]
    assert body.endswith("The end of the thought is here.")
    assert "over0" not in body
    assert len(body.split()) <= sv.THOUGHT_HARD_CEILING_WORDS
    assert len(body.split()) >= sv.THOUGHT_CEILING_BOUNDARY_MIN
    assert "w849" in body


def test_hard_ceiling_finishes_the_paragraph(thought_dir, monkeypatch):
    monkeypatch.setenv("ASTRA_THOUGHT_TOOL", "1")
    prefix = " ".join("w%d" % i for i in range(850))
    text = prefix + "\n\n" + " ".join("p%d" % i for i in range(80))
    assert len(text.split()) > sv.THOUGHT_HARD_CEILING_WORDS
    out = sv.update_current_thought(text)
    assert "cut at the %d-word ceiling" % sv.THOUGHT_HARD_CEILING_WORDS in out
    assert "paragraph break" in out
    d = sv.read_thought()
    body = d["text"]
    assert body.rstrip().endswith("w849")
    assert "p0" not in body
    assert len(body.split()) == 850
    assert "(saved " + d["at_gmt"] + ")" in out


def test_hard_ceiling_hard_cuts_when_no_boundary(thought_dir, monkeypatch):
    monkeypatch.setenv("ASTRA_THOUGHT_TOOL", "1")
    words = " ".join("w%d" % i for i in range(1100))
    out = sv.update_current_thought(words)
    assert "cut at the %d-word ceiling" % sv.THOUGHT_HARD_CEILING_WORDS in out
    assert "word limit" in out
    assert "nothing cut" not in out
    d = sv.read_thought()
    assert "(saved " + d["at_gmt"] + ")" in out
    assert len(d["text"].split()) == sv.THOUGHT_HARD_CEILING_WORDS
    assert "w899" in d["text"]
    assert "w900" not in d["text"]


def test_switch_off_long_note_still_clips_from_the_start(thought_dir, monkeypatch):
    monkeypatch.setenv("ASTRA_THOUGHT_TOOL", "0")
    old = "HEAD-UNIQUE " + ("aaaa " * 400) + "TAIL-UNIQUE the newest words"
    assert sv.write_thought(old, "solo") is True
    shown = sv.thought_item("test")["my_current_thought_note"]["text"]
    assert shown == sv._clip(old, 1200)
    assert shown.startswith("HEAD-UNIQUE")
    assert shown.endswith("...")
    assert "TAIL-UNIQUE" not in shown
    assert "earlier entries in history" not in shown
    assert "TAIL-UNIQUE" in sv.read_thought()["text"]


def test_switch_on_long_appended_note_shows_the_newest(thought_dir, monkeypatch):
    monkeypatch.setenv("ASTRA_THOUGHT_TOOL", "1")
    old = "HEAD-UNIQUE " + ("aaaa " * 400)
    assert sv.write_thought(old, "solo") is True
    newest = "NEWEST-ENTRY-UNIQUE about the feelings plan."
    out = sv.update_current_thought(newest)
    assert out.startswith("Appended:")
    shown = sv.thought_item("test")["my_current_thought_note"]["text"]
    assert shown.startswith(sv.THOUGHT_CLIP_MARKER)
    assert newest in shown
    assert "HEAD-UNIQUE" not in shown
    full = sv.read_thought()["text"]
    assert "HEAD-UNIQUE" in full and newest in full
