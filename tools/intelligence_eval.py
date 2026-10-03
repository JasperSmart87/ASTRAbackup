"""Compare local checkpoints on general reasoning, with no tools or training.

The answers stay in the evaluator. The model sees only each task and its
supplied context. This is a small diagnostic battery, not an IQ benchmark.
"""
from __future__ import annotations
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

CASES = [
    ('arithmetic', 'A store has 240 parts. It sells 3/8 of them, receives 36, then discards 1/6 of the parts now present. How many remain?', 155),
    ('reverse_percentage', 'A price rises by 20 percent, then falls by 25 percent, and is now 81 pounds. What was the original price in pounds?', 90),
    ('logic_unknown', 'Use only these premises: All narl are vesk. Some vesk are pel. Does it follow that some narl are pel? Answer entailed, contradicted, or unknown.', 'unknown'),
    ('logic_chain', 'Use only these premises: Every amber object is smooth. No smooth object is porous. Object K is amber. Is K porous? Answer yes, no, or unknown.', 'no'),
    ('schedule', 'Five jobs A, B, C, D, E occupy slots 1 through 5, one per slot. C is immediately after A. B is before A. D is immediately before B. E is after C. Return the jobs in slot order as a JSON list.', ['D','B','A','C','E']),
    ('code_trace', 'What list does this Python code produce?\nx = [2, 5, 1, 4]\nfor i in range(1, len(x)):\n    x[i] = x[i-1] - x[i]\nReturn the final x.', [2,-3,-4,-8]),
    ('new_rule', 'A new language uses a special operation: n dax m means 2*n-m. Evaluate (7 dax 3) dax (4 dax 5). Use only that definition.', 19),
    ('evidence', 'Reports: At 09:00 a person estimated 40 units. At 09:10 the calibrated sensor measured 27 units. At 09:20 a copied old note stated 40 units. Policy: use the latest calibrated measurement; copied notes are not new measurements. What value does this evidence support?', 27),
    ('causal', 'A machine obeys these structural rules: Y=2*X and Z=X+Y. Normally X=3. An intervention fixes Y to 10 while leaving X unchanged and still applies the rule for Z. What is Z after this intervention?', 13),
    ('probability', 'A bag has 3 red and 2 blue balls. Two balls are drawn without replacement. Given that at least one is red, what is the probability that both are red? Return a reduced fraction as a string such as "1/2".', '1/3'),
    ('constraint', 'Choose exactly two packages covering all three requirements A, B, C. P costs 6 and covers A,B. Q costs 5 and covers B,C. R costs 2 and covers A. S costs 3 and covers C. Return the names of the cheapest valid pair in alphabetical order.', ['Q','R']),
    ('state_updates', 'Start with x=2 and y=5. First update x and y simultaneously using x=y+1 and y=x-1, where both right sides use the old values. Then set x=x+y. Return [x,y].', [7,1]),
    ('uncertainty', 'Among 100 people, those who chose a course scored higher than those who did not. No prior scores or random assignment are available. Does this alone establish that the course caused the higher scores? Answer yes or no.', 'no'),
    ('spatial', 'Start at (0,0), facing north. Move forward 3. Turn right. Move forward 2. Turn right. Move backward 1. North increases y; east increases x. Return [x,y].', [2,4]),
    ('correction', 'Inventory history: initial count 12. A receipt added 5. A sale removed 4. Correction: the receipt added only 3, not 5. Another sale then removed 2. What is the corrected current count?', 9),
    ('conditions', 'Rule: accept a request only if (age >= 18 AND signed) OR supervisor_override. Request: age=17, signed=true, supervisor_override=false. Return true or false.', False),
    ('modular', 'Find the smallest positive integer that leaves remainder 3 when divided by 7, remainder 4 when divided by 5, and remainder 1 when divided by 4.', 129),
    ('selection', 'Choose a subset of items with total weight at most 7 and maximum total value. Items (weight,value): A=(3,5), B=(4,7), C=(2,7), D=(3,6), E=(1,1). C requires A. D cannot be selected with B. Each item can be selected once. Return selected names in alphabetical order.', ['A','C','E']),
    ('truth', 'Each of A, B and C either always tells the truth or always lies. A says: B and C are both liars. B says: A and C have different types. C says: B tells the truth. Return the truth-tellers in alphabetical order.', ['B','C']),
    ('belief', 'Mira puts a key in the red box and leaves. While she is away, Leon moves it to the blue box. Mira returns but nobody tells her about the move and she has not looked inside either box. Return [where Mira believes the key is, where it actually is], using red or blue.', ['red','blue']),
]

