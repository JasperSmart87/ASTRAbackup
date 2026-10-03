"""Real model choices on reasoning questions, with isolated memory and receipts."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.intelligence_eval import TRANSFER, answer_from
from tools.intelligence_score import content_answer, equivalent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--cases', nargs='+', default=['inventory_new', 'trace_new', 'rule_new', 'logic_new', 'order_new'])
    options = parser.parse_args()
    with socket.socket() as connection:
        if connection.connect_ex(('127.0.0.1', 5000)) == 0:
            parser.error('Stop the live app before loading another model.')
    out = options.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    os.environ.update(ASTRA_LLM_MODE='local', ASTRA_ARCHITECT_LOCAL='1', ASTRA_ARCHITECT_LOCAL_ALL='1',
        ASTRA_ARCHITECT_MODEL_PATH=str(ROOT/'models/ministral-3-3b-bf16'), ASTRA_LOCAL_REASONING_TOKENS='0',
        ASTRA_DELIBERATION='0', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', ASTRA_TIMING_PATH=str(out/'timing.jsonl'))
    import activities, daily_tools, llm, memory_agent, memory_catalog, people, qualia, token_account
    activities.PATH = out/'activities.sqlite3'
    people.STATE_PATH, people.BASE = str(out/'people.json'), str(out)
    memory_catalog.PATH, memory_catalog.ROOT = out/'catalog.sqlite3', out
    qualia.here = lambda: None
    token_account.LEDGER = str(out/'tokens.jsonl')
    llm._CACHE_PATH = str(out/'cache.json')
    model = llm.LLMClient()
    report = {'runner':'Production memory_agent and sentence-until-DONE speech; isolated state; not the full brain',
              'source_hashes': {name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in
                  ('memory_agent.py','cognition.py','calculation.py','daily_tools.py','local_runtime.py','local_architect.py',
                   'conversation_reply.py','calling.py','action_report.py','tools/cognition_eval.py')},
              'results':[]}
    def execute(name, args):
        if name != 'calculate':
            raise ValueError('Only calculation is available in this isolated question test.')
        return daily_tools.execute(name, args)
    try:
        for name, prompt, expected in [('greeting','Hello, Astra. Just say hello.',None)] + [
                case for case in TRANSFER if case[0] in options.cases]:
            start = time.monotonic()
            statuses = []
            interrupted = lambda: time.monotonic()-start > 150
            answer, receipts = memory_agent.run(model,prompt,max_rounds=8,
                daily={'schema':[t for t in daily_tools.SCHEMA if t['function']['name']=='calculate'],
                       'execute':execute,'deliberation':False,'interrupted':interrupted},
                conversation={'cancelled':interrupted,'on_status':statuses.append})
            parsed = content_answer({'raw':answer,'answer':answer_from(answer)})
            passed = (bool(answer) and not receipts) if name=='greeting' else equivalent(parsed, expected)
            row = {'case':name,'prompt':prompt,'answer':answer,'expected':expected,
                   'automatic_match':passed,'speech_completion':statuses,'seconds':round(time.monotonic()-start,2),'receipts':receipts,
                   'scoring_note':'Natural speech requires review against expected; automatic_match only recognizes typed final values.'}
            report['results'].append(row)
            (out/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
            print(json.dumps({k:v for k,v in row.items() if k not in ('receipts','prompt')}),flush=True)
    finally:
        import local_architect
        local_architect.LocalArchitect.instance().unload()


if __name__ == '__main__':
    main()
