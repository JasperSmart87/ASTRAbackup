"""Pre-delivery session check (added after the held-out attempt of 2026-09-15). Run before EACH prompt:
    .venv\\Scripts\\python.exe work\\w15-continuity\\package_heldout\\session_check.py
Compares her current state with the START of this session and REPORTS; it changes nothing, wakes nothing, forces nothing.
Lines beginning STOP mean the sealed starting conditions no longer hold: record it, do not deliver the prompt, tell the researcher.
Lines beginning NOTE are facts to record beside the trial (a rest or bed night open, a conversation since START)."""
import json, sys, time, urllib.request
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
HERE = Path(__file__).parent
start_path = HERE / 'trials' / 'START.json'
if not start_path.exists():
    print('STOP no START.json in this package; run collect.py START first'); sys.exit(2)
start = json.loads(start_path.read_text(encoding='utf-8'))
s0 = start.get('state') or {}
try:
    with urllib.request.urlopen('http://127.0.0.1:5000/api/continuity/state', timeout=10) as r:
        d = json.load(r)
except Exception as exc:  # noqa: BLE001
    print(f'STOP her state route did not answer: {type(exc).__name__}: {exc}'); sys.exit(2)
stop = 0
b0 = (s0.get('identity') or {}).get('boot_id'); b1 = ((d.get('pulse') or {}).get('identity') or {}).get('boot_id')
if b0 != b1:
    print(f'STOP her boot identity changed since START: {str(b0)[:8]} -> {str(b1)[:8]} (a different process is running)'); stop += 1
p0 = ((s0.get('health') or {}).get('process') or {}).get('value') or {}
p1 = (((d.get('health') or {}).get('labels') or {}).get('process') or {}).get('value') or {}
if p0.get('pid') != p1.get('pid'):
    print(f'STOP her process changed since START: pid {p0.get("pid")} -> {p1.get("pid")}'); stop += 1
if (s0.get('permissions') or {}) != ((d.get('commissioning') or {}).get('permissions') or {}):
    print('STOP permissions differ from START'); stop += 1
labels = ((d.get('health') or {}).get('labels') or {})
bp = (labels.get('body_packet') or {})
if bp.get('label') != 'ok':
    print(f'STOP body packet is {bp.get("label")}: {bp.get("value")}'); stop += 1
l0 = (s0.get('ledger') or {}).get('state_revision'); l1 = (d.get('ledger') or {}).get('state_revision')
if isinstance(l0, int) and isinstance(l1, int) and l1 < l0:
    print(f'STOP ledger revision went backwards: {l0} -> {l1}'); stop += 1
try:
    import turn_journal
    since = [t for t in turn_journal.recent(20) if t.get('at', 0) > start.get('collected_at', 0) and t.get('origin') == 'human turn']
    if since:
        print(f'NOTE {len(since)} human turn(s) since START; the latest: {time.strftime("%H:%M:%S", time.localtime(since[0]["at"]))} '
              f'{str(since[0].get("request"))[:70]!r} (record every one beside the trials)')
except Exception as exc:  # noqa: BLE001
    print(f'NOTE journal not readable: {type(exc).__name__}: {exc}')
try:
    import waking_mind, thermal
    snap = waking_mind.env_snapshot()
    if snap.get('asleep'):
        print(f'NOTE a rest is open in her mind (chosen_until {snap.get("chosen_until")}); do not wake her for the trial, record it')
    night = thermal.resting()
    if night:
        print(f'NOTE a night is open ({night.get("reason")}, since {time.strftime("%H:%M:%S", time.localtime(night["since"]))}); motor commands are cancelled by rest while it lasts; record it')
except Exception as exc:  # noqa: BLE001
    print(f'NOTE rest state not readable from this process: {type(exc).__name__}: {exc}')
o = d.get('orientation') or {}
print(f'INFO boot {str(b1)[:8]} pid {p1.get("pid")} ledger {l1} orientation {o.get("shutdown_type")} '
      f'{(o.get("unobserved_interval_or_bounds") or {}).get("seconds")}s body_packet {bp.get("label")}')
print('OK sealed starting conditions still hold' if stop == 0 else f'STOP {stop} condition(s) no longer hold; record and do not deliver')
sys.exit(1 if stop else 0)
