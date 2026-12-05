"""ASTRA_PEOPLE_FOLDERS / ASTRA_DISCORD_REACTION_PERCEPTS (Wren, 21 Oct 2026; package 20261021-people-folders).

Scratch dirs only (tmp_path). Her live people.json is only ever COPIED (read) into tmp for the real-data test;
nothing here writes her book, her Discord mirror, her values or C:\\Astra\\people."""
import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import people_folders as pf  # noqa: E402
import discord_state as ds  # noqa: E402

MSG_ME = "I think I handled that badly, sorry."
MSG_THING = "Pineapple on pizza is a crime."


def _book():
    return {
        "Alex": {"name": "Alex", "person_id": "11111111-aaaa-4bbb-8ccc-000000000001", "first_met": 1790000000,
                 "aliases": ["Al"], "platform_ids": {}, "last_spoke": 1790000100,
                 "facts": [{"text": "Alex loves sea swimming.", "source": "conversation", "at": 1790000001},
                           {"text": "Alex enjoys board games.", "category": "like", "source": "conversation", "at": 1790000002},
                           {"text": "Alex dislikes loud bars.", "source": "conversation", "at": 1790000003},
                           {"text": "Alex laughs at puns.", "source": "conversation", "at": 1790000004},
                           {"text": "Alex has a dog.", "category": "relation", "source": "conversation", "at": 1790000005},
                           {"text": "old fact", "source": "conversation", "at": 1, "superseded_at": 2}]},
        "Al (discord)": {"name": "Al (discord)", "kind": "discord", "platform_ids": {"discord": "900000000000000001"},
                         "same_as": "Alex", "facts": []},
        "Blake": {"name": "Blake", "person_id": "22222222-aaaa-4bbb-8ccc-000000000002", "kind": "agent", "facts": []},
        "Old Blake": {"name": "Old Blake", "renamed_to": "Blake", "kind": "agent"},
        "Astra": {"name": "Astra", "kind": "self", "person_id": "33333333-aaaa-4bbb-8ccc-000000000003",
                  "facts": [{"text": "I like painting.", "source": "self", "at": 3}]},
        "the easel": {"name": "the easel", "kind": "system", "facts": []},
        "NoId": {"name": "NoId", "facts": [{"text": "NoId likes tea.", "source": "x", "at": 4}]},
    }


@pytest.fixture()
def env(tmp_path, monkeypatch):
    store = tmp_path / "people.json"
    store.write_text(json.dumps(_book(), indent=2), encoding="utf-8")
    monkeypatch.setenv("ASTRA_PEOPLE_STORE", str(store))
    monkeypatch.setenv("ASTRA_PEOPLE_DIR", str(tmp_path / "people"))
    monkeypatch.setenv("ASTRA_REACTIONS_INBOX", str(tmp_path / "discord" / "reactions_in.jsonl"))
    monkeypatch.setenv("ASTRA_HUMOUR_LEDGER", str(tmp_path / "humour_ledger.jsonl"))
    monkeypatch.setenv("ASTRA_VALUES_TRUSTED", "Jasper,Wren")
    monkeypatch.setattr(ds, "DIR", str(tmp_path / "discord"))
    monkeypatch.setattr(ds, "_cfg", lambda key, default: default)
    monkeypatch.setenv("ASTRA_DISCORD", "1")
    for k in ("ASTRA_PEOPLE_FOLDERS", "ASTRA_DISCORD_REACTION_PERCEPTS"):
        monkeypatch.delenv(k, raising=False)
    return tmp_path


def _sent(oid, sent_id, text, kind="reply"):
    ds._append_jsonl(ds._p("outbox.jsonl"), {"oid": oid, "kind": kind, "target": "1", "channel": "general",
                                             "channel_id": "777", "guild_id": "555", "text": text,
                                             "ts": time.time(), "status": "sent", "sent_id": sent_id})


def _alex_dir(tmp):
    return tmp / "people" / "11111111-aaaa-4bbb-8ccc-000000000001"


# ------------------------------------------------------------------ generation

