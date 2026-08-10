#!/usr/bin/env python3
"""Port Mixamo TS helpers from workspace import 45z into static/js ESM."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "runs" / "workspace_import_45z" / "src" / "lib"
OUT = ROOT / "static" / "js"


def strip_ts(src: str) -> str:
    lines = []
    for line in src.splitlines():
        if re.match(r"^\s*import\s+type\s+", line):
            continue
        lines.append(line)
    s = "\n".join(lines)
    s = re.sub(r":\s*Record<[^>]+>", "", s)
    s = re.sub(r":\s*VRMHumanBoneName\b", "", s)
    s = re.sub(r":\s*VRM\b", "", s)
    s = re.sub(r":\s*string\s*\|\s*null", "", s)
    s = re.sub(r":\s*string\b", "", s)
    s = re.sub(r":\s*number\b", "", s)
    s = re.sub(r":\s*boolean\b", "", s)
    s = re.sub(r":\s*THREE\.[A-Za-z]+", "", s)
    s = re.sub(r"as\s+const", "", s)
    s = re.sub(r"as\s+VRMHumanBoneName", "", s)
    s = re.sub(r"as\s+THREE\.[A-Za-z]+", "", s)
    s = re.sub(r"export\s+type\s+[^=]+=.*?;", "", s, flags=re.S)
    s = re.sub(r"export\s+interface\s+\w+\s*\{[^}]*\}", "", s, flags=re.S)
    s = re.sub(r"interface\s+\w+\s*\{[^}]*\}", "", s, flags=re.S)
    s = s.replace('from "three"', 'from "/static/js/vendor/three.module.min.js"')
    s = s.replace(
        'from "three/examples/jsm/loaders/FBXLoader.js"',
        'from "/static/js/vendor/jsm/loaders/FBXLoader.js"',
    )
    s = s.replace(
        'from "@/lib/mixamo-vrm-rig-map"',
        'from "/static/js/astra_mixamo_vrm_rig_map.mjs"',
    )
    s = re.sub(r'import\s+type\s+\{[^}]+\}\s+from\s+[^;]+;', "", s)
    s = re.sub(r'import\s+\{\s*type\s+[^}]+\}\s+from\s+[^;]+;', "", s)
    # drop broken three-vrm type import if any remain
    s = re.sub(
        r'import\s+\{[^}]*\}\s+from\s+"@pixiv/three-vrm";',
        "",
        s,
    )
    return s


def main() -> None:
    pairs = [
        ("mixamo-vrm-rig-map.ts", "astra_mixamo_vrm_rig_map.mjs"),
        ("load-mixamo-animation.ts", "astra_load_mixamo_animation.mjs"),
    ]
    for name, outn in pairs:
        raw = (SRC / name).read_text(encoding="utf-8")
        text = strip_ts(raw)
        header = (
            f"/**\n * Ported from workspace import 45z ({name}).\n"
            " * Mixamo FBX → VRM retarget helpers for future clip layer.\n"
            " * Types stripped for ESM. Source of truth also in TAKEAWAYS/.\n */\n"
        )
        path = OUT / outn
        path.write_text(header + text + "\n", encoding="utf-8")
        print("wrote", path, path.stat().st_size)


if __name__ == "__main__":
    main()
