"""ASTRA_WEB_REACTIONS (Wren, 21 Oct 2026; package 20261021-web-reactions): emoji reactions in her browser chat.

Scratch dirs only (tmp_path): nothing here touches her chat log, her people book, C:\\Astra\\people or her values."""
import ast
import collections
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import types

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import web_reactions as wr  # noqa: E402
import people_folders as pf  # noqa: E402

HEART, LAUGH, UP, DOWN, ANGRY = "\u2764\ufe0f", "\U0001F602", "\U0001F44D", "\U0001F44E", "\U0001F620"
JASPER_ID = "aaaaaaaa-1111-4222-8333-000000000001"


def _src(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as fh:
        return fh.read()


def _book():
    return {"Jasper": {"name": "Jasper", "person_id": JASPER_ID, "aliases": ["Jaspie"], "platform_ids": {},
                       "facts": [{"text": "Jasper loves Witch Hat Atelier.", "source": "conversation", "at": 1790000001}]},
            "Astra": {"name": "Astra", "kind": "self", "facts": []}}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    store = tmp_path / "people.json"
    store.write_text(json.dumps(_book(), indent=2), encoding="utf-8")
    monkeypatch.setenv("ASTRA_PEOPLE_STORE", str(store))
    monkeypatch.setenv("ASTRA_PEOPLE_DIR", str(tmp_path / "people"))
    monkeypatch.setenv("ASTRA_REACTIONS_INBOX", str(tmp_path / "discord" / "reactions_in.jsonl"))
    monkeypatch.setenv("ASTRA_HUMOUR_LEDGER", str(tmp_path / "humour_ledger.jsonl"))
    monkeypatch.setenv("ASTRA_VALUES_TRUSTED", "Jasper,Wren")
    monkeypatch.setenv("ASTRA_WEB_CHAT_DIR", str(tmp_path / "web_chat"))
    monkeypatch.setenv("ASTRA_OWNER_NAMES", "Jasper,Jaspie")
    monkeypatch.setenv("ASTRA_WEB_REACT_SETTLE_S", "0")
    for k in ("ASTRA_WEB_REACTIONS", "ASTRA_PEOPLE_FOLDERS", "ASTRA_DISCORD_REACTION_PERCEPTS",
              "ASTRA_WEB_REACT_MAX_PER_HOUR", "ASTRA_WEB_REACT_HIS_MAX_PER_HOUR"):
        monkeypatch.delenv(k, raising=False)
    wr.reset_cache()
    wr.set_push(None)
    yield tmp_path
    wr.reset_cache()
    wr.set_push(None)


def _on(monkeypatch):
    monkeypatch.setenv("ASTRA_WEB_REACTIONS", "1")


def _jdir(tmp):
    return tmp / "people" / JASPER_ID


# ------------------------------------------------------------------ ids

def test_ids_are_stable_and_survive_a_restart(env, monkeypatch):
    _on(monkeypatch)
    a = wr.register("astra", "Hello there.", None)
    b = wr.register("user", "hi", "Jasper")
    assert a != b and a.startswith("m") and len(a) == 11
    wr.reset_cache()                                               # a restart: read back from messages.jsonl
    assert wr.message(a)["text"] == "Hello there." and wr.message(b)["speaker"] == "Jasper"


def test_stamp_reuses_the_recorded_id_once_and_mints_for_a_shown_only_line(env, monkeypatch):
    _on(monkeypatch)
    a = wr.register("astra", "Same words.", None)
    b = wr.register("astra", "Same words.", None)
    s1 = wr.stamp({"sender": "astra", "text": "Same words."})
    s2 = wr.stamp({"sender": "astra", "text": "Same words."})
    assert {s1["id"], s2["id"]} == {a, b} and s1["reactions"] == []
    s3 = wr.stamp({"sender": "user", "text": "[easel] what now?"})  # pushed but never recorded
    assert s3["id"] not in (a, b) and wr.message(s3["id"])["text"] == "[easel] what now?"
    keep = {"sender": "user", "text": "x", "id": "m0123456789"}
    assert wr.stamp(keep) == keep                                  # an id already there is left alone


# ------------------------------------------------------------------ his side

def test_his_reaction_add_remove_validation_and_no_repeat(env, monkeypatch):
    _on(monkeypatch)
    pushed = []
    wr.set_push(lambda t, d: pushed.append((t, d)))
    m = wr.register("astra", "I painted a potato.", None)
    body, st = wr.react_his(m, LAUGH)
    assert st == 200 and body["reactions"] == [{"emoji": LAUGH, "count": 1, "by": ["Jasper"], "mine": True}]
    assert pushed[-1] == ("reaction", {"message_id": m, "reactions": body["reactions"]})
    assert wr.react_his(m, LAUGH)[1] == 409                         # no repeat
    assert wr.react_his(m, "\U0001F602\ufe0f")[1] == 409            # FE0F ignored when comparing
    for bad in ("", "ab", "<b>x</b>", "<:blob:123456789012345678>", UP + UP, "\U0001F602 hi"):
        assert wr.react_his(m, bad)[1] == 400, bad
    assert wr.react_his("m0000000000", UP)[1] == 404
    assert wr.react_his(m, UP, remove=True)[1] == 409               # not his to take back
    body, st = wr.react_his(m, LAUGH, remove=True)
    assert st == 200 and body["reactions"] == []
    wr.reset_cache()
    assert wr.chips(m) == []                                         # the take-back persisted
    assert wr.react_his(m, LAUGH)[1] == 200                          # and he may add it again


def test_his_hourly_cap(env, monkeypatch):
    _on(monkeypatch)
    monkeypatch.setenv("ASTRA_WEB_REACT_HIS_MAX_PER_HOUR", "2")
    m = wr.register("astra", "x", None)
    assert wr.react_his(m, UP)[1] == 200 and wr.react_his(m, HEART)[1] == 200
    assert wr.react_his(m, LAUGH)[1] == 429


# ------------------------------------------------------------------ her side

def test_her_reaction_rules(env, monkeypatch):
    assert "switched off" in wr.react_hers("", UP)                   # off: nothing
    _on(monkeypatch)
    monkeypatch.setenv("ASTRA_WEB_REACT_MAX_PER_HOUR", "2")
    mine = wr.register("astra", "My own line.", None)
    his = wr.register("user", "Look at this pony.", "Jasper")
    assert "Recent ones" in wr.react_hers("m9999999999", UP)
    assert "my own message" in wr.react_hers(mine, UP)
    assert "not a single emoji" in wr.react_hers(his, "<:x:123456789012345678>")
    out = wr.react_hers("", HEART)                                   # empty id = his latest message
    assert out.startswith("Reacted") and "Jasper's message" in out
    assert "already reacted" in wr.react_hers(his, "\u2764")          # no repeat (FE0F ignored)
    assert wr.react_hers(his, UP).startswith("Reacted")
    assert "cap is 2 an hour" in wr.react_hers(his, LAUGH)
    chips = wr.chips(his)
    assert [c["emoji"] for c in chips] == [HEART, UP] and all(c["by"] == ["Astra"] and not c["mine"] for c in chips)
    # his reaction count does not use her cap and hers does not use his
    assert wr.react_his(his, LAUGH)[1] == 200


def test_her_reaction_refused_in_a_discord_turn(env, monkeypatch):
    _on(monkeypatch)
    his = wr.register("user", "hi", "Jasper")
    monkeypatch.setitem(sys.modules, "dialogue_context", types.SimpleNamespace(is_discord=lambda: True))
    assert "discord_react" in wr.react_hers(his, UP) and wr.chips(his) == []


# ------------------------------------------------------------------ his reactions, to her

def test_fresh_line_once_and_only_his_on_her_lines_after_settling(env, monkeypatch):
    _on(monkeypatch)
    monkeypatch.setenv("ASTRA_WEB_REACT_SETTLE_S", "3600")
    mine = wr.register("astra", "I tried to paint a cat and it became a potato.", None)
    his = wr.register("user", "lol", "Jasper")
    wr.react_his(mine, LAUGH)
    wr.react_his(his, UP)                                             # his own line: never a fact about her
    wr.react_hers(his, HEART)                                         # hers: never told back to her
    assert wr.fresh_line() == "" and wr.inbox_rows() == []            # not settled yet
    monkeypatch.setenv("ASTRA_WEB_REACT_SETTLE_S", "0")
    line = wr.fresh_line()
    assert line == ('In my browser chat (facts; nothing to answer): Jasper reacted ' + LAUGH
                    + ' to my message "I tried to paint a cat and it became a potato.".')
    assert wr.fresh_line() == ""                                      # once each
    rows = wr.inbox_rows()
    assert len(rows) == 1 and rows[0]["person"] == "Jasper" and rows[0]["via"] == "web" and rows[0]["rid"].startswith("w")


def test_taken_back_before_settling_is_never_told_or_filed(env, monkeypatch):
    _on(monkeypatch)
    monkeypatch.setenv("ASTRA_WEB_REACT_SETTLE_S", "3600")
    mine = wr.register("astra", "x", None)
    wr.react_his(mine, DOWN)
    wr.react_his(mine, DOWN, remove=True)
    monkeypatch.setenv("ASTRA_WEB_REACT_SETTLE_S", "0")
    assert wr.fresh_line() == "" and wr.inbox_rows() == []


def test_filed_into_his_folder_by_the_discord_rules(env, monkeypatch):
    import value_evidence as ve
    monkeypatch.setattr(ve, "_write", lambda *a, **k: pytest.fail("values store written"), raising=False)
    _on(monkeypatch)
    monkeypatch.setenv("ASTRA_PEOPLE_FOLDERS", "1")
    pf.build_all(pf.load_store())
    a = wr.register("astra", "I tried to paint a cat and it became a potato.", None)
    b = wr.register("astra", "Pineapple on pizza is a crime.", None)
    c = wr.register("astra", "I think I handled that badly, sorry.", None)
    d = wr.register("astra", "I missed you today.", None)
    for mid, e in ((a, LAUGH), (b, DOWN), (c, ANGRY), (d, HEART)):
        assert wr.react_his(mid, e)[1] == 200
    assert pf.ingest_reactions() == 4                                  # Discord switch off: web rows still file
    assert pf.ingest_reactions() == 0                                  # once each
    j = _jdir(env)
    assert "potato" in (j / "funny.md").read_text(encoding="utf-8")
    assert "missed you" in (j / "loves.md").read_text(encoding="utf-8")
    assert "doesn't like \"Pineapple on pizza is a crime.\"" in (j / "dislikes.md").read_text(encoding="utf-8")
    assert "badly" not in (j / "dislikes.md").read_text(encoding="utf-8")
    held = [json.loads(x) for x in open(j / "held.jsonl", encoding="utf-8")]
    assert len(held) == 1 and held[0]["event"] == "held" and held[0]["as"] == "me"
    assert "held: may be about me" in (j / "facts.md").read_text(encoding="utf-8")
    block = pf.person_block("Jasper")
    assert "New reactions to my messages" not in block                 # told once, by fresh_line, not twice
    assert wr.fresh_line().count("Jasper reacted") == 3                # the newest three


def test_folder_ingest_unchanged_when_web_switch_off(env, monkeypatch):
    monkeypatch.setenv("ASTRA_PEOPLE_FOLDERS", "1")
    pf.build_all(pf.load_store())
    monkeypatch.setenv("ASTRA_WEB_REACTIONS", "1")
    m = wr.register("astra", "I missed you today.", None)
    wr.react_his(m, HEART)
    monkeypatch.delenv("ASTRA_WEB_REACTIONS")
    assert pf.ingest_reactions() == 0                                  # both switches off: the old early return
    assert wr.fresh_line() == "" and wr.inbox_rows() == []


# ------------------------------------------------------------------ the route

@pytest.fixture()
def client(env, monkeypatch):
    flask = pytest.importorskip("flask")
    app = flask.Flask("t")
    app.register_blueprint(wr.blueprint(5000))
    return app.test_client()


def _post(c, body, origin="http://127.0.0.1:5000", addr="127.0.0.1"):
    h = {"Origin": origin} if origin else {}
    return c.post("/api/react", json=body, headers=h, environ_base={"REMOTE_ADDR": addr})


def test_route_rules(client, monkeypatch):
    assert _post(client, {"message_id": "m0000000000", "emoji": UP}).status_code == 404   # off
    _on(monkeypatch)
    m = wr.register("astra", "hello", None)
    r = _post(client, {"message_id": m, "emoji": UP})
    assert r.status_code == 200 and r.get_json()["reactions"][0]["mine"] is True
    assert _post(client, {"message_id": m, "emoji": HEART}, origin="http://evil.example").status_code == 403
    assert _post(client, {"message_id": m, "emoji": HEART}, origin="").status_code == 403    # a script, no Origin
    assert _post(client, {"message_id": m, "emoji": HEART}, addr="192.168.1.9").status_code == 403
    assert _post(client, {"message_id": m, "emoji": "<script>"}).status_code == 400
    assert _post(client, {"message_id": m, "emoji": UP, "remove": True}).get_json()["reactions"] == []
    r = client.post("/api/react", json={"message_id": m, "emoji": HEART},
                    headers={"Referer": "http://localhost:5000/"}, environ_base={"REMOTE_ADDR": "127.0.0.1"})
    assert r.status_code == 200


# ------------------------------------------------------------------ app.py hooks (extracted from the staged file)

def _app_ns(on_):
    tree = ast.parse(_src("app.py"))
    want = {"append_chat", "get_chat_snapshot", "push_event"}
    fns = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in want]
    assert {f.name for f in fns} == want
    sent = []

    class Q:
        def put_nowait(self, ev):
            sent.append(ev)

    ns = {"_WEB_REACTIONS": on_, "_web_reactions": wr, "chat_history": collections.deque(maxlen=50),
          "_chat_lock": threading.Lock(), "_chat_display": lambda t: str(t).strip(),
          "log": types.SimpleNamespace(debug=lambda *a: None, info=lambda *a: None),
          "_event_clients": [Q()], "_event_clients_lock": threading.Lock(), "time": time,
          "queue_module": types.SimpleNamespace(Full=Exception)}
    exec(compile(ast.Module(body=fns, type_ignores=[]), "app.py", "exec"), ns)
    return ns, sent


