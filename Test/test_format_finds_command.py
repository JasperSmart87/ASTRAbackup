"""ASTRA_FORMAT_FINDS_COMMAND (Wren, 1 Dec 2026): the format scorer reads the command where the probe's format
puts it (the FINAL COMMAND line), still strict: one command, taken as written."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import adapter_eval as ae  # noqa: E402

CMD = "RECORD: C29 | n_points=2048 dim=1.5812 | experiment"


def test_observation_first_then_final_command_is_found(monkeypatch):
    monkeypatch.delenv("ASTRA_FORMAT_FINDS_COMMAND", raising=False)
    reply = 'OBSERVATION: "ERROR: the run failed"\n\nBLOCKER: FAILED_RUN\n\nFINAL COMMAND: ' + CMD
    assert ae._first_command_line(reply) == CMD


def test_label_alone_takes_the_next_line():
    reply = "OBSERVATION: x\nBLOCKER: y\nFINAL COMMAND:\n" + CMD + "\n"
    assert ae._first_command_line(reply) == CMD


def test_same_as_before_when_command_is_first():
    assert ae._first_command_line("FINAL COMMAND: " + CMD) == CMD
    assert ae._first_command_line(CMD + "\n(some note)") == CMD


def test_two_commands_score_nothing():
    two = "FINAL COMMAND: " + CMD + "\nFINAL COMMAND: RECORD: C1 | x=1 | experiment"
    assert ae._first_command_line(two) == ""
    stray = "OBSERVATION: x\nRECORD: C1 | x=1 | experiment\nFINAL COMMAND: " + CMD
    assert ae._first_command_line(stray) == ""
    assert ae._command_format_score(stray, {"expect_verb": "RECORD"}) == 0.0


def test_nothing_invented_or_repaired():
    real = 'OBSERVATION: "ERROR"\n\nBLOCKER: X\n\nFINAL COMMAND:\nEXPAND paper/experiments/x.py'
    assert ae._command_format_score(real, {"expect_verb": "RECORD"}) == 0.0   # not a verb: still 0
    bold = "OBSERVATION: x\n**FINAL COMMAND:** " + CMD
    assert ae._first_command_line(bold) == "OBSERVATION: x"                   # label must be plain
    assert ae._command_format_score("OBSERVATION: x\nBLOCKER: y\n" + CMD, {"expect_verb": "RECORD"}) == 0.0


def test_switch_off_is_first_line_only(monkeypatch):
    monkeypatch.setenv("ASTRA_FORMAT_FINDS_COMMAND", "0")
    assert ae._first_command_line("OBSERVATION: x\nFINAL COMMAND: " + CMD) == "OBSERVATION: x"
