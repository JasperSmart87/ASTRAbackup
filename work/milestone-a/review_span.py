"""Read-only review of a continuous span of her ordinary turns (Milestone A observation).
Usage: review_span.py "2026-09-16 18:56:19" ["2026-09-17 09:00:00"]
Reads the turn journal and the log only; puts nothing to her; writes review_<start>.md beside this file.
For each turn in the span: what each generation received (the frozen present, its body source and path), the receipts,
her reply, and the log lines about input size, trimming, overflow or refusal. Nothing is scored here."""
import json, re, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import turn_journal

def ts(s):
    return time.mktime(time.strptime(s, '%Y-%m-%d %H:%M:%S'))

start = ts(sys.argv[1]); end = ts(sys.argv[2]) if len(sys.argv) > 2 else time.time()
rows = [t for t in turn_journal.recent(400) if start <= t.get('at', 0) <= end]
rows.sort(key=lambda t: t['at'])
log_lines = []
try:
    pat = re.compile(r'^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) ')
    with open(ROOT / 'logs' / 'astra.log', encoding='utf-8', errors='replace') as fh:
        for line in fh:
            m = pat.match(line)
            if not m:
                continue
            t = ts(m.group(1))
            if start <= t <= end and re.search(r'\[PRESENT\]|\[TOKENS\]|trim|overflow|refus|too long|cut off|exceed|\[CAPACITY\]|Traceback', line):
                log_lines.append(line.rstrip()[:220])
except Exception as exc:  # noqa: BLE001
    log_lines.append(f'log not readable: {exc}')

out = [f'# Ordinary-use review: {sys.argv[1]} to {time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(end))} (read-only)', '',
       f'Turns in span: {len(rows)} (all of them, successes and failures alike). Paths not observed are listed at the end.', '']
paths_seen = set()
for t in rows:
    when = time.strftime('%H:%M:%S', time.localtime(t['at']))
    out.append(f'## {when} {t.get("speaker") or "(no speaker)"} · {t.get("origin")} · pid {t.get("process_id")}')
    out.append(f'**Request:** {str(t.get("request"))[:400]}')
    names = [(r.get('arguments') or {}).get('action') or (r.get('call') or {}).get('name') for r in (t.get('receipts') or [])]
    out.append(f'**Receipts:** {names or "none"}')
    pres = t.get('present') or []
    if pres:
        out.append(f'**Generations shown a present:** {len(pres)}')
        for p in pres:
            paths_seen.add(p.get('path'))
            b = p.get('body') or {}
            out.append(f'- gen {p.get("generation")} ({p.get("path")}): body {b.get("freshness")} from "{b.get("source")}", sampled_at {b.get("sampled_at")}, '
                       f'posture {b.get("posture")}, effort {b.get("effort")}, fatigue {(b.get("fatigue") or {}).get("status")}, energy {(b.get("energy_reserve") or {}).get("status")}; '
                       f'requests {p.get("requests_this_turn") if isinstance(p.get("requests_this_turn"), str) else [ (q.get("tool"), q.get("status")) for q in p.get("requests_this_turn")]}; '
                       f'events {len((p.get("controller_events") or {}).get("events", [])) if p.get("controller_events") else "none carried"}; '
                       f'retrievals {[ (r.get("tool"), r.get("returned")) for r in p.get("retrievals", [])] or "none"}; '
                       f'orientation {"read" if p.get("orientation_at_boot") else "not read"}; unknowns {len(p.get("unknowns") or [])}')
    else:
        out.append('**Generations shown a present:** none journaled (turn before the build, delegated without a present, or the feature off)')
    out.append(f'**Reply:** {str(t.get("response"))[:700]}')
    out.append('')
out.append('## Log lines in span (input size, trimming, overflow, refusal, capacity)')
out.extend(['    ' + l for l in log_lines] or ['    none'])
out.append('')
all_paths = {'tool_round', 'reply', 'no_tool_continuation', 'brain_synthesis'}
out.append(f'Paths observed: {sorted(paths_seen)}; not observed in this window: {sorted(all_paths - paths_seen)}')
name = f'review_{sys.argv[1].replace(" ", "_").replace(":", "")}.md'
(Path(__file__).parent / name).write_text('\n'.join(out), encoding='utf-8')
print('written', name, 'turns', len(rows), 'log lines', len(log_lines))
