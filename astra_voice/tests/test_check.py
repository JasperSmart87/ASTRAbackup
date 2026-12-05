"""check.py, lock.py, __main__.py and the path rules in __init__.py."""
import os
import signal
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

import astra_voice
from astra_voice import check as check_mod
from astra_voice import lock
from astra_voice.__main__ import main as cli_main
from astra_voice.check import (IMPORTS, check, find_piper_voice, find_stt_model, free_ram_bytes, hf_cache_roots,
                               load_opus, min_free_bytes)

GB = 1024 ** 3
TOKEN = "TOKEN-SENTINEL-must-never-be-printed-0123456789"
PINS = {mod: pin for mod, _dist, pin, _strict in IMPORTS}


# ------------------------------------------------------------------ fixtures
def make_importer(versions=None, missing=(), present=(), broken=(), opus_loaded=True):
    """A stand-in for importlib.import_module. `present` are the pending parts
    that exist; `broken` raise a different ImportError."""
    versions = dict(versions or {})

    def imp(name):
        if name in missing:
            raise ModuleNotFoundError("No module named '{}'".format(name), name=name)
        if name == "discord.opus":
            return SimpleNamespace(is_loaded=lambda: opus_loaded, _load_default=lambda: True)
        if name.startswith("astra_voice."):
            part = name.split(".", 1)[1]
            if name in broken:
                raise ModuleNotFoundError("No module named 'torch'", name="torch")
            if part in check_mod.PARTS_PENDING and part not in present:
                raise ModuleNotFoundError("No module named '{}'".format(name), name=name)
            return SimpleNamespace()
        ver = versions.get(name, PINS.get(name))
        ns = SimpleNamespace()
        if ver is not None:
            ns.__version__ = ver
        return ns
    return imp


def hf_tree(tmp_path, snaps=("abc123",), files=("model.bin", "config.json"), name="models--Systran--faster-whisper-base"):
    root = tmp_path / "hub"
    for s in snaps:
        d = root / name / "snapshots" / s
        d.mkdir(parents=True)
        for f in files:
            (d / f).write_bytes(b"x" * 10)
    return root


def piper_tree(tmp_path, onnx=True, js=True):
    repo = tmp_path / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    if onnx:
        (repo / "en_GB-alba-medium.onnx").write_bytes(b"x" * 100)
    if js:
        (repo / "en_GB-alba-medium.onnx.json").write_bytes(b"{}")
    return repo


@pytest.fixture
def world(tmp_path):
    """Everything the check reads: a model cache, a Piper voice, a lock dir, a token."""
    root = hf_tree(tmp_path)
    repo = piper_tree(tmp_path)
    env = {"ASTRA_DISCORD_TOKEN": TOKEN, "HF_HUB_CACHE": str(root)}
    return SimpleNamespace(env=env, repo=str(repo), directory=str(tmp_path / "vdir"), home=str(tmp_path / "home"))


def run(world, **over):
    out = []
    kw = dict(env=world.env, import_module=make_importer(), version_of=lambda d: "", free_ram=lambda: 3 * GB,
              directory=world.directory, repo=world.repo, home=world.home, out=out.append)
    kw.update(over)
    rc = check(["--check"], **kw)
    return rc, out


def line_for(out, fragment):
    hits = [x for x in out if fragment in x]
    assert hits, (fragment, out)
    return hits[0]


# ------------------------------------------------------------------ the whole check
def test_all_yes_is_exit_zero(world):
    rc, out = run(world)
    assert rc == 0, out
    assert out[-1].endswith("READY -- the voice stack is in place")
    assert not [x for x in out if "  NO  " in x]
    for _mod, dist, pin, _s in IMPORTS:
        assert "  yes  {} {}".format(dist, pin) in line_for(out, dist)


def test_the_token_is_a_boolean_and_never_printed(world):
    rc, out = run(world)
    blob = "\n".join(out)
    assert TOKEN not in blob and "SENTINEL" not in blob
    assert "ASTRA_DISCORD_TOKEN is set in this shell" in line_for(out, "ASTRA_DISCORD_TOKEN")
    # an error path prints no more of it
    rc, out = run(world, import_module=make_importer(missing=("discord",)))
    assert TOKEN not in "\n".join(out)


