"""ASTRA_RESULT_OUTCOME: a tool that returns without an exception but says in its own result that it did not
succeed (ok, ran, saved or success is False) is recorded as failed, with the tool's own words as the error.
Before, every returned result was recorded as success=True, so her reply could claim a failed action worked."""

_FLAGS = ('ok', 'ran', 'saved', 'success')
_WORDS = ('fact', 'refused', 'error', 'reason', 'message')


def failed(result):
    if not isinstance(result, dict):
        return None
    if not any(result.get(k) is False for k in _FLAGS):
        return None
    for k in _WORDS:
        v = result.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()[:300]
    import os
    if os.environ.get('ASTRA_RESULT_OUTCOME_DETAIL', '0').strip() == '1':   # run_python: the traceback is in result.output
        for k in ('output', 'stderr', 'traceback', 'detail'):
            v = result.get(k)
            if isinstance(v, str) and v.strip():
                return ('The tool said this did not succeed: ' + v.strip()[-300:])[:340]
    return 'The tool said this did not succeed.'
