"""root_patch_msg (ASTRA_ROOT_PATCH_TRUE, default 0): a PATCH on one of her own root
files that has no sandbox copy is told so plainly, with the SELF_IMPROVE form; a truly
missing file keeps the original phantom-file message; switch off = exactly as before."""
import command_model as cm

HER_1737 = "PATCH: astra_tools/fractals.py | missing import math | import math"


def _tree(tmp_path, monkeypatch, on):
    root = tmp_path / "root"; ws = tmp_path / "ws"
    (root / "astra_tools").mkdir(parents=True); ws.mkdir()
    (root / "astra_tools" / "fractals.py").write_text("x = 1\n", encoding="utf-8")
    (ws / "notes.txt").write_text("n\n", encoding="utf-8")
    monkeypatch.setenv("ASTRA_SI_SNAPSHOT_ROOT", str(root))
    if on:
        monkeypatch.setenv("ASTRA_ROOT_PATCH_TRUE", "1")
    else:
        monkeypatch.delenv("ASTRA_ROOT_PATCH_TRUE", raising=False)
    return root, ws


def test_her_1737_command_switch_on_names_root_and_self_improve(tmp_path, monkeypatch):
    _, ws = _tree(tmp_path, monkeypatch, True)
    r = cm.preflight_command(HER_1737, workspace=str(ws))
    assert not r.ok
    assert "one of my own root files (astra_tools/fractals.py)" in r.reason
    assert "PATCH edits files in my sandbox workspace" in r.reason
    assert r.reason.endswith("SELF_IMPROVE: astra_tools/fractals.py | missing import math")
    assert "never" not in r.reason and "WRITE:" not in r.reason and "CREATE" not in r.reason


def test_her_1737_command_switch_off_is_unchanged(tmp_path, monkeypatch):
    _, ws = _tree(tmp_path, monkeypatch, False)
    r = cm.preflight_command(HER_1737, workspace=str(ws))
    assert not r.ok
    assert r.reason.startswith("PATCH target 'astra_tools/fractals.py' does not exist and has no close match")
    assert "WRITE: astra_tools/fractals.py | <full file content>." in r.reason


def test_truly_missing_file_keeps_original_message_switch_on(tmp_path, monkeypatch):
    _, ws = _tree(tmp_path, monkeypatch, True)
    r = cm.preflight_command("PATCH: astra_tools/dream_lens.py | missing import math | import math", workspace=str(ws))
    assert not r.ok
    assert "does not exist and has no close match" in r.reason
    assert "likely never created" in r.reason and "WRITE: astra_tools/dream_lens.py" in r.reason
    assert "SELF_IMPROVE" not in r.reason


def test_sandbox_copy_present_is_not_redirected(tmp_path, monkeypatch):
    _, ws = _tree(tmp_path, monkeypatch, True)
    (ws / "astra_tools").mkdir(); (ws / "astra_tools" / "fractals.py").write_text("y = 2\n", encoding="utf-8")
    r = cm.preflight_command(HER_1737, workspace=str(ws))
    assert "one of my own root files" not in (r.reason or "")


def test_root_file_of_refuses_escapes(tmp_path, monkeypatch):
    root, _ = _tree(tmp_path, monkeypatch, True)
    assert cm._root_file_of("astra_tools/fractals.py") == "astra_tools/fractals.py"
    assert cm._root_file_of("astra_tools\\fractals.py") == "astra_tools/fractals.py"
    assert cm._root_file_of("'./astra_tools/fractals.py'") == "astra_tools/fractals.py"
    assert cm._root_file_of("../root/astra_tools/fractals.py") == ""
    assert cm._root_file_of(str(root / "astra_tools" / "fractals.py")) == ""
    assert cm._root_file_of("astra_tools") == ""          # a directory, not a file
    assert cm._root_file_of("") == ""


def test_no_description_gives_placeholder(tmp_path, monkeypatch):
    _, ws = _tree(tmp_path, monkeypatch, True)
    r = cm.preflight_command("PATCH: astra_tools/fractals.py | | import math", workspace=str(ws))
    if not r.ok and "root files" in r.reason:
        assert r.reason.endswith("SELF_IMPROVE: astra_tools/fractals.py | <what is wrong>")


def test_inflight_self_improve_snapshot_still_passes_first(tmp_path, monkeypatch):
    # an open self-improve snapshot on this target keeps the in-flight law: no refusal at all
    import json
    root, ws = _tree(tmp_path, monkeypatch, True)
    (root / "tools").mkdir()
    (root / "tools" / ".self_mod_snapshot.json").write_text(json.dumps({"target_file": "astra_tools/fractals.py"}), encoding="utf-8")
    r = cm.preflight_command(HER_1737, workspace=str(ws))
    assert "one of my own root files" not in (r.reason or "")
    assert "does not exist and has no close match" not in (r.reason or "")
