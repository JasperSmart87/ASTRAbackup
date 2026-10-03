import threading
import time
import gpu_slot
from vision_runtime import YieldToText


def test_background_caption_yields_to_waiting_text_without_publishing_partial_text():
    acquired = threading.Event()
    failure = []
    def text_request():
        try:
            with gpu_slot.hold('architect', timeout_s=2) as got:
                assert got
                acquired.set()
        except Exception as error:
            failure.append(error)
    with gpu_slot.hold('vision') as got:
        assert got
        stop = YieldToText()
        assert not stop()
        thread = threading.Thread(target=text_request)
        thread.start()
        deadline = time.monotonic()+1
        while not gpu_slot.waiting('architect') and time.monotonic()<deadline:
            acquired.wait(.005)
        assert gpu_slot.waiting('architect')
        assert stop()
        assert not acquired.is_set()
        assert stop.result('A man holds a') == 'VISION UNAVAILABLE: yielded to text generation.'
    thread.join(3)
    assert not thread.is_alive()
    assert acquired.is_set() and not failure
    assert not gpu_slot.waiting('architect')
    assert stop()  # interruption remains latched after the request acquires the GPU


def test_uninterrupted_caption_is_unchanged():
    stop = YieldToText()
    assert not stop()
    assert stop.result('A person holds a box.') == 'A person holds a box.'
