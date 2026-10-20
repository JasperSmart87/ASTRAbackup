"""Reflect-fix tests (ASTRA_REFLECT_SUPERSEDE, 16 Oct 2026). Temp ledger, temp people book,
temp dirs only (see conftest); her live ledger, logs, notes, Discord and webhook are never
touched. Fixtures are real data copied from a temp copy of her ledger."""
import ast
import copy
import hashlib
import importlib.util
import json
import os
import re
import sqlite3
import sys

import pytest

B = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE = os.environ.get("ASTRA_TEST_LIVE", r"C:\Astra\ASTRA-main")
STAGED = os.environ.get("ASTRA_TEST_STAGED", os.path.join(B, "staged"))
if not os.path.isdir(STAGED):
    STAGED = LIVE
ORIG = os.path.join(B, "originals")
NEED_ORIG = pytest.mark.skipif(not os.path.isdir(ORIG), reason="originals\\ only in the staging folder")
FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
SW = "ASTRA_REFLECT_SUPERSEDE"
STALE = {"r7fbf7ffd3", "r9f3d3b668", "ra6fa3c3ac", "r211b441aa", "r2c2d8b925"}
CLAIM = "high-order Koch can never finish"
NEW_FUNCS = ("_lesson_drafts", "supersede_plan", "lesson_sentence_v2", "limit_v2", "retracted_claim",
             "corrects_earlier", "asserts", "_orders_strict", "_similar", "_fail_floor", "_subject_of",
             "reconcile", "_claim_tokens")


def _tl():
    import timeline
    return timeline


def _rf():
    import reflection
    return reflection


