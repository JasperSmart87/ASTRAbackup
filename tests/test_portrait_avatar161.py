"""build 161 (staged_avatar161): a Discord person's avatar is kept only after that same person's recorded yes.
Synthetic only: no network (the opener is injected), no Discord, no camera, no Astra process."""
from pathlib import Path
import io
import json
import os
import sys
import types

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
TREE = Path(os.environ.get("WR_P80_TREE", ROOT.parent / "live"))
for p in (str(TREE), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)
sys.path.insert(0, str(ROOT))

import consent_core as core  # noqa: E402
import portrait_consent as pc  # noqa: E402
import portrait_avatar as pa  # noqa: E402
import people  # noqa: E402

SW = "ASTRA_PORTRAIT_CONSENT"
MIA_ID = "123456789"
OTHER_ID = "987654321"
URL = f"https://cdn.discordapp.com/avatars/{MIA_ID}/a_1b2c3d.png?size=256"
URL_CLEAN = f"https://cdn.discordapp.com/avatars/{MIA_ID}/abc123.png"
DISCORD = "on Discord, #general"


def _book():
    base = {"first_met": 1.0, "last_seen": 0.0, "sightings": 0, "last_spoke": 0.0, "facts": [], "last_conversation": None}
    return {
        "Jasper": dict(base, person_id="jasper-0001", kind="person"),
        "Mia": dict(base, person_id="mia-00001", kind="discord", platform_ids={"discord": MIA_ID}),
        "Mia2": dict(base, person_id="mia-00002", kind="discord", platform_ids={"discord": "55555"}, same_as="Mia"),
        "Zed": dict(base, person_id="zed-00001", kind="discord", platform_ids={"discord": OTHER_ID}),
        "Sam": dict(base, person_id="sam-0001"),
    }


@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    store = tmp_path / "people.json"
    store.write_text(json.dumps(_book()), encoding="utf-8")
    pdir = tmp_path / "people"
    pdir.mkdir()
    monkeypatch.setattr(people, "STATE_PATH", str(store))
    monkeypatch.setenv("ASTRA_PEOPLE_STORE", str(store))
    monkeypatch.setenv("ASTRA_PEOPLE_DIR", str(pdir))
    monkeypatch.delenv("ASTRA_PEOPLE_FOLDERS", raising=False)
    monkeypatch.setenv(SW, "1")
    monkeypatch.setenv(pa.SWITCH, "1")
    core._TURNS.clear()
    yield tmp_path


def png(size=256, face=None):
    from PIL import Image
    arr = np.full((size, size, 3), 40, np.uint8)
    if face:
        t, r, b, l = face
        arr[t:b, l:r] = (200, 120, 90)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


class Net:
    """The CDN: counts every download."""
    def __init__(self, raw=None):
        self.raw = png() if raw is None else raw
        self.urls = []

    def opener(self, url, timeout):
        self.urls.append(url)
        return self.raw


def rows(url=URL, uid=MIA_ID):
    return [{"id": "1", "author_id": "42", "text": "hi"}, {"id": "2", "author_id": uid, "author": "Mia", "text": "hello", "avatar_url": url}]


def env_for(net, inbox_rows=None, detect=None):
    e = {"avatar": pa.make_fetcher(inbox=lambda: list(inbox_rows if inbox_rows is not None else rows()), opener=net.opener)}
    if detect is not None:
        e["detect"] = detect
    return e


def turn(speaker, text, now, env=None, how=DISCORD, channel="discord"):
    return pc.begin_turn(text, speaker=speaker, how=how, channel=channel, addressed=None, env=env or {}, now=now)


def asked(speaker, now, env=None, question="Mia, may I keep a photo of you? Only if you want."):
    turn(speaker, "hello there", now - 30, env=env)
    t = turn(speaker, "how is your day", now - 20, env=env)
    return pc.end_turn(t, question, now=now)


def mia_dir():
    return Path(core.find_person("Mia")["dir"])


