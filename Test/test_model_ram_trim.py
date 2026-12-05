"""Model RAM trim (ASTRA_OWN_MODEL_NO_MMAP, package 20261019-2359-model-ram-trim)."""
import model_server as ms


def _clean(monkeypatch):
    for k in ("ASTRA_OWN_MODEL_PORT", "ASTRA_OWN_MODEL_CTX", "ASTRA_OWN_MODEL_GGUF", "ASTRA_OWN_MODEL_MMPROJ",
              "ASTRA_OWN_MODEL_NO_MMAP"):
        monkeypatch.delenv(k, raising=False)


def test_unset_is_todays_command(monkeypatch):
    _clean(monkeypatch)
    c = ms.command()
    assert "--load-mode" not in c and "--no-mmap" not in c and "--mlock" not in c


def test_zero_is_off(monkeypatch):
    _clean(monkeypatch)
    monkeypatch.setenv("ASTRA_OWN_MODEL_NO_MMAP", "0")
    assert "--load-mode" not in ms.command()


def test_on_adds_load_mode_none_and_keeps_the_rest(monkeypatch):
    _clean(monkeypatch)
    off = ms.command()
    monkeypatch.setenv("ASTRA_OWN_MODEL_NO_MMAP", "1")
    for c in (ms.command(), ms.command(mmproj_cpu=True)):
        i = c.index("--load-mode")
        assert c[i + 1] == "none" and "--mlock" not in c
        pairs = dict(zip(c[1::1], c[2::1]))
        assert pairs["--cache-ram"] == "8192" and pairs["--parallel"] == "1" and pairs["-ngl"] == "all"
    on = ms.command()
    i = on.index("--load-mode")
    assert on[:i] + on[i + 2:] == off   # only the two new arguments are added


def test_on_differs_so_a_running_server_is_replaced_at_boot(monkeypatch):
    _clean(monkeypatch)
    off = ms.command()
    monkeypatch.setenv("ASTRA_OWN_MODEL_NO_MMAP", "1")
    assert off not in (ms.command(), ms.command(mmproj_cpu=True))