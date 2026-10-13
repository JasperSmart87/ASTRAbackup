"""python -m astra_voice --check

--run starts the combined text/voice bridge. Joining still requires an owner
account's !voice join command. --check never connects or starts a call.
"""
from __future__ import annotations

import sys
from typing import Optional, Sequence

from . import __version__

USAGE = (
    "astra_voice {v}\n"
    "  python -m astra_voice --check     what is ready and what is not (exit 0 = all yes)\n"
    "  python -m astra_voice --version\n"
    "  python -m astra_voice --run       combined bridge; owner-controlled voice joins\n"
).format(v=__version__)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--check" in args:
        from .check import check  # noqa: PLC0415 -- the check imports the heavy libraries; usage and --version must not
        return check(args)
    if "--version" in args:
        sys.stdout.write("astra_voice {}\n".format(__version__))
        return 0
    if args == ["--run"]:
        from .runtime import run
        return run()
    sys.stdout.write(USAGE)
    return 2


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    raise SystemExit(main())