# ------------------------------------------------------------------ which URLs may ever be followed

@pytest.mark.parametrize("url", [URL, URL_CLEAN, f"https://media.discordapp.net/avatars/{MIA_ID}/x_y.webp?size=128",
                                 f"https://cdn.discordapp.com/guilds/777/users/{MIA_ID}/avatars/abc.png"])
def test_own_cdn_avatar_urls_are_accepted(url):
    assert pa.url_belongs_to(url, MIA_ID)


@pytest.mark.parametrize("url", [
    f"https://cdn.discordapp.com/avatars/{OTHER_ID}/abc.png",                    # someone else's account
    f"http://cdn.discordapp.com/avatars/{MIA_ID}/abc.png",                       # not https
    f"https://evil.example/avatars/{MIA_ID}/abc.png",                            # not Discord's CDN
    f"https://cdn.discordapp.com.evil.example/avatars/{MIA_ID}/abc.png",         # look-alike host
    f"https://user:pw@cdn.discordapp.com/avatars/{MIA_ID}/abc.png",              # credentials in the URL
    f"https://cdn.discordapp.com:8443/avatars/{MIA_ID}/abc.png",                 # odd port
    "https://cdn.discordapp.com/embed/avatars/3.png",                            # a default avatar is not a picture of them
    f"https://cdn.discordapp.com/avatars/{MIA_ID}/../{OTHER_ID}/abc.png",        # path trick
    f"https://cdn.discordapp.com/avatars/{MIA_ID}9/abc.png",                     # id prefix only
    f"https://cdn.discordapp.com/attachments/1/2/{MIA_ID}.png", "", None, 12345, "not a url"])
def test_other_urls_are_refused(url):
    assert not pa.url_belongs_to(url, MIA_ID)


@pytest.mark.parametrize("uid", ["", None, "abc", "0", "-1", "12 3"])
def test_a_bad_account_id_matches_nothing(uid):
    assert not pa.url_belongs_to(URL, uid)


def test_ids_come_from_the_person_and_their_linked_entries_only():
    book = _book()
    assert pa.discord_ids({"key": "Mia"}, book) == [MIA_ID, "55555"]
    assert pa.discord_ids({"key": "Sam"}, book) == []
    assert pa.discord_ids({"key": "Zed"}, book) == [OTHER_ID]


def test_the_newest_url_that_belongs_to_the_speaker_wins_and_a_spoofed_row_is_ignored():
    rs = [{"author_id": MIA_ID, "avatar_url": URL_CLEAN},
          {"author_id": MIA_ID, "avatar_url": f"https://cdn.discordapp.com/avatars/{OTHER_ID}/zzz.png"},   # row claims another account's picture
          {"author_id": OTHER_ID, "avatar_url": f"https://cdn.discordapp.com/avatars/{OTHER_ID}/zzz.png"}]
    assert pa.newest_avatar_url([MIA_ID], rs) == URL_CLEAN
    assert pa.newest_avatar_url(["1"], rs) is None


# ------------------------------------------------------------------ nothing is fetched before a yes

def test_no_download_on_the_offer_the_request_a_no_or_an_unclear_answer():
    net = Net()
    env = env_for(net)
    asked("Mia", 2000.0, env=env)
    assert net.urls == []                                                       # the request itself
    t = turn("Mia", "no thanks", 2030.0, env=env)
    assert net.urls == [] and not (mia_dir() / "portrait.jpg").exists()
    assert "said no" in t["fact"]
    core._TURNS.clear()
    asked("Mia", 5000.0, env=env)
    turn("Mia", "what for?", 5030.0, env=env)
    assert net.urls == [] and not (mia_dir() / "portrait.jpg").exists()


def test_no_download_from_someone_elses_yes_or_with_no_question_asked():
    net = Net()
    env = env_for(net)
    asked("Mia", 2000.0, env=env)
    turn("Zed", "yes sure", 2030.0, env=env)                                    # another person answering Mia's question
    turn("Sam", "yes", 2040.0, env=env, channel="web", how="assumed, by sight")
    assert net.urls == []
    core._TURNS.clear()
    turn("Mia", "yes", 9000.0, env=env)                                         # a yes to nothing
    assert net.urls == [] and not (mia_dir() / "portrait.jpg").exists()


