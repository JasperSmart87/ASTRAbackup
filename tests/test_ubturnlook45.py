"""ubturnlook45: one body_live clock — last body-driver observe().

A hung interoception POST must not lapse owner() or miss observe():
posts time out at HUNG_POST_TIMEOUT_S (8 s) and are retried.
snapshot() keys only on the observe clock, not also on body_telemetry.owner().
"""
from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.modules.setdefault("sqlite_conn", types.ModuleType("sqlite_conn"))

import world_state as ws  # noqa: E402


def _packet(pid="body-hidden", role="body", gen=79, position=None):
    return {
        "publisher": {"id": pid, "role": role, "vessel_build_gen": gen},
        "vessel_build_gen": gen,
        "bodySchema": {"measurementVersion": 6},
        "position": position if position is not None else [-1.86, 2.13],
        "visible": [],
        "rendered": {},
        "world_body": {
            "publisher": {"id": pid, "role": role, "vessel_build_gen": gen},
            "vessel_build_gen": gen,
            "position": position if position is not None else [-1.86, 2.13],
            "visible": [],
            "rendered": {},
        },
    }


def _snapshot_stub(monkeypatch):
    monkeypatch.setattr(ws, "entities", lambda: [])
    monkeypatch.setattr(ws, "recalled_hand", lambda *a, **k: None)
    monkeypatch.setattr(ws, "repair_hand_hold", lambda hold, body=None, **k: (hold, None))
    monkeypatch.setattr(ws, "room_on", lambda: False)


def test_hung_post_should_retry_after_timeout():
    assert ws.HUNG_POST_TIMEOUT_S == 8.0
    t0 = 1000.0
    assert ws.hung_post_should_retry(t0, t0 + 7.9) is False
    assert ws.hung_post_should_retry(t0, t0 + 8.0) is True
    assert ws.hung_post_should_retry(None, t0 + 20) is False


def test_snapshot_keys_only_on_observe_clock(monkeypatch):
    """Fresh observe keeps body_live even if the telemetry lease has lapsed.
    A fresh lease without a fresh observe does not."""
    _snapshot_stub(monkeypatch)
    import body_telemetry as bt

    ws._BODY.clear()
    bt._lease = (None, 0)
    t0 = 2000.0
    monkeypatch.setattr(ws.time, "time", lambda: t0)
    ws.touch_body_driver_observe(_packet(), publisher="body-hidden", now=t0)

    # Hung POST lapses owner() (no record for 40 s) but observe is 15 s old.
    bt._lease = (None, 0)
    monkeypatch.setattr(ws.time, "time", lambda: t0 + 15.0)
    snap = ws.snapshot()
    assert snap["body_live"] is True
    assert snap["body_age_s"] == 15.0
    assert bt.owner(now=t0 + 15.0) is None

    # Owner is fresh, observe is stale (the old two-clock fight, inverted).
    bt._lease = ("body-hidden", t0 + 50.0)
    monkeypatch.setattr(ws.time, "time", lambda: t0 + 50.0)
    snap = ws.snapshot()
    assert bt.owner(now=t0 + 50.0) == "body-hidden"
    assert snap["body_live"] is False
    assert snap["body_age_s"] == 50.0


def test_hung_post_retry_stamps_observe_and_keeps_owner(monkeypatch):
    """A POST that hangs past 8 s is retried; the retry stamps observe and
    refreshes the lease, so neither clock lapses inside the 40 s window."""
    _snapshot_stub(monkeypatch)
    import body_telemetry as bt
    intero = types.ModuleType("interoception")
    intero.snapshot_is_valid = lambda packet: True
    sys.modules["interoception"] = intero
    ev = types.ModuleType("evidence_contract")
    ev.body_packet_envelope = lambda *a, **k: {}
    ev.branch_id = lambda: "canonical"   # research.require_canonical reads it (T098); this stub predates that
    sys.modules["evidence_contract"] = ev
    bt._lease = (None, 0)
    bt._epoch = 0
    bt._epoch_owner = None
    ws._BODY.clear()

    t0 = 3000.0
    pkt = _packet()
    # First admission at t0.
    monkeypatch.setattr(ws.time, "time", lambda: t0)
    _s, adm = bt.record(pkt, lambda p: {"ok": True}, now=t0)
    assert adm["accepted"] is True
    ws.touch_body_driver_observe(pkt, publisher=adm["publisher_id"], now=t0)

    # The first POST hangs. At t0+8 the page/worker must retry (policy).
    hung_at = t0
    now = t0 + 8.1
    assert ws.hung_post_should_retry(hung_at, now) is True
    monkeypatch.setattr(ws.time, "time", lambda: now)
    _s2, adm2 = bt.record(pkt, lambda p: {"ok": True}, now=now)
    assert adm2["accepted"] is True
    ws.touch_body_driver_observe(pkt, publisher=adm2["publisher_id"], now=now)

    snap = ws.snapshot()
    assert snap["body_live"] is True
    assert snap["body_age_s"] == 0.0
    assert bt.owner(now=now) == "body-hidden"
    # Without the retry, observe age would already be 8 s and climbing while
    # already_inflight blocked every beat; with it, both stay fresh.

    # And a viewer still cannot stamp the clock.
    try:
        ws.touch_body_driver_observe(_packet(pid="rail", role="viewer"), publisher="rail", now=now + 1)
        raise AssertionError("viewer must not stamp the observe clock")
    except ValueError as exc:
        assert "viewer" in str(exc)


def test_sources_use_one_clock_and_hung_post_timeout():
    world = (ROOT / "world_state.py").read_text(encoding="utf-8")
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    vessel = (ROOT / "astra_vessel_glb.mjs").read_text(encoding="utf-8")
    worker = (ROOT / "static/js/astra_body_lease_worker.js").read_text(encoding="utf-8")
    assert "SERVING_VESSEL_BUILD_GEN = 79" in world
    assert "touch_body_driver_observe" in world
    assert "HUNG_POST_TIMEOUT_S = 8.0" in world
    assert "Do not also" in world or "one clock" in world.lower() or "One clock" in world
    assert "live = age is not None and 0 <= age < room_view_fresh_s()" in world
    assert "live = live and body['publisher_id']==body_telemetry.owner()" not in world
    assert "touch_body_driver_observe" in app
    assert "const INTERO_ABORT_MS = 8000" in vessel
    assert "reason=hung_post" in vessel
    assert "const VESSEL_BUILD_GEN = 79" in vessel
    assert "const POST_TIMEOUT_MS = 8000" in worker
    assert "reason=hung_post" in worker
    assert ("signal: ac.signal" in worker or "signal: signal" in worker or "signal:signal" in worker.replace(" ",""))