@pytest.mark.parametrize("value", [None, "", "   "])
def test_no_token_is_a_no(world, value):
    env = dict(world.env)
    if value is None:
        env.pop("ASTRA_DISCORD_TOKEN")
    else:
        env["ASTRA_DISCORD_TOKEN"] = value
    rc, out = run(world, env=env)
    assert rc == 2 and "  NO   ASTRA_DISCORD_TOKEN is set" in line_for(out, "ASTRA_DISCORD_TOKEN")
    assert "PowerShell" in line_for(out, "ASTRA_DISCORD_TOKEN") and out[-1].endswith("NOT READY -- fix the NO lines above")


def test_a_missing_library_is_a_no_that_names_the_voice_venv(world):
    rc, out = run(world, import_module=make_importer(missing=("davey",)))
    assert rc == 2
    ln = line_for(out, "davey is installed")
    assert "  NO  " in ln and "venv-voice" in ln and "ModuleNotFoundError" in ln


def test_the_hard_pins_are_a_no_and_the_soft_ones_a_note(world):
    rc, out = run(world, import_module=make_importer(versions={"discord": "2.8.0"}))
    assert rc == 2 and "  NO  " in line_for(out, "discord.py 2.8.0 (pinned 2.7.1)")
    rc, out = run(world, import_module=make_importer(versions={"davey": "0.2.0"}))
    assert rc == 2 and "  NO  " in line_for(out, "davey 0.2.0")
    rc, out = run(world, import_module=make_importer(versions={"nacl": "1.6.0"}))
    assert rc == 2
    rc, out = run(world, import_module=make_importer(versions={"numpy": "2.0.0", "scipy": "1.99"}))
    assert rc == 0
    ln = line_for(out, "numpy 2.0.0")
    assert "  yes  " in ln and "only a note" in ln


def test_a_library_with_no_version_attribute_uses_the_metadata_lookup(world):
    imp = make_importer(versions={"piper": None})
    rc, out = run(world, import_module=imp, version_of=lambda dist: "1.7.0" if dist == "piper-tts" else "")
    assert rc == 0 and "  yes  piper-tts 1.7.0" in line_for(out, "piper-tts")
    rc, out = run(world, import_module=imp, version_of=lambda dist: "")
    assert rc == 0 and "(version unknown)" in line_for(out, "piper-tts")


def test_psutil_is_optional(world):
    rc, out = run(world, import_module=make_importer(missing=("psutil",)))
    assert rc == 0
    assert "  --   psutil" in line_for(out, "psutil") and "optional" in line_for(out, "psutil")


# ------------------------------------------------------------------ libopus
def test_libopus_must_load(world):
    rc, out = run(world, import_module=make_importer(opus_loaded=False))
    # _load_default() says True but is_loaded() stays False: not loaded
    assert rc == 2 and "  NO  " in line_for(out, "libopus")


def test_load_opus_paths():
    ok = SimpleNamespace(is_loaded=lambda: True)
    assert load_opus(lambda n: ok) == (True, "already loaded")
    state = {"loaded": False}

    def loader():
        state["loaded"] = True
        return True
    lazy = SimpleNamespace(is_loaded=lambda: state["loaded"], _load_default=loader)
    good, why = load_opus(lambda n: lazy)
    assert good and "ships with discord.py" in why
    nope = SimpleNamespace(is_loaded=lambda: False, _load_default=lambda: False)
    assert load_opus(lambda n: nope) == (False, "libopus did not load")
    noloader = SimpleNamespace(is_loaded=lambda: False)
    assert load_opus(lambda n: noloader)[0] is False

    def boom(n):
        raise ImportError("no discord")
    assert load_opus(boom)[0] is False

    def raising_loader():
        raise OSError("blocked dll")
    bad = SimpleNamespace(is_loaded=lambda: False, _load_default=raising_loader)
    good, why = load_opus(lambda n: bad)
    assert good is False and "OSError" in why


