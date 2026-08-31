"""Hotfixes from Astra Log + 20260803-1344 video."""
from __future__ import annotations

import py_compile
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def patch_topology() -> None:
    p = ROOT / "astra_tools" / "topology.py"
    t = p.read_text(encoding="utf-8")
    old = (
        "def b0_curve(points: np.ndarray, radii: int = 12) -> list:\n"
        '    """Components vs radius curve (coarse)."""\n'
        "    pts = np.asarray(points, dtype=float)\n"
        "    if len(pts) < 2:\n"
        "        return [(0.0, len(pts))]\n"
        "    dmat = _pairwise_min_dist(pts)"
    )
    new = (
        "def b0_curve(points: np.ndarray, radii: int = 12, max_points: int = 350) -> list:\n"
        '    """Components vs radius curve (coarse).\n'
        "\n"
        "    HOTFIX 2026-08-03: subsample large clouds. Full 9000x9000 pairwise\n"
        "    hung EXPERIMENT past 60s (log: family_switch_b0_s44 timeout).\n"
        '    """\n'
        "    pts = np.asarray(points, dtype=float)\n"
        "    if len(pts) < 2:\n"
        "        return [(0.0, len(pts))]\n"
        "    if len(pts) > max_points:\n"
        "        rng = np.random.default_rng(0)\n"
        "        idx = rng.choice(len(pts), size=max_points, replace=False)\n"
        "        pts = pts[idx]\n"
        "    dmat = _pairwise_min_dist(pts)"
    )
    if old not in t:
        raise SystemExit("b0_curve block not found")
    p.write_text(t.replace(old, new, 1), encoding="utf-8")
    shutil.copy2(p, ROOT / "astra_workspace" / "astra_tools" / "topology.py")
    print("OK topology + workspace sync")


def patch_novel_queue() -> None:
    p = ROOT / "novel_queue.py"
    t = p.read_text(encoding="utf-8")
    old = (
        "    return (\n"
        '        f"EXPERIMENT: family_switch_b0_s{s} | from astra_tools.fractals import sierpinski; "\n'
        '        f"from astra_tools.topology import dominant_b0, b0_curve; "\n'
        '        f"pts = sierpinski(9000, seed={s}); b0 = dominant_b0(pts); "\n'
        '        f"curve = b0_curve(pts, radii=8); "\n'
        "        f'print(f\"family_switch b0={{b0}} curve0={{curve[0] if curve else None}} '\n"
        "        f'curveN={{curve[-1] if curve else None}} seed={s} n={{len(pts)}}\")'\n"
        "    )"
    )
    new = (
        "    # HOTFIX 2026-08-03: n=2500 + capped curve (was 9000 → 60s timeout).\n"
        "    return (\n"
        '        f"EXPERIMENT: family_switch_b0_s{s} | from astra_tools.fractals import sierpinski; "\n'
        '        f"from astra_tools.topology import dominant_b0, b0_curve; "\n'
        '        f"pts = sierpinski(2500, seed={s}); b0 = dominant_b0(pts); "\n'
        '        f"curve = b0_curve(pts, radii=6); "\n'
        "        f'print(f\"family_switch b0={{b0}} curve0={{curve[0] if curve else None}} '\n"
        "        f'curveN={{curve[-1] if curve else None}} seed={s} n={{len(pts)}}\")'\n"
        "    )"
    )
    if old not in t:
        raise SystemExit("family_switch block not found")
    p.write_text(t.replace(old, new, 1), encoding="utf-8")
    print("OK novel_queue")


