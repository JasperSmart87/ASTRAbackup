"""ubturnlook44: exactly one body driver (role=body + serving gen).

Premise under test (and rejected):
  "Whichever pane currently holds the body-feed lease is the body driver,
   and may receive and execute intents."

Evidence that premise is false: when the selected rail held the lease,
intents were routed to rail, the hidden body iframe (the real sim) was
the losing side, PAD_LATE reported no body-page answer, and body_live
dropped (08:35:40, age 107 s) because rail heartbeats refreshed the
telemetry lease without updating world_state._BODY.at.

Replacement: the body iframe identified by role=body plus its build gen
is the only driver. Viewers never claim the lease, never receive intents,
and never post poses. If no body driver is live, intents are queued and
reported honestly rather than sent to rail.
"""
from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, rel: str):
    path = ROOT / rel
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _body_telemetry():
    intero = types.ModuleType("interoception")
    intero.snapshot_is_valid = lambda packet: True
    sys.modules["interoception"] = intero
    ev = types.ModuleType("evidence_contract")
    ev.body_packet_envelope = lambda *a, **k: {}
    ev.branch_id = lambda: "canonical"   # research.require_canonical reads it (T098); this stub predates that
    sys.modules["evidence_contract"] = ev
    bt = _load("body_telemetry", "body_telemetry.py")
    bt._lease = (None, 0)
    bt._epoch = 0
    bt._epoch_owner = None
    return bt


def _packet(pid, role="body", gen=79):
    return {
        "publisher": {"id": pid, "role": role, "vessel_build_gen": gen},
        "vessel_build_gen": gen,
        "bodySchema": {"measurementVersion": 6},
        "world_body": {"position": [0, 0, 0], "vessel_build_gen": gen},
    }


def test_premise_replaced_in_source():
    tel = (ROOT / "body_telemetry.py").read_text(encoding="utf-8")
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    vessel = (ROOT / "astra_vessel_glb.mjs").read_text(encoding="utf-8")
    pad = (ROOT / "body_pad.py").read_text(encoding="utf-8")
    world = (ROOT / "world_state.py").read_text(encoding="utf-8")
    assert "viewer_cannot_own_the_body" in tel
    assert "another_vessel_is_reporting" not in tel
    assert "waiting_for_body_driver" in app
    assert "vesselRole()" in vessel
    assert 'role: vesselRole()' in vessel
    assert "if (!isBodyDriver()) return null;" in vessel
    assert "if (ops.length && isBodyDriver())" in vessel
    assert "SERVING_VESSEL_BUILD_GEN = 79" in world
    assert "viewer panes cannot post body poses" in world
    assert "resend_once_to_body_driver" in pad
    assert "resent once to the live body driver" in pad


def test_two_pane_rail_selected_body_hidden_lease_and_intents():
    """Rail is selected (viewer). Body iframe is hidden (driver).
    Intents are delivered, executed (accepted by the driver), and reported
    only to the body driver. Rail cannot claim the lease or receive them."""
    bt = _body_telemetry()
    t0 = 2000.0
    writes = []

    def writer(packet):
        writes.append(packet["publisher"]["id"])
        return {"ok": True, "from": packet["publisher"]["id"]}

    # Hidden body posts first and owns the lease.
    _s, adm = bt.record(_packet("body-hidden"), writer, now=t0)
    assert adm["accepted"] is True
    assert bt.owner(now=t0) == "body-hidden"

    # Selected rail posts at the same moment. It must not fight for the lease.
    _s2, adm2 = bt.record(_packet("rail-selected", role="viewer"), writer, now=t0 + 0.5)
    assert adm2["accepted"] is False
    assert adm2["reason"] == "viewer_cannot_own_the_body"
    assert bt.owner(now=t0 + 0.5) == "body-hidden"
    assert "rail-selected" not in writes

    # A command issued while the body driver is live is stamped to the body, not rail.
    op = {"op": "take", "id": "ball", "source": "pad"}
    stamped = {
        **op,
        "id": "vi1-1",
        "recipient_publisher": bt.owner(now=t0 + 0.5),
        "ownership_epoch": bt.epoch(),
    }
    assert stamped["recipient_publisher"] == "body-hidden"
    to_body = bt.routed_intents([stamped], "body-hidden", now=t0 + 0.5)
    to_rail = bt.routed_intents([stamped], "rail-selected", now=t0 + 0.5)
    assert [o["op"] for o in to_body] == ["take"]
    assert to_rail == []

    # The body reports a take result; the lease stays with the hidden body.
    _s3, adm3 = bt.record(_packet("body-hidden"), writer, now=t0 + 1.0)
    assert adm3["accepted"] is True
    assert bt.owner(now=t0 + 1.0) == "body-hidden"


