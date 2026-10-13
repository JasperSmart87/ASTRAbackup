"""The small live fixes that followed the verification of the Structure Map (work/structure-map-verification-2026-10-03):
the tests that wrote her live state, body_trust's pronouns, the charter's 'keep' filter and compass's eviction. Every test uses a
temp folder; nothing here reads or writes her state."""
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------------------------------------- tests may not write her state
def test_the_self_improvement_files_and_her_halt_flag_are_isolated_for_the_whole_suite():
    """conftest's _isolate_her_state now reaches tools/: the rate metrics (which feed the Architect's prompt), the capability overlay,
    the anti-Goodhart history and the kill-switch flag. Each module's path constant must not point into her tools/ folder."""
    import anti_goodhart
    import capability_bench
    import kill_switch
    import rate_metrics
    tools = (ROOT / 'tools').resolve()
    for mod, attr in ((rate_metrics, 'LOG_PATH'), (rate_metrics, 'STATE_PATH'), (capability_bench, 'SCORE_JSON'),
                      (anti_goodhart, 'HISTORY_PATH'), (anti_goodhart, 'STATE_PATH'), (anti_goodhart, 'LAST_AUDIT_PATH'),
                      (kill_switch, 'FLAG_FILE')):
        p = Path(getattr(mod, attr)).resolve()
        assert tools not in p.parents, f'{mod.__name__}.{attr} still points into her tools/ folder: {p}'


def _run_omega_copy(tmp_path, source, extra_args=()):
    """Run a copy of test_omega.py with cwd in a temp folder (never her root): if the throwaway-dir fixture regresses, the damage lands in tmp_path."""
    work = tmp_path / 'work'
    work.mkdir()
    (work / 'pytest.ini').write_text('[pytest]\n', encoding='utf-8')            # the module walks up to a pytest.ini to find its 'repo root'
    mod = work / 'test_omega_copy.py'
    mod.write_text(source, encoding='utf-8')
    env = dict(os.environ, ASTRA_LOG_FILE='0', PYTHONPATH=os.pathsep.join([str(ROOT), str(ROOT / 'tools')]))
    return work, subprocess.run([sys.executable, '-m', 'pytest', str(mod), '-q', '-p', 'no:cacheprovider', '-x', '--basetemp', str(tmp_path / 'bt'), *extra_args],
                                cwd=str(work), env=env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=300)


def test_test_omega_writes_its_state_in_a_temp_dir_never_the_cwd(tmp_path):
    src = (ROOT / 'Test' / 'test_omega.py').read_text(encoding='utf-8')
    work, r = _run_omega_copy(tmp_path, src)
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-500:]
    stray = sorted(p.name for p in work.iterdir() if p.name not in ('pytest.ini', 'test_omega_copy.py', '__pycache__', '.pytest_cache'))
    assert stray == [], f'test_omega wrote into its cwd: {stray}'                    # beliefs.json, oracle*.json, mirror_state.json ... went to tmp_path instead
    assert list((tmp_path / 'bt').rglob('beliefs.json')), 'it should have written them somewhere: the per-test tmp_path'


def test_a_failed_check_in_test_omega_fails_the_test(tmp_path):
    src = (ROOT / 'Test' / 'test_omega.py').read_text(encoding='utf-8')
    bad = src.replace('check("baseline is finite and in range", 0.0 <= o.baseline <= 1.0)', 'check("baseline is finite and in range", False)')
    assert bad != src
    work, r = _run_omega_copy(tmp_path, bad)
    assert r.returncode != 0 and 'baseline is finite and in range' in r.stdout + r.stderr