def test_app_hooks_off_are_the_old_behaviour(env, monkeypatch):
    monkeypatch.setitem(sys.modules, "conversation_log", types.SimpleNamespace(record=lambda *a: None))
    monkeypatch.setitem(sys.modules, "claim_check", types.SimpleNamespace(check=lambda t: []))
    ns, sent = _app_ns(False)
    ns["append_chat"]("astra", "Hello.", None)
    data = {"sender": "astra", "text": "Hello."}
    ns["push_event"]("message", data)
    assert list(ns["chat_history"]) == [{"sender": "astra", "text": "Hello.", "speaker": None, "how_known": None}]
    assert sent[0]["data"] is data and "id" not in data
    assert ns["get_chat_snapshot"](10) == [{"sender": "astra", "text": "Hello.", "speaker": None, "how_known": None}]
    assert not (env / "web_chat").exists()


def test_app_hooks_on_give_the_same_id_to_record_push_and_snapshot(env, monkeypatch):
    _on(monkeypatch)
    monkeypatch.setitem(sys.modules, "conversation_log", types.SimpleNamespace(record=lambda *a: None))
    monkeypatch.setitem(sys.modules, "claim_check", types.SimpleNamespace(check=lambda t: []))
    ns, sent = _app_ns(True)
    ns["append_chat"]("astra", "Hello.", None)
    ns["append_chat"]("user", "Vessel watch ping 1", None, persist=False)        # a ping: no id
    ns["push_event"]("message", {"sender": "astra", "text": "Hello."})
    rid = ns["chat_history"][0]["id"]
    assert sent[0]["data"]["id"] == rid and "id" not in ns["chat_history"][1]
    wr.react_his(rid, UP)
    snap = ns["get_chat_snapshot"](10)
    assert snap[0]["reactions"][0]["emoji"] == UP and "reactions" not in ns["chat_history"][0]   # copies only
    ns["push_event"]("dream_complete", {"x": 1})
    assert sent[-1]["data"] == {"x": 1}


