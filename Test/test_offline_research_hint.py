"""
test_offline_research_hint.py — prescriptive offline steer (2026-07-08).

Live 22:16-22:28: with the connection down, RESEARCH/SEARCH failed every cycle
(Oracle forecast it at conf 1.00) yet she re-issued them for a dozen cycles,
because "Internet connection severed" taught nothing about what to do offline.
The failure must now name the verbs that work with no network.
"""
from __future__ import annotations

import sys
import types
import unittest


def _load_artificer():
    """Import artificer with optional heavy deps stubbed (sandbox-proof).

    Handles BOTH failure shapes, repeatedly, so a fresh sandbox with none of
    the optional deps still runs this guard test (audit 2026-07-09: the
    original single-retry stub died on `from ddgs import DDGS` -- the bare
    stub module had no DDGS attribute -> ImportError, 5 gate failures that
    were environment noise, not regressions):
      - ModuleNotFoundError('X')            -> stub module X
      - ImportError cannot import name Y of X -> stub attribute X.Y
    """
    import re as _re
    for _ in range(32):
        try:
            import artificer
            return artificer
        except ModuleNotFoundError as e:
            _name = str(e).split("'")[1]
            sys.modules[_name] = types.ModuleType(_name)
        except ImportError as e:
            _m = _re.search(r"cannot import name '([^']+)' from '([^']+)'", str(e))
            if not _m:
                raise
            _attr, _mod = _m.group(1), _m.group(2)
            if _mod not in sys.modules:
                sys.modules[_mod] = types.ModuleType(_mod)
            setattr(sys.modules[_mod], _attr, type(_attr, (), {}))
    raise ImportError("artificer stubbing did not converge")


class OfflineHintIsPrescriptive(unittest.TestCase):
    def test_hint_names_offline_verbs_and_forbids_research(self):
        A = _load_artificer()
        msg = A.Artificer._offline_research_hint(RuntimeError("getaddrinfo failed"))
        # still flags the real condition
        self.assertIn("Internet connection severed", msg)
        self.assertIn("getaddrinfo failed", msg)
        # tells her NOT to keep trying the futile verb
        self.assertIn("do NOT re-issue", msg)
        # names concrete offline-capable verbs
        for verb in ("EXPERIMENT", "FORGE", "READ", "DOCS"):
            self.assertIn(verb, msg)


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------
# No-results is a QUERY problem, not a network problem (live 2026-07-09
# 12:19-12:31: 'site:arxiv.org OR ...' filters returned zero results and the
# severed-connection message fired while plain searches were succeeding --
# wrongly tripping the offline flag that hides web verbs from the MUST-list).
# ---------------------------------------------------------------------------

class _RaisingDDGS:
    def __init__(self, exc):
        self._exc = exc
    def text(self, *a, **kw):
        raise self._exc


def _bare_artificer():
    _A = _load_artificer()
    a = _A.Artificer.__new__(_A.Artificer)
    a._offline_since = None
    return a


def test_no_results_teaches_query_repair_not_offline():
    a = _bare_artificer()
    a.ddgs = _RaisingDDGS(RuntimeError("No results found."))
    msg = _load_artificer().Artificer.web_search(a, "obscure site:arxiv.org query")
    assert "NO RESULTS" in msg
    assert "connection is fine" in msg
    assert "site:" in msg  # teaches dropping the filter
    assert not a.offline(), "no-results must NOT trip the offline flag"


def test_connection_error_still_sets_offline_flag():
    a = _bare_artificer()
    a.ddgs = _RaisingDDGS(ConnectionError("getaddrinfo failed"))
    msg = _load_artificer().Artificer.web_search(a, "anything")
    assert "Internet connection severed" in msg
    assert a.offline(), "a real connection error must trip the offline flag"


def test_successful_search_clears_offline_flag():
    a = _bare_artificer()
    import time as _t
    a._offline_since = _t.time()
    class _OkDDGS:
        def text(self, *aa, **kw):
            return [{"title": "T", "body": "B"}]
    a.ddgs = _OkDDGS()
    msg = _load_artificer().Artificer.web_search(a, "anything")
    assert "[T]: B" in msg
    assert not a.offline()


# ---------------------------------------------------------------------------
# Run 32 (live 2026-07-09 19:34 - 07-10 03:28): 116 of 616 cycles burned on
# NO RESULTS. She wrote instructions ABOUT searching ("Broaden the query to
# include more general terms related to ...") instead of search terms; the
# academic bias then appended six site: filters (guaranteed miss); and the
# error told her to drop filters SHE never added. Pinned: (1) meta-
# instruction payloads are rejected before the web is touched, on BOTH web
# verbs; (2) legitimate queries containing meta-ish words still pass;
# (3) a coder-biased query that finds nothing is retried verbatim.
# ---------------------------------------------------------------------------

class _RecordingDDGS:
    def __init__(self, results=()):
        self.calls = []
        self._results = list(results)
    def text(self, query, max_results=3):
        self.calls.append(query)
        return list(self._results)


META_QUERY = ("Broaden the query to include more general terms related to "
              "qualitative and mixed-methods approaches in causal inference.")


def test_meta_instruction_blocked_on_web_search_before_web_touched():
    a = _bare_artificer()
    a.ddgs = _RecordingDDGS()
    msg = _load_artificer().Artificer.web_search(a, META_QUERY)
    assert "NOT queried" in msg
    assert "literal keywords" in msg
    assert a.ddgs.calls == [], "the web must not be touched for a meta query"


def test_meta_instruction_blocked_on_web_research_too():
    a = _bare_artificer()
    a.ddgs = _RecordingDDGS()
    msg = _load_artificer().Artificer.web_research(a, META_QUERY)
    assert "NOT queried" in msg
    assert a.ddgs.calls == []


def test_legitimate_query_with_metaish_words_still_searches():
    a = _bare_artificer()
    a.ddgs = _RecordingDDGS([{"title": "t", "body": "b", "href": ""}])
    msg = _load_artificer().Artificer.web_search(
        a, "expanding window search optimization python")
    assert "NOT queried" not in msg
    assert len(a.ddgs.calls) == 1


def _bare_coder(web_research_replies):
    """Coder with a stub artificer whose web_research pops scripted replies."""
    import coder as _coder_mod

    class _StubArtificer:
        def __init__(self, replies):
            self._replies = list(replies)
            self.calls = []
        def web_research(self, query, limit=4):
            self.calls.append(query)
            return self._replies.pop(0)

    c = _coder_mod.Coder.__new__(_coder_mod.Coder)
    c.artificer = _StubArtificer(web_research_replies)
    return c


def test_biased_no_hit_query_retried_verbatim():
    # academic-shaped query -> site: filters appended -> zero hits -> the
    # verbatim retry succeeds and ITS result is returned.
    c = _bare_coder(["The web search returned no relevant data.",
                     "--- SEARCH SNIPPETS ---\n[paper]: found it"])
    out = c.research("topology of narrative causal inference")
    assert "found it" in out
    assert len(c.artificer.calls) == 2
    assert "site:" in c.artificer.calls[0]
    assert "site:" not in c.artificer.calls[1]


def test_unbiased_no_hit_query_not_retried():
    c = _bare_coder(["The web search returned no relevant data."])
    out = c.research("zzqx gibberish blorp")
    assert "no relevant data" in out
    assert len(c.artificer.calls) == 1


def test_biased_query_with_hits_searched_once():
    c = _bare_coder(["--- SEARCH SNIPPETS ---\n[paper]: hit on first try"])
    out = c.research("topology of narrative causal inference")
    assert "hit on first try" in out
    assert len(c.artificer.calls) == 1