def test_viewer_cannot_post_poses_or_receive_queued_intents():
    bt = _body_telemetry()
    t0 = 3000.0
    _s, adm = bt.record(_packet("rail", role="viewer"), lambda p: {"ok": True}, now=t0)
    assert adm["accepted"] is False
    assert bt.owner(now=t0) is None

    queued = {"op": "go", "id": "ball", "recipient_publisher": None, "ownership_epoch": None}
    assert bt.routed_intents([queued], "rail", now=t0) == []
    assert "viewer panes cannot post body poses" in (ROOT / "world_state.py").read_text(encoding="utf-8")


def test_no_body_driver_queues_honestly_then_delivers_when_body_appears():
    bt = _body_telemetry()
    t0 = 4000.0
    assert bt.owner(now=t0) is None
    reason = bt.no_body_driver_reason()
    assert "not sent to a viewer pane" in reason
    queued = {
        "op": "take",
        "id": "ball",
        "recipient_publisher": None,
        "ownership_epoch": None,
        "queued": True,
        "waiting_for_body_driver": True,
        "reason": reason,
    }
    assert bt.routed_intents([queued], "anyone", now=t0) == []

    bt.record(_packet("body-hidden"), lambda p: {"ok": True}, now=t0 + 1.0)
    delivered = bt.routed_intents([queued], "body-hidden", now=t0 + 1.0)
    assert [o["op"] for o in delivered] == ["take"]
    assert delivered[0]["waiting_for_body_driver"] is True


def test_stale_gen_body_cannot_own_the_lease():
    bt = _body_telemetry()
    # If world_state is importable with GEN 44, a gen-43 body packet is a viewer-equivalent.
    # When serving gen cannot be read, is_body_driver_packet allows role=body. Force serving.
    bt.serving_vessel_build_gen = lambda: 79
    t0 = 5000.0
    _s, adm = bt.record(_packet("old-body", role="body", gen=43), lambda p: {"ok": True}, now=t0)
    assert adm["accepted"] is False
    assert adm["reason"] == "viewer_cannot_own_the_body"
    _s2, adm2 = bt.record(_packet("body", role="body", gen=79), lambda p: {"ok": True}, now=t0)
    assert adm2["accepted"] is True
    assert bt.owner(now=t0) == "body"


def test_pad_late_resends_once_to_live_body_driver_then_fails_honestly():
    pad = _load("body_pad_44", "body_pad.py")
    sent = 1_700_000_000.0
    mid = sent + 30.0
    # Honest fail after a successful resend.
    fact = pad.late_fact("take ball", sent, None, None, resend={"resent": True, "at": mid})
    assert "resent once to the live body driver" in fact
    assert "Nothing was re-sent" not in fact
    # Honest fail when no body driver is live to resend to.
    fact2 = pad.late_fact(
        "go ball", sent, None, None,
        resend={"resent": False, "reason": "The body driver is not live. The command was queued and was not sent to a viewer pane."},
    )
    assert "It was not resent" in fact2 or "it was not resent" in fact2
    assert "not sent to a viewer pane" in fact2

    # resend_once refuses when no owner.
    import body_telemetry as bt
    bt._lease = (None, 0)
    result = pad.resend_once_to_body_driver({"action": "take", "target": "ball", "command_id": "c1"})
    assert result["resent"] is False
    assert "viewer pane" in result["reason"] or "not live" in result["reason"]


def test_app_enqueue_queues_when_no_body_driver():
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "waiting_for_body_driver" in app
    assert 'rec["queued"] = True' in app
    # The early "do not mint a delivery id" refusal is gone.
    assert "Do not mint a delivery id or queue an intent no page can claim" not in app
