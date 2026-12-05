"""Offline tests for camera open: DSHOW first, timed reads, actual frame size in the log."""
import time

import pytest

import eyes


class FakeCv2:
    CAP_MSMF = 1400
    CAP_DSHOW = 700
    CAP_PROP_FRAME_WIDTH = 3
    CAP_PROP_FRAME_HEIGHT = 4
    CAP_PROP_FPS = 5


class FakeFrame:
    def __init__(self, width, height):
        self.shape = (int(height), int(width), 3)
        self.size = int(width) * int(height) * 3


class FakeCap:
    def __init__(self, opened=True, frames=True, actual=(640, 480, 15),
                 refuse_set=False, get_error=False, hang_s=0, fail_after_set=False):
        self.opened = opened
        self.frames = frames
        self.actual = list(actual)
        self.refuse_set = refuse_set
        self.get_error = get_error
        self.hang_s = hang_s
        self.fail_after_set = fail_after_set
        self.sets = []
        self.reads = 0
        self.released = False
        self._set_done = False

    def isOpened(self):
        return bool(self.opened)

    def read(self):
        self.reads += 1
        if self.hang_s:
            time.sleep(self.hang_s)
        if self.fail_after_set and self._set_done:
            return False, None
        if not self.frames:
            return False, None
        return True, FakeFrame(self.actual[0], self.actual[1])

    def set(self, prop, value):
        self.sets.append((prop, value))
        if self.refuse_set:
            raise RuntimeError("device refused set")
        if prop == FakeCv2.CAP_PROP_FRAME_WIDTH:
            self.actual[0] = value
        elif prop == FakeCv2.CAP_PROP_FRAME_HEIGHT:
            self.actual[1] = value
        elif prop == FakeCv2.CAP_PROP_FPS:
            self.actual[2] = value
        self._set_done = True
        return True

    def get(self, prop):
        if self.get_error:
            raise RuntimeError("get failed")
        if prop == FakeCv2.CAP_PROP_FRAME_WIDTH:
            return self.actual[0]
        if prop == FakeCv2.CAP_PROP_FRAME_HEIGHT:
            return self.actual[1]
        if prop == FakeCv2.CAP_PROP_FPS:
            return self.actual[2]
        return 0

    def release(self):
        self.released = True
        self.opened = False


def _factory(mapping, recorder=None):
    def VideoCapture(index, backend=None):
        if recorder is not None:
            recorder.append((index, backend))
        key = "default" if backend is None else backend
        cap = mapping[key]
        return cap() if callable(cap) else cap
    return VideoCapture


def test_request_defaults():
    assert eyes.cam_request_from_env(lambda *_a, **_k: None) == (1280, 720, 30)


def test_windows_candidate_order_is_dshow_first():
    names = [n for n, _b in eyes.windows_backend_candidates(FakeCv2, platform="win32")]
    assert names == ["CAP_DSHOW", "CAP_MSMF", "default"]
    names = [n for n, _b in eyes.windows_backend_candidates(FakeCv2, platform="linux")]
    assert names == ["default"]


def test_prefers_dshow_when_it_returns_frames():
    logs = []
    dshow = FakeCap(actual=(640, 480, 15))
    msmf = FakeCap(actual=(640, 480, 15))
    tried = []
    cap = eyes.open_camera(
        0,
        video_capture=_factory({FakeCv2.CAP_DSHOW: dshow, FakeCv2.CAP_MSMF: msmf, "default": FakeCap()}, tried),
        cv2_mod=FakeCv2,
        platform="win32",
        log=logs.append,
        timeout_s=0.4,
    )
    assert cap is dshow
    assert tried == [(0, FakeCv2.CAP_DSHOW)]
    assert (FakeCv2.CAP_PROP_FRAME_WIDTH, 1280.0) in dshow.sets
    # log is the actual frame after the size request, not the pre-set props alone
    assert logs == ["[CAM] opened 1280x720@30 backend=CAP_DSHOW"]