# ------------------------------------------------------------------ the model files
def test_stt_model_is_found_in_the_hub_cache(tmp_path):
    root = hf_tree(tmp_path)
    path, detail = find_stt_model({"HF_HUB_CACHE": str(root)}, home=str(tmp_path / "nohome"))
    assert path and path.endswith("abc123") and detail == path


def test_the_newest_snapshot_wins_and_an_incomplete_one_is_ignored(tmp_path):
    root = hf_tree(tmp_path, snaps=("old", "new"))
    os.utime(root / "models--Systran--faster-whisper-base" / "snapshots" / "old", (1, 1))
    broken = root / "models--Systran--faster-whisper-base" / "snapshots" / "broken"
    broken.mkdir()
    (broken / "model.bin").write_bytes(b"")                      # empty: not a model
    path, _ = find_stt_model({"HF_HUB_CACHE": str(root)}, home=str(tmp_path))
    assert path.endswith("new")


def test_stt_model_missing_says_where_it_looked(tmp_path):
    path, why = find_stt_model({"HF_HUB_CACHE": str(tmp_path / "empty")}, home=str(tmp_path))
    assert path is None and "models--Systran--faster-whisper-base" in why and "empty" in why


def test_stt_model_by_size_name_repo_id_or_folder(tmp_path):
    root = hf_tree(tmp_path, name="models--Systran--faster-whisper-small.en")
    env = {"HF_HUB_CACHE": str(root), "ASTRA_VOICE_STT_MODEL": "small.en"}
    assert find_stt_model(env, home=str(tmp_path))[0]
    env["ASTRA_VOICE_STT_MODEL"] = "Systran/faster-whisper-small.en"
    assert find_stt_model(env, home=str(tmp_path))[0]
    env["ASTRA_VOICE_STT_MODEL"] = "base"
    assert find_stt_model(env, home=str(tmp_path))[0] is None      # only small.en is cached
    folder = tmp_path / "mymodel"
    folder.mkdir()
    (folder / "model.bin").write_bytes(b"x")
    (folder / "config.json").write_bytes(b"{}")
    env["ASTRA_VOICE_STT_MODEL"] = str(folder)
    assert find_stt_model(env, home=str(tmp_path)) == (str(folder), str(folder))
    (folder / "config.json").unlink()
    assert find_stt_model(env, home=str(tmp_path))[0] is None
    env["ASTRA_VOICE_STT_MODEL"] = str(tmp_path / "no" / "such" / "dir")
    assert find_stt_model(env, home=str(tmp_path))[0] is None


def test_hf_cache_roots_order(tmp_path):
    env = {"HF_HUB_CACHE": "a", "HUGGINGFACE_HUB_CACHE": "b", "HF_HOME": "c"}
    assert hf_cache_roots(env, home="H") == ["a", "b", os.path.join("c", "hub"),
                                             os.path.join("H", ".cache", "huggingface", "hub")]
    assert hf_cache_roots({}, home="H") == [os.path.join("H", ".cache", "huggingface", "hub")]


def test_stt_missing_is_a_no_in_the_check(world, tmp_path):
    env = dict(world.env, HF_HUB_CACHE=str(tmp_path / "nothing"))
    rc, out = run(world, env=env)
    assert rc == 2 and "  NO  " in line_for(out, "STT model")


def test_piper_voice_needs_the_onnx_and_its_json(tmp_path):
    repo = piper_tree(tmp_path)
    path, _ = find_piper_voice({}, str(repo))
    assert path == str(repo / "en_GB-alba-medium.onnx")
    (repo / "en_GB-alba-medium.onnx.json").unlink()
    path, why = find_piper_voice({}, str(repo))
    assert path is None and ".onnx.json is missing" in why
    repo2 = piper_tree(tmp_path / "x", onnx=False)
    assert "is missing" in find_piper_voice({}, str(repo2))[1]
    repo3 = piper_tree(tmp_path / "y")
    (repo3 / "en_GB-alba-medium.onnx").write_bytes(b"")
    assert "is empty" in find_piper_voice({}, str(repo3))[1]


