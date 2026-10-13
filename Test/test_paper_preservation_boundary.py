"""Actual manuscript routines with temporary research books and no app startup."""
import copy
import importlib.util
import json
from pathlib import Path
import sys
import types
import textwrap
from unittest.mock import Mock
from concurrent.futures import ThreadPoolExecutor

import pytest


@pytest.fixture
def paper(monkeypatch):
    monkeypatch.setitem(sys.modules, 'atomic_io', types.SimpleNamespace(replace_with_retry=lambda a,b:Path(a).replace(b)))
    source=Path(__file__).resolve().parent.parent/'paper.py'
    spec=importlib.util.spec_from_file_location('actual_paper_boundary',source)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize('file,payload',[
    ('claims.json',b'{broken'),('claims.json',b'[]'),
    ('claims.json',b'{"claims":["bad"]}'),
    ('claims.json',b'{"claims":[{"text":"kept", "confidence":NaN}]}'),
    ('references.json',b'{broken'),('references.json',b'{"references":"bad"}')])
def test_invalid_existing_research_book_is_never_reseeded(paper,tmp_path,file,payload):
    root=tmp_path/'paper'
    root.mkdir()
    path=root/file
    path.write_bytes(payload)
    book=paper.Paper(str(root))
    book.add_claim('A new attempted claim')
    with pytest.raises(paper.PaperStoreUnavailable):
        book.save()
    assert path.read_bytes()==payload
    assert not (root/'paper.md').exists()


def test_existing_read_failure_retains_bytes_and_reports_unavailable(paper,tmp_path,monkeypatch):
    root=tmp_path/'paper'
    book=paper.Paper(str(root))
    book.add_claim('Original evidence')
    book.save()
    path=root/'claims.json'
    before=path.read_bytes()
    real_open=open
    def blocked(target,*args,**kwargs):
        if Path(target)==path and (not args or 'r' in args[0]):
            raise PermissionError('fixture unavailable')
        return real_open(target,*args,**kwargs)
    monkeypatch.setattr(paper,'open',blocked,raising=False)
    unavailable=paper.Paper(str(root))
    with pytest.raises(paper.PaperStoreUnavailable): unavailable.save()
    assert path.read_bytes()==before


def test_book_corrupted_after_load_blocks_all_companion_writes(paper,tmp_path):
    root=tmp_path/'paper'
    book=paper.Paper(str(root))
    book.add_claim('Original evidence')
    book.save()
    claims=(root/'claims.json').read_bytes()
    markdown=(root/'paper.md').read_bytes()
    (root/'references.json').write_bytes(b'wrong')
    book.add_claim('Attempted replacement')
    with pytest.raises(paper.PaperStoreUnavailable): book.save()
    assert (root/'claims.json').read_bytes()==claims
    assert (root/'paper.md').read_bytes()==markdown
    assert (root/'references.json').read_bytes()==b'wrong'


def test_unknown_or_ambiguous_evidence_never_selects_newest_or_sole(paper,tmp_path):
    book=paper.Paper(str(tmp_path/'paper'))
    book.add_claim('Circle topology at chosen filtration scale')
    assert book.resolve_record_target('C99','unrelated quantum entanglement') is None
    book.add_claim('Sierpinski box count dimension near 1.585')
    assert book.resolve_record_target('C99','') is None
    assert book.resolve_record_target('C99','unrelated quantum entanglement') is None
    assert 'Sierpinski' in book.resolve_record_target('C99','sierpinski box count dimension measured 1.5899')['text']
    assert book.resolve_record_target('C1','explicit target chosen')['id']=='C1'
    book.add_claim('Sierpinski box count dimension near 1.586')
    assert book.resolve_record_target('C99','sierpinski box count dimension measured') is None


def test_invalid_scientific_record_blocks_export_and_rotation(paper,tmp_path):
    root=tmp_path/'paper'
    book=paper.Paper(str(root))
    book.add_claim('Current finding')
    book.save()
    ledger=Path(paper.scientific_record_path(str(root)))
    ledger.write_bytes(b'{invalid ledger')
    with pytest.raises(paper.PaperStoreUnavailable): paper.export_scientific_record(str(root))
    assert paper.archive_paper(str(root)) is False
    assert root.exists() and ledger.read_bytes()==b'{invalid ledger'
    assert not (tmp_path/'paper_archive').exists()


def test_reused_local_id_retains_distinct_historical_claim_and_origin(paper,tmp_path):
    root=tmp_path/'paper'
    book=paper.Paper(str(root))
    book.add_claim('A new finding with reused C1')
    book.save()
    old={'id':'C1','text':'Different historical finding','status':'supported','confidence':0.9,
         'evidence':[{'ref':'historic measured result'}],'sources':['tool'],'unknown_original_field':'retained'}
    ledger=Path(paper.scientific_record_path(str(root)))
    ledger.write_text(json.dumps({'claims':[old],'meta':{'previous_origin':'kept'}}))
    paper.export_scientific_record(str(root))
    first=json.loads(ledger.read_text())
    assert first['claims'][0]==old
    assert len(first['claims'])==2 and first['claims'][1]['id']!='C1'
    assert first['meta']['previous_origin']=='kept'
    paper.export_scientific_record(str(root))
    assert len(json.loads(ledger.read_text())['claims'])==2