def test_falls_back_to_msmf_when_dshow_read_fails():
    logs = []
    dshow = FakeCap(frames=False)
    msmf = FakeCap()
    tried = []
    cap = eyes.open_camera(
        0,
        video_capture=_factory({FakeCv2.CAP_DSHOW: dshow, FakeCv2.CAP_MSMF: msmf, "default": FakeCap()}, tried),
        cv2_mod=FakeCv2,
        platform="win32",
        log=logs.append,
        timeout_s=0.4,
    )
    assert cap is msmf
    assert dshow.released
    assert tried[0] == (0, FakeCv2.CAP_DSHOW)
    assert tried[1] == (0, FakeCv2.CAP_MSMF)
    assert logs == ["[CAM] opened 1280x720@30 backend=CAP_MSMF"]


def test_falls_back_when_dshow_read_times_out():
    logs = []
    dshow = FakeCap(hang_s=1.0)
    msmf = FakeCap()
    cap = eyes.open_camera(
        0,
        video_capture=_factory({FakeCv2.CAP_DSHOW: dshow, FakeCv2.CAP_MSMF: msmf, "default": FakeCap()}),
        cv2_mod=FakeCv2,
        platform="win32",
        log=logs.append,
        timeout_s=0.05,
    )
    assert cap is msmf
    assert dshow.released
    assert logs == ["[CAM] opened 1280x720@30 backend=CAP_MSMF"]


def test_requested_res_read_fail_retries_default_res():
    """A backend that can stream at its native size but not at 1280x720 is kept at default res."""
    logs = []
    # Two opens of DSHOW: first instance fails after set; second (reopen) has no set, keeps 640x480.
    made = []

    def dshow_factory():
        cap = FakeCap(actual=(640, 480, 15), fail_after_set=True)
        made.append(cap)
        return cap

    cap = eyes.open_camera(
        0,
        video_capture=_factory({FakeCv2.CAP_DSHOW: dshow_factory, FakeCv2.CAP_MSMF: FakeCap(), "default": FakeCap()}),
        cv2_mod=FakeCv2,
        platform="win32",
        log=logs.append,
        timeout_s=0.4,
    )
    assert len(made) == 2
    assert cap is made[1]
    assert made[0].released
    assert made[1].sets == []
    assert logs == ["[CAM] opened 640x480@15 backend=CAP_DSHOW"]


def test_falls_back_to_plain_open():
    logs = []
    dshow = FakeCap(opened=False)
    msmf = FakeCap(frames=False)
    plain = FakeCap()
    cap = eyes.open_camera(
        0,
        video_capture=_factory({FakeCv2.CAP_DSHOW: dshow, FakeCv2.CAP_MSMF: msmf, "default": plain}),
        cv2_mod=FakeCv2,
        platform="win32",
        log=logs.append,
        timeout_s=0.4,
    )
    assert cap is plain
    assert logs == ["[CAM] opened 1280x720@30 backend=default"]


def test_refused_set_keeps_actual_frame_size_in_log():
    logs = []
    cap = FakeCap(actual=(640, 480, 15), refuse_set=True)
    got = eyes.open_camera(
        0,
        video_capture=_factory({FakeCv2.CAP_DSHOW: cap, FakeCv2.CAP_MSMF: FakeCap(), "default": FakeCap()}),
        cv2_mod=FakeCv2,
        platform="win32",
        log=logs.append,
        timeout_s=0.4,
    )
    assert got is cap
    assert logs == ["[CAM] opened 640x480@15 backend=CAP_DSHOW"]


def test_all_fail_returns_none():
    logs = []
    got = eyes.open_camera(
        0,
        video_capture=_factory({
            FakeCv2.CAP_DSHOW: FakeCap(opened=False),
            FakeCv2.CAP_MSMF: FakeCap(frames=False),
            "default": FakeCap(opened=False),
        }),
        cv2_mod=FakeCv2,
        platform="win32",
        log=logs.append,
        timeout_s=0.4,
    )
    assert got is None
    assert logs == []
