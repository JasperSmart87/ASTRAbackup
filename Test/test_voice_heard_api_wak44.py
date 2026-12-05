"""WAK-44: heard / arrived / voice notes reach her turn; /api/discord/voice/remember needs the call's secret and a
ticket. Reuses the Flask fixture of test_discord_voice_api (temporary people and bridge state only)."""
import base64
import io
import wave

import voice_lean
from test_discord_voice_api import voice, post  # noqa: F401  (pytest fixture)


def test_heard_and_voice_notes_reach_her_turn(voice, monkeypatch):
    seen = {}
    real_use = voice_lean.use
    def spy(payload):
        seen.update(payload)
        return real_use(payload)
    monkeypatch.setattr(voice_lean, "use", spy)
    lines = [{"who": "him", "name": "Jasper", "text": "Astra, hello.", "voice": "a voice I don't know (voice 1, new in this call)"}]
    r = post(voice, recent_call=lines, heard=["a doorbell, on Jasper's mic (2 s ago; confidence 0.80)"], arrived=["Jasper"])
    assert r.status_code == 200, r.json
    assert seen["call_lines"][0]["voice"].startswith("a voice I don't know")
    assert seen["heard"] == ["a doorbell, on Jasper's mic (2 s ago; confidence 0.80)"]
    assert seen["arrived"][0]["who"] == "Jasper"
    assert seen["session"]


def test_bad_voice_note_refuses_the_turn(voice):
    r = post(voice, recent_call=[{"who": "him", "name": "J", "text": "hi", "voice": "x" * 500}])
    assert r.status_code == 400


def test_remember_endpoint_needs_secret_and_ticket(voice):
    client, body, headers, *_ = voice
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b"\0\0" * 48000)
    req = {"session_id": body["session_id"], "ticket": "abcdefgh1234", "voice": "voice 1",
           "wav_b64": base64.b64encode(buf.getvalue()).decode()}
    assert client.post("/api/discord/voice/remember", json=req).status_code == 403
    r = client.post("/api/discord/voice/remember", json=req, headers=headers)
    assert r.status_code == 409 and r.json["status"] == "refused"
    assert client.post("/api/discord/voice/remember", json=dict(req, voice="../x"), headers=headers).status_code == 400