def test_piper_voice_override(tmp_path):
    repo = piper_tree(tmp_path, onnx=False, js=False)
    other = tmp_path / "other.onnx"
    other.write_bytes(b"x")
    (tmp_path / "other.onnx.json").write_bytes(b"{}")
    assert find_piper_voice({"ASTRA_VOICE_PIPER_VOICE": str(other)}, str(repo))[0] == str(other)
    (repo / "rel.onnx").write_bytes(b"x")
    (repo / "rel.onnx.json").write_bytes(b"{}")
    assert find_piper_voice({"ASTRA_VOICE_PIPER_VOICE": "rel.onnx"}, str(repo))[0] == str(repo / "rel.onnx")


def test_piper_missing_is_a_no_in_the_check(world, tmp_path):
    rc, out = run(world, repo=str(tmp_path / "norepo"))
    assert rc == 2 and "  NO  " in line_for(out, "Piper voice")


# ------------------------------------------------------------------ memory
def test_free_ram_against_the_join_threshold(world):
    rc, out = run(world, free_ram=lambda: int(1.4 * GB))
    ln = line_for(out, "(needs")
    assert rc == 2 and "  NO  " in ln and "1.40 GB" in ln and "1.50 GB" in ln
    rc, out = run(world, free_ram=lambda: int(1.5 * GB))
    assert rc == 0 and "  yes  " in line_for(out, "(needs")
    rc, out = run(world, free_ram=lambda: None)
    assert rc == 2 and "free RAM ?" in line_for(out, "(needs")


def test_the_threshold_can_be_moved_from_the_environment():
    assert min_free_bytes({}) == astra_voice.JOIN_MIN_FREE_BYTES == int(1.5 * GB)
    assert min_free_bytes({"ASTRA_VOICE_MIN_FREE_GB": "0.5"}) == int(0.5 * GB)
    assert min_free_bytes({"ASTRA_VOICE_MIN_FREE_GB": "junk"}) == int(1.5 * GB)
    assert min_free_bytes({"ASTRA_VOICE_MIN_FREE_GB": "-1"}) == int(1.5 * GB)


def test_a_lowered_threshold_changes_the_verdict(world):
    env = dict(world.env, ASTRA_VOICE_MIN_FREE_GB="0.5")
    rc, out = run(world, env=env, free_ram=lambda: 1 * GB)
    assert rc == 0 and "needs 0.50 GB" in line_for(out, "(needs")


def test_free_ram_bytes_reports_a_sane_number():
    n = free_ram_bytes()
    assert n is None or 0 < n < 4096 * GB


# ------------------------------------------------------------------ one voice process
def test_another_voice_process_is_a_no_and_exit_three(world):
    path = lock.lock_path(world.directory)
    fd = lock.try_lock(path)
    assert fd is not None
    try:
        rc, out = run(world)
        ln = line_for(out, "no other voice process")
        assert rc == 3 and "  NO  " in ln and "one IS running" in ln and str(os.getpid()) in ln
    finally:
        lock.unlock(fd)
    rc, out = run(world)
    assert rc == 0 and "  yes  no other voice process" in line_for(out, "no other voice process")


def test_the_check_does_not_keep_the_lock(world):
    run(world)
    run(world)
    fd = lock.try_lock(lock.lock_path(world.directory))
    assert fd is not None
    lock.unlock(fd)


def test_lock_idiom(tmp_path):
    p = lock.lock_path(str(tmp_path / "d"))
    assert p.endswith("voice.lock")
    assert not lock.held_by_other(p)
    fd = lock.try_lock(p)
    assert fd is not None
    assert lock.try_lock(p) is None                               # a second take fails, even from this process
    assert lock.held_by_other(p) is True
    assert lock.holder_pid(p) == os.getpid()
    lock.unlock(fd)
    assert lock.held_by_other(p) is False
    fd2 = lock.try_lock(p)                                        # released: a new holder may take it
    assert fd2 is not None
    lock.unlock(fd2)