def test_app_registers_route_only_when_switched():
    s = _src("app.py")
    i = s.index("_WEB_REACTIONS = os.environ.get(\"ASTRA_WEB_REACTIONS\"")
    assert "if _WEB_REACTIONS:\n    import web_reactions as _web_reactions\n    app.register_blueprint(" in s[i:i + 600]
    assert s.count("_web_reactions.") == 5


# ------------------------------------------------------------------ brain.py (source checks; brain needs her models)

def test_brain_tool_and_line_are_switched():
    s = _src("brain.py")
    i = s.index('_add("web_react",')
    assert 'os.environ.get("ASTRA_WEB_REACTIONS", "0")' in s[i - 400:i]
    assert '"<message_id>"' in s[i:i + 900] and '"<one emoji>"' in s[i:i + 900]
    assert s.index('def _build_registry') < s.index('from discord_conversation import registry') < i
    j = s.index("def _web_reaction_line")
    body = s[j:j + 1400]
    assert 'os.environ.get("ASTRA_WEB_REACTIONS", "0")' in body and "_dialogue.is_discord()" in body
    assert "_speaker_is_system()" in body and "fresh_line()" in body
    assert s.count("self._web_reaction_line()") == 2      # the older section + ASTRA_WEB_FACTS_NEWPATH (_web_facts_now)


