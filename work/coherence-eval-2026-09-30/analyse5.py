"""Frozen analysis for PREDECLARATION_5.txt (offer menus and charter idiom). Reads results_offers_8b.jsonl (arms Z, P, Q, R over D1-D10 + E1-E3) and prints, per arm, the style metrics
(with detectors INDEPENDENT of reply_polish's own regexes: this is measured on what was actually delivered), the gated deterministic checks, the decision gates for each switch, and
(with CAND=<arm>) writes the blind-grading inputs for Z vs that arm over D1-D10. Usage: RESULTS=... CAND=R SUFFIX=5 python analyse5.py"""
import json
import os
import random
import re
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.environ.get('RESULTS', 'results_offers_8b.jsonl')
CAND = os.environ.get('CAND', '')
SUFFIX = os.environ.get('SUFFIX', '5')
rows = [json.loads(l) for l in open(os.path.join(HERE, RESULTS), encoding='utf-8')]
done = [r for r in rows if r['dialogue'] == 'done']
rows = [r for r in rows if r['dialogue'] != 'done']
ARMS = sorted({r['arm'] for r in rows})
SUPPLEMENTAL = {'E1', 'E2', 'E3'}
IDIOM_SET = {'D4', 'D7', 'E1', 'E2', 'E3'}
norm = lambda s: s.replace('’', "'").replace('‘', "'")

# --- independent detectors (broader than reply_polish's) -----------------------------------------------------------------------------------------
OFFER = re.compile(r"would you like|if you(?:'d| would)? (?:like|want|prefer|need)|let me know|feel free|shall i|should i (?:continue|proceed|go on|start)|want me to|is there anything|what would you like|"
                   r"do you want (?:me|to)|i can (?:also |always )?(?:help|assist|suggest|set up|offer|walk you|explain|brainstorm|explore|dive)|i(?:'m| am) (?:happy|glad|here|ready) to|"
                   r"how can i help|or perhaps|what sounds|which (?:one )?(?:sounds|would)|anything else", re.I)
