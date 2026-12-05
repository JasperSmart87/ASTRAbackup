"""watch_understand_pkg: identity, gist and remote switches (each inert unless "1")."""
import json
import os
import time

import pytest

import watch_memory as wm
import watch_timeline
import watch_understand as wu

SWITCHES = ("ASTRA_WATCH_MEDIA_IDENTITY", "ASTRA_WATCH_GIST", "ASTRA_WATCH_REMOTE")


@pytest.fixture
def env(tmp_path, monkeypatch):
    for name in SWITCHES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(wm, "EVENTS_PATH", str(tmp_path / "watch_events.jsonl"))
    monkeypatch.setattr(wm, "LIVE_PATH", str(tmp_path / "watch_session.json"))
    monkeypatch.setattr(wm, "_session", None)
    recent = tmp_path / "Recent"
    recent.mkdir()
    monkeypatch.setattr(wu, "recent_dir", lambda: str(recent))
    store = {}
    monkeypatch.setattr(watch_timeline, "all_events", lambda sid: list(store.get(sid, [])))
    monkeypatch.setattr(watch_timeline, "read",
                        lambda sid, offset=0, limit=12: {"total_events": len(store.get(sid, [])), "events": []})
    return {"recent": recent, "store": store, "mp": monkeypatch, "tmp": tmp_path}


def _lnk(recent, name, mtime):
    p = recent / (name + ".lnk")
    p.write_bytes(b"x")
    os.utime(p, (mtime, mtime))


def _rows(t0):
    rows = [{"kind": "visual_sequence", "at": t0 + 1, "text": "A purple-haired figure sits on a rooftop wall at night."}]
    for i in range(12):
        rows.append({"kind": "audio", "at": t0 + 2 + i, "audio_kind": "transcript",
                     "text": "[music: ~138 bpm, moderate, D# minor (rough)]"})
    rows.append({"kind": "audio", "at": t0 + 20, "audio_kind": "transcript", "text": "If it wasn't for you"})
    rows.append({"kind": "visual_sequence", "at": t0 + 30, "text": "She stands and the skyline lights up."})
    return rows


def _watch(env, lnk=None, rows=True):
    now = time.time()
    if lnk:
        _lnk(env["recent"], lnk, now - 60)
    sess = wm.start("Media Player", hwnd=1)
    if rows:
        env["store"][sess["id"]] = _rows(now)
    wm.note("A purple-haired figure sits on a rooftop wall at night.")
    wm.note_heard("[music: ~138 bpm, moderate, D# minor (rough)]")
    return wm.stop()


def test_all_off_media_player_still_merges_like_today(env):
    assert wm.video_key("Media Player") == "media player"
    a = _watch(env, "clip_one_480p.mp4")
    b = _watch(env, "clip_two_480p.mp4")
    assert a["video_key"] == b["video_key"] == "media player"
    assert "gist" not in b and "media_file" not in b


def test_identity_keys_on_file_and_separates_clips(env):
    env["mp"].setenv("ASTRA_WATCH_MEDIA_IDENTITY", "1")
    assert wm.video_key("Media Player") == "" and wm.video_key("Movies & TV") == ""
    assert wm.video_key("#Alive - YouTube - Google Chrome") != ""
    a = _watch(env, "astra_dream_out_loud_v3_480p.mp4")
    assert a["media_file"] == "astra_dream_out_loud_v3_480p.mp4"
    assert a["video_key"] == "file astra_dream_out_loud_v3_480p"
    os.remove(env["recent"] / "astra_dream_out_loud_v3_480p.mp4.lnk")
    b = _watch(env, "astra_rise_again_v2_480p.mp4")
    assert b["video_key"] != a["video_key"] and b["watch_count"] == 1
    entries = {e["video_key"]: e for e in wm.video_entries()}
    assert entries[a["video_key"]]["media_file"].startswith("astra_dream")


def test_identity_unknown_file_gives_empty_key_no_merge(env):
    env["mp"].setenv("ASTRA_WATCH_MEDIA_IDENTITY", "1")
    a = _watch(env)
    b = _watch(env)
    assert a["video_key"] == "" and b["video_key"] == ""
    assert wm.video_entries() == []