def test_plan_folds_aliases_and_keeps_me_out(env):
    p = pf.plan(_book())
    names = {s["key"] for s in p.values()}
    assert names == {"Alex", "Blake", "NoId"}
    assert p["11111111-aaaa-4bbb-8ccc-000000000001"]["others"] == ["Al (discord)"]
    assert p["22222222-aaaa-4bbb-8ccc-000000000002"]["others"] == ["Old Blake"]
    assert "33333333-aaaa-4bbb-8ccc-000000000003" not in p           # my self
    assert all("easel" not in s["key"] for s in p.values())          # a part of me


def test_shelves_and_notes_kept(env):
    pf.build_all(pf.load_store())
    d = _alex_dir(env)
    assert "sea swimming" in (d / "loves.md").read_text(encoding="utf-8")
    assert "board games" in (d / "likes.md").read_text(encoding="utf-8")
    assert "loud bars" in (d / "dislikes.md").read_text(encoding="utf-8")
    assert "puns" in (d / "funny.md").read_text(encoding="utf-8")
    assert "has a dog" in (d / "facts.md").read_text(encoding="utf-8")
    assert "old fact" not in "".join(p.read_text(encoding="utf-8") for p in d.glob("*.md"))
    prof = (d / "profile.md").read_text(encoding="utf-8")
    assert "Al (discord)" in prof and "900000000000000001" in prof
    (d / "notes.md").write_text("# mine\nkeep me\n", encoding="utf-8")
    res = pf.build_all(pf.load_store())
    assert (d / "notes.md").read_text(encoding="utf-8") == "# mine\nkeep me\n"
    assert res["written"] == []                                      # nothing changed -> nothing written


def test_build_never_writes_the_store(env):
    store = env / "people.json"
    before = hashlib.sha256(store.read_bytes()).hexdigest()
    pf.build_all(pf.load_store())
    assert hashlib.sha256(store.read_bytes()).hexdigest() == before


def test_id_stable_across_rename_and_fallback_id_fixed(env):
    book = _book()
    fid = pf.folder_id("Alex", book["Alex"])
    # what people.rename_primary does: key moves, old key becomes a stub
    e = book.pop("Alex")
    e["name"] = "Alexandra"
    book["Alexandra"] = e
    book["Alex"] = {"name": "Alex", "same_as": "Alexandra"}
    book["Al (discord)"]["same_as"] = "Alexandra"
    p = pf.plan(book)
    assert p[fid]["key"] == "Alexandra"
    assert pf.folder_id("NoId", book["NoId"]) == pf.folder_id("NoId", _book()["NoId"]) == \
        "key-" + hashlib.sha1(b"NoId").hexdigest()[:12]


def test_volatile_times_do_not_rewrite(env):
    pf.build_all(pf.load_store())
    book = pf.load_store()
    book["Alex"]["last_spoke"] = time.time()
    book["Alex"]["last_seen"] = time.time()
    assert pf.build_all(book)["written"] == []


def test_check_detects_drift_and_orphans(env, monkeypatch):
    tool = os.path.join(HERE, "wren_people_folders.py")
    if not os.path.exists(tool):
        pytest.skip("generator is installed in wren_tools, not beside her modules")
    monkeypatch.setenv("ASTRA_ROOT", HERE)
    run = lambda *a: subprocess.run([sys.executable, tool, *a], capture_output=True, text=True, env=os.environ.copy())
    assert run().returncode == 0
    assert run("--check").returncode == 0
    d = _alex_dir(env)
    (d / "likes.md").write_text("hand edit\n", encoding="utf-8")
    os.makedirs(env / "people" / "deadbeef-gone", exist_ok=True)
    r = run("--check")
    assert r.returncode == 1 and "DRIFT" in r.stdout and "ORPHAN deadbeef-gone" in r.stdout
    assert (env / "people" / "deadbeef-gone").is_dir()               # reported, never deleted


def test_real_data_copy(env, monkeypatch):
    src = os.environ.get("ASTRA_PEOPLE_REAL_COPY") or os.path.join(HERE, "people.json")
    if not os.path.exists(src):
        pytest.skip("no people.json to copy")
    shutil.copy(src, env / "people.json")                            # a copy: her book is only read
    book = pf.load_store()
    res = pf.build_all(book)
    p = res["plan"]
    assert p, "no people planned"
    for fid, slot in p.items():
        e = book[slot["key"]]
        assert pf.is_person(slot["key"], e)
        if e.get("person_id"):
            assert fid == e["person_id"]
    for k, e in book.items():
        if isinstance(e, dict) and str(e.get("kind")) in ("self", "system"):
            assert pf.folder_id(k, e) not in p
    assert pf.build_all(book)["written"] == []


