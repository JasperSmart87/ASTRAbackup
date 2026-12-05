"""ASTRA_VIEW_TEXT_HINT (Wren, 21 Oct 2026): replay of the live 07:25 BST VIEW of a .py script."""
import types

import artificer

FILE = "paper/experiments/exp_curio_q51e89ca32f.py"


class _LLM:
    def __init__(self):
        self.calls = 0

    def vision(self, *a, **k):
        self.calls += 1
        return "a picture"


def _stub(tmp_path):
    llm = _LLM()
    s = types.SimpleNamespace(
        _secure_path=lambda f: (str(tmp_path / f), f),
        llm=llm,
        exec_cfg=types.SimpleNamespace(vision_thumbnail=(64, 64), vision_jpeg_quality=60))
    return s, llm


def _write(tmp_path, rel, data=b"print('x')\n"):
    p = tmp_path / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def test_live_py_view_gets_the_read_fact(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_VIEW_TEXT_HINT", "1")
    _write(tmp_path, FILE)
    s, llm = _stub(tmp_path)
    out = artificer.Artificer.look_at_image(s, FILE)
    assert out == f"ERROR: '{FILE}' is a text/code file, not an image; READ: {FILE} shows its contents."
    assert llm.calls == 0


def test_switch_off_keeps_the_old_reply(monkeypatch, tmp_path):
    monkeypatch.delenv("ASTRA_VIEW_TEXT_HINT", raising=False)
    _write(tmp_path, FILE)
    s, llm = _stub(tmp_path)
    out = artificer.Artificer.look_at_image(s, FILE)
    assert out.startswith("SYSTEM ERROR: Visual Cortex failed to process image.")


def test_png_still_goes_to_the_visual_cortex(monkeypatch, tmp_path):
    from PIL import Image
    monkeypatch.setenv("ASTRA_VIEW_TEXT_HINT", "1")
    p = tmp_path / "canvas.png"
    Image.new("RGB", (8, 8), (10, 20, 30)).save(p)
    s, llm = _stub(tmp_path)
    out = artificer.Artificer.look_at_image(s, "canvas.png")
    assert out.startswith("VISUAL CORTEX REPORT for canvas.png") and llm.calls == 1


def test_missing_file_message_unchanged(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_VIEW_TEXT_HINT", "1")
    s, llm = _stub(tmp_path)
    out = artificer.Artificer.look_at_image(s, "nope.py")
    assert out.startswith("ERROR: Cannot VIEW 'nope.py'. File does not exist in workspace.")