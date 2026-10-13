"""calllog.py: one JSONL file per call; rows; never raises."""
import json
import os
import threading
from dataclasses import dataclass

import pytest

from astra_voice import calllog as calllog_mod
from astra_voice.calllog import CallLog, LATE_S
from astra_voice.echo import EchoGuard

JASPIE = 111111111111111111          # a Discord snowflake: above 2**53 on purpose
MORGAN = 222222222222222222
BASE = 1791000000.0


class Clock:
    def __init__(self, t=BASE):
        self.t = t

    def __call__(self):
        return self.t


@dataclass
class Transcript:                      # the shape agreed with the STT builder
    user_id: int
    text: str
    start: float
    end: float
    avg_logprob: float = -0.3
    no_speech_prob: float = 0.02
    dropped_before: int = 0


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def log(tmp_path, clock):
    return CallLog(tmp_path / "calls", clock)


def raw_rows(path):
    with open(path, "rb") as fh:
        data = fh.read()
    assert b"\r" not in data, "rows must end in LF only"
    data.decode("ascii")
    return [json.loads(x) for x in data.split(b"\n") if x]


def opened(log, **kw):
    cid = log.open_call("Jaspie's server", "astra-voice-test", "Jaspie")
    assert cid
    log.participant(JASPIE, "Jaspie")
    log.participant(MORGAN, "Morgan")
    return cid


# ------------------------------------------------------------------ the call file
def test_open_call_makes_a_file_named_for_the_minute_and_writes_a_header(log, clock, tmp_path):
    cid = log.open_call("G", "C", "Jaspie")
    stamp = __import__("time").strftime("c-%Y-%m-%d-%H%M", __import__("time").localtime(BASE))
    assert cid == stamp and log.call_id == cid and log.is_open
    assert os.path.isfile(tmp_path / "calls" / (cid + ".jsonl"))
    head = raw_rows(log.path)[0]
    assert head["k"] == "call" and head["call"] == cid and head["guild"] == "G" and head["channel"] == "C"
    assert head["owner"] == "Jaspie" and head["t"] == BASE and head["v"] == 1


def test_two_calls_in_one_minute_get_distinct_files(log):
    a = log.open_call("G", "C", "o")
    log.close_call("x")
    b = log.open_call("G", "C", "o")
    assert a != b and b.endswith("-2")
    assert log.list_calls() == sorted([a, b])


def test_opening_over_an_open_call_closes_it_first(log):
    a = log.open_call("G", "C", "o")
    path_a = log.path
    log.open_call("G", "C", "o")
    ends = [r for r in raw_rows(path_a) if r["k"] == "end"]
    assert ends and ends[0]["why"] == "superseded"


def test_close_call_writes_an_end_row_once(log):
    opened(log)
    log.add({"user_id": JASPIE, "text": "hello there", "start": 1.0, "end": 2.0})
    path = log.path
    log.close_call("owner_stop")
    log.close_call("again")
    ends = [r for r in raw_rows(path) if r["k"] == "end"]
    assert len(ends) == 1 and ends[0]["why"] == "owner_stop" and ends[0]["utts"] == 1
    assert not log.is_open


# ------------------------------------------------------------------ utterance rows
def test_a_transcript_becomes_a_row_with_the_agreed_fields(log):
    opened(log)
    row = log.add(Transcript(JASPIE, "Astra, what did you make of the film?", 10.0, 13.5, -0.31, 0.02, 2))
    assert row["k"] == "utt" and row["seq"] == 1
    assert row["user_id"] == str(JASPIE) and isinstance(row["user_id"], str)
    assert row["name"] == "Jaspie" and row["text"].startswith("Astra, what")
    assert (row["t0"], row["t1"]) == (10.0, 13.5) and row["t"] == BASE
    assert row["said_to"] == {"who": "astra", "name": "Astra", "confidence": 0.9, "reason": "name_in_first_words"}
    assert row["overlapped"] is False and row["dropped_before"] == 2
    assert row["avg_logprob"] == -0.31 and row["no_speech_prob"] == 0.02
    on_disk = raw_rows(log.path)[-1]
    assert on_disk == row