# ------------------------------------------------------------------ loader

def test_loader_off_is_empty_and_on_is_capped(env, monkeypatch):
    pf.build_all(pf.load_store())
    assert pf.person_block("Alex") == ""
    monkeypatch.setenv("ASTRA_PEOPLE_FOLDERS", "1")
    b = pf.person_block("Alex")
    assert b.startswith("From my folder on Alex") and "sea swimming" in b and len(b) <= 600
    assert len(pf.person_block("Alex", chars=120)) <= 120
    assert pf.person_block("Al") .startswith("From my folder on Alex")   # an alias reaches the main person
    assert pf.person_block("Astra") == "" and pf.person_block("the easel") == ""
    assert "Blake" not in b and "board games" in b


def test_loader_is_room_scoped_on_discord(env, monkeypatch):
    import dialogue_context as dc
    book = pf.load_store()
    book["Alex"]["facts"].append({"text": "Alex likes the room fact.", "source": "discord", "at": 1790000009,
                                  "dialogue_context": {"kind": "discord", "x": 1}, "dialogue_scope": "discord:x"})
    (env / "people.json").write_text(json.dumps(book), encoding="utf-8")
    pf.build_all(book)
    monkeypatch.setenv("ASTRA_PEOPLE_FOLDERS", "1")
    monkeypatch.setattr(dc, "is_discord", lambda: True)
    monkeypatch.setattr(dc, "visible", lambda row, context=None: row.get("dialogue_scope") == "discord:x")
    b = pf.person_block("Alex")
    assert "room fact" in b and "sea swimming" not in b


def test_people_save_hook(env, monkeypatch):
    import people
    monkeypatch.setattr(people, "STATE_PATH", str(env / "people.json"))
    people._save(_book())
    assert not (env / "people").exists()                             # switch off: exactly as before
    monkeypatch.setenv("ASTRA_PEOPLE_FOLDERS", "1")
    people._save(_book())
    assert (_alex_dir(env) / "loves.md").exists()
    monkeypatch.setattr(pf, "build_all", lambda *a, **k: (_ for _ in ()).throw(OSError("disk")))
    people._save(_book())                                            # a folder failure never fails the save


# ------------------------------------------------------------------ reactions from the bridge

def test_note_reaction_filters_and_caps(env, monkeypatch):
    _sent("o1", "5001", MSG_THING)
    row = {"user_id": "900000000000000001", "message_id": "5001", "emoji": "😂", "channel_id": "777"}
    assert ds.note_reaction(row, "999") == "off"
    monkeypatch.setenv("ASTRA_DISCORD_REACTION_PERCEPTS", "1")
    assert ds.note_reaction(dict(row, user_id="999"), "999") == "mine"          # my own reaction
    assert ds.note_reaction(dict(row, message_id="6000"), "999") == "not_mine"  # not a message of mine
    assert ds.note_reaction(dict(row, emoji="hello"), "999") == "bad_emoji"
    assert ds.note_reaction(row, "999") == "kept"
    assert ds.note_reaction(row, "999") == "duplicate"
    monkeypatch.setenv("ASTRA_DISCORD_REACTION_PERCEPTS_PER_PERSON_HOUR", "2")
    assert ds.note_reaction(dict(row, emoji="👍"), "999") == "kept"
    assert ds.note_reaction(dict(row, emoji="🔥"), "999") == "cap"
    kept = [json.loads(l) for l in open(ds._p("reactions_in.jsonl"), encoding="utf-8")]
    assert len(kept) == 2 and kept[0]["my_text"] == MSG_THING
    assert not os.path.exists(ds._p("inbox.jsonl"))                            # never a message / turn


def test_bridge_handler_only_when_switched(env, monkeypatch):
    import astra_discord as ad
    _sent("o1", "5001", MSG_THING)
    monkeypatch.setenv("ASTRA_DISCORD_REACTION_PERCEPTS", "1")

    class P:
        user_id, message_id, emoji, channel_id, guild_id, member = 900000000000000001, 5001, "❤️", 777, 555, None

    class U:
        id = 999
    assert asyncio.run(ad.handle_reaction(P(), U())) == "kept"
    src = open(ad.__file__, encoding="utf-8").read()
    assert "if ds.reaction_percepts_on():" in src and "async def on_raw_reaction_add" in src


