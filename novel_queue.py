"""novel_queue.py — durable next-novel EXPERIMENT plan (AASI science ladder).

Problem (live 2026-08-02 overnight):
  Novelty correctly blocks already_measured, but after sierpinski/koch/mandel
  ladders fill, force returns empty and she re-emits measured EXPERIMENT
  forever (ADV=0, thrash-rotate into same basin).

This module:
  1. Holds a disk queue of EXPERIMENT commands that survive rotation + RECORD.
  2. Skips items whose name or body signature is already measured.
  3. After STALL_LIMIT already_measured cycles, emits a family-switch experiment
     (topology / theory-error) instead of empty string.

State file: tools/novel_queue.json
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Set
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io

_ROOT = os.path.dirname(os.path.abspath(__file__))
_STATE_PATH = os.path.join(_ROOT, "tools", "novel_queue.json")
STALL_LIMIT = 3

# Curriculum beyond fractal n-ladder. Each item must print a measurable number.
# Names must stay unique; body must include distinct params for signatures.
DEFAULT_CURRICULUM: List[Dict[str, str]] = [
    {
        "name": "mandel_iter20_s5",
        "cmd": (
            "EXPERIMENT: mandel_iter20_s5 | from astra_tools.fractals import mandelbrot, "
            "box_count_dimension; pts = mandelbrot(12000, seed=5, max_iter=20); "
            "dim = box_count_dimension(pts); "
            'print(f"mandel_box_dim={dim:.4f} max_iter=20 seed=5 n={len(pts)}")'
        ),
    },
    {
        "name": "mandel_iter40_s5",
        "cmd": (
            "EXPERIMENT: mandel_iter40_s5 | from astra_tools.fractals import mandelbrot, "
            "box_count_dimension; pts = mandelbrot(12000, seed=5, max_iter=40); "
            "dim = box_count_dimension(pts); "
            'print(f"mandel_box_dim={dim:.4f} max_iter=40 seed=5 n={len(pts)}")'
        ),
    },
    {
        "name": "mandel_iter80_s5",
        "cmd": (
            "EXPERIMENT: mandel_iter80_s5 | from astra_tools.fractals import mandelbrot, "
            "box_count_dimension; pts = mandelbrot(12000, seed=5, max_iter=80); "
            "dim = box_count_dimension(pts); "
            'print(f"mandel_box_dim={dim:.4f} max_iter=80 seed=5 n={len(pts)}")'
        ),
    },
    {
        "name": "sierp_seed7_n15000",
        "cmd": (
            "EXPERIMENT: sierp_seed7_n15000 | from astra_tools.fractals import sierpinski, "
            "box_count_dimension; pts = sierpinski(15000, seed=7); "
            "dim = box_count_dimension(pts); "
            'print(f"box_dim={dim:.4f} seed=7 n={len(pts)}")'
        ),
    },
    {
        "name": "sierp_seed13_n30000",
        "cmd": (
            "EXPERIMENT: sierp_seed13_n30000 | from astra_tools.fractals import sierpinski, "
            "box_count_dimension; pts = sierpinski(30000, seed=13); "
            "dim = box_count_dimension(pts); "
            'print(f"box_dim={dim:.4f} seed=13 n={len(pts)}")'
        ),
    },
    {
        "name": "theory_err_sierp_s11",
        "cmd": (
            "EXPERIMENT: theory_err_sierp_s11 | from astra_tools.fractals import sierpinski, "
            "box_count_dimension; import math; pts = sierpinski(25000, seed=11); "
            "d = box_count_dimension(pts); th = math.log(3) / math.log(2); "
            'print(f"est={d:.4f} theory={th:.4f} err={abs(d-th):.4f} seed=11")'
        ),
    },
    {
        "name": "theory_err_koch_o4",
        "cmd": (
            "EXPERIMENT: theory_err_koch_o4 | from astra_tools.fractals import koch_curve, "
            "box_count_dimension; import math; pts = koch_curve(4); "
            "d = box_count_dimension(pts); th = math.log(4) / math.log(3); "
            'print(f"est={d:.4f} theory={th:.4f} err={abs(d-th):.4f} order=4")'
        ),
    },
    {
        "name": "b0_sierp_s5_n8000",
        "cmd": (
            "EXPERIMENT: b0_sierp_s5_n8000 | from astra_tools.fractals import sierpinski; "
            "from astra_tools.topology import dominant_b0; "
            "pts = sierpinski(8000, seed=5); b0 = dominant_b0(pts); "
            'print(f"dominant_b0={b0} seed=5 n={len(pts)}")'
        ),
    },
    {
        "name": "b0_curve_sierp_s3",
        "cmd": (
            "EXPERIMENT: b0_curve_sierp_s3 | from astra_tools.fractals import sierpinski; "
            "from astra_tools.topology import b0_curve; "
            "pts = sierpinski(6000, seed=3); curve = b0_curve(pts, radii=10); "
            'print(f"b0_curve={curve} seed=3 n={len(pts)}")'
        ),
    },
    {
        "name": "betti_sierp_s9_n2000",
        "cmd": (
            "EXPERIMENT: betti_sierp_s9_n2000 | from astra_tools.fractals import sierpinski; "
            "from astra_tools.betti_calculator import compute_betti; "
            "pts = sierpinski(2000, seed=9); r = compute_betti(pts, max_dim=1); "
            'print(f"betti={r} seed=9 n={len(pts)}")'
        ),
    },
    {
        "name": "betti_koch_o3",
        "cmd": (
            "EXPERIMENT: betti_koch_o3 | from astra_tools.fractals import koch_curve; "
            "from astra_tools.betti_calculator import compute_betti; "
            "pts = koch_curve(3); r = compute_betti(pts, max_dim=1); "
            'print(f"betti={r} order=3 n={len(pts)}")'
        ),
    },
    {
        "name": "mandel_seed29_iter60",
        "cmd": (
            "EXPERIMENT: mandel_seed29_iter60 | from astra_tools.fractals import mandelbrot, "
            "box_count_dimension; pts = mandelbrot(10000, seed=29, max_iter=60); "
            "dim = box_count_dimension(pts); "
            'print(f"mandel_box_dim={dim:.4f} seed=29 max_iter=60 n={len(pts)}")'
        ),
    },
]


def _default_state() -> Dict[str, Any]:
    return {
        "queue": [dict(x) for x in DEFAULT_CURRICULUM],
        "done": [],
        "stall_count": 0,
        "last_stall_ts": 0.0,
        "last_force": "",
        "version": 1,
    }


def load_state() -> Dict[str, Any]:
    if not os.path.isfile(_STATE_PATH):
        st = _default_state()
        save_state(st)
        return st
    try:
        with open(_STATE_PATH, encoding="utf-8-sig") as f:
            st = json.load(f)
        if not isinstance(st, dict):
            raise ValueError("bad state")
        st.setdefault("queue", [])
        st.setdefault("done", [])
        st.setdefault("stall_count", 0)
        st.setdefault("last_stall_ts", 0.0)
        st.setdefault("last_force", "")
        # refill empty queue from curriculum (skip done names)
        if not st["queue"]:
            done_names = {str(x.get("name") or "").lower() for x in st.get("done") or []}
            for item in DEFAULT_CURRICULUM:
                if item["name"].lower() not in done_names:
                    st["queue"].append(dict(item))
            save_state(st)
        return st
    except Exception:
        st = _default_state()
        save_state(st)
        return st


def save_state(st: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(_STATE_PATH), exist_ok=True)
    tmp = _STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=2)
    _durable_replace(tmp, _STATE_PATH)


def _name_of_cmd(cmd: str) -> str:
    import re
    m = re.search(r"EXPERIMENT:\s*([^|\s]+)", str(cmd or ""), re.I)
    return (m.group(1).strip().lower() if m else "")


def _is_known(
    cmd: str,
    known_names: Set[str],
    known_sigs: Set[str],
    body_sig: Optional[Callable[[str], str]] = None,
) -> bool:
    nm = _name_of_cmd(cmd)
    if nm and nm in known_names:
        return True
    if any(nm and nm in kn for kn in known_names):
        return True
    if body_sig is not None:
        try:
            sig = body_sig(cmd)
            if sig and sig in known_sigs:
                return True
        except Exception:
            pass
    return False


def peek_novel(
    known_names: Optional[Set[str]] = None,
    known_sigs: Optional[Set[str]] = None,
    body_sig: Optional[Callable[[str], str]] = None,
) -> str:
    """Return next novel cmd without popping."""
    st = load_state()
    names = {str(x).lower() for x in (known_names or ())}
    sigs = {str(x) for x in (known_sigs or ())}
    for item in st.get("queue") or []:
        cmd = str(item.get("cmd") or "").strip()
        if not cmd.upper().startswith("EXPERIMENT:"):
            continue
        if _is_known(cmd, names, sigs, body_sig):
            continue
        return cmd
    return ""


def pop_novel(
    known_names: Optional[Set[str]] = None,
    known_sigs: Optional[Set[str]] = None,
    body_sig: Optional[Callable[[str], str]] = None,
) -> str:
    """Pop and return next novel EXPERIMENT; mark done."""
    st = load_state()
    names = {str(x).lower() for x in (known_names or ())}
    sigs = {str(x) for x in (known_sigs or ())}
    keep: List[Dict[str, str]] = []
    chosen = ""
    chosen_name = ""
    for item in st.get("queue") or []:
        cmd = str(item.get("cmd") or "").strip()
        nm = str(item.get("name") or _name_of_cmd(cmd))
        if chosen:
            keep.append(item)
            continue
        if not cmd.upper().startswith("EXPERIMENT:"):
            continue
        if _is_known(cmd, names, sigs, body_sig) or nm.lower() in names:
            # already measured — retire
            st.setdefault("done", []).append(
                {"name": nm, "cmd": cmd, "ts": time.time(), "reason": "already_known"}
            )
            continue
        chosen = cmd
        chosen_name = nm
        st.setdefault("done", []).append(
            {"name": nm, "cmd": cmd, "ts": time.time(), "reason": "popped"}
        )
    st["queue"] = keep
    if chosen:
        st["last_force"] = chosen
        st["stall_count"] = 0
    save_state(st)
    return chosen


def note_stall() -> int:
    """Increment stall counter; return new count."""
    st = load_state()
    st["stall_count"] = int(st.get("stall_count") or 0) + 1
    st["last_stall_ts"] = time.time()
    save_state(st)
    return int(st["stall_count"])


def reset_stall() -> None:
    st = load_state()
    st["stall_count"] = 0
    save_state(st)


def stall_count() -> int:
    return int(load_state().get("stall_count") or 0)


def family_switch_command(seed: int = 0) -> str:
    """Hard family switch when ladder empty and stall high.

    Always returns an EXPERIMENT with unique seed so signatures differ.
    """
    s = 41 + int(seed) % 50
    # Topology family — not box_count on the same cloud recipe
    # HOTFIX 2026-08-03: n=2500 + capped curve (was 9000 → 60s timeout).
    return (
        f"EXPERIMENT: family_switch_b0_s{s} | from astra_tools.fractals import sierpinski; "
        f"from astra_tools.topology import dominant_b0, b0_curve; "
        f"pts = sierpinski(2500, seed={s}); b0 = dominant_b0(pts); "
        f"curve = b0_curve(pts, radii=6); "
        f'print(f"family_switch b0={{b0}} curve0={{curve[0] if curve else None}} '
        f'curveN={{curve[-1] if curve else None}} seed={s} n={{len(pts)}}")'
    )


def next_after_block(
    known_names: Optional[Set[str]] = None,
    known_sigs: Optional[Set[str]] = None,
    body_sig: Optional[Callable[[str], str]] = None,
    *,
    pop: bool = True,
) -> str:
    """Main API for activate: next novel move after already_measured.

    1) Prefer queue item (pop if pop=True).
    2) If empty and stall >= STALL_LIMIT, family switch.
    3) Else peek/pop still empty → family switch once stall hits limit.
    """
    fn = pop_novel if pop else peek_novel
    cmd = fn(known_names, known_sigs, body_sig)
    if cmd:
        return cmd
    sc = stall_count()
    if sc >= STALL_LIMIT:
        return family_switch_command(seed=sc)
    return ""


def mark_done_name(name: str, reason: str = "measured") -> None:
    st = load_state()
    nm = str(name or "").strip().lower()
    if not nm:
        return
    st["queue"] = [
        x for x in (st.get("queue") or [])
        if str(x.get("name") or "").lower() != nm
    ]
    st.setdefault("done", []).append(
        {"name": nm, "ts": time.time(), "reason": reason}
    )
    save_state(st)


def ensure_seeded() -> Dict[str, Any]:
    """Idempotent: create state file with curriculum if missing."""
    return load_state()


if __name__ == "__main__":
    st = ensure_seeded()
    print("queue", len(st["queue"]), "done", len(st["done"]), "stall", st["stall_count"])
    print("peek", (peek_novel() or "")[:100])
