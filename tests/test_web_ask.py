"""ASTRA_WEB_ASK_WHOLE (Wren for Jasper, 1 Dec 2026): a message is answered as a message unless it asks her to look
something up. Switch "0" = web_request() is wants_web_search() again."""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import memory_agent as ma  # noqa: E402
import web_ask  # noqa: E402

# The sentence that tripped it at 18:14 (Wren's step-loop message), inside a long message like the real one.
STEP_MSG = ("Wren here (testing for Jasper): asking before I build something bigger. Jasper says the way you research "
            "your ideas is not working. My plan is a step loop: write a step, take it, see the real result, write the "
            "next step from it, until you can answer. Each step is one line: SEARCH, READ, COMPUTE or ANSWER, plus why, "
            "based on the last result. My code runs only that one step and shows you exactly what came back. "
            "Is that what you want?")

ASKS = [
    "Can you look up the weather in Worcester tomorrow?",
    "Please search for papers on sleep and memory consolidation.",
    "Search the web for curiosity-driven exploration.",
    "Could you google the opening hours of the library?",
    "Wren here (testing for Jasper): one thing, please search for the latest news about llama.cpp releases.",
    "Can you search, please, for the Hope paper from Google?",
]

NOT_ASKS = [
    STEP_MSG,
    "Wren here (testing for Jasper): no tools or searching needed. Each step is one line: SEARCH, READ or ANSWER.",
    "Don't search anything, just tell me: can you look up how you feel about it in your own words?",
    "The loop is: search/read/compute, then answer.",
]


def _anchored(monkeypatch, on="1"):
    monkeypatch.setenv("ASTRA_WEB_ASK_ANCHORED", on)
    monkeypatch.setenv("ASTRA_WEB_ASK_WHOLE", "1")


def test_1814_message_tripped_the_web_test(monkeypatch):
    _anchored(monkeypatch)
    assert ma.wants_web_search(STEP_MSG)          # the bug: one capital SEARCH after a colon
    assert not ma.web_request(STEP_MSG)           # the fix: answered as a message


def test_real_asks_still_count(monkeypatch):
    for anch in ("1", "0"):
        _anchored(monkeypatch, anch)
        for t in ASKS:
            if ma.wants_web_search(t):
                assert ma.web_request(t), (anch, t)
    _anchored(monkeypatch, "1")
    assert sum(ma.web_request(t) for t in ASKS) >= 5


def test_mentions_labels_lists_and_no_search_notes_do_not_count(monkeypatch):
    for anch in ("1", "0"):
        _anchored(monkeypatch, anch)
        for t in NOT_ASKS:
            assert not ma.web_request(t), (anch, t)


def test_switch_off_is_the_old_test(monkeypatch):
    _anchored(monkeypatch)
    monkeypatch.setenv("ASTRA_WEB_ASK_WHOLE", "0")
    for t in ASKS + NOT_ASKS:
        assert ma.web_request(t) == ma.wants_web_search(t)


def test_told_not_to_search():
    assert web_ask.told_not_to_search("no tools or searching needed, just your opinion")
    assert web_ask.told_not_to_search("please don't look it up")
    assert not web_ask.told_not_to_search("can you search for it?")


def test_reply_and_tool_loop_steer_only_on_a_real_ask():
    src = open(os.path.join(ROOT, "memory_agent.py"), encoding="utf-8").read()
    # the quote-only web reply, the canned "could not read a web source", the web-only tool list, the memory-tool
    # refusal and the key terms pushed into her query all need a real ask now
    assert "and web_request(user_text) and not web_pages(receipts)" in src
    assert "if not prepared_complete and web_request(user_text):\n        import web_answer" in src.replace("\r\n", "\n")
    assert "if web_request(user_text) and daily:" in src
    assert "not autonomous and web_request(user_text):" in src
    assert "if web_request(user_text) and action in ('search','read_memory'" in src
    assert "if web_request(user_text):   # ASTRA_WEB_ASK_WHOLE: only a real web ask takes the web reply path" in src
    # offering the web tools still uses the wide test: her choice to search stays hers
    assert "if wants_web_search(text):\n        names.update(TOOL_GROUPS['web'])" in src.replace("\r\n", "\n")
