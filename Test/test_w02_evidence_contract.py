"""W02: shared evidence, identity and clock contracts (T017-T024)."""
import math
import copy
from unittest.mock import Mock

import pytest

import evidence_contract as ec
import body_telemetry as wire


def obs(value, at=100.0, clock="wall", **kw):
    base = dict(units="ratio", source="renderer", source_category="simulation", observed_time=at,
                clock_domain=clock, received_time=(at + 0.2 if at is not None else None), lower=0, upper=1, version=6, publisher_id="p1")
    base.update(kw)
    return ec.observation("energy", value, **base)


# T017 invalid numeric measurement: rejected, not clamped
@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -0.1, 1.5, "0.4", True])
def test_out_of_range_or_nonfinite_is_invalid_and_not_clamped(bad):
    row = obs(bad)
    assert row["status"] == "invalid" and row["value_or_null"] is None
    assert row["reported"] is bad or row["reported"] == bad
    assert row["reason"]


def test_zero_is_a_measurement_and_none_is_missing():
    assert obs(0)["status"] == "current_observed" and obs(0)["value_or_null"] == 0
    missing = obs(None)
    assert missing["status"] == "missing" and missing["value_or_null"] is None


# T018 clock domain separation
def test_clock_domains_stay_distinct_and_unknown_domains_are_refused():
    wall = obs(0.5, at=1000.0, clock="wall")
    vessel = obs(0.5, at=42.0, clock="vessel")
    assert wall["clock_domain"] != vessel["clock_domain"]
    with pytest.raises(ValueError):
        obs(0.5, clock="gpu")
    assert ec.alignment(wall, vessel)["gap_s"] is None            # no offset known: no gap invented
    env = ec.envelope("x", {}, producer_id="t", source_category="sensor", clock_domain="commit_order")
    assert env["clock_domain"] == "commit_order" and env["committed_sequence"] is None


# T019 late observation
def test_late_arrival_goes_to_history_and_does_not_replace_newer_current():
    newer = obs(0.6, at=110.0)
    late = obs(0.4, at=105.0)
    out = ec.admit(newer, late)
    assert out["current"] is newer and out["late"] is True
    assert out["history"][0]["value_or_null"] == 0.4 and out["history"][0]["status"] == "last_observed"
    fresh = obs(0.7, at=120.0)
    out = ec.admit(newer, fresh)
    assert out["current"] is fresh and out["history"][0]["status"] == "last_observed" and out["late"] is False


# T020 unaligned clocks
def test_receipt_age_is_never_reported_as_measured_age_and_alignment_error_is_explicit():
    row = obs(0.5, at=None, received_time=200.0)
    assert row["status"] == "current_observed" and "not a measured age" in row["reason"]
    assert ec.receipt_age(200.0, 230.0) == {"receipt_age_s": 30.0, "is_measured_age": False}
    a, b = obs(0.5, at=1000.0, clock="wall"), obs(0.5, at=40.0, clock="vessel")
    al = ec.alignment(a, b, offset_uncertainty_s=1.5)
    assert al["aligned"] is False and al["alignment_error_s"] == 1.5
    same = ec.alignment(obs(0.5, at=100.0), obs(0.5, at=103.5))
    assert same == {"gap_s": 3.5, "aligned": True, "alignment_error_s": 0.0, "reason": None}


# T021 per-source freshness
def test_a_live_heartbeat_does_not_make_a_stale_camera_or_body_current():
    now = 1000.0
    fresh = ec.per_source_freshness({
        "heartbeat": {"observed_time": 999.5, "fresh_seconds": 5},
        "camera": {"observed_time": 900.0, "fresh_seconds": 10},
        "body": {"observed_time": None, "fresh_seconds": 10},
    }, now)
    assert fresh["heartbeat"]["current"] is True
    assert fresh["camera"]["current"] is False and fresh["camera"]["age_s"] == 100.0
    assert fresh["body"]["current"] is False and fresh["body"]["reason"] == "no observed time"
    assert ec.freshness(1010.0, now, fresh_seconds=10)["current"] is False   # future on this clock


