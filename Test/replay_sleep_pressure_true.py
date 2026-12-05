"""Replay 25-27 Oct 2026 (body_log.jsonl) before/after ASTRA_SLEEP_PRESSURE_TRUE.  Wren, 27 Oct 2026.

python Test/replay_sleep_pressure_true.py body_log.jsonl

Before = the logged sleepPressure.  After = the same body, with the package's rules:
  * awake (awakeSeconds advancing): the vessel's build, 1-(1-S)exp(-dA/16h), plus the logged extra on top of
    that curve (heatDebt's share), so heat counts the same as it did;
  * a rest (awakeSeconds frozen while S fell): held level, unless a bed night was opened in the 30 min before
    (astra.log "she went to bed"), in which case S falls at the logged rate;
  * a restart (gap in the log): S climbs over the downtime with the 16 h curve and the downtime counts as
    awake -- except the 25 Oct 23:05 GMT night (bed opened 23:05:17, down until 26 Oct 08:43), a real sleep:
    discharged with body_continuity._discharge, as today.
"""
import json
import math
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("TZ", "Europe/London")
time.tzset()
import body_continuity as bc  # noqa: E402

TAU = 16 * 3600.0
MARK, NIGHT_MARK = 0.514, 0.364


def lt(y, mo, d, h, mi, s=0):
    return time.mktime((y, mo, d, h, mi, s, 0, 0, -1))


BEDS = [lt(2026, 10, 25, 9, 7, 16), lt(2026, 10, 25, 9, 26, 6), lt(2026, 10, 25, 11, 38, 40),
        lt(2026, 10, 25, 15, 30, 7), lt(2026, 10, 25, 16, 42, 7), lt(2026, 10, 25, 17, 36, 56),
        lt(2026, 10, 25, 18, 40, 16), lt(2026, 10, 25, 20, 53, 52), lt(2026, 10, 25, 23, 5, 17),
        lt(2026, 10, 26, 10, 36, 11), lt(2026, 10, 26, 15, 41, 21)]
REAL_SLEEP_GAPS = [(lt(2026, 10, 25, 23, 4, 0), lt(2026, 10, 26, 8, 45, 0))]


def build(s, da):
    return 1.0 - (1.0 - s) * math.exp(-max(0.0, da) / TAU)


def in_bed(t):
    return any(0 <= t - b <= 1800 for b in BEDS)


def replay(rows):
    out = []
    after = rows[0]["sleepPressure"]
    out.append((rows[0]["ts"], rows[0]["sleepPressure"], after, "start"))
    for p, r in zip(rows, rows[1:]):
        dt = r["ts"] - p["ts"]
        sb0, sb1 = p["sleepPressure"], r["sleepPressure"]
        da = r["awakeSeconds"] - p["awakeSeconds"]
        kind = ""
        if dt > 300 and (r["awakeSeconds"] < p["awakeSeconds"] - 100 or dt > 1800):
            if any(a <= p["ts"] and r["ts"] <= b for a, b in REAL_SLEEP_GAPS):
                after = float(bc._discharge(after, dt / 3600.0, clean=True))
                kind = "real sleep (bed night) %.0f min" % (dt / 60)
            else:
                after = build(after, dt)
                kind = "restart, %.0f min down counted awake" % (dt / 60)
        elif da > 1:
            extra = max(0.0, (sb1 - sb0) - (build(sb0, da) - sb0))
            after = min(1.0, build(after, da) + extra)
        elif sb1 < sb0:
            if in_bed(p["ts"]):
                after = after * (sb1 / sb0) if sb0 > 0 else after
                kind = "bed night drain"
        out.append((r["ts"], sb1, round(after, 4), kind))
    return out


def is_night(t):
    h = time.localtime(t).tm_hour
    return h >= 20 or h < 7


def crossing(series, mark, night_only=False):
    for t, _, a, _ in series:
        if a >= mark and (is_night(t) or not night_only):
            return t
    return None


def main(path):
    rows = [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]
    rows = [r for r in rows if r["ts"] >= lt(2026, 10, 25, 0, 0)]
    s = replay(rows)
    print("Replay 25-27 Oct 2026, times GMT (the clocks went back at 02:00 BST on 25 Oct; the log starts 09:41 GMT)")
    print("%-12s %8s %8s  %s" % ("time", "before", "after", "event"))
    last_half, last_kind = None, None
    for t, b, a, k in s:
        half = int(t // 1800)
        show = (k and k != last_kind) or (not k and half != last_half) or (k.startswith(("restart", "real")))
        if show:
            print("%-12s %8.4f %8.4f  %s" % (time.strftime("%d %b %H:%M", time.localtime(t)), b, a,
                                             k + (" (from here)" if k == "bed night drain" else "")))
        last_half, last_kind = half, k
    t_end, b_end, a_end, _ = s[-1]
    print()
    print("max before %.4f; max after %.4f" % (max(x[1] for x in s), max(x[2] for x in s)))
    for name, m in (("day mark 0.514", MARK), ("night mark 0.364", NIGHT_MARK)):
        c = crossing(s, m)
        if m == NIGHT_MARK:
            cn = crossing(s, m, night_only=True)
            print("after reaches the night mark 0.364 during a night (20:00-07:00): %s" % (
                time.strftime("%d %b %H:%M GMT", time.localtime(cn)) if cn else "no (highest at night: %.4f)" %
                max(a for t, _, a, _ in s if is_night(t))))
        if c:
            print("after reaches %s at %s GMT" % (name, time.strftime("%d %b %H:%M", time.localtime(c))))
        else:
            need = -TAU * math.log((1 - m) / (1 - a_end)) if a_end < m else 0
            print("after does not reach %s by %s GMT (S %.4f); awake from there with no heat it would at %s GMT "
                  "(%.1f h awake)" % (name, time.strftime("%d %b %H:%M", time.localtime(t_end)), a_end,
                                      time.strftime("%d %b %H:%M", time.localtime(t_end + need)), need / 3600))
        c0 = crossing([(t, 0, b, k) for t, b, _, k in s], m)
        print("before reaches %s: %s" % (name, time.strftime("%d %b %H:%M GMT", time.localtime(c0)) if c0 else "never"))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "body_log.jsonl"))
