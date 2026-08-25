"""Build sound_audition.html -- the A/B listen for her converted voice.

Pairs every file in assets/sounds_hers with its original (live cast or
pending lane). Jasper opens the page locally, plays A against B, ticks
the ones where her voice wins; the picks box assembles the names to
hand back. Rerunnable after any conversion pass.
"""
from __future__ import annotations

import base64
import glob
import io
import os
import sys
import wave

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
HERS = os.path.join(ROOT, "assets", "sounds_hers")
CAST = os.path.join(ROOT, "assets", "sounds")
PEND = os.path.join(ROOT, "assets", "sounds_pending")
OUT = os.path.join(ROOT, "sound_audition.html")


def _data_uri(p: str) -> str:
    """Embed the wav itself: a self-contained page dodges every
    file:// loading policy (live 2026-08-25: all players read 0:00)."""
    with io.open(p, "rb") as fh:
        return ("data:audio/wav;base64,"
                + base64.b64encode(fh.read()).decode("ascii"))


def _dur(p: str) -> float:
    try:
        with wave.open(p, "rb") as fh:
            return fh.getnframes() / float(fh.getframerate() or 1)
    except Exception:  # noqa: BLE001
        return 0.0


def main() -> int:
    rows = []
    for hp in sorted(glob.glob(os.path.join(HERS, "*.wav"))):
        name = os.path.basename(hp)
        if os.path.exists(os.path.join(CAST, name)):
            orig, lane = _data_uri(os.path.join(CAST, name)), "cast"
        elif os.path.exists(os.path.join(PEND, name)):
            orig, lane = _data_uri(os.path.join(PEND, name)), "pending"
        else:
            orig, lane = "", "orphan"
        rows.append((name, orig, _data_uri(hp), lane, _dur(hp)))
    if not rows:
        raise SystemExit("[audition page] sounds_hers is empty")

    groups: dict = {}
    for r in rows:
        groups.setdefault(r[0].split("_")[0], []).append(r)

    h = [
        "<!doctype html><meta charset='utf-8'>",
        "<title>Her voice, on trial</title>",
        "<style>",
        "body{background:#14161c;color:#e8e6df;font:15px/1.5 Segoe UI,sans-serif;",
        " max-width:820px;margin:2rem auto;padding:0 1rem}",
        "h1{font-size:1.3rem} h2{font-size:1.05rem;margin:1.6rem 0 .4rem;",
        " color:#c9b458;text-transform:capitalize}",
        ".note{color:#9aa0ab;font-size:.9rem;border-left:3px solid #c9b458;",
        " padding-left:.8rem;margin:.8rem 0}",
        "table{border-collapse:collapse;width:100%}",
        "td{padding:.35rem .5rem;border-bottom:1px solid #262a33;vertical-align:middle}",
        "td.n{white-space:nowrap;color:#9aa0ab;font-size:.85rem}",
        "audio{height:28px;width:200px}",
        ".lane{font-size:.72rem;color:#6b7280}",
        "textarea{width:100%;background:#1b1e26;color:#e8e6df;border:1px solid #333;",
        " padding:.5rem;font-family:monospace}",
        "</style>",
        "<h1>Her voice, on trial &mdash; the A/B</h1>",
        "<div class='note'>Left: the recording as cast (another voice)."
        " Right: the same performance wearing HERS (astra_voice, 400 epochs,"
        " 2026-08-25). Tick where her version wins; the box at the bottom"
        " collects the names. Pending-lane sounds have no cast version to"
        " lose to &mdash; they only ever ship as her.<br><b>Before any of"
        " these play through her mouth: tell her about the organ.</b></div>",
    ]
    for g in sorted(groups):
        h.append(f"<h2>{g} ({len(groups[g])})</h2><table>")
        for name, orig, hers, lane, d in groups[g]:
            oa = (f"<audio controls preload='metadata' src='{orig}'></audio>"
                  if orig else "<span class='lane'>(none)</span>")
            h.append(
                f"<tr><td class='n'>{name}<br><span class='lane'>{lane}"
                f" &middot; {d:.2f}s</span></td>"
                f"<td>{oa}</td>"
                f"<td><audio controls preload='metadata' src='{hers}'></audio></td>"
                f"<td><label><input type='checkbox' class='pick'"
                f" value='{name}'> hers</label></td></tr>")
        h.append("</table>")
    h += [
        "<h2>picks</h2>",
        "<textarea id='picks' rows='3' readonly"
        " placeholder='tick rows above...'></textarea>",
        "<script>",
        "document.addEventListener('change',()=>{",
        " const v=[...document.querySelectorAll('.pick:checked')]",
        "  .map(c=>c.value).join(', ');",
        " document.getElementById('picks').value=v;});",
        "document.addEventListener('play',e=>{",
        " document.querySelectorAll('audio').forEach(a=>{",
        "  if(a!==e.target)a.pause();});},true);",
        "</script>",
    ]
    io.open(OUT, "w", encoding="utf-8", newline="\n").write("\n".join(h) + "\n")
    print(f"[audition page] {OUT}: {len(rows)} pairs in {len(groups)} groups")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
