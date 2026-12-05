r"""Test/test_channels_arg_check.py -- channels('body') (a stream name) under ASTRA_EXP_TRUE_FACTS.
run from the staging files folder: python -m pytest Test/test_channels_arg_check.py -q"""
import os, sys
import pytest
import importlib.util
_p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "astra_tools", "body.py")   # the body.py beside this Test folder, not whichever sys.path finds first
_s = importlib.util.spec_from_file_location("body_under_test", _p)
body = importlib.util.module_from_spec(_s)
_s.loader.exec_module(body)
MSG = "channels() takes no stream name; it reads the rows from the module. For a stream use data.rows('body'), then body.channels(src=rows)."
ROWS = [{"a": 1.0, "b": "x"}, {"a": 2.0, "b": "y"}]


def test_switch_on_string_src_gives_the_clear_message(monkeypatch):
    monkeypatch.setenv("ASTRA_EXP_TRUE_FACTS", "1")
    with pytest.raises(TypeError) as e:
        body.channels("body")
    assert str(e.value) == MSG


def test_switch_off_string_src_is_the_raw_behaviour(monkeypatch):
    monkeypatch.delenv("ASTRA_EXP_TRUE_FACTS", raising=False)
    with pytest.raises(AttributeError):
        body.channels("body")


def test_list_src_unchanged_either_way(monkeypatch):
    monkeypatch.delenv("ASTRA_EXP_TRUE_FACTS", raising=False)
    off = body.channels(ROWS)
    monkeypatch.setenv("ASTRA_EXP_TRUE_FACTS", "1")
    assert body.channels(ROWS) == off == {"numeric": ["a"], "categorical": ["b"]}
    assert body.channels([]) == {"numeric": [], "categorical": []}
    assert body.channels(iter(ROWS)) == off


def test_empty_string_and_none_not_treated_as_a_stream_name(monkeypatch):
    monkeypatch.setenv("ASTRA_EXP_TRUE_FACTS", "1")
    assert body.channels("") == {"numeric": [], "categorical": []}   # same as before: nothing to iterate


def test_other_guards_untouched(monkeypatch):
    monkeypatch.setenv("ASTRA_EXP_TRUE_FACTS", "1")
    with pytest.raises(TypeError) as e:
        body.series({"a": 1})
    assert "channel NAME" in str(e.value)