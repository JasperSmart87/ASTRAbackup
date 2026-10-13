"""Actual preflight checks with injected environment; no Discord, models or locks."""
from types import SimpleNamespace

import pytest

from astra_voice import JOIN_MIN_FREE_BYTES
from astra_voice import check as voice_check


def run_check(monkeypatch, *, unknown=None, lock_error=False):
    versions = {module: pin for module, _dist, pin, _strict in voice_check.IMPORTS}
    if unknown:
        versions[unknown] = ""

    def importer(name):
        if name == "discord.opus":
            return SimpleNamespace(is_loaded=lambda: True)
        return SimpleNamespace(__version__=versions.get(name, ""))

    def probe(_path):
        if lock_error:
            raise OSError("injected lock probe failure")
        return False

    monkeypatch.setattr(voice_check._lock, "held_by_other", probe)
    monkeypatch.setattr(voice_check, "find_stt_model", lambda *_: ("model", "present fixture"))
    monkeypatch.setattr(voice_check, "find_piper_voice", lambda *_: ("voice", "present fixture"))
    output = []
    result = voice_check.check(
        env={"ASTRA_DISCORD_TOKEN": "preflight-fixture-token"},
        import_module=importer, version_of=lambda _: "",
        free_ram=lambda: 8 * 1024**3, directory="fixture-only",
        api_check=lambda: {"ok": True, "checks": [], "failed": []}, out=output.append,
    )
    assert all("preflight-fixture-token" not in line for line in output)
    return result, output


@pytest.mark.parametrize("module", ["discord", "davey", "nacl"])
def test_unknown_strict_version_is_not_ready(monkeypatch, module):
    result, output = run_check(monkeypatch, unknown=module)
    assert result == 2
    assert "NOT READY -- fix the NO lines above" in output[-1]
    assert any("version unknown" in line and "NO" in line for line in output)


def test_failed_lock_probe_is_not_no_other_process(monkeypatch):
    result, output = run_check(monkeypatch, lock_error=True)
    assert result == 2
    assert any("lock" in line and "NO" in line for line in output)
    assert not any("yes" in line and "no other voice process" in line for line in output)


@pytest.mark.parametrize("value", ["inf", "-inf", "nan", "-1", "1e308", "bad"])
def test_invalid_ram_threshold_preserves_default(value):
    assert voice_check.min_free_bytes({"ASTRA_VOICE_MIN_FREE_GB": value}) == JOIN_MIN_FREE_BYTES


def test_valid_soft_version_and_threshold_contract(monkeypatch):
    result, output = run_check(monkeypatch, unknown="numpy")
    assert result == 0
    assert "READY -- the voice stack is in place" in output[-1]
    assert voice_check.min_free_bytes({"ASTRA_VOICE_MIN_FREE_GB": "2"}) == 2 * 1024**3
    assert voice_check.min_free_bytes({"ASTRA_VOICE_MIN_FREE_GB": "0"}) == 0