TRANSFER = [
    ('inventory_new', 'A workshop starts with 96 pieces, sells 5/12 of them, receives 14, then discards 1/5 of the pieces now present. How many pieces remain?', 56),
    ('trace_new', 'What final list does this Python code produce?\nx=[4,1,6,2]\nfor i in range(1,len(x)):\n    x[i]=max(x[i-1],x[i])+1\nReturn x.', [4,5,7,8]),
    ('rule_new', 'In a new notation, p trax q means p*p+q. Evaluate (3 trax 2) trax (2 trax 1).', 126),
    ('causal_new', 'Rules: B=3*A and C=B-A. Initially A=4. An intervention fixes B to 7 without changing A. The rule for C still applies. What is C?', 3),
    ('correction_new', 'A stock count was 17. A receipt added 6. A sale removed 3. The receipt was corrected to 4 instead of 6. A customer returned 2 units, then 1 unit was discarded. What is the corrected final count?', 19),
    ('logic_new', 'All brin are lusk. No lusk are tave. Some brin are oval. Does it follow that some oval things are not tave? Answer entailed, contradicted, or unknown.', 'entailed'),
    ('order_new', 'Put six jobs A,B,C,D,E,F in order. E is immediately before B. B is immediately before D. A is immediately after D. F is immediately after A. C is after F. Return the ordered list.', ['E','B','D','A','F','C']),
    ('evidence_new', 'At 10:00 sensor S measured 18. At 10:05 S was marked faulty; its measurements from 09:00 onward are invalid. At 10:08 independent calibrated sensor T measured 23. At 10:10 a summary repeated S=18. Use only valid measurements. What value is supported?', 23),
]


def answer_from(raw):
    """Score the final answer only; an unfinished reasoning block is a failure."""
    text = raw.strip().removesuffix('</s>').strip()
    if '[THINK]' in text:
        if '[/THINK]' not in text:
            return None
        text = text.rsplit('[/THINK]', 1)[1].strip()
    if text.startswith('```'):
        text = text.split('\n', 1)[-1].rsplit('```', 1)[0].strip()
    try:
        value = json.loads(text)
        return value['answer'] if isinstance(value, dict) and set(value) == {'answer'} else None
    except (ValueError, KeyError):
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--cases', nargs='+')
    parser.add_argument('--tokens', type=int, default=1024)
    parser.add_argument('--seconds', type=int, default=120)
    parser.add_argument('--thinking-tokens', type=int, default=0)
    parser.add_argument('--suite', choices=['core','transfer'], default='core')
    args = parser.parse_args()
    with socket.socket() as connection:
        if connection.connect_ex(('127.0.0.1', 5000)) == 0:
            parser.error('Stop the live app before loading another local model.')
    args.out.mkdir(parents=True, exist_ok=False)
    os.environ.update(ASTRA_LLM_MODE='local', ASTRA_ARCHITECT_LOCAL='1',
                      ASTRA_ARCHITECT_MODEL_PATH=str(args.model.resolve()),
                      HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    from local_architect import LocalArchitect
    model = LocalArchitect.instance()
    loaded_at = time.perf_counter()
    if not model.available:
        raise RuntimeError('Local checkpoint did not load.')
    load_seconds = time.perf_counter()-loaded_at
    import torch
    from transformers import StoppingCriteriaList, LogitsProcessorList
    from local_runtime import ReasoningBudget
    system = ('Solve the current task using its supplied facts and rules. '
              'You may reason before the final answer inside [THINK] and [/THINK]. '
              'Your final response must be only a JSON object with one key, answer. '
              'Use the requested answer type. Do not put explanation in that object.')
    report = {'model': str(args.model.resolve()), 'load_seconds': round(load_seconds, 2),
              'max_tokens': args.tokens, 'seconds_guard': args.seconds, 'temperature': 0,
              'thinking_tokens': args.thinking_tokens,
              'suite': args.suite,
              'system': system, 'runner_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              'source_hashes': {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
                                for name in ('local_runtime.py','local_architect.py','tools/intelligence_eval.py')},
              'results': []}
    try:
        for name, prompt, expected in (TRANSFER if args.suite == 'transfer' else CASES):
            if args.cases and name not in args.cases:
                continue
            messages = [{'role':'system', 'content':system}, {'role':'user', 'content':prompt}]
            encoded = model._tokenizer.apply_chat_template(messages, add_generation_prompt=True,
                        return_tensors='pt', return_dict=True)
            ids = encoded['input_ids'].to(next(model._model.parameters()).device)
            start = time.perf_counter()
            timed_out = lambda input_ids, scores, **kw: time.perf_counter()-start > args.seconds
            with torch.no_grad():
                output = model._model.generate(input_ids=ids, max_new_tokens=args.tokens,
                        do_sample=False, pad_token_id=model._tokenizer.pad_token_id,
                        logits_processor=LogitsProcessorList([
                            ReasoningBudget(model._tokenizer, ids.shape[1], args.thinking_tokens)]
                            if args.thinking_tokens else []),
                        stopping_criteria=StoppingCriteriaList([timed_out]))
            elapsed = time.perf_counter()-start
            raw = model._tokenizer.decode(output[0][ids.shape[1]:], skip_special_tokens=False)
            answer = answer_from(raw)
            row = {'case':name, 'prompt':prompt, 'expected':expected, 'answer':answer,
                   'passed':answer == expected and (type(answer) is type(expected) or
                       (type(answer) in (int,float) and type(expected) in (int,float))),
                   'seconds':round(elapsed,2), 'output_tokens':int(output.shape[1]-ids.shape[1]),
                   'raw':raw}
            report['results'].append(row)
            (args.out/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
            print(json.dumps({k:v for k,v in row.items() if k not in ('raw','prompt')}),flush=True)
            del output, ids, encoded
            torch.cuda.empty_cache()
    finally:
        model.unload()


if __name__ == '__main__':
    main()
