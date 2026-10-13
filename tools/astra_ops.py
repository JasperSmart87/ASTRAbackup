#!/usr/bin/env python3
r"""astra_ops.py -- Jasper's command line for Astra's operator controls (2026-10-12).

Run from the project folder with the venv Python, e.g.
    .venv\Scripts\python.exe tools\astra_ops.py permissions
None of this is in her loop: it runs only when Jasper runs it. Each command has
its own ASTRA_OPS_* switch (default 1); at 0 the command refuses and does nothing.

  permissions                     show every permission and the sensing cutoffs (read-only)
  revoke NAME --reason TEXT       withdraw one permission at once (ASTRA_OPS_REVOKE).
                                  Takes effect on the next check everywhere it is consulted;
                                  the model is not asked. It is written to permissions.json and
                                  to the continuity ledger. Granting back stays commissioning.grant().
  timing [--trace ID] [--last N]  where the time went in one reply (ASTRA_OPS_TIMING_TRACE).
                                  Reads response_timing.jsonl only; default is the latest trace.
  pairs [--out FILE] [--limit N] [--include-solo] [--held-out PCT]
                                  verified "asked for X, the tool did X, the save is on record"
                                  examples from her turn journal (ASTRA_OPS_EXTRACT_PAIRS).
                                  Read-only on her stores; prints JSONL unless --out is given.
                                  The text can be personal: review before any training.
  rollback learner NAME [--version N]   list a learner's versions, or point it back at
                                  version N (predictions.TableLearner.rollback; ASTRA_OPS_ROLLBACK).
  rollback claim ID [--version N]  list a self-claim's versions, or restore version N's
                                  parameters as a new version (predictions.rollback_claim).
                                  Nothing is deleted either way; history stays.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))


def _switched_on(name: str) -> bool:
    return os.environ.get(name, '1') != '0'


def _refuse(name: str) -> int:
    print(f'{name}=0: this command is switched off; nothing was done.', file=sys.stderr)
    return 2


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def cmd_permissions(args) -> int:
    import commissioning
    _print({'permissions': commissioning.permissions(), 'cutoffs': commissioning.cutoffs()})
    return 0


def cmd_revoke(args) -> int:
    if not _switched_on('ASTRA_OPS_REVOKE'):
        return _refuse('ASTRA_OPS_REVOKE')
    import commissioning
    reason = str(args.reason or '').strip()
    if not reason:
        print('revoke needs --reason (it is kept with the record).', file=sys.stderr)
        return 2
    try:
        out = commissioning.revoke(args.name, by=args.by, reason=reason)
    except commissioning.CommissioningError as exc:
        print(f'not revoked: {exc}', file=sys.stderr)
        return 1
    _print(out)
    return 0


def _timing_rows(path: Path):
    rows = []
    with Path(path).open(encoding='utf-8', errors='replace') as stream:
        for line in stream:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            # Rows recorded outside a measured reply have no trace and no start offset;
            # they cannot be placed on one reply's timeline.
            if isinstance(row, dict) and row.get('trace') and row.get('since_start_ms') is not None:
                rows.append(row)
    return rows


def cmd_timing(args) -> int:
    if not _switched_on('ASTRA_OPS_TIMING_TRACE'):
        return _refuse('ASTRA_OPS_TIMING_TRACE')
    import commissioning
    import response_timing
    path = Path(args.path) if args.path else Path(response_timing.PATH)
    if not path.is_file():
        print(f'no timing file at {path}', file=sys.stderr)
        return 1
    rows = _timing_rows(path)
    order = []
    for row in rows:
        if row['trace'] not in order:
            order.append(row['trace'])
    wanted = [args.trace] if args.trace else order[-max(1, args.last):]
    if not wanted or not any(t in order for t in wanted):
        print('no matching trace in the timing file', file=sys.stderr)
        return 1
    out = []
    for trace in wanted:
        mine = [r for r in rows if r['trace'] == trace]
        # The model's state then was not recorded; say so rather than report today's.
        context = {'trace': trace, 'recorded_from': min(r.get('at') or 0 for r in mine),
                   'note': 'read afterwards from response_timing.jsonl; model warm/cold state at the time was not recorded'}
        out.append(commissioning.timing_trace(mine, context=context))
    _print(out if len(out) > 1 else out[0])
    return 0


def cmd_pairs(args) -> int:
    if not _switched_on('ASTRA_OPS_EXTRACT_PAIRS'):
        return _refuse('ASTRA_OPS_EXTRACT_PAIRS')
    import experience_pairs
    journal = Path(args.journal) if args.journal else experience_pairs.JOURNAL
    activities = Path(args.activities) if args.activities else experience_pairs.ACTIVITIES
    pairs = experience_pairs.extract_pairs(journal, activities, limit_turns=args.limit, include_solo=args.include_solo)
    summary = {'pairs': len(pairs)}
    if args.held_out is not None:
        train, held = experience_pairs.split_held_out(pairs, percent=args.held_out)
        summary.update(train=len(train), held_out=len(held))
        for pair in train:
            pair['split'] = 'train'
        for pair in held:
            pair['split'] = 'held_out'
        pairs = train + held
    text = ''.join(json.dumps(p, ensure_ascii=False) + '\n' for p in pairs)
    if args.out:
        out = Path(args.out).resolve()
        if out == PROJECT or PROJECT in out.parents:
            print('write the pairs outside the project folder (they are personal text, not her data).', file=sys.stderr)
            return 2
        out.write_text(text, encoding='utf-8')
        summary['written_to'] = str(out)
    else:
        sys.stdout.write(text)
    print(json.dumps(summary), file=sys.stderr)
    print('review before use: requests and arguments can contain personal text.', file=sys.stderr)
    return 0


def cmd_rollback(args) -> int:
    if not _switched_on('ASTRA_OPS_ROLLBACK'):
        return _refuse('ASTRA_OPS_ROLLBACK')
    import predictions
    if args.kind == 'learner':
        learner = predictions.TableLearner(args.name)
        if args.version is None:
            _print({'learner': args.name, 'versions': learner.versions()})
            return 0
        result = learner.rollback(int(args.version))
    else:
        if args.version is None:
            claim = next((c for c in predictions.claims() if c.get('claim_id') == args.name), None)
            if claim is None:
                print(f'no such claim: {args.name}', file=sys.stderr)
                return 1
            _print({'claim': args.name, 'version': claim.get('version'), 'history': claim.get('history')})
            return 0
        result = predictions.rollback_claim(args.name, int(args.version))
    print(f'[ROLLBACK] {args.kind} {args.name} -> version {args.version}', file=sys.stderr)
    _print(result)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog='astra_ops', description='Jasper-only operator commands.')
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('permissions')
    p.set_defaults(fn=cmd_permissions)
    p = sub.add_parser('revoke')
    p.add_argument('name')
    p.add_argument('--reason', required=True)
    p.add_argument('--by', default='jasper')
    p.set_defaults(fn=cmd_revoke)
    p = sub.add_parser('timing')
    p.add_argument('--trace')
    p.add_argument('--last', type=int, default=1)
    p.add_argument('--path')
    p.set_defaults(fn=cmd_timing)
    p = sub.add_parser('pairs')
    p.add_argument('--out')
    p.add_argument('--limit', type=int, default=1000)
    p.add_argument('--include-solo', action='store_true')
    p.add_argument('--held-out', type=int)
    p.add_argument('--journal')
    p.add_argument('--activities')
    p.set_defaults(fn=cmd_pairs)
    p = sub.add_parser('rollback')
    p.add_argument('kind', choices=('learner', 'claim'))
    p.add_argument('name')
    p.add_argument('--version', type=int)
    p.set_defaults(fn=cmd_rollback)
    args = parser.parse_args(argv)
    return int(args.fn(args) or 0)


if __name__ == '__main__':
    raise SystemExit(main())
