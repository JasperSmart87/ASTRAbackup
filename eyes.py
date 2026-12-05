import time
import threading
import math

try:
    import cv2
    HAS_CV2 = True
except ImportError:
    HAS_CV2 = False
    cv2 = None

try:
    import numpy as np
    HAS_NP = True
except ImportError:
    HAS_NP = False
    np = None


import os
import sys
import threading


CAM_READ_TIMEOUT_S = 2.0


def cam_request_from_env(getenv=None):
    """ASTRA_CAM_WIDTH/HEIGHT/FPS, default 1280x720@30. Invalid or non-positive -> default."""
    getter = os.environ.get if getenv is None else getenv

    def _pos_int(name, default):
        raw = getter(name, str(default))
        if raw is None or str(raw).strip() == "":
            return default
        try:
            value = int(float(str(raw).strip()))
        except (TypeError, ValueError):
            return default
        return value if value > 0 else default

    return (
        _pos_int("ASTRA_CAM_WIDTH", 1280),
        _pos_int("ASTRA_CAM_HEIGHT", 720),
        _pos_int("ASTRA_CAM_FPS", 30),
    )


def windows_backend_candidates(cv2_mod=None, platform=None):
    """On Windows: DSHOW first, then MSMF, then the plain open. Elsewhere: plain only.

    MSMF often reports opened and even returns one frame, then blocks or fails
    after a resolution change. DSHOW is tried first so the presence loop is
    not left sitting on a wedged capture.
    """
    module = cv2 if cv2_mod is None else cv2_mod
    plat = sys.platform if platform is None else platform
    names = []
    if str(plat).startswith("win") and module is not None:
        for name in ("CAP_DSHOW", "CAP_MSMF"):
            if hasattr(module, name):
                names.append((name, getattr(module, name)))
    names.append(("default", None))
    return names


def apply_cam_request(cap, width, height, fps, cv2_mod=None):
    """Ask the device for size/fps. Never raise if it refuses."""
    module = cv2 if cv2_mod is None else cv2_mod
    if cap is None or module is None:
        return
    try:
        if hasattr(module, "CAP_PROP_FRAME_WIDTH"):
            cap.set(module.CAP_PROP_FRAME_WIDTH, float(width))
        if hasattr(module, "CAP_PROP_FRAME_HEIGHT"):
            cap.set(module.CAP_PROP_FRAME_HEIGHT, float(height))
        if hasattr(module, "CAP_PROP_FPS"):
            cap.set(module.CAP_PROP_FPS, float(fps))
    except Exception:
        pass


def _fmt_cam_prop(value):
    if value is None:
        return "?"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "?"
    if number <= 0:
        return "?"
    if abs(number - round(number)) < 1e-6:
        return str(int(round(number)))
    return f"{number:g}"


def read_cam_props(cap, cv2_mod=None):
    module = cv2 if cv2_mod is None else cv2_mod
    width = height = fps = None
    if cap is None or module is None:
        return "?", "?", "?"
    try:
        width = cap.get(module.CAP_PROP_FRAME_WIDTH)
        height = cap.get(module.CAP_PROP_FRAME_HEIGHT)
        fps = cap.get(module.CAP_PROP_FPS)
    except Exception:
        pass
    return _fmt_cam_prop(width), _fmt_cam_prop(height), _fmt_cam_prop(fps)


def frame_size(frame):
    """Width, height from a real captured frame, or None."""
    if frame is None:
        return None
    try:
        shape = frame.shape
        if len(shape) < 2:
            return None
        height, width = int(shape[0]), int(shape[1])
        if width <= 0 or height <= 0:
            return None
        return width, height
    except Exception:
        return None


