# -*- coding: utf-8 -*-
"""Small fixes from the three reviews of 2026-10-05 that have no better home.

  - one spelling of the Piper-voice and STT-model settings in every entry point (`--check` said yes about
    one file while the player used another)
  - a call id with a trailing newline is not a call id
  - the repo's own rule that no text file carries a control byte or a non-ASCII character
"""
import os

import pytest

from astra_voice import stt, tts_source
from astra_voice.calllog import CALL_ID_RE

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _voice_files(folder):
    onnx = folder / "v.onnx"
    onnx.write_bytes(b"x")
    (folder / "v.onnx.json").write_bytes(b"{}")
    return str(onnx)


def test_the_player_reads_the_same_voice_variable_as_the_check(tmp_path, monkeypatch):
    mine = _voice_files(tmp_path)
    monkeypatch.delenv("ASTRA_VOICE_PIPER_MODEL", raising=False)
    monkeypatch.setenv("ASTRA_VOICE_PIPER_VOICE", mine)
    assert tts_source.find_piper_voice() == mine


def test_the_older_voice_spelling_still_works_and_the_new_one_wins(tmp_path, monkeypatch):
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir()
    b.mkdir()
    old, new = _voice_files(a), _voice_files(b)
    monkeypatch.delenv("ASTRA_VOICE_PIPER_VOICE", raising=False)
    monkeypatch.setenv("ASTRA_VOICE_PIPER_MODEL", old)
    assert tts_source.find_piper_voice() == old
    monkeypatch.setenv("ASTRA_VOICE_PIPER_VOICE", new)
    assert tts_source.find_piper_voice() == new


def test_an_explicit_voice_path_still_beats_the_environment(tmp_path, monkeypatch):
    mine = _voice_files(tmp_path)
    monkeypatch.setenv("ASTRA_VOICE_PIPER_VOICE", mine)
    with pytest.raises(FileNotFoundError):
        tts_source.find_piper_voice(str(tmp_path / "other.onnx"))


def test_the_transcriber_reads_the_same_model_variable_as_the_check(tmp_path, monkeypatch):
    (tmp_path / "model.bin").write_bytes(b"x")
    monkeypatch.setenv("ASTRA_VOICE_STT_MODEL", str(tmp_path))
    assert stt.resolve_whisper_model() == str(tmp_path)
    assert stt.resolve_whisper_model("base") == str(tmp_path)             # the default name defers to the variable
    assert stt.resolve_whisper_model(str(tmp_path)) == str(tmp_path)


def test_a_model_the_caller_names_is_never_replaced_by_the_variable(tmp_path, monkeypatch):
    other = tmp_path / "other"
    other.mkdir()
    (other / "model.bin").write_bytes(b"x")
    mine = tmp_path / "mine"
    mine.mkdir()
    monkeypatch.setenv("ASTRA_VOICE_STT_MODEL", str(mine))
    assert stt.resolve_whisper_model(str(other)) == str(other)


@pytest.mark.parametrize("cid, ok", [("c-abcd", True), ("c-2026-10-14-2012", True), ("c-abcd\n", False),
                                      ("c-abcd ", False), ("c-ab", False), ("x-abcd", False), ("c-../etc", False)])
def test_call_ids_are_exact(cid, ok):
    assert bool(CALL_ID_RE.match(cid)) is ok


def test_every_text_file_of_the_package_is_ascii_lf_without_control_bytes():
    bad = []
    for root, dirs, files in os.walk(PKG):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in files:
            if not name.endswith((".py", ".txt", ".md")) and name not in ("LICENSE", "NOTICE"):
                continue
            data = open(os.path.join(root, name), "rb").read()
            problems = []
            if any(b > 127 for b in data):
                problems.append("non-ASCII")
            # (CR is not checked here: a checkout with core.autocrlf=true adds them and Python does not care;
            # the finalizer's own byte audit checks LF on the files as shipped)
            if any(b < 32 and b not in (9, 10, 13) for b in data):
                problems.append("control byte")
            if data and not data.endswith(b"\n"):
                problems.append("no final newline")
            if problems:
                bad.append((os.path.relpath(os.path.join(root, name), PKG), problems))
    assert bad == [], bad
