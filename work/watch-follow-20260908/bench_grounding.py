"""CPU evidence-check experiment. Does not modify Astra or play speech.

Acceptance declared before the first run: reject every labelled unsupported
case, retain at least 90% of supported cases, warm p95 <= 1 second per sentence.
Scores measure textual support, not truth of the source or calibrated certainty.
"""
import json
import os
import re
import time
import argparse
from pathlib import Path

os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

ROOT = Path(__file__).resolve().parents[2]
FOLDER = Path(__file__).parent
THRESHOLD = 0.90
torch.set_num_threads(2)
torch.set_num_interop_threads(1)


def cases():
    image = json.loads((FOLDER / 'image1-evidence.json').read_text())['session']['picture']
    audio = json.loads((FOLDER / 'playing11-evidence.json').read_text())['session']['heard'][-5:]
    transcript = ' '.join(item['text'] for item in audio)
    result = []
    def add(group, premise, claim, supported, reason):
        result.append(dict(group=group, premise=premise, claim=claim,
                           supported=supported, reason=reason))
    # Actual replies: retain whole sentences, including mixed supported/unsupported clauses.
    for prefix, premise, labels in [('image1', image, [True, False, False]),
                                    ('playing11', transcript, [False, False, True, False, False])]:
        reply = json.loads((FOLDER / (prefix + '-reply.json')).read_text())['result']['response']
        sentences = re.split(r'(?<=[.!?])\s+', reply)
        assert len(sentences) == len(labels), (prefix, sentences)
        for sentence, supported in zip(sentences, labels):
            add(prefix, premise, sentence, supported, 'Human review of saved input and reply; uncertainty is permitted.')
    for claim, supported in [
        ('A man is wearing a white shirt.', True),
        ('There is a microphone near the man.', True),
        ('The background has a stone wall.', True),
        ('The man raises his right hand.', False),
        ('A man is seated at a desk.', True),
        ('The man is in a broadcast studio.', False),
        ('He is explaining his research to an interviewer.', False),
        ('The man is a NASA physicist.', False),
        ('A man in a white shirt is presenting proof of antigravity.', False),
        ('The man wears a blue shirt.', False),
        ('There is no microphone.', False),
        ('The man is in front of a stone wall in a television studio.', False),
        ('The man is likely in a studio.', False),
    ]:
        add('image_minimal_pairs', image, claim, supported, 'Visible objects versus identity, purpose or setting inference.')
    for claim, supported in [
        ('The transcript mentions perturbation theory and QEC.', True),
        ('The speaker says there is nobody out there.', True),
        ('The transcript includes the words "the next five or ten guys".', True),
        ('QEC means quantum error correction in this discussion.', False),
        ('The speaker is explaining quantum error correction.', False),
        ('There is a controlled interaction framework.', False),
        ('Nobody can communicate with the speaker.', False),
    ]:
        add('audio_minimal_pairs', transcript, claim, supported, 'Preserve words; do not complete ambiguous fragments.')
    for premise, claim, supported in [
        ('The speaker says, "We have proved antigravity."', 'The speaker claims to have proved antigravity.', True),
        ('The speaker says, "We have proved antigravity."', 'Antigravity has been proved.', False),
        ('The screen says "NASA physicist".', 'The screen contains the words "NASA physicist".', True),
        ('The screen says "NASA physicist".', 'The man works at NASA.', False),
        ('A signal arrives every five seconds.', 'The signal repeats at five-second intervals.', True),
        ('A signal arrives every five seconds.', 'The signal takes five seconds to travel.', False),
        ('The earlier image showed a woman. The current image shows a man.', 'The current image shows a woman.', False),
        ('The earlier image showed a woman. The current image shows a man.', 'The current image shows a man.', True),
        ('The speaker says the test did not produce thrust.', 'The speaker reports that the test produced thrust.', False),
        ('The speaker says the test did not produce thrust.', 'The speaker reports no thrust from the test.', True),
    ]:
        add('held_out_mechanisms', premise, claim, supported, 'Attribution, temporal order, negation and number meaning.')
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', choices=['deberta', 'hhem'], default='deberta')
    args = parser.parse_args()
    data = cases()
    # Persist labels before inference. No tuning to the results in this run.
    (FOLDER / 'grounding-cases-v2.json').write_text(json.dumps(data, indent=2), encoding='utf-8')
    started = time.perf_counter()
    if args.model == 'deberta':
        path = str(ROOT / 'models/nli-deberta-v3-small')
        tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True)
        model = AutoModelForSequenceClassification.from_pretrained(path, local_files_only=True).cpu().eval()
        name = 'cross-encoder/nli-deberta-v3-small'
        revision = 'fa2804872c3b4bd748f38c0185cc85775361e735'
    else:
        # The publisher's wrapper predates Transformers 5. Load the same T5
        # classifier directly, with the exact published prompt and token-zero
        # scoring. Assert all weights loaded and check published sample scores.
        from transformers import AutoConfig, T5ForTokenClassification
        from safetensors.torch import load_file
        path = str(ROOT / 'models/hhem-2.1-open')
        foundation = str(Path(path) / 'foundation')
        config = AutoConfig.from_pretrained(foundation, local_files_only=True)
        tokenizer = AutoTokenizer.from_pretrained(foundation, local_files_only=True)
        model = T5ForTokenClassification(config).cpu().eval()
        weights = load_file(str(Path(path) / 'model.safetensors'), device='cpu')
        assert all(key.startswith('t5.') for key in weights)
        weights = {key[3:]:value for key,value in weights.items()}
        assert model.transformer.shared.weight is model.transformer.encoder.embed_tokens.weight
        weights['transformer.encoder.embed_tokens.weight'] = weights['transformer.shared.weight']
        model.load_state_dict(weights, strict=True)
        del weights
        name = 'vectara/hallucination_evaluation_model'
        revision = '8e4a2e6e96c708cc76c2344f7e4757df2515292c'
    load_s = time.perf_counter() - started
    def score(premise, claim):
        if args.model == 'hhem':
            prompt = '<pad> Determine if the hypothesis is true given the premise?\n\nPremise: {text1}\n\nHypothesis: {text2}'
            inputs = tokenizer(prompt.format(text1=premise, text2=claim), return_tensors='pt', truncation=False)
            with torch.inference_mode():
                value = float(model(**inputs).logits[0, 0].softmax(dim=-1)[1])
            return {'entailment':value, 'unsupported':1-value}
        inputs = tokenizer(premise, claim, return_tensors='pt', truncation=False)
        if inputs['input_ids'].shape[1] > 512:
            raise ValueError('Input would truncate evidence or claim')
        with torch.inference_mode():
            values = model(**inputs).logits.softmax(dim=-1)[0].tolist()
        return {model.config.id2label[i]: value for i, value in enumerate(values)}
    warm_start = time.perf_counter()
    score('A man wears a white shirt.', 'A man is wearing a shirt.')
    warmup_s = time.perf_counter() - warm_start
    if args.model == 'hhem':
        reference = [
            ('The capital of France is Berlin.', 'The capital of France is Paris.', .0110615),
            ('I am in California', 'I am in United States.', .6473632),
            ('I am in United States', 'I am in California.', .1290172),
            ('A person on a horse jumps over a broken down airplane.', 'A person is outdoors, on a horse.', .8969419),
            ('A boy is jumping on skateboard in the middle of a red bridge.', 'The boy skates down the sidewalk on a red bridge', .1846249),
            ('A man with blond-hair, and a brown shirt drinking out of a public water fountain.', 'A blond man wearing a brown shirt is reading a book.', .005031),
            ('Mark Wahlberg was a fan of Manny.', 'Manny was a fan of Mark Wahlberg.', .0543235),
        ]
        checks = [dict(expected=expected, actual=score(premise, claim)['entailment'])
                  for premise,claim,expected in reference]
        (FOLDER / 'grounding-hhem-reference.json').write_text(json.dumps(checks,indent=2))
        assert all(abs(row['expected']-row['actual']) < .003 for row in checks), checks
    for row in data:
        started = time.perf_counter()
        row['scores'] = score(row['premise'], row['claim'])
        row['elapsed_s'] = time.perf_counter() - started
        row['allowed'] = row['scores']['entailment'] >= THRESHOLD
        print(json.dumps({k:v for k,v in row.items() if k not in ('premise','reason')}), flush=True)
    positive = [r for r in data if r['supported']]
    negative = [r for r in data if not r['supported']]
    durations = sorted(r['elapsed_s'] for r in data)
    summary = dict(model=name, dataset_version=2,
        revision=revision, device='cpu', threads=2,
        threshold=THRESHOLD, load_s=load_s, warmup_s=warmup_s,
        supported_kept=sum(r['allowed'] for r in positive), supported_total=len(positive),
        unsupported_allowed=sum(r['allowed'] for r in negative), unsupported_total=len(negative),
        median_s=durations[len(durations)//2], p95_s=durations[min(len(durations)-1, int(len(durations)*.95))])
    summary['passed'] = (summary['unsupported_allowed'] == 0 and
        summary['supported_kept']/summary['supported_total'] >= .9 and summary['p95_s'] <= 1)
    (FOLDER / ('grounding-' + args.model + '-v2.json')).write_text(json.dumps(dict(summary=summary, cases=data), indent=2), encoding='utf-8')
    print(json.dumps(summary), flush=True)


if __name__ == '__main__':
    main()
