"""The launcher scripts do what they say (2026-09-30). Every case here RUNS the real .bat in a scratch folder.

What was wrong: setup_git.bat ("safe to re-run") began with `rmdir /s /q .git` and would have erased the whole commit history; reset.bat left the
SQLite databases alone, kept no copy and never checked she was running; an edit to run_astra.bat forced the API mode and the FP8 architect path over
whatever the caller set, which broke the local/alive profiles and made the nightly adapter training pick a base it cannot fine-tune.
None of this starts Astra: the run_astra.bat probe is cut off before the line that would launch anything."""
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(os.name != 'nt', reason='cmd.exe launchers')

BATS = ['setup_env.bat', 'setup_git.bat', 'train_adapter.bat', 'install_comfy_nodes.bat', 'reset.bat', 'run_astra.bat', 'run_overlay.bat']
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')


def _cmd(path, cwd, env=None, extra=()):
    return subprocess.run(['cmd', '/c', str(path), *extra], cwd=str(cwd), capture_output=True, text=True, timeout=120,
                          env=env or GIT_ENV, stdin=subprocess.DEVNULL)


@pytest.fixture
def scratch():
    d = pathlib.Path(tempfile.mkdtemp(prefix='launcher_test_'))
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.mark.parametrize('name', BATS)
def test_every_launcher_is_pure_crlf(name):
    b = (ROOT / name).read_bytes()
    assert b.count(b'\n') == b.count(b'\r\n'), f'{name} has LF-only lines; cmd.exe seeks by byte offset after goto'
    assert b.endswith(b'\r\n')
    b.decode('utf-8')


# --- setup_git.bat ---------------------------------------------------------------------------------------------------

def test_setup_git_never_deletes_a_repo_with_history(scratch):
    (scratch / 'setup_git.bat').write_bytes((ROOT / 'setup_git.bat').read_bytes())
    subprocess.run('git init -q && echo hi > f.txt && git add f.txt && git commit -q -m one', cwd=scratch, shell=True, check=True, env=GIT_ENV)
    head = subprocess.run('git rev-parse HEAD', cwd=scratch, shell=True, capture_output=True, text=True).stdout.strip()
    r = _cmd(scratch / 'setup_git.bat', scratch)
    assert r.returncode == 2 and 'REFUSING' in r.stdout
    assert (scratch / '.git').is_dir()
    assert subprocess.run('git rev-parse HEAD', cwd=scratch, shell=True, capture_output=True, text=True).stdout.strip() == head


def test_setup_git_moves_a_broken_git_aside_with_a_timestamp_and_keeps_it(scratch):
    (scratch / 'setup_git.bat').write_bytes((ROOT / 'setup_git.bat').read_bytes())
    (scratch / '.git').mkdir()
    (scratch / '.git' / 'junk').write_text('not a repo')
    _cmd(scratch / 'setup_git.bat', scratch)
    moved = [p for p in scratch.iterdir() if p.name.startswith('.git.broken-')]
    assert len(moved) == 1 and len(moved[0].name) > len('.git.broken-') + 10
    assert (moved[0] / 'junk').read_text() == 'not a repo'


def test_setup_git_keeps_a_valid_empty_repo(scratch):
    (scratch / 'setup_git.bat').write_bytes((ROOT / 'setup_git.bat').read_bytes())
    subprocess.run('git init -q', cwd=scratch, shell=True, check=True, env=GIT_ENV)
    r = _cmd(scratch / 'setup_git.bat', scratch)
    assert (scratch / '.git').is_dir() and 'no commits yet' in r.stdout


# --- reset.bat -------------------------------------------------------------------------------------------------------

def _reset_tree(scratch):
    (scratch / 'reset.bat').write_bytes((ROOT / 'reset.bat').read_bytes())
    (scratch / 'app_instance.py').write_bytes((ROOT / 'app_instance.py').read_bytes())
    for f in ('astra_memories/a.txt', 'astra_workspace/b/c.txt', 'adapters/x.bin', 'astra_archives/z.txt', 'notes_archive/n.txt', 'astra_tools/forged.py',
              'astra_tools/keep.txt', 'tools/self_mod_history.json', 'lessons_learned.txt', 'models/m.gguf', 'known_faces/f.jpg'):
        p = scratch / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('x')
    for f in ('turn_journal.sqlite3', 'turn_journal.sqlite3-wal', 'noted.jsonl', 'traits.json', 'people.json', 'permissions.json',
              'en_GB-alba-medium.onnx.json', 'config.py', 'run_astra.bat'):
        (scratch / f).write_text('x')


def _files(d):
    return sorted(str(p.relative_to(d)) for p in pathlib.Path(d).rglob('*') if p.is_file())


def _reset_env(confirm=None):
    env = dict(os.environ, ASTRA_RESET_NOPAUSE='1')
    if confirm:
        env['ASTRA_RESET_CONFIRM'] = confirm
    return env


