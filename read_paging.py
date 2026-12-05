"""ASTRA_READ_ANY_PAGE: one way of paging for every file type, and a helpful not-found.
Before, page only worked for PDFs: page 2 of a text file silently returned the first window again, and the
result named next_start although the parameter is offset. A missing path only said 'not a file'."""
import os

PAGE_CHARS = 6000
_SKIP = {'.git', '.venv', '__pycache__', 'node_modules'}


def on():
    return os.environ.get('ASTRA_READ_ANY_PAGE', '0').strip() == '1'


def is_pdf(path):
    return str(path or '').lower().endswith('.pdf')


def window_offset(path, page, offset):
    """For non-PDF files, page N (when no offset is given) means the window starting at (N-1)*PAGE_CHARS."""
    page, offset = int(page or 1), int(offset or 0)
    if not is_pdf(path) and offset == 0 and page > 1:
        return (page - 1) * PAGE_CHARS
    return offset


def add_pages(result):
    """Text windows also say which page they are and the next one, so page or offset both work."""
    if not isinstance(result, dict) or 'offset' not in result or result.get('type') == 'pdf':
        return result
    off = int(result.get('offset') or 0)
    result['page'] = off // PAGE_CHARS + 1
    nxt = result.get('next_offset')
    result['next_page'] = (nxt // PAGE_CHARS + 1) if isinstance(nxt, int) else None
    if isinstance(nxt, int):
        result['how_to_continue'] = f'Read on with page {result["next_page"]} (or offset {nxt}).'
    return result


def matches(workspace, path, limit=5, max_files=20000):
    """Files with the same name in the workspace, and whether the whole workspace was searched."""
    name = os.path.basename(str(path or '').replace('\\', '/'))
    hits = []
    seen = 0
    complete = True
    if name:
        for dirpath, dirs, files in os.walk(workspace):
            dirs[:] = [d for d in dirs if d not in _SKIP and not d.startswith('.')]
            seen += len(files)
            if seen > max_files:
                complete = False
                break
            for f in files:
                if f.lower() == name.lower():
                    hits.append(os.path.relpath(os.path.join(dirpath, f), workspace).replace('\\', '/'))
                    if len(hits) >= limit:
                        break
            if len(hits) >= limit:
                break
    return hits, complete


def not_found(workspace, path, limit=5, max_files=20000):
    """Not-found message naming files with the same name elsewhere in the workspace."""
    hits, _ = matches(workspace, path, limit, max_files)
    msg = f'There is no file at {path} in the workspace.'
    if hits:
        msg += ' A file with that name is at: ' + ', '.join(hits) + '.'
    return msg


def follow_on():
    """ASTRA_READ_AUTO_FOLLOW: a missing path with exactly one same-named file opens that file, and says so."""
    return os.environ.get('ASTRA_READ_AUTO_FOLLOW', '0').strip() == '1'


def single_match(workspace, path):
    """The one file with this name in the whole workspace; None when there are none, several, or the search was cut short."""
    hits, complete = matches(workspace, path, limit=2)
    return hits[0] if complete and len(hits) == 1 else None


def follow_note(given, opened):
    return (f'The path you gave ({given}) does not exist. The only file with that name is at {opened}, '
            f'so that file was opened instead. Its real path is {opened}.')