def test_shadow_mode_records_but_never_downloads(monkeypatch):
    monkeypatch.setenv(SW, "shadow")
    net = Net()
    env = env_for(net)
    asked("Mia", 2000.0, env=env)
    turn("Mia", "yes sure", 2030.0, env=env)
    assert net.urls == [] and not (mia_dir() / "portrait.jpg").exists()


def test_switch_off_nothing_is_even_considered(monkeypatch):
    monkeypatch.setenv(SW, "0")
    net = Net()
    asked("Mia", 2000.0, env=env_for(net))
    assert turn("Mia", "yes sure", 2030.0, env=env_for(net)) is None and net.urls == []


# ------------------------------------------------------------------ after the yes

def test_a_yes_fetches_that_persons_own_avatar_once_and_records_the_outcome():
    net = Net(png(256))
    env = env_for(net, detect=lambda frame: [])
    asked("Mia", 2000.0, env=env)
    t = turn("Mia", "yes sure, go ahead", 2030.0, env=env)
    assert net.urls == [URL]
    path = mia_dir() / "portrait.jpg"
    assert path.is_file()
    from PIL import Image
    im = Image.open(path)
    assert im.format == "JPEG" and im.size == (256, 256) and not im.getexif()
    out = [r for r in core.events(core.find_person("Mia"), "portrait") if r["ev"] == "outcome"][-1]
    assert out["outcome"] == "captured" and out["source"] == "avatar" and out["cropped"] is False and out["faces_seen"] == 0
    assert "Discord avatar" in t["fact"] and "no single face" in t["fact"] and len(t["fact"]) <= pc.FACT_CHARS
    assert pc.status("Mia", now=2031.0)["has_portrait"]


