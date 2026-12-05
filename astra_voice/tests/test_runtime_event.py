"""Receive readiness must empty correctly and wake a stopped router."""
import threading

from astra_voice.recv.utils import MultiDataEvent


def test_repeated_ready_decoder_is_registered_once():
    event = MultiDataEvent()
    decoder = object()
    for _ in range(1000):
        event.register(decoder)
    assert event.items == [decoder]
    event.unregister(decoder)
    assert not event.is_ready()
    assert not event.items


def test_stop_notification_wakes_waiter_without_ready_packets():
    event = MultiDataEvent()
    finished = threading.Event()
    worker = threading.Thread(target=lambda: (event.wait(), finished.set()), daemon=True)
    worker.start()
    event.notify()
    assert finished.wait(1)
    worker.join(1)
    assert not worker.is_alive()