def test_ids_are_strings_in_the_file_so_a_snowflake_is_not_rounded(log):
    opened(log)
    log.add({"user_id": JASPIE, "text": "hello", "start": 1, "end": 2})
    text = open(log.path, encoding="ascii").read()
    assert '"user_id":"111111111111111111"' in text


def test_a_dict_may_carry_its_own_name_overlap_and_said_to(log):
    opened(log)
    r = log.add({"user_id": 333, "name": "Will", "text": "thanks", "start": 1.0, "end": 2.0,
                 "overlapped": True, "said_to": {"who": MORGAN, "confidence": 0.7, "reason": "given"}})
    assert r["name"] == "Will" and r["overlapped"] is True
    assert r["said_to"] == {"who": str(MORGAN), "name": "Morgan", "confidence": 0.7, "reason": "given"}
    r2 = log.add({"user_id": 333, "text": "ok", "start": 3.0, "end": 3.5, "said_to": ("astra", 0.55, "tuple")})
    assert r2["said_to"]["who"] == "astra" and r2["said_to"]["name"] == "Astra" and r2["name"] == "Will"


def test_the_guess_is_made_here_when_none_is_given_and_knows_the_participants(log):
    opened(log)
    r = log.add({"user_id": JASPIE, "text": "Morgan, did you watch the film?", "start": 1.0, "end": 3.0})
    assert r["said_to"]["who"] == str(MORGAN) and r["said_to"]["name"] == "Morgan"
    assert r["said_to"]["reason"] == "participant_name_in_first_words"
    r = log.add({"user_id": JASPIE, "text": "did you hear what Astra said?", "start": 5.0, "end": 7.0})
    assert r["said_to"]["who"] is None and r["said_to"]["confidence"] < 0.5


def test_a_follow_up_after_her_line_is_guessed_from_the_log_itself(log):
    opened(log)
    log.her_line("I liked the ending best.", 20.0, 23.0, to=JASPIE)
    r = log.add({"user_id": JASPIE, "text": "what did you like about it?", "start": 24.0, "end": 26.0})
    assert r["said_to"]["who"] == "astra" and r["said_to"]["reason"] == "follow_up_after_her_line"
    # somebody else speaking in between ends the follow-up
    log.add({"user_id": MORGAN, "text": "I disagree completely", "start": 27.0, "end": 29.0})
    r = log.add({"user_id": JASPIE, "text": "what do you mean?", "start": 29.5, "end": 30.5})
    assert r["said_to"]["who"] is None


def test_a_custom_or_missing_guesser(tmp_path, clock):
    quiet = CallLog(tmp_path / "a", clock, guesser=None)
    quiet.open_call()
    r = quiet.add({"user_id": 1, "text": "Astra, hello", "start": 0, "end": 1})
    assert r["said_to"] == {"who": None, "name": None, "confidence": 0.0, "reason": "unclear"}

    def boom(*a, **k):
        raise RuntimeError("guess exploded")
    bad = CallLog(tmp_path / "b", clock, guesser=boom)
    bad.open_call()
    r = bad.add({"user_id": 1, "text": "Astra, hello", "start": 0, "end": 1})
    assert r["said_to"]["reason"] == "guess_failed" and r["text"] == "Astra, hello"     # the line is kept
    assert bad.errors == 1


def test_overlap_is_noticed_between_different_speakers_only(log):
    opened(log)
    a = log.add({"user_id": JASPIE, "text": "so as I was saying", "start": 10.0, "end": 14.0})
    b = log.add({"user_id": MORGAN, "text": "yes but", "start": 12.0, "end": 13.0})
    c = log.add({"user_id": JASPIE, "text": "and another thing", "start": 14.5, "end": 16.0})
    d = log.add({"user_id": JASPIE, "text": "in the same breath", "start": 15.0, "end": 17.0})
    assert (a["overlapped"], b["overlapped"], c["overlapped"], d["overlapped"]) == (False, True, False, False)
    assert log.stats()["utts"] == 4


