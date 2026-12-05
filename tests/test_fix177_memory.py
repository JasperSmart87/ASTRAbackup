"""fix177: retrieval budget and texture replay priority (Wren, 30 Nov 2026). Fake collection; no Chroma, no model."""
import importlib
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _match(meta, where):
    if not where:
        return True
    if "$and" in where:
        return all(_match(meta, w) for w in where["$and"])
    for k, v in where.items():
        if isinstance(v, dict):
            x = meta.get(k)
            if x is None:
                return False
            if "$gte" in v and not x >= v["$gte"]:
                return False
            if "$lte" in v and not x <= v["$lte"]:
                return False
        elif meta.get(k) != v:
            return False
    return True


class FakeCol:
    def __init__(self, rows):
        self.rows = {r["id"]: r for r in rows}   # id -> {id, doc, meta}

    def query(self, query_texts, n_results, where=None, include=None):
        q = set(query_texts[0].lower().split())
        hits = [r for r in self.rows.values() if _match(r["meta"], where)]
        def d(r):
            w = set(r["doc"].lower().split())
            return 1.0 - len(q & w) / max(1, len(q | w))
        hits.sort(key=d)
        hits = hits[:n_results]
        return {"ids": [[r["id"] for r in hits]], "documents": [[r["doc"] for r in hits]],
                "metadatas": [[dict(r["meta"]) for r in hits]], "distances": [[d(r) for r in hits]]}

    def get(self, ids=None, where=None, include=None, limit=None):
        rs = [self.rows[i] for i in ids if i in self.rows] if ids is not None else \
            [r for r in self.rows.values() if _match(r["meta"], where)]
        return {"ids": [r["id"] for r in rs], "documents": [r["doc"] for r in rs], "metadatas": [dict(r["meta"]) for r in rs]}

    def update(self, ids, metadatas):
        for i, m in zip(ids, metadatas):
            self.rows[i]["meta"] = dict(m)


class FakeCfg:
    salience_cap = 3.0


class FakeVessel:
    def __init__(self, rows):
        self.collection = FakeCol(rows)
        self.cfg = FakeCfg()
        self.reinforced = []

    def _reinforce(self, ids):
        self.reinforced += list(ids)

    def get_recent_buffer(self, limit=3):
        return "[Jasper] hello"


class FakeState:
    def load_project(self):
        return {}


def _rows(n=20, now=None):
    now = time.time() if now is None else now
    out = []
    for i in range(n):
        out.append({"id": f"m{i}", "doc": f"the garden roses note {i} " + ("x " * 80),
                    "meta": {"source": "Conversation" if i % 2 else "User", "status": "TRUE",
                             "timestamp": now - i * 3600 * 24, "salience": 1.0}})
    return out


@pytest.fixture
def rb(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_RETRIEVAL_BUDGET_DIR", str(tmp_path / "rb"))
    import retrieval_budget
    importlib.reload(retrieval_budget)
    return retrieval_budget


def test_off_is_the_old_bundle(monkeypatch, rb):
    monkeypatch.delenv("ASTRA_RETRIEVAL_BUDGET", raising=False)
    import memory_bundle
    v = FakeVessel(_rows())
    v.get_context_box = lambda q, status_filter="TRUE", limit=3: "OLD PATH"
    out = memory_bundle.build_memory_bundle(v, FakeState(), "garden roses")
    assert "OLD PATH" in out and "retrieval budget" not in out


def test_budget_caps_and_says_what_was_left(monkeypatch, rb):
    monkeypatch.setenv("ASTRA_RETRIEVAL_BUDGET", "1")
    monkeypatch.setenv("ASTRA_RETRIEVAL_BUDGET_CHARS", "900")
    import memory_bundle
    v = FakeVessel(_rows())
    out = memory_bundle.build_memory_bundle(v, FakeState(), "garden roses")
    lines = [l for l in out.splitlines() if "[memory_id:" in l]
    assert 1 <= len(lines) <= rb.MAX_ITEMS
    assert sum(len(l.strip()) for l in lines) <= 900 + rb.ITEM_CHARS
    assert all(len(l.strip()) <= rb.ITEM_CHARS + 60 for l in lines)
    assert "were left out by my retrieval budget" in out
    shown = {l.split("[memory_id: ")[1].split("]")[0] for l in lines}
    assert set(v.reinforced) == shown        # only what she saw climbs


def test_recency_and_importance_move_the_rank(rb):
    now = time.time()
    c = [{"id": "old", "text": "a", "meta": {"timestamp": now - 86400 * 60, "salience": 1.0}, "dist": 0.5},
         {"id": "new", "text": "a", "meta": {"timestamp": now - 3600, "salience": 1.0}, "dist": 0.5},
         {"id": "vivid", "text": "a", "meta": {"timestamp": now - 86400 * 60, "salience": 3.0}, "dist": 0.5}]
    order = [x["id"] for x in rb.score(c, "q", now)]
    assert order[0] in ("new", "vivid") and order[-1] == "old"
    rb.tag("old", "garden, sister")
    before = {x["id"]: x["score"] for x in rb.score(c, "q", now)}
    after = {x["id"]: x["score"] for x in rb.score(c, "about the garden", now)}
    assert after["old"] == pytest.approx(before["old"] + rb.TAG_BOOST)   # a named topic helps; it does not override
    assert after["new"] == pytest.approx(before["new"])


def test_urgent_queue_first_done_not_deleted(monkeypatch, rb):
    monkeypatch.setenv("ASTRA_RETRIEVAL_BUDGET", "1")
    import memory_bundle
    item = rb.tool("memory_queue", {"action": "add", "text": "Ask Liam how the interview went", "until_hours": 48})["added"]
    out = memory_bundle.build_memory_bundle(FakeVessel(_rows(4)), FakeState(), "anything")
    assert out.startswith("My urgent queue") and "Ask Liam" in out
    assert rb.tool("memory_queue", {"action": "done", "item_id": item["id"]})["done"] is True
    assert rb.queue_open() == []
    assert any(i["id"] == item["id"] and i["done"] for i in rb._read("memory_urgent.json", []))
    out2 = memory_bundle.build_memory_bundle(FakeVessel(_rows(4)), FakeState(), "anything")
    assert "urgent queue" not in out2


def test_bundle_error_falls_back(monkeypatch, rb):
    monkeypatch.setenv("ASTRA_RETRIEVAL_BUDGET", "1")
    import memory_bundle
    monkeypatch.setattr(rb, "build_bundle", lambda *a, **k: 1 / 0)
    v = FakeVessel(_rows())
    v.get_context_box = lambda q, status_filter="TRUE", limit=3: "OLD PATH"
    assert "OLD PATH" in memory_bundle.build_memory_bundle(v, FakeState(), "x")


def test_tools_offered_only_when_on(monkeypatch):
    import subprocess
    code = "import daily_tools as d; print(sorted(t['function']['name'] for t in d.SCHEMA if t['function']['name'].startswith('memory_')))"
    off = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, env={**__import__('os').environ, "ASTRA_RETRIEVAL_BUDGET": "0"})
    on = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, env={**__import__('os').environ, "ASTRA_RETRIEVAL_BUDGET": "1"})
    assert off.stdout.strip().endswith("[]")
    assert "memory_queue" in on.stdout and "memory_tag" in on.stdout


