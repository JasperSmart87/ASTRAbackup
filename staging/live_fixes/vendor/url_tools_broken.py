"""The read_url bug: os is used on the not-read path and is not imported.

This is the shape of that bug, not the whole live file. A status of read never
evaluates os. A status other than read does, which is what a PDF URL hits.
"""

_RESULT = {"status": "read", "text": ""}


def read_url(url, offset=0):
    result = dict(_RESULT)
    if result.get("status") != "read":
        if os.environ.get('ASTRA_FILE_URL_FETCH', '0').strip() == '1':
            import live_gaps
            fallen = live_gaps.from_unsupported(result, url)
            if fallen is not None:
                return fallen
        raise ValueError("URL was not read: " + str(result.get("error") or result.get("status")))
    text = result.pop("text", "")
    return {"status": "read", "text": text, "url": url, "offset": offset}
