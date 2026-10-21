"""ASTRA_FACE_OOM_BACKOFF (Wren, 21 Oct 2026): astra_faces.identify pauses on out-of-memory, resets on success."""
import types

import pytest

np = pytest.importorskip("numpy")
import astra_faces as af  # noqa: E402


class Rec:
    def __init__(self):
        self.lines = []
    def info(self, m): self.lines.append(("INFO", m))
    def warning(self, m): self.lines.append(("WARN", m))
    warn = warning


@pytest.fixture
def faces(monkeypatch):
    monkeypatch.delenv("ASTRA_FACE_OOM_BACKOFF", raising=False)
    state = {"mode": "oom", "calls": 0}
    def face_locations(rgb):
        state["calls"] += 1
        if state["mode"] == "oom":
            raise RuntimeError("bad allocation")
        if state["mode"] == "memerr":
            raise MemoryError()
        if state["mode"] == "other":
            raise ValueError("unsupported image type")
        return [(0, 3, 3, 0)] if state["mode"] == "face" else []
    stub = types.SimpleNamespace(face_locations=face_locations,
                                 face_encodings=lambda rgb, locs: ["enc"],
                                 face_landmarks=lambda rgb: [{}],
                                 compare_faces=lambda known, enc, tolerance=0.55: [])
    monkeypatch.setattr(af, "_fr", stub)
    monkeypatch.setattr(af, "_fr_failed", False)
    monkeypatch.setattr(af, "_loaded", True)
    monkeypatch.setattr(af, "_known_encodings", [])
    monkeypatch.setattr(af, "_known_names", [])
    monkeypatch.setattr(af, "_oom", {"until": 0.0, "delay": 0.0, "steps": 0})
    rec = Rec()
    monkeypatch.setattr(af, "log", rec)
    clock = [1000.0]
    monkeypatch.setattr(af._oom_time, "monotonic", lambda: clock[0])
    frame = np.zeros((4, 4, 3), dtype=np.uint8)
    return types.SimpleNamespace(state=state, rec=rec, clock=clock, frame=frame)


def test_off_tries_every_frame_and_warns_every_time(faces):
    for _ in range(3):
        assert af.identify(faces.frame) == []
    assert faces.state["calls"] == 3
    assert [l for l, _ in faces.rec.lines] == ["WARN"] * 3
    assert all("identify suppressed" in m for _, m in faces.rec.lines)


def test_on_backs_off_exponentially_one_line_per_step(faces, monkeypatch):
    monkeypatch.setenv("ASTRA_FACE_OOM_BACKOFF", "1")
    assert af.identify(faces.frame) == []                 # step 1: 5 s
    assert af._oom["delay"] == 5.0 and faces.state["calls"] == 1
    for _ in range(10):                                   # paused: no attempt, no log, same [] shape
        assert af.identify(faces.frame) == []
    assert faces.state["calls"] == 1 and len(faces.rec.lines) == 1
    delays = [5.0]
    for _ in range(8):
        faces.clock[0] += af._oom["delay"] + 0.1
        af.identify(faces.frame)
        delays.append(af._oom["delay"])
    assert delays == [5.0, 10.0, 20.0, 40.0, 80.0, 160.0, 300.0, 300.0, 300.0]
    assert len(faces.rec.lines) == 9 and all("paused" in m for _, m in faces.rec.lines)


def test_memoryerror_counts_and_success_resets(faces, monkeypatch):
    monkeypatch.setenv("ASTRA_FACE_OOM_BACKOFF", "1")
    faces.state["mode"] = "memerr"
    af.identify(faces.frame)
    assert af._oom["steps"] == 1
    faces.clock[0] += 6
    faces.state["mode"] = "face"
    assert af.identify(faces.frame) == [("someone unfamiliar", False)]
    assert af._oom == {"until": 0.0, "delay": 0.0, "steps": 0}
    assert faces.rec.lines[-1][0] == "INFO" and "back after 1" in faces.rec.lines[-1][1]
    faces.state["mode"] = "oom"
    af.identify(faces.frame)
    assert af._oom["delay"] == 5.0                        # starts again from the first step


def test_no_faces_is_a_success_too(faces, monkeypatch):
    monkeypatch.setenv("ASTRA_FACE_OOM_BACKOFF", "1")
    af.identify(faces.frame)
    faces.clock[0] += 6
    faces.state["mode"] = "none"
    assert af.identify(faces.frame) == []
    assert af._oom["steps"] == 0


def test_other_errors_keep_the_old_warning(faces, monkeypatch):
    monkeypatch.setenv("ASTRA_FACE_OOM_BACKOFF", "1")
    faces.state["mode"] = "other"
    assert af.identify(faces.frame) == []
    assert af.identify(faces.frame) == []
    assert faces.state["calls"] == 2 and af._oom["steps"] == 0
    assert all("identify suppressed" in m for _, m in faces.rec.lines)
