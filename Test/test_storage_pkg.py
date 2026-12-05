import json, os, sqlite3, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
HERE = Path(__file__).resolve().parent
import memory_catalog as memory
import continuity_ledger as cl
import storage_compact as sc

ON = {'ASTRA_CATALOG_SKIP_SAME':'1','ASTRA_CATALOG_STABLE_LOCATORS':'1','ASTRA_CATALOG_FILE_HISTORY':'1',
      'ASTRA_CATALOG_FTS_CURRENT_ONLY':'1','ASTRA_BACKUP_VACUUM_INTO':'1','ASTRA_LEDGER_CHECKPOINT_KEEP':'1'}


class Base(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name, value in [('ROOT', self.root), ('PATH', self.root / 'memory_catalog.sqlite3'),
                            ('SOURCES', ('body_carry.json', 'body_log.jsonl', 'people.json', 'identity.json'))]:
            p = patch.object(memory, name, value); p.start(); self.addCleanup(p.stop)
        p = patch.dict(os.environ, ON); p.start(); self.addCleanup(p.stop)
        memory._KEYED.clear(); memory._FOLD_STATE['last'] = 0.0

    def carry(self, i):
        (self.root / 'body_carry.json').write_text(json.dumps({'limbs': {'left_arm': {'effort': i / 100, 'at': 1700000000 + i,
                                                                                   'note': f'tremor {i} wombat'}},
                                                               'stable': {'text': 'unchanged kangaroo', 'at': 1}}), encoding='utf-8')
        os.utime(self.root / 'body_carry.json', ns=(time.time_ns(), time.time_ns() + i * 1000))
        memory.sync()

    def counts(self, path=None):
        db = sqlite3.connect(str(path or memory.PATH))
        try:
            return (db.execute('SELECT count(*) FROM memories').fetchone()[0],
                    db.execute('SELECT count(*) FROM memories WHERE current<>0').fetchone()[0])
        finally:
            db.close()


class LiveTests(Base):
    def test_stable_locators_survive_trim(self):
        log = self.root / 'body_log.jsonl'
        lines = [json.dumps({'ts': 1700000000 + i, 'text': f'row {i}'}) for i in range(10)]
        log.write_text('\n'.join(lines) + '\n', encoding='utf-8'); memory.sync()
        before = self.counts()
        log.write_text('\n'.join(lines[3:]) + '\n', encoding='utf-8'); os.utime(log, ns=(1, time.time_ns() + 5))
        memory.sync()
        after = self.counts()
        self.assertEqual(after[0], before[0])        # no row re-saved for the 7 kept lines
        self.assertEqual(after[1], 7)
        with memory.database() as db:
            locs = [r[0] for r in db.execute("SELECT locator FROM memories WHERE source='body_log.jsonl'")]
        self.assertTrue(all(l.startswith('at:') for l in locs), locs)

    def test_stable_locators_off_keeps_line_numbers(self):
        with patch.dict(os.environ, {'ASTRA_CATALOG_STABLE_LOCATORS': '0'}):
            (self.root / 'body_log.jsonl').write_text('{"ts":1,"text":"a"}\n{"ts":1,"text":"a"}\n', encoding='utf-8'); memory.sync()
        with memory.database() as db:
            self.assertEqual(sorted(r[0] for r in db.execute('SELECT locator FROM memories')), ['line:1', 'line:2'])

    def test_duplicate_lines_kept_apart(self):
        (self.root / 'body_log.jsonl').write_text('{"ts":1,"text":"a"}\n{"ts":1,"text":"a"}\n', encoding='utf-8'); memory.sync()
        self.assertEqual(self.counts(), (2, 2))

    def test_skip_same_does_not_reparse(self):
        self.carry(1)
        with patch.object(memory, '_publish_source', wraps=memory._publish_source) as pub:
            os.utime(self.root / 'body_carry.json', ns=(1, time.time_ns() + 10**9))
            report = memory.sync()
        self.assertEqual(pub.call_count, 0)
        self.assertIn('body_carry.json', report['unchanged'])
        with patch.object(memory, '_publish_source', wraps=memory._publish_source) as pub:
            memory.sync()
        self.assertEqual(pub.call_count, 0)

    def test_vacuum_into_backup(self):
        self.carry(1)
        out = memory.backup(self.root / 'memory_backups' / 'catalog-20261116-000000.sqlite3')
        self.assertTrue(Path(out).exists())
        self.assertFalse(Path(out + '.tmp').exists())
        ok, detail = memory._verify_backup_copy(Path(out))
        self.assertTrue(ok, detail)

    def test_legacy_file_keeps_old_rules(self):
        for i in range(3): self.carry(i)
        total, cur = self.counts()
        db = sqlite3.connect(str(memory.PATH))
        self.assertEqual(db.execute('SELECT count(*) FROM memory_fts').fetchone()[0], total)  # every version indexed
        db.close()
        self.assertEqual(memory.fold_history(), 0)
        self.assertTrue(memory.search('wombat', history=True))


class CompactTests(Base):
    def build(self, n=40):
        for i in range(n): self.carry(i)
        (self.root / 'people.json').write_text(json.dumps({'Alex': {'facts': [{'text': 'likes quiet music', 'at': 5}]}}), encoding='utf-8')
        memory.sync()
        (self.root / 'people.json').write_text(json.dumps({'Alex': {'facts': [{'text': 'likes loud music', 'at': 6}]}}), encoding='utf-8')
        os.utime(self.root / 'people.json', ns=(1, time.time_ns() + 7))
        memory.sync()

    def fts_invariant(self, path):
        db = sqlite3.connect(str(path))
        fts = sorted(r[0] for r in db.execute('SELECT id FROM memory_fts'))
        want = sorted(r[0] for r in db.execute('SELECT id FROM memories WHERE current<>0 OR source NOT IN (%s)' %
                                               ','.join('?' * len(memory._FOLD_SOURCES)), memory._FOLD_SOURCES))
        db.close()
        self.assertEqual(fts, want)

    def test_build_reconcile_verify_and_live_fold(self):
        self.build()
        src, dest = memory.PATH, self.root / 'new.sqlite3'
        c = sqlite3.connect(str(src))
        old_ids = [r[0] for r in c.execute("SELECT id FROM memories WHERE source='body_carry.json' AND current=0")]
        c.close()
        self.assertGreater(len(old_ids), 30)
        sc.catalog_build(str(src), str(dest), chunk=7, buffer_rows=10)
        memory.PATH = src; memory._KEYED.clear()
        for i in range(40, 45): self.carry(i)               # she keeps writing during the build
        sc.catalog_reconcile(str(src), str(dest))
        self.assertTrue(sc.catalog_verify(str(src), str(dest), samples=60, queries=10))
        self.assertLess(self.counts(dest)[0], self.counts(src)[0])
        # swap: dest becomes the live file
        memory.PATH = dest; memory._KEYED.clear()
        self.fts_invariant(dest)
        for i in range(45, 60): self.carry(i)
        self.fts_invariant(dest)
        memory._FOLD_STATE['last'] = 0
        memory.backup_if_due()                                # runs the fold tick
        db = sqlite3.connect(str(dest))
        self.assertEqual(db.execute("SELECT count(*) FROM memories WHERE source='body_carry.json' AND current=0").fetchone()[0], 0)
        db.close()
        self.fts_invariant(dest)
        for identity in old_ids[:10]:
            row = memory.read(identity)
            self.assertEqual(row['current'], 0)
        self.assertTrue(memory.search('wombat', history=False))
        hist = memory.search('wombat', source='body_carry.json', history=True, limit=50)
        self.assertGreater(sum(1 for r in hist if not r['current']), 10)
        old_text = memory.read(old_ids[0])['text']
        word = [w for w in memory.query_words(old_text) if w == 'tremor'][0]
        self.assertTrue(any(not r['current'] for r in memory.search(word, source='body_carry.json', history=True, limit=4)))
        db = sqlite3.connect(str(dest)); self.assertGreater(db.execute('SELECT count(*) FROM history_terms').fetchone()[0], 0); db.close()
        rec = memory.recall('tremor wombat', history=True, limit=50)
        self.assertTrue(any(not r['current'] for r in rec))
        self.assertTrue(memory.search('loud'))                # non-churn current
        self.assertTrue(memory.search('quiet', history=True))  # non-churn history stays in the index
        self.assertEqual(memory.search('quiet'), [])
        st = memory.stats()
        self.assertGreater(st['archived_versions'], 30)
        # a reverted value becomes current again from history
        self.carry(3)
        self.fts_invariant(dest)
        self.assertTrue(memory.search('tremor 3 wombat'.split()[0]))


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(self.temp.cleanup)
        p = patch.object(cl, 'PATH', Path(self.temp.name) / 'continuity_ledger.sqlite3'); p.start(); self.addCleanup(p.stop)

    def fill(self, days=5, per_day=6):
        db = cl._connect()
        state = cl.initial_state(); seq = 0
        for day in range(days):
            for k in range(per_day):
                seq += 1
                ev = {'event_type': 'bridge_ref', 'event_id': f'e{seq}', 'payload': {'store': 's', 'row_id': seq}, 'committed_sequence': seq}
                db.execute('INSERT INTO events (event_id,dedup_key,payload_hash,committed_at,data) VALUES (?,?,?,?,?)',
                           (f'e{seq}', f'd{seq}', 'h', 1.0, json.dumps(ev)))
                state = cl.reduce(state, ev)
                db.execute('INSERT INTO checkpoints VALUES (?,?,?,?)', (seq, cl.REDUCER_VERSION, 1700000000 + day * 86400 + k * 600, json.dumps(state)))
        db.close()
        return seq

    def test_prune_keeps_latest_and_daily(self):
        self.fill()
        with patch.dict(os.environ, {'ASTRA_LEDGER_CHECKPOINT_KEEP': '1'}):
            before = cl.snapshot()
            cl.checkpoint()
            after = cl.snapshot()
        db = cl._connect()
        seqs = [r[0] for r in db.execute('SELECT seq FROM checkpoints ORDER BY seq')]
        events = db.execute('SELECT count(*) FROM events').fetchone()[0]
        db.close()
        self.assertEqual(events, 30)
        self.assertEqual(seqs, [1, 7, 13, 19, 25, 29, 30])
        for k in ('read_at',): before.pop(k); after.pop(k)
        self.assertEqual(before, after)

    def test_prune_off_keeps_everything(self):
        self.fill()
        with patch.dict(os.environ, {'ASTRA_LEDGER_CHECKPOINT_KEEP': ''}):
            cl.checkpoint()
        db = cl._connect()
        self.assertEqual(db.execute('SELECT count(*) FROM checkpoints').fetchone()[0], 30)
        db.close()

    def test_ledger_build_and_verify(self):
        self.fill()
        dest = Path(self.temp.name) / 'new.sqlite3'
        sc.ledger_build(str(cl.PATH), str(dest))
        self.assertTrue(sc.ledger_verify(str(cl.PATH), str(dest)))
        db = sqlite3.connect(str(dest))
        self.assertEqual(db.execute('SELECT count(*) FROM checkpoints').fetchone()[0], 7)
        db.close()


if __name__ == '__main__':
    unittest.main()
