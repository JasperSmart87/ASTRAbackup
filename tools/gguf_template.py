"""Read the chat template and special tokens OUT of a GGUF file.

The tags a model was trained on are not a rumor -- they ship inside
the weights file as metadata (tokenizer.chat_template et al). This
prints the ground truth for the exact file her mouth runs.

  python tools/gguf_template.py <path.gguf>
"""
from __future__ import annotations

import struct
import sys

_SIMPLE = {0: ("B", 1), 1: ("b", 1), 2: ("H", 2), 3: ("h", 2),
           4: ("I", 4), 5: ("i", 4), 6: ("f", 4), 7: ("?", 1),
           10: ("Q", 8), 11: ("q", 8), 12: ("d", 8)}


def _read_str(fh) -> str:
    n = struct.unpack("<Q", fh.read(8))[0]
    return fh.read(n).decode("utf-8", errors="replace")


def _read_val(fh, t):
    if t in _SIMPLE:
        fmt, size = _SIMPLE[t]
        return struct.unpack("<" + fmt, fh.read(size))[0]
    if t == 8:
        return _read_str(fh)
    if t == 9:  # array
        et = struct.unpack("<I", fh.read(4))[0]
        n = struct.unpack("<Q", fh.read(8))[0]
        return [_read_val(fh, et) for _ in range(n)]
    raise ValueError(f"unknown gguf type {t}")


def read_metadata(path: str) -> dict:
    with open(path, "rb") as fh:
        assert fh.read(4) == b"GGUF", "not a GGUF file"
        ver = struct.unpack("<I", fh.read(4))[0]
        assert ver in (2, 3), f"gguf v{ver} unsupported"
        _tensors = struct.unpack("<Q", fh.read(8))[0]
        n_kv = struct.unpack("<Q", fh.read(8))[0]
        out = {}
        for _ in range(n_kv):
            key = _read_str(fh)
            t = struct.unpack("<I", fh.read(4))[0]
            out[key] = _read_val(fh, t)
        return out


def main() -> int:
    path = sys.argv[1]
    md = read_metadata(path)
    print("== file:", path.rsplit("/", 1)[-1].rsplit(chr(92), 1)[-1])
    for k in sorted(md):
        if k.startswith("tokenizer.") and "tokens" not in k \
                and k != "tokenizer.chat_template":
            print(f"{k} = {md[k]!r}")
    toks = md.get("tokenizer.ggml.tokens") or []
    specials = [t for t in toks if isinstance(t, str)
                and t.startswith("<|") and t.endswith("|>")]
    print(f"== special tokens ({len(specials)}):")
    for t in specials[:40]:
        print("  ", t)
    tpl = md.get("tokenizer.chat_template", "")
    print(f"== chat template ({len(tpl)} chars):")
    print(tpl)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
