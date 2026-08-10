"""
app.py (v4) — dashboard entry point with the v4 cognitive core active.

Run from the csm folder (same venv as before):

    python astra_v4/app.py

This reuses the root app.py wholesale — same Flask routes, same dashboard,
same voice threads, same Glass Mind — and root main.build_astra() for the
organism. The ONLY difference is that activate_v4() rebinds the cognitive law
after the build. Root files are not modified; running the old `python app.py`
still gives you the unmodified v3 behaviour (that's the backup).
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import astra_v4  # noqa: F401  (path bootstrap)
from astra_v4.activate import activate_v4

import app as base_app          # the root dashboard module (routes defined on import)
from config import CONFIG
from log import get_logger

log = get_logger("V4-APP")


def main() -> None:
    # Quiet the werkzeug access log exactly as the root entry point does.
    import logging as _logging
    if not os.environ.get("ASTRA_HTTP_LOG"):
        _logging.getLogger("werkzeug").setLevel(_logging.WARNING)

    parts = base_app._ensure_astra()      # builds the full v3-Omega organism once
    activate_v4(parts)                    # then rebind the law
    base_app.start_background_services()  # dream watcher + audio loops

    log.banner(f"ASTRA v4 DASHBOARD ONLINE - http://{CONFIG.web.host}:{CONFIG.web.port}")
    base_app.app.run(host=CONFIG.web.host, port=CONFIG.web.port,
                     debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