# ------------------------------------------------------------------ texture replay
def test_texture_peak_boosts_its_memory_once(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_TEXTURE_REPLAY", "1")
    monkeypatch.setenv("ASTRA_TEXTURE_REPLAY_PATH", str(tmp_path / "tr.jsonl"))
    import texture_replay as tr
    importlib.reload(tr)
    import voice_texture
    at = time.time() - 600
    moment = {"id": "mom1", "at": at, "snr_db": 30, "flags": [],
              "phrases": [{"text": "I'm sorry I was late", "flags": [{"status": "noted", "confidence": 0.8}]}]}
    quiet = {"id": "mom2", "at": at, "snr_db": 30, "flags": [], "phrases": [{"text": "pass the salt", "flags": []}]}
    monkeypatch.setattr(voice_texture, "rows", lambda: [moment, quiet])
    v = FakeVessel([{"id": "a", "doc": "Jasper: I'm sorry I was late", "meta": {"timestamp": at + 2, "salience": 1.0}},
                    {"id": "b", "doc": "unrelated thing", "meta": {"timestamp": at + 3, "salience": 1.0}},
                    {"id": "c", "doc": "I'm sorry I was late", "meta": {"timestamp": at - 3600, "salience": 1.0}}])
    line = tr.sleep_pass(v)
    assert line and "1 marked moments" in line
    m = v.collection.rows
    assert m["a"]["meta"]["salience"] == pytest.approx(1.0 + 0.6 * 0.8)
    assert m["b"]["meta"]["salience"] == 1.0 and m["c"]["meta"]["salience"] == 1.0
    assert tr.sleep_pass(v) is None                     # once per moment
    assert m["a"]["meta"]["salience"] <= v.cfg.salience_cap


def test_noisy_possible_peak_counts_half_and_off_is_inert(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_TEXTURE_REPLAY_PATH", str(tmp_path / "tr.jsonl"))
    import texture_replay as tr
    import voice_texture
    noisy = {"id": "n1", "at": time.time(), "flags": [{"status": "possible", "confidence": 0.5}], "phrases": []}
    assert voice_texture.salience(noisy) == 0.25     # under MIN_SALIENCE: no boost from a noisy guess
    monkeypatch.delenv("ASTRA_TEXTURE_REPLAY", raising=False)
    assert tr.sleep_pass(FakeVessel([])) is None
    assert not (tmp_path / "tr.jsonl").exists()


def test_dream_calls_texture_pass_before_consolidate(monkeypatch):
    import dream
    calls = []
    import texture_replay
    monkeypatch.setattr(texture_replay, "sleep_pass", lambda v: calls.append("texture") or None)
    class V:
        def consolidate(self):
            calls.append("consolidate"); return "ok"
    class B:
        vessel = V()
    obj = dream.Subconscious.__new__(dream.Subconscious)
    obj.brain = B()
    monkeypatch.setattr(type(obj), "_cool_on", lambda self: False, raising=False)
    obj._cls_sleep_replay()
    assert calls[:2] == ["texture", "consolidate"]