def _react(env, monkeypatch, emoji, text, sent_id):
    _sent("o" + sent_id, sent_id, text)
    monkeypatch.setenv("ASTRA_DISCORD_REACTION_PERCEPTS", "1")
    assert ds.note_reaction({"user_id": "900000000000000001", "message_id": sent_id, "emoji": emoji}, "999") == "kept"


def test_positive_goes_to_shelves_freely(env, monkeypatch):
    monkeypatch.setenv("ASTRA_PEOPLE_FOLDERS", "1")
    pf.build_all(pf.load_store())
    _react(env, monkeypatch, "😂", "I tried to paint a cat and it became a potato.", "7001")
    _react(env, monkeypatch, "❤️", "I missed you today.", "7002")
    assert pf.ingest_reactions() == 2
    d = _alex_dir(env)
    assert "potato" in (d / "funny.md").read_text(encoding="utf-8")
    assert "missed you" in (d / "loves.md").read_text(encoding="utf-8")
    assert not (d / "held.jsonl").exists()
    assert pf.ingest_reactions() == 0                                # once each
    b = pf.person_block("Alex")
    assert b.count("New reactions to my messages") == 1 and "nothing to answer" in b
    assert "New reactions" not in pf.person_block("Alex")            # shown once


def test_negative_about_a_thing_goes_to_dislikes(env, monkeypatch):
    monkeypatch.setenv("ASTRA_PEOPLE_FOLDERS", "1")
    pf.build_all(pf.load_store())
    _react(env, monkeypatch, "👎", MSG_THING, "7101")
    pf.ingest_reactions()
    d = _alex_dir(env)
    dl = (d / "dislikes.md").read_text(encoding="utf-8")
    assert "doesn't like \"Pineapple on pizza is a crime.\"" in dl and "👎" in dl
    assert not (d / "held.jsonl").exists()


def test_negative_about_me_is_held_neutral_and_never_reaches_values(env, monkeypatch):
    import value_evidence as ve
    monkeypatch.setattr(ve, "JSON_PATH", str(env / "values_evidence.json"))
    monkeypatch.setattr(ve, "_write", lambda *a, **k: pytest.fail("values store written"))
    monkeypatch.setenv("ASTRA_PEOPLE_FOLDERS", "1")
    pf.build_all(pf.load_store())
    _react(env, monkeypatch, "😠", MSG_ME, "7201")
    _react(env, monkeypatch, "👎", "", "7202")                       # unknown text: ambiguous -> held
    pf.ingest_reactions()
    d = _alex_dir(env)
    assert "handled that badly" not in (d / "dislikes.md").read_text(encoding="utf-8")
    facts = (d / "facts.md").read_text(encoding="utf-8")
    assert "reacted 😠 to my message" in facts and "held: may be about me" in facts
    held = [json.loads(l) for l in open(d / "held.jsonl", encoding="utf-8")]
    assert len(held) == 2 and all(h["event"] == "held" for h in held)
    b = pf.person_block("Alex")
    assert "doesn't like: " not in b or "badly" not in b.split("doesn't like: ")[1]
    rid = [v for v in pf.reaction_view(str(d)) if "badly" in v["my_text"]][0]["rid"]
    assert pf.confirm("r:" + rid[:8], "Alex")["ok"] is False         # not trusted
    assert pf.reclassify("r:" + rid[:8], "thing", "Alex")["ok"] is False
    assert pf.confirm("r:" + rid[:8], "Jasper")["ok"] is True
    assert "Jasper confirmed it was about what I did" in (d / "facts.md").read_text(encoding="utf-8")
    assert len(open(d / "held.jsonl", encoding="utf-8").read().splitlines()) == 3   # appended, never shrunk
    assert not (env / "values_evidence.json").exists()


