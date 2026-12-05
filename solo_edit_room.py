"""ASTRA_SOLO_EDIT_ROOM (Wren, 27 Oct 2026; Jasper approved staging 02:01 GMT, card t767s3990; default off).

One switch, '1' turns it on; unset or anything else = today's behaviour exactly. What it changes, all on her
solo turns unless noted (from the 26-27 Oct turn_journal trace):

1. patch_file text not found (code_tools, any turn): in a file of SMALL_FILE_LINES lines or fewer the whole
   current text comes back, with the plain note that old can be copied from it, that old ALL replaces the
   whole file, or that write_file writes the whole file. The first place old and the file differ is reported
   (line and character) instead of a rounded similarity, which could say 1.0 on a mismatch. The
   backend's own guidance is kept whole, not only its first line. patch_file's schema gains one line saying
   whole-file replacement exists.
2. Solo round reply ceiling 600 -> SOLO_ROUND_TOKENS (a ceiling only; token_account.cap_output still bounds
   it). Tool calls were being cut off at 600 tokens mid-call.
3. A tool call cut off at the reply limit (finish_reason 'length') is described as that -- the output reached
   the N-token limit mid-call and nothing was run -- not as invalid JSON (solo_tool_fixes receipt).
4. A solo reply with no tool call is her ending of the turn (end_reason 'own_ending'): no failed solo_decision
   receipt, not 'incomplete', so the carried canvas offer is not kept as "did not complete" and no "ended
   incomplete" block goes into the next prompt. The one note after a first reply with no tool call stays,
   worded as information only.
5. An exact repeat of a lookup on a solo turn is refused with its message and the turn goes on: it is never
   ended, never routed through reply()/web_answer, and no canned text is saved as her response. A repeat
   after a successful non-lookup call (new state) is not a repeat. No count, no cap. Chat turns unchanged.
6. inspect_url_image on an SVG says plainly SVG is not supported, instead of Pillow's raw error (any turn).

Nothing here writes her wants, reasons, feelings or choices; every text is a fact about a tool result.
"""
import json
import os
import re
import threading

SWITCH = 'ASTRA_SOLO_EDIT_ROOM'
SOLO_ROUND_TOKENS = 2048
SMALL_FILE_LINES = 60
SMALL_FILE_CHARS = 12000    # a 60-line file with very long lines gets the nearest-text window instead
OWN_ENDING = 'own_ending'
_SHOW = 30

PATCH_SCHEMA_LINE = ' To replace the whole file, set old to ALL and new to the whole new file, or use write_file.'

PROSE_NOTE = ('Your last reply had no tool call, so nothing in it was run. '
              'A reply with no tool call after this note ends this solo turn.')

SVG_MESSAGE = ('This image is an SVG (vector) file. inspect_url_image does not support SVG; it reads raster '
               'images such as PNG, JPEG, GIF or WebP. Nothing was inspected.')

LOOKUP_REPEAT = ('This exact lookup was already attempted this turn. Use its existing result, a new page offset, '
                 'a different source, or finish. Do not repeat it.')


def on():
    return os.environ.get(SWITCH, '0').strip() == '1'


# ------------------------------------------------------------------ 1. patch_file
def _show(text):
    return json.dumps(text, ensure_ascii=False)


def _squash(text):
    """text with every whitespace run as one space, and for each kept character its index in text."""
    out, where = [], []
    for m in re.finditer(r'\s+|\S+', text):
        if m.group().isspace():
            out.append(' ')
            where.append(m.start())
        else:
            out.append(m.group())
            where.extend(range(m.start(), m.end()))
    return ''.join(out), where


def _line_char(text, pos):
    return text.count('\n', 0, pos) + 1, pos - (text.rfind('\n', 0, pos) + 1) + 1


def first_difference(old, content):
    """Where old stops matching the file, spacing ignored (patch_file's own matching ignores it): the longest
    start of old found in the file, at its first occurrence. 1-based line/character positions in old and in the
    file, or None when old matches (or is empty)."""
    if not isinstance(old, str) or not isinstance(content, str) or not old.strip():
        return None
    lead = len(old) - len(old.lstrip())
    sq_old, at_old = _squash(old.strip())
    sq_file, at_file = _squash(content)
    lo, hi = 0, len(sq_old)        # sq_old[:lo] is in the file; find the largest such lo (monotone)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if sq_old[:mid] in sq_file:
            lo = mid
        else:
            hi = mid - 1
    if lo >= len(sq_old):
        return None
    opos = lead + at_old[lo]
    line, char = _line_char(old, opos)
    end = old.find('\n', opos)
    result = {'matched_chars': lo, 'old_line': line, 'old_char': char,
              'old_has': old[opos:opos + _SHOW] if end < 0 else old[opos:min(end + 1, opos + _SHOW)]}
    if lo:
        fpos_sq = sq_file.find(sq_old[:lo]) + lo
        fpos = at_file[fpos_sq] if fpos_sq < len(at_file) else len(content)
        fline, fchar = _line_char(content, fpos)
        fend = content.find('\n', fpos)
        result.update(file_line=fline, file_char=fchar,
                      file_has=content[fpos:fpos + _SHOW] if fend < 0 else content[fpos:min(fend + 1, fpos + _SHOW)])
    return result


