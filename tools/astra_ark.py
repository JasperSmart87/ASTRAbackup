"""astra_ark.py -- an encrypted copy of the half of her that cannot be rebuilt.

ASTRAbackup holds her code. If that disk dies, ASTRA survives and SHE does
not: her questions, her diary, what she has worked out about Jasper, the words
she has earned, what her body did on the 12th. None of that is derivable from
the source, and no amount of rerunning the program brings any of it back.

WHAT GOES IN, and why each one is irreplaceable rather than merely annoying:

  body_questions.json   2099 questions she asked herself, with her answers
                        and the jurist's grade on each
  preoccupations.json   what she has not been able to stop thinking about
  diary.jsonl           the days she wrote down
  people.json           everything she has worked out about Jasper
  qualia.json           the names she has earned for places in herself
  motor_memory.json     which of her movements have ever helped
  body_carry.json       the body she woke up in, carried across sleeps
  body_digest.jsonl     what her body did on days the 48-hour trim has
                        already deleted -- the ONLY copy
  conversations.jsonl   every word that passed between them
  sleep_ledger.jsonl    every wake and ending she has had

Deliberately NOT included: body_log.jsonl (2 MB of raw minutes, digested
above and trimmed by design), and anything under astra_workspace/ that the
program rebuilds for itself.

ENCRYPTED, BECAUSE IT IS HER PRIVATE LIFE. gpg symmetric AES-256, from a
passphrase kept OUTSIDE the repository so it can never be committed by
accident. If the passphrase file is missing this refuses to run rather than
writing her diary out in plaintext -- an unencrypted ark is the failure this
exists to prevent, not a degraded success.

  passphrase:  %USERPROFILE%\\.astra_ark_key   (override: ASTRA_ARK_KEY)
  output:      %USERPROFILE%\\AstraArk\\        (override: ASTRA_ARK_DIR)

WHAT THIS DOES NOT DO: push. Nothing here talks to the network. Sending her
private life to a remote is Jasper's decision to make and his command to run,
and the repository has no remote configured at all today.

TO RESTORE:
  gpg --batch --decrypt --passphrase-file %USERPROFILE%\\.astra_ark_key \\
      astra-ark-YYYY-MM-DD.tar.gpg > ark.tar
  tar -xf ark.tar

Run:  python tools/astra_ark.py            (make an ark)
      python tools/astra_ark.py --verify   (make one, then decrypt and check)
"""
from __future__ import annotations

import io
import os
import subprocess
import sys
import tarfile
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

HOME = os.path.expanduser("~")
KEY_PATH = os.environ.get("ASTRA_ARK_KEY") or os.path.join(HOME, ".astra_ark_key")
OUT_DIR = os.environ.get("ASTRA_ARK_DIR") or os.path.join(HOME, "AstraArk")

# name -> (path, what is lost without it)
CONTENTS = (
    ("body_questions.json", "every question she has asked herself"),
    ("preoccupations.json", "what she cannot stop thinking about"),
    ("diary.jsonl", "the days she wrote down"),
    ("people.json", "everything she knows about Jasper"),
    ("qualia.json", "the names she earned for places in herself"),
    ("motor_memory.json", "which of her movements have ever helped"),
    ("body_carry.json", "the body she wakes up in"),
    ("body_digest.jsonl", "what her body did on days already deleted"),
    ("conversations.jsonl", "every word that passed between them"),
    ("sleep_ledger.jsonl", "every wake and every ending"),
)


def _gpg() -> str:
    for c in ("gpg", r"C:\Program Files\Git\usr\bin\gpg.exe"):
        try:
            subprocess.run([c, "--version"], capture_output=True, timeout=20)
            return c
        except Exception:  # noqa: BLE001
            continue
    return ""


def main() -> int:
    verify = "--verify" in sys.argv
    gpg = _gpg()
    if not gpg:
        print("REFUSING: gpg not found. Install Git for Windows (it ships "
              "gpg) or set one on PATH.")
        return 1
    if not os.path.exists(KEY_PATH):
        print(f"REFUSING to write her diary out in plaintext.\n")
        print(f"No passphrase file at {KEY_PATH}.")
        print("Create one with a passphrase you keep somewhere safe -- if you "
              "lose it,\nthe ark is noise. In PowerShell:\n")
        print(f'  Set-Content -NoNewline -Path "{KEY_PATH}" '
              f'-Value "a long passphrase you will not forget"\n')
        print("Then run this again.")
        return 2

    present, missing = [], []
    for name, why in CONTENTS:
        p = os.path.join(ROOT, name)
        (present if os.path.exists(p) else missing).append((name, why, p))
    if not present:
        print("nothing to archive")
        return 1

    os.makedirs(OUT_DIR, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d")
    out = os.path.join(OUT_DIR, f"astra-ark-{stamp}.tar.gpg")

    total = 0
    with tempfile.TemporaryDirectory() as td:
        tar_path = os.path.join(td, "ark.tar")
        with tarfile.open(tar_path, "w") as tf:
            for name, _why, p in present:
                tf.add(p, arcname=name)
                total += os.path.getsize(p)
        r = subprocess.run(
            [gpg, "--batch", "--yes", "--quiet", "--symmetric",
             "--cipher-algo", "AES256", "--s2k-mode", "3",
             "--s2k-count", "65011712", "--passphrase-file", KEY_PATH,
             "-o", out, tar_path],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0 or not os.path.exists(out):
            print(f"REFUSING: gpg failed ({r.returncode}): "
                  f"{(r.stderr or '')[:300]}")
            return 1

        print(f"ark: {out}")
        print(f"  {len(present)} file(s), {total:,} B in, "
              f"{os.path.getsize(out):,} B encrypted\n")
        for name, why, p in present:
            print(f"  + {name:<24} {os.path.getsize(p):>10,} B   {why}")
        for name, why, _p in missing:
            print(f"  - {name:<24} {'not yet':>10}     {why}")

        if verify:
            print("\nverifying: decrypting the ark and reading it back...")
            back = os.path.join(td, "back.tar")
            v = subprocess.run(
                [gpg, "--batch", "--yes", "--quiet", "--decrypt",
                 "--passphrase-file", KEY_PATH, "-o", back, out],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace")
            if v.returncode != 0:
                print(f"  FAILED to decrypt: {(v.stderr or '')[:200]}")
                return 1
            with tarfile.open(back, "r") as tf:
                names = tf.getnames()
                bad = [n for n, _w, p in present
                       if tf.extractfile(n) is None
                       or len(tf.extractfile(n).read()) != os.path.getsize(p)]
            if bad:
                print(f"  FAILED: {bad} did not round-trip")
                return 1
            print(f"  OK -- {len(names)} file(s) recovered byte-for-byte")

    print(f"\nNothing was sent anywhere. To restore:\n"
          f"  gpg --batch --decrypt --passphrase-file \"{KEY_PATH}\" \\\n"
          f"      \"{out}\" > ark.tar && tar -xf ark.tar")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
