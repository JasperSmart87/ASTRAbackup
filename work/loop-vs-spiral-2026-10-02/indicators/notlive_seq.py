from common import *
solo = solo_turns()
tot_turns = 0; calls_after = 0
for t in solo:
    seen_false = False
    n_after = 0; n_notlive = 0
    for r in t['receipts']:
        sg = call_sig(r)
        res = r.get('result')
        if sg[0] == 'world' and isinstance(res, dict) and res.get('body_live') is False:
            seen_false = True
        if sg[0] == 'read_body' and isinstance(res, dict) and res.get('body_live') is False:
            seen_false = True
        if sg[0] == 'world' and r.get('success') is False and 'not live' in (r.get('error') or '').lower():
            n_notlive += 1
            if seen_false:
                n_after += 1
    if n_notlive:
        tot_turns += 1; calls_after += n_after
        print(datetime.datetime.fromtimestamp(t['_at']).strftime('%m-%d %H:%M'), 'not-live failures', n_notlive, 'of which AFTER the same turn already read body_live=False:', n_after, '| calls:', [sg for sg in (call_sig(r) for r in t['receipts']) if sg[0] == 'world'])
print('turns with a not-live failure:', tot_turns, ' failures made after body_live=False was already on the page:', calls_after)
