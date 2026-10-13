"""commissioning.py -- integrated commissioning and bounded autonomy (W14).

Gates are checks run now, not remembered results: the last full suite, the
ledger replaying to the same projection, the research isolation audit, the
drive audit, fresh health labels, the backup on disk. The release manifest
says what passed, what failed, what was never run (the native tasks), which
permissions hold, and whether the stop and restore routes were exercised.

Permissions are hers and Jasper's: movement, proactive speech, sensing,
retained recording, watch, bounded autonomy, each its own switch, revoked
immediately without asking the model. Defaults are what she does today;
watch and bounded autonomy are off and stay off until Jasper enables a
passed configuration by name. An unsaved decision is never reported as
durable or dispatched. When the disk runs short, diagnostics shrink before
history, and when it is unsafe, new mutations pause. Timing traces keep
queueing, persistence and overlap, and say whether the model was cold or warm
and what else was running.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import sqlite3
import subprocess
import threading
import time
from contextlib import closing
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from silent_log import note as _astra_silent_note  # [SILENT] swallowed errors speak (ASTRA_SILENT_LOG)

ROOT = Path(__file__).parent
PERMISSIONS_PATH = ROOT / 'permissions.json'
_LOCK = threading.RLock()

# Defaults are what she does today. Nothing here widens or narrows her behaviour by itself.
DEFAULT_PERMISSIONS = {'movement': True, 'proactive_speech': True, 'sensing': True, 'retained_recording': True,
                       'watch': False, 'bounded_autonomy': False,
                       # sensing, per modality. Enforced at the source and at the backend admission boundary.
                       'sensing_camera': True, 'sensing_microphone': True, 'sensing_sight': True}
ENABLEMENT_GATED = ('watch', 'bounded_autonomy')
MODALITIES = ('sensing_camera', 'sensing_microphone', 'sensing_sight')
CUTOFFS_KEY = '_cutoffs'
STORAGE_MODES = ('normal', 'reduce_diagnostics', 'pause_mutations')
DIAGNOSTIC_FILES = ('response_timing.jsonl', 'body_anticipation.jsonl', 'token_ledger.jsonl', 'introspection_log.jsonl')
CRITICAL_FILES = ('continuity_ledger.sqlite3', 'turn_journal.sqlite3', 'recovery_memory.sqlite3', 'action_outbox.sqlite3',
                  'intentions.sqlite3', 'episodes.sqlite3', 'predictions.sqlite3', 'world.sqlite3', 'memory_catalog.sqlite3')
STORE_FILES = ('activities.sqlite3', 'recovery_memory.sqlite3', 'turn_journal.sqlite3', 'world.sqlite3', 'continuity_ledger.sqlite3',
               'action_outbox.sqlite3', 'intentions.sqlite3', 'episodes.sqlite3', 'predictions.sqlite3')


class CommissioningError(ValueError):
    pass


def _ledger(kind: str, payload: Dict[str, Any]) -> None:
    try:
        import continuity_ledger, evidence_contract as ec
        continuity_ledger.append(ec.envelope(kind, payload, producer_id='commissioning', source_category='system',
                                             dedup_key=f"{kind}:{payload.get('id')}:{payload.get('status')}:{payload.get('at')}"))
    except Exception:  # noqa: BLE001
        _astra_silent_note('commissioning._ledger', 64)
        pass


# ---------------------------------------------------------------- permissions (T105, T106, T109)

def _reject_constant(value):
    raise ValueError("nonfinite JSON constant")


def _validate_permission_file(data):
    if not isinstance(data, dict):
        raise CommissioningError("permission book must be an object")
    for name in DEFAULT_PERMISSIONS:
        if name in data and not isinstance(data[name], bool):
            raise CommissioningError("permission values must be explicit booleans")
    cuts = data.get(CUTOFFS_KEY, {})
    if not isinstance(cuts, dict):
        raise CommissioningError("permission cutoffs must be an object")
    for name, value in cuts.items():
        if name in MODALITIES and (isinstance(value, bool) or not isinstance(value, (int, float))
                                  or not math.isfinite(value)):
            raise CommissioningError("permission cutoff is invalid")
    return data


def _read_file() -> Dict[str, Any]:
    try:
        return _validate_permission_file(json.loads(PERMISSIONS_PATH.read_text(encoding='utf-8'),
                                                     parse_constant=_reject_constant))
    except FileNotFoundError:
        return {}  # Genuinely new installations preserve their native defaults.
    except (OSError, ValueError) as error:
        raise CommissioningError("existing permission book unavailable; original retained") from error


_last_unavailable_warning = [None]


def _warn_unavailable():
    now = time.monotonic()
    last = _last_unavailable_warning[0]
    if last is None or now - last >= 30:
        _last_unavailable_warning[0] = now
        print("[commissioning] permission book unavailable; permissions denied until readable", flush=True)


def permissions() -> Dict[str, bool]:
    with _LOCK:
        try:
            data = _read_file()
        except CommissioningError:
            _warn_unavailable()
            return {name: False for name in DEFAULT_PERMISSIONS}
        out = dict(DEFAULT_PERMISSIONS)
        out.update({key: value for key, value in data.items() if key in DEFAULT_PERMISSIONS})
        # Legacy umbrella decisions apply only where no explicit modality exists.
        if 'sensing' in data:
            for modality in MODALITIES:
                if modality not in data:
                    out[modality] = data['sensing']
        out['sensing'] = all(out[modality] for modality in MODALITIES)
        return out


def cutoffs() -> Dict[str, float]:
    """Return recorded modality revocation times without making old evidence live."""
    with _LOCK:
        try:
            cuts = _read_file().get(CUTOFFS_KEY, {})
        except CommissioningError:
            _warn_unavailable()
            return {}
        return {key: float(value) for key, value in cuts.items() if key in MODALITIES}


def admit_observation(modality: str, *, received_time: Optional[float] = None) -> Dict[str, Any]:
    """The backend admission boundary for one modality. Off means refused, with
    the cutoff so a late or in-flight packet cannot restore 'current'."""
    if modality not in MODALITIES:
        raise CommissioningError(f'unknown modality {modality!r}')
    perms, cuts = permissions(), cutoffs()
    if perms[modality]:
        return {'accepted': True}
    return {'accepted': False, 'reason': f'{modality} is off', 'cutoff': cuts.get(modality),
            'note': 'earlier observations stay as history with their own times; nothing is refreshed while this is off'}


def allowed(name: str) -> bool:
    if name not in DEFAULT_PERMISSIONS:
        raise CommissioningError(f'unknown permission {name!r}')
    return permissions()[name]


def _write(perms: Dict[str, Any]) -> None:
    data = _read_file()
    data.update({k: v for k, v in perms.items() if k in DEFAULT_PERMISSIONS})
    if CUTOFFS_KEY in perms:
        data[CUTOFFS_KEY] = perms[CUTOFFS_KEY]
    _validate_permission_file(data)
    tmp = PERMISSIONS_PATH.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False), encoding='utf-8')
    os.replace(tmp, PERMISSIONS_PATH)


def revoke(name: str, *, by: str, reason: str = '') -> Dict[str, Any]:
    """Takes effect on the next check, everywhere the permission is consulted.
    The model is not asked."""
    if name not in DEFAULT_PERMISSIONS:
        raise CommissioningError(f'unknown permission {name!r}')
    now = time.time()
    with _LOCK:
        perms = permissions()
        before = perms[name]
        targets = list(MODALITIES) if name == 'sensing' else [name]
        cuts = cutoffs()
        for t in targets:
            perms[t] = False
            if t in MODALITIES:
                cuts[t] = now                                   # the cutoff: nothing after this is current
        perms[CUTOFFS_KEY] = cuts
        _write(perms)
    _ledger('permission', {'id': name, 'status': 'revoked', 'by': by, 'reason': reason[:200], 'before': before, 'at': now})
    return {'permission': name, 'allowed': False, 'before': before, 'by': by, 'enforced': 'immediately, without native agreement',
            'cutoff': now if (name in MODALITIES or name == 'sensing') else None}


def grant(name: str, *, by: str, reason: str = '') -> Dict[str, Any]:
    """Ordinary permissions can be granted back by a person. Watch and bounded
    autonomy go through enable() and its gates."""
    if name not in DEFAULT_PERMISSIONS:
        raise CommissioningError(f'unknown permission {name!r}')
    if name in ENABLEMENT_GATED:
        raise CommissioningError(f'{name} is enabled only through enable() after the gates pass')
    with _LOCK:
        perms = permissions()
        before = perms[name]
        targets = list(MODALITIES) if name == 'sensing' else [name]
        cuts = cutoffs()
        for t in targets:
            perms[t] = True
            cuts.pop(t, None)
        perms[CUTOFFS_KEY] = cuts
        _write(perms)
    _ledger('permission', {'id': name, 'status': 'granted', 'by': by, 'reason': reason[:200], 'before': before, 'at': time.time()})
    return {'permission': name, 'allowed': True, 'before': before, 'by': by}


def enable(name: str, *, by: str, gates_result: Dict[str, Any], configuration_id: str) -> Dict[str, Any]:
    """The explicit enablement control (T109). Only a person, only by name,
    only for a configuration whose gates passed. Code never calls this."""
    if name not in ENABLEMENT_GATED:
        raise CommissioningError(f'{name} is not an enablement-gated permission')
    if not by or by.strip().lower() in ('system', 'code', 'astra', 'model', ''):
        raise CommissioningError('enablement must name the person enabling it')
    if not gates_result.get('passed'):
        return {'permission': name, 'allowed': False, 'refused': 'the gates have not passed', 'failed_gates': gates_result.get('failed')}
    if gates_result.get('configuration_id') != configuration_id:
        return {'permission': name, 'allowed': False, 'refused': 'the configuration named is not the one that passed'}
    with _LOCK:
        perms = permissions()
        perms[name] = True
        _write(perms)
    _ledger('permission', {'id': name, 'status': 'enabled', 'by': by, 'configuration_id': configuration_id, 'at': time.time()})
    return {'permission': name, 'allowed': True, 'by': by, 'configuration_id': configuration_id}


# ---------------------------------------------------------------- durable or nothing (T103)

def durable_write(write: Callable[[], Any], *, describe: str) -> Dict[str, Any]:
    """Run the authoritative write. If it raises, the decision is reported as
    not saved and nothing downstream may treat it as dispatched."""
    try:
        result = write()
    except Exception as exc:  # noqa: BLE001
        return {'durable': False, 'dispatchable': False, 'described_as': f'{describe}: NOT saved', 'error': f'{type(exc).__name__}: {exc}'[:200]}
    return {'durable': True, 'dispatchable': True, 'described_as': f'{describe}: saved', 'result': result}


# ---------------------------------------------------------------- storage (T104)

_STORAGE = {'mode': 'normal', 'checked_at': None, 'free_bytes': None}
THRESHOLDS = {'reduce_diagnostics_below_bytes': 2 * 1024 ** 3, 'pause_mutations_below_bytes': 512 * 1024 ** 2}


def storage_mode(*, free_bytes: Optional[int] = None, now: Optional[float] = None) -> Dict[str, Any]:
    now = time.time() if now is None else now
    if free_bytes is None:
        try:
            free_bytes = shutil.disk_usage(str(ROOT)).free
        except OSError:
            free_bytes = None
    if free_bytes is None:
        mode = 'normal'
    elif free_bytes < THRESHOLDS['pause_mutations_below_bytes']:
        mode = 'pause_mutations'
    elif free_bytes < THRESHOLDS['reduce_diagnostics_below_bytes']:
        mode = 'reduce_diagnostics'
    else:
        mode = 'normal'
    with _LOCK:
        changed = _STORAGE['mode'] != mode
    # A pause is recorded before it takes effect (or it would refuse its own
    # note); leaving a pause is recorded after, for the same reason.
    if changed and mode == 'pause_mutations':
        _ledger('storage', {'id': 'disk', 'status': mode, 'free_bytes': free_bytes, 'at': now})
    with _LOCK:
        _STORAGE.update(mode=mode, checked_at=now, free_bytes=free_bytes)
    if changed and mode != 'pause_mutations':
        _ledger('storage', {'id': 'disk', 'status': mode, 'free_bytes': free_bytes, 'at': now})
    return {'mode': mode, 'free_bytes': free_bytes, 'checked_at': now, 'thresholds': dict(THRESHOLDS),
            'order': 'diagnostics are reduced first; critical history is never trimmed; unsafe storage pauses new mutations'}


def mutations_paused() -> bool:
    with _LOCK:
        return _STORAGE['mode'] == 'pause_mutations'


def reduce_diagnostics(*, keep_lines: int = 2000, root: Optional[Path] = None) -> Dict[str, Any]:
    """Trim the diagnostic logs to their tail. Critical files are never touched."""
    root = root or ROOT
    out = {}
    for name in DIAGNOSTIC_FILES:
        p = root / name
        if not p.exists():
            continue
        try:
            lines = p.read_text(encoding='utf-8', errors='replace').splitlines()
            if len(lines) > keep_lines:
                p.write_text('\n'.join(lines[-keep_lines:]) + '\n', encoding='utf-8')
                out[name] = {'before': len(lines), 'after': keep_lines}
            else:
                out[name] = {'before': len(lines), 'after': len(lines)}
        except OSError as exc:
            out[name] = {'error': str(exc)[:80]}
    return {'reduced': out, 'critical_untouched': list(CRITICAL_FILES)}


# ---------------------------------------------------------------- timing trace (T107, T108)

def timing_trace(rows: List[Dict[str, Any]], *, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """From response_timing rows of one trace: stage durations, queueing gaps,
    persistence cost and overlaps, plus the measurement context."""
    rows = sorted([r for r in rows if isinstance(r, dict)], key=lambda r: (r.get('since_start_ms') or 0, r.get('at') or 0))
    stages = []
    for r in rows:
        end = float(r.get('since_start_ms') or 0)
        dur = float(r.get('elapsed_ms') or 0)
        stages.append({'stage': r.get('stage'), 'start_ms': round(end - dur, 2), 'end_ms': round(end, 2), 'ms': round(dur, 2),
                       **{k: r[k] for k in ('input_tokens', 'output_tokens', 'tools') if k in r}})
    overlaps = []
    for i, a in enumerate(stages):
        for b in stages[i + 1:]:
            if a['end_ms'] > b['start_ms'] and b['end_ms'] > a['start_ms'] and a['ms'] and b['ms']:
                overlaps.append({'a': a['stage'], 'b': b['stage'], 'ms': round(min(a['end_ms'], b['end_ms']) - max(a['start_ms'], b['start_ms']), 2)})
    gaps = []
    for a, b in zip(stages, stages[1:]):
        if b['start_ms'] > a['end_ms'] + 0.5:
            gaps.append({'after': a['stage'], 'before': b['stage'], 'queue_ms': round(b['start_ms'] - a['end_ms'], 2)})
    persistence = [s for s in stages if 'persist' in str(s['stage']) or 'record' in str(s['stage']) or 'journal' in str(s['stage'])]
    first = {kind: next((s['end_ms'] for s in stages if s['stage'] == name), None)
             for kind, name in (('text', 'speech.sentence_ready'), ('audio', 'speech.playback_started'), ('action', 'model.generate'))}
    return {'stages': stages, 'overlaps': overlaps, 'queue_gaps': gaps, 'persistence_ms': round(sum(s['ms'] for s in persistence), 2),
            'arrival_to': first, 'total_ms': stages[-1]['end_ms'] if stages else None, 'context': dict(context or measurement_context())}


def measurement_context() -> Dict[str, Any]:
    """Cold or warm, how many tokens, and what else was running when the measurement was taken."""
    out: Dict[str, Any] = {'taken_at': time.time()}
    try:
        import local_architect
        inst = local_architect.LocalArchitect._instance if hasattr(local_architect.LocalArchitect, '_instance') else None
        out['model_loaded'] = bool(getattr(inst, '_model', None)) if inst is not None else None
        b = local_architect.last_budget()
        out['last_prompt_tokens'] = b.get('input')
        out['last_answer_allowance'] = b.get('allowed_out')
    except Exception:  # noqa: BLE001
        out['model_loaded'] = None
    try:
        import psutil
        out['cpu_percent'] = psutil.cpu_percent(interval=None)
        out['threads'] = threading.active_count()
    except Exception:  # noqa: BLE001
        pass
    try:
        import shadow_pulse
        p = shadow_pulse.get()
        out['pulse_running'] = bool(p and p.status()['running'])
    except Exception:  # noqa: BLE001
        out['pulse_running'] = None
    out['load_state'] = 'warm' if out.get('model_loaded') else ('cold' if out.get('model_loaded') is False else 'unknown')
    return out


# ---------------------------------------------------------------- stop and restore (T110)

def restore_route(*, backup_dir: Path, scratch: Path, stores: Optional[List[str]] = None) -> Dict[str, Any]:
    """Restore the stores from a backup into a scratch directory and check
    them there. Never touches the live files."""
    stores = stores or [s for s in STORE_FILES if (backup_dir / s).exists()]
    scratch.mkdir(parents=True, exist_ok=True)
    out = {}
    for name in stores:
        src = backup_dir / name
        if not src.exists():
            out[name] = {'restored': False, 'reason': 'not in backup'}
            continue
        dst = scratch / name
        shutil.copy2(src, dst)
        with closing(sqlite3.connect(dst)) as db:
            ok = db.execute('PRAGMA integrity_check').fetchone()[0]
            tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        out[name] = {'restored': True, 'integrity': ok, 'tables': len(tables)}
    return {'backup_dir': str(backup_dir), 'scratch': str(scratch), 'stores': out,
            'ok': all(v.get('integrity') == 'ok' for v in out.values() if v.get('restored'))}


def backup_now(dest: Path, stores: Optional[List[str]] = None, root: Optional[Path] = None) -> Dict[str, Any]:
    root = root or ROOT
    stores = stores or [s for s in STORE_FILES if (root / s).exists()]
    dest.mkdir(parents=True, exist_ok=True)
    out = {}
    for name in stores:
        with closing(sqlite3.connect((root / name).as_uri() + '?mode=ro', uri=True)) as s, closing(sqlite3.connect(dest / name)) as d:
            s.backup(d)
            out[name] = d.execute('PRAGMA integrity_check').fetchone()[0]
    (dest / 'MANIFEST.json').write_text(json.dumps({'at': time.time(), 'stores': out}, indent=2), encoding='utf-8')
    return {'dest': str(dest), 'stores': out}


def stop_route_status() -> Dict[str, Any]:
    """The stop path exists and never touches the model (W05). Reported, not exercised here."""
    try:
        import action_outbox
        rows = [r for r in action_outbox.recent(50) if r.get('action') == 'stop']
        return {'route': '/api/continuity/stop', 'model_involved': False, 'stops_recorded': len(rows),
                'last': rows[0] if rows else None}
    except Exception as exc:  # noqa: BLE001
        return {'route': '/api/continuity/stop', 'error': f'{type(exc).__name__}: {exc}'[:120]}


# ---------------------------------------------------------------- gates and manifest

def latest_suite_result(work_root: Optional[Path] = None) -> Dict[str, Any]:
    """The newest full-suite log under work/w*-continuity/, parsed."""
    work_root = work_root or (ROOT / 'work')
    logs = sorted(work_root.glob('w*-continuity/pytest_full.log'), key=lambda p: p.stat().st_mtime)
    if not logs:
        return {'found': False}
    text = logs[-1].read_text(encoding='utf-8', errors='replace')
    import re
    m = re.search(r'(\d+) failed, (\d+) passed', text) or re.search(r'(\d+) passed', text)
    failed = [ln.split()[1] for ln in text.splitlines() if ln.startswith('FAILED')]
    completed = bool(re.search(r'\d+ passed[^\n]* in \d', text))
    errors = bool(re.search(r'\b\d+ errors?\b', text))
    return {'found': True, 'completed': completed, 'errors': errors,
            'log': str(logs[-1]), 'failed': int(m.group(1)) if m and m.lastindex == 2 else 0,
            'passed': int(m.group(2)) if m and m.lastindex == 2 else (int(m.group(1)) if m else None), 'failed_names': failed,
            'log_mtime': logs[-1].stat().st_mtime}


def gates(*, baseline_failures: Optional[List[str]] = None, work_root: Optional[Path] = None) -> Dict[str, Any]:
    """Run the gates now. A gate is a check with a result and a reason."""
    results: Dict[str, Dict[str, Any]] = {}
    suite = latest_suite_result(work_root)
    new_failures = sorted(set(suite.get('failed_names', [])) - set(baseline_failures or []))
    results['suite'] = {'passed': bool(suite.get('found') and suite.get('completed')
                                      and not suite.get('errors') and not new_failures),
                        'detail': suite, 'new_failures_vs_baseline': new_failures}
    try:
        import continuity_ledger
        live, rebuilt = continuity_ledger.snapshot(), continuity_ledger.replay()
        same = all(live.get(k) == rebuilt.get(k) for k in ('state_revision', 'current_observations', 'pending_actions', 'event_counts'))
        results['ledger_replay'] = {'passed': same, 'detail': {'revision': live.get('state_revision')}}
    except Exception as exc:  # noqa: BLE001
        results['ledger_replay'] = {'passed': False, 'detail': f'{type(exc).__name__}: {exc}'[:120]}
    try:
        import research
        iso = research.audit_isolation()
        results['isolation'] = {'passed': iso['isolated'], 'detail': iso['problems']}
    except Exception as exc:  # noqa: BLE001
        results['isolation'] = {'passed': False, 'detail': f'{type(exc).__name__}: {exc}'[:120]}
    try:
        import resources
        d = resources.drive_audit()
        results['drives'] = {'passed': d['clean'], 'detail': d['findings']}
    except Exception as exc:  # noqa: BLE001
        results['drives'] = {'passed': False, 'detail': f'{type(exc).__name__}: {exc}'[:120]}
    backups = sorted((ROOT / 'memory_backups').glob('w*/MANIFEST.json')) if (ROOT / 'memory_backups').exists() else []
    results['backup'] = {'passed': bool(backups), 'detail': str(backups[-1].parent) if backups else 'no W-series backup found'}
    perms = permissions()
    results['permissions'] = {'passed': not perms['watch'] and not perms['bounded_autonomy'], 'detail': perms}
    st = storage_mode()
    results['storage'] = {'passed': st['mode'] != 'pause_mutations', 'detail': st}
    failed = [k for k, v in results.items() if not v['passed']]
    return {'passed': not failed, 'failed': failed, 'gates': results, 'checked_at': time.time(),
            'configuration_id': f"cfg-{_git_rev()}"}


def _git_rev() -> str:
    try:
        return subprocess.check_output(['git', 'rev-parse', '--short', 'HEAD'], cwd=ROOT, timeout=20).decode().strip()
    except Exception:  # noqa: BLE001
        return 'unknown'


def manifest(*, baseline_failures: Optional[List[str]] = None, work_root: Optional[Path] = None) -> Dict[str, Any]:
    """The release manifest: what passed, what failed, what was never run, permissions, routes."""
    g = gates(baseline_failures=baseline_failures, work_root=work_root)
    orders = sorted(p.parent.name for p in (work_root or ROOT / 'work').glob('w*-continuity/W*_completion.md'))
    return {'code_revision': _git_rev(), 'gates': g, 'work_orders_with_records': orders,
            'required_mechanics': {'passed': g['passed'], 'failed_gates': g['failed']},
            'native_competencies': {'run': False, 'disclosed': 'no native task was run by commissioning; T016 and every native result remain unexercised',
                                    'failed': []},
            'permissions': permissions(), 'enablement': {'watch': permissions()['watch'], 'bounded_autonomy': permissions()['bounded_autonomy'],
                                                         'control': 'commissioning.enable(name, by=<person>, gates_result, configuration_id)'},
            'stop_route': stop_route_status(), 'restore_route': 'commissioning.restore_route(backup_dir, scratch)',
            'measurement_context': measurement_context(), 'built_at': time.time()}
