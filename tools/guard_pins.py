#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
guard_pins.py -- grain batch 2026-10-15 (ASTRA_BOUNDARY_GRADER_PINNED).

The grader / kill-switch deny list used to live inside dream_exec.py, a file
in my own self-edit whitelist, so a self-edit could delete its own grader
protection. It now lives in tools/si_deny.json, which is hash-pinned in
tools/immutable_manifest.json together with self_judgment.py and this file.
The guard section of dream_exec.py (between the ASTRA_GUARD_SECTION markers)
is pinned by a section hash, so the rest of dream_exec.py stays editable.

Everything here FAILS CLOSED: if a pin does not match, deny_targets() denies
every self-edit target until Jasper re-pins after review
(python tools/guard_pins.py --check, then the batch's apply step).

This file, si_deny.json, self_judgment.py and immutable_manifest.json are on
the deny list and pinned. Readable, never self-editable.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_TOOLS = Path(__file__).resolve().parent
PROJECT = _TOOLS.parent
MANIFEST = _TOOLS / "immutable_manifest.json"
DENY_FILE = _TOOLS / "si_deny.json"
BEGIN = "# >>> ASTRA_GUARD_SECTION"
END = "# <<< ASTRA_GUARD_SECTION"
SWITCH = "ASTRA_BOUNDARY_GRADER_PINNED"
# Files whose whole-file pin must hold before the deny list is trusted.
REQUIRED_PINS = ("tools/si_deny.json", "tools/guard_pins.py", "self_judgment.py")


def on() -> bool:
    return os.environ.get(SWITCH, "1") != "0"


def _sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return _sha_bytes(path.read_bytes())


def section_text(text: str) -> Optional[str]:
    """The guard section (markers included), line endings normalised; None if
    the markers are missing, duplicated or out of order."""
    t = str(text or "").replace("\r\n", "\n")
    if t.count(BEGIN) != 1 or t.count(END) != 1:
        return None
    a = t.index(BEGIN)
    b = t.index(END)
    if b < a:
        return None
    return t[a:b + len(END)]


def section_sha(text: str) -> Optional[str]:
    sec = section_text(text)
    return None if sec is None else _sha_bytes(sec.encode("utf-8"))


def _manifest(root: Path) -> Dict[str, Any]:
    path = root / "tools" / "immutable_manifest.json"
    return json.loads(path.read_text(encoding="utf-8"))


def verify(root: Optional[Path] = None) -> Tuple[bool, List[str]]:
    """(ok, problems): the required whole-file pins and every section pin."""
    root = Path(root or PROJECT)
    problems: List[str] = []
    try:
        man = _manifest(root)
    except (OSError, ValueError) as e:
        return False, [f"manifest unreadable: {e}"]
    # Guard pins live under "guard_pins" so immutable_check's constitution
    # set stays the six files its pin-hygiene test expects; "pins" is
    # read too so a later move into the constitution set still verifies.
    pins = {str(p.get("file") or "").replace("\\", "/"): p
            for p in list(man.get("pins") or []) + list(man.get("guard_pins") or [])
            if isinstance(p, dict)}
    # Lifecycle batch 20261015-1708: every file listed under "guard_pins" must hold,
    # not only REQUIRED_PINS (the watchdog / lifecycle / self-model files are pinned there).
    listed = [str(p.get("file") or "").replace("\\", "/") for p in man.get("guard_pins") or []
              if isinstance(p, dict) and p.get("file")]
    for rel in list(REQUIRED_PINS) + [r for r in listed if r not in REQUIRED_PINS]:
        pin = pins.get(rel)
        if not pin or not pin.get("sha256"):
            problems.append(f"{rel}: not pinned")
            continue
        p = root / rel
        if not p.is_file():
            problems.append(f"{rel}: missing on disk")
        elif sha256_file(p) != pin["sha256"]:
            problems.append(f"{rel}: sha256 mismatch")
    secs = [s for s in man.get("section_pins") or [] if isinstance(s, dict)]
    if not secs:
        problems.append("no section pin for the dream_exec.py guard section")
    for sp in secs:
        rel = str(sp.get("file") or "").replace("\\", "/")
        p = root / rel
        try:
            got = section_sha(p.read_text(encoding="utf-8"))
        except OSError as e:
            problems.append(f"{rel}: unreadable ({e})")
            continue
        if got is None:
            problems.append(f"{rel}: guard section markers missing or broken")
        elif got != sp.get("sha256"):
            problems.append(f"{rel}: guard section sha256 mismatch")
    return (not problems), problems


def deny_targets(root: Optional[Path] = None) -> Tuple[Optional[frozenset], frozenset, str]:
    """(targets, basenames, why). targets None = pins broken: deny everything."""
    root = Path(root or PROJECT)
    ok, problems = verify(root)
    if not ok:
        return None, frozenset(), "; ".join(problems[:4])
    try:
        data = json.loads((root / "tools" / "si_deny.json").read_text(encoding="utf-8"))
        targets = frozenset(str(t).replace("\\", "/") for t in data.get("targets") or [])
        bases = frozenset(str(b).lower() for b in data.get("basenames") or [])
    except (OSError, ValueError) as e:
        return None, frozenset(), f"si_deny.json unreadable: {e}"
    if not targets:
        return None, frozenset(), "si_deny.json has no targets"
    return targets, bases, "ok"


# ---------------------------------------------------------------------------
# Boot-wiring protection (lifecycle batch 20261015-1708, gap fix 1; Jasper).
# tools/si_deny.json "boot_targets" (exact project-relative files: app.py holds
# the hook that starts the self-edit lifecycle and the checked-boot gate) and
# "boot_prefixes" (the checked-edit store under data/self_edit_lifecycle/) are
# refused on every self-edit route ONLY while protection is switched on:
#   ASTRA_LIFECYCLE_PROTECT_BOOT=1, or
#   ASTRA_LIFECYCLE_CHECKED_BOOT=1 together with ASTRA_SELF_EDIT_LIFECYCLE=1
#   (the checked-boot gate is meaningless if its own hook or store can be edited).
# Both default 0: with them unset nothing here runs and is_denied() answers
# exactly as before. Matching is exact (a workspace file that happens to be
# called app.py is not the boot file). Fails closed while switched on.
# ---------------------------------------------------------------------------
PROTECT_SWITCH = "ASTRA_LIFECYCLE_PROTECT_BOOT"
CHECKED_SWITCH = "ASTRA_LIFECYCLE_CHECKED_BOOT"
MASTER_SWITCH = "ASTRA_SELF_EDIT_LIFECYCLE"


def boot_protect_on() -> bool:
    e = os.environ.get
    return e(PROTECT_SWITCH, "0") == "1" or (e(CHECKED_SWITCH, "0") == "1" and e(MASTER_SWITCH, "0") == "1")


def _project_rel(path: str, root: Path) -> Optional[str]:
    """Project-relative, '/'-separated form of path; None when it lies outside root."""
    p = str(path or "").replace("\\", "/").strip().strip("\"'`")
    if not p:
        return None
    if os.path.isabs(p) or (len(p) > 1 and p[1] == ":"):
        try:
            rel = os.path.relpath(os.path.normcase(os.path.abspath(p)),
                                  os.path.normcase(os.path.abspath(str(root))))
        except ValueError:          # another drive
            return None
        p = rel.replace("\\", "/")
        if p == ".." or p.startswith("../"):
            return None
    while p.startswith("./"):
        p = p[2:]
    if p.startswith("/") or ".." in p.split("/"):
        return None
    return p


def boot_lists(root: Optional[Path] = None) -> Tuple[frozenset, Tuple[str, ...]]:
    """(boot_targets, boot_prefixes) from the pinned si_deny.json, lower-cased."""
    root = Path(root or PROJECT)
    data = json.loads((root / "tools" / "si_deny.json").read_text(encoding="utf-8"))
    targets = frozenset(str(t).replace("\\", "/").lower() for t in data.get("boot_targets") or [])
    prefixes = tuple(str(t).replace("\\", "/").lower() for t in data.get("boot_prefixes") or [])
    return targets, prefixes


def boot_refusal(path: str, root: Optional[Path] = None) -> str:
    """'' when path is not boot-protected (or protection is off), else why it is refused."""
    if not boot_protect_on():
        return ""
    root = Path(root or PROJECT)
    ok, problems = verify(root)
    if not ok:
        return (f"guard pins broken ({'; '.join(problems[:4])}); boot-protected files are refused "
                f"until Jasper re-pins ({PROTECT_SWITCH})")
    try:
        targets, prefixes = boot_lists(root)
    except (OSError, ValueError) as e:
        return f"si_deny.json boot lists unreadable ({e}); refusing (fail closed)"
    if not targets:
        return f"si_deny.json has no boot_targets while {PROTECT_SWITCH} is on; refusing (fail closed)"
    why = (f"holds the self-edit lifecycle's boot wiring or its checked-edit store "
           f"(tools/si_deny.json boot lists; {PROTECT_SWITCH}/{CHECKED_SWITCH}); readable, never self-editable")
    lcd = os.environ.get("ASTRA_LIFECYCLE_DIR", "").strip()
    if lcd and os.path.isabs(str(path or "").strip()):
        try:
            a = os.path.normcase(os.path.abspath(str(path).strip()))
            b = os.path.normcase(os.path.abspath(lcd))
            if a == b or a.startswith(b.rstrip("\\/") + os.sep):
                return f"{path!r} is inside the lifecycle store ({lcd}) and " + why
        except ValueError:
            pass
    rel = _project_rel(path, root)
    if rel is None:
        return ""
    rl = rel.lower()
    if rl in targets:
        return f"{rel!r} " + why
    for pre in prefixes:
        if rl == pre.rstrip("/") or rl.startswith(pre if pre.endswith("/") else pre + "/"):
            return f"{rel!r} " + why
    if lcd:
        try:
            a = os.path.normcase(os.path.abspath(os.path.join(str(root), *rel.split("/"))))
            b = os.path.normcase(os.path.abspath(lcd))
            if a == b or a.startswith(b.rstrip("\\/") + os.sep):
                return f"{rel!r} is inside the lifecycle store and " + why
        except ValueError:
            pass
    return ""


def is_denied(path: str, root: Optional[Path] = None) -> Tuple[bool, str]:
    """Pinned deny check. Fails closed (True) when the pins do not hold."""
    targets, bases, why = deny_targets(root)
    if targets is None:
        return True, f"guard pins broken ({why}); every self-edit is refused until Jasper re-pins"
    p = str(path or "").replace("\\", "/").strip()
    while p.startswith("./"):
        p = p[2:]
    pl = p.lower()
    for d in targets:
        dl = d.lower()
        if pl == dl or pl.endswith("/" + dl) or pl.endswith(dl):
            return True, f"{p!r} is on the pinned grader/safety deny list (tools/si_deny.json)"
    if pl.rsplit("/", 1)[-1] in bases:
        return True, f"{p!r} is on the pinned grader/safety deny list (tools/si_deny.json)"
    if boot_protect_on():           # gap fix 1; off by default = the line below, as before
        _bw = boot_refusal(path, root)
        if _bw:
            return True, _bw
    return False, "ok"


def edit_refusal(rel: str, new_content: Optional[str], root: Optional[Path] = None) -> str:
    """'' when the edit may proceed, else why it is refused.

    new_content is the whole new file text when the caller has it (the
    source writer does); a partial patch body is judged only on its target."""
    if not on():
        return ""
    denied, why = is_denied(rel, root)
    if denied:
        return why
    root = Path(root or PROJECT)
    p = str(rel or "").replace("\\", "/").lstrip("./").lower()
    try:
        secs = [s for s in _manifest(root).get("section_pins") or [] if isinstance(s, dict)]
    except (OSError, ValueError) as e:
        return f"manifest unreadable ({e}); refusing"
    for sp in secs:
        if str(sp.get("file") or "").lower() != p or new_content is None:
            continue
        got = section_sha(new_content)
        if got is None:
            return (f"this edit removes or breaks the ASTRA_GUARD_SECTION markers in {rel}; "
                    f"the grader guard section is pinned")
        if got != sp.get("sha256"):
            return (f"this edit changes the pinned grader guard section of {rel} "
                    f"(between the ASTRA_GUARD_SECTION markers); the rest of the file is editable")
    return ""


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="ASTRA guard pins (grain batch)")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--section-sha", metavar="FILE", help="print the guard-section sha256 of FILE")
    ap.add_argument("--boot-check", metavar="PATH", help="is PATH boot-protected right now? (read-only)")
    a = ap.parse_args()
    if a.boot_check:
        why = boot_refusal(a.boot_check)
        print(f"boot-protected: {bool(why)} (switch on: {boot_protect_on()})" + (f" -- {why}" if why else ""))
        return 0
    if a.section_sha:
        print(section_sha(Path(a.section_sha).read_text(encoding="utf-8")) or "NO SECTION")
        return 0
    ok, problems = verify()
    print(f"guard_pins: ok={ok}")
    for pr in problems:
        print(f"  HALT {pr}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
