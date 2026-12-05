"""Offline tests: face helpers resize any frame size and scale boxes back."""
import numpy as np

from astra_faces import FACE_MAX_EDGE, fit_for_faces, scale_boxes


def test_small_frame_unchanged():
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    out, scale = fit_for_faces(frame)
    assert scale == 1.0
    assert out is frame or out.shape == (480, 640, 3)


def test_large_frame_is_downscaled():
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    out, scale = fit_for_faces(frame)
    assert max(out.shape[0], out.shape[1]) <= FACE_MAX_EDGE
    # boxes on the small frame map back near the original
    boxes = [(10, 100, 80, 20)]
    back = scale_boxes(boxes, scale)
    assert back[0][1] > boxes[0][1]  # right edge grows
    # roughly 1920/720 = 2.666
    assert 2.0 < scale < 3.5


def test_scale_boxes_identity():
    boxes = [(1, 2, 3, 4)]
    assert scale_boxes(boxes, 1.0) == boxes
    assert scale_boxes([], 2.0) == []
