"""sitecustomize for Python processes started by Astra's app while ASTRA_NO_LMSTUDIO=1 (selfmap_r26, Wren, 3 Nov 2026).

no_lmstudio.install() puts this folder first on PYTHONPATH in the app's environment, so every child Python process
it starts runs this at start-up: connections to port 1234 (LM Studio) are refused there too, before a byte is sent.
Switch not exactly "1": nothing happens. Never raises; a failure is one line on stderr.
"""
import os

if os.environ.get("ASTRA_NO_LMSTUDIO", "0") == "1":
    try:
        import importlib.util as _ilu
        _root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        _spec = _ilu.spec_from_file_location("_astra_no_lmstudio_child", os.path.join(_root, "no_lmstudio.py"))
        _mod = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_mod)
        _mod.install(quiet=True, children=True)
    except Exception as _e:  # noqa: BLE001
        import sys
        sys.stderr.write("[no_lmstudio] child guard not installed: %s: %s\n" % (type(_e).__name__, _e))
