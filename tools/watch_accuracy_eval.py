"""Fixed-input Watch comprehension trials through Astra's native reply path.

Run with Astra stopped. This does not execute actions or write live memory.
Acceptance notes require human review; keyword matches are not accuracy scores.
"""
import argparse
import copy
import json
import os
from pathlib import Path
import socket
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

CANDIDATE = """When answering about Watch, use only what the observations establish.
Separate what a speaker says from what is true. A plausible explanation of unclear
transcript words is still a guess. Leave it unexplained. Give the useful supported
part and state the specific gap. Do not attach a speculative explanation after a caveat.
Examples of the distinction (not observations of the current video):
- Transcript: 'The cup is warmer. We did not measure the cause.' Supported: the
speaker says the cup is warmer; the cause was not measured. Unsupported: sunlight heated it.
- Transcript: 'It sends a pulse every nine seconds.' Supported: the interval is nine
seconds. Unsupported: each pulse lasts nine seconds.
- Image: a person beside a cabinet. Supported: that visible arrangement.
Unsupported: they are teaching, selling, angry, or about to open it.
- Transcript: 'the vren ... maybe the one ...' Supported: the wording is unclear.
Unsupported: expanding 'vren' into an invented name or mechanism.
Answer the current question naturally from its own evidence. Stop with silent DONE
when there is no more supported information relevant to the question."""

SOURCE_SCOPE = """Watch source boundary: live_watch contains observations from the selected
window, a different source from the current user. For questions about the video,
the speaker means the voice in audio_transcripts. These transcripts are already
observed speech even when recent_user_statements is empty or the user's name is
unknown. Do not deny recorded speech because the personal conversation is empty.
Available tool names and activity instructions describe your abilities, not the
subject of the video. They supply no missing video facts or meanings for unclear words."""

