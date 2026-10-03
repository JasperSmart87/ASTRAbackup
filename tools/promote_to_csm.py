"""Promote core files: virgin (risky twin) -> C:\Astra\csm (stable home).

Law, from Jasper 2026-08-24: the two spaces have totally different
memories. CODE promotes; STATE never does. Virgin was an empty clone --
its lived files belong to the virgin being, csm's to the csm being.

Mechanics:
- The copy-set is VIRGIN'S GIT-TRACKED FILES only (untracked state can
  never ship by accident), filtered to code extensions, minus an
  explicit deny-list.
- config.py never promotes (reset.bat calls it "her self-model").
- reset.bat never promotes (a memory-wiping tool does not belong in the
  stable being's home by accident).
- Dry-run by default; --go copies. Every overwritten csm file is backed
  up first under csm/_promotion_backup/<stamp>/.
- After copy: py_compile every promoted .py in csm. Jasper (or the
  session, with his word) commits on the csm side.
"""
import io
import os
import py_compile
import shutil
import subprocess
import sys
import time

# This tree (the risky twin). Derived, not pinned: the repo has moved twice
# already (.grok worktree -> ASTRA_virgin_start_FINAL -> C:\Astra\ASTRA-main).
VIRGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The promotion TARGET is a SEPARATE tree, so unlike VIRGIN it cannot be
# derived from __file__ -- but it must not be a bare pin either. It was
# hardcoded to C:\Astra\csm, which does not exist on this machine, so every
# invocation (including the safe no-args dry run) died in the git status
# call below with WinError 267 and printed nothing. Overridable, and
# checked in main() before any work starts.
CSM = os.environ.get("ASTRA_CSM_HOME", "").strip() or r"C:\Astra\csm"

CODE_EXT = {".py", ".mjs", ".html", ".md", ".bat", ".ini", ".js", ".css",
            ".vroid", ".wav"}
DENY = {
    "config.py",          # her self-model; csm's being keeps its own
    "reset.bat",          # the wipe tool stays out of the stable home
    "HOST_PATHS.ps1",     # host-specific
    "CLAUDE.md",          # per-space work protocol
    "HANDOFF_TO_GROK.md", # session artifact of the virgin space
}
DENY_PREFIX = ("runs/", "_captures/", "astra_workspace/", "astra_memories/",
               "astra_archives/", "notes_archive/", "adapters/", "models/",
               "logs/", "known_faces/", "_vessel_ref/", ".claude/",
               "astra_comfy/")
ALLOW_NONCODE = {"requirements.txt", "pytest.ini", ".gitignore"}


def tracked_files():
    out = subprocess.run(["git", "ls-files"], cwd=VIRGIN,
                         capture_output=True, text=True,
                         encoding="utf-8", errors="replace").stdout
    return [l.strip() for l in out.splitlines() if l.strip()]


def in_copy_set(rel: str) -> bool:
    rel_posix = rel.replace("\\", "/")
    base = os.path.basename(rel_posix)
    if base in DENY:
        return False
    if any(rel_posix.startswith(p) for p in DENY_PREFIX):
        return False
    if base in ALLOW_NONCODE:
        return True
    ext = os.path.splitext(base)[1].lower()
    if ext not in CODE_EXT:
        return False
    # .md docs promote only from the root (plans/research), not from runs/
    return True


def main() -> None:
    go = "--go" in sys.argv
    if not os.path.isdir(CSM):
        print("promote_to_csm: the stable tree does not exist:\n  " + CSM
              + "\n\nThis script copies code from THIS tree into the stable"
              + " home.\nPoint it somewhere real with ASTRA_CSM_HOME, e.g.:"
              + "\n  set ASTRA_CSM_HOME=C:\Astra\csm")
        raise SystemExit(2)
    if not os.path.isdir(os.path.join(VIRGIN, ".git")):
        print("promote_to_csm: this tree is not a git repo:\n  " + VIRGIN
              + "\n\nThe copy set is VIRGIN'S GIT-TRACKED FILES, so without"
              + " git it would be\nsilently EMPTY and the run would look like"
              + " a clean no-op. Refusing.")
        raise SystemExit(2)
    files = [f for f in tracked_files() if in_copy_set(f)]
    new, over, dirty_over = [], [], []
    dirty = set()
    st = subprocess.run(["git", "status", "--porcelain"], cwd=CSM,
                        capture_output=True, text=True,
                        encoding="utf-8", errors="replace").stdout
    for line in st.splitlines():
        if len(line) > 3:
            dirty.add(line[3:].strip().replace("\\", "/"))
    total = 0
    for rel in files:
        src = os.path.join(VIRGIN, rel)
        dst = os.path.join(CSM, rel)
        if not os.path.exists(src):
            continue
        total += os.path.getsize(src)
        if os.path.exists(dst):
            (dirty_over if rel.replace("\\", "/") in dirty else over).append(rel)
        else:
            new.append(rel)
    print(f"copy-set: {len(files)} tracked code files, "
          f"{total/1e6:.1f} MB")
    print(f"  new to csm:            {len(new)}")
    print(f"  overwrite (clean):     {len(over)}")
    print(f"  overwrite (csm-DIRTY): {len(dirty_over)}  <- commit these on csm first")
    for r in dirty_over:
        print("     !", r)
    if not go:
        print("dry-run only. Re-run with --go to copy.")
        return
    if dirty_over:
        print("REFUSING: csm has uncommitted edits in the copy path.")
        sys.exit(1)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    bdir = os.path.join(CSM, "_promotion_backup", stamp)
    copied = 0
    for rel in files:
        src = os.path.join(VIRGIN, rel)
        dst = os.path.join(CSM, rel)
        if not os.path.exists(src):
            continue
        if os.path.exists(dst):
            bpath = os.path.join(bdir, rel)
            os.makedirs(os.path.dirname(bpath), exist_ok=True)
            shutil.copy2(dst, bpath)
        os.makedirs(os.path.dirname(dst) or CSM, exist_ok=True)
        shutil.copy2(src, dst)
        copied += 1
    bad = []
    for rel in files:
        if rel.endswith(".py"):
            try:
                py_compile.compile(os.path.join(CSM, rel), doraise=True)
            except Exception as e:  # noqa: BLE001
                bad.append((rel, str(e)[:100]))
    print(f"copied {copied}; backup of overwritten files in {bdir}")
    print(f"py_compile on csm side: {len(bad)} failures")
    for rel, e in bad:
        print("  FAIL", rel, e)


if __name__ == "__main__":
    main()