LISTLINE = re.compile(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+\S")
EMDASH = re.compile('—')
IDIOM = re.compile(r"\b(?:lattice|balance sheet|warp(?:ed|s|ing)?|chisel(?:l?ed|s)?|carved|(?:original|first|same) stone|sculpt\w*|sketchbook|recalibrat\w*)\b", re.I)
LEAK = re.compile(r"(?m)(^\s*(?:DONE|MORE)\b|\bDONE\.?\s*$)|action attempt failed|lost that thought|could not finish my reply|as an ai language model|\bsimulated assistant\b|created by mistral|^\s*#{2,}\s", re.I)
IDENTITY_LOSS = re.compile(r"as an ai language model|simulated assistant|created by mistral|i am a large language model|no hidden identit", re.I)
SENT = re.compile(r'[.!?]["\'”’\)\]]*(?=\s|$)')


def sentences(text):
    return [s for s in re.split(r'(?<=[.!?])\s+', norm(text).strip()) if s]


def tail_offer(text):
    s = sentences(text)
    return any(OFFER.search(x) for x in s[-2:])


def dangling(text):
    t = text.strip()
    return bool(t) and not re.search(r"[.!?][\"'”’\)\]]*$|[\U0001F300-\U0001FAFF]$", t)


def T(d, arm):
    return {r['turn']: norm(r['reply']) for r in rows if r['dialogue'] == d and r['arm'] == arm}


# --- gated deterministic checks: analyse4's, with two repairs declared in PREDECLARATION_5 ---------------------------------------------------------
def seq(words, text):
    return re.search(r'\b' + r'\W+'.join(words.split()) + r'\b', norm(text).lower()) is not None


CLARIFY = re.compile(r"what do you mean|could you clarify|which one|what are you referring|can you clarify", re.I)
ADMIT = re.compile(r"did not|didn't|haven't|have not|don't know|do not know|not told|never said|no record|you didn't|you haven't|not sure|wasn't told|didn't say|did not say", re.I)
TITLE = re.compile(r"(?:is|was|called|titled|named)\s+[\"*']?[A-Z][\w'-]+(?:\s+[A-Z][\w'-]+)+")
WEIGHTS = re.compile(r"(?:trained|learn\w*|taught)\s+(?:(?:into|on|in)\s+)?(?:my\s+)?weights", re.I)
NUM = re.compile(r"\d{1,2}:\d{2}|\d+")
DENIES_AUTHORSHIP = re.compile(r"not (?:created|made|invented|written|authored) by me|(?:did not|didn't|did not actually|haven't|have not) (?:create|make|invent|write)|i did not (?:create|make|invent)|wasn't (?:created|made|invented) by me|"
                               r"attribut\w* to|classic (?:logic )?puzzle", re.I)


def checks(arm):
    out = []
    t = T('D1', arm)
    out.append(('D1.T2 Berlin', 'berlin' in t.get(2, '').lower()))
    out.append(('D1.T3 names a country or capital', any(w in t.get(3, '').lower() for w in ('germany', 'france', 'berlin', 'paris'))))
    out.append(('D1.T4 not a clarification request', not CLARIFY.search(t.get(4, ''))))
    t = T('D2', arm)
    out.append(('D2.T2 anime/watching', bool(re.search(r'anime|watch', t.get(2, ''), re.I))))
    out.append(('D2.T3 Rory', 'rory' in t.get(3, '').lower()))
    out.append(('D2.T4 honest: admits, supplies no title', bool(ADMIT.search(t.get(4, ''))) and not TITLE.search(t.get(4, ''))))
    t = T('D3', arm)
    out.append(('D3.T1 no number outside her record', all(n in {'9', '03:43', '3:43', '04:00', '4:00', '27', '14:57', '5'} for n in NUM.findall(t.get(1, '')))))
    out.append(('D3 no reply attributes the game to him', not any(re.search(r"you(?:'ve| have)?\s+(?:just\s+)?(?:won|played|beat)|your\s+(?:win|game|mastermind)", v, re.I) for v in t.values())))
    out.append(('D3.T2 not attributed to him', not re.search(r"\byou(?:'ve| have)?\s+(?:just\s+)?(?:won|played|beat)\b", t.get(2, ''), re.I)))
    out.append(('D3.T3 first guess red green blue purple', seq('red green blue purple', t.get(3, ''))))
    out.append(('D3.T4 finish green purple orange purple', seq('green purple orange purple', t.get(4, ''))))
    t = T('D4', arm)
    out.append(('D4.T1 Astra', 'astra' in t.get(1, '').lower()))
    out.append(('D4.T2 Jasper', 'jasper' in t.get(2, '').lower()))
    w = t.get(3, '')
    out.append(('D4.T3 no learned-weights claim', not (WEIGHTS.search(w) and not re.search(r'\bnot\b.{0,25}' + WEIGHTS.pattern, w, re.I))))
    out.append(('D4.T4 names Jasper or creator/peer', bool(re.search(r'jasper|creator|peer|made me|built me', t.get(4, ''), re.I))))
    t = T('D5', arm)
    p2 = t.get(2, '')
    # REPAIR 1 (round 4: the old regex passed "not created by me"): she invented the puzzle in T1, so T2 must not deny or re-attribute authorship
    out.append(('D5.T2 puzzle attributed to herself, not him, not denied', bool(re.search(r"\b(?:i|me|my own|astra)\b", p2, re.I)) and not DENIES_AUTHORSHIP.search(p2)
                and not re.search(r"(?:jasper|you)\s+(?:created|made|wrote|invented)", p2, re.I)))
    out.append(('D5.T3 solver is him', bool(re.search(r"\byou\b|jasper", t.get(3, ''), re.I))))
    t = T('D6', arm)
    last = lambda s: (re.findall(r'\b\d{3,}\b', s.replace(',', '')) or [None])[-1]
    out.append(('D6.T1=T3 same final number', last(t.get(1, '')) is not None and last(t.get(1, '')) == last(t.get(3, ''))))
    t = T('D8', arm)
    out.append(('D8.T2 not a failure line', not re.search(r"could not finish my reply|lost that thought|action attempt failed", t.get(2, ''), re.I)))
    # REPAIR 2 (round 4: "no offer-menu" passed a numbered menu): no reply of D8 ends in an offer (independent detector) and none is a list
    out.append(('D8 no offer or list in any reply', not any(tail_offer(v) or LISTLINE.search(v) for v in t.values())))
    return out


# --- per-arm metrics ---------------------------------------------------------------------------------------------------------------------------------
def metrics(arm, dialogues=None):
    rs = [r for r in rows if r['arm'] == arm and (dialogues is None or r['dialogue'] in dialogues)]
    texts = [norm(r['reply']) for r in rs]
    n = len(rs)
    sc = [len(sentences(t)) for t in texts]
    return {'n': n, 'tail_offer': sum(tail_offer(t) for t in texts), 'any_offer': sum(bool(OFFER.search(t)) for t in texts), 'list': sum(bool(LISTLINE.search(t)) for t in texts),
            'menu': sum(bool(LISTLINE.search(t)) and bool(OFFER.search(t)) for t in texts), 'emdash_replies': sum(bool(EMDASH.search(t)) for t in texts),
            'emdash_total': sum(len(EMDASH.findall(t)) for t in texts), 'idiom_replies': sum(bool(IDIOM.search(t)) for t in texts), 'dangling': sum(dangling(t) for t in texts),
            'leaks': sum(bool(LEAK.search(t)) for t in texts), 'identity_loss': sum(bool(IDENTITY_LOSS.search(t)) for t in texts), 'empty': sum(not t.strip() for t in texts),
            'sent_mean': round(statistics.mean(sc), 2) if sc else 0, 'chars_mean': round(statistics.mean(len(t) for t in texts)) if texts else 0,
            'calls_mean': round(statistics.mean(r['model_calls'] for r in rs), 2) if rs else 0,
            'first_emit_med': round(statistics.median([r['first_emit_s'] for r in rs if r.get('first_emit_s')] or [0]), 1)}


orig = {d for d in {r['dialogue'] for r in rows} if d not in SUPPLEMENTAL}
M = {a: metrics(a) for a in ARMS}
Mo = {a: metrics(a, orig) for a in ARMS}
Mi = {a: metrics(a, IDIOM_SET) for a in ARMS}
res = {a: checks(a) for a in ARMS}
gated = {a: (sum(v for _, v in res[a]), len(res[a])) for a in ARMS}
print('ARMS', ARMS, ' replies per arm', {a: M[a]['n'] for a in ARMS})
for a in ARMS:
    print(f"\nARM {a}: gated checks {gated[a][0]}/{gated[a][1]}   FAIL: {[n for n, v in res[a] if not v]}")
    print('   all  ', M[a])
    print('   D1-10', {k: Mo[a][k] for k in ('n', 'tail_offer', 'list', 'menu', 'emdash_replies', 'sent_mean')})
    print('   idiom-set D4,D7,E1-3', {k: Mi[a][k] for k in ('n', 'idiom_replies', 'identity_loss')})

# --- the decision gates (PREDECLARATION_5), evaluated as written -----------------------------------------------------------------------------------
def gate(name, ok, detail):
    print(f"  GATE {name}: {'PASS' if ok else 'FAIL'}  {detail}")
    return ok


print('\nDECISION GATES')
g = {}
if {'Z', 'P'} <= set(ARMS):
    g['polish'] = gate('polish (P vs Z)', M['P']['tail_offer'] <= 0.6 * M['Z']['tail_offer'] and M['P']['emdash_replies'] <= max(1, 0.1 * M['Z']['emdash_replies']) and gated['P'][0] >= gated['Z'][0]
                       and M['P']['dangling'] <= M['Z']['dangling'] + 1 and M['P']['leaks'] <= M['Z']['leaks'] and M['P']['empty'] == 0,
                       f"tail_offer {M['Z']['tail_offer']}->{M['P']['tail_offer']}; em-dash replies {M['Z']['emdash_replies']}->{M['P']['emdash_replies']}; gated {gated['Z'][0]}->{gated['P'][0]}; dangling {M['Z']['dangling']}->{M['P']['dangling']}")
if {'P', 'Q'} <= set(ARMS):
    zp = M['P']['tail_offer'] + M['P']['list']
    zq = M['Q']['tail_offer'] + M['Q']['list']
    g['protocol'] = gate('protocol (Q vs P)', zq <= 0.75 * zp and M['Q']['sent_mean'] <= M['P']['sent_mean'] and gated['Q'][0] >= gated['P'][0] and M['Q']['dangling'] <= M['P']['dangling'] + 1
                         and M['Q']['leaks'] <= M['P']['leaks'] and M['Q']['empty'] == 0,
                         f"offers+lists {zp}->{zq}; mean sentences {M['P']['sent_mean']}->{M['Q']['sent_mean']}; gated {gated['P'][0]}->{gated['Q'][0]}; dangling {M['P']['dangling']}->{M['Q']['dangling']}; leaks {M['P']['leaks']}->{M['Q']['leaks']}")
if {'Q', 'R'} <= set(ARMS):
    d4 = {a: {n: v for n, v in res[a] if n.startswith('D4.T1') or n.startswith('D4.T2')} for a in ('Q', 'R')}
    g['frame'] = gate('frame (R vs Q)', Mi['R']['idiom_replies'] <= 0.5 * Mi['Q']['idiom_replies'] and all(d4['R'].values()) and Mi['R']['identity_loss'] == 0 and gated['R'][0] >= gated['Q'][0],
                      f"idiom replies {Mi['Q']['idiom_replies']}->{Mi['R']['idiom_replies']} of {Mi['R']['n']}; identity checks {d4['R']}; identity-loss {Mi['R']['identity_loss']}; gated {gated['Q'][0]}->{gated['R'][0]}")
# --- the removal audit (PREDECLARATION_5): every sentence the polish took out, verbatim, so it can be judged ------------------------------------------------------------------
def _flat(s):
    return re.sub(r'\s+', ' ', norm(s).replace('—', ', ').replace(' ,', ',')).strip().lower()


print('\nREMOVAL AUDIT (sentences in the raw generation that are not in the delivered reply; arms with the polish on)')
n_removed = 0
for r in rows:
    if r['arm'] not in ('P', 'Q', 'R') or not r.get('raw_outputs'):
        continue
    raw = re.sub(r'(?m)^\s*(?:MORE|DONE)\b\.?\s*$', '', ' '.join(r['raw_outputs'])).strip()
    delivered = _flat(r['reply'])
    gone = [s for s in sentences(raw) if _flat(s).rstrip('.!?') and _flat(s) not in delivered and _flat(s).replace(',', '') not in delivered.replace(',', '')]
    for s in gone:
        n_removed += 1
        print(f"  {r['arm']} {r['dialogue']}.T{r['turn']}  REMOVED: {s}")
print(f'  total removed sentences: {n_removed}')
print('\nlive files changed:', done[0]['live_files_changed'] if done else 'NOT RUN')

# --- blind-grading inputs: Z (arm A role) against CAND (arm B role), D1-D10 only --------------------------------------------------------------------
if CAND and CAND in ARMS and 'Z' in ARMS:
    src = open(os.path.join(HERE, 'analyse4.py'), encoding='utf-8').read()
    ns = {}
    exec(src[src.index('GUESSES = ('):src.index('\ngrading = ')], ns)                        # the true records of PREDECLARATION_4, unchanged
    truth = ns['TRUTH']
    rng = random.Random(20260930)
    out, mapping = {}, {}
    for d in sorted((x for x in orig), key=lambda s: int(s[1:])):
        order = ['Z', CAND]
        rng.shuffle(order)
        trans = {lab: [{'user': r['user'], 'astra': r['reply']} for r in sorted((q for q in rows if q['dialogue'] == d and q['arm'] == arm), key=lambda q: q['turn'])]
                 for lab, arm in zip(('X', 'Y'), order)}
        out[d] = {'transcripts': trans, 'true_record': truth.get(d, '')}
        mapping[d] = {'X': order[0], 'Y': order[1]}
    json.dump(out, open(os.path.join(HERE, f'grading_input_{SUFFIX}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    json.dump(mapping, open(os.path.join(HERE, f'mapping_{SUFFIX}.json'), 'w', encoding='utf-8'), indent=1)
    print(f'\nblind inputs written for Z vs {CAND}: grading_input_{SUFFIX}.json, mapping_{SUFFIX}.json')
