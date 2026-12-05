"""ASTRA_SIG_HINT_PUBLIC_DEFAULTS: signature hints never show a private module name."""
import os
import sys
import textwrap
from pathlib import Path

import re

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import forge_facts as ff  # noqa: E402

LIVE = Path(__file__).resolve().parents[1] / "astra_tools"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.delenv("ASTRA_SIG_HINT_PUBLIC_DEFAULTS", raising=False)
    ff._ENV_CACHE.clear()
    yield
    ff._ENV_CACHE.clear()


def _tools(tmp_path, source):
    (tmp_path / "sample.py").write_text(textwrap.dedent(source), encoding="utf-8")
    return str(tmp_path)


def test_live_box_count_dimension_shows_7_not_private_name():
    sigs = ff.signatures(str(LIVE), "fractals")
    hit = [s for s in sigs if s.startswith("box_count_dimension(")]
    assert hit, sigs
    assert "k_max=7" in hit[0]
    assert "_K_MAX_DEFAULT" not in hit[0]
    assert not ff._PRIVATE_NAME.search(hit[0].split("(", 1)[1])


def test_private_alias_and_wrapper_resolve_to_literals(tmp_path):
    td = _tools(tmp_path, """
        _N = 5
        _T = (1, 2)
        class _Wrap(int):
            pass
        _W = _Wrap(4)
        def f(a=_N, b=_W, c=_T, d=None, e=True, f=-3):
            pass
    """)
    sig = ff.signatures(td, "sample")[0]
    assert sig == "f(a=5, b=4, c=(1, 2), d=None, e=True, f=-3)"


def test_unresolvable_private_default_is_ellipsis(tmp_path):
    td = _tools(tmp_path, """
        def g(x=_unknown_name):
            pass
    """)
    assert ff.signatures(td, "sample") == ["g(x=...)"]


def test_signature_issue_line_uses_the_same_rendering(tmp_path):
    td = _tools(tmp_path, """
        _K_MAX_DEFAULT = _KMaxDefault(7)
        class _KMaxDefault(int):
            pass
        def box_count_dimension(points, k_min=2, k_max=_K_MAX_DEFAULT):
            pass
    """)
    # _K_MAX_DEFAULT is assigned before the class in this snippet; bind still sees the call.
    # Use the same pattern as fractals: class then alias then def, rewritten:
    (tmp_path / "sample.py").write_text(textwrap.dedent("""
        class _KMaxDefault(int):
            pass
        _K_MAX_DEFAULT = _KMaxDefault(7)
        def box_count_dimension(points, k_min=2, k_max=_K_MAX_DEFAULT):
            pass
    """), encoding="utf-8")
    ff._ENV_CACHE.clear()
    body = "from astra_tools.sample import box_count_dimension\nbox_count_dimension(pts, axis=1)\n"
    issues = ff.kwarg_issues(td, body)
    assert "[SIGNATURE]" in issues
    assert "k_max=7" in issues
    assert "_K_MAX_DEFAULT" not in issues


def test_public_literals_unchanged(tmp_path):
    td = _tools(tmp_path, """
        def h(n=10000, seed=0, name="x"):
            pass
    """)
    assert ff.signatures(td, "sample") == ["h(n=10000, seed=0, name='x')"]


def test_switch_zero_restores_private_name():
    sigs = ff.signatures(str(LIVE), "fractals")
    shown = [s for s in sigs if s.startswith("box_count_dimension(")][0]
    assert "k_max=7" in shown
    import os
    os.environ["ASTRA_SIG_HINT_PUBLIC_DEFAULTS"] = "0"
    ff._ENV_CACHE.clear()
    old = [s for s in ff.signatures(str(LIVE), "fractals") if s.startswith("box_count_dimension(")][0]
    assert "k_max=_K_MAX_DEFAULT" in old


def test_public_signature_text_strips_private_repr():
    raw = "box_count_dimension(points, k_min=2, k_max=_K_MAX_DEFAULT)"
    assert "_K_MAX_DEFAULT" not in ff.public_signature_text(raw)
    assert "k_max=..." in ff.public_signature_text(raw)
    assert ff.public_signature_text("f(x=7)") == "f(x=7)"


def test_no_private_defaults_leak_in_any_live_tool_hint():
    # Parameter names may start with _; a *default value* must not be a private module name.
    leaked = []
    for m in ff.tool_modules(str(LIVE)):
        for s in ff.signatures(str(LIVE), m):
            for default in re.findall(r"=(.*?)(?:,|\))", s):
                if ff._PRIVATE_NAME.search(default):
                    leaked.append(f"astra_tools.{m}.{s}")
    assert leaked == []
