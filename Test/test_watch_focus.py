import numpy as np
from watch_focus import MotionDetail


def test_motion_detail_tracks_small_player_without_fixed_screen_coordinates():
    for y,x in [(200,300),(30,40)]:
        detector = MotionDetail()
        still=np.zeros((360,640,3),dtype=np.uint8)
        moved=still.copy(); moved[y:y+70,x:x+120]=255
        detector.update(still); detector.update(moved)
        left,top,right,bottom=detector.box(moved)
        assert left <= x and right >= x+120
        assert top <= y and bottom >= y+70
        assert (right-left)*(bottom-top) < 640*360*.65


def test_static_window_has_no_invented_focus():
    detector=MotionDetail(); frame=np.zeros((360,640,3),dtype=np.uint8)
    for _ in range(5): detector.update(frame)
    assert detector.box(frame) is None


def test_whole_window_changes_keep_full_frame():
    detector=MotionDetail()
    detector.update(np.zeros((360,640,3),dtype=np.uint8))
    frame=np.full((360,640,3),255,dtype=np.uint8); detector.update(frame)
    assert detector.box(frame) is None
def test_padding_does_not_turn_detail_into_an_extra_full_frame():
    import numpy as np
    from watch_focus import MotionDetail
    focus = MotionDetail()
    focus.activity = np.zeros((100, 100), dtype=np.float32)
    focus.activity[20:90, 20:90] = 1.0
    assert focus.box(np.zeros((500, 500, 3), dtype=np.uint8)) is None