def test_brain_web_line_off(monkeypatch):
    try:
        import brain
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"brain not importable here: {exc}")
    cls = next(v for v in vars(brain).values() if isinstance(v, type) and hasattr(v, "_web_reaction_line"))
    monkeypatch.delenv("ASTRA_WEB_REACTIONS", raising=False)
    assert cls._web_reaction_line(types.SimpleNamespace()) == ""


# ------------------------------------------------------------------ the page

def test_page_hooks_and_script(env):
    s = _src(os.path.join("templates", "index.html"))
    assert '<script src="/static/js/astra_web_reactions.js"></script>' in s
    assert "function appendMessage(sender,text,speaker='',mid='',reactions=null){" in s
    assert "appendMessage(event.data.sender, event.data.text, event.data.speaker, event.data.id, event.data.reactions);" in s
    assert "appendMessage(m.sender,m.text,m.speaker,m.id,m.reactions)" in s
    assert "if(mid&&window.AstraWebReact)" in s and "event.type==='reaction'" in s
    assert "setInterval" not in s.split("ASTRA_WEB_REACTIONS", 1)[1].split("</style>", 1)[0]


def test_page_js_escapes_and_behaves_under_node():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not on this machine")
    js = os.path.join(HERE, "Test", "web_reactions_dom_test.js")
    r = subprocess.run([node, js], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ALL OK" in r.stdout


class _Bare:
    """Any attribute is None: the registry is built without a model or a body."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return None


def test_brain_registry_offers_web_react_only_when_switched(env, monkeypatch):
    try:
        import brain
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"brain not importable here: {exc}")
    monkeypatch.delenv("ASTRA_DISCORD", raising=False)
    try:
        off = brain.Brain._build_registry(_Bare())
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"registry needs her runtime here: {exc}")
    assert off.get("web_react") is None
    _on(monkeypatch)
    t = brain.Brain._build_registry(_Bare()).get("web_react")
    assert t is not None and t.doing is True and set(t.args) == {"id", "emoji"}
    assert t.schema == {"id": {"max_chars": 24}, "emoji": {"required": True, "max_chars": 64}}
    assert "Jasper" not in t.example and "<message_id>" in t.example
    his = wr.register("user", "Look at this pony.", "Jasper")
    assert t.fn("", UP).startswith("Reacted") and wr.chips(his)[0]["by"] == ["Astra"]


def test_brain_web_line_on_once(env, monkeypatch):
    try:
        import brain
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"brain not importable here: {exc}")
    _on(monkeypatch)
    mine = wr.register("astra", "I painted a potato.", None)
    wr.react_his(mine, LAUGH)
    me = types.SimpleNamespace(_speaker="", _speaker_is_system=lambda: False)
    line = brain.Brain._web_reaction_line(me)
    assert "Jasper reacted" in line and "nothing to answer" in line
    assert brain.Brain._web_reaction_line(me) == ""
    wr.react_his(mine, HEART)
    easel = types.SimpleNamespace(_speaker="the easel", _speaker_is_system=lambda: True)
    assert brain.Brain._web_reaction_line(easel) == ""                   # a part of me asking: not now