def read_frame_timed(cap, timeout_s=CAM_READ_TIMEOUT_S):
    """Read one frame, or (False, None) if read raises or exceeds timeout_s.

    OpenCV's cap.read() has no useful timeout on MSMF; a hung backend must not
    hold the presence loop. A timed-out cap is unsafe to reuse (the read may
    still be running); the caller should release it.
    """
    if cap is None:
        return False, None
    try:
        timeout = float(timeout_s)
    except (TypeError, ValueError):
        timeout = CAM_READ_TIMEOUT_S
    if timeout <= 0:
        timeout = CAM_READ_TIMEOUT_S
    box = []

    def _read():
        try:
            box.append(cap.read())
        except Exception:
            box.append((False, None))

    worker = threading.Thread(target=_read, daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        return False, None
    if not box:
        return False, None
    result = box[0]
    if not result or len(result) < 2:
        return False, None
    ok, frame = result[0], result[1]
    if not ok or frame is None or frame_size(frame) is None:
        return False, None
    return True, frame


def capture_has_frame(cap, timeout_s=CAM_READ_TIMEOUT_S):
    if cap is None:
        return False
    try:
        if not cap.isOpened():
            return False
        ok, _frame = read_frame_timed(cap, timeout_s=timeout_s)
        return bool(ok)
    except Exception:
        return False


def _release_quiet(cap):
    if cap is None:
        return
    try:
        cap.release()
    except Exception:
        pass


def _cam_log(message):
    print(message)
    try:
        from log import get_logger
        get_logger("CAM").info(message)
    except Exception:
        pass


def _log_opened(cap, frame, backend_name, log):
    size = frame_size(frame)
    _pw, _ph, fps = read_cam_props(cap)
    if size is not None:
        width, height = size
    else:
        width, height = _pw, _ph
    try:
        log(f"[CAM] opened {width}x{height}@{fps} backend={backend_name}")
    except Exception:
        pass


def _open_one(capture, index, backend):
    cap = None
    try:
        cap = capture(index, backend) if backend is not None else capture(index)
    except TypeError:
        _release_quiet(cap)
        if backend is not None:
            return None
        try:
            cap = capture(index)
        except Exception:
            return None
    except Exception:
        _release_quiet(cap)
        return None
    if cap is None or not getattr(cap, "isOpened", lambda: False)():
        _release_quiet(cap)
        return None
    return cap


def open_camera(index, video_capture=None, cv2_mod=None, getenv=None, log=_cam_log, platform=None, timeout_s=CAM_READ_TIMEOUT_S):
    """Open a camera index. On Windows try DSHOW, then MSMF, then the plain open.

    Requests ASTRA_CAM_WIDTH/HEIGHT/FPS (default 1280x720@30). A backend is
    accepted only if a real frame arrives within timeout_s, both at the
    backend's native size and again after the size request. If the requested
    size cannot produce a frame, the same backend is retried at its default
    resolution, then the next backend. Logs the actual captured frame size.
    """
    module = cv2 if cv2_mod is None else cv2_mod
    capture = video_capture
    if capture is None:
        if module is None:
            return None
        capture = module.VideoCapture
    width, height, fps = cam_request_from_env(getenv)
    for name, backend in windows_backend_candidates(module, platform=platform):
        cap = _open_one(capture, index, backend)
        if cap is None:
            continue
        ok, frame = read_frame_timed(cap, timeout_s=timeout_s)
        if not ok:
            _release_quiet(cap)
            continue
        apply_cam_request(cap, width, height, fps, module)
        ok, frame = read_frame_timed(cap, timeout_s=timeout_s)
        if ok:
            _log_opened(cap, frame, name, log)
            return cap
        # Requested resolution did not yield a timely frame. Reopen this
        # backend at its default size rather than keep a half-reconfigured cap.
        _release_quiet(cap)
        cap = _open_one(capture, index, backend)
        if cap is None:
            continue
        ok, frame = read_frame_timed(cap, timeout_s=timeout_s)
        if ok:
            _log_opened(cap, frame, name, log)
            return cap
        _release_quiet(cap)
    return None


def encode_cheap_jpeg(frame, max_edge: int = 512, quality: int = 68) -> str:
    """Long-edge cap + JPEG quality. Full HD webcam frames are VL waste."""
    import base64
    h, w = frame.shape[:2]
    m = max(h, w)
    if m > max_edge:
        s = max_edge / float(m)
        frame = cv2.resize(
            frame,
            (max(1, int(w * s)), max(1, int(h * s))),
            interpolation=cv2.INTER_AREA,
        )
    ok, buf = cv2.imencode(
        ".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
    if not ok:
        _, buf = cv2.imencode(".jpg", frame)
    return base64.b64encode(buf).decode("utf-8")


def still_mean(prev, cur) -> float:
    """Mean absolute pixel gap between two small gray frames. 0 = identical."""
    if not HAS_NP:
        return 255.0
    a = np.asarray(prev, dtype=np.int16)
    b = np.asarray(cur, dtype=np.int16)
    if a.shape != b.shape or a.size == 0:
        return 255.0
    return float(np.mean(np.abs(a - b)))


class AstraEyes:
    def __init__(self, camera_index=0):
        self.camera_index = camera_index
        self._cap = None
        self._last_small = None
        self.last_diff = None
        self.last_changed = True
        self._capture_lock = threading.RLock()

    def _open(self):
        if not HAS_CV2:
            return None
        if self._cap is not None and self._cap.isOpened():
            return self._cap
        cap = open_camera(self.camera_index)
        if cap is None:
            print("[EYES ERROR]: Cannot access webcam.")
            return None
        self._cap = cap
        # First open only: let AE settle. Later snaps reuse the live stream.
        time.sleep(0.15)
        return self._cap

    def _close(self):
        cap = self._cap
        self._cap = None
        if cap is None:
            return
        try:
            cap.release()
        except Exception:
            pass

    def _small_gray(self, frame):
        g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        return cv2.resize(g, (64, 64), interpolation=cv2.INTER_AREA)

    def snap_view(self, still_mean_bar: float = 5.0, encode: bool = True, include_frame: bool = False) -> dict:
        # The camera switch is enforced here, at acquisition: with it off the
        # device is released and no frame is read. Not a flag downstream.
        try:
            import commissioning
            if not commissioning.allowed('sensing_camera'):
                with self._capture_lock:
                    self._close()
                return {"ok": False, "changed": False, "diff": None, "b64": None, "sensing": "camera_off"}
        except ImportError:
            pass
        with self._capture_lock:
            return self._snap_view(still_mean_bar, encode, include_frame)

    def _snap_view(self, still_mean_bar: float = 5.0, encode: bool = True, include_frame: bool = False) -> dict:
        """One camera frame. JPEG only if it differs from the last frame.

        Returns ok / changed / diff / b64. Unchanged views skip encode and
        skip the vision model. First frame is always changed.
        encode=False is the sleep-light poll: grab + 64x64 gray, no JPEG.
        """
        cap = self._open()
        if cap is None:
            return {"ok": False, "changed": False, "diff": None, "b64": None}
        ret, frame = read_frame_timed(cap)
        if not ret or frame is None:
            print("[EYES ERROR]: Failed to capture frame.")
            self._close()
            return {"ok": False, "changed": False, "diff": None, "b64": None}
        small = self._small_gray(frame)
        if self._last_small is None:
            changed, diff = True, None
        else:
            diff = still_mean(self._last_small, small)
            changed = diff > float(still_mean_bar)
        self.last_diff = diff
        self.last_changed = changed
        self._last_small = small
        if not encode:
            result = {"ok": True, "changed": changed, "diff": diff, "b64": None}
            if include_frame: result['frame'] = frame
            return result
        if not changed:
            print(f"[EYES]: still frame (diff={diff:.1f}) -- no encode")
            return {"ok": True, "changed": False, "diff": diff, "b64": None}
        b64 = encode_cheap_jpeg(frame)
        print("[EYES]: Snapshot captured and encoded.")
        return {"ok": True, "changed": True, "diff": diff, "b64": b64}

    def snap_photo(self):
        print("[EYES]: Initializing optic sensor...")
        view = self.snap_view(still_mean_bar=-1.0)
        return view.get("b64")

    def record_video(self, output_path, duration=5):
        """Records a physical video clip to the specified path."""
        print(f"[EYES]: Initializing temporal optic capture for {duration} seconds...")
        if not HAS_CV2:
            return False
        try:
            duration = float(duration)
            if not math.isfinite(duration) or duration <= 0:
                return False
        except (TypeError, ValueError):
            return False
        def permitted():
            try:
                import commissioning
                return (commissioning.allowed('sensing_camera')
                        and commissioning.allowed('retained_recording'))
            except ImportError:
                return True
            except Exception:
                return False

        # The same physical device must not be opened concurrently by still
        # capture and recording. Revocation is checked before each acquisition
        # and again before retention, so an in-flight frame cannot be saved.
        with self._capture_lock:
            self._close()
            if not permitted():
                return False
            cap = out = None
            saved = 0
            try:
                cap = open_camera(self.camera_index)
                if cap is None or not cap.isOpened():
                    print("[EYES ERROR]: Cannot access webcam for video.")
                    return False
                if not permitted():
                    return False
                fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                fps = 20.0
                width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
                height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
                out = cv2.VideoWriter(output_path, fourcc, fps, (width, height))
                if not out.isOpened():
                    return False
                start_time = time.monotonic()
                while time.monotonic() - start_time < duration:
                    if not permitted():
                        return False
                    ret, frame = cap.read()
                    if not ret:
                        break
                    if not permitted():
                        return False
                    out.write(frame)
                    saved += 1
                print("[EYES]: Video capture complete.")
                return saved > 0
            except Exception as error:
                print(f"[EYES ERROR]: Video capture failed: {type(error).__name__}")
                return False
            finally:
                # A disconnected camera may itself raise on release. Each
                # resource still gets its independent cleanup attempt.
                for resource in (cap, out):
                    if resource is not None:
                        try:
                            resource.release()
                        except Exception:
                            pass
