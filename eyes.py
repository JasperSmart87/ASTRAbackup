import time
import threading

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
        cap = cv2.VideoCapture(self.camera_index)
        if not cap.isOpened():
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
        ret, frame = cap.read()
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
        self._close()
        cap = cv2.VideoCapture(self.camera_index)
        if not cap.isOpened():
            print("[EYES ERROR]: Cannot access webcam for video.")
            return False
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        fps = 20.0
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        out = cv2.VideoWriter(output_path, fourcc, fps, (width, height))
        start_time = time.time()
        while int(time.time() - start_time) < duration:
            ret, frame = cap.read()
            if ret:
                out.write(frame)
            else:
                break
        cap.release()
        out.release()
        print("[EYES]: Video capture complete.")
        return True