def test_lock_across_processes(tmp_path):
    p = lock.lock_path(str(tmp_path / "d"))
    code = ("import os, sys, time; sys.path.insert(0, {root!r}); from astra_voice import lock; "
            "fd = lock.try_lock({p!r}); print('held', os.getpid() if fd else 0, flush=True); time.sleep(8)").format(
                root=astra_voice.package_root(), p=p)
    child = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    real_pid = None
    try:
        word, pid = child.stdout.readline().split()
        real_pid = int(pid)
        assert word == "held" and real_pid > 0
        assert lock.held_by_other(p) is True
        # the pid the interpreter reports, not child.pid: a venv's python.exe is a launcher
        assert lock.holder_pid(p) == real_pid
    finally:
        # kill the HOLDER (on Windows that is TerminateProcess: a hard kill, no cleanup runs), not
        # just the launcher Popen started
        if real_pid:
            try:
                os.kill(real_pid, signal.SIGTERM)
            except OSError:
                pass
        child.kill()
        child.wait(timeout=10)
    deadline = time.time() + 10
    while lock.held_by_other(p) and time.time() < deadline:
        time.sleep(0.05)
    assert lock.held_by_other(p) is False                          # a killed holder leaves nothing behind


# ------------------------------------------------------------------ the other builders' parts
@pytest.mark.parametrize("part", ["recv", "segment", "stt", "tts_source"])
def test_every_part_is_required_since_the_trees_were_merged(world, part):
    # before the merge these four were "not built yet" and tolerated; a part that vanished from the merged
    # package must fail the check, not be shrugged off as unbuilt
    rc, out = run(world, import_module=make_importer(missing=("astra_voice." + part,)))
    ln = line_for(out, "astra_voice." + part)
    assert rc == 2 and "  NO  " in ln and "not built yet" not in ln
    rc, out = run(world)
    assert rc == 0 and "  yes  astra_voice.{} imports".format(part) in line_for(out, "astra_voice." + part)


def test_a_broken_part_is_a_no_with_the_reason(world):
    rc, out = run(world, import_module=make_importer(broken=("astra_voice.stt",)))
    ln = line_for(out, "astra_voice.stt")
    assert rc == 2 and "  NO  " in ln and "ModuleNotFoundError" in ln and "torch" in ln


def test_private_api_drift_is_a_no_and_names_what_moved(world):
    moved = lambda: {"ok": False, "checks": [("a", True, ""), ("VoiceConnectionState.dave_session", False, "")],
                     "failed": ["VoiceConnectionState.dave_session"]}
    rc, out = run(world, api_check=moved)
    ln = line_for(out, "private APIs")
    assert rc == 2 and "  NO  " in ln and "VoiceConnectionState.dave_session" in ln and "2 checks" in ln
    fine = lambda: {"ok": True, "checks": [("a", True, "")], "failed": []}
    rc, out = run(world, api_check=fine)
    assert rc == 0 and "  yes  receive-path private APIs (1 checks)" in line_for(out, "private APIs")


def test_a_private_api_check_that_cannot_run_is_a_no_not_a_traceback(world):
    def boom():
        raise ModuleNotFoundError("No module named 'discord'")
    rc, out = run(world, api_check=boom)
    ln = line_for(out, "private APIs could be checked")
    assert rc == 2 and "  NO  " in ln and "voice venv" in ln


def test_the_real_private_api_check_passes_in_the_voice_venv():
    # not a fake: the installed discord.py 2.7.1 and davey 0.1.6 still have every name the receive path uses
    from astra_voice.check import real_api_check
    res = real_api_check()
    assert res["ok"], res["failed"]


def test_my_own_parts_missing_is_a_no(world):
    rc, out = run(world, import_module=make_importer(missing=("astra_voice.calllog",)))
    assert rc == 2 and "  NO  " in line_for(out, "astra_voice.calllog")


def test_real_parts_import_for_real():
    # the parts this package ships import without the heavy libraries
    import importlib
    for part in check_mod.PARTS_OWN:
        importlib.import_module("astra_voice." + part)


