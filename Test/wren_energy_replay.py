"""Wren 21 Oct 2026: replay logged body_log minutes (event counts + autonomic state) under the old and the
rescaled per-event energy costs. python Test/wren_energy_replay.py body_log.jsonl START END (local HH:MM)."""
import json, math, sys, datetime as dt
OLD = {"proprio_strain": 0.012, "proprio_fatigue": 0.05, "gait_exert": 0.04, "waypoint_seek": 0.02,
       "motion_effort": 0.03, "foot_strike": 0.004, "dream_exit": -0.08}
NEW = {"proprio_strain": 0.0002, "proprio_fatigue": 0.001, "gait_exert": 0.0005, "waypoint_seek": 0.0003,
       "motion_effort": 0.0, "foot_strike": 0.0, "dream_exit": -0.01}
FREE_AT_REST = {"proprio_fatigue", "motion_effort"}
K = dict(cognitive=5e-5, sympathetic=8e-5, vestibular=5e-5, motor=2e-4, restPara=1.2e-4, restBase=6e-5,
         lying=2.0, sitting=1.3)

def rows(path, start, end):
    out = []
    for line in open(path, encoding="utf-8-sig"):
        try: r = json.loads(line)
        except ValueError: continue
        t = dt.datetime.fromtimestamp(r["ts"]).strftime("%H:%M")
        if start <= t <= end: out.append((t, r))
    return out

def replay(rs, costs, gate, e0):
    e, traj = e0, []
    for t, r in rs:
        sym, para = r.get("sympathetic", .3), r.get("parasympathetic", .45)
        vest, spendp = r.get("vestibular", 0), r.get("effortEma", 0)
        post = r.get("posture") or ""
        mult = K["lying"] if post == "lying" else K["sitting"] if post in ("sitting", "kneeling") else 1
        spend = sym * K["sympathetic"] + .2 * K["cognitive"] + vest * K["vestibular"] + spendp * K["motor"]
        rest = (para * K["restPara"] + (1 - sym) * K["restBase"]) * mult
        ceil = max(0, min(1, 1 - .55 * (r.get("sleepPressure") or 0)))
        inten = {}
        for ev in r.get("events") or []:
            if isinstance(ev, dict) and ev.get("kind") in OLD and isinstance(ev.get("intensity"), (int, float)):
                inten.setdefault(ev["kind"], []).append(ev["intensity"])
        per_s = 0.0
        for k, n in (r.get("eventCounts") or {}).items():
            if k not in costs: continue
            if gate and k in FREE_AT_REST and post == "lying": continue
            i = sum(inten[k]) / len(inten[k]) if inten.get(k) else 0.3
            per_s += -costs[k] * i * n / 60.0
        for _ in range(60):
            e = min(1.0, max(0.0, e + rest - spend + per_s))
            if e > ceil: e += (ceil - e) * (1 - math.exp(-.25))
        traj.append((t, round(e, 3)))
    return traj

if __name__ == "__main__":
    path, a, b = sys.argv[1], sys.argv[2], sys.argv[3]
    rs = rows(path, a, b)
    e0 = rs[0][1].get("energy", 0.0) if rs else 0.0
    before = replay(rs, OLD, False, e0); after = replay(rs, NEW, True, e0)
    logged = [(t, r.get("energy")) for t, r in rs]
    print(f"minutes {len(rs)}  start energy {e0}")
    for (t, lg), (_, bf), (_, af) in list(zip(logged, before, after))[::5] + [list(zip(logged, before, after))[-1]]:
        print(f"{t}  logged={lg}  before={bf}  after={af}")
    import statistics as st
    for name, tr in (("before", before), ("after", after)):
        v = [x for _, x in tr]
        print(f"{name}: min {min(v)} median {st.median(v)} end {v[-1]} share<0.1 {sum(x < .1 for x in v)/len(v):.2f}")
