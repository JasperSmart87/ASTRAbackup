import os, sys, importlib
sys.path.insert(0, os.path.dirname(__file__))
import body_receipt_wait as b

class CP:
    def __init__(s, w=False, a=False): s.w, s.a = w, a
    def waiting(s): return s.w
    def human_active(s): return s.a

def test_default_on(): os.environ.pop('ASTRA_BODY_RECEIPT_FAST', None); assert b.on()
def test_person_waiting_stops_at_once(): assert b.should_stop(0.0, CP(w=True)) == 'person-waiting'
def test_person_turn_waits_cap():
    assert b.should_stop(1.0, CP(a=True)) is None
    assert b.should_stop(5.0, CP(a=True)) == 'person-turn'
def test_nobody_keeps_full_wait(): assert b.should_stop(29.0, CP()) is None
def test_switch_off(monkeypatch):
    monkeypatch.setenv('ASTRA_BODY_RECEIPT_FAST', '0'); assert b.should_stop(99, CP(w=True)) is None
def test_cap_env(monkeypatch):
    monkeypatch.setenv('ASTRA_BODY_RECEIPT_FAST_S', '2'); assert b.should_stop(2.0, CP(a=True)) == 'person-turn'
    monkeypatch.setenv('ASTRA_BODY_RECEIPT_FAST_S', 'x'); assert b.fast_s() == 5.0
def test_broken_checker_never_raises():
    class Bad:
        def waiting(s): raise RuntimeError
    assert b.should_stop(10, Bad()) is None
def test_note_honest():
    t = b.note('pad', 'pad', 5.2, 'person-waiting')
    assert 'had not confirmed' in t and 'not dropped' in t and 'Do not send it again' in t
def test_loop_ends_fast_and_releases(monkeypatch):
    # simulate world_state's wait loop: a 30 s deadline, a person arrives after 1 s
    import time
    t0 = time.monotonic(); person_at = 1.0; ended = None
    class C:
        def waiting(s): return time.monotonic() - t0 >= person_at
        def human_active(s): return False
    while time.monotonic() - t0 < 30:
        why = b.should_stop(time.monotonic() - t0, C())
        if why: ended = why; break
        time.sleep(0.05)
    assert ended == 'person-waiting' and time.monotonic() - t0 < 2