# ------------------------------------------------------------------ output and exit codes
def test_output_is_ascii_prefixed_and_one_line_each(world):
    rc, out = run(world)
    for ln in out:
        ln.encode("ascii")
        assert ln.startswith("[VOICE] ") and "\n" not in ln


def test_default_output_goes_to_stdout_with_a_timestamp(world, capsys):
    kw = dict(env=world.env, import_module=make_importer(), version_of=lambda d: "", free_ram=lambda: 3 * GB,
              directory=world.directory, repo=world.repo, home=world.home)
    assert check(["--check"], **kw) == 0
    text = capsys.readouterr().out
    assert "[VOICE] " in text and "READY" in text and TOKEN not in text


def test_a_check_that_fails_in_several_ways_lists_all_of_them(world):
    env = {"HF_HUB_CACHE": "nowhere"}
    rc, out = run(world, env=env, free_ram=lambda: 1 * GB, import_module=make_importer(missing=("scipy",)),
                  repo="nowhere")
    assert rc == 2
    nos = [x for x in out if "  NO  " in x]
    assert len(nos) >= 5, nos


# ------------------------------------------------------------------ the CLI and the paths
def test_cli_version_and_usage(capsys):
    assert cli_main(["--version"]) == 0
    assert astra_voice.__version__ in capsys.readouterr().out
    assert cli_main([]) == 2
    assert "--check" in capsys.readouterr().out
    assert cli_main(["--bogus"]) == 2


def test_cli_check_runs_the_check(monkeypatch):
    seen = {}

    def fake_check(argv):
        seen["argv"] = argv
        return 7
    monkeypatch.setattr(check_mod, "check", fake_check)
    assert cli_main(["--check"]) == 7 and seen["argv"] == ["--check"]


def test_cli_as_a_subprocess_in_the_wrong_venv_fails_with_a_clear_no_and_never_prints_the_token(tmp_path):
    env = dict(os.environ, ASTRA_DISCORD_TOKEN=TOKEN, ASTRA_VOICE_DIR=str(tmp_path / "v"),
               PYTHONIOENCODING="utf-8", HF_HUB_OFFLINE="1", PYTHONDONTWRITEBYTECODE="1",
               ASTRA_VOICE_MIN_FREE_GB="0")
    r = subprocess.run([sys.executable, "-m", "astra_voice", "--check"], cwd=astra_voice.package_root(), env=env,
                       capture_output=True, text=True, timeout=240)
    out = r.stdout + r.stderr
    assert TOKEN not in out
    assert "[VOICE]" in out and ("READY" in out)
    assert r.returncode in (0, 2)                                  # 0 only in the voice venv; 2 anywhere else
    if r.returncode == 2:
        assert "  NO  " in out and "NOT READY" in out


def test_path_rules(tmp_path, monkeypatch):
    assert os.path.isfile(os.path.join(astra_voice.package_root(), "astra_voice", "__init__.py"))
    assert astra_voice.voice_dir({"ASTRA_VOICE_DIR": "X"}) == "X"
    d = astra_voice.voice_dir({})
    assert d == os.path.join(astra_voice.package_root(), "astra_workspace", "discord", "voice")
    assert astra_voice.repo_root({"ASTRA_VOICE_REPO": "R"}) == "R"
    fake = tmp_path / "pkgroot"
    (fake / "astra_voice").mkdir(parents=True)
    (fake / "astra_discord.py").write_text("# her bridge")
    monkeypatch.setattr(astra_voice, "package_root", lambda: str(fake))
    assert astra_voice.repo_root({}) == str(fake)                  # inside her repo: the package's parent
    assert astra_voice.voice_dir({}) == os.path.join(str(fake), "astra_workspace", "discord", "voice")


def test_sources_are_ascii_and_lf():
    for name in ("__init__", "__main__", "check", "lock", "calllog", "addressing", "echo", "consent"):
        with open(os.path.join(os.path.dirname(astra_voice.__file__), name + ".py"), "rb") as fh:
            data = fh.read()
        data.decode("ascii")
        assert b"\r" not in data, name
