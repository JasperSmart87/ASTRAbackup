"""Indicators over conversation turns (origin 'human turn', person speakers only).

A1 repeated ask  : two person-asks by the same speaker class within W minutes whose requests are (def A) identical after normalisation, or
                   (def B) both self-directed questions (life_record's own cue list: thoughts/feelings/what-have-you-been-up-to).
A2 reply repeat  : for a repeated ask j with earlier ask i in the same cluster: containment of reply_j's 3-word shingles in the union of the
                   cluster's earlier replies (share of what she says now that she already said).
A3 acknowledged  : reply_j contains a back-reference cue to the earlier ask/answer (lexical list below).
A4 world novelty : number of recorded events (paint/play/discord impulse rows, watch entries, activity revisions, solo turns) with ts in (t_i, t_j].
"""
from common import *
sys.path.insert(0, MAIN)
import importlib
life = importlib.import_module('life_record')
CUE = life._CUE

SYSTEM_SPEAKERS = ('my wanting', 'the easel', 'the game table', 'Codex')
TEST_PREFIX = re.compile(r'^\s*(use |read |inspect |watch test|open sokoban|create a new|save your|answer only|look through|start one minute|choose one|explain the difference|please read|what is my wife|how did you wake)', re.I)

ACK = re.compile(r"\b(again|same as|as i (?:said|mentioned|told)|i (?:just|already) (?:said|told|mentioned)|as before|like before|a (?:minute|moment|few minutes|bit) ago|"
                 r"just (?:now|told)|earlier (?:you|i|we)|nothing (?:new|has changed|else)|no (?:new|change)|since (?:you asked|then|last)|still (?:the same|have)|"
                 r"you (?:already|just) asked|you asked (?:me )?(?:this|that|a moment))\b", re.I)

def norm_req(s):
    return ' '.join(words(s))

def clean(s):
    s = re.sub(r'[\*_`#]', ' ', s or '')
    return s

def sh3(s):
    return shingles(clean(s), 3)

def person_asks():
    turns = load_turns()
    out = []
    for t in turns:
        if t.get('origin') != 'human turn' or t.get('speaker') in SYSTEM_SPEAKERS:
            continue
        req = t.get('request') or ''
        if len(req) > 240 or TEST_PREFIX.search(req):
            continue
        out.append(t)
    return out

def events_between(t0, t1):
    n = 0
    imp = json.load(open(MAIN + 'impulse.json', encoding='utf-8'))
    for k, v in imp.items():
        if isinstance(v, dict):
            for h in v.get('history') or []:
                if isinstance(h, dict) and isinstance(h.get('ts'), (int, float)) and t0 < h['ts'] <= t1 and str(h.get('how', '')).startswith('done'):
                    n += 1
    try:
        for line in open(MAIN + 'watch_video_entries.jsonl', encoding='utf-8'):
            try:
                d = json.loads(line)
            except Exception:
                continue
            for v in d.get('viewings') or []:
                ts = v.get('ended')
                if isinstance(ts, (int, float)) and t0 < ts <= t1:
                    n += 1
    except OSError:
        pass
    return n

def clusters(asks, window_min=60, class_window_min=30):
    """Greedy: a turn joins the open cluster when (A) its request equals the cluster's last request within window_min, or (B) both are
    self-directed questions (life_record._CUE) within class_window_min. Speaker labels are ignored (the label flips Jasper -> None mid-conversation)."""
    cl = []
    for t in asks:
        req = t['request']
        placed = False
        for c in reversed(cl):
            last = c['turns'][-1]
            gap = t['_at'] - last['_at']
            a_ident = norm_req(req) == norm_req(last['request']) and gap <= window_min * 60
            b_cue = bool(CUE.search(req)) and bool(CUE.search(last['request'])) and gap <= class_window_min * 60
            if a_ident or b_cue:
                c['turns'].append(t)
                if b_cue and not a_ident:
                    c['kind'] = 'B'
                placed = True
                break
        if not placed:
            cl.append({'turns': [t], 'kind': 'A'})
    return [c for c in cl if len(c['turns']) >= 2]

def analyse(window_min=60, verbose=True):
    asks = person_asks()
    cls = clusters(asks, window_min)
    pairs = []
    for c in cls:
        ts = c['turns']
        seen = set()
        for k, t in enumerate(ts):
            r = t.get('response') or ''
            s = sh3(r)
            if k > 0:
                prev_union = seen
                ov = containment(s, prev_union) if s else None
                # max pairwise vs any earlier reply
                mx = max((containment(s, sh3(u.get('response') or '')) or 0) for u in ts[:k])
                ack = bool(ACK.search(r))
                ev = events_between(ts[k - 1]['_at'], t['_at'])
                pairs.append(dict(at=t['_at'], period=period_of(t['_at']), n=k + 1, gap_min=(t['_at'] - ts[k - 1]['_at']) / 60.0,
                                  ov=ov, mx=mx, ack=ack, ev=ev, req=t['request'][:50], speaker=t.get('speaker')))
            seen |= s
    return asks, cls, pairs

if __name__ == '__main__':
    asks, cls, pairs = analyse()
    print('person asks:', len(asks), ' repeated-ask clusters (>=2 in 60 min):', len(cls))
    for c in cls:
        t0 = c['turns'][0]
        print(' ', datetime.datetime.fromtimestamp(t0['_at']).strftime('%m-%d %H:%M'), 'x%d' % len(c['turns']), c['kind'], collections.Counter((t.get('speaker')) for t in c['turns']),
              '|', t0['request'][:60].replace('\n', ' '))
    print()
    def summ(label, ps):
        if not ps:
            print(label, 'n=0'); return
        ovs = [p['ov'] for p in ps if p['ov'] is not None]
        hi = [p for p in ps if p['ov'] is not None and p['ov'] >= 0.5]
        print(f"{label}: repeat replies n={len(ps)} mean containment of new reply in earlier replies={sum(ovs)/len(ovs):.2f}  >=0.5: {len(hi)}/{len(ps)}; "
              f"acknowledged (cue) {sum(1 for p in ps if p['ack'])}/{len(ps)}; of the >=0.5 ones acknowledged {sum(1 for p in hi if p['ack'])}/{len(hi)}; "
              f"world events between asks: total {sum(p['ev'] for p in ps)} (replies with 0 new events: {sum(1 for p in ps if p['ev']==0)})")
    for pname, a, b in PERIODS:
        summ(pname[:2], [p for p in pairs if p['period'] == pname])
    summ('ALL', pairs)
    print()
    for p in pairs:
        print(datetime.datetime.fromtimestamp(p['at']).strftime('%m-%d %H:%M'), p['speaker'], 'ask#%d' % p['n'], 'gap %.1f min' % p['gap_min'],
              'ov=%s' % (None if p['ov'] is None else round(p['ov'], 2)), 'max_pair=%.2f' % p['mx'], 'ack=%s' % p['ack'], 'events_since=%d' % p['ev'], '|', p['req'])
