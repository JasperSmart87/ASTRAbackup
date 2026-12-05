"""Round 4 (Wren for Jasper, 29 Nov 2026): EXPERIMENT mechanical slips repaired, and the menu placeholder echoed as a beat
move. Each switch off (today's behaviour) and on."""
import os, sys
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT in sys.path:
    sys.path.remove(ROOT)
sys.path.insert(0, ROOT)
for _m in ('command_model', 'dream_exec', 'mind_beat', 'exp_auto_repair'):
    _mod = sys.modules.get(_m)
    if _mod is not None and os.path.dirname(os.path.abspath(getattr(_mod, '__file__', '') or '')) != ROOT:
        del sys.modules[_m]

import command_model  # noqa: E402
import dream_exec  # noqa: E402
import exp_auto_repair  # noqa: E402
import mind_beat  # noqa: E402


def sw(monkeypatch, name, value):
    if value is None:
        monkeypatch.delenv(name, raising=False)
    else:
        monkeypatch.setenv(name, value)


def pre(cmd):
    return command_model.preflight_command(cmd, workspace=ROOT, history=())


SEMI = "EXPERIMENT: sq | import numpy as np; xs = [1, 2, 3]; ys = []; for x in xs: ys.append(x * x); print(ys)"


# ------------------------------------------------------------------ 1. `; for`
def test_semi_for_refused_when_off(monkeypatch):
    sw(monkeypatch, 'ASTRA_EXP_AUTO_REPAIR', None)
    r = pre(SEMI)
    assert not r.ok and 'after `;`' in r.reason


def test_semi_for_repaired_when_on(monkeypatch):
    sw(monkeypatch, 'ASTRA_EXP_AUTO_REPAIR', '1')
    r = pre(SEMI)
    assert r.ok and r.replacement
    assert r.replacement.startswith('EXPERIMENT: sq | # auto-repaired before running:')
    body = r.replacement.split('|', 1)[1].strip()
    compile(body, 'x', 'exec')
    assert '\nfor x in xs:' in body
    assert not dream_exec.collect_experiment_static_issues(body)
    ns = {}
    exec(compile(body, 'x', 'exec'), ns)
    assert ns['ys'] == [1, 4, 9]


def test_on_value_must_be_exactly_one(monkeypatch):
    sw(monkeypatch, 'ASTRA_EXP_AUTO_REPAIR', 'true')
    assert not pre(SEMI).ok


# ------------------------------------------------------------------ 2. missing imports
def test_missing_math_refused_off_repaired_on(monkeypatch):
    cmd = "EXPERIMENT: m | print(math.sqrt(2))"
    sw(monkeypatch, 'ASTRA_EXP_AUTO_REPAIR', None)
    r = pre(cmd)
    assert not r.ok and "'math' is undefined" in r.reason
    sw(monkeypatch, 'ASTRA_EXP_AUTO_REPAIR', '1')
    r = pre(cmd)
    assert r.ok and 'import math\n' in r.replacement


def test_missing_astra_tools_module_when_every_attribute_exists(monkeypatch):
    sw(monkeypatch, 'ASTRA_EXP_AUTO_REPAIR', '1')
    r = pre("EXPERIMENT: b | hit, rest = body.when('posture', 'standing', 'muscle'); print(len(hit))")
    assert r.ok and 'from astra_tools import body\n' in r.replacement


def test_astra_tools_module_not_added_when_attribute_unknown(monkeypatch):
    sw(monkeypatch, 'ASTRA_EXP_AUTO_REPAIR', '1')
    r = pre("EXPERIMENT: b | print(body.no_such_function_at_all(1))")
    assert not r.ok and "'body' is undefined" in r.reason


def test_plain_variable_named_like_a_module_is_not_imported(monkeypatch):
    sw(monkeypatch, 'ASTRA_EXP_AUTO_REPAIR', '1')
    r = pre("EXPERIMENT: v | print(data)")      # no data.attr use: no import is guessed
    assert not r.ok and "'data' is undefined" in r.reason


def test_unknown_name_and_syntax_errors_still_refused(monkeypatch):
    sw(monkeypatch, 'ASTRA_EXP_AUTO_REPAIR', '1')
    assert not pre("EXPERIMENT: u | print(foo_bar_baz)").ok
    r = pre("EXPERIMENT: s | x = (1, 2\nprint(x)")
    assert not r.ok and 'syntax error' in r.reason


