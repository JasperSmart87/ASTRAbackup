"""Run with the VOICE venv (needs pynacl): C:\Astra\venv-voice\Scripts\python.exe -m pytest Test\test_restart_voice_lock.py"""


def test_voice_second_instance_logs_reason(monkeypatch, tmp_path):
    import astra_discord as ad
    from astra_voice import runtime, lock, check
    monkeypatch.setattr(runtime, "voice_dir", lambda env=None: str(tmp_path))
    monkeypatch.setattr(check, "check", lambda args: 0)
    lines = []
    monkeypatch.setattr(ad, "_log", lines.append)
    held = lock.try_lock(lock.lock_path(str(tmp_path)))
    try:
        monkeypatch.delenv("ASTRA_RESTART_REAP_CHILDREN", raising=False)
        assert runtime.run() == 3 and any("voice.lock" in l for l in lines)
        lines.clear(); monkeypatch.setenv("ASTRA_RESTART_REAP_CHILDREN", "0")
        assert runtime.run() == 3 and lines == []        # old behaviour: silent
    finally:
        lock.unlock(held)