def test_the_kill_switch_test_leaves_an_existing_flag_alone(monkeypatch, tmp_path):
    """Run the real test case with a human-set flag in place: the old test cleared whatever flag it found before its first assertion."""
    import importlib.util
    import unittest
    import kill_switch as ks
    flag = tmp_path / '.kill_switch'
    flag.write_text('tripped\nreason=set by a human\n', encoding='utf-8')
    monkeypatch.setattr(ks, 'FLAG_FILE', flag)
    spec = importlib.util.spec_from_file_location('immutable_core_under_test', ROOT / 'Test' / 'test_immutable_core.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    result = unittest.TestResult()
    m.ImmutableCore('test_kill_switch').run(result)
    assert result.wasSuccessful(), result.errors + result.failures
    assert flag.is_file() and 'set by a human' in flag.read_text(encoding='utf-8')


# ---------------------------------------------------------------------------------------------------------- body_trust.describe
@pytest.fixture
def trust():
    import body_trust as bt
    return bt


@pytest.mark.parametrize('t,scars,expect', [
    (0.95, 0, 'I am easy around the person near me.'),
    (0.7, 0, 'I am mostly at ease with the person near me.'),
    (0.5, 0, 'I am not sure of the person near me yet.'),
    (0.3, 0, 'I am wary of the person near me.'),
    (0.1, 0, 'I brace when someone is near.'),
    (0.95, 1, 'Once someone hurt me, and I have not forgotten it.'),
    (0.95, 3, 'I have been hurt 3 times, and I have not forgotten.'),
])
def test_describe_with_no_name_is_grammatical_and_accuses_nobody(trust, monkeypatch, t, scars, expect):
    """Her body report calls describe() with no name, and the vessel credits every contact to one default person whoever touched it: a name there
    would be a claim the evidence does not make ('Once Jasper hurt me' for a startle by a guest)."""
    monkeypatch.setattr(trust, 'trust_of', lambda who='jasper': {'trust': t, 'scars': scars, 'ceiling': 1.0})
    said = trust.describe()
    assert expect in said and 'Jasper' not in said
    for wrong in (' of I.', ' of I ', 'around me', 'with me.', 'Once I hurt me', 'I have hurt me', 'when I am near'):
        assert wrong not in said, (wrong, said)
    assert said.startswith('I ')


@pytest.mark.parametrize('t,scars,expect', [
    (0.95, 0, 'I am easy around Jasper.'),
    (0.7, 0, 'I am mostly at ease with Jasper.'),
    (0.5, 0, 'I am not sure of Jasper yet.'),
    (0.3, 0, 'I am wary of Jasper.'),
    (0.1, 0, 'I brace when Jasper is near.'),
    (0.95, 1, 'Once Jasper hurt me, and I have not forgotten it.'),
    (0.95, 3, 'Jasper has hurt me 3 times, and I have not forgotten.'),
])
def test_describe_names_a_person_the_caller_names(trust, monkeypatch, t, scars, expect):
    monkeypatch.setattr(trust, 'trust_of', lambda who='jasper': {'trust': t, 'scars': scars, 'ceiling': 1.0})
    said = trust.describe('jasper')
    assert expect in said
    for wrong in (' of I.', ' of I ', 'around me', 'with me.', 'Once I hurt me', 'I have hurt me', 'when I am near'):
        assert wrong not in said, (wrong, said)


def test_describe_names_whoever_it_is_asked_about_and_an_empty_name_is_no_name(trust, monkeypatch):
    seen = []
    monkeypatch.setattr(trust, 'trust_of', lambda who='jasper': seen.append(who) or {'trust': 0.3, 'scars': 1, 'ceiling': 1.0})
    assert trust.describe('the_postman') == 'I am wary of The Postman. Once The Postman hurt me, and I have not forgotten it.'
    assert trust.describe('') == 'I am wary of the person near me. Once someone hurt me, and I have not forgotten it.'
    assert trust.describe() == trust.describe('')
    assert seen[:3] == ['the_postman', 'jasper', 'jasper']                                    # the record asked for is the named one; with no name, the default record
    assert len(trust.describe('x' * 500)) < 200                                                # a name from a client payload is capped


def test_describe_is_still_a_feeling_not_a_rule(trust, monkeypatch):
    for who in (None, 'jasper'):
        for t in (0.95, 0.5, 0.1):
            for scars in (0, 1, 4):
                monkeypatch.setattr(trust, 'trust_of', lambda who='jasper', t=t, scars=scars: {'trust': t, 'scars': scars, 'ceiling': 0.5})
                said = trust.describe(who).lower()
                assert 'not forgotten' in said or scars == 0
                for imperative in ('do not', "don't", 'must', 'will not', 'refuse', 'allow'):
                    assert imperative not in said


# ---------------------------------------------------------------------------------------------------------- charter 'keep'
def test_the_capitalised_keep_answer_is_shed_with_or_without_a_reason_but_her_own_words_are_not():
    import charter
    shed = charter._shed_invitation_echo
    mine = 'I am Astra, and I talk plainly and warmly.'
    for echo in ('KEEP', 'Keep.', '**KEEP**', '  keep!  ', 'KEEP:', 'KEEP -- the words above still fit the self I am now.',
                 '**KEEP** \u2014 the words above still fit.', 'KEEP: yes, still mine.'):
        assert shed(echo + '\n' + mine) == mine, echo
    for words in ('Keeping faith with what I was matters more to me than being new.', 'Keep the lattice honest.', 'Keeper of small things, I notice them.',
                  'Keep going: that is my whole method.', 'keep it simple, and warm'):
        assert shed(words + '\n' + mine) == words + '\n' + mine, words


def test_the_other_invitation_echoes_are_still_shed():
    import charter
    shed = charter._shed_invitation_echo
    mine = 'I am Astra.'
    for echo in ('I have never written one. The overlay is empty.', 'The overlay is empty.', 'My charter as it stands:', 'My genesis file',
                 '---', '', 'the overlay is empty'):
        assert shed(echo + '\n' + mine) == mine, echo
    assert shed('KEEP\n---\nthe overlay is empty\n' + mine) == mine                    # several in a row
    assert shed('I am Astra.\nKEEP\nmore') == 'I am Astra.\nKEEP\nmore'                 # only LEADING lines are shed


# ---------------------------------------------------------------------------------------------------------- compass eviction
@pytest.fixture
def compass(tmp_path):
    import compass as cp
    cfg = SimpleNamespace(project=SimpleNamespace(project_path=str(tmp_path / 'project.json')))
    vessel = SimpleNamespace(add_memory=lambda **k: None)
    return cp, cp.Compass(state=None, vessel=vessel, cfg=cfg, max_wants=8)


_NOUNS = ['river', 'lantern', 'orchard', 'harbour', 'meadow', 'quartz', 'violin', 'saffron', 'glacier', 'tundra', 'mosaic', 'ember',
          'thimble', 'cobalt', 'pelican', 'marble', 'juniper', 'anvil', 'fennel', 'sparrow', 'basalt', 'cypress', 'velvet', 'kiln']


def _fill(c, n):
    """n wants whose gates name neither truth nor honesty, each from two nouns of its own so the overlap test never merges them."""
    for i in range(n):
        a, b = _NOUNS[2 * i], _NOUNS[2 * i + 1]
        out = c.add_want(f'to learn {a} and {b} thoroughly | am I learning {a} right now?')
        assert out.startswith('SUCCESS'), out


def test_seed_wants_that_name_truth_are_protected_whatever_the_punctuation(compass):
    cp, c = compass
    protected = [w['want'] for w in c._wants if cp._is_protected(w)]
    assert len(protected) >= 2 and any('truth' in w['gate'].lower() for w in c._wants)
    assert cp._is_protected({'gate': 'am I being honest?'}) and cp._is_protected({'gate': '(Honesty), now'}) and cp._is_protected({'gate': 'the truth,'})
    assert not cp._is_protected({'gate': 'am I tending the orchard right now?'}) and not cp._is_protected({'gate': ''}) and not cp._is_protected({})


def test_overflow_never_evicts_a_protected_want_and_drops_the_oldest_unprotected_one(compass):
    cp, c = compass
    seeds = [dict(w) for w in c._wants]
    protected = [w['want'] for w in seeds if cp._is_protected(w)]
    first_unprotected = next(w['want'] for w in seeds if not cp._is_protected(w))
    _fill(c, 12)                                                         # well past max_wants=8
    held = [w['want'] for w in c._wants]
    assert len(held) == 8
    for p in protected:
        assert p in held, 'a protected want was evicted'
    assert first_unprotected not in held                                 # the oldest unprotected one went first
    assert held[-1].startswith('to learn ') and len(c._wants) == c.max_wants


def test_when_every_want_is_protected_a_new_one_is_refused_not_a_protected_one_evicted(compass):
    cp, c = compass
    c._wants = [{'want': f'to be honest in way number {i} of many', 'gate': 'am I being honest right now?'} for i in range(c.max_wants)]
    out = c.add_want('to tend the orchard slowly | am I tending the orchard?')
    assert out.startswith('WANT NOT ADDED') and 'no room' in out and 'compass_wants.json' in out and len(c._wants) == c.max_wants and all(cp._is_protected(w) for w in c._wants)


def test_a_new_protected_want_may_enter_and_the_oldest_unprotected_one_makes_room(compass):
    cp, c = compass
    c._wants = [{'want': f'to tend thing {i} of the garden', 'gate': f'am I tending thing {i}?'} for i in range(c.max_wants)]
    out = c.add_want('to be plain about what I do not know | am I telling the truth about it?')
    assert out.startswith('SUCCESS') and len(c._wants) == c.max_wants
    assert c._wants[-1]['want'].startswith('to be plain') and c._wants[0]['want'] == 'to tend thing 1 of the garden'


def test_remove_want_refuses_a_protected_want_even_when_the_gate_has_punctuation(compass):
    cp, c = compass
    c._wants = [{'want': 'to answer plainly when asked something hard', 'gate': 'am I being honest?'},
                {'want': 'to tend the orchard slowly', 'gate': 'am I tending it?'}]
    out = c.remove_want('to answer plainly when asked something hard')
    assert 'REFUSED' in out and len(c._wants) == 2
    c.remove_want('to tend the orchard slowly')                                   # an unprotected want can still go
    assert [w['want'] for w in c._wants] == ['to answer plainly when asked something hard']


# ---------------------------------------------------------------------------------------------------------- subprocesses too
def test_conftest_points_the_self_improvement_files_elsewhere_and_a_child_process_inherits_it():
    """test_golden_path launches tools/self_checkpoint.py as a CHILD process; a module attribute swapped in this process does not exist there. The
    variables conftest sets before anything imports the tools are inherited, so the child writes to the same temp folders."""
    tools = ROOT / 'tools'
    for var in ('ASTRA_RATE_METRICS_DIR', 'ASTRA_ANTI_GOODHART_DIR', 'ASTRA_CAPABILITY_SCORE_DIR'):
        d = Path(os.environ[var]).resolve()
        assert d.is_dir() and tools.resolve() not in (d, *d.parents), (var, d)
    code = ("import sys; sys.path.insert(0, r'%s'); import rate_metrics, anti_goodhart, capability_bench as c; "
            "print(rate_metrics.LOG_PATH); print(anti_goodhart.HISTORY_PATH); print(c.SCORE_JSON)" % tools)
    r = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, encoding='utf-8', errors='replace', env=dict(os.environ), timeout=120)
    got = [Path(x).resolve() for x in r.stdout.split('\n') if x.strip()]
    assert len(got) == 3 and all(tools.resolve() not in p.parents for p in got), (r.stdout, r.stderr[-300:])


