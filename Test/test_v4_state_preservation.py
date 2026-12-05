"""Actual stdlib v4 book contract, using only temporary workspace state."""
from copy import deepcopy
import builtins
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from astra_v4 import v4_state


def core(tmp_path):
    return SimpleNamespace(
        workspace=str(tmp_path), downgrade_counts={"old": 2},
        retired_experiments={"old"}, forecast_hits=3, forecast_misses=2,
        claim_families={"F1": {"exemplar": "old", "hyps": 2, "drafted": False}},
        missing_files={"missing"}, tool_facts=["measured tool fact"],
        ran_signatures={"signature"}, ran_signature_names={"signature": "old"},
    )


@pytest.mark.parametrize("payload", [
    b"{broken", b"\xff", b"[]", b"null", b'{"forecast_hits": NaN}',
    b'{"downgrade_counts": {"new": 4}, "forecast_hits": "oops"}',
    b'{"forecast_hits": -1}', b'{"forecast_hits": true}',
    b'{"downgrade_counts": {"new": "4"}}',
    b'{"claim_families": {"F1": "not a family"}}',
    b'{"claim_families": {"F1": {"hyps": false}}}',
    b'{"missing_files": "ghost"}', b'{"tool_facts": [42]}',
    b'{"ran_signature_names": {"sig": null}}',
])
def test_invalid_existing_book_is_preserved_and_core_not_partially_hydrated(tmp_path, payload):
    instance = core(tmp_path)
    before = deepcopy(vars(instance))
    path = tmp_path / "v4_state.json"
    path.write_bytes(payload)
    v4_state.load(instance)
    assert vars(instance) == before
    v4_state.save(instance)
    assert path.read_bytes() == payload
    assert not list(tmp_path.glob("*.tmp"))


def test_unreadable_existing_book_is_preserved(tmp_path, monkeypatch):
    instance = core(tmp_path)
    path = tmp_path / "v4_state.json"
    path.write_text('{"forecast_hits": 8}', encoding="utf-8")
    before = path.read_bytes()
    original = builtins.open

    def locked(file, *args, **kwargs):
        if Path(file) == path:
            raise PermissionError("fixture read denied")
        return original(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", locked)
    v4_state.load(instance)
    v4_state.save(instance)
    assert instance.forecast_hits == 3
    assert path.read_bytes() == before
    assert not list(tmp_path.glob("*.tmp"))


def test_valid_roundtrip_retains_native_fields_and_unknown_metadata(tmp_path):
    instance = core(tmp_path)
    path = tmp_path / "v4_state.json"
    path.write_text(json.dumps({"extra": {"source": "fixture"}, "forecast_hits": "6"}), encoding="utf-8")
    v4_state.load(instance)
    assert instance.forecast_hits == 6
    assert instance.downgrade_counts == {}
    instance.retired_experiments.add("new")
    v4_state.save(instance)
    saved = json.loads(path.read_text())
    assert saved["extra"] == {"source": "fixture"}
    assert saved["retired_experiments"] == ["new"]
    fresh = core(tmp_path)
    v4_state.load(fresh)
    assert fresh.retired_experiments == {"new"}
    assert fresh.forecast_hits == 6


def test_absent_book_may_be_created_with_native_bounds(tmp_path):
    instance = core(tmp_path)
    instance.tool_facts = [f"fact {i}" for i in range(30)]
    instance.ran_signatures = {f"sig{i:03}" for i in range(250)}
    instance.ran_signature_names = {f"sig{i:03}": f"exp{i}" for i in range(250)}
    v4_state.save(instance)
    saved = json.loads((tmp_path / "v4_state.json").read_text())
    assert saved["tool_facts"] == instance.tool_facts[-24:]
    assert len(saved["ran_signatures"]) == 200
    assert len(saved["ran_signature_names"]) == 200


def test_failed_replace_preserves_original_and_cleans_temp(tmp_path, monkeypatch):
    instance = core(tmp_path)
    path = tmp_path / "v4_state.json"
    path.write_text('{"forecast_hits": 7}', encoding="utf-8")
    before = path.read_bytes()
    monkeypatch.setattr(v4_state.os, "replace", lambda *args: (_ for _ in ()).throw(PermissionError("fixture replace denied")))
    v4_state.save(instance)
    assert path.read_bytes() == before
    assert not list(tmp_path.glob("*.tmp"))


def test_invalid_core_cannot_replace_valid_book(tmp_path):
    instance = core(tmp_path)
    path = tmp_path / "v4_state.json"
    path.write_text('{"forecast_hits": 7}', encoding="utf-8")
    before = path.read_bytes()
    instance.forecast_hits = float("nan")
    v4_state.save(instance)
    assert path.read_bytes() == before
