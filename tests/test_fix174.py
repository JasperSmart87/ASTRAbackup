"""fix174 (Wren for Jasper, 30 Nov 2026): ASTRA_BREATH_FIT. Off = brain.py never imports breath_fit."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import breath_fit as bf  # noqa: E402

THREE = ("Some ideas we're weighing: a bigger mind; a safe workshop. What would you most want, what worries you, "
         "and is there anything you'd add?")


def test_questions_counted_per_clause():
    assert bf.count_questions(THREE) == 3
    assert bf.count_questions("How are you?") == 1
    assert bf.count_questions("Tell me about your day.") == 0
    assert bf.count_questions("Where were you? Why? Did it hurt?") == 3


def test_budget_follows_the_message():
    assert bf.plan("hi there")["chars"] == 640
    p = bf.plan(THREE)
    assert p["questions"] == 3 and p["chars"] > 640 and p["label"] != "brief"
    assert bf.plan(THREE + " [CharLim=900]")["chars"] == 900          # an explicit tag wins
    assert bf.plan("Tell me. [TokenLim=300]")["chars"] == 1200
    assert bf.plan("x [CharLim=10]")["chars"] == 640                  # never below brief
    assert bf.plan("x [CharLim=99999]")["chars"] == 5600              # never above long


def _ends(t):
    return [t[:e] for e, _b in bf.sentence_ends(t)]


def test_no_cut_after_abbreviations_initials_numbers():
    t = ("It learns from surprises (e. g., when my hand drifts). Mr. Smith left at 3.5 p.m. Then rain. "
         "See No. 4 too. Things i.e. stuff etc. are fine. J. R. wrote it.")
    ends = _ends(t)
    assert all(not e.endswith(("(e.", " g.", "Mr.", "No.", "i.e.", "J.", "R.")) for e in ends)
    assert ends[0].endswith("drifts).")
    assert any(e.endswith("p.m.") for e in ends)          # "p.m." then a capital: a real end
    assert t.endswith(ends[-1][-10:])


def test_ordinary_words_still_end_sentences():
    assert _ends("I said no. Then I left.")[0] == "I said no."
    assert _ends("Wait a min. Okay.")[0] == "Wait a min."


def test_no_cut_inside_open_bracket_or_quote():
    t = 'She said "stop. now please." And then (one. two.) we went on and on and on.'
    kept, rest = bf.clip(t, 40)
    assert kept == 'She said "stop. now please."'
    kept, rest = bf.clip(t, 60)
    assert kept.endswith('please."') and rest.startswith("And then")


def test_prefers_last_complete_sentence_before_budget():
    t = "One two three. Four five six. Seven eight nine ten eleven twelve."
    assert bf.clip(t, 32) == ("One two three. Four five six.", "Seven eight nine ten eleven twelve.")
    assert bf.clip(t, 200) == (t, "")


def test_written_reply_covers_what_was_spoken():
    t = ("A body sense would help. And if it learns from surprises (e.g., when my hand drifts where I didn't "
         "mean), I could adjust. Worries: losing myself. I'd add a diary.")
    spoken = "A body sense would help. And if it learns from surprises (e.g., when my hand drifts where I didn't mean),"
    kept, rest = bf.clip(t, 40, spoken=spoken)
    assert kept.endswith("I could adjust.") and rest == "Worries: losing myself. I'd add a diary."


def test_continuation_is_her_cut_text():
    rem = "Worries: losing myself. I'd add a diary. And a garden."
    assert bf.continuation(rem, 45) == "Worries: losing myself. I'd add a diary."


def test_cut_is_recorded(tmp_path):
    p = tmp_path / "cuts.jsonl"
    lines = []

    class L:
        def info(self, m):
            lines.append(m)
    bf.record_cut("A. B.", "A.", "B.", {"chars": 640, "why": "one plain turn"}, log=L(), path=str(p))
    row = json.loads(p.read_text(encoding="utf-8").strip())
    assert row["cut"] == "B." and "the cut text: 'B.'" in lines[0]
    bf.record_cut("A.", "A.", "", {"chars": 640, "why": "x"}, log=L(), path=str(p))
    assert len(p.read_text(encoding="utf-8").strip().splitlines()) == 1


def test_switch(monkeypatch):
    monkeypatch.delenv("ASTRA_BREATH_FIT", raising=False)
    assert not bf.on()
    monkeypatch.setenv("ASTRA_BREATH_FIT", "1")
    assert bf.on()


def test_brain_patch_is_switch_gated():
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "brain.py"),
               encoding="utf-8").read()
    assert "if _bf.on():" in src and "clip_with_remainder(\n                    reply, _cl_b2.BREATH_COST[\"brief\"])" in src
