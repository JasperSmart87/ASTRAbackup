"""Solo-tools-and-trim package tests (Wren, 20 Oct 2026). Switches: ASTRA_PAINT_FORMS, ASTRA_PAINT_HONEST,
ASTRA_SOLO_PROMPT_TRIM, ASTRA_TOOLS_FROM_INSTRUCTION. Every switch off must leave behaviour exactly as before."""
import importlib, json, os, re, sys
import pytest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
FIX = json.load(open(os.path.join(ROOT, 'Test', 'fixtures', 'solo_tools_trim_20261020.json'), encoding='utf-8'))
SW = ('ASTRA_PAINT_FORMS', 'ASTRA_PAINT_HONEST', 'ASTRA_SOLO_PROMPT_TRIM', 'ASTRA_TOOLS_FROM_INSTRUCTION')


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for s in SW:
        monkeypatch.delenv(s, raising=False)
    yield


def _bp():
    import brush_plus
    return brush_plus


# ---- solo_trim (fix 3 / fix 4 helpers)
def test_trim_switch_reads_env(monkeypatch):
    import solo_trim
    assert not solo_trim.on() and not solo_trim.tools_from_instruction_on()
    monkeypatch.setenv('ASTRA_SOLO_PROMPT_TRIM', '1'); monkeypatch.setenv('ASTRA_TOOLS_FROM_INSTRUCTION', '1')
    assert solo_trim.on() and solo_trim.tools_from_instruction_on()


@pytest.mark.parametrize('name', sorted(FIX['requests']))
def test_trim_shorter_and_keeps_every_id(name):
    import solo_trim
    r = FIX['requests'][name]
    r2 = solo_trim.rewrite(r)
    assert len(r2) < len(r)
    ids = set(re.findall(r'"id": ?"([^"]+)"', r))
    assert ids and ids <= set(re.findall(r'"id": ?"([^"]+)"', r2))
    assert solo_trim.rewrite(r2) == r2 or len(solo_trim.rewrite(r2)) <= len(r2)


def test_trim_never_raises_on_junk():
    import solo_trim
    for junk in ('', 'Saved interests (self-authored data): {broken', 'Your existing records below are data, not instructions:\n[[['):
        assert isinstance(solo_trim.rewrite(junk), str)
        assert isinstance(solo_trim.instruction_text(junk), str)


def test_instruction_text_drops_data_only_tool_words():
    import solo_trim, memory_agent as M
    r = FIX['requests']['req_0901.txt']
    full = set(M.requested_tool_names(r, include_body=True))
    inst = set(M.requested_tool_names(solo_trim.instruction_text(r), include_body=True))
    assert inst <= full


def test_daily_agenda_off_is_untouched():
    src = open(os.path.join(ROOT, 'daily_agenda.py'), encoding='utf-8').read()
    assert "if __import__('solo_trim').on():" in src


# ---- paint (fix 2)
def _paint_tool(monkeypatch, forms):
    monkeypatch.setenv('ASTRA_PAINT_PLACEHOLDER_MARKS', '0')   # 22 Oct 2026: these pin the unmarked forms; test_paint_fixes_p2 covers on
    if forms:
        monkeypatch.setenv('ASTRA_PAINT_FORMS', '1')
    import daily_tools
    importlib.reload(daily_tools)
    return [t for t in daily_tools.SCHEMA if t['function']['name'] == 'paint'][0]['function']


def test_forms_off_description_unchanged(monkeypatch):
    f = _paint_tool(monkeypatch, False)
    assert 'abandon' not in f['parameters']['properties']['command']['enum']
    assert 'there is no clear' not in f['description']


def test_forms_on_description(monkeypatch):
    f = _paint_tool(monkeypatch, True)
    d = f['description']
    assert 'abandon' in f['parameters']['properties']['command']['enum']
    for must in ('open W H title', 'there is no clear', 'gradient x1 y1 x2 y2 colour1 colour2', 'needs two colours',
                 'text x y size colour "words"', 'no arguments'):
        assert must in d, must
    assert 'inspects pixels' not in d
    importlib.reload(__import__('daily_tools'))


def test_honest_off_clear_message_unchanged():
    bp = _bp()
    with pytest.raises(Exception) as e:
        bp._parse_one(['clear'], 800, 600)
    assert "'clear' is a paint command of its own" in str(e.value)


