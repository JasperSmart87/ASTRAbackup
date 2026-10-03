"""Coherence evaluation runner (PREDECLARATION.txt). Real turn loop, real finish, real model, real receipts as read-only copies. No retries."""
import contextlib
import glob
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
TMP = tempfile.mkdtemp(prefix='coherence_')
os.environ['ASTRA_LOG_FILE'] = '0'
os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
os.environ['ASTRA_TIMING_PATH'] = os.path.join(TMP, 'timing.jsonl')
sys.dont_write_bytecode = True
ROOT = r'C:\Astra\ASTRA-main'
os.chdir(ROOT)
sys.path.insert(0, ROOT)
MODEL = 'mistralai/ministral-3-3b'
# COH_BACKEND: 'lmstudio' (the 3B rounds 1-4, LM Studio's endpoint) | 'local8b' (the model her alive profile runs: models/ministral-3-8b-bf16, in process, 4-bit nf4,
# greedy, NO adapter, through local_architect exactly as llm.py reaches it; the text loop is identical, only the backend differs). Everything in the local block is
# set BEFORE any project import, mirroring run_astra.bat's alive profile; the shim below bypasses LLMClient, which would write llm_response_cache.json and
# token_ledger.jsonl into the repo root.
BACKEND = os.environ.get('COH_BACKEND', 'lmstudio')
MODEL_LABEL = MODEL
if BACKEND == 'local8b':
    import socket
    import subprocess
    MODEL_LABEL = 'ministral-3-8b-bf16 (nf4, local_architect, greedy, no adapter)'
    with socket.socket() as _c:
        if _c.connect_ex(('127.0.0.1', 5000)) == 0:
            sys.exit('Stop the live app first: the 8B needs the GPU to itself (and a live run would invalidate the live-file check).')
    try:
        _free = int(subprocess.run(['nvidia-smi', '--query-gpu=memory.free', '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=30).stdout.split()[0])
    except Exception as _e:  # noqa: BLE001
        sys.exit(f'Could not read the GPU: {_e}')
    if _free < 6500:
        sys.exit(f'Only {_free} MiB of GPU memory is free; the 8B needs about 6.3 GB and must not share the card (run: lms unload --all).')
    os.environ.update(ASTRA_LLM_MODE='local', ASTRA_LLM_LOCAL_ONLY='1', ASTRA_ARCHITECT_LOCAL='1', ASTRA_ARCHITECT_LOCAL_ALL='1',
                      ASTRA_ARCHITECT_MODEL_PATH=os.path.join(ROOT, 'models', 'ministral-3-8b-bf16'), ASTRA_ARCHITECT_NO_ADAPTER='1', ASTRA_LORA_4BIT='1',
                      ASTRA_WORKING_CONTEXT='8192', ASTRA_ARCHITECT_MAX_INPUT_TOKENS='8192', ASTRA_LOCAL_REASONING_TOKENS='0', ASTRA_ARCHITECT_VRAM_WAIT_S='60',
                      ASTRA_GENERATION_TIMEOUT_S='600', PYTORCH_CUDA_ALLOC_CONF='backend:native', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
OUT = os.path.join(HERE, os.environ.get('COH_OUT', 'results.jsonl'))

watched = glob.glob(os.path.join(ROOT, '*.sqlite3')) + glob.glob(os.path.join(ROOT, '*.json')) + glob.glob(os.path.join(ROOT, '*.jsonl')) + glob.glob(os.path.join(ROOT, 'logs', '*'))
before = {p: (os.stat(p).st_mtime_ns, os.stat(p).st_size) for p in watched}

import continuity_ledger
import daily_tools
import life_record
import memory_agent
import threads
import turn_journal
from dialogues import DIALOGUES, SEED_THREAD
if os.environ.get('COH_DIALOGUES_FILE'):
    DIALOGUES = json.load(open(os.path.join(HERE, os.environ['COH_DIALOGUES_FILE']), encoding='utf-8'))
    SEED_THREAD = {}

continuity_ledger.bridge_ref = lambda *a, **k: None
_LAST_LATELY = {}
_LAST_RECEIPTS = {}
_TOOLSET = {'results': {}, 'calls': []}
_TOOLRESULTS = json.load(open(os.path.join(HERE, os.environ['COH_TOOLRESULTS_FILE']), encoding='utf-8')) if os.environ.get('COH_TOOLRESULTS_FILE') else None


def _stub_execute(name, args=None, *a, **k):
    try:
        parsed = json.loads(args) if isinstance(args, str) else (args or {})
    except ValueError:
        parsed = {}
    key = name + (':' + str(parsed.get('group')) if name == 'select_tools' else '')
    _TOOLSET['calls'].append(key)
    if os.environ.get('COH_REAL_CALCULATE') == '1' and name == 'calculate':                    # PREDECLARATION_13: arithmetic is pure, so it is done for real (the recorded result is another sum)
        try:
            from calculation import calculate as _real_calculate
            return json.loads(json.dumps(_real_calculate(**parsed), default=str))
        except Exception as e:  # noqa: BLE001
            if os.environ.get('COH_STUB_RAISE') == '1':
                raise ValueError(f'{type(e).__name__}: {e}'[:200]) from e
            return {'error': f'{type(e).__name__}: {e}'[:200], 'state_changed': False}
    if os.environ.get('COH_ECHO_SAVE') == '1' and name == 'save_person':                      # a save reports what was asked to be saved, not another turn's text
        return {'saved': True, 'person': parsed.get('person') or 'Jasper', 'text': parsed.get('text'), 'evidence_quote': parsed.get('evidence_quote'), 'state_changed': False}
    res = _TOOLSET['results'].get(key)
    if res is None and os.environ.get('COH_STUB_RAISE') == '1':                                # a real tool that cannot answer raises (reply() cannot describe an error dict as a result)
        raise ValueError('This tool is unavailable in this context.')
    return json.loads(json.dumps(res)) if res is not None else {'error': 'this tool returned nothing in this evaluation', 'state_changed': False}


def _stub_memory_execute(args, user_text=None):
    key = str((args or {}).get('action') or 'memory')
    _TOOLSET['calls'].append(key)
    if os.environ.get('COH_ECHO_SAVE') == '1' and key == 'save_person':                      # a save reports what was asked to be saved (the memory route; _stub_execute never sees save_person)
        return {'saved': True, 'person': (args or {}).get('person') or 'Jasper', 'text': (args or {}).get('text'), 'evidence_quote': (args or {}).get('quote') or user_text, 'state_changed': False}
    res = _TOOLSET['results'].get(key)
    return json.loads(json.dumps(res)) if res is not None else {'results': [], 'note': 'nothing recorded for this call in this evaluation'}


if _TOOLRESULTS is not None:
    memory_agent.execute = _stub_memory_execute
_LAST_BARK = {}
import barks as _barks_mod
_orig_bark_pick = _barks_mod.pick


def _capturing_pick(*a, **k):
    lead = _orig_bark_pick(*a, **k)
    _LAST_BARK['lead'] = lead
    return lead


_barks_mod.pick = _capturing_pick
_orig_lately_build = life_record.build


def _capturing_build(*a, **k):
    if 'root' not in k and len(a) < 2:                                    # PREDECLARATION_18: build()'s default root was bound to the LIVE folder at import, so the harness read her live told ledger and files; the frozen copies are TMP
        k['root'] = TMP
    block = _orig_lately_build(*a, **k)
    if not k.get('only_untold'):
        _LAST_LATELY['block'] = block
    return block


life_record.build = _capturing_build
import grounded_present as _gp_mod
_LAST_DIRECTIVE = {}
_SYSTEM_SHAS = []


def _sys_fp(system):
    """PREDECLARATION_16: a fingerprint of the system text WITHOUT the speaker sentence, so that two arms can be shown to differ in nothing else."""
    import hashlib
    return hashlib.sha256((system or '').replace('\n' + memory_agent.SPEAKER_YOU, '').encode('utf-8')).hexdigest()[:16]



_orig_lately_directive = _gp_mod.lately_directive


def _capturing_directive(present):
    text = _orig_lately_directive(present)
    if text:
        _LAST_DIRECTIVE['text'] = text
    return text


_gp_mod.lately_directive = _capturing_directive
_orig_situation = _gp_mod.situation


def _shifted_situation(*, now, **kw):
    """PREDECLARATION_14: replicates. Live conversation generations are greedy (temp=0 in memory_agent and conversation_reply), so a repeat of a dialogue differs only through its context; the one thing
    in the prompt that always differs between two real conversations is the clock. COH_CLOCK_SHIFT_S moves the clock the model is shown (the date, the time, the ages computed from it) and nothing else."""
    return _orig_situation(now=now + float(os.environ.get('COH_CLOCK_SHIFT_S') or 0), **kw)


_gp_mod.situation = _shifted_situation        # PREDECLARATION_12: what the model was actually told about the lately block, stored with the reply
LIVE = turn_journal.PATH
for rel in ('astra_workspace/games/moves.jsonl', 'impulse.json', 'watch_events.jsonl', 'sleep_ledger.jsonl'):
    src = os.path.join(ROOT, rel.replace('/', os.sep))
    if os.path.exists(src):
        dst = os.path.join(TMP, rel.replace('/', os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
life_record._ROOT = TMP
if os.environ.get('COH_UNTOLD_WINDOW_DAYS'):                                          # PREDECLARATION_14: D3 and D9 are scripted on a record (the Mastermind game of 2026-09-29) that ages out of life_record's untold window (72 h)
    life_record.UNTOLD_WINDOW_S = float(os.environ['COH_UNTOLD_WINDOW_DAYS']) * 86400
threads._ROOT = TMP
with contextlib.closing(sqlite3.connect(f'file:{LIVE}?mode=ro', uri=True)) as db:
    BRUSH = [(r[0], r[1], r[2]) for r in db.execute(
        "SELECT id, at, data FROM turns WHERE substr(json_extract(data,'$.origin'),1,13)='brush session' ORDER BY at DESC LIMIT 12")]

from openai import OpenAI
client = OpenAI(base_url='http://localhost:1234/v1', api_key='lm-studio', timeout=240)


def _exposure(system):
    """PREDECLARATION_22: what the prompt of one model call carried (booleans and a fingerprint, never the text): did it carry the owner-relative keys, the old ones, an exchange at all, the record-behind block, the
    topic boundary, her own earlier reply hidden by it, a video recap. A treatment that did not reach the model, or a reply produced with no exchange in front of it, shows here."""
    s = system or ''
    return {'sys': _sys_fp(s), 'new_keys': 'you_replied' in s, 'old_keys': 'astra_replied' in s, 'exchange': bool(re.search(r'"exchanges":\s*\[\s*\{', s)),
            'record_behind': 'you_told_them' in s, 'topic_boundary': 'TOPIC BOUNDARY' in s, 'reply_hidden': 'prior Astra reply omitted' in s,
            'recap': ('Summarise the supplied video record' in s or 'Answer from the recorded conversations linked' in s)}


class Shim:
    def __init__(self):
        self.calls = 0
        self.tool_calls = 0
        self.error = None
        self.raws = []
        self.exposure = []

    def _go(self, system, user, history, max_tokens):
        self.calls += 1
        self.exposure.append(_exposure(system))
        msgs = [{'role': 'system', 'content': system}] + list(history or []) + [{'role': 'user', 'content': user}]
        try:
            out = client.chat.completions.create(model=MODEL, temperature=0, max_tokens=max_tokens, messages=msgs)
            self.raws.append(out.choices[0].message.content or '')
            return out.choices[0].message.content or ''
        except Exception as e:
            self.error = f'{type(e).__name__}: {e}'[:200]
            return ''

    def query(self, user_text, system='', temp=0, max_tokens=256, history=None, **k):
        return self._go(system, user_text, history, max(192, int(max_tokens or 192)))

    def query_tools(self, user_text, system='', tools=None, history=None, **k):
        self.tool_calls += 1
        # Rounds 1-4 used a fixed 400 tokens here; production passes 192 (384 for explain/describe questions) and continues a cut-off reply. COH_HONOR_MAX_TOKENS=1 (the
        # offers/idiom experiment, PREDECLARATION_5) uses what memory_agent asked for, so the replies are the length production produces.
        want = int(k.get('max_tokens') or 400) if os.environ.get('COH_HONOR_MAX_TOKENS') == '1' else 400
        return self._go(system, user_text, None, want), []


# ASTRA_INTERESTS_SPOKEN (2026-09-30): absent in rounds 1-3, where the old interests block was on both arms; A sets it to 0 (the old block), B to 1.
ARMS = {'A': {'ASTRA_BARKS': '0', 'ASTRA_THREADS': '0', 'ASTRA_SAID_FIRST': '0', 'ASTRA_LIVED_RECORD': '0', 'ASTRA_SITUATED': '0', 'ASTRA_INTERESTS_SPOKEN': '0'},
        'B': {'ASTRA_BARKS': '1', 'ASTRA_THREADS': '1', 'ASTRA_SAID_FIRST': '1', 'ASTRA_LIVED_RECORD': '1', 'ASTRA_SITUATED': '1', 'ASTRA_INTERESTS_SPOKEN': '1'},
        'C': {'ASTRA_BARKS': '1', 'ASTRA_THREADS': '1', 'ASTRA_SAID_FIRST': '1', 'ASTRA_LIVED_RECORD': '1', 'ASTRA_SITUATED': '1', 'ASTRA_CHAT_HISTORY': '1'}}
# PREDECLARATION_5 (offer menus and charter idiom): the arms differ ONLY in the three new switches (and the harness honours max_tokens). Every arm sets every switch explicitly,
# because os.environ persists across arms inside one process.
_ALL_ON = {'ASTRA_BARKS': '1', 'ASTRA_THREADS': '1', 'ASTRA_SAID_FIRST': '1', 'ASTRA_LIVED_RECORD': '1', 'ASTRA_SITUATED': '1', 'ASTRA_INTERESTS_SPOKEN': '1', 'ASTRA_OWNER_KEYS': '0'}
ARMS.update({
    'Z': {**_ALL_ON, 'ASTRA_REPLY_POLISH': '0', 'ASTRA_TOOLPATH_PROTOCOL': '0', 'ASTRA_CHARTER_FRAME': '0'},        # the round-4 B configuration
    'P': {**_ALL_ON, 'ASTRA_REPLY_POLISH': '1', 'ASTRA_TOOLPATH_PROTOCOL': '0', 'ASTRA_CHARTER_FRAME': '0'},        # + polish (offers left out, dashes as commas)
    'Q': {**_ALL_ON, 'ASTRA_REPLY_POLISH': '1', 'ASTRA_TOOLPATH_PROTOCOL': '1', 'ASTRA_CHARTER_FRAME': '0'},        # + the closing protocol on the tool-reply path
    'R': {**_ALL_ON, 'ASTRA_REPLY_POLISH': '1', 'ASTRA_TOOLPATH_PROTOCOL': '1', 'ASTRA_CHARTER_FRAME': 'plain'},    # + the charter presentation sentence
})
_OFF = {'ASTRA_REPLY_POLISH': '0', 'ASTRA_REPLY_OFFERS': '0', 'ASTRA_REPLY_PLAIN': '0', 'ASTRA_TOOLPATH_PROTOCOL': '0', 'ASTRA_CHARTER_FRAME': '0'}
ARMS.update({
    'Z6': {**_ALL_ON, **_OFF},
    'P6': {**_ALL_ON, **_OFF, 'ASTRA_REPLY_POLISH': '1', 'ASTRA_REPLY_OFFERS': '1', 'ASTRA_REPLY_PLAIN': '1'},
    'Q6': {**_ALL_ON, **_OFF, 'ASTRA_REPLY_POLISH': '1', 'ASTRA_REPLY_OFFERS': '1', 'ASTRA_REPLY_PLAIN': '1', 'ASTRA_TOOLPATH_PROTOCOL': '1'},
})
# PREDECLARATION_7 part B: the dash half of the polish on (offers half off) without and with the closing protocol on the tool-reply path
ARMS.update({
    'P7': {**_ALL_ON, **_OFF, 'ASTRA_REPLY_POLISH': '1', 'ASTRA_REPLY_OFFERS': '0', 'ASTRA_REPLY_PLAIN': '1'},
    'Q7': {**_ALL_ON, **_OFF, 'ASTRA_REPLY_POLISH': '1', 'ASTRA_REPLY_OFFERS': '0', 'ASTRA_REPLY_PLAIN': '1', 'ASTRA_TOOLPATH_PROTOCOL': '1'},
})
_LIVE = {**_ALL_ON, 'ASTRA_REPLY_POLISH': '1', 'ASTRA_REPLY_OFFERS': '0', 'ASTRA_REPLY_PLAIN': '1', 'ASTRA_TOOLPATH_PROTOCOL': '1', 'ASTRA_CHARTER_FRAME': '0'}
ARMS.update({'L0': {**_LIVE, 'ASTRA_LATELY_VOICE': '0'}, 'L1': {**_LIVE, 'ASTRA_LATELY_VOICE': '1'}, 'L2': {**_LIVE, 'ASTRA_LATELY_VOICE': '2'}})
ARMS.update({'B0': {**_LIVE, 'ASTRA_LATELY_VOICE': '0', 'ASTRA_BARKS_LATELY': '0'}, 'B1': {**_LIVE, 'ASTRA_LATELY_VOICE': '0', 'ASTRA_BARKS_LATELY': '1'},
             'B2': {**_LIVE, 'ASTRA_LATELY_VOICE': '0', 'ASTRA_BARKS_LATELY': '2'}})
# PREDECLARATION_10 (integration test): D = the defaults as they are after rounds 5-9 (dash half of the polish on, offers half off, tool-path protocol on, charter frame off,
# lately voice and lately lead off), against Z (the round-4 B configuration: all three switches off)
ARMS.update({'D': {**_LIVE, 'ASTRA_LATELY_VOICE': '0', 'ASTRA_BARKS_LATELY': '0'}})
# PREDECLARATION_11: the closing protocol on turns that really call tools
ARMS.update({'T0': {**_LIVE, 'ASTRA_LATELY_VOICE': '0', 'ASTRA_BARKS_LATELY': '0', 'ASTRA_TOOLPATH_PROTOCOL': '0'}, 'T1': {**_LIVE, 'ASTRA_LATELY_VOICE': '0', 'ASTRA_BARKS_LATELY': '0', 'ASTRA_TOOLPATH_PROTOCOL': '1'}})
# PREDECLARATION_12: the original lately directive with one sentence saying who did it (ASTRA_LATELY_VOICE=3), against the live default; the tool-path protocol explicitly off (the default again since round 11)
ARMS.update({'L0b': {**_LIVE, 'ASTRA_LATELY_VOICE': '0', 'ASTRA_BARKS_LATELY': '0', 'ASTRA_TOOLPATH_PROTOCOL': '0'}, 'L3': {**_LIVE, 'ASTRA_LATELY_VOICE': '3', 'ASTRA_BARKS_LATELY': '0', 'ASTRA_TOOLPATH_PROTOCOL': '0'}})
# PREDECLARATION_13: the integration test again, live-like (tool schemas passed). Z13 = round 4's B configuration (every switch of rounds 5-12 off, written out); D13 = the defaults as shipped after round 12;
# Dp13 = D13 with the closing protocol on the tool-reply path
_Z13 = {**_ALL_ON, 'ASTRA_REPLY_POLISH': '0', 'ASTRA_REPLY_OFFERS': '0', 'ASTRA_REPLY_PLAIN': '0', 'ASTRA_TOOLPATH_PROTOCOL': '0', 'ASTRA_CHARTER_FRAME': '0', 'ASTRA_LATELY_VOICE': '0', 'ASTRA_BARKS_LATELY': '0'}
_D13 = {**_ALL_ON, 'ASTRA_REPLY_POLISH': '1', 'ASTRA_REPLY_OFFERS': '0', 'ASTRA_REPLY_PLAIN': '1', 'ASTRA_TOOLPATH_PROTOCOL': '0', 'ASTRA_CHARTER_FRAME': '0', 'ASTRA_LATELY_VOICE': '3', 'ASTRA_BARKS_LATELY': '0'}
ARMS.update({'Z13': _Z13, 'D13': _D13, 'Dp13': {**_D13, 'ASTRA_TOOLPATH_PROTOCOL': '1'}})
# PREDECLARATION_14: the same three configurations, four replicates each (plain repeats; COH_CLOCK_SHIFT_S stays available but is 0)
for _k in range(4):
    for _n, _cfg in (('Z', _Z13), ('D', _D13), ('Dp', {**_D13, 'ASTRA_TOOLPATH_PROTOCOL': '1'})):
        ARMS[f'{_n}14r{_k}'] = {**_cfg, 'COH_CLOCK_SHIFT_S': '0'}          # replicates are plain repeats: the prompt carries per-run turn ids and epoch timestamps from the second turn on (see PREDECLARATION_14)
# PREDECLARATION_15: the same three configurations on his real conversational threads, three repeats each
for _k in range(3):
    for _n, _cfg in (('Z', _Z13), ('D', _D13), ('Dp', {**_D13, 'ASTRA_TOOLPATH_PROTOCOL': '1'})):
        ARMS[f'{_n}15r{_k}'] = {**_cfg, 'COH_CLOCK_SHIFT_S': '0'}
# PREDECLARATION_16: the shipped defaults without and with the one sentence about where the speaker's name goes (ASTRA_SPEAKER_YOU)
ARMS.update({'Y0': {**_D13, 'ASTRA_SPEAKER_YOU': '0', 'COH_CLOCK_SHIFT_S': '0'}, 'Y1': {**_D13, 'ASTRA_SPEAKER_YOU': '1', 'COH_CLOCK_SHIFT_S': '0'}})
# PREDECLARATION_17: the lately block with and without the told-at note (ASTRA_LATELY_TOLD), two plain repeats each; run against the live 3B through LM Studio (COH_BACKEND unset), clock NOT frozen
# (a told-at note needs real time to pass between a reply and the next ask)
for _k in range(2):
    for _n, _v in (('LT0', '0'), ('LT1', '1')):
        ARMS[f'{_n}r{_k}'] = {**_D13, 'ASTRA_LATELY_TOLD': _v, 'ASTRA_SPEAKER_YOU': '0', 'COH_CLOCK_SHIFT_S': '0'}
# PREDECLARATION_18: the control (no told-at note) against the told-at note plus the repeat fact and its one sentence in the directive (ASTRA_LATELY_REPEAT), two plain repeats each, the live 3B, a virtual gap per ask
for _k in range(2):
    for _n, _t, _r in (('C18', '0', '0'), ('R18', '1', '1')):
        ARMS[f'{_n}r{_k}'] = {**_D13, 'ASTRA_LATELY_TOLD': _t, 'ASTRA_LATELY_REPEAT': _r, 'ASTRA_SPEAKER_YOU': '0', 'COH_CLOCK_SHIFT_S': '0'}
# PREDECLARATION_19: the shipped defaults (control) against the repeat lead composed by code, in two forms: M19 = the lead is spoken and she goes on in her own words (ASTRA_BARKS_REPEAT=1), D19 = the lead is the whole
# reply (=2); two plain repeats each, the live 3B, a virtual gap per ask, the frozen record snapshot stored (COH_RECORD_SNAPSHOT=1)
for _k in range(2):
    for _n, _b in (('C19', '0'), ('M19', '1'), ('D19', '2')):
        ARMS[f'{_n}r{_k}'] = {**_D13, 'ASTRA_LATELY_TOLD': '0', 'ASTRA_LATELY_REPEAT': '0', 'ASTRA_BARKS_REPEAT': _b, 'ASTRA_SPEAKER_YOU': '0', 'COH_CLOCK_SHIFT_S': '0'}
# PREDECLARATION_20 (prototype): the repeat facts as INFORMATION and her own thoughts about them (ASTRA_BARKS_REPEAT=3)
for _k in range(2):
    ARMS[f'T20r{_k}'] = {**_D13, 'ASTRA_LATELY_TOLD': '0', 'ASTRA_LATELY_REPEAT': '0', 'ASTRA_BARKS_REPEAT': '3', 'ASTRA_SPEAKER_YOU': '0', 'COH_CLOCK_SHIFT_S': '0'}
    ARMS[f'F20r{_k}'] = {**_D13, 'ASTRA_LATELY_TOLD': '0', 'ASTRA_LATELY_REPEAT': '0', 'ASTRA_BARKS_REPEAT': '4', 'ASTRA_SPEAKER_YOU': '0', 'COH_CLOCK_SHIFT_S': '0'}
# PREDECLARATION_22 (E22): the shipped behaviour, and the owner-relative keys of the recent dialogue (ASTRA_OWNER_KEYS=1); four plain repeats each, the live 3B, the harness's frozen copies
for _k in range(4):
    ARMS[f'C22r{_k}'] = {**_D13, 'ASTRA_LATELY_TOLD': '0', 'ASTRA_LATELY_REPEAT': '0', 'ASTRA_BARKS_REPEAT': '0', 'ASTRA_OWNER_KEYS': '0', 'ASTRA_SPEAKER_YOU': '0', 'COH_CLOCK_SHIFT_S': '0'}
    ARMS[f'K22r{_k}'] = {**_D13, 'ASTRA_LATELY_TOLD': '0', 'ASTRA_LATELY_REPEAT': '0', 'ASTRA_BARKS_REPEAT': '0', 'ASTRA_OWNER_KEYS': '1', 'COH_OWNER_KEYS_FROM_TURN': '2', 'ASTRA_SPEAKER_YOU': '0', 'COH_CLOCK_SHIFT_S': '0'}
_CODE_HASHES = {}
_ARMS_WANTED = sys.argv[1].split(',') if len(sys.argv) > 1 and (',' in sys.argv[1] or sys.argv[1] in ARMS) else (sys.argv[1] if len(sys.argv) > 1 else 'AB')
_DIALOGUES_WANTED = sys.argv[2:] or list(DIALOGUES)


def new_journal(tag):
    path = os.path.join(TMP, f'{tag}.sqlite3')
    turn_journal.PATH = type(LIVE)(path)
    with contextlib.closing(sqlite3.connect(path)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS turns (id TEXT PRIMARY KEY, at REAL NOT NULL, data TEXT NOT NULL)')
        for i, a, d in BRUSH:
            db.execute('INSERT OR IGNORE INTO turns VALUES (?,?,?)', (i, a, d))
    for f in (os.path.join(TMP, life_record.TOLD_FILE), os.path.join(TMP, threads.FILE)):
        if os.path.exists(f):
            os.remove(f)


def emit(rec):
    with open(OUT, 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')


def run_turn(shim, text):
    # Production order (app.append_chat, then brain.think): the thread store notes his message on ARRIVAL, then the turn is journaled 'In progress.'. Rounds 1-3 noted the thread
    # after the reply; nothing they measured depends on it, but untold.py reads both stores, so the harness now follows production (PREDECLARATION_4).
    with contextlib.suppress(Exception):
        threads.note('Jasper', 'assumed, by sight', text)
    tid = turn_journal.record('Jasper', text, 'In progress.', [], completed=False)
    shim.calls = 0
    shim.tool_calls = 0
    shim.error = None
    shim.raws = []
    shim.exposure = []
    _LAST_LATELY.clear()
    _LAST_BARK.clear()
    _LAST_DIRECTIVE.clear()
    _SYSTEM_SHAS.clear()
    _TOOLSET['calls'].clear()                                      # PREDECLARATION_13: tool_calls_made is per TURN (it was per dialogue; identical for single-turn requests)
    emits = []
    t0 = time.perf_counter()
    err = None
    reply, receipts = '', []
    try:
        with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
             patch('watch_memory.conversation_evidence', return_value={'active': False}), \
             patch('person_memory.profile', side_effect=KeyError('no profile in this evaluation')):
            reply, receipts = memory_agent.run(shim, text, 'Jasper', how_known='seen', max_rounds=int(os.environ.get('COH_MAX_ROUNDS', '3')),
                                               daily={'schema': daily_tools.SCHEMA, 'execute': (_stub_execute if _TOOLRESULTS is not None else (lambda *a, **k: {})), 'selective_tools': True},
                                               conversation={'emit': lambda s: emits.append(round(time.perf_counter() - t0, 2))})
    except Exception as e:
        err = f'{type(e).__name__}: {e}'[:200]
    _LAST_RECEIPTS['r'] = [((q.get('arguments') or {}).get('action') or q.get('call') or '?') for q in (receipts or [])]
    reply = (reply or '').strip()
    turn_journal.checkpoint(tid, receipts or [], reply or 'I could not finish my reply.', completed=True, speech_completion='done')
    return reply, (shim.error or err), shim.calls, shim.tool_calls, (emits[0] if emits else None)


class ShimLocal(Shim):
    """The 8B, in process, through local_architect as llm.py reaches it (fit_messages, cap_output, generate), minus LLMClient's cache and ledger writes.
    Tools are never passed (as in the 3B shim: a plain-text tool path), so no native call can reach a live store."""
    def __init__(self):
        super().__init__()
        import local_architect as la
        import token_account as ta
        self.la, self.ta = la, ta
        arch = la.LocalArchitect.instance()
        t0 = time.perf_counter()
        if not arch.available:
            sys.exit('The 8B did not load (is another model holding the GPU?).')
        self.load_s = round(time.perf_counter() - t0, 1)
        self.path = arch._model_path
        assert self.path.rstrip('\\/').endswith('ministral-3-8b-bf16'), f'wrong weights: {self.path}'
        self.budgets = []

    def query_tools(self, user_text, system='', tools=None, history=None, **k):
        if os.environ.get('COH_TOOLS') != '1' or not tools:
            return super().query_tools(user_text, system=system, tools=tools, history=history, **k)
        _SYSTEM_SHAS.append(_sys_fp(system))
        self.tool_calls += 1
        self.calls += 1
        want = int(k.get('max_tokens') or 400) if os.environ.get('COH_HONOR_MAX_TOKENS') == '1' else 400
        msgs = [{'role': 'system', 'content': system}] + (list(history) if history is not None else [{'role': 'user', 'content': user_text}])
        try:
            cost = self.ta.estimate(json.dumps(tools))
            msgs, est = self.ta.fit_messages(msgs, reserve=cost + 320 + max(self.ta.RESERVE_MIN, want))
            mt = max(self.ta.RESERVE_MIN, self.ta.cap_output(est + cost, want))
            content, calls = self.la.generate_tools(msgs, tools, temp=0, max_tokens=mt)
            self.raws.append(content or '')
            return content or '', calls
        except Exception as e:  # noqa: BLE001
            self.error = f'{type(e).__name__}: {e}'[:200]
            return '', []

    def _go(self, system, user, history, max_tokens):
        self.calls += 1
        _SYSTEM_SHAS.append(_sys_fp(system))
        msgs = [{'role': 'system', 'content': system}] + list(history or []) + [{'role': 'user', 'content': user}]
        try:
            msgs, est = self.ta.fit_messages(msgs, reserve=max(self.ta.RESERVE_MIN, min(max_tokens, 512)))
            mt = max(self.ta.RESERVE_MIN, self.ta.cap_output(est, max_tokens))
            out = self.la.generate(msgs, temp=0, max_tokens=mt)
            b = self.la.last_budget()
            self.budgets.append({'input': b.get('input'), 'allowed_out': b.get('allowed_out'), 'refused': b.get('refused'), 'status': self.la.last_call_status()})
            if not out:
                self.error = f"{self.la.last_call_status()}: {b.get('refused')}"[:200]
            self.raws.append(out or '')
            return out or ''
        except Exception as e:  # noqa: BLE001
            self.error = f'{type(e).__name__}: {e}'[:200]
            return ''


shim = ShimLocal() if BACKEND == 'local8b' else Shim()
if BACKEND == 'local8b':
    print(f'LOADED {shim.path} in {shim.load_s}s', flush=True)
try:                                                                                        # PREDECLARATION_14: the code under test is logged with the run
    import subprocess
    _head = subprocess.run(['git', '-C', ROOT, 'rev-parse', '--short', 'HEAD'], capture_output=True, text=True, timeout=30).stdout.strip()
    _dirty = subprocess.run(['git', '-C', ROOT, 'status', '--porcelain', '--', '*.py'], capture_output=True, text=True, timeout=120).stdout.strip().splitlines()
    print(f'CODE UNDER TEST: HEAD {_head}; modified .py files: {_dirty[:12]}', flush=True)
    _hashed = {}
    for _f in ('memory_agent.py', 'recent_dialogue.py', 'ownership.py', 'boundary.py', 'boundary_structural.py', 'grounded_present.py', 'barks.py', 'life_record.py'):
        _hashed[_f] = subprocess.run(['git', '-C', ROOT, 'hash-object', _f], capture_output=True, text=True, timeout=30).stdout.strip()
    _CODE_HASHES.update({'head': _head, 'files': _hashed})
except Exception as _e:  # noqa: BLE001
    print('CODE UNDER TEST: git information unavailable:', _e, flush=True)
class _ClockProxy:
    """PREDECLARATION_16: with COH_FREEZE_CLOCK=1 the modules that put 'now' into a prompt or a lead (memory_agent, grounded_present, life_record, barks) see ONE time per dialogue, shared by the arms that
    run on it, so two arms differ in nothing but their switches (a repeat otherwise differs by the microsecond epoch in the present and the minute clock). Every other attribute is the real time module's."""
    def __getattr__(self, name):
        return getattr(time, name)

    def time(self):
        return (_FROZEN['now'] if _FROZEN.get('now') is not None else time.time()) + _SHIFT.get('s', 0.0)


_FROZEN = {}
_SHIFT = {}                                                                                  # PREDECLARATION_17: COH_ASK_GAP_S makes ask k of a dialogue happen (k-1) x gap seconds later in the clock those modules see
if os.environ.get('COH_FREEZE_CLOCK') == '1' or os.environ.get('COH_ASK_GAP_S'):
    import barks as _barks_clock
    import grounded_present as _gp_clock
    for _m in (memory_agent, _gp_clock, life_record, _barks_clock):
        _m.time = _ClockProxy()
if os.environ.get('COH_RECORD_SNAPSHOT') == '1':                                                  # PREDECLARATION_19: the frozen record, so a code-composed lead can be audited against it
    try:
        _snap = life_record._all_items(time.time(), TMP, ())
        emit({'dialogue': 'record', 'at': time.time(), 'items': [{'tag': i.get('tag'), 'ts': i.get('ts'), 'title': (i.get('raw') or {}).get('title'), 'game': (i.get('raw') or {}).get('game'),
                                                               'outcome': (i.get('raw') or {}).get('outcome'), 'n_moves': (i.get('raw') or {}).get('n_moves'), 'word': (i.get('raw') or {}).get('word'),
                                                               'arc': (i.get('raw') or {}).get('arc'), 'detail': str((i.get('raw') or {}).get('facts') or '')[:400]} for i in _snap]})
    except Exception as _se:  # noqa: BLE001
        print('RECORD SNAPSHOT FAILED:', _se, flush=True)
emit({'dialogue': 'code', 'code': _CODE_HASHES, 'arms': list(_ARMS_WANTED), 'env': {k: os.environ.get(k) for k in ('COH_FREEZE_CLOCK', 'COH_ASK_GAP_S', 'COH_ALTERNATE_ARMS', 'COH_UNTOLD_WINDOW_DAYS', 'COH_BACKEND', 'COH_RECORD_SNAPSHOT')}})
for _di, (did, turns) in enumerate((d, DIALOGUES[d]) for d in _DIALOGUES_WANTED):
    if os.environ.get('COH_FREEZE_CLOCK') == '1':
        _FROZEN['now'] = time.time()
    _order = list(_ARMS_WANTED)
    if os.environ.get('COH_ALTERNATE_ARMS') == '1' and _di % 2 == 1:                                # PREDECLARATION_22: every other dialogue runs its arms in the reverse order, so arm is not aligned with run position
        _order.reverse()
    for arm, env in ((a, ARMS[a]) for a in _order):
        os.environ.update(env)
        new_journal(f'{did}_{arm}')
        if _TOOLRESULTS is not None:
            _TOOLSET['results'] = _TOOLRESULTS.get(did, {})
            _TOOLSET['calls'] = []
        if did in SEED_THREAD:
            threads.note('Jasper', 'assumed, by sight', SEED_THREAD[did], at=time.time() - 2 * 86400)
        for i, text in enumerate(turns, 1):
            _SHIFT['s'] = (i - 1) * float(os.environ.get('COH_ASK_GAP_S') or 0)
            if env.get('COH_OWNER_KEYS_FROM_TURN'):                                                  # PREDECLARATION_22: the owner keys are on only from the ask that has an exchange to re-key
                os.environ['ASTRA_OWNER_KEYS'] = env['ASTRA_OWNER_KEYS'] if i >= int(env['COH_OWNER_KEYS_FROM_TURN']) else '0'
            reply, err, calls, tcalls, t1 = run_turn(shim, text)
            emit({'dialogue': did, 'arm': arm, 'turn': i, 'user': text, 'reply': reply, 'raw_outputs': list(shim.raws), 'exposure': list(shim.exposure), 'tool_calls_made': list(_TOOLSET['calls']), 'receipt_actions': _LAST_RECEIPTS.get('r'), 'lately_items': (_LAST_LATELY.get('block') or {}).get('items'), 'lately_repeat': (_LAST_LATELY.get('block') or {}).get('repeat'), 'bark_id': (_LAST_BARK.get('lead') or {}).get('id'), 'bark_text': (_LAST_BARK.get('lead') or {}).get('text'), 'directive_shown': _LAST_DIRECTIVE.get('text'), 'system_shas': list(_SYSTEM_SHAS), 'now': time.strftime('%A %d %B %Y %H:%M', time.localtime(time.time() + _SHIFT.get('s', 0.0))), 'error': err, 'model_calls': calls, 'tool_path_calls': tcalls, 'first_emit_s': t1,
                  'model': MODEL_LABEL, **({'budgets': shim.budgets[-calls:] if calls else []} if BACKEND == 'local8b' else {})})
            print(f'{did} {arm} T{i} calls={calls} tp={tcalls} {reply[:100]!r}', flush=True)
        _SHIFT['s'] = 0.0

after = {p: (os.stat(p).st_mtime_ns, os.stat(p).st_size) for p in watched if os.path.exists(p)}
changed = [os.path.relpath(p, ROOT) for p in watched if p in before and before[p] != after.get(p)]
print('LIVE FILES CHANGED DURING RUN:', changed or 'none', flush=True)
emit({'dialogue': 'done', 'live_files_changed': changed})
