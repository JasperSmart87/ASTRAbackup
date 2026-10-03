"""Verify source and SQLite restoration on a separate copy, never on live stores."""
from pathlib import Path
import hashlib
import json
import py_compile
import sqlite3
import subprocess
import zipfile
from contextlib import closing

root = Path(__file__).resolve().parents[2]
out = Path(__file__).parent
copy = out/'restore-copy'
copy.mkdir(exist_ok=True)
names = subprocess.check_output(['git', 'ls-files', '--modified', '--others', '--exclude-standard', '-z'], cwd=root).decode().split('\0')
names = sorted({n for n in names if n and not n.startswith(('work/', 'memory_backups/'))
                and Path(n).suffix in ('.py', '.html', '.bat', '.txt', '.mjs', '.js')})
hashes = {}
with zipfile.ZipFile(out/'current-source.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
    for name in names:
        data = (root/name).read_bytes()
        archive.writestr(name, data)
        hashes[name] = hashlib.sha256(data).hexdigest()
with zipfile.ZipFile(out/'current-source.zip') as archive:
    assert archive.testzip() is None
    for name in names:
        target = (copy/name).resolve()
        target.relative_to(copy.resolve())
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(archive.read(name))
        assert hashlib.sha256(target.read_bytes()).hexdigest() == hashes[name]
        if target.suffix == '.py':
            py_compile.compile(str(target), doraise=True)
stores = {}
for name in ['activities.sqlite3', 'turn_journal.sqlite3', 'memory_catalog.sqlite3', 'world.sqlite3']:
    if not (root/name).exists():
        continue
    target = copy/name
    with closing(sqlite3.connect((root/name).as_uri()+'?mode=ro', uri=True)) as source, \
         closing(sqlite3.connect(target)) as dest:
        source.backup(dest)
        assert dest.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        tables = [r[0] for r in dest.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        stores[name] = {'integrity': 'ok', 'tables': tables, 'bytes': target.stat().st_size}
report = {'source_files': len(names), 'source_hashes': hashes, 'restored_python_compiles': True,
          'sqlite_copies': stores, 'scope': 'Source and database copy restore. Full model and multi-day recovery not proven.'}
import sys
sys.path.insert(0, str(root))
from unittest.mock import patch
import people
import person_memory
original = (root/'people.json').read_bytes()
person_copy = copy/'people.json'
person_copy.write_text('{broken', encoding='utf-8')
with patch.object(people, 'STATE_PATH', str(person_copy)), patch.object(people, 'BASE', str(copy)):
    try:
        person_memory.introduce('Restore check must not be saved')
        raise AssertionError('Corrupt state was accepted')
    except ValueError:
        pass
    assert person_copy.read_text() == '{broken'
    person_copy.write_bytes(original)
    assert people._load() == json.loads(original)
report['people_copy'] = {'corrupt_write_blocked': True, 'restored_sha256': hashlib.sha256(person_copy.read_bytes()).hexdigest(),
                         'matches_original': person_copy.read_bytes() == original}
from PIL import Image
brush = root/'astra_workspace'/'brush'
artifacts = [brush/name for name in ('canvas.json', 'canvas.png', 'canvas_state.json', 'sensorimotor.jsonl')]
artifacts += sorted((brush/'paintings').glob('*.png'))
artifact_hashes = {}
for source in artifacts:
    if not source.exists():
        continue
    relative = source.relative_to(root)
    target = (copy/relative).resolve()
    target.relative_to(copy.resolve())
    target.parent.mkdir(parents=True, exist_ok=True)
    data = source.read_bytes()
    target.write_bytes(data)
    assert target.read_bytes() == data
    if target.suffix == '.png':
        with Image.open(target) as restored:
            restored.verify()
    elif target.suffix == '.json':
        json.loads(data)
    elif target.suffix == '.jsonl':
        for line in data.decode('utf-8-sig').splitlines():
            if line.strip():
                json.loads(line)
    artifact_hashes[str(relative)] = hashlib.sha256(data).hexdigest()
report['brush_artifacts'] = {'files': len(artifact_hashes), 'hashes': artifact_hashes, 'restored_and_validated': True}
(out/'restore-evidence.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
print(json.dumps({'source_files': len(names), 'restored_python_compiles': True,
                  'sqlite_stores': list(stores)}, indent=2))