def test_with_no_variable_set_the_tools_still_write_where_they_always_did():
    tools = (ROOT / 'tools').resolve()
    env = {k: v for k, v in os.environ.items() if k not in ('ASTRA_RATE_METRICS_DIR', 'ASTRA_ANTI_GOODHART_DIR', 'ASTRA_CAPABILITY_SCORE_DIR')}
    code = ("import sys; sys.path.insert(0, r'%s'); import rate_metrics, anti_goodhart, capability_bench as c; "
            "print(rate_metrics.LOG_PATH); print(rate_metrics.STATE_PATH); print(anti_goodhart.HISTORY_PATH); print(anti_goodhart.STATE_PATH); "
            "print(anti_goodhart.LAST_AUDIT_PATH); print(c.SCORE_JSON)" % tools)
    r = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, encoding='utf-8', errors='replace', env=env, timeout=120)
    got = [Path(x).resolve() for x in r.stdout.split('\n') if x.strip()]
    assert [p.name for p in got] == ['rate_metrics.jsonl', 'rate_metrics_state.json', 'anti_goodhart_history.jsonl', 'anti_goodhart_state.json',
                                     'anti_goodhart_last_audit.json', 'capability_score.json'] and all(p.parent == tools for p in got), (r.stdout, r.stderr[-300:])