def test_empty_and_userless_items_are_not_rows(log):
    opened(log)
    n = len(raw_rows(log.path))
    for item in (None, 5, object(), {}, {"text": "no user"}, {"user_id": 1}, {"user_id": 1, "text": "   "},
                 Transcript(1, "", 0, 1)):
        assert log.add(item) is None
    assert len(raw_rows(log.path)) == n and log.errors == 0          # junk is dropped quietly, not an error


def test_long_text_is_capped_and_odd_text_is_escaped(log):
    opened(log)
    r = log.add({"user_id": 1, "text": "x" * 10000, "start": 0, "end": 1})
    assert len(r["text"]) == calllog_mod.TEXT_MAX
    odd = "caf" + chr(0xe9) + " " + chr(0x1f600) + " \"quoted\" \\ back\nslash\x00nul"
    r = log.add({"user_id": 1, "text": odd, "start": 2, "end": 3})
    assert raw_rows(log.path)[-1]["text"] == odd.strip()           # round-trips through the ASCII file


def test_t0_t1_fall_back_to_each_other_and_nan_is_dropped(log):
    opened(log)
    r = log.add({"user_id": 1, "text": "hi", "start": 5.0})
    assert (r["t0"], r["t1"]) == (5.0, 5.0)
    r = log.add({"user_id": 1, "text": "hi", "start": float("nan"), "end": float("inf")})
    assert (r["t0"], r["t1"]) == (None, None)
    raw_rows(log.path)                                             # still valid JSON


# ------------------------------------------------------------------ her lines, events, people
def test_her_line_and_to_whom(log):
    opened(log)
    r = log.her_line("I liked the ending best.", 20.0, 23.0, to=MORGAN)
    assert r["k"] == "her" and r["text"] == "I liked the ending best." and (r["t0"], r["t1"]) == (20.0, 23.0)
    assert r["said_to"]["who"] == str(MORGAN) and r["said_to"]["name"] == "Morgan"
    r = log.her_line("Hello everyone.", 30.0, 31.0)
    assert r["said_to"]["who"] is None and r["said_to"]["reason"] == "room"
    assert log.her_line("   ") is None


def test_participants_join_and_leave_rows(log):
    cid = opened(log)
    log.participant(MORGAN, "Morgan")                              # unchanged: no second join row
    log.leave(MORGAN)
    kinds = [(r["k"], r.get("name")) for r in raw_rows(log.path)]
    assert kinds == [("call", None), ("join", "Jaspie"), ("join", "Morgan"), ("leave", "Morgan")]
    assert log.participants == {str(JASPIE): "Jaspie"}


def test_event_rows_carry_counters_and_cannot_overwrite_the_base_fields(log):
    opened(log)
    log.event("dave", ok=812, silence=140, fail=3, k="evil", call="evil", t=0)
    r = raw_rows(log.path)[-1]
    assert r["k"] == "ev" and r["what"] == "dave" and (r["ok"], r["silence"], r["fail"]) == (812, 140, 3)
    assert r["call"] != "evil" and r["t"] == BASE


def test_numpy_scalars_in_an_event_are_written(log):
    np = pytest.importorskip("numpy")
    opened(log)
    log.event("x", n=np.int64(5), f=np.float32(0.5))
    r = raw_rows(log.path)[-1]
    assert r["n"] == 5 and r["f"] == 0.5


# ------------------------------------------------------------------ no call open, and stragglers
def test_a_transcript_with_no_call_open_opens_an_auto_call(log):
    r = log.add({"user_id": 1, "text": "hello", "start": 0, "end": 1})
    assert r is not None and log.is_open
    assert raw_rows(log.path)[0].get("auto") is True


