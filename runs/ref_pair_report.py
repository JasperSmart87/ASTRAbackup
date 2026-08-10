#!/usr/bin/env python3
"""Pair vessel animation videos with internet-sourced CMU/stock refs.

Writes runs/anim_video/REF_PAIRING.md + REF_PAIRING.json for human/agent compare.

Usage:
  python runs/ref_pair_report.py
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VID = ROOT / "runs" / "anim_video"
REFS = VID / "refs"

# Our gesture → preferred CMU files (downloaded by fetch_internet_refs.py)
# and optional mp4 names (Mixamo/Pexels manual or --pexels)
PAIRING = {
    "walk": {
        "vessel_views": ["sideRight", "front", "top"],
        "cmu": [
            "walk_side_ref_cmu.amc",
            "cmu_walk_07_01.amc",
            "cmu_walk_02_01.amc",
            "cmu_walk_03_01.amc",
        ],
        "mp4_names": [
            "walk_side_ref.mp4",
            "walk_side_ref_pexels.mp4",
            "walk_side_ref_endless.mp4",
            "walk_side_grid_ref_endless.mp4",
            "walk_front_side_ref_endless.mp4",
            "walk_female_cycle_ref_endless.mp4",
        ],
        "library": "CMU MoCap + Mixamo Walking",
        "mixamo": "Walking / Female Walk / Standard Walk",
        "watch": "side: heel-flat-toe, no plant skate; top: step width",
    },
    "highFive": {
        "vessel_views": ["sideRight", "front", "top", "closeRightHand"],
        "cmu": [
            "cmu_highfive_20_11.amc",
            "cmu_highfive_21_11.amc",
            "cmu_highfive2_141_22.amc",
            "highfive_ref_cmu.amc",
        ],
        "mp4_names": ["highFive_side_ref.mp4", "highFive_side_ref_pexels.mp4"],
        "library": "CMU high-five + Mixamo High Five",
        "mixamo": "High Five / Standing Greeting",
        "watch": "overhead open palm; soft elbow; top plan not side-T",
    },
    "wave": {
        "vessel_views": ["front", "sideRight", "closeElbow", "closeRightHand"],
        "cmu": [
            "cmu_wave_13_26.amc",
            "cmu_wave_13_27.amc",
            "cmu_wave_13_28.amc",
        ],
        "mp4_names": ["wave_front_ref.mp4", "wave_side_ref.mp4", "wave_front_ref_pexels.mp4"],
        "library": "CMU wave + Mixamo Waving",
        "mixamo": "Waving / Wave Hello / Standing Wave",
        "watch": "bent elbow + flutter; not straight reach",
    },
    "point": {
        "vessel_views": ["sideRight", "closeRightHand", "front"],
        "cmu": [
            "cmu_point_05_12.amc",
            "cmu_point_13_27.amc",
        ],
        "mp4_names": ["point_close_ref.mp4", "point_close_ref_pexels.mp4"],
        "library": "CMU point + Mixamo Pointing",
        "mixamo": "Pointing / Angry Point",
        "watch": "index straight; other digits curled; arm forward",
    },
    "fistBump": {
        "vessel_views": ["front", "closeRightHand", "sideRight"],
        "cmu": [
            "cmu_punch_like_fist_02_05.amc",
            "cmu_punch_like_fist_56_03.amc",
        ],
        "mp4_names": ["fistBump_front_ref.mp4", "fistBump_front_ref_pexels.mp4"],
        "library": "CMU punch (proxy) + Mixamo fist/punch",
        "mixamo": "Fist / Punching (proxy for fist-bump)",
        "watch": "closed fist mid-chest; ~90° elbow; hold",
    },
    "handsHips": {
        "vessel_views": ["sideRight", "top", "front"],
        "cmu": [],  # rare in CMU
        "mp4_names": ["handsHips_side_ref.mp4", "handsHips_side_ref_pexels.mp4"],
        "library": "Pexels/Pixabay stock or Mixamo idle variants",
        "mixamo": "Idle / Standing (akimbo rare)",
        "watch": "elbows out; hands on lateral waist; top diamond",
    },
}


def exists_ref(name: str) -> Path | None:
    p = REFS / name
    return p if p.is_file() else None


def exists_vessel(clip: str, view: str) -> Path | None:
    p = VID / clip / f"{view}.mp4"
    return p if p.is_file() else None


def main() -> int:
    rows = []
    for gesture, spec in PAIRING.items():
        vessel = []
        for v in spec["vessel_views"]:
            path = exists_vessel(gesture, v)
            vessel.append({"view": v, "path": str(path) if path else None, "ok": path is not None})
        cmu = []
        for f in spec["cmu"]:
            path = exists_ref(f)
            cmu.append({"file": f, "path": str(path) if path else None, "ok": path is not None})
        mp4 = []
        for f in spec["mp4_names"]:
            path = exists_ref(f)
            mp4.append({"file": f, "path": str(path) if path else None, "ok": path is not None})
        rows.append(
            {
                "gesture": gesture,
                "vessel": vessel,
                "cmu_refs": cmu,
                "mp4_refs": mp4,
                "library": spec["library"],
                "mixamo": spec["mixamo"],
                "watch": spec["watch"],
                "ready_for_compare": any(x["ok"] for x in vessel)
                and (any(x["ok"] for x in cmu) or any(x["ok"] for x in mp4)),
            }
        )

    out_json = VID / "REF_PAIRING.json"
    out_md = VID / "REF_PAIRING.md"
    payload = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "pairs": rows,
        "note": "Internet refs only (CMU mocap / stock). AI holds not listed.",
    }
    out_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    lines = [
        "# Vessel ↔ internet reference pairing",
        "",
        f"Generated `{payload['generated']}`",
        "",
        "Sources: **CMU MoCap** (auto), **Mixamo** (manual), **Pexels** (optional API).",
        "See `refs/INTERNET_LIBRARIES.md`.",
        "",
        "| gesture | vessel video | CMU mocap | stock mp4 | ready | watch |",
        "|---------|--------------|-----------|-----------|-------|-------|",
    ]
    for r in rows:
        v_ok = sum(1 for x in r["vessel"] if x["ok"])
        c_ok = sum(1 for x in r["cmu_refs"] if x["ok"])
        m_ok = sum(1 for x in r["mp4_refs"] if x["ok"])
        lines.append(
            f"| **{r['gesture']}** | {v_ok}/{len(r['vessel'])} views | "
            f"{c_ok}/{len(r['cmu_refs'])} files | {m_ok} mp4 | "
            f"{'YES' if r['ready_for_compare'] else 'no'} | {r['watch'][:48]}… |"
        )
    lines += ["", "## Detail", ""]
    for r in rows:
        lines.append(f"### {r['gesture']}")
        lines.append(f"- Library: {r['library']}")
        lines.append(f"- Mixamo search: `{r['mixamo']}`")
        lines.append(f"- Watch: {r['watch']}")
        lines.append("- Vessel:")
        for v in r["vessel"]:
            mark = "OK" if v["ok"] else "MISSING"
            lines.append(f"  - [{mark}] `{v['path'] or v['view']}`")
        lines.append("- CMU:")
        for c in r["cmu_refs"]:
            mark = "OK" if c["ok"] else "MISSING"
            lines.append(f"  - [{mark}] `{c['file']}`")
        lines.append("- Stock mp4:")
        for m in r["mp4_refs"]:
            mark = "OK" if m["ok"] else "MISSING (add Mixamo preview or Pexels)"
            lines.append(f"  - [{mark}] `{m['file']}`")
        lines.append("")
    lines += [
        "## Next",
        "",
        "```bash",
        "python runs/anim_video/refs/fetch_internet_refs.py   # refresh CMU",
        "python runs/anim_video_run.py --only walk,wave,highFive,point,fistBump,handsHips",
        "python runs/ref_pair_report.py",
        "python runs/anim_pipeline.py   # full automate",
        "```",
        "",
    ]
    out_md.write_text("\n".join(lines), encoding="utf-8")
    ready = sum(1 for r in rows if r["ready_for_compare"])
    print(f"pairing ready {ready}/{len(rows)} → {out_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
