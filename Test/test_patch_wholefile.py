"""
test_patch_wholefile.py -- one-pipe PATCH -> whole-file rewrite (Jasper 2026-07-21).

Her native register: `PATCH: file | <full body>`. Treat that one-pipe form as a
whole-file rewrite (ALL) when the body is real code; a stub/placeholder body must
still fall through to the teaching abort.
"""
from command_model import preflight_command


def _pf(s):
    return preflight_command(s, workspace="astra_workspace")


def test_one_pipe_real_code_becomes_all_rewrite():
    r = _pf("PATCH: astra_tools/narrative_parser.py | def parse_narrative(n):\n    return {}")
    assert r.ok
    assert "| ALL |" in r.replacement
    assert "def parse_narrative" in r.replacement


def test_one_pipe_semicolon_body_becomes_all():
    r = _pf("PATCH: exp_x.py | import numpy as np; print(numpy.pi)")
    assert r.ok and "| ALL |" in r.replacement


def test_one_pipe_stub_body_not_converted():
    # a TODO/comment-only body must NOT become a whole-file rewrite
    r = _pf("PATCH: astra_tools/x.py | # TODO: define functions later")
    assert not (r.ok and "| ALL |" in (r.replacement or ""))


def test_one_pipe_placeholder_body_not_converted():
    r = _pf("PATCH: exp_x.py | <your fixed code here>")
    assert not (r.ok and "| ALL |" in (r.replacement or ""))


def test_surgical_two_pipe_patch_untouched():
    # a genuine surgical old|new PATCH is not reshaped into ALL
    r = _pf("PATCH: exp_x.py | old_line = 1 | old_line = 2")
    assert not (r.replacement and "| ALL |" in r.replacement and "old_line = 1" not in r.replacement.split("ALL")[0])


def test_one_pipe_resolves_subdir_path_before_all_rewrite():
    # regression (2026-07-21 14:34): a bare basename that lives in a subdir must
    # be resolved to its real path in the ALL rewrite, not left bare (which then
    # fails "does not exist" against the workspace root).
    import os, tempfile
    ws = tempfile.mkdtemp()
    os.makedirs(os.path.join(ws, "paper", "experiments"))
    with open(os.path.join(ws, "paper", "experiments", "exp_reg.py"), "w") as fh:
        fh.write("print(1)\n")
    r = preflight_command(
        "PATCH: exp_reg.py | import numpy as np\nprint(numpy.pi)", workspace=ws)
    assert r.ok and "| ALL |" in r.replacement
    assert "paper/experiments/exp_reg.py" in r.replacement, r.replacement


def test_killswitch_disables_conversion():
    import os
    os.environ["ASTRA_PATCH_WHOLEFILE"] = "0"
    try:
        r = _pf("PATCH: exp_x.py | import numpy as np; print(1)")
        assert not (r.ok and "| ALL |" in (r.replacement or ""))
    finally:
        os.environ.pop("ASTRA_PATCH_WHOLEFILE", None)


if __name__ == "__main__":
    import pytest, sys
    sys.exit(pytest.main([__file__, "-q"]))