def test_reset_aborts_on_anything_but_reset(scratch):
    _reset_tree(scratch)
    before = _files(scratch)
    r = _cmd(scratch / 'reset.bat', scratch, _reset_env('please'))
    assert r.returncode == 0 and 'Aborted' in r.stdout and _files(scratch) == before


def test_reset_refuses_while_she_is_running_by_the_apps_own_mutex(scratch):
    _reset_tree(scratch)
    before = _files(scratch)
    holder = subprocess.Popen([sys.executable, '-c',
                               f"import sys,time; sys.path.insert(0, r'{ROOT}'); import app_instance; "
                               f"assert app_instance.acquire_app_instance(r'{scratch}'); print('held', flush=True); time.sleep(60)"],
                              stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == 'held'
        r = _cmd(scratch / 'reset.bat', scratch, _reset_env('RESET'))
        assert r.returncode == 3 and 'REFUSING' in r.stdout
        assert _files(scratch) == before
    finally:
        holder.kill()
        holder.wait()


def test_reset_moves_everything_including_the_databases_and_loses_nothing(scratch):
    _reset_tree(scratch)
    before = set(_files(scratch))
    r = _cmd(scratch / 'reset.bat', scratch, _reset_env('RESET'))
    assert r.returncode == 0 and 'virgin again' in r.stdout and 'INCOMPLETE' not in r.stdout
    after = _files(scratch)
    backups = [p.name for p in scratch.iterdir() if p.name.startswith('_reset_backup_')]
    assert len(backups) == 1
    prefix = backups[0] + os.sep
    stayed = {f for f in after if not f.startswith('_reset_backup_')}
    moved = {f[len(prefix):] for f in after if f.startswith(prefix)}
    # kept: code, config, launcher, models, faces, the Piper config, and what Jasper has allowed her
    assert {'config.py', 'run_astra.bat', 'permissions.json', 'en_GB-alba-medium.onnx.json', 'models\\m.gguf', 'known_faces\\f.jpg', 'astra_tools\\keep.txt'} <= stayed
    # moved: her experience, and (the old gap) the SQLite databases and their write-ahead files
    assert {'turn_journal.sqlite3', 'turn_journal.sqlite3-wal', 'people.json', 'traits.json', 'noted.jsonl', 'astra_memories\\a.txt', 'adapters\\x.bin',
            'astra_workspace\\b\\c.txt', 'astra_tools\\forged.py', 'tools\\self_mod_history.json', 'lessons_learned.txt'} <= moved
    assert not (before - stayed - moved), 'a reset must never delete anything'
    assert all((scratch / d).is_dir() for d in ('astra_memories', 'astra_workspace', 'astra_tools', 'astra_archives'))


# --- run_astra.bat: ONE launcher, profile by argument (2026-09-30) -----------------------------------------------------

def _probe(scratch, profile=None, env_extra=None):
    """Run the settings part of run_astra.bat (cut before the line that would launch anything) with an optional profile argument; returns
    (exit code, stdout, the ASTRA_* environment it leaves)."""
    for m in ('ministral-3-3b', 'ministral-3-3b-bf16', 'ministral-3-8b-bf16'):
        d = scratch / 'models' / m
        d.mkdir(parents=True, exist_ok=True)
        (d / 'config.json').write_text('{}')
    text = (ROOT / 'run_astra.bat').read_bytes().decode('utf-8')
    (scratch / 'probe.bat').write_bytes((text[:text.index('echo [run_astra] cwd=')] + '\r\nset ASTRA_ 2>nul\r\nexit /b 0\r\n').encode('utf-8'))
    env = {k: v for k, v in os.environ.items() if not k.startswith('ASTRA_')}
    env.update(env_extra or {})
    r = _cmd(scratch / 'probe.bat', scratch, env, extra=(profile,) if profile else ())
    return r.returncode, r.stdout, dict(l.split('=', 1) for l in r.stdout.splitlines() if l.startswith('ASTRA_') and '=' in l)


def test_an_ordinary_launch_ignores_a_stale_console(scratch):
    rc, _, env = _probe(scratch, env_extra={'ASTRA_LLM_MODE': 'local', 'ASTRA_MODEL': 'stale-8b', 'ASTRA_ARCHITECT_MODEL_PATH': 'X:\\old8b'})
    assert rc == 0 and env['ASTRA_LLM_MODE'] == 'api'
    assert env['ASTRA_MODEL'] == env['ASTRA_VISION_MODEL'] == 'mistralai/ministral-3-3b'
    assert 'ASTRA_LAUNCH_PROFILE' not in env


def test_the_architect_base_is_the_bf16_copy_so_the_nightly_training_can_fine_tune(scratch):
    _, _, env = _probe(scratch)
    assert env['ASTRA_ARCHITECT_MODEL_PATH'].endswith('ministral-3-3b-bf16')       # the FP8 download cannot be fine-tuned


def test_the_local_profile_keeps_local_mode(scratch):
    rc, _, env = _probe(scratch, 'local')
    assert rc == 0 and env['ASTRA_LLM_MODE'] == 'local' and env['ASTRA_LAUNCH_PROFILE'] == 'local'
    assert 'ASTRA_MODEL' not in env and 'ASTRA_ARCHITECT_MODEL_PATH' not in env          # a profile forces nothing the caller set; the API defaults are not applied


def test_the_alive_profile_keeps_its_8b_model_and_path_and_its_flags(scratch):
    rc, _, env = _probe(scratch, 'alive')
    assert rc == 0 and env['ASTRA_LLM_MODE'] == 'local' and env['ASTRA_LAUNCH_PROFILE'] == 'alive'
    assert env['ASTRA_MODEL'] == 'ministral-3-8b-bf16' and env['ASTRA_ARCHITECT_MODEL_PATH'].endswith('ministral-3-8b-bf16')
    assert env['ASTRA_ARCHITECT_NO_ADAPTER'] == '1' and env['ASTRA_TRAIN_ON_SLEEP'] == '0' and env['ASTRA_PERSONA_ESCROW'] == '1'


def test_a_restart_comes_back_in_the_profile_she_left_in(scratch):
    """app.py's respawn and the exit-42 sleep re-enter run_astra.bat with no argument and the profile in the environment."""
    rc, _, env = _probe(scratch, env_extra={'ASTRA_LAUNCH_PROFILE': 'alive'})
    assert rc == 0 and env['ASTRA_LAUNCH_PROFILE'] == 'alive' and env['ASTRA_MODEL'] == 'ministral-3-8b-bf16'
    rc, _, env = _probe(scratch, env_extra={'ASTRA_LAUNCH_PROFILE': 'local'})
    assert env['ASTRA_LLM_MODE'] == 'local' and env['ASTRA_LAUNCH_PROFILE'] == 'local'


def test_an_explicit_argument_beats_an_inherited_profile_and_api_clears_it(scratch):
    rc, _, env = _probe(scratch, 'api', env_extra={'ASTRA_LAUNCH_PROFILE': 'alive', 'ASTRA_LLM_MODE': 'local', 'ASTRA_MODEL': 'ministral-3-8b-bf16'})
    assert rc == 0 and env['ASTRA_LLM_MODE'] == 'api' and env['ASTRA_MODEL'] == 'mistralai/ministral-3-3b' and 'ASTRA_LAUNCH_PROFILE' not in env


def test_an_unknown_profile_stops_with_a_message_and_starts_nothing(scratch):
    rc, out, env = _probe(scratch, 'nonsense')
    assert rc == 2 and 'unknown profile "nonsense"' in out and not env


def test_there_is_exactly_one_launcher_and_the_restart_names_it():
    assert not (ROOT / 'run_astra_alive.bat').exists() and not (ROOT / 'run_astra_local.bat').exists()
    app_src = (ROOT / 'app.py').read_text(encoding='utf-8')
    assert '"run_astra.bat")' in app_src and 'respawned via run_astra.bat' in app_src
    training = (ROOT / 'tools' / 'three_axis_training.py').read_text(encoding='utf-8')
    assert 'run_astra_alive.bat' not in training and 'ROOT / "run_astra.bat")' in training    # a hashed training dependency must exist


# --- install_comfy_nodes.bat -----------------------------------------------------------------------------------------

def test_the_comfy_installer_uses_the_configured_folder_and_replaces_its_own_link(scratch):
    (scratch / 'inst.bat').write_bytes((ROOT / 'install_comfy_nodes.bat').read_bytes())
    (scratch / 'astra_comfy').mkdir()
    (scratch / 'astra_comfy' / 'node.py').write_text('x')
    comfy = scratch / 'ComfyUI'
    (comfy / 'custom_nodes').mkdir(parents=True)
    env = dict(os.environ, ASTRA_COMFY_DIR=str(comfy))
    target = comfy / 'custom_nodes' / 'astra_comfy'
    try:
        assert _cmd(scratch / 'inst.bat', scratch, env).returncode == 0
        assert (target / 'node.py').exists()
        assert _cmd(scratch / 'inst.bat', scratch, env).returncode == 0                # a second run replaces the link
        assert (scratch / 'astra_comfy' / 'node.py').exists()                          # and never touches the source
        missing = _cmd(scratch / 'inst.bat', scratch, dict(os.environ, ASTRA_COMFY_DIR=str(scratch / 'nope')))
        assert missing.returncode == 1 and 'not found' in missing.stdout
    finally:
        subprocess.run(['cmd', '/c', 'rmdir', str(target)], capture_output=True)       # remove the junction itself, never its contents