def test_full_claim_text_not_prefix_and_evidence_revisions_are_preserved(paper,tmp_path):
    root=tmp_path/'paper'
    book=paper.Paper(str(root))
    prefix='Shared wording '*20
    first=book.add_claim(prefix+'first distinct conclusion')
    second=book.add_claim(prefix+'second distinct conclusion')
    book.attach_evidence(first,'experiment','old measurement',result='old=1')
    book.save()
    paper.export_scientific_record(str(root))
    book.attach_evidence(first,'experiment','new measurement',result='new=2')
    book.save()
    paper.export_scientific_record(str(root))
    ledger=json.loads(Path(paper.scientific_record_path(str(root))).read_text())
    assert len(ledger['claims'])==2
    entry=next(row for row in ledger['claims'] if row['id']==first)
    assert [row['result'] for row in entry['evidence']]==['old=1','new=2']
    assert entry['meta']['scientific_history'][0]['evidence'][0]['result']=='old=1'
    assert entry['meta']['scientific_history'][0]['id']==first
    assert paper.hydrate_paper_from_scientific_record(str(tmp_path/'another'/'paper'))==0


def test_real_archive_hydrates_claim_without_mutating_nested_source(paper,tmp_path):
    root=tmp_path/'paper'
    book=paper.Paper(str(root))
    cid=book.add_claim('An open question to carry across rotation')
    book.save()
    assert paper.archive_paper(str(root)) is True
    ledger_path=Path(paper.scientific_record_path(str(root)))
    ledger=json.loads(ledger_path.read_text())
    assert 'carried_across_rotation' not in ledger['claims'][0]['meta']
    assert paper.Paper(str(root)).get_claim(cid)['meta']['carried_across_rotation'] is True


def test_unique_atomic_temporary_files_support_independent_parallel_books(paper,tmp_path):
    def write(number):
        book=paper.Paper(str(tmp_path/str(number)))
        book.add_claim(f'Claim {number}')
        assert book.save() is True
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write,range(24)))
    assert len(list(tmp_path.glob('*/claims.json')))==24
    assert not list(tmp_path.rglob('*.tmp'))


def test_pure_shared_schema_helpers_do_not_read_or_change_caller_data(paper):
    data={'claims':[{'text':'Original','extra':{'field':'preserved'}}],'extra':'preserved'}
    before=copy.deepcopy(data)
    assert paper.validate_paper_data(data) is data
    assert data==before
    assert paper.validate_references_data({'references':[{'source':'Actual reference'}]})['references']


def test_unknown_reference_metadata_survives_save_and_invalid_refs_block_rotation(paper,tmp_path):
    root=tmp_path/'paper'
    book=paper.Paper(str(root))
    book.add_claim('Current finding')
    book.save()
    path=root/'references.json'
    path.write_text(json.dumps({'references':[{'source':'kept'}],'unknown_metadata':{'origin':'preserved'}}))
    paper.Paper(str(root)).save()
    assert json.loads(path.read_text())['unknown_metadata']=={'origin':'preserved'}
    path.write_bytes(b'invalid retained book')
    assert paper.archive_paper(str(root)) is False
    assert root.exists() and path.read_bytes()==b'invalid retained book'


def test_actual_executor_record_block_respects_refused_target_and_reports_real_save(paper,tmp_path):
    source=Path(__file__).resolve().parent.parent/'dream_exec.py'
    text=source.read_text(encoding='utf-8-sig')
    start=text.index('                paper = self._open_paper()\n                _auto_bound = False')
    end=text.index('\n            elif verb == "CITE":',start)
    function='def record(self,cid,result,kind,artifact_ref=""):\n'+textwrap.indent(textwrap.dedent(text[start:end]),'    ')
    from experiment_receipts import ReceiptError
    scope={'log':Mock(),'ReceiptError':ReceiptError}
    exec(compile(function,str(source),'exec'),scope)
    root=tmp_path/'paper'
    book=paper.Paper(str(root))
    first=book.add_claim('Circle topology at selected scale')
    book.add_claim('Sierpinski dimension measurement')
    book.save()
    owner=types.SimpleNamespace(_open_paper=lambda:book,_source_weight=lambda _:0.8,
        _experiment_record_provenance=lambda *args: {'verification':'legacy_unverified'})
    result=scope['record'](owner,'C99','unrelated quantum entanglement','experiment')
    assert result.startswith('ERROR:')
    assert all(not row['evidence'] for row in book._data['claims'])
    result=scope['record'](owner,first,'circle topology at selected scale','experiment')
    assert result.startswith('SUCCESS: recorded')
    assert paper.Paper(str(root)).get_claim(first)['evidence'][0]['result']=='circle topology at selected scale'
    (root/'references.json').write_bytes(b'not parseable')
    with pytest.raises(paper.PaperStoreUnavailable):
        scope['record'](owner,first,'next circle measurement','experiment')
