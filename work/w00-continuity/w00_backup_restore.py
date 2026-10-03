"""W00: transaction-consistent backup of every SQLite store, then an isolated restore
that is checked against the live records. Reads the live stores read-only; writes only
under memory_backups/ and work/w00-continuity/. Never touches production state."""
from pathlib import Path
from contextlib import closing
import hashlib, json, shutil, sqlite3, subprocess, sys, time

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).parent
STAMP = time.strftime("%Y%m%d-%H%M%S")
BACKUP = ROOT / "memory_backups" / (sys.argv[1] if len(sys.argv) > 1 else f"w00-{STAMP}")
RESTORE = OUT / "restore"
STORES = ["activities.sqlite3", "recovery_memory.sqlite3", "turn_journal.sqlite3",
          "world.sqlite3", "memory_catalog.sqlite3"]

def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def backup_store(name):
    src = ROOT / name
    dst = BACKUP / name
    t0 = time.time()
    with closing(sqlite3.connect(src.as_uri() + "?mode=ro", uri=True)) as s, \
         closing(sqlite3.connect(dst)) as d:
        s.backup(d)
        ok = d.execute("PRAGMA integrity_check").fetchone()[0]
        tables = {r[0]: d.execute(f'SELECT count(*) FROM "{r[0]}"').fetchone()[0]
                  for r in d.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    return {"integrity": ok, "bytes": dst.stat().st_size, "sha256": sha(dst),
            "rows": tables, "seconds": round(time.time() - t0, 1)}

def main():
    reuse = BACKUP.exists()
    BACKUP.mkdir(parents=True, exist_ok=True)
    if RESTORE.exists():
        shutil.rmtree(RESTORE)
    RESTORE.mkdir(parents=True)
    rev = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT).decode().strip()
    report = {"stamp": STAMP, "code_revision": rev, "backup_dir": str(BACKUP), "stores": {},
              "chroma": None, "restore": {}, "checks": {}}

    for name in STORES:
        if reuse and (BACKUP / name).exists():
            with closing(sqlite3.connect(BACKUP / name)) as d:
                ok = d.execute("PRAGMA integrity_check").fetchone()[0]
                tables = {r[0]: d.execute(f'SELECT count(*) FROM "{r[0]}"').fetchone()[0]
                          for r in d.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            report["stores"][name] = {"integrity": ok, "bytes": (BACKUP / name).stat().st_size, "sha256": sha(BACKUP / name), "rows": tables, "reused_existing_backup": True}
        else:
            report["stores"][name] = backup_store(name)
        print("backed up", name, report["stores"][name]["integrity"], report["stores"][name]["bytes"], "bytes")

    # Chroma directory: a plain copy, made while her process may be writing. Not transaction-safe; recorded as such.
    chroma = ROOT / "astra_memories"
    if chroma.exists():
        shutil.copytree(chroma, BACKUP / "astra_memories", ignore=shutil.ignore_patterns("*.lock"), dirs_exist_ok=True)
        n = sum(1 for _ in (BACKUP / "astra_memories").rglob("*") if _.is_file())
        report["chroma"] = {"files": n, "consistency": "file copy while live; lock files skipped; not transaction-consistent"}

    # Isolated restore: copy the backups into a scratch directory and verify them there.
    for name in STORES:
        shutil.copy2(BACKUP / name, RESTORE / name)
        with closing(sqlite3.connect(RESTORE / name)) as d:
            ok = d.execute("PRAGMA integrity_check").fetchone()[0]
        report["restore"][name] = {"integrity": ok, "sha256_matches_backup": sha(RESTORE / name) == report["stores"][name]["sha256"]}

    checks = report["checks"]
    # T003: the recovery episode holding the 0.0472 reading keeps its earlier timestamp and its unknown endpoint.
    with closing(sqlite3.connect(RESTORE / "recovery_memory.sqlite3")) as d:
        found = []
        for id_, started, data in d.execute("SELECT id, started, data FROM episodes ORDER BY started"):
            j = json.loads(data)
            hits = {k: v for k, v in (j.get("fatigue_last_observed") or {}).items() if v.get("value") == 0.0472}
            if hits:
                found.append({"episode": id_, "started": started, "status": j.get("status"),
                              "endpoint_fatigue_reported": j.get("latest", {}).get("fatigue_reported"),
                              "reading_at": sorted({v["at"] for v in hits.values()}),
                              "joints": sorted(hits)})
        latest = d.execute("SELECT id, started FROM episodes ORDER BY started DESC LIMIT 1").fetchone()
        checks["T003"] = {"episodes_with_0.0472": found, "latest_episode": latest,
                          "pass": bool(found) and all(f["endpoint_fatigue_reported"] == {} and f["reading_at"][0] > f["started"] for f in found)}
    # T004: exact historical request/source/outcome lookup survives restore.
    with closing(sqlite3.connect(RESTORE / "world.sqlite3")) as d, \
         closing(sqlite3.connect((ROOT / "world.sqlite3").as_uri() + "?mode=ro", uri=True)) as live:
        r_rows = d.execute("SELECT command_id, requested_at, data FROM body_commands ORDER BY requested_at").fetchall()
        l_rows = live.execute("SELECT command_id, requested_at, data FROM body_commands ORDER BY requested_at").fetchall()
        cmds = []
        for cid, at, data in r_rows:
            j = json.loads(data)
            cmds.append({"command_id": cid, "requested_at": at, "action": j.get("action"), "target": j.get("target"),
                         "source": j.get("source"), "outcome": j.get("outcome", j.get("status", "not recorded in this row"))})
        actions = d.execute("SELECT count(*) FROM body_actions").fetchone()[0]
        checks["T004"] = {"body_commands": cmds, "body_actions_rows": actions,
                          "identical_to_live": r_rows == l_rows, "pass": r_rows == l_rows and len(r_rows) > 0}
    with closing(sqlite3.connect(RESTORE / "turn_journal.sqlite3")) as d, \
         closing(sqlite3.connect((ROOT / "turn_journal.sqlite3").as_uri() + "?mode=ro", uri=True)) as live:
        cols = [c[1] for c in d.execute("PRAGMA table_info(turns)")]
        r_last = d.execute("SELECT * FROM turns ORDER BY rowid DESC LIMIT 1").fetchone()
        l_last = live.execute("SELECT * FROM turns ORDER BY rowid DESC LIMIT 1").fetchone()
        checks["T004_turn_journal"] = {"columns": cols, "restored_rows": d.execute("SELECT count(*) FROM turns").fetchone()[0],
                                       "live_rows_now": live.execute("SELECT count(*) FROM turns").fetchone()[0],
                                       "last_turn_identical": r_last == l_last}

    (OUT / "backup_restore_report.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    (BACKUP / "MANIFEST.json").write_text(json.dumps({k: report[k] for k in ("stamp", "code_revision", "stores", "chroma")}, indent=2), encoding="utf-8")
    print(json.dumps(checks, indent=2, default=str))
    print("report:", OUT / "backup_restore_report.json")

if __name__ == "__main__":
    main()
