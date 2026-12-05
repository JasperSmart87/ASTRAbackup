"""Round 5 (Wren for Jasper, 29 Nov 2026): ASTRA_VESSEL_HIDDEN_ROBUST. The page logic is pure JS in
static/js/astra_hidden_robust.mjs and is tested headless with node (Test/test_hidden_robust.mjs: emulated document.hidden,
visibilitychange, throttled page timers vs a worker clock). These tests run that file and check the wiring text."""
import os, re, shutil, subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel):
    return open(os.path.join(ROOT, rel), 'rb').read().decode('utf-8')


def test_headless_js_suite_passes():
    node = shutil.which('node')
    if not node:
        pytest.skip('node is not installed')
    r = subprocess.run([node, '--test', os.path.join(ROOT, 'Test', 'test_hidden_robust.mjs')], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-1000:]
    assert re.search(r'fail 0\b', r.stdout + r.stderr) and re.search(r'pass 1[0-9]|pass [2-9][0-9]', r.stdout + r.stderr)


def test_settings_serves_the_switch_only_on_exactly_one():
    src = _read('app.py')
    assert '("hidden_robust", "ASTRA_VESSEL_HIDDEN_ROBUST")' in src
    tail = src[src.index('("hidden_robust", "ASTRA_VESSEL_HIDDEN_ROBUST")'):][:400]
    assert 'os.environ.get(env, "0") == "1"' in tail      # the same "1"-only rule as every other page switch


def test_page_loads_the_module_only_by_dynamic_import_behind_the_flag():
    js = _read('static/js/astra_vessel_glb.mjs')
    assert 'astra_hidden_robust.mjs' in js
    assert not re.search(r'^import .*astra_hidden_robust', js, re.M)          # a load failure must not take the page down
    assert 'j.flags.hidden_robust === true' in js
    assert js.count('import("/static/js/astra_hidden_robust.mjs")') == 1


def test_every_old_behaviour_is_still_the_fallback_when_off():
    js = _read('static/js/astra_vessel_glb.mjs')
    for old in ('(_hr ? _hr.pollGapMs() : 1500)', '(_hr ? _hr.stallMs() : _STALL_MS)',
                'Math.min(_MAX_SUBSTEPS, Math.max(1, Math.round(real / 0.05)))',
                'function _robustFetch(url, init) { return _hr ? _hr.fetch(url, init) : fetch(url, init); }',
                'if (!_wakeWorker && !_hrTicking) _watchdog();'):
        assert old in js, old
    # the two report-carrying POSTs go through the retry; nothing else on the page was changed to do so
    assert js.count('_robustFetch(') == 3   # definition + receipt + interoception
    assert 'if (!_hr || !ops || !ops.length) return;' in js


def test_intake_is_logged_on_all_three_paths():
    js = _read('static/js/astra_vessel_glb.mjs')
    for via in ('"poll"', '"msg"', '"sse"'):
        assert '_enqueueIntake(' in js and via in js
    assert js.count('_enqueueIntake(') == 4        # definition + poll + msg + sse