"""Shape of the live url_tools read_url hook. Not the live file."""


def read_url(url, offset=0):
    result = {"status": "read", "text": ""}
    if result.get('status') != 'read':
        raise ValueError('URL was not read: ' + str(result.get('error') or result.get('status')))
    return result


def fetch_image(url):
    import web_refusal_facts  # noqa: F401
    import solo_edit_room  # noqa: F401
    return url
