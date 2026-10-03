from common import *
imp = json.load(open(MAIN + 'impulse.json', encoding='utf-8'))
tot = collections.Counter()
for k in ('paint', 'play', 'discord'):
    h = imp[k]['history']
    last_word = None
    c = collections.Counter()
    for x in h:
        how = str(x.get('how', ''))
        if how.startswith('done'):
            last_word = x.get('word')
        elif how.startswith('asked'):
            yn = 'yes' if 'yes' in how else 'no'
            c[(last_word, yn)] += 1
            tot[(last_word, yn)] += 1
    print(k, dict(c))
print('ALL', dict(tot))
for w in ('good', 'bad', None):
    y = tot.get((w, 'yes'), 0); n = y + tot.get((w, 'no'), 0)
    print(f'P(say yes | last word = {w}) = {y}/{n}')
