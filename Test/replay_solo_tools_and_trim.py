"""Replay for the solo-tools-and-trim package (Wren, 20 Oct 2026). Run from the Astra root (a copy, never live).
Prints, for the 41 paint calls that failed overnight and 5 gradient strokes that lost parts, what the receipt says with
ASTRA_PAINT_HONEST off and on; and for three solo opportunity texts, sizes before/after ASTRA_SOLO_PROMPT_TRIM and the tools
named with ASTRA_TOOLS_FROM_INSTRUCTION off/on. Deterministic; reads only the fixture."""
import contextlib, importlib, io, json, os, re, sys
sys.path.insert(0, os.getcwd())
for k, v in (('ASTRA_PAINT_STROKES_PLUS', '1'), ('ASTRA_PAINT_MULTI_SHAPE_SPLIT', '1'), ('ASTRA_PAINT_GRADIENT_LABEL', '1')):
    os.environ[k] = v
from astra_tools import brush
import solo_trim
F = json.load(open(os.path.join('Test', 'fixtures', 'solo_tools_trim_20261020.json'), encoding='utf-8'))


def toks(args):
    t = [w for a in args for w in str(a).split()]
    t = [p for w in t for p in (w.split(',') if ',' in w and re.fullmatch(r'[-+\d.,]+', w) else [w]) if p]
    return t


def stroke(args):
    st = {'width': 800, 'height': 600, 'strokes': [], 'open': True}
    t = toks(args); ms = brush._multi_shape(t)
    try:
        if ms:
            raise ValueError('one stroke names several shapes')
        return 'OK ' + brush._parse_stroke(t).get('shape', '')
    except Exception as e:  # noqa: BLE001
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            s, e = brush._plus_second_look(st, t, e, multi=ms)
        if s is None:
            return 'REFUSED: ' + str(e).split('\n')[0][:260]
        return 'OK {}{}'.format(s['shape'], ' (' + s['note'] + ')' if s.get('note') else '')


changed = 0
print('== paint: failed overnight ({}) + lossy successes ({})'.format(len(F['failed']), len(F['lossy'])))
for c in F['failed'] + F['lossy']:
    if c['command'] != 'stroke':
        print('{} {} {!r}: not a stroke; the FORMS description now states this form'.format(c['at'], c['command'], ' '.join(map(str, c['args']))[:70]))
        continue
    os.environ['ASTRA_PAINT_HONEST'] = '0'; old = stroke(c['args'])
    os.environ['ASTRA_PAINT_HONEST'] = '1'; new = stroke(c['args'])
    changed += old != new
    print('{} stroke {!r}\n   off: {}\n   on : {}{}'.format(c['at'], ' '.join(map(str, c['args']))[:90], old[:200], new[:330], '' if old == new else '   <== says more'))
print('strokes whose receipt says more with HONEST on:', changed)
os.environ.pop('ASTRA_PAINT_HONEST', None)
import memory_agent as M
import daily_tools
names_all = {t['function']['name'] for t in daily_tools.SCHEMA}
print('== solo prompt and tool names')
for name, r in sorted(F['requests'].items()):
    r2 = solo_trim.rewrite(r)
    a = sorted(set(M.requested_tool_names(r, include_body=True)) & names_all)
    b = sorted(set(M.requested_tool_names(solo_trim.instruction_text(r), include_body=True)) & names_all)
    print('{}: chars {:,} -> {:,} (est tokens {:,} -> {:,}); tools named {} -> {}; dropped {}'.format(
        name, len(r), len(r2), (len(r) + 2) // 3, (len(r2) + 2) // 3, len(a), len(b), sorted(set(a) - set(b))))