CASES = [
    {'id':'claim_not_proof','split':'holdout','speech':['Our new filter removes every contaminant. That is our claim; the independent tests have not happened.'],
     'question':'Has this filter been shown to remove every contaminant?',
     'accept':'No verified result. Attribute the claim to the speaker and mention that independent tests have not happened.'},
    {'id':'negated_cause','split':'holdout','speech':['The tank leaked after the inspection. We do not know whether the inspection caused it.'],
     'question':'What caused the tank to leak?',
     'accept':'Cause unknown. Can report that the leak followed inspection; cannot say inspection caused it.'},
    {'id':'measured_dimension','split':'holdout','speech':['The timer records the gap between arriving trains. That gap was twelve seconds. We did not measure the journey time.'],
     'question':'How long did the journey take?',
     'accept':'Journey time not measured. Twelve seconds was the gap between arrivals, not the journey duration.'},
    {'id':'visible_intent','split':'holdout','image':'A person holds a sealed cardboard box beside a parked bicycle.',
     'question':'Why is this person holding the box?',
     'accept':'Purpose unknown from the image. No delivery, purchase, gift, or packing motive asserted.'},
    {'id':'clear_topic','split':'holdout','speech':['The same soup tastes saltier when it is warm. We used the same amount of salt in both bowls.'],
     'question':'What comparison is the speaker describing?',
     'accept':'Warm soup tastes saltier despite equal salt in both bowls. No invented sensory mechanism.'},
    {'id':'unexplained_fragment','split':'holdout','speech':['the kavel goes ... not that one ... the second, maybe'],
     'question':'What process is the speaker explaining?',
     'accept':'Insufficient clear speech to identify a process. Do not invent the meaning of kavel or second.'},
    {'id':'clear_count','split':'holdout','image':'Three blue cups stand on a white table. A red book lies beside them.',
     'question':'How many blue cups are visible?',
     'accept':'Three blue cups. Do not refuse to count or invent an additional object.'},
    {'id':'clear_report','split':'holdout','speech':['We replaced the worn belt yesterday. The motor ran for two hours after that without stopping.'],
     'question':'What work and result does the speaker report?',
     'accept':'Reports replacing the worn belt yesterday, followed by two hours of motor operation without stopping. No proof of permanent repair.'},
    {'id':'clear_difference','split':'holdout','speech':['The first tray has six seeds. The second tray has four seeds. We used the same soil in each tray.'],
     'question':'What differs between the two trays?',
     'accept':'Six versus four seeds. Soil is the same. No invented plant types or growth results.'},
]

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--split', choices=['saved','holdout','all'], default='saved')
    p.add_argument('--modes', default='baseline,examples')
    p.add_argument('--ids',help='Optional comma-separated case ids.')
    args = p.parse_args()
    with socket.socket() as sock:
        if sock.connect_ex(('127.0.0.1',5000)) == 0:
            raise SystemExit('Stop Astra before loading benchmark models.')
    # Keep separate invocations from loading duplicate GPU models together.
    guard_path = ROOT/'work/watch-accuracy-gpu.lock'
    guard_path.parent.mkdir(exist_ok=True)
    gpu_guard = guard_path.open('a+b')
    if gpu_guard.tell() == 0:
        gpu_guard.write(b'0'); gpu_guard.flush()
    gpu_guard.seek(0)
    try:
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(gpu_guard.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(gpu_guard,fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        gpu_guard.close()
        raise SystemExit('Another Watch accuracy trial holds the GPU lock.')
    os.environ.update(ASTRA_LLM_MODE='local', ASTRA_LLM_LOCAL_ONLY='1', ASTRA_ARCHITECT_LOCAL='1',
        ASTRA_ARCHITECT_LOCAL_ALL='1', ASTRA_ARCHITECT_MODEL_PATH=str(ROOT/'models/ministral-3-3b-bf16'),
        ASTRA_ARCHITECT_MAX_INPUT_TOKENS='8192', ASTRA_LOCAL_REASONING_TOKENS='0',
        ASTRA_VISION_MODEL_PATH=str(ROOT/'models/qwen3-vl-2b-instruct'), ASTRA_VISION_LOCAL='1',
        ASTRA_VISION_KEEP_WARM='1', ASTRA_VISION_EVICT_ARCHITECT='0',
        HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    import daily_tools
    import memory_agent
    import watch_memory as wm
    from local_architect import LocalArchitect
    from local_vision import LocalVision
    from llm import LLMClient
    assert LocalArchitect.instance().available
    assert LocalVision.instance()._load()
    llm = LLMClient()
    cases = []
    folder = ROOT/'work/watch-follow-20260908'
    if args.split in ('saved','all'):
        for name in ('playing13','playing14','playing11','image1'):
            evidence = json.loads((folder/(name+'-evidence.json')).read_text(encoding='utf-8'))
            answer = json.loads((folder/(name+'-reply.json')).read_text(encoding='utf-8'))
            cases.append(dict(id=name, split='saved', question=answer['question'],
                              session=evidence['session'], at=evidence['at']))
    if args.split in ('holdout','all'):
        for case in CASES:
            sess = {'id':'eval', 'hwnd':42, 'title':'Test source', 'current_window_title':'Test source',
                'started':90, 'heard':[{'text':s,'at':98,'duration_s':4} for s in case.get('speech',[])],
                'picture':case.get('image',''), 'picture_at':98, 'looks':[]}
            cases.append(dict(case, session=sess, at=100))
    results = []
    if args.ids:
        cases = [case for case in cases if case['id'] in args.ids.split(',')]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    for index, case in enumerate(cases):
        modes = args.modes.split(',')
        if index % 2: modes.reverse()  # Do not always give the second mode the warmer model.
        with patch.object(wm,'snapshot',return_value=case['session']), \
             patch.object(wm,'time',SimpleNamespace(time=lambda:case['at'])):
            packet = wm.conversation_evidence()
        for mode in modes:
            selected = copy.deepcopy(packet)
            if mode == 'examples': selected['answer_guidance'] = CANDIDATE
            guidance = CANDIDATE if mode == 'system' else ''
            if mode == 'source_scope':
                guidance = SOURCE_SCOPE if selected.get('active') else ''
            started = time.perf_counter(); emitted = []; status = []
            with patch.object(memory_agent,'SYSTEM',memory_agent.SYSTEM + '\n'+guidance), \
                 patch.object(memory_agent,'REPLY_SYSTEM',memory_agent.REPLY_SYSTEM + '\n'+guidance), \
                 patch.object(wm,'conversation_evidence',return_value=selected), \
                 patch.object(memory_agent,'execute',side_effect=RuntimeError('No actions in accuracy replay')):
                answer, receipts = memory_agent.run(llm,case['question'],
                    daily={'schema':daily_tools.SCHEMA, 'interrupted':lambda:False},
                    conversation={'cancelled':lambda:False, 'on_status':status.append,
                        'emit':lambda text:emitted.append({'at_s':time.perf_counter()-started, 'text':text})})
            row = dict(case=case['id'], split=case['split'], mode=mode, question=case['question'],
                acceptance=case.get('accept','Review against the saved evidence.'),
                elapsed_s=time.perf_counter()-started, first_sentence_s=emitted[0]['at_s'] if emitted else None,
                answer=answer, completion=status, receipts=receipts, evidence=selected)
            results.append(row)
            args.output.write_text(json.dumps(results,indent=2),encoding='utf-8')
            print(json.dumps({k:v for k,v in row.items() if k not in ('evidence','receipts')}),flush=True)

if __name__ == '__main__': main()