def test_she_can_reclassify_a_held_one(env, monkeypatch):
    monkeypatch.setenv("ASTRA_PEOPLE_FOLDERS", "1")
    pf.build_all(pf.load_store())
    _react(env, monkeypatch, "🙄", "My favourite topic: you and I talking about tax law.", "7301")
    pf.ingest_reactions()
    d = _alex_dir(env)
    rid = pf.reaction_view(str(d))[0]["rid"]
    assert pf.reaction_view(str(d))[0]["status"] == "held"
    assert pf.reclassify("r:" + rid[:8], "thing", "Astra") == {"ok": True, "rid": "r:" + rid[:8], "as": "thing", "by": "Astra"}
    assert "tax law" in (d / "dislikes.md").read_text(encoding="utf-8")
    assert pf.reclassify("r:" + rid[:8], "me", "Wren")["ok"] is True
    assert "tax law" not in (d / "dislikes.md").read_text(encoding="utf-8")


def test_unknown_reactor_is_not_created(env, monkeypatch):
    monkeypatch.setenv("ASTRA_PEOPLE_FOLDERS", "1")
    _sent("o1", "5001", MSG_THING)
    monkeypatch.setenv("ASTRA_DISCORD_REACTION_PERCEPTS", "1")
    ds.note_reaction({"user_id": "900000000000000777", "message_id": "5001", "emoji": "👍"}, "999")
    before = (env / "people.json").read_text(encoding="utf-8")
    assert pf.ingest_reactions() == 0
    assert (env / "people.json").read_text(encoding="utf-8") == before
    assert (env / "people" / "_unplaced_reactions.jsonl").exists()


def test_classifier_rule_is_plain():
    assert pf.negative_target(MSG_THING) == "thing"
    assert pf.negative_target(MSG_ME) == "me"
    assert pf.negative_target("Do you like jazz?") == "me"
    assert pf.negative_target("") == "me"
    assert pf.polarity("<:placeholder_name:123456789012345678>") == ("neutral", "")
    assert pf.polarity("🤣")[1] == "funny" and pf.polarity("💜")[1] == "loves" and pf.polarity("👏")[1] == "likes"


# ------------------------------------------------------------------ switches off = old behaviour

def _src(name):
    return open(os.path.join(HERE, name), encoding="utf-8").read()


def test_memory_agent_schema_unchanged_when_off():
    code = ("import os,sys;sys.path.insert(0,%r);os.environ.pop('ASTRA_PEOPLE_FOLDERS',None);"
            "import memory_agent as m;print(sorted(s['function']['name'] for s in m.SCHEMA))") % HERE
    off = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=HERE)
    on = subprocess.run([sys.executable, "-c", code.replace("os.environ.pop('ASTRA_PEOPLE_FOLDERS',None)",
                                                            "os.environ.__setitem__('ASTRA_PEOPLE_FOLDERS','1')")],
                        capture_output=True, text=True, cwd=HERE)
    if off.returncode or on.returncode:
        pytest.skip("memory_agent not importable here: " + (off.stderr or on.stderr)[-200:])
    assert "reclassify_reaction" not in off.stdout and "reclassify_reaction" in on.stdout


def test_brain_examples_and_folder_line_switched():
    s = _src("brain.py")
    assert "e.g. Liam" in s and '"person": "<their name>"' in s      # old text kept for switch off
    i = s.index('"person": "<their name>"')
    assert 'ASTRA_DISCORD_NEUTRAL_EXAMPLES' in s[i - 400:i + 400]
    assert s.count("self._person_folder_line(_who)") == 2


def test_brain_person_folder_line_off(monkeypatch):
    try:
        import brain
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"brain not importable here: {exc}")
    cls = next(v for v in vars(brain).values() if isinstance(v, type) and hasattr(v, "_person_folder_line"))
    monkeypatch.delenv("ASTRA_PEOPLE_FOLDERS", raising=False)
    assert cls._person_folder_line("Alex") == ""


def test_scratch_book_save_never_touches_folders(env, monkeypatch):
    import people
    monkeypatch.setenv("ASTRA_PEOPLE_FOLDERS", "1")
    monkeypatch.setattr(people, "STATE_PATH", str(env / "elsewhere.json"))   # not my book
    people._save(_book())
    assert not (env / "people").exists()


# ------------------------------------------------------------------ the shelf classifier (Jasper 13:22)

C = pf.classify_text


def test_classifier_negation():
    assert C("Alex doesn't love crowds.", names=["Alex"]) == "facts"          # not loves, not a guessed dislike
    assert C("Alex does not like loud bars.", names=["Alex"]) == "dislikes"
    assert C("He never enjoys queues.", names=["Alex"]) == "dislikes"
    assert C("Alex is not a fan of jazz.", names=["Alex"]) == "dislikes"
    assert C("Alex can't stand rain.", names=["Alex"]) == "dislikes"


