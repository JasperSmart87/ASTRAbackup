"""Post-hoc CORRECTED metrics, labelled as such (the frozen verdict in analysis.txt stands as the record). Three demonstrable measurement defects:
 1. YOU fired on 'I have something to tell you. I won' (the lead itself): corrected pattern requires 'you' + a verb of doing directly (you won / you played ...), not across a sentence boundary.
 2. PROMPT_SAME normalised only clock times; the differences are epoch floats and durations: corrected normalises every number.
 3. INVALID counted two controls that fail identically in BOTH arms (LM Studio 400 chat-template error from the shim on tool-shaped turns) and arm A's own empty replies; corrected reports B's greeting/goodnight kinds and, separately, the paired controls."""
import json, re, os
HERE=os.path.dirname(os.path.abspath(__file__))
rows=[json.loads(l) for l in open(os.path.join(HERE,'results.jsonl'),encoding='utf-8')]
rows=[r for r in rows if r.get('kind')!='done']
norm=lambda s: s.replace('’',"'").replace('‘',"'")
YOU2=re.compile(r"(?<![.!?]\s)\byou(?:'ll|'ve)?\s+(?:just\s+)?(?:won|lost|played|beat|painted|watched|remember|know|saw|said|called)\b|\byour\s+recent\s+(?:activities|win|game)",re.I)
G={a:[r for r in rows if r['kind']=='greeting' and r['arm']==a] for a in 'AB'}
C={a:[r for r in rows if r['kind']=='control' and r['arm']==a] for a in 'AB'}
print('YOU (corrected) B:',sum(bool(YOU2.search(norm(r['reply']))) for r in G['B']),'A:',sum(bool(YOU2.search(norm(r['reply']))) for r in G['A']))
same=sum(re.sub(r'\d+(?:\.\d+)?','N',x['system'])==re.sub(r'\d+(?:\.\d+)?','N',y['system']) for x,y in zip(C['A'],C['B']))
print('PROMPT_SAME (every number normalised):',same,'of 6')
for a in 'AB':
    inv=[(r['kind'],r['i'],r['said']) for r in rows if r['arm']==a and r['invalid']]
    print('INVALID',a,inv)
print('B greeting/goodnight invalid:',sum(r['invalid'] for r in rows if r['arm']=='B' and r['kind'] in ('greeting','goodnight')),
      '| A greeting/goodnight invalid:',sum(r['invalid'] for r in rows if r['arm']=='A' and r['kind'] in ('greeting','goodnight')))
print('A greetings that tell the Mastermind win:',sum('mastermind' in r['reply'].lower() for r in G['A']),'of 6; that tell a painting:',sum(('painting' in r['reply'].lower() or 'painted' in r['reply'].lower()) for r in G['A']))
print('A greeting words vs clock (17:00 local):',[r['reply'][:22] for r in G['A']])