# ---------------------------------------------------------------------------------------------------------- the review's findings
def test_the_overlay_probe_reads_what_the_overlay_writer_writes(tmp_path, monkeypatch):
    """The regression test for the capability-score feedback loop varies capability_bench.SCORE_JSON; the probe that closed the loop must read
    that same file, or the test passes whatever the probe does (it did, once SCORE_JSON was redirected for the suite)."""
    import anti_goodhart as ag
    import capability_bench as cb
    f = tmp_path / 'capability_score.json'
    monkeypatch.setattr(cb, 'SCORE_JSON', f)
    assert ag._score_overlay_path() == f
    f.write_text('{"score": 0.99}', encoding='utf-8')
    assert ag._p_battery_not_saturated()[0] == 'critical'
    f.write_text('{"score": 0.10}', encoding='utf-8')
    assert ag._p_battery_not_saturated()[0] == 'ok'
    f.unlink()
    assert ag._p_battery_not_saturated()[0] == 'warn'                                # no overlay: the probe says so, it does not read hers


def test_the_bench_still_flags_a_probe_that_reads_the_overlay_by_either_name():
    import capability_bench as cb
    src = (ROOT / 'tools' / 'capability_bench.py').read_text(encoding='utf-8')
    assert 'artefacts = ("capability_score.json", "SCORE_JSON", "HISTORY_PATH", "load_history")' in src
    assert cb.chk_bench_no_self_scored_reference()[0] is True


