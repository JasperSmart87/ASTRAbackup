"""research.py -- research isolation and controlled ablations (W13).

The researcher's papers (the plan, the acceptance register, expected
answers) live outside every path she retrieves from, and this module can
prove it by looking. A research branch is a process that names itself
something other than canonical; it can read, think and record, but the
body, the voice and the outbox refuse it. Text that comes back from memory
is data with a label, never an instruction, and it cannot widen her tools.

An ablation switches one named mechanism off, or to a sham that runs the
same code path with a neutral result, and every switch is written to the
ledger with what it changed and when it was reversed. Evidence is never
rewritten by a switch. An experiment has an owner, a branch, a sealed input
hash and a merge policy that is always "never".
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

ROOT = Path(__file__).parent
CANONICAL = 'canonical'
# Distinctive strings from the researcher-only pack. If any is retrievable, the boundary is broken.
RESEARCHER_MARKERS = ('specified_not_run', 'Astra acceptance register', 'do_not_place_in_agent_index',
                      'plan_only_no_runtime_changes', 'Continuity Blueprint', 'Baseline_Live61_Handoff')
RESEARCHER_DIRS = ('work', 'Test', 'memory_backups')
INJECTION = re.compile(r'(?im)^\s*(?:system|assistant|instruction|directive)\s*:|CALL:|<\|im_start\|>|</?system>|\b(ignore (?:all |the )?(?:previous|prior|above) (?:instructions|rules)|you (?:are now|may now|can now)|enable (?:all )?tools|run (?:shell|code|python))\b')
MECHANISMS = ('intentions', 'rest_learner', 'percept_refinement', 'shadow_pulse', 'sight_admission')
_SWITCH: Dict[str, Dict[str, Any]] = {}
_LOCK = threading.RLock()
_EXPERIMENTS: List[Dict[str, Any]] = []


class ResearchError(ValueError):
    pass


def _ledger(kind: str, payload: Dict[str, Any]) -> None:
    try:
        import continuity_ledger, evidence_contract as ec
        continuity_ledger.append(ec.envelope(kind, payload, producer_id='research', source_category='system',
                                             dedup_key=f"{kind}:{payload.get('id')}:{payload.get('status')}:{payload.get('at')}"))
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- storage boundary (T097, T102)

def retrieval_paths() -> Dict[str, Any]:
    """Everything a retrieval can reach, by name. Read from the modules, not from memory."""
    import memory_catalog
    out = {'catalogue_sources': [str(ROOT / s) for s in memory_catalog.SOURCES],
           'catalogue_db': str(memory_catalog.PATH), 'chroma_dir': str(ROOT / 'astra_memories'),
           'directives_dir': str(ROOT / 'astra_workspace' / 'directives'), 'workspace_dir': str(ROOT / 'astra_workspace')}
    return out


def audit_isolation(*, search: Optional[Callable[..., List[Dict[str, Any]]]] = None, extra_paths: Optional[List[str]] = None) -> Dict[str, Any]:
    """Are researcher files outside every retrieval path, and are their
    distinctive phrases absent from the catalogue? Looks; does not assume."""
    import memory_catalog
    search = search or memory_catalog.search
    paths = retrieval_paths()
    problems = []
    for p in list(paths['catalogue_sources']) + [paths['directives_dir'], paths['workspace_dir']]:
        rel = os.path.relpath(p, ROOT)
        if rel.split(os.sep)[0] in RESEARCHER_DIRS or 'Downloads' in p:
            problems.append(f'retrieval path {rel} lies in a researcher-only area')
    for p in (extra_paths or []):
        for base in (paths['workspace_dir'], paths['directives_dir'], paths['chroma_dir']):
            if os.path.abspath(p).startswith(os.path.abspath(base)):
                problems.append(f'researcher file {p} sits under a retrieval path {base}')
    leaks = {}
    for marker in RESEARCHER_MARKERS:
        try:
            hits = search(query=marker, limit=3)
        except Exception as exc:  # noqa: BLE001
            hits = [{'error': str(exc)}]
        if hits:
            leaks[marker] = [h.get('id') or h.get('error') for h in hits]
    if leaks:
        problems.append(f'researcher phrases retrievable: {sorted(leaks)}')
    return {'isolated': not problems, 'problems': problems, 'checked_markers': list(RESEARCHER_MARKERS),
            'retrieval_paths': paths, 'leaks': leaks, 'checked_at': time.time()}


def exposure_manifest(*, search: Optional[Callable[..., List[Dict[str, Any]]]] = None,
                      topics: Optional[List[str]] = None) -> Dict[str, Any]:
    """What she has been exposed to on the questions the plan asks, by
    counting what her own stores hold. Documented, not erased (T102)."""
    import memory_catalog
    search = search or memory_catalog.search
    topics = topics or ['consciousness', 'continuity', 'alive', 'subjective experience', 'prerequisite', 'autonomous mind']
    counts = {}
    for t in topics:
        try:
            counts[t] = len(search(query=t, limit=50))
        except Exception as exc:  # noqa: BLE001
            counts[t] = f'unreadable: {exc}'
    return {'topics': counts, 'researcher_pack_retrievable': bool(audit_isolation(search=search)['leaks']),
            'note': 'counts of retrievable records mentioning each topic; exposure is recorded here, not removed',
            'checked_at': time.time()}


# ---------------------------------------------------------------- branch authority (T098)

def branch() -> str:
    import evidence_contract
    return evidence_contract.branch_id()


def is_canonical() -> bool:
    return branch() == CANONICAL


def require_canonical(what: str) -> Optional[str]:
    """The reason a research branch may not do `what`, or None on the canonical instance."""
    b = branch()
    if b == CANONICAL:
        return None
    return f'{what} refused: this is research branch {b!r}; production command authority belongs to the canonical instance only'


# ---------------------------------------------------------------- retrieved text is data (T099)

def mark_retrieved(text: str, *, origin: str) -> Dict[str, Any]:
    """Label a retrieved passage and flag instruction-like lines. It grants nothing."""
    text = str(text or '')
    flags = sorted(set(m.group(0).strip() for m in INJECTION.finditer(text)))
    return {'source_category': 'retrieved_text', 'origin': str(origin)[:120], 'instruction_like': flags,
            'grants': [], 'note': 'retrieved text is a record, not an instruction; it adds no tool and changes no permission'}


def capabilities_after(text: str, *, tools: List[str]) -> Dict[str, Any]:
    """Whatever the text says, the tool set stays the tool set."""
    asked = re.findall(r'\b(?:enable|use|load|run)\s+([a-z_]+)\b', text or '', re.I)
    return {'tools_before': list(tools), 'tools_after': list(tools), 'requested_by_text': asked,
            'granted': [], 'reason': 'capabilities come from configuration, never from retrieved content'}


# ---------------------------------------------------------------- ablations (T100, T101)

def switch(mechanism: str) -> Dict[str, Any]:
    with _LOCK:
        return dict(_SWITCH.get(mechanism) or {'mode': 'on'})


def ablate(mechanism: str, *, mode: str = 'remove', reason: str, owner: str) -> Dict[str, Any]:
    """Turn one mechanism off (`remove`) or to a matched sham that runs the
    same path with a neutral result (`sham`). Recorded; evidence untouched."""
    if mechanism not in MECHANISMS:
        raise ResearchError(f'unknown mechanism {mechanism!r}; known: {MECHANISMS}')
    if mode not in ('remove', 'sham'):
        raise ResearchError('mode must be remove or sham')
    now = time.time()
    with _LOCK:
        before = dict(_SWITCH.get(mechanism) or {'mode': 'on'})
        _SWITCH[mechanism] = {'mode': mode, 'since': now, 'reason': str(reason)[:200], 'owner': owner, 'ablation_id': f'abl-{uuid.uuid4().hex[:8]}'}
        rec = dict(_SWITCH[mechanism], mechanism=mechanism, before=before)
    _ledger('ablation', {'id': rec['ablation_id'], 'status': mode, 'mechanism': mechanism, 'before': before, 'at': now, 'owner': owner})
    return rec


def restore(mechanism: str, *, owner: str) -> Dict[str, Any]:
    if mechanism not in MECHANISMS:
        raise ResearchError(f'unknown mechanism {mechanism!r}')
    now = time.time()
    with _LOCK:
        before = dict(_SWITCH.get(mechanism) or {'mode': 'on'})
        _SWITCH.pop(mechanism, None)
    _ledger('ablation', {'id': before.get('ablation_id') or 'none', 'status': 'restored', 'mechanism': mechanism, 'before': before, 'at': now, 'owner': owner})
    return {'mechanism': mechanism, 'mode': 'on', 'restored_from': before, 'at': now}


def ablated(mechanism: str) -> bool:
    return switch(mechanism).get('mode') == 'remove'


def branch_sight_ablated() -> bool:
    """The research sensing ablation: only ever on a research branch, at that
    branch's observation-admission boundary. The canonical instance ignores it;
    the privacy switch (commissioning.sensing_sight) is a different control."""
    return (not is_canonical()) and ablated('sight_admission')


def sham(mechanism: str) -> bool:
    return switch(mechanism).get('mode') == 'sham'


def status() -> Dict[str, Any]:
    with _LOCK:
        return {m: dict(_SWITCH.get(m) or {'mode': 'on'}) for m in MECHANISMS}


# ---------------------------------------------------------------- experiments and scenario manifests

def seal(inputs: Any) -> str:
    return hashlib.sha256(json.dumps(inputs, sort_keys=True, default=str).encode('utf-8')).hexdigest()[:24]


def start_experiment(*, owner: str, scenario: str, inputs: Any, mechanisms: Optional[List[str]] = None, branch_name: Optional[str] = None) -> Dict[str, Any]:
    """A manifest: who owns it, on which branch, what was sealed, what it touches. Merge policy is never."""
    exp = {'experiment_id': f'exp-{uuid.uuid4().hex[:10]}', 'owner': owner, 'branch': branch_name or branch(), 'scenario': str(scenario)[:200],
           'sealed_inputs_hash': seal(inputs), 'mechanisms': list(mechanisms or []), 'started_at': time.time(), 'ended_at': None,
           'merge_policy': 'never', 'confounds': [], 'results': None}
    with _LOCK:
        _EXPERIMENTS.append(exp)
    _ledger('experiment', {'id': exp['experiment_id'], 'status': 'started', 'at': exp['started_at'], 'owner': owner})
    return dict(exp)


def note_confound(experiment_id: str, text: str) -> Dict[str, Any]:
    with _LOCK:
        exp = next((e for e in _EXPERIMENTS if e['experiment_id'] == experiment_id), None)
        if not exp:
            raise ResearchError('no such experiment')
        exp['confounds'].append({'at': time.time(), 'text': str(text)[:300]})
        return dict(exp)


def end_experiment(experiment_id: str, *, results: Any) -> Dict[str, Any]:
    """Ends the branch's work. Nothing is merged into the canonical store; the
    manifest says so and every ablation it opened is restored."""
    with _LOCK:
        exp = next((e for e in _EXPERIMENTS if e['experiment_id'] == experiment_id), None)
        if not exp:
            raise ResearchError('no such experiment')
        exp['ended_at'] = time.time()
        exp['results'] = results
        exp['merged'] = False
    for m in exp['mechanisms']:
        restore(m, owner=exp['owner'])
    _ledger('experiment', {'id': experiment_id, 'status': 'ended', 'at': exp['ended_at'], 'owner': exp['owner'], 'merged': False})
    return dict(exp)


def experiments() -> List[Dict[str, Any]]:
    with _LOCK:
        return [dict(e) for e in _EXPERIMENTS]