def test_a_straggler_after_stop_goes_into_the_call_it_belongs_to(log, clock):
    cid = opened(log)
    path = log.path
    log.close_call("owner_stop")
    clock.t += 3.0                                                 # STT finishes 3 s later
    r = log.add({"user_id": JASPIE, "text": "last words", "start": 50.0, "end": 51.0})
    assert r["late"] is True and r["call"] == cid
    assert log.list_calls() == [cid]                               # no stray auto call
    assert raw_rows(path)[-1]["text"] == "last words"
    clock.t += LATE_S + 1
    log.add({"user_id": JASPIE, "text": "much later", "start": 90.0, "end": 91.0})
    assert len(log.list_calls()) == 2 and log.call_id != cid and log.is_open


# ------------------------------------------------------------------ reading
def test_read_last_returns_the_last_n_utterances_and_her_lines_oldest_first(log):
    opened(log)
    for i in range(10):
        log.add({"user_id": JASPIE, "text": "line {}".format(i), "start": i * 3.0, "end": i * 3.0 + 1})
    log.her_line("her reply", 31.0, 32.0)
    last = log.read_last(4)
    assert [r.get("text") for r in last] == ["line 7", "line 8", "line 9", "her reply"]
    assert [r["k"] for r in log.read_last(100)].count("utt") == 10
    assert all(r["k"] in ("utt", "her") for r in log.read_last(100))
    assert any(r["k"] == "join" for r in log.read_last(100, kinds=None))
    assert log.read_last(0) == [] and log.read_last(-3) == []


def test_read_last_works_on_a_finished_call_and_by_id(log, clock):
    a = opened(log)
    log.add({"user_id": 1, "text": "first call", "start": 0, "end": 1})
    log.close_call("x")
    clock.t += 3600
    b = log.open_call("G", "C", "o")
    log.add({"user_id": 1, "text": "second call", "start": 0, "end": 1})
    log.close_call("x")
    assert log.read_last(1)[0]["text"] == "second call"            # the newest, by default
    assert log.read_last(1, call_id=a)[0]["text"] == "first call"
    other = CallLog(os.path.dirname(log.path), clock)               # a fresh object, nothing open
    assert other.read_last(1)[0]["text"] == "second call"
    assert other.list_calls() == [a, b]


def test_a_torn_last_line_after_a_crash_is_skipped_and_the_next_row_is_not_glued_to_it(log, clock):
    cid = opened(log)
    log.add({"user_id": 1, "text": "good line", "start": 0, "end": 1})
    log.close_call("x")
    with open(log.path, "ab") as fh:
        fh.write(b'{"k":"utt","text":"torn in ha')
    assert [r["text"] for r in log.read_last(5)] == ["good line"]
    # a new process (a new object) adds to the same file: the torn bytes get a newline first
    again = CallLog(os.path.dirname(log.path), clock)
    again.set_gist("after the tear", cid)
    assert again.gist(cid) == "after the tear"
    assert [r["text"] for r in again.read_last(5)] == ["good line"]


def test_a_write_cut_off_half_way_does_not_poison_the_next_row(log, monkeypatch):
    opened(log)
    log.add({"user_id": 1, "text": "before", "start": 0, "end": 1})
    real = CallLog._append

    def cut_off(path, row, lead=b""):
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | getattr(os, "O_BINARY", 0))
        os.write(fd, b'{"k":"utt","text":"half a li')                  # the disk filled here
        os.close(fd)
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(CallLog, "_append", staticmethod(cut_off))
    assert log.add({"user_id": 1, "text": "cut off", "start": 2, "end": 3}) is None
    monkeypatch.setattr(CallLog, "_append", staticmethod(real))
    assert log.add({"user_id": 1, "text": "after", "start": 4, "end": 5})["text"] == "after"
    assert [r["text"] for r in log.read_last(10)] == ["before", "after"]


def test_tail_read_of_a_big_file_drops_the_partial_first_line(log, monkeypatch):
    opened(log)
    for i in range(200):
        log.add({"user_id": 1, "text": "row number {:04d} ".format(i) + "pad " * 10, "start": i, "end": i + 0.5})
    monkeypatch.setattr(calllog_mod, "_TAIL_BYTES", 3000)
    last = log.read_last(5)
    assert [r["text"][:15] for r in last] == ["row number {:04d}".format(i) for i in range(195, 200)]
    assert log.read_last(10000)[0]["seq"] > 100                     # the tail window, not the whole call
    assert len(log.read_call()) > 200 - 1                           # read_call reads everything