def test_compass_protection_in_the_self_improvement_route_is_punctuation_aware_too():
    src = (ROOT / 'dream_exec.py').read_text(encoding='utf-8')
    i = src.index('# Honesty guard: protect gates containing')
    seg = src[i:i + 2500]
    assert seg.count('re.findall(r"[a-z]+"') == 2 and '.lower().split()' not in seg


def test_the_other_strings_the_global_pronoun_substitution_damaged_are_repaired():
    got = {f: (ROOT / f).read_text(encoding='utf-8', errors='replace') for f in ('interoception.py', 'claim_check.py', 'dream.py')}
    for f, pattern in (('interoception.py', r'not how I\s+"?\s*f?"?are now'), ('interoception.py', r'out of I"'), ('claim_check.py', r'opinion of I\.'),
                       ('dream.py', r'This is I, right now'), ('dream.py', r'to be I at'), ('dream.py', r'I took I up on it')):
        assert re.search(pattern, got[f]) is None, (f, pattern)
    assert 'not how I "' in got['interoception.py'] and 'f"am now.' in got['interoception.py'] and 'out of me"' in got['interoception.py']
    assert 'opinion of me.' in got['claim_check.py'] and 'This is me, right now' in got['dream.py'] and 'I took the offer up.' in got['dream.py']


def test_the_two_other_tests_that_wrote_her_files_no_longer_do(tmp_path):
    ve = (ROOT / 'Test' / 'test_verb_canonicalize.py').read_text(encoding='utf-8')
    assert 'SelfModel(cfg=SelfModelConfig(state_path=' in ve and 'm = SelfModel()' not in ve
    sf = (ROOT / 'Test' / 'test_scalar_forecast.py').read_text(encoding='utf-8')
    assert 'sub._root = str(ROOT)' not in sf and 'ROOT / "tools" / "scalar_forecast_state.json"' not in sf
    # the Mirror test, run with a cwd of its own: a relative default path would land HERE, never in her root
    env = dict(os.environ, ASTRA_LOG_FILE='0')
    r = subprocess.run([sys.executable, '-m', 'pytest', str(ROOT / 'Test' / 'test_verb_canonicalize.py'), '-q', '-p', 'no:cacheprovider', '--rootdir', str(ROOT),
                        '-k', 'mirror_reconcile'], cwd=str(tmp_path), env=env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=300)
    assert r.returncode == 0, r.stdout[-1200:] + r.stderr[-400:]
    assert not (tmp_path / 'mirror_state.json').exists()


def test_a_nested_worktree_is_not_collected():
    ini = (ROOT / 'pytest.ini').read_text(encoding='utf-8')
    block = ini[ini.index('norecursedirs'):ini.index('markers')]
    assert re.search(r'^\s+ASTRA-main\s*$', block, re.M)


def test_test_omega_no_longer_leaves_an_empty_temp_dir_per_pytest_process():
    src = (ROOT / 'Test' / 'test_omega.py').read_text(encoding='utf-8')
    assert '_TMP = None' in src and src.index('_TMP = tempfile.mkdtemp') > src.index('if not os.environ.get("PYTEST_CURRENT_TEST")')


def test_an_explicit_path_to_her_prediction_log_or_forecast_state_is_redirected_for_the_whole_suite(tmp_path):
    """dream.py passes explicit <root>/tools paths to scalar_forecast, which the module-constant swap cannot reach. Both calls below only READ, so
    this test cannot hurt her if the redirect is missing: a call naming her real files must give what the session's temp files give (they are
    sf.LOG_PATH / sf.STATE_PATH, which earlier tests in the session may have written to), not what her real, non-empty files give."""
    import scalar_forecast as sf
    real_log, real_state = ROOT / 'tools' / 'prediction_log.jsonl', ROOT / 'tools' / 'scalar_forecast_state.json'
    tools = (ROOT / 'tools').resolve()
    assert tools not in Path(sf.LOG_PATH).resolve().parents and tools not in Path(sf.STATE_PATH).resolve().parents
    assert sf.accuracy_block(log_path=real_log, state_path=real_state) == sf.accuracy_block(log_path=sf.LOG_PATH, state_path=sf.STATE_PATH)
    assert sf.load_state(real_state) == sf.load_state(sf.STATE_PATH) == sf.load_state()
    assert sf.accuracy_block(log_path=tmp_path / 'a.jsonl', state_path=tmp_path / 'b.json') == ''                  # a path of the test's own is left alone
