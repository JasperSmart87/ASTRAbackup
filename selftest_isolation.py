"""selftest_isolation.py - ASTRA_TEST_ISOLATION (default 1; 0 = as before).

Tool selftests and the self-eval pytest pass run as child processes. Before
this batch a tool selftest ran with its working directory at her repo root,
so a selftest that saves to a relative path wrote into her tree (menger_sponge
selftest: np.save to data/ -> the six data/sponge files), and every child
inherited her live log path.

selftest_env(default_cwd) gives subprocess.run keyword arguments:
  cwd   a fresh temp folder (removed afterwards); keep_cwd=True keeps
        default_cwd (the pytest pass: her pytest.ini/conftest live at the root)
  env   her environment plus ASTRA_IN_SELF_EVAL=1 and ASTRA_LOG_FILE pointing at
        a temp log, so log.py never opens logs/astra.log in the child.
With the switch at 0 it yields {"cwd": default_cwd} - exactly the old call.
"""
from __future__ import annotations

import contextlib
import os
import shutil
import tempfile


def on() -> bool:
    return os.environ.get("ASTRA_TEST_ISOLATION", "1") != "0"


@contextlib.contextmanager
def selftest_env(default_cwd: str, keep_cwd: bool = False, label: str = "selftest"):
    if not on():
        yield {"cwd": default_cwd}
        return
    work = tempfile.mkdtemp(prefix=f"astra_{label}_")
    env = dict(os.environ)
    env["ASTRA_IN_SELF_EVAL"] = "1"
    env["ASTRA_LOG_FILE"] = os.path.join(work, f"astra_{label}.log")
    try:
        yield {"cwd": default_cwd if keep_cwd else work, "env": env}
    finally:
        shutil.rmtree(work, ignore_errors=True)