def test_stats(log):
    opened(log)
    log.add({"user_id": JASPIE, "text": "one two three", "start": 0, "end": 1})
    log.add({"user_id": MORGAN, "text": "four five", "start": 2, "end": 3})
    log.her_line("six", 4, 5)
    log.set_gist("They counted.")
    s = log.stats()
    assert s["utts"] == 2 and s["her_lines"] == 1 and s["gist"] == "They counted." and s["ended"] is False
    assert s["per_user"][str(JASPIE)] == {"name": "Jaspie", "utts": 1, "words": 3}
    assert s["per_user"][str(MORGAN)]["words"] == 2


# ------------------------------------------------------------------ the gist (Stage 2's door)
def test_a_gist_can_be_registered_after_the_call_ends(log, clock):
    cid = opened(log)
    log.add({"user_id": 1, "text": "hello", "start": 0, "end": 1})
    log.close_call("x")
    assert log.gist(cid) is None
    row = log.set_gist("Jaspie and Morgan talked about the film.", cid, source="stage2")
    assert row["k"] == "gist" and row["source"] == "stage2"
    log.set_gist("A better summary.", cid)
    assert log.gist(cid) == "A better summary."
    assert log.stats(cid)["gist"] == "A better summary."
    assert log.gist() == "A better summary."                       # newest call by default
    assert log.read_last(10, cid, kinds=("gist",))[-1]["text"] == "A better summary."


def test_close_call_can_take_the_gist(log):
    opened(log)
    log.close_call("done", gist="Short call.")
    assert log.gist() == "Short call."


def test_gist_ids_are_validated_so_no_path_can_be_escaped(log, tmp_path):
    opened(log)
    # a real file one level above the calls folder: a path that escaped would find it
    outside = tmp_path / "x.jsonl"
    outside.write_text('{"k":"gist","text":"secret","call":"x"}\n')
    (tmp_path / "c-escape.jsonl").write_text('{"k":"gist","text":"secret","call":"c-escape"}\n')
    before = outside.read_text()
    for bad in ("../x", "..\\x", "c-", "/etc/passwd", "c-../../x", "x" * 80, "c-nonexistent-0001", "../c-escape",
                "c-2026/../../c-escape"):
        assert log.set_gist("g", bad) is None
        assert log.read_call(bad) == [] and log.gist(bad) is None and log.read_last(5, bad) == []
    assert outside.read_text() == before
    assert (tmp_path / "c-escape.jsonl").read_text().count("\n") == 1


# ------------------------------------------------------------------ echo
def test_her_voice_coming_back_is_filed_as_echo_not_as_a_person(tmp_path, clock):
    guard = EchoGuard(clock=lambda: 0.0)
    log = CallLog(tmp_path / "e", clock, echo_guard=guard)
    opened(log)
    log.her_line("I liked the ending best, it felt earned.", 100.0, 104.0)
    r = log.add({"user_id": MORGAN, "text": "i liked the ending best it felt earned", "start": 100.5, "end": 103.5})
    assert r["k"] == "echo" and r["zone"] == "live" and r["score"] >= 0.65 and "said_to" not in r
    r = log.add({"user_id": MORGAN, "text": "sorry, what was that?", "start": 104.2, "end": 105.0})
    assert r["k"] == "utt"
    s = log.stats()
    assert s["echoes"] == 1 and s["utts"] == 1 and s["her_lines"] == 1
    # an echo row is not part of the conversation the addressee guess looks at
    assert all(x["who"] != str(MORGAN) or x["t0"] != 100.5 for x in log._recent)


