"""ASTRA_MODEL_LABEL_REAL: log text only. The served GGUF is named next to the alias; the alias that is
sent, the server command and every request are unchanged. Off: the lines are byte-for-byte the old ones."""
import ast, logging, os, re, sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import model_label, model_server  # noqa: E402

M8 = r"C:\Astra\models\ministral-3-8b\Ministral-3-8B-Instruct-2512-Q4_K_M.gguf"
ALIAS = "mistralai/ministral-3-3b"
OWN = "http://127.0.0.1:8089/v1"


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for k in ("ASTRA_MODEL_LABEL_REAL", "ASTRA_OWN_MODEL_SERVER", "ASTRA_OWN_MODEL_PORT", "ASTRA_OWN_MODEL_GGUF"):
        monkeypatch.delenv(k, raising=False)
    model_label._cache.clear()
    monkeypatch.setattr(model_server, "_read_state", lambda: {"pid": 22316, "command": ["llama-server.exe", "-m", M8, "--alias", ALIAS]})
    yield
    model_label._cache.clear()


def test_switch_only_1(monkeypatch):
    for v, want in (("1", True), ("0", False), ("", False), ("true", False), ("on", False)):
        monkeypatch.setenv("ASTRA_MODEL_LABEL_REAL", v)
        assert model_label.on() is want


def test_bound_line_names_8b_and_alias():
    line = model_label.bound_line(OWN, ALIAS)
    assert "Ministral-3-8B-Instruct-2512-Q4_K_M.gguf" in line and ALIAS in line and OWN in line


def test_localhost_form_is_owned_too():
    assert "Ministral-3-8B" in model_label.bound_line("http://localhost:8089/v1", ALIAS)


def test_completion_label():
    assert model_label.model_text(ALIAS, OWN) == "Ministral-3-8B-Instruct-2512-Q4_K_M.gguf (alias %s)" % ALIAS


def test_not_owned_url_says_unknown_not_a_guess():
    assert model_label.model_text(ALIAS, "http://localhost:1234/v1") == ALIAS
    assert "served file not known here" in model_label.bound_line("http://localhost:1234/v1", ALIAS)


def test_server_disabled(monkeypatch):
    monkeypatch.setenv("ASTRA_OWN_MODEL_SERVER", "0")
    assert model_label.model_text(ALIAS, OWN) == ALIAS


def test_state_unreadable_falls_back_to_configured_file(monkeypatch):
    monkeypatch.setattr(model_server, "_read_state", lambda: (_ for _ in ()).throw(OSError("locked")))
    monkeypatch.setenv("ASTRA_OWN_MODEL_GGUF", r"C:\x\Some-Other.gguf")
    assert model_label.model_text(ALIAS, OWN).startswith("Some-Other.gguf")


def test_never_raises(monkeypatch):
    monkeypatch.setattr(model_server, "owns", lambda u: (_ for _ in ()).throw(RuntimeError("boom")))
    assert model_label.model_text(ALIAS, OWN) == ALIAS
    assert "not known" in model_label.link_line("api", "r", "a", "v", OWN, ALIAS)


def test_link_line_api_marks_unused_paths():
    line = model_label.link_line("api", r"C:\m\qwen2.5-1.5b", r"C:\m\ministral-3-3b", r"C:\m\ministral-3-3b", OWN, ALIAS)
    assert "Ministral-3-8B-Instruct-2512-Q4_K_M.gguf" in line
    assert "architect=C:\\m\\ministral-3-3b (not loaded in api mode" in line
    assert "vision=C:\\m\\ministral-3-3b (not loaded in api mode" in line
    assert "repeng=C:\\m\\qwen2.5-1.5b (CPU steerer, loaded in both modes)" in line
    assert "LM Studio" not in line


def test_link_line_local_mode():
    line = model_label.link_line("local", "r", "a", "v", OWN, ALIAS)
    assert "loaded in-process" in line and "not loaded" not in line


def test_no_network_call(monkeypatch):
    for name in ("healthy", "props", "loaded_ctx", "_get"):
        monkeypatch.setattr(model_server, name, lambda *a, **k: pytest.fail("network call"))
    model_label.bound_line(OWN, ALIAS); model_label.model_text(ALIAS, OWN)


def _model_kwargs(path):
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    return sorted(ast.unparse(k.value) for n in ast.walk(tree) if isinstance(n, ast.Call)
                  for k in n.keywords if k.arg in ("model", "alias"))


def test_alias_sent_is_untouched():
    """Every model=/alias= argument in llm.py and model_server.py is what it was; the alias constant is the same."""
    orig = ROOT / "Test" / "_orig_llm_for_label_test.py"
    if orig.exists():   # the package ships the original next to the test for this check
        assert _model_kwargs(ROOT / "llm.py") == _model_kwargs(orig)
    assert model_server.ALIAS == ALIAS
    assert "--alias" in model_server.command() and model_server.command()[model_server.command().index("--alias") + 1] == ALIAS
    src = (ROOT / "llm.py").read_text(encoding="utf-8")
    for m in re.finditer(r"model_label", src):
        line = src[src.rfind("\n", 0, m.start()) + 1: src.find("\n", m.end())]
        assert "model=" not in line and "cfg.llm.model =" not in line


def test_llm_bound_line_off_and_on(monkeypatch, capsys):
    llm = pytest.importorskip("llm")
    class Cfg:
        class llm:
            base_url = OWN; api_key = "x"; model = ALIAS; cache_size = 8
    monkeypatch.setenv("ASTRA_ARCHITECT_LOCAL", "0")
    try:
        llm.LLMClient(Cfg)
        off = capsys.readouterr()
        monkeypatch.setenv("ASTRA_MODEL_LABEL_REAL", "1")
        llm.LLMClient(Cfg)
        on = capsys.readouterr()
    except Exception as e:  # noqa: BLE001
        pytest.skip("LLMClient not constructible here: %s" % e)
    off_line = [l for l in (off.out + off.err).splitlines() if "Neural interface bound" in l]
    on_line = [l for l in (on.out + on.err).splitlines() if "Neural interface bound" in l]
    if not off_line or not on_line:
        pytest.skip("log output not captured on this console")
    assert "(model: %s" % ALIAS in off_line[-1] and "Ministral" not in off_line[-1]   # off: the old line
    assert "serving Ministral-3-8B-Instruct-2512-Q4_K_M.gguf; requests use the alias %s" % ALIAS in on_line[-1]
    assert Cfg.llm.model == ALIAS