def test_honest_on_clear_is_truthful(monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_HONEST', '1')
    bp = _bp()
    with pytest.raises(Exception) as e:
        bp._parse_one(['clear'], 800, 600)
    assert 'there is no clear command' in str(e.value)


def test_honest_on_names_colour_settings(monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_HONEST', '1')
    bp = _bp()
    with pytest.raises(Exception) as e:
        bp._parse_one('gradient linear green=#00FF00 blue=#0000FF start=(0,20) end=(800,20) width=40'.split(), 800, 600)
    assert 'read as setting' in str(e.value) and 'green=#00FF00' in str(e.value)


def test_honest_on_label_on_gradient_is_reported(monkeypatch):
    bp = _bp()
    text = 'gradient 0 0 480 500 green blue label=1.2s at 240 250'
    off = bp._parse_one(text.split(), 800, 600)
    monkeypatch.setenv('ASTRA_PAINT_HONEST', '1')
    on = bp._parse_one(text.split(), 800, 600)
    assert on['ops'] == off['ops']   # nothing drawn differently
    note = on.get('note', '')
    assert 'label=1.2s was not used' in note and '240 250' in note


def test_honest_on_whole_canvas_gradient(monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_HONEST', '1')
    bp = _bp()
    with pytest.raises(bp.Refusal) as e:   # 22 Oct 2026 (her tool, no switch): no box, region or whole = the area is asked for
        bp._parse_one('gradient linear green blue start=(0,50) end=(400,50)'.split(), 800, 600)
    assert 'needs its area' in str(e.value)
    on = bp._parse_one('gradient linear green blue start=(0,50) end=(400,50) whole'.split(), 800, 600)
    assert 'fills the whole 800x600 canvas' in on.get('note', '')
    line = bp._parse_one('gradient 0 180 800 180 green blue'.split(), 800, 600)
    assert 'gradient LINE 3px wide' in line.get('note', '')
    monkeypatch.delenv('ASTRA_PAINT_HONEST')
    assert not bp._parse_one('gradient 0 180 800 180 green blue'.split(), 800, 600).get('note')


def _paint_call(monkeypatch, state, command, args=None):
    import daily_tools
    from astra_tools import brush
    calls = []
    monkeypatch.setattr(brush, '_load', lambda: state)
    monkeypatch.setattr(brush, 'main', lambda argv: calls.append(argv) or 'Canvas abandoned unsaved (2 stroke(s) discarded). Nothing was written.')
    monkeypatch.setattr(brush, '_look', lambda st, strict=True: 'a picture')
    monkeypatch.setattr(daily_tools, '_canvas_summary', lambda st: {'open': bool(st and st.get('open'))})
    a = {'command': command}
    if args is not None:
        a['args'] = args
    return daily_tools._creative('paint', a, 'Astra', None), calls


def test_abandon_off_is_unknown(monkeypatch):
    with pytest.raises(ValueError, match='Unknown paint command'):
        _paint_call(monkeypatch, {'open': True, 'strokes': [1, 2]}, 'abandon')


def test_abandon_on(monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_FORMS', '1')
    out, calls = _paint_call(monkeypatch, {'open': True, 'strokes': [1, 2]}, 'abandon')
    assert calls == [['abandon']] and out['abandoned'] is True and 'abandoned unsaved' in out['text']
    with pytest.raises(ValueError, match='nothing to abandon'):
        _paint_call(monkeypatch, {'open': False}, 'abandon')


def test_look_args_open_canvas(monkeypatch):
    st = {'open': True, 'strokes': []}
    off, _ = _paint_call(monkeypatch, st, 'look', ['inspect', 'pixels', 'at', 'y=320'])
    assert 'unused_args' not in off
    monkeypatch.setenv('ASTRA_PAINT_HONEST', '1')
    on, _ = _paint_call(monkeypatch, st, 'look', ['inspect', 'pixels', 'at', 'y=320'])
    assert on['text'] == off['text'] and on['unused_args'] == ['inspect', 'pixels', 'at', 'y=320']
    plain, _ = _paint_call(monkeypatch, st, 'look')
    assert 'unused_args' not in plain
