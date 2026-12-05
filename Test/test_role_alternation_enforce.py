"""ASTRA_ROLE_ALT_ENFORCE (2026-10-12): the 19:08:50 'roles must alternate' failure.
A solo activity turn opens with an assistant tool call, so the first turn the
template counts is assistant text. Checked against a reimplementation of the
Ministral 3 3B 2512 template's alternation rule."""
import importlib, itertools, os, sys

sys.path.insert(0, os.environ.get("ROLE_ALT_DIR") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import role_alternation  # noqa: E402

TC = {"role": "assistant", "content": "", "tool_calls": [{"id": "1", "type": "function", "function": {"name": "f", "arguments": "{}"}}]}
KIND = {"S": {"role": "system", "content": "sys"}, "U": {"role": "user", "content": "req"},
        "A": {"role": "assistant", "content": "thought"}, "C": TC, "T": {"role": "tool", "tool_call_id": "1", "content": "res"}}


def template_ok(messages):
    rows = messages[1:] if messages and messages[0]["role"] == "system" else messages
    index = 0
    for m in rows:
        if m["role"] == "user" or (m["role"] == "assistant" and not m.get("tool_calls")):
            if (m["role"] == "user") != (index % 2 == 0):
                return False
            index += 1
    return True


def build(seq):
    return [dict(KIND[c]) for c in seq]


def all_text(messages):
    return "".join(role_alternation.__dict__.get("_t", lambda x: str(x))(m.get("content")) for m in messages)


def test_solo_turn_shape_from_log_is_accepted(monkeypatch):
    monkeypatch.delenv("ASTRA_ROLE_ALT_ENFORCE", raising=False)
    for seq in ("SCTAUU", "SCTAAU", "SCTA", "SA", "SAU"):
        out, changes = role_alternation.alternate_roles(build(seq))
        assert template_ok(out), seq
        assert changes >= 1
        assert all(any("thought" in str(m.get("content")) for m in out) for _ in [0]) or "A" not in seq
        assert sum(1 for m in out if m.get("tool_calls")) == seq.count("C")
        assert sum(1 for m in out if m.get("role") == "tool") == seq.count("T")


def test_exhaustive_tool_turn_shapes_pass_template():
    def valid(seq):
        return all(c != "T" or (j > 0 and seq[j - 1] in "CT") for j, c in enumerate(seq)) and \
            all(c != "C" or (j + 1 < len(seq) and seq[j + 1] == "T") for j, c in enumerate(seq))
    for n in range(1, 7):
        for tail in itertools.product("UACTS", repeat=n):
            seq = "S" + "".join(tail)
            if valid(seq):
                out, _ = role_alternation.alternate_roles(build(seq))
                assert template_ok(out), seq


def test_no_text_dropped_and_change_logged(caplog):
    msgs = build("SCT") + [{"role": "assistant", "content": "alpha"}, {"role": "user", "content": "beta"},
                           {"role": "user", "content": "gamma"}]
    with caplog.at_level("WARNING"):
        out, _ = role_alternation.alternate_roles(msgs)
    joined = " ".join(str(m.get("content")) for m in out)
    for word in ("alpha", "beta", "gamma"):
        assert word in joined
    assert template_ok(out)
    assert "opening assistant turn" in caplog.text


def test_switch_off_keeps_old_behaviour(monkeypatch):
    monkeypatch.setenv("ASTRA_ROLE_ALT_ENFORCE", "0")
    out, _ = role_alternation.alternate_roles(build("SCTAU"))
    assert not template_ok(out)
    assert [m["role"] for m in out] == ["system", "assistant", "tool", "assistant", "user"]
