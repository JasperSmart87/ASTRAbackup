"""Isolated, silent Piper latency probe; never writes Astra's voice output."""

from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from config import CONFIG
from mouth import AstraMouth
import piper_runtime


def timed(fn):
    start = time.perf_counter()
    result = fn()
    return round((time.perf_counter() - start) * 1000), result


mouth = AstraMouth(CONFIG.voice.piper_bin)
command = mouth._base_cmd()
text = "I noticed the picture change. I will watch what happens next."
print({"piper": command[0], "exists": Path(command[0]).exists(),
       "resident_supported": piper_runtime.supports(command)})
if not Path(command[0]).exists():
    raise SystemExit(1)

with tempfile.TemporaryDirectory(prefix="astra-piper-probe-") as temp:
    root = Path(temp)
    if piper_runtime.supports(command):
        warm_ms, _ = timed(lambda: piper_runtime.warm(command))
        render_ms = []
        for i in range(2):
            target = root / f"resident-{i}.wav"
            ms, result = timed(lambda: piper_runtime.render(command, text, target))
            render_ms.append(ms)
            assert result and target.stat().st_size > 44
        print({"warm_ms": warm_ms, "resident_render_ms": render_ms})

    cli_ms = []
    for i in range(2):
        target = root / f"cli-{i}.wav"
        ms, process = timed(lambda: subprocess.run(
            command + ["--output_file", str(target)],
            input=text.encode("utf-8"), capture_output=True, timeout=30,
        ))
        cli_ms.append(ms)
        assert process.returncode == 0 and target.stat().st_size > 44
    print({"cli_render_ms": cli_ms})