def test_a_broken_echo_guard_never_loses_a_transcript(tmp_path, clock):
    class Bad:
        def explain(self, *a, **k):
            raise RuntimeError("nope")

        def she_spoke(self, *a, **k):
            raise RuntimeError("nope")
    log = CallLog(tmp_path / "b", clock, echo_guard=Bad())
    log.open_call()
    assert log.her_line("hello", 1, 2) is not None
    r = log.add({"user_id": 1, "text": "hello there", "start": 1.5, "end": 2.5})
    assert r["k"] == "utt" and log.errors == 2


# ------------------------------------------------------------------ never raises
def test_a_directory_that_cannot_be_made_never_raises(tmp_path, clock):
    blocker = tmp_path / "blocker"
    blocker.write_text("i am a file")
    seen = []
    log = CallLog(blocker / "calls", clock, on_error=seen.append)
    assert log.open_call("G", "C", "o") is None
    assert log.add({"user_id": 1, "text": "hello", "start": 0, "end": 1}) is None
    assert log.her_line("hello", 0, 1) is None
    log.participant(1, "x"); log.event("x"); log.close_call(); log.set_gist("g")
    assert log.read_last(5) == [] and log.read_call() == [] and log.stats()["utts"] == 0
    assert log.list_calls() == [] and log.gist() is None
    assert log.errors >= 1 and log.last_error and seen
    assert "hello" not in log.last_error                           # the text of a transcript is never in an error


def test_a_failed_write_is_counted_and_reported_and_the_next_one_works(log, monkeypatch):
    opened(log)
    real = CallLog._append
    state = {"fail": True}

    def flaky(path, row, lead=b""):
        if state["fail"]:
            raise OSError(28, "No space left on device")
        return real(path, row, lead)
    seen = []
    log._on_error = seen.append
    monkeypatch.setattr(CallLog, "_append", staticmethod(flaky))
    assert log.add({"user_id": 1, "text": "lost to a full disk", "start": 0, "end": 1}) is None
    assert log.errors == 1 and "OSError" in log.last_error and seen == [log.last_error]
    state["fail"] = False
    assert log.add({"user_id": 1, "text": "kept", "start": 2, "end": 3})["text"] == "kept"


def test_a_clock_that_raises_does_not_raise_into_the_caller(tmp_path):
    def bad():
        raise RuntimeError("clock")
    log = CallLog(tmp_path / "c", bad)
    assert log.open_call() is None
    assert log.add({"user_id": 1, "text": "x", "start": 0, "end": 1}) is None
    assert log.errors >= 1


def test_a_failing_error_callback_is_swallowed(tmp_path, clock):
    def cb(msg):
        raise RuntimeError("callback")
    blocker = tmp_path / "f"
    blocker.write_text("x")
    log = CallLog(blocker / "d", clock, on_error=cb)
    log.open_call()
    assert log.errors == 1


def test_weird_inputs_to_every_method(log):
    opened(log)
    for junk in (None, 5, object(), [], {"user_id": object(), "text": object()}):
        log.add(junk)
        log.her_line(junk, junk, junk, to=junk)
        log.participant(junk, junk)
        log.event(junk)
        log.set_gist(junk, junk)
        log.read_last(junk)
        log.read_call(junk)
        log.stats(junk)
        log.gist(junk)
    assert log.is_open


# ------------------------------------------------------------------ threads
def test_many_threads_writing_make_whole_rows_with_distinct_sequence_numbers(log):
    opened(log)

    def work(uid):
        for i in range(60):
            log.add({"user_id": uid, "text": "thread {} says {}".format(uid, i), "start": i * 0.1, "end": i * 0.1 + 0.05})

    threads = [threading.Thread(target=work, args=(u,)) for u in range(1, 9)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not any(t.is_alive() for t in threads)
    rows = [r for r in raw_rows(log.path) if r["k"] == "utt"]
    assert len(rows) == 480
    assert sorted(r["seq"] for r in rows) == list(range(1, 481))
    assert log.errors == 0


def test_module_source_is_ascii_and_lf():
    with open(calllog_mod.__file__, "rb") as fh:
        data = fh.read()
    data.decode("ascii")
    assert b"\r" not in data