def _json(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as fh:
        return json.load(fh)


def _real():
    return _json("real_rules_1610.json")


def _seed(monkeypatch, moments):
    tl = _tl()
    monkeypatch.setenv("ASTRA_TIMELINE_LESSONS", "1")
    ids = {}
    for m in moments:
        mid = tl.write(m["kind"], m["what"], numbers=m.get("numbers"), claim_id=m.get("claim_id"),
                       project=m.get("project"), run_id=m.get("run_id"), name=m.get("name"),
                       outcome=m.get("outcome"), refs=m.get("refs"), at=m["at"], max_what=1400)
        assert mid, m["id"]
        ids[m["id"]] = mid
    tl._invalidate()
    return ids


def _replay_rules(monkeypatch, ids):
    """Her 30 reflection rows, in ledger order, through reflection._write (the module's own API)."""
    rf = _rf()
    monkeypatch.setenv("ASTRA_REFLECT_LOOP", "1")
    for r in _real()["reflect_rows"]:
        refs = copy.deepcopy(r["refs"])
        if isinstance(refs.get("evidence"), list):
            refs["evidence"] = [ids.get(x, x) for x in refs["evidence"]]
        assert rf._write(r["kind"], r["what"], refs, r["dedup"], at=r["at"]), r["dedup"]
    rf._invalidate()


def _seed_real(monkeypatch):
    ids = _seed(monkeypatch, _real()["moments"])
    _replay_rules(monkeypatch, ids)
    return ids


def _rows(path):
    db = sqlite3.connect(str(path))
    try:
        return db.execute("SELECT seq, data FROM events ORDER BY seq").fetchall()
    finally:
        db.close()


def _koch_set(items):
    return [it for it in items.values() if it["status"] == "active"
            and (it.get("topic") == "koch" or "koch" in _rf()._tokens(it.get("text", "")))]


def _m(kind, what, at, **kw):
    return dict(kind=kind, what=what, at=at, id="t" + hashlib.sha1((what + str(at)).encode()).hexdigest()[:10], **kw)


def _trial(name, at, why="timed out at 60s. Process killed."):
    return _m("trial", f"TRIAL {name} attempt 1 failed: ERROR: RUN 'paper/experiments/exp_{name}.py' {why}",
              at, name=name, outcome="failure", numbers=["attempt=1"])


def _result(name, at, nums):
    return _m("result", f"EXPERIMENT {name} ran: " + " | ".join(nums), at, name=name, outcome="success", numbers=nums)


def _lesson(text, at, who="Wren", outcome="correction"):
    return _m("lesson", f"{who} told me: {text} | I said: Thank you.", at, outcome=outcome,
              refs={"speaker": who, "said_as": who, "channel": "chat"})


def _real_lesson(prefix):
    return next(m for m in _real()["moments"] if m["id"].startswith(prefix))


def _bug_scenario():
    """Her real Koch data: the 15-16 Oct runs, Wren's 01:31 lesson, Wren's 02:51 correction,
    plus a run named with 'self' (the aside 'itself' in the correction) as on 16 Oct."""
    ms = _json("koch_reflect.json")["moments"] + [_real_lesson("d199eb89")]
    last = max(m["at"] for m in ms)
    ms.append(_result("self_model_probe", last - 5000, ["self_score=0.4"]))
    return sorted(ms, key=lambda m: m["at"]), max(m["at"] for m in ms) + 60


def _norm(st, inv):
    out = {}
    for k, it in st["items"].items():
        out[k] = (it.get("type"), it.get("topic"), it.get("text"), it["status"], it["promoted"], it["support"],
                  it["helped"], it["broken"], it.get("retired_reason"), it.get("limit"), it.get("predicts"),
                  tuple(sorted(inv.get(x, x) for x in it["evidence"])),
                  tuple((e["event"], e["reason"]) for e in it["events"]))
    return out


def _load_original():
    spec = importlib.util.spec_from_file_location("orig_reflection", os.path.join(ORIG, "reflection.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["orig_reflection"] = mod
    spec.loader.exec_module(mod)
    return mod


def _run(mod, monkeypatch, path, moments, now, tdir):
    from pathlib import Path
    import continuity_ledger as cl
    monkeypatch.setattr(cl, "PATH", Path(path))
    _tl()._invalidate()
    _tl()._STATE.update(last_id=None, last_loaded=False)
    mod._invalidate()
    monkeypatch.setattr(mod, "ROOT", tdir)
    ids = _seed(monkeypatch, moments)
    monkeypatch.setenv("ASTRA_REFLECT_LOOP", "1")
    s = mod.run_pass("thermal_rest", now=now, external=False)
    inv = {v: k for k, v in ids.items()}
    s = {k: v for k, v in s.items() if k not in ("line", "cursor_at", "since")}
    return _norm(mod.state(fresh=True), inv), s


# ---------------------------------------------------------------- staging integrity, old behaviour

@NEED_ORIG
def test_staged_sits_on_the_live_file_and_compiles():
    def sha(p):
        with open(p, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    live = sha(os.path.join(LIVE, "reflection.py"))
    assert live in (sha(os.path.join(ORIG, "reflection.py")), sha(os.path.join(STAGED, "reflection.py")))
    with open(os.path.join(STAGED, "reflection.py"), encoding="utf-8") as fh:
        compile(fh.read(), "reflection.py", "exec")


@NEED_ORIG
def test_only_the_expected_functions_change_and_the_rest_are_byte_identical():
    def funcs(p):
        with open(p, encoding="utf-8") as fh:
            src = fh.read()
        tree = ast.parse(src)
        return {n.name: ast.get_source_segment(src, n) for n in tree.body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    o, s = funcs(os.path.join(ORIG, "reflection.py")), funcs(os.path.join(STAGED, "reflection.py"))
    assert set(o) <= set(s)
    changed = {k for k in o if o[k] != s[k]}
    assert changed == {"_topics", "draft", "_contradicts", "run_pass"}, changed
    assert set(s) - set(o) == set(NEW_FUNCS)
    for k in changed:                       # every change in an old function reads the switch
        assert "sup" in s[k] or "SW_SUPERSEDE" in s[k], k


@NEED_ORIG
def test_switch_off_is_exactly_the_original_and_never_enters_new_code(monkeypatch, tdir):
    ms, now = _bug_scenario()
    orig = _load_original()
    a, sa = _run(orig, monkeypatch, os.path.join(tdir, "a.sqlite3"), ms, now, tdir)
    rf = _rf()
    for f in NEW_FUNCS:                     # switch off: none of the new code may run
        if f != "reconcile":
            monkeypatch.setattr(rf, f, lambda *x, _f=f, **k: pytest.fail(f"{_f} ran with the switch off"))
    b, sb = _run(rf, monkeypatch, os.path.join(tdir, "b.sqlite3"), ms, now, tdir)
    assert a == b
    assert sa == sb
    assert rf.reconcile(dry_run=True) is None and rf.reconcile(dry_run=False) is None


@NEED_ORIG
def test_the_old_behaviour_reproduces_the_bug_on_her_data(monkeypatch, tdir):
    """Root cause, shown: with the switch off her real Koch data gives the 'self' copy (from
    'itself'), the correction's retraction sentence as the rule, a cause link to unnamed runs,
    and an order-6 limit although order 9 finished."""
    ms, now = _bug_scenario()
    _seed(monkeypatch, ms)
    monkeypatch.setenv("ASTRA_REFLECT_LOOP", "1")
    rf = _rf()
    rf.run_pass("thermal_rest", now=now, external=False)
    items = rf.state(fresh=True)["items"]
    assert any(it["topic"] == "self" and it["source"] == "correction" for it in items.values())
    koch = [it for it in items.values() if it["topic"] == "koch" and it["source"] == "correction"]
    assert any(it["text"].startswith("koch: A correction to what I told you") for it in koch)
    assert any(it["type"] == "relationship" and "that is why" in it["text"] for it in koch)
    assert all(it.get("limit") == 6 for it in koch)


# ---------------------------------------------------------------- the fix, on passes

def test_lesson_is_tagged_by_its_subject_and_said_once_in_its_own_words(monkeypatch):
    ms, now = _bug_scenario()
    _seed(monkeypatch, ms)
    monkeypatch.setenv("ASTRA_REFLECT_LOOP", "1")
    monkeypatch.setenv(SW, "1")
    rf = _rf()
    rf.run_pass("thermal_rest", now=now, external=False)
    items = rf.state(fresh=True)["items"]
    corr = [it for it in items.values() if it["status"] == "active" and it["source"] == "correction"]
    assert {it["topic"] for it in corr} == {"koch"}, [(it["topic"], it["text"]) for it in corr]
    assert len(corr) == 1, [it["text"] for it in corr]
    k = corr[0]
    assert "4^n" in k["text"] and "order 9" in k["text"] and "order 20 or more" in k["text"]
    assert "correction to what I told you" not in k["text"] and not rf.asserts(k["text"], CLAIM)
    assert k["limit"] == 19 and k["predicts"] == "timeout"
    assert not any(it["topic"] in ("self", "fractal") and it["source"] == "correction" for it in items.values())


def test_cause_is_linked_only_to_runs_the_evidence_supports(monkeypatch):
    monkeypatch.setenv("ASTRA_REFLECT_LOOP", "1")
    monkeypatch.setenv(SW, "1")
    t0 = 1792000000.0
    ms = [_trial("sponge_alpha", t0), _trial("sponge_beta", t0 + 10), _trial("sponge_gamma_order8", t0 + 20),
          _lesson("Your sponge_alpha run hung because the recursion makes 20^n cubes, so deep sponge levels never "
                  "finish. Please use order 3 to 4 for checks.", t0 + 30, outcome="answered")]
    _seed(monkeypatch, ms)
    rf = _rf()
    rf.run_pass("thermal_rest", now=t0 + 100, external=False)
    rel = [it for it in rf.state(fresh=True)["items"].values() if it["type"] == "relationship"]
    assert len(rel) == 1
    assert rel[0]["link"]["alike"] == ["sponge_alpha", "sponge_gamma_order8"]    # named, or order 8 > 4
    assert "sponge_beta" not in rel[0]["text"]


def test_no_cause_link_when_no_run_is_named_or_past_the_limit(monkeypatch):
    monkeypatch.setenv("ASTRA_REFLECT_LOOP", "1")
    monkeypatch.setenv(SW, "1")
    t0 = 1792000000.0
    ms = [_trial("sponge_alpha", t0), _trial("sponge_beta", t0 + 10),
          _lesson("The recursion makes 20^n cubes, so deep sponge levels never finish.", t0 + 30, outcome="answered")]
    _seed(monkeypatch, ms)
    rf = _rf()
    rf.run_pass("thermal_rest", now=t0 + 100, external=False)
    items = rf.state(fresh=True)["items"].values()
    assert not [it for it in items if it["type"] == "relationship"]
    assert [it for it in items if it["topic"] == "sponge" and it["source"] == "correction"]


def test_a_later_correction_retires_the_stale_rule_with_the_reason_nothing_deleted(monkeypatch, temp_ledger):
    monkeypatch.setenv("ASTRA_REFLECT_LOOP", "1")
    monkeypatch.setenv(SW, "1")
    ms = _json("koch_reflect.json")["moments"]
    _seed(monkeypatch, ms)
    rf = _rf()
    now = max(m["at"] for m in ms) + 60
    rf.run_pass("thermal_rest", now=now, external=False)
    st1 = rf.state(fresh=True)["items"]
    stale = [it for it in st1.values() if it["source"] == "correction" and rf.asserts(it["text"], CLAIM)]
    assert stale, [it["text"] for it in st1.values()]
    before = _rows(temp_ledger)
    corr = _real_lesson("d199eb89")
    _seed(monkeypatch, [dict(corr, at=now + 100)])
    s = rf.run_pass("thermal_rest", now=now + 200, external=False)
    st = rf.state(fresh=True)["items"]
    for it in stale:
        assert st[it["item_id"]]["status"] == "retired"
        assert "superseded by r:" in st[it["item_id"]]["retired_reason"]
        assert "no longer holds" in st[it["item_id"]]["retired_reason"]
        assert it["item_id"] in s["retired"]
    corr_koch = [it for it in _koch_set(st) if it["source"] == "correction"]
    assert len(corr_koch) == 1 and "4^n" in corr_koch[0]["text"]
    after = _rows(temp_ledger)
    assert after[:len(before)] == before                      # append-only: every earlier row unchanged


def test_untrusted_correction_never_supersedes(monkeypatch):
    monkeypatch.setenv("ASTRA_REFLECT_LOOP", "1")
    monkeypatch.setenv(SW, "1")
    ms = _json("koch_reflect.json")["moments"]
    _seed(monkeypatch, ms)
    rf = _rf()
    now = max(m["at"] for m in ms) + 60
    rf.run_pass("thermal_rest", now=now, external=False)
    stale = [k for k, it in rf.state(fresh=True)["items"].items() if rf.asserts(it["text"], CLAIM)]
    bob = _real_lesson("d199eb89")
    bob = dict(bob, at=now + 100, what=bob["what"].replace("Wren told me", "Bob told me"),
               refs={"speaker": "Bob", "said_as": "Bob", "channel": "chat"})
    _seed(monkeypatch, [bob])
    rf.run_pass("thermal_rest", now=now + 200, external=False)
    st = rf.state(fresh=True)["items"]
    assert stale and all(st[k]["status"] == "active" for k in stale)


def test_near_duplicates_from_one_lesson_are_merged_into_one_rule(monkeypatch):
    rf = _rf()
    monkeypatch.setenv(SW, "1")
    told = rf._told(_real_lesson("d199eb89")["what"])
    d = rf._lesson_drafts([{"id": "L2", "at": 2.0, "person": "Wren", "text": "Wren told me: " + told,
                            "name": "", "kind": "lesson"}], "koch", [], [], [])[0]
    items = {
        "a": {"item_id": "a", "status": "active", "source": "correction", "topic": "koch", "evidence": ["L2", "t1"],
              "text": "koch: A correction to what I told you: I said high-order Koch can never finish, but ..."},
        "b": {"item_id": "b", "status": "active", "source": "correction", "topic": "self", "evidence": ["L2"],
              "text": "self: A correction to what I told you: I said high-order Koch can never finish ..."},
        "c": {"item_id": "c", "status": "active", "source": "correction", "topic": "fractal", "evidence": ["L1", "t2"],
              "text": "fractal: koch_curve has no order cap and makes 4^n points, so high orders can never finish."},
        "d": {"item_id": "d", "status": "active", "source": "pattern", "topic": "fractal", "evidence": ["t3"],
              "text": "fractal: 2 run(s) failed (x, y); keep fractal runs small and bounded."},
        "e": {"item_id": "e", "status": "active", "source": "correction", "topic": "betti", "evidence": ["L9"],
              "text": "betti: something else that can never finish."},
    }
    plan = {iid: why for iid, why, _ in rf.supersede_plan(d, items)}
    assert set(plan) == {"a", "b", "c"}
    assert plan["a"].startswith("merged into r:") and plan["b"].startswith("merged into r:")
    assert plan["c"].startswith("superseded by r:")


# ---------------------------------------------------------------- reconcile, on her real rules

def test_real_rules_fixture_replays_exactly_what_she_has(monkeypatch):
    _seed_real(monkeypatch)
    st = _rf().state(fresh=True)["items"]
    snap = {x["item_id"]: x for x in _real()["snapshot"]}
    assert set(st) == set(snap)
    for k, x in snap.items():
        for f in ("type", "topic", "source", "status", "promoted", "text", "limit"):
            assert st[k][f] == x[f], (k, f)


def test_reconcile_dry_run_on_her_rules_writes_nothing_and_plans_the_koch_fix(monkeypatch, temp_ledger):
    ids = _seed_real(monkeypatch)
    monkeypatch.delenv("ASTRA_REFLECT_LOOP", raising=False)      # a dry run needs no write switch
    monkeypatch.setenv(SW, "1")
    before = _rows(temp_ledger)
    out = _rf().reconcile(dry_run=True)
    assert _rows(temp_ledger) == before
    keep = [a for a in out["actions"] if a["do"] == "keep"]
    retire = {a["item_id"] for a in out["actions"] if a["do"] == "retire"}
    assert len(keep) == 1 and retire == STALE, out["actions"]
    assert len(out["before"]) == 13 and len(out["after"]) == 9
    assert out["missing_lessons"] == []
    untouched = {x["item_id"] for x in out["before"]} - STALE
    assert untouched <= {x["item_id"] for x in out["after"]}
    k = next(a for a in keep)
    assert "4^n" in k["text"] and "can never finish" not in k["text"]
    assert next(v for kk, v in ids.items() if kk.startswith("d199eb89")) in out["lessons"]


def test_reconcile_final_active_koch_set_is_one_correct_rule(monkeypatch, temp_ledger):
    ids = _seed_real(monkeypatch)
    monkeypatch.setenv(SW, "1")
    rf = _rf()
    before_rows = _rows(temp_ledger)
    before = rf.state(fresh=True)["items"]
    out = rf.reconcile(dry_run=False)
    st = rf.state(fresh=True)["items"]
    koch = _koch_set(st)
    assert len(koch) == 1, [it["text"] for it in koch]
    k = koch[0]
    corr = next(v for kk, v in ids.items() if kk.startswith("d199eb89"))
    old = next(v for kk, v in ids.items() if kk.startswith("0acbf079"))
    assert k["type"] == "rule" and k["topic"] == "koch" and k["source"] == "correction" and k["promoted"]
    assert k["lesson"] == corr and corr in k["evidence"] and old not in k["evidence"]
    assert "4^n" in k["text"] and "order 9 and below finished" in k["text"] and "order 20 or more" in k["text"]
    assert "can never finish" not in k["text"] and k["limit"] == 19 and k["predicts"] == "timeout"
    for iid in STALE:                                         # retired with the reason, never deleted
        assert st[iid]["status"] == "retired" and st[iid]["text"] == before[iid]["text"]
        assert st[iid]["retired_reason"].startswith(("merged into r:", "superseded by r:"))
    for iid in set(before) - STALE:
        assert st[iid]["status"] == before[iid]["status"] and st[iid]["text"] == before[iid]["text"]
    rows = _rows(temp_ledger)
    assert rows[:len(before_rows)] == before_rows
    assert len(rows) == len(before_rows) + out["written"] + 1     # + one reconcile record
    again = rf.reconcile(dry_run=False)                       # one time: a second run changes nothing
    assert again["actions"] == [] and again["written"] == 0 and len(_rows(temp_ledger)) == len(rows)
    # her before-choice check and prompt: order 9 runs, order 25 is held once; no retired rule shown
    monkeypatch.setenv("ASTRA_REFLECT_RECALL", "1")
    assert rf.before_choice("koch_order9", "koch_curve(order=9)") is None
    assert "r:" + k["item_id"][:8] in (rf.before_choice("koch_order25", "koch_curve(order=25)") or "")
    block = rf.rules_block({"title": "koch curve order limits"})
    assert "r:" + k["item_id"][:8] in block and not any("r:" + x[:8] in block for x in STALE)


def test_reconcile_keeps_the_pass_cursor_and_later_passes_never_bring_stale_rules_back(monkeypatch):
    _seed_real(monkeypatch)
    monkeypatch.setenv(SW, "1")
    rf = _rf()
    cur = rf.state(fresh=True)["passes"][-1]["refs"]["cursor_at"]
    rf.reconcile(dry_run=False)
    rf._invalidate()
    assert rf.last_pass()["refs"]["cursor_at"] == cur
    t = cur + 600
    _seed(monkeypatch, [_trial("compare_fractal_dims_koch_big", t), _trial("koch_segment_test_extreme2", t + 5),
                        _result("koch_order9_check", t + 10, ["order=9 points=262144"])])
    s = rf.run_pass("thermal_rest", now=t + 60, external=False)
    assert abs(s["since"] - cur) < 1e-3
    st = rf.state(fresh=True)["items"]
    assert all(st[i]["status"] == "retired" for i in STALE)
    assert not [it for it in st.values() if it["status"] == "active" and rf.asserts(it["text"], CLAIM)]


def test_reconcile_writes_only_with_the_loop_switch(monkeypatch, temp_ledger):
    _seed_real(monkeypatch)
    monkeypatch.delenv("ASTRA_REFLECT_LOOP", raising=False)
    monkeypatch.setenv(SW, "1")
    before = _rows(temp_ledger)
    assert _rf().reconcile(dry_run=False) is None
    assert _rows(temp_ledger) == before