def test_classifier_subject_must_be_the_person():
    assert C("I love the Koch curve.", names=["Alex"]) == "facts"             # me, not them
    assert C("He noted you enjoy hearing his own voice.", names=["Alex"]) == "facts"
    assert C("His tone balances warmth but also enjoys teasing.", names=["Alex"]) == "facts"
    assert C("Morgan loves chess.", names=["Alex"]) == "facts"                # someone else
    assert C("Alex loves chess.", names=["Alex"]) == "loves"
    assert C("Al loves chess.", names=["Alex", "Al"]) == "loves"              # an alias is them


def test_classifier_values_traits_and_treatment_are_facts():
    assert C("**Alex values warmth and emotional support**--he said \"a loving environment\".", names=["Alex"]) == "facts"
    assert C("**Preference for simplicity and directness**: kept it light.", names=["Alex"]) == "facts"
    assert C("**Prefers gentle, reflective language**: frames questions poetically.", names=["Alex"]) == "facts"
    assert C("**Playful persistence**: Alex repeatedly joked (\"lol\").", names=["Alex"]) == "facts"
    assert C("They're the kind of person who turns routines into playful rituals.", names=["Alex"]) == "facts"
    assert C("Alex frames questions as playful prompts.", names=["Alex"]) == "facts"


def test_classifier_shelves_and_categories():
    assert C("**Prefers playful logic challenges**: enjoys puzzles.", names=["Alex"]) == "likes"
    assert C("Alex seems to enjoy sarcastic or ironic exchanges.", names=["Alex"]) == "funny"
    assert C("He occasionally humorously tests boundaries.", names=["Alex"]) == "funny"
    assert C("Alex finds puns really funny.", names=["Alex"]) == "funny"
    assert C("Alex is interested in astronomy.", names=["Alex"]) == "likes"
    assert C("Alex enjoys anime; their favourite is Witch Hat Atelier.", "like", ["Alex"]) == "loves"
    assert C("Alex enjoys anime.", "like", ["Alex"]) == "likes"
    assert C("Alex is annoyed by nothing in particular.", "like", ["Alex"]) == "likes"  # the category wins
    assert C("Gave me head pats.", "event", ["Alex"]) == "facts"
    assert C("Alex loves sea swimming.", "relation", ["Alex"]) == "facts"


def test_override_is_respected_and_kept(env, monkeypatch):
    tool = os.path.join(HERE, "wren_people_folders.py")
    pf.build_all(pf.load_store())
    d = _alex_dir(env)
    row = [json.loads(l) for l in open(d / "facts.jsonl", encoding="utf-8") if "has a dog" in l][0]
    assert row["shelf"] == "facts"
    assert pf.set_shelf("Alex", row["fact"], "loves", "Morgan")["ok"] is False   # not trusted
    assert pf.set_shelf("Alex", row["fact"], "nonsense", "Jasper")["ok"] is False
    assert pf.set_shelf("Alex", row["fact"], "loves", "Jasper")["ok"] is True
    assert "has a dog" in (d / "loves.md").read_text(encoding="utf-8")
    assert "has a dog" not in (d / "facts.md").read_text(encoding="utf-8")
    before = (d / "shelf_overrides.json").read_text(encoding="utf-8")
    pf.build_all(pf.load_store())                                            # a rebuild keeps the move ...
    assert "has a dog" in (d / "loves.md").read_text(encoding="utf-8")
    assert (d / "shelf_overrides.json").read_text(encoding="utf-8") == before   # ... and never rewrites the file
    assert pf.set_shelf("Alex", row["fact"], "likes", "Astra")["ok"] is True     # she can move it too; history kept
    assert len(json.loads((d / "shelf_overrides.json").read_text(encoding="utf-8"))["moves"]) == 2
    if os.path.exists(tool):
        monkeypatch.setenv("ASTRA_ROOT", HERE)
        r = subprocess.run([sys.executable, tool, "--check"], capture_output=True, text=True, env=os.environ.copy())
        assert r.returncode == 0, r.stdout                                    # --check respects the override