def test_exactly_one_face_is_cropped_to():
    net = Net(png(256, face=(60, 160, 170, 60)))
    env = env_for(net, detect=lambda frame: [{"box": (60, 160, 170, 60), "name": None, "matched": True}])
    asked("Mia", 2000.0, env=env)
    t = turn("Mia", "yes", 2030.0, env=env)
    from PIL import Image
    im = Image.open(mia_dir() / "portrait.jpg")
    assert im.size[0] < 256 and im.size[1] < 256 and abs(im.size[0] - im.size[1]) <= 15   # the camera path's margin rule, not forced square
    px = np.asarray(im)
    assert abs(int(px[px.shape[0] // 2, px.shape[1] // 2, 0]) - 200) < 20          # the face colour is in the middle of the crop
    out = [r for r in core.events(core.find_person("Mia"), "portrait") if r["ev"] == "outcome"][-1]
    assert out["cropped"] is True and out["faces_seen"] == 1
    assert "cropped to their face" in t["fact"]


def test_the_finder_gets_a_bgr_frame_like_the_camera_path():
    seen = {}

    def detect(frame):
        seen["px"] = tuple(int(v) for v in frame[100, 100])
        return []
    net = Net(png(256, face=(60, 160, 170, 60)))
    env = env_for(net, detect=detect)
    asked("Mia", 2000.0, env=env)
    turn("Mia", "yes", 2030.0, env=env)
    assert seen["px"] == (90, 120, 200)                                          # RGB (200,120,90) arrives as BGR


@pytest.mark.parametrize("faces,seen", [
    ([{"box": (50, 120, 130, 40), "name": None}, {"box": (50, 230, 130, 150), "name": None}], 2),    # two faces: which is theirs is unknown
    ([{"box": (100, 110, 108, 100), "name": None}], 1),                                              # a tiny face in a scene
    (None, None)])                                                                                    # no finder at all
def test_no_single_usable_face_keeps_the_whole_avatar(faces, seen):
    net = Net(png(256))
    env = env_for(net, detect=lambda frame: faces)
    asked("Mia", 2000.0, env=env)
    turn("Mia", "yes", 2030.0, env=env)
    from PIL import Image
    assert Image.open(mia_dir() / "portrait.jpg").size == (256, 256)
    out = [r for r in core.events(core.find_person("Mia"), "portrait") if r["ev"] == "outcome"][-1]
    assert out["outcome"] == "captured" and out["cropped"] is False and out.get("faces_seen") == seen


def test_a_finder_that_crashes_keeps_the_whole_avatar():
    def boom(frame):
        raise RuntimeError("backend")
    env = env_for(Net(png(256)), detect=boom)
    asked("Mia", 2000.0, env=env)
    turn("Mia", "yes", 2030.0, env=env)
    assert (mia_dir() / "portrait.jpg").is_file()


def test_a_big_avatar_is_scaled_down_to_the_portrait_size():
    net = Net(png(1024))
    env = env_for(net, detect=lambda frame: [])
    asked("Mia", 2000.0, env=env)
    turn("Mia", "yes", 2030.0, env=env)
    from PIL import Image
    assert max(Image.open(mia_dir() / "portrait.jpg").size) <= pc.MAX_EDGE


# ------------------------------------------------------------------ honest failures: nothing saved

@pytest.mark.parametrize("name,inbox_rows,raw,why", [
    ("default avatar / no url known", [{"author_id": MIA_ID, "text": "hi"}], None, "no avatar of their own"),
    ("url of someone else's account", rows(f"https://cdn.discordapp.com/avatars/{OTHER_ID}/q.png"), None, "no avatar of their own"),
    ("a default avatar url", rows("https://cdn.discordapp.com/embed/avatars/2.png"), None, "no avatar of their own"),
    ("not an image", None, b"<html>nope</html>", "not a readable image"),
    ("empty download", None, b"", "download empty"),
    ("too large", None, b"\0" * (pa.MAX_BYTES + 1), "download empty or too large")],
    ids=["no-url", "other-account", "embed-default", "not-image", "empty", "too-large"])
def test_every_failure_saves_nothing_and_says_so(name, inbox_rows, raw, why):
    net = Net(png() if raw is None else raw)
    env = env_for(net, inbox_rows=inbox_rows)
    asked("Mia", 2000.0, env=env)
    t = turn("Mia", "yes", 2030.0, env=env)
    assert not (mia_dir() / "portrait.jpg").exists()
    out = [r for r in core.events(core.find_person("Mia"), "portrait") if r["ev"] == "outcome"][-1]
    assert out["outcome"] == "no_image_source" and out["success"] is False and why in out["detail"]
    assert "nothing was saved" in t["fact"]


def test_a_download_error_is_reported_not_raised():
    def boom(url, timeout):
        raise OSError("down")
    env = {"avatar": pa.make_fetcher(inbox=lambda: rows(), opener=boom)}
    asked("Mia", 2000.0, env=env)
    turn("Mia", "yes", 2030.0, env=env)
    out = [r for r in core.events(core.find_person("Mia"), "portrait") if r["ev"] == "outcome"][-1]
    assert out["outcome"] == "no_image_source" and "download failed" in out["detail"]


def test_a_person_with_no_discord_account_on_record_gets_nothing_fetched():
    net = Net()
    env = env_for(net)
    asked("Sam", 2000.0, env=env, question="Sam, may I keep a photo of you? Only if you want.")
    turn("Sam", "yes", 2030.0, env=env)
    assert net.urls == []


def test_a_linked_discord_account_counts_as_the_same_person():
    net = Net()
    rs = rows(f"https://cdn.discordapp.com/avatars/55555/lnk.png", uid="55555")
    env = env_for(net, inbox_rows=rs, detect=lambda f: [])
    asked("Mia", 2000.0, env=env)
    turn("Mia", "yes", 2030.0, env=env)
    assert net.urls == ["https://cdn.discordapp.com/avatars/55555/lnk.png"]


def test_withdrawal_deletes_the_avatar_portrait_too():
    env = env_for(Net(), detect=lambda f: [])
    asked("Mia", 2000.0, env=env)
    turn("Mia", "yes", 2030.0, env=env)
    assert (mia_dir() / "portrait.jpg").is_file()
    turn("Mia", "please delete my photo", 2100.0, env=env)
    assert not (mia_dir() / "portrait.jpg").exists()


# ------------------------------------------------------------------ the switch and the bridge side

def test_the_avatar_source_exists_only_with_its_switch(monkeypatch):
    monkeypatch.delenv(pa.SWITCH, raising=False)
    assert "avatar" not in pc.app_env(types.SimpleNamespace(brain=None))
    monkeypatch.setenv(pa.SWITCH, "1")
    assert callable(pc.app_env(types.SimpleNamespace(brain=None))["avatar"])


def test_without_the_avatar_source_a_discord_yes_is_still_honest(monkeypatch):
    monkeypatch.delenv(pa.SWITCH, raising=False)
    asked("Mia", 2000.0, env={})
    t = turn("Mia", "yes", 2030.0, env={})
    assert not (mia_dir() / "portrait.jpg").exists() and "no picture source" in t["fact"]


class _Asset:
    def __init__(self, url):
        self.url = url

    def replace(self, **kw):
        assert kw == {"size": 256, "format": "png"}
        return self.url


def _author(uid=MIA_ID, avatar="h", url=URL_CLEAN, guild_avatar=None):
    return types.SimpleNamespace(id=int(uid), avatar=avatar, guild_avatar=guild_avatar, display_avatar=_Asset(url),
                                 display_name="Mia", name="mia", bot=False)


def test_bridge_gives_a_url_only_with_the_switch_and_a_real_avatar(monkeypatch):
    assert pa.bridge_avatar_url(_author()) == URL_CLEAN
    assert pa.bridge_avatar_url(_author(avatar=None)) == ""                      # default avatar
    assert pa.bridge_avatar_url(_author(avatar=None, guild_avatar="g", url=URL_CLEAN)) == URL_CLEAN
    assert pa.bridge_avatar_url(_author(url=f"https://cdn.discordapp.com/avatars/{OTHER_ID}/q.png")) == ""
    assert pa.bridge_avatar_url(types.SimpleNamespace(id=1)) == ""
    monkeypatch.setenv(pa.SWITCH, "0")
    assert pa.bridge_avatar_url(_author()) == ""


def _fake_message(author):
    channel = type("TextChannel", (), {})()
    channel.name, channel.id, channel.guild = "general", 777, types.SimpleNamespace(id=999)
    return types.SimpleNamespace(author=author, channel=channel, content="hello", id=5, mentions=[], reference=None, created_at=None,
                                 guild=channel.guild)


def test_the_bridge_row_carries_the_url_with_the_switch_and_is_unchanged_without(monkeypatch):
    import astra_discord as ad
    row = ad.row_from(_fake_message(_author()), 1, ["general"])
    assert row and row["avatar_url"] == URL_CLEAN and row["author_id"] == MIA_ID
    monkeypatch.delenv(pa.SWITCH, raising=False)
    row = ad.row_from(_fake_message(_author()), 1, ["general"])
    assert row and "avatar_url" not in row


def test_a_mirrored_row_with_the_url_survives_the_inbox_round_trip(tmp_path, monkeypatch):
    import astra_discord as ad
    import discord_state as ds
    monkeypatch.setattr(ds, "DIR", str(tmp_path / "discord"))
    os.makedirs(ds.DIR, exist_ok=True)
    row = ad.row_from(_fake_message(_author()), 1, ["general"])
    ds.append_inbox(row)
    got = ds.inbox()
    assert got and got[-1]["avatar_url"] == URL_CLEAN
    assert pa.newest_avatar_url([MIA_ID], got) == URL_CLEAN