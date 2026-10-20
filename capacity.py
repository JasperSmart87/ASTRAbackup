"""Context capacity, read-only (2026-09-16, Jasper's approval).

Three numbers that are not the same thing, kept apart and each with its
provenance:

  application_budget   what her request planner enforces (ASTRA_WORKING_CONTEXT)
  active_context       what the loaded inference instance itself reports, if the
                       backend exposes one; unknown otherwise, never filled in
                       from the other two
  model_supported      what the model's own metadata declares (config.json)

Inspects only what already exists: the environment, the model's config file on
disk, the in-process instance if one is loaded, LM Studio's model list in server
mode. It never loads a model, issues a generation, resizes a context or changes
a setting.
"""
import json
import os
import time
from pathlib import Path


def _int(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        v = int(value)
        if isinstance(value, float) and value != v:
            return None
        return v if v > 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def _mode():
    return (os.environ.get('ASTRA_LLM_MODE') or 'api').strip().lower()


def _model_dir():
    p = (os.environ.get('ASTRA_ARCHITECT_MODEL_PATH') or '').strip()
    if p:
        return Path(p)
    try:
        import config as _cfg  # noqa: PLC0415
        candidate = getattr(getattr(_cfg, 'CONFIG', None), 'llm', None)
        path = getattr(candidate, 'local_model_path', None) or getattr(candidate, 'model_path', None)
        if path:
            return Path(str(path))
    except Exception:  # noqa: BLE001
        pass
    return None


def model_supported(model_dir=None):
    """The model's declared limits from its config.json on disk; None when unreadable."""
    d = Path(model_dir) if model_dir else _model_dir()
    out = {'tokens': None, 'original_tokens': None, 'source': 'config.json max_position_embeddings', 'path': str(d) if d else None}
    if not d:
        out['status'] = 'unknown: no model path'
        return out
    try:
        cfg = json.loads((d / 'config.json').read_text(encoding='utf-8'))
    except Exception as exc:  # noqa: BLE001
        out['status'] = f'unknown: config.json not readable ({type(exc).__name__})'
        return out
    if not isinstance(cfg, dict):
        out['status'] = 'unknown: config.json is not an object'
        return out
    text = (cfg.get('text_config') if isinstance(cfg.get('text_config'), dict) else cfg)
    out['tokens'] = _int(text.get('max_position_embeddings')) or _int(cfg.get('max_position_embeddings'))
    rope = text.get('rope_scaling') if isinstance(text.get('rope_scaling'), dict) else {}
    out['original_tokens'] = _int(rope.get('original_max_position_embeddings')) or _int(text.get('original_max_position_embeddings'))
    out['status'] = 'reported' if out['tokens'] else 'unknown: not declared'
    return out


def active_context():
    """What the loaded inference instance reports for itself. Unknown stays unknown."""
    mode = _mode()
    if mode == 'local':
        loaded = None
        try:
            import local_architect as _la  # noqa: PLC0415
            inst = getattr(getattr(_la, 'LocalArchitect', None), '_instance', None)
            loaded = bool(inst is not None and getattr(inst, '_model', None) is not None)
        except Exception:  # noqa: BLE001
            loaded = None
        return {'tokens': None, 'status': 'unknown',
                'backend': 'in-process transformers (CUDA)', 'loaded': loaded,
                'note': ('the in-process instance has no separate context setting of its own; its window is the model\'s '
                         'declared limit and the application budget bounds every generation. Not filled in from either.')}
    try:
        import llm as _llm  # noqa: PLC0415
        base = ''
        try:
            import config as _cfg  # noqa: PLC0415
            base = str(getattr(getattr(_cfg.CONFIG, 'llm', None), 'base_url', '') or '')
        except Exception:  # noqa: BLE001
            base = ''
        loaded_ctx, max_ctx = _llm._loaded_context(base)
        loaded_tokens = _int(loaded_ctx)
        import model_server as _ms  # noqa: PLC0415
        if _ms.owns(base):
            backend, src = 'own llama-server', '/props default_generation_settings.n_ctx'
        else:
            backend, src = 'LM Studio', '/api/v0/models loaded_context_length'
        if loaded_tokens is not None:
            return {'tokens': loaded_tokens, 'status': 'reported', 'backend': backend, 'source': src,
                    'backend_max_context': _int(max_ctx), 'loaded': True}
        return {'tokens': None, 'status': 'unknown: no loaded model reported', 'backend': backend, 'source': src.split(' ')[0], 'loaded': False}
    except Exception as exc:  # noqa: BLE001
        return {'tokens': None, 'status': f'unknown: {type(exc).__name__}', 'backend': 'LM Studio'}


def report(now=None):
    import token_account as _ta  # noqa: PLC0415
    now = time.time() if now is None else now
    return {
        'application_budget': {'tokens': int(_ta.WORKING), 'source': 'ASTRA_WORKING_CONTEXT (config.working_context, token_account.WORKING)',
                               'local_margin': _int(os.environ.get('ASTRA_LOCAL_BUDGET_MARGIN', '256')) or 256,
                               'reserve_min': int(_ta.RESERVE_MIN)},
        'active_context': active_context(),
        'model_supported': model_supported(),
        'provenance': {'mode': _mode(), 'model_path': str(_model_dir()) if _model_dir() else None,
                       'recorded_at': now, 'method': 'read-only inspection; nothing loaded, probed, resized or reconfigured'},
    }


def line(rep=None):
    """One log line."""
    r = rep or report()
    a, m = r['active_context'], r['model_supported']
    return (f"[CAPACITY] application budget {r['application_budget']['tokens']} (margin {r['application_budget']['local_margin']}); "
            f"active context {a.get('tokens') if a.get('tokens') else 'unknown'} ({a.get('backend')}, loaded={a.get('loaded')}); "
            f"model-supported {m.get('tokens') if m.get('tokens') else 'unknown'}"
            f"{' (original ' + str(m['original_tokens']) + ')' if m.get('original_tokens') else ''}; mode {r['provenance']['mode']}")