def patch_gait_arms() -> None:
    p = ROOT / "static" / "js" / "astra_vrm_gait.mjs"
    t = p.read_text(encoding="utf-8")
    old = (
        "  const rightRaise = rua && Math.abs(rua.z ?? HANG_LIB) < 0.55 && Math.abs(rua.x ?? 0) > 0.7;\n"
        "  const leftRaise = lua && Math.abs(lua.z ?? HANG_LIB) < 0.55 && Math.abs(lua.x ?? 0) > 0.7;\n"
        "  // High five / wave: z near 0 and large |x|\n"
        "  const rightHigh = rua && Math.abs(rua.z ?? HANG_LIB) < 0.25 && Math.abs(rua.x ?? 0) > 1.2;"
    )
    new = (
        "  // HOTFIX 2026-08-03 video: bow/fistBump/point read as rest — raise gate\n"
        "  // required |z|<0.55 (fistBump z=0.55 failed); large |x| is forward raise.\n"
        "  const rightRaise = !!(rua && (\n"
        "    (Math.abs(rua.z ?? HANG_LIB) < 0.75 && Math.abs(rua.x ?? 0) > 0.55) ||\n"
        "    (Math.abs(rua.x ?? 0) > 0.85)\n"
        "  ));\n"
        "  const leftRaise = !!(lua && (\n"
        "    (Math.abs(lua.z ?? HANG_LIB) < 0.75 && Math.abs(lua.x ?? 0) > 0.55) ||\n"
        "    (Math.abs(lua.x ?? 0) > 0.85)\n"
        "  ));\n"
        "  // High five / wave: z near 0 and large |x|\n"
        "  const rightHigh = rua && Math.abs(rua.z ?? HANG_LIB) < 0.3 && Math.abs(rua.x ?? 0) > 1.15;"
    )
    if old not in t:
        raise SystemExit("raise detect not found")
    t = t.replace(old, new, 1)
    old2 = (
        "      } else {\n"
        "        // Idle-ish: small unhang only\n"
        "        const unhang = Math.max(0, HANG_LIB - Math.abs(lz));\n"
        "        rig.pose(key, -lx * 0.5 + unhang * 0.2, side * unhang * 0.35 + ly * 0.2, ly * 0.35);\n"
        "      }"
    )
    new2 = (
        "      } else {\n"
        "        // Forward / social arms (bow, offer, listen) — keep lib.x swing.\n"
        "        const unhang = Math.max(0, HANG_LIB - Math.abs(lz));\n"
        "        const swing = -lx * 0.95 + unhang * 0.15;\n"
        "        const roll = side * (unhang * 0.25 + Math.max(0, Math.abs(lz) - HANG_LIB * 0.5) * 0.2) + ly * 0.15;\n"
        "        rig.pose(key, swing, roll, ly * 0.4);\n"
        "      }"
    )
    if old2 not in t:
        raise SystemExit("arm else not found")
    p.write_text(t.replace(old2, new2, 1), encoding="utf-8")
    print("OK gait arms")


def patch_sit() -> None:
    p = ROOT / "static" / "js" / "astra_vrm_poses.mjs"
    t = p.read_text(encoding="utf-8")
    old = (
        "  sit: {\n"
        '    id: "sit",\n'
        '    label: "Sit",\n'
        '    group: "ground",\n'
        "    walkBlend: 0,\n"
        "    // Library sign (Rig: swing=-lib.x): upperLeg.x negative → thighs forward.\n"
        "    // rootY: recording 1104 sat correctly shaped but floated ~0.3 m above floor\n"
        "    // (footOffsetY≈0.96 + rootY). Deeper root plants heels on the grid.\n"
        "    rootY: -0.62,"
    )
    new = (
        "  sit: {\n"
        '    id: "sit",\n'
        '    label: "Sit",\n'
        '    group: "ground",\n'
        "    walkBlend: 0,\n"
        "    // Library sign (Rig: swing=-lib.x): upperLeg.x negative → thighs forward.\n"
        "    // HOTFIX 2026-08-03 video: -0.62 sank avatar / lost camera framing.\n"
        "    rootY: -0.52,"
    )
    if old not in t:
        # already patched?
        if "HOTFIX 2026-08-03 video: -0.62" in t:
            print("sit already patched")
            return
        raise SystemExit("sit block not found")
    p.write_text(t.replace(old, new, 1), encoding="utf-8")
    print("OK sit rootY")


def smoke_topology() -> None:
    import os
    import sys
    import time

    sys.path.insert(0, str(ROOT))
    from astra_tools.fractals import sierpinski
    from astra_tools.topology import b0_curve, dominant_b0

    pts = sierpinski(9000, seed=44)
    t0 = time.time()
    b0 = dominant_b0(pts)
    t1 = time.time()
    curve = b0_curve(pts, radii=8)
    t2 = time.time()
    print(f"smoke b0={b0} in {t1-t0:.2f}s curve in {t2-t1:.2f}s len={len(curve)}")
    if t2 - t0 > 15:
        raise SystemExit("topology still too slow")


def main() -> None:
    import os

    os.chdir(ROOT)
    patch_topology()
    patch_novel_queue()
    patch_gait_arms()
    patch_sit()
    py_compile.compile(str(ROOT / "astra_tools" / "topology.py"), doraise=True)
    py_compile.compile(str(ROOT / "novel_queue.py"), doraise=True)
    smoke_topology()
    print("ALL VIDEO+LOG HOTFIXES OK")


if __name__ == "__main__":
    main()