def test_identity_does_not_rewrite_old_merged_entry(env):
    old = _watch(env, "x.mp4")
    path = wm._video_entries_path()
    before = open(path, encoding="utf-8").read()
    env["mp"].setenv("ASTRA_WATCH_MEDIA_IDENTITY", "1")
    assert wm._event_video_key(old) == ""
    os.remove(env["recent"] / "x.mp4.lnk")
    _watch(env)  # unknown file -> no entry write
    assert open(path, encoding="utf-8").read() == before


def test_ambiguous_two_files_during_sitting(env):
    t = time.time()
    _lnk(env["recent"], "a.mp4", t + 10)
    _lnk(env["recent"], "b.mp4", t + 20)
    assert wu.media_file_for(t, t + 60) == ""
    assert wu.media_file_for(t + 12, t + 12) == "a.mp4"


def test_old_shortcut_outside_window_ignored(env):
    t = time.time()
    _lnk(env["recent"], "old.mp4", t - 4000)
    assert wu.media_file_for(t, t) == ""


def test_gist_saved_once_and_music_collapsed(env):
    env["mp"].setenv("ASTRA_WATCH_GIST", "1")
    env["mp"].setenv("ASTRA_WATCH_MEDIA_IDENTITY", "1")
    ev = _watch(env, "astra_dream_out_loud_v3_480p.mp4")
    g = ev["gist"]["text"]
    assert "If it wasn't for you" in g and "rooftop" in g and "astra_dream_out_loud_v3_480p" in g
    assert "music-tag lines" in ev["assembled_dialogue"] or ev["assembled_dialogue"].count("[music") <= 2
    assert ev["video_entry"]["latest_gist"] == g
    row = json.loads(open(wm.EVENTS_PATH, encoding="utf-8").read().splitlines()[-1])
    assert row["gist"]["text"] == g
    entry = [e for e in wm.video_entries() if e["video_key"] == ev["video_key"]][0]
    assert entry["latest_gist"] == g and entry["viewings"][-1]["gist"] == g


def test_recent_evidence_has_gist_and_lyric_not_buried(env):
    env["mp"].setenv("ASTRA_WATCH_GIST", "1")
    now = time.time()
    sess = wm.start("Media Player", hwnd=1)
    env["store"][sess["id"]] = _rows(now)
    wm.note_heard("If it wasn't for you")
    for _ in range(8):
        wm._session["heard"].append({"text": "[music: ~85 bpm, loud, D# minor (rough)]", "at": time.time()})
    wm.stop()
    out = wm.recent_finished_evidence(max_age=600)
    texts = [h["text"] for h in out["heard"]]
    assert any("If it wasn't for you" in t for t in texts)
    assert any(h.get("repeats") for h in out["heard"])
    assert "gist" in out


def test_gist_off_recent_evidence_unchanged_shape(env):
    _watch(env)
    out = wm.recent_finished_evidence(max_age=600)
    assert "gist" not in out and "media_file" not in out


def test_collapse_keeps_words_and_order():
    text = "[music: a]\n[music: a]\n[music: b]\nhello\n[music]\nbye"
    got = wu.collapse_music_lines(text).splitlines()
    assert got[0].startswith("[music: a] ... [music: b] (x3")
    assert got[1:] == ["hello", "[music]", "bye"]


def test_remote_switch_values(monkeypatch):
    monkeypatch.delenv("ASTRA_WATCH_REMOTE", raising=False)
    assert not wu.remote_on()
    monkeypatch.setenv("ASTRA_WATCH_REMOTE", "true")
    assert not wu.remote_on()
    monkeypatch.setenv("ASTRA_WATCH_REMOTE", "1")
    assert wu.remote_on()


def test_memory_agent_remote_gate_wired():
    import inspect
    import memory_agent
    src = inspect.getsource(memory_agent)
    assert "live_watch = {} if _watch_remote_blocked else watch_memory.context_for_question(watch_query)" in src
    assert "live_watch = {} if remote else" not in src
    assert "[WATCH_REMOTE]" in src

