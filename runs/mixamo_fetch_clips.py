#!/usr/bin/env python3
"""Scan / register Mixamo FBX clips under static/animations/.

Mixamo gesture FBX (wave, point, highFive, …) require a free Adobe login and
manual download — see static/animations/README.md.

This script:
  1) Lists registered clip ids vs files on disk
  2) Copies any extra *.fbx into the catalog (manifest)
  3) Optionally downloads public samples (Samba / three.js mixamo.fbx)

Usage:
  python runs/mixamo_fetch_clips.py
  python runs/mixamo_fetch_clips.py --download-public
"""
from __future__ import annotations

import argparse
import json
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ANIM = ROOT / "static" / "animations"
MANIFEST = ANIM / "clips_manifest.json"

# clip id → expected filename(s) (first match wins)
EXPECTED = {
    "samba": ["SambaDancing.fbx", "Samba Dancing.fbx"],
    "mixamoChar": ["mixamo_character.fbx", "mixamo.fbx"],
    "wave": ["Waving.fbx", "Wave.fbx", "StandingWave.fbx", "WaveHello.fbx"],
    "point": ["Pointing.fbx", "Point.fbx", "AngryPoint.fbx"],
    "highFive": ["StandingGreeting.fbx", "HighFive.fbx", "High_Five.fbx"],
    "fistBump": ["Punching.fbx", "FistBump.fbx", "Punch.fbx"],
    "walk": ["Walking.fbx", "FemaleWalk.fbx", "StandardWalk.fbx"],
    "walkStart": ["FemaleStartWalking.fbx", "StartWalking.fbx"],
    "walkStop": ["FemaleStopWalking.fbx", "StopWalking.fbx"],
    "walkStopStart": ["FemaleStopAndStartWalking.fbx", "StopAndStartWalking.fbx"],
    "idle": ["Idle.fbx", "HappyIdle.fbx", "StandingIdle.fbx"],
    "bored": ["Bored.fbx"],
    "situpToIdle": ["SitupToIdle.fbx", "Situp To Idle.fbx"],
    "turn": ["Turning.fbx", "Right Turn.fbx", "RightTurn.fbx"],
    "turnLeft": ["LeftTurn.fbx", "Left Turn.fbx"],
    "turnRight": ["Turning.fbx", "Right Turn.fbx", "RightTurn.fbx"],
}

PUBLIC = {
    "SambaDancing.fbx": "https://cdn.jsdelivr.net/gh/mrdoob/three.js@dev/examples/models/fbx/Samba%20Dancing.fbx",
    "mixamo_character.fbx": "https://cdn.jsdelivr.net/gh/mrdoob/three.js@dev/examples/models/fbx/mixamo.fbx",
}


def find_clip_file(clip_id: str) -> Path | None:
    for name in EXPECTED.get(clip_id, [f"{clip_id}.fbx"]):
        p = ANIM / name
        if p.is_file() and p.stat().st_size > 1000:
            return p
    # fuzzy: any fbx containing clip id
    for p in ANIM.glob("*.fbx"):
        if clip_id.lower() in p.stem.lower().replace(" ", ""):
            return p
    return None


def download_public() -> None:
    ANIM.mkdir(parents=True, exist_ok=True)
    for name, url in PUBLIC.items():
        dest = ANIM / name
        if dest.is_file() and dest.stat().st_size > 1000:
            print("skip exists", dest.name, dest.stat().st_size)
            continue
        print("GET", url)
        try:
            urllib.request.urlretrieve(url, dest)
            print("  ->", dest, dest.stat().st_size)
        except Exception as e:
            print("  FAIL", e)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--download-public", action="store_true")
    args = ap.parse_args()
    ANIM.mkdir(parents=True, exist_ok=True)

    if args.download_public:
        download_public()

    present = {}
    missing = []
    for cid in EXPECTED:
        p = find_clip_file(cid)
        if p:
            present[cid] = {
                "file": p.name,
                "bytes": p.stat().st_size,
                "url": f"/static/animations/{p.name}",
            }
            print(f"OK   {cid:12} {p.name} ({p.stat().st_size})")
        else:
            missing.append(cid)
            print(f"MISS {cid:12} need one of {EXPECTED[cid]}")

    extras = []
    known_names = {n for names in EXPECTED.values() for n in names}
    known_names |= set(PUBLIC.keys())
    for p in ANIM.glob("*.fbx"):
        if p.name not in known_names and p.name not in {v["file"] for v in present.values()}:
            extras.append(p.name)
            print(f"EXTRA {p.name}")

    man = {
        "present": present,
        "missing": missing,
        "extras": extras,
        "mixamo_download": "https://www.mixamo.com/",
        "readme": "static/animations/README.md",
    }
    MANIFEST.write_text(json.dumps(man, indent=2), encoding="utf-8")
    print("manifest", MANIFEST)
    print(f"present={len(present)} missing={len(missing)}")
    if missing:
        print("\nDrop FBX from Mixamo into static/animations/ then re-run.")
        print("Then: python runs/mixamo_retarget_run.py --all")
    return 0 if present else 1


if __name__ == "__main__":
    raise SystemExit(main())