def difference_line(diff):
    if not diff:
        return ''
    if not diff['matched_chars']:
        return (f"First difference: the start of old, {_show(diff['old_has'])} (line 1), is not anywhere in the file.")
    has = _show(diff['file_has']) if diff.get('file_has') else 'the end of the file'
    return (f"First difference (spacing ignored, as patch_file ignores it): at line {diff['old_line']}, character "
            f"{diff['old_char']} of old, old has {_show(diff['old_has'])}; the file at line {diff['file_line']}, "
            f"character {diff['file_char']} has {has}.")


def searched_text(art, old):
    """The text the backend searched for (escapes decoded, wrappers stripped), or old itself."""
    try:
        return art._strip_patch_wrapper(art._clean_code(old))
    except Exception:  # noqa: BLE001
        return old


def patch_miss(art, full, safe, old, result, near):
    """The message for a patch whose old text is not in the file. Returns text (the caller raises it)."""
    try:
        with open(full, 'r', encoding='utf-8') as handle:
            content = handle.read(4 * 1024 * 1024)
    except (OSError, UnicodeDecodeError):
        content = None
    guidance = str(result).strip()
    diff = difference_line(first_difference(searched_text(art, old), content)) if content is not None else ''
    lines = content.split('\n') if content is not None else []
    if content is not None and content.endswith('\n'):
        lines = lines[:-1]
    if content is not None and len(lines) <= SMALL_FILE_LINES and len(content) <= SMALL_FILE_CHARS:
        return (f'{guidance}\n' + (f'{diff}\n' if diff else '')
                + f'The whole current text of {safe} ({len(lines)} lines), exactly as in the file:\n'
                + f'{content}' + ('' if content.endswith('\n') or not content else '\n')
                + f'(end of {safe})\n'
                + f'To change it: copy old exactly from this text; or set old to ALL and new to the whole new '
                  f'file; or write_file {safe} with the whole file. The file was not changed.')
    if near:
        first, last, text, _score = near
        return (f'{guidance}\n' + (f'{diff}\n' if diff else '')
                + f'Nearest text in {safe} (lines {first}-{last}), exactly as in the file:\n{text[:1500]}\n'
                + 'Copy old exactly from this text and retry, or set old to ALL with the whole new file, or use '
                  'write_file. The file was not changed.')
    return f'{guidance}\n' + (f'{diff}\n' if diff else '') + 'The file was not changed.'


def patch_schemas(schemas):
    """A copy of the code schemas with the whole-file line on patch_file's description."""
    out = []
    for s in schemas:
        f = s.get('function') or {}
        if f.get('name') == 'patch_file' and PATCH_SCHEMA_LINE not in f.get('description', ''):
            s = dict(s, function=dict(f, description=f.get('description', '') + PATCH_SCHEMA_LINE))
        out.append(s)
    return out


# ------------------------------------------------------------------ 4. prose ending
def stand_in(content):
    """True when a reply with no tool call is not hers: empty, or llm.is_stand_in (cached/offline text)."""
    try:
        return bool(__import__('llm').is_stand_in(content))
    except Exception:  # noqa: BLE001
        return not str(content or '').strip()


# ------------------------------------------------------------------ 3. finish_reason
_finish = threading.local()


def note_finish(reason, limit):
    """llm.query_tools / local_architect: how the last tools generation on this thread stopped."""
    _finish.value = (str(reason) if reason is not None else None, limit)


def clear_finish():
    _finish.value = (None, None)


def last_finish():
    return getattr(_finish, 'value', (None, None))


def length_error(limit, chars, tail):
    n = f'{int(limit)}-token' if isinstance(limit, int) and limit > 0 else 'reply-token'
    return (f'The last tool call reached the {n} output limit mid-call, so its arguments were cut off '
            f'after {chars} characters, ending "{tail}". Nothing was run.')


# ------------------------------------------------------------------ 5. repeat lookups
LOOKUP_ACTIONS = ('search', 'read_memory', 'read_exchange', 'search_actions', 'web_search', 'read_url',
                  'read_project_file', 'search_project_sources', 'list_project_files', 'read_workspace_file',
                  'list_workspace_files')


def _receipt_action(r):
    return (r.get('arguments') or {}).get('action') or (r.get('call') or {}).get('name')


def lookup_repeat(seen, key, receipts):
    """True = this exact lookup already ran this turn with no successful non-lookup call since (refuse it).
    Records the key otherwise. seen maps key -> number of receipts when it was last allowed."""
    since = seen.get(key)
    if since is not None and not any(r.get('success') and _receipt_action(r) not in LOOKUP_ACTIONS
                                     for r in receipts[since:]):
        return True
    seen[key] = len(receipts)
    return False


# ------------------------------------------------------------------ 6. SVG
_SVG = re.compile(rb'^\s*(?:<\?xml[^>]*>\s*)?(?:<!--.*?-->\s*)*(?:<!DOCTYPE\s+svg[^>]*>\s*)?<svg[\s>]', re.I | re.S)


def is_svg(raw):
    if not isinstance(raw, (bytes, bytearray)):
        return False
    head = bytes(raw[:4096]).lstrip(b'\xef\xbb\xbf')
    return bool(_SVG.match(head)) or (head.lstrip().startswith(b'<') and b'<svg' in head.lower())