def test_not_installed_package_is_said_plainly(monkeypatch):
    real = exp_auto_repair._installed
    monkeypatch.setattr(exp_auto_repair, '_installed', lambda m: False if m == 'pandas' else real(m))
    cmd = "EXPERIMENT: p | df = pd.DataFrame({'a': [1]}); print(df)"
    sw(monkeypatch, 'ASTRA_EXP_AUTO_REPAIR', None)
    assert "is not installed" not in pre(cmd).reason
    sw(monkeypatch, 'ASTRA_EXP_AUTO_REPAIR', '1')
    r = pre(cmd)
    assert not r.ok and 'pandas is not installed here' in r.reason


def test_installed_alias_is_imported(monkeypatch):
    if not exp_auto_repair._installed('numpy'):
        pytest.skip('numpy missing')
    sw(monkeypatch, 'ASTRA_EXP_AUTO_REPAIR', '1')
    r = pre("EXPERIMENT: n | print(np.arange(3).sum())")
    assert r.ok and 'import numpy as np\n' in r.replacement

def test_valid_body_is_untouched(monkeypatch):
    sw(monkeypatch, 'ASTRA_EXP_AUTO_REPAIR', '1')
    r = pre("EXPERIMENT: ok | import math\nprint(math.pi)")
    assert r.ok and not r.replacement


def test_repair_never_runs_off():
    os.environ.pop('ASTRA_EXP_AUTO_REPAIR', None)
    b, notes = exp_auto_repair.repair("print(math.pi)", dream_exec.collect_experiment_static_issues)
    assert b == "print(math.pi)" and notes == []


# ------------------------------------------------------------------ 3. beat placeholder echo
class Deps(dict):
    pass


def _beat(monkeypatch):
    b = mind_beat.Beat.__new__(mind_beat.Beat)
    return b


def test_look_placeholder_goes_to_the_pad_when_off(monkeypatch):
    sw(monkeypatch, 'ASTRA_BEAT_PLACEHOLDER_CHOICE', None)
    sent = []
    b = _beat(monkeypatch)
    out = b.dispatch('look', '<thing> | closely', {'pad': lambda t: sent.append(t) or {'text': 'parse failed'}}, 1000.0)
    assert sent == ['look <thing> | closely'] and out == 'parse failed'


def test_look_placeholder_names_the_choices_when_on(monkeypatch):
    sw(monkeypatch, 'ASTRA_BEAT_PLACEHOLDER_CHOICE', '1')
    sent = []
    b = _beat(monkeypatch)
    out = b.dispatch('look', '<thing> | closely', {'pad': lambda t: sent.append(t) or {'text': 'x'}}, 1000.0)
    assert sent == []
    assert out.startswith('not sent:') and 'closely' in out and 'thing' in out and len(out) <= 300


def test_touch_placeholder_when_on(monkeypatch):
    sw(monkeypatch, 'ASTRA_BEAT_PLACEHOLDER_CHOICE', '1')
    sent = []
    out = _beat(monkeypatch).dispatch('touch', '<thing or own body part>', {'pad': lambda t: sent.append(t) or {}}, 1.0)
    assert sent == [] and 'Name one thing' in out


@pytest.mark.parametrize('how', ['closely', 'left 20 degrees', 'thing_x', '0.3 -0.2'])
def test_real_looks_still_sent_when_on(monkeypatch, how):
    sw(monkeypatch, 'ASTRA_BEAT_PLACEHOLDER_CHOICE', '1')
    sw(monkeypatch, 'ASTRA_LOOK_CLOSE_REPLY', None)
    sent = []
    b = _beat(monkeypatch)
    b.dispatch('look', how, {'pad': lambda t: sent.append(t) or {'text': 'done'}}, 1000.0)
    assert len(sent) == 1


def test_pad_tool_is_left_to_pad_slots(monkeypatch):
    sw(monkeypatch, 'ASTRA_BEAT_PLACEHOLDER_CHOICE', '1')
    sent = []
    _beat(monkeypatch).dispatch('pad', 'ls <sideways -1..1> <forward -1..1>', {'pad': lambda t: sent.append(t) or {'text': 'x'}}, 1.0)
    assert len(sent) == 1