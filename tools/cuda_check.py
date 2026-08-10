"""Quick CUDA health check for the ASTRA project venv.

Run:
  .venv\\Scripts\\python.exe -m tools.cuda_check

Exit 0 if CUDA works; exit 1 if not.
"""
from __future__ import annotations

import sys


def main() -> int:
    print(f"python: {sys.executable}")
    try:
        import torch
    except Exception as e:
        print(f"FAIL: torch import: {type(e).__name__}: {e}")
        return 1
    print(f"torch: {torch.__version__}")
    print(f"cuda_built: {torch.version.cuda}")
    print(f"cuda_available: {torch.cuda.is_available()}")
    if not torch.cuda.is_available():
        if "+cpu" in str(torch.__version__) or torch.version.cuda is None:
            print(
                "HINT: CPU-only torch. Use .venv\\Scripts\\python.exe "
                "(project venv has torch+cu124), not system Python."
            )
        else:
            print("HINT: CUDA build present but GPU not visible. Check driver.")
        return 1
    name = torch.cuda.get_device_name(0)
    vram = torch.cuda.get_device_properties(0).total_memory / 1e9
    print(f"device: {name}")
    print(f"vram_gb: {vram:.2f}")
    try:
        x = torch.randn(512, 512, device="cuda")
        y = x @ x
        print(f"matmul_ok: {tuple(y.shape)} on {y.device}")
    except Exception as e:
        print(f"FAIL: cuda matmul: {type(e).__name__}: {e}")
        return 1
    print("OK: CUDA ready for adapter training.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