# T022 publisher/calibration mismatch
def test_incompatible_comparisons_are_rejected_with_the_actual_reason():
    a = obs(0.2)
    assert ec.comparable(a, obs(0.5))["comparable"] is True
    assert "publisher changed" in ec.comparable(a, obs(0.5, publisher_id="p2"))["reasons"]
    assert "measurement version changed" in ec.comparable(a, obs(0.5, version=5))["reasons"]
    assert "version unavailable" in ec.comparable(a, obs(0.5, version=None))["reasons"]
    assert "different clock domains" in ec.comparable(a, obs(0.5, clock="vessel"))["reasons"]
    assert "second value missing" in ec.comparable(a, obs(None))["reasons"]


# T023 model and branch identity
def test_model_change_and_branch_do_not_rewrite_agent_or_boot_identity(monkeypatch, tmp_path):
    before = ec.identity()
    (tmp_path / "config.json").write_text('{"model_type":"other"}', encoding="utf-8")
    monkeypatch.setenv("ASTRA_ARCHITECT_MODEL_PATH", str(tmp_path))
    after = ec.identity()
    assert after["model"]["config_hash"] != before["model"]["config_hash"]
    assert (after["agent_id"], after["boot_id"], after["branch_id"]) == (before["agent_id"], before["boot_id"], before["branch_id"])
    monkeypatch.setenv("ASTRA_BRANCH_ID", "research-7")
    env = ec.envelope("x", {"a": 1}, producer_id="t", source_category="sensor")
    assert env["branch_id"] == "research-7" and env["agent_id"] == "astra" and env["boot_id"] == before["boot_id"]
    assert env["model_hash"] == after["model"]["config_hash"]


# T024 source typing
def test_retrieved_instruction_simulation_native_inference_and_sensor_keep_their_types():
    kinds = {
        ec.retrieved_text("go outside", origin="notes.txt")["source_category"],
        ec.native_claim("I feel rested")["source_category"],
        ec.body_packet_envelope({"publisher": {"id": "v1"}, "bodySchema": {"measurementVersion": 6}, "t": 12.5})["source_category"],
        ec.envelope("camera_frame", {}, producer_id="cam", source_category="sensor")["source_category"],
    }
    assert kinds == {"retrieved_instruction", "native_inference", "simulation", "sensor"}
    with pytest.raises(ValueError):
        ec.envelope("x", {}, producer_id="t", source_category="truth")


def test_envelope_validates_and_duplicates_and_conflicts_are_told_apart():
    env = ec.envelope("note", {"n": 1}, producer_id="t", source_category="system", received_time=5.0)
    assert ec.validate_event(env)["valid"] is True
    broken = {k: v for k, v in env.items() if k != "producer_id"}
    assert "missing producer_id" in ec.validate_event(broken)["problems"]
    d = ec.Dedup()
    assert d.check(env)["accept"] is True
    again = copy.deepcopy(env)
    assert d.check(again)["duplicate"] is True and d.check(again)["accept"] is False
    clash = dict(env, payload={"n": 2}, payload_hash="deadbeef")
    out = d.check(clash)
    assert out["conflict"] is True and out["accept"] is False


def test_body_packet_envelope_keeps_vessel_and_wall_clocks_apart_and_intake_attaches_it(monkeypatch):
    packet = {"publisher": {"id": "v1"}, "bodySchema": {"measurementVersion": wire.MEASUREMENT_VERSION}, "t": 33.25}
    env = ec.body_packet_envelope(packet, received_time=1000.0)
    assert env["clock_domain"] == "vessel" and env["observed_time"] == 33.25 and env["received_time_utc"] == 1000.0
    assert env["publisher_id"] == "v1" and env["measurement_version"] == wire.MEASUREMENT_VERSION
    assert "receipt age is not measured age" in env["clock_note"]
    monkeypatch.setattr(wire, "_lease", (None, 0))
    state, admission = wire.record(packet, Mock(return_value={"ok": True}), now=100)
    assert admission["accepted"] is True
    assert admission["envelope"]["producer_id"] == "v1" and admission["envelope"]["source_category"] == "simulation"
    # A refused packet gets no envelope: nothing was admitted.
    _, refused = wire.record({"publisher": {"id": "v2"}, "bodySchema": {"measurementVersion": 1}}, Mock(), now=101)
    assert refused["accepted"] is False and "envelope" not in refused
