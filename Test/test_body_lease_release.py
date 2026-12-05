"""ASTRA_BODY_LEASE_RELEASE: a body page that goes away frees its lease (Wren, 1 Dec 2026)."""
from pathlib import Path
from unittest.mock import Mock

import pytest

import body_telemetry as wire


@pytest.fixture(autouse=True)
def reset(monkeypatch):
    monkeypatch.setattr(wire, "_lease", (None, 0))
    monkeypatch.setattr(wire, "_released", [])
    monkeypatch.setattr(wire, "is_body_driver_packet", lambda p: True)
    import interoception
    monkeypatch.setattr(interoception, "snapshot_is_valid", lambda p: True)
    monkeypatch.delenv("ASTRA_BODY_LEASE_RELEASE", raising=False)


def packet(identity):
    return {"publisher": {"id": identity, "role": "body"}, "bodySchema": {"measurementVersion": wire.MEASUREMENT_VERSION}}


def test_live_restart_sequence_old_page_reclaims_then_new_page_is_refused_without_release():
    # 21:04:49 the pre-restart page (still open until its autoreload) reclaims; 21:04:58 its reloaded successor is refused
    assert wire.record(packet("old-page"), Mock(), 100)[1]["accepted"]
    refused = wire.record(packet("new-page"), Mock(), 104)[1]
    assert refused["reason"] == "another_body_driver_is_reporting"
    assert refused["owner_id"] == "old-page" and refused["publisher_id"] == "new-page"


def test_release_lets_the_replacing_page_own_the_body_at_once():
    assert wire.record(packet("old-page"), Mock(), 100)[1]["accepted"]
    assert wire.release(packet("old-page"))["released"]
    took = wire.record(packet("new-page"), Mock(), 100.5)[1]
    assert took["accepted"] and took["publisher_id"] == "new-page"


def test_only_the_owner_can_release_and_a_second_live_body_still_waits():
    assert wire.record(packet("first"), Mock(), 100)[1]["accepted"]
    assert wire.release(packet("second")) == {"released": False, "reason": "not_the_owner", "publisher_id": "second"}
    assert wire.release({})["reason"] == "no_publisher_id"
    assert not wire.record(packet("second"), Mock(), 101)[1]["accepted"]


def test_switch_off_keeps_the_old_yield(monkeypatch):
    monkeypatch.setenv("ASTRA_BODY_LEASE_RELEASE", "0")
    assert wire.record(packet("old-page"), Mock(), 100)[1]["accepted"]
    assert wire.release(packet("old-page"))["reason"] == "off"
    assert not wire.record(packet("new-page"), Mock(), 101)[1]["accepted"]


def test_page_sends_release_on_pagehide_and_app_routes_it():
    root = Path(__file__).resolve().parents[1]
    js = (root / "static/js/astra_vessel_glb.mjs").read_text(encoding="utf-8")
    i = js.index('addEventListener("pagehide"')
    assert 'sendBeacon("/vessel/release"' in js[i:i + 400] and "isBodyDriver()" in js[i:i + 400]
    app = (root / "app.py").read_text(encoding="utf-8")
    assert '@app.route("/vessel/release", methods=["POST"])' in app and "body_telemetry.release(" in app

def test_a_report_in_flight_when_the_page_went_cannot_take_the_lease_back():
    # live 21:36:48: release, then the dying page's last report landed and reclaimed; its successor waited 8 s
    assert wire.record(packet("old-page"), Mock(), 100)[1]["accepted"]
    assert wire.release(packet("old-page"))["released"]
    late = wire.record(packet("old-page"), Mock(), 100.1)[1]
    assert not late["accepted"] and late["reason"] == "publisher_released"
    assert wire.record(packet("new-page"), Mock(), 100.3)[1]["accepted"]
