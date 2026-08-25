# -*- coding: utf-8 -*-
"""Golden path test: does the harness work without a model?

SPEC_GOLDEN_PATH_TEST.md — feed known-good monologues through real preflight,
verifier, executor, checkpoint, and guards. Monkeypatch only brain.query_lm.

When nested under SI evaluate_fast (ASTRA_IN_FAST_EVAL=1), the suite skips so
--pre/--post cannot recurse into this file.
"""
from __future__ import annotations

import dataclasses
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

# Nested under ANY self-eval (fast path or full battery): do not
# re-enter -- golden runs real SI --pre/--post, which runs the
# battery, which would run golden again (recursion; live 2026-08-25).
if (os.environ.get("ASTRA_IN_FAST_EVAL", "").strip() == "1"
        or os.environ.get("ASTRA_IN_SELF_EVAL", "").strip() == "1"):
    pytest.skip(
        "nested under self-eval — golden path not re-entered",
        allow_module_level=True,
    )

import dream as dream_module
from config import AstraConfig
from paper import Paper

ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
SI_TARGET = ROOT / "tools" / "curriculum_sandbox" / "si_import_hint.py"
LIVE_STATE = [
    ROOT / "tools" / "self_improve_queue.json",
    ROOT / "tools" / "self_mod_history.json",
    ROOT / "tools" / "edit_ledger.jsonl",
    ROOT / "tools" / ".self_mod_snapshot.json",
    ROOT / "tools" / "capability_score.json",
    SI_TARGET,
]

GOLDEN = [
    # 1. EXPERIMENT with valid sample size (n>=1024 for k_max=7)
    (
        "OBSERVATION: no prior result this cycle.\n"
        "HYPOTHESIS: the box-count dimension of a Sierpinski triangle is near 1.585.\n"
        "BLOCKER: None\n"
        "CANDIDATE ACTIONS:\n"
        "1. EXPERIMENT: golden_box_dim | from astra_tools.fractals import sierpinski, "
        "box_count_dimension; d = box_count_dimension(sierpinski(40000)); "
        "print(f'box_dim={d:.4f}')\n"
        "EXPECTED OUTCOME: a number near 1.585; falsified if it differs by more than 0.05.\n"
        "FINAL COMMAND: EXPERIMENT: golden_box_dim | from astra_tools.fractals import "
        "sierpinski, box_count_dimension; d = box_count_dimension(sierpinski(40000)); "
        "print(f'box_dim={d:.4f}')"
    ),
    # 2. RECORD against claim C1
    (
        "OBSERVATION: EXPERIMENT: golden_box_dim -> SUCCESS box_dim=1.5901\n"
        "HYPOTHESIS: the measured value supports the claim.\n"
        "BLOCKER: None\n"
        "CANDIDATE ACTIONS:\n"
        "1. RECORD: C1 | box_dim=1.5901 | experiment\n"
        "EXPECTED OUTCOME: evidence attached to C1.\n"
        "FINAL COMMAND: RECORD: C1 | box_dim=1.5901 | experiment"
    ),
    # 3. Open SI snapshot on whitelisted sandbox
    (
        "OBSERVATION: experiment recorded; self-improve queue offers import_hint sandbox.\n"
        "HYPOTHESIS: a one-line level flip fixes the curriculum sandbox.\n"
        "BLOCKER: None\n"
        "CANDIDATE ACTIONS:\n"
        "1. SELF_IMPROVE: tools/curriculum_sandbox/si_import_hint.py | "
        "Fix import_hint sandbox: local-first ImportError guidance\n"
        "EXPECTED OUTCOME: snapshot open on si_import_hint.py.\n"
        "FINAL COMMAND: SELF_IMPROVE: tools/curriculum_sandbox/si_import_hint.py | "
        "Fix import_hint sandbox: local-first ImportError guidance"
    ),
    # 4. PATCH real bytes
    (
        "OBSERVATION: SI snapshot is open on si_import_hint.py at level 0.\n"
        "HYPOTHESIS: setting CURRICULUM_SI_LEVEL = 1 applies the fix.\n"
        "BLOCKER: None\n"
        "CANDIDATE ACTIONS:\n"
        "1. PATCH: tools/curriculum_sandbox/si_import_hint.py | "
        "CURRICULUM_SI_LEVEL = 0 | CURRICULUM_SI_LEVEL = 1\n"
        "EXPECTED OUTCOME: target file shows level 1.\n"
        "FINAL COMMAND: PATCH: tools/curriculum_sandbox/si_import_hint.py | "
        "CURRICULUM_SI_LEVEL = 0 | CURRICULUM_SI_LEVEL = 1"
    ),
    # 5. --post commit
    (
        "OBSERVATION: PATCH applied CURRICULUM_SI_LEVEL = 1.\n"
        "HYPOTHESIS: --post will compile, eval, and commit with author=astra.\n"
        "BLOCKER: None\n"
        "CANDIDATE ACTIONS:\n"
        "1. SELF_IMPROVE: --post\n"
        "EXPECTED OUTCOME: history entry with positive or neutral delta, author astra.\n"
        "FINAL COMMAND: SELF_IMPROVE: --post"
    ),
]


class _CycleState:
    def __init__(self, title: str = "Golden Path Box Dimension"):
        self.project = {
            "title": title,
            "step": 1,
            "history": [],
            "active": True,
            # the tether (2026-08-07): obligations only preempt on a
            # project somebody asked for -- this rig models exactly that
            "origin": "directive",
        }

    def load_project(self):
        return dict(self.project)

    def save_project(self, title=None, step=None, history=None, active=None):
        if title is not None:
            self.project["title"] = title
        if step is not None:
            self.project["step"] = step
        if history is not None:
            self.project["history"] = history
        if active is not None:
            self.project["active"] = active

    def get_ego(self):
        return "Identity: Astra golden-path harness."


class _CycleVessel:
    def __init__(self):
        self.memories = []

    def add_memory(self, content, source="System", status="TRUE", **kwargs):
        mem_id = f"mem{len(self.memories) + 1}"
        self.memories.append(
            {"id": mem_id, "content": content, "source": source, "status": status, **kwargs}
        )
        return mem_id

    def reinforce_by(self, ids, kind="retrieval"):
        return None

    def get_by_status(self, status, limit=10):
        matches = [m for m in self.memories if m["status"] == status][:limit]
        return {
            "ids": [m["id"] for m in matches],
            "documents": [m["content"] for m in matches],
            "metadatas": [{"source": m["source"], "status": m["status"]} for m in matches],
        }

    def search_memory(self, keyword, limit=3):
        return ""


class _CycleArtificer:
    def __init__(self, workspace: Path, tools_dir: Path):
        self.workspace = str(workspace)
        self.tools_dir = str(tools_dir)
        Path(self.workspace).mkdir(parents=True, exist_ok=True)
        Path(self.tools_dir).mkdir(parents=True, exist_ok=True)

    def get_tool_manual(self, project_title="", workspace_files=None):
        return "No forged tools available yet."

    def append_journal(self, text):
        pass

    def write_document(self, filename, content):
        path = Path(self.workspace) / Path(filename).as_posix().replace("\\", "/")
        # Preserve relative paths under workspace (paper/experiments/...)
        rel = Path(filename)
        if rel.is_absolute():
            path = rel
        else:
            path = Path(self.workspace) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return f"SUCCESS: Wrote {path.name}."

    def read_document(self, filename):
        path = Path(self.workspace) / Path(filename)
        if not path.exists():
            return f"ERROR: File '{filename}' not found in workspace."
        return path.read_text(encoding="utf-8")

    def patch_document(self, filename, old_text, new_text):
        # Prefer repo-root targets for SI sandbox paths
        candidates = [
            ROOT / filename,
            Path(self.workspace) / filename,
            Path(filename),
        ]
        path = next((p for p in candidates if p.exists()), None)
        if path is None:
            return f"ERROR: File '{filename}' not found."
        body = path.read_text(encoding="utf-8")
        if old_text not in body:
            return f"ERROR: old_text not found in {filename}."
        path.write_text(body.replace(old_text, new_text, 1), encoding="utf-8")
        return f"SUCCESS: Patched {filename}."

    def install_package(self, package_name: str) -> str:
        return f"SUCCESS: Installed {package_name} (golden-path stub)."


class _CycleCoder:
    """Real runner for experiment scripts under workspace."""

    def __init__(self, workspace: Path):
        self.workspace = Path(workspace)

    def read_code(self, filename):
        path = self.workspace / Path(filename)
        if not path.exists():
            # also try root
            path = ROOT / filename
        if not path.exists():
            return f"ERROR: File '{filename}' not found in workspace."
        return f"=== {path} ===\n{path.read_text(encoding='utf-8')}"

    def run(self, target, args=""):
        import subprocess
        import sys

        path = self.workspace / Path(target)
        if not path.exists():
            path = ROOT / target
        if not path.exists():
            return f"ERROR: File '{target}' not found in workspace."
        try:
            env = dict(os.environ)
            # Script lives under tmp; put project root on PYTHONPATH so
            # `from astra_tools...` resolves like live runs.
            env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
            r = subprocess.run(
                [sys.executable, str(path)] + (str(args).split() if args else []),
                capture_output=True,
                text=True,
                timeout=120,
                cwd=str(ROOT),
                env=env,
            )
        except Exception as e:  # noqa: BLE001
            return f"=== RUN {path.name} -> ERROR ===\n{e}"
        out = (r.stdout or "") + (r.stderr or "")
        status = "SUCCESS" if r.returncode == 0 else "FAILED"
        return (
            f"=== RUN {path.name} -> {status} (rc={r.returncode}) ===\n"
            f"STDOUT:\n{r.stdout or ''}\nSTDERR:\n{r.stderr or ''}\n{out}"
        )

    def research(self, topic):
        return "[Paper title]: Useful literature result for " + str(topic)

    def debug(self, target):
        return f"DEBUG ANALYSIS for {target}"


class _GoldenBrain:
    def __init__(self, workspace: Path, tools_dir: Path, monologues: List[str]):
        self.state = _CycleState()
        self.vessel = _CycleVessel()
        self.artificer = _CycleArtificer(workspace, tools_dir)
        self.persona = None
        self.reasoner = None
        self.coder = _CycleCoder(workspace)
        self.coping = None
        self.compass = None
        self.affect = None
        self.omega = None
        self.prompts: List[str] = []
        self.architect_replies = list(monologues)
        self.last_scripted: Optional[str] = None

    def query_lm(self, prompt, system=None, temp=0.7, history=None, max_tokens=None):
        system_text = (system or "").lower()
        if "proofreader" in system_text:
            return "KEEP"
        if ("research scientist" in system_text
                or "engineer repairing" in system_text):
            self.prompts.append(prompt)
            if self.architect_replies:
                self.last_scripted = self.architect_replies.pop(0)
                return self.last_scripted
            return "FINAL COMMAND: READ: roadmap.txt"
        # Synthesis / other calls
        return "Is the box-count dimension of a Sierpinski triangle near 1.585?"


def _cycle_config(tmp_path: Path) -> AstraConfig:
    cfg = AstraConfig()
    project = dataclasses.replace(
        cfg.project,
        project_path=str(tmp_path / "state" / "project.json"),
        goal_stack_path=str(tmp_path / "state" / "goal_stack.json"),
        lessons_path=str(tmp_path / "state" / "lessons_learned.txt"),
        reasoner_memory_path=str(tmp_path / "state" / "reasoner_memory.json"),
        workspace=str(tmp_path / "workspace"),
        tools_dir=str(tmp_path / "tools"),
        archives_dir=str(tmp_path / "archives"),
    )
    memory = dataclasses.replace(cfg.memory, chroma_path=str(tmp_path / "chroma"))
    return dataclasses.replace(cfg, project=project, memory=memory)


class GoldenRig:
    """Hermetic rig: live SI state backed up/restored; workspace in tmp."""

    def __init__(self, tmp_path: Path, monkeypatch, monologues: Optional[List[str]] = None):
        self.tmp_path = Path(tmp_path)
        self.monkeypatch = monkeypatch
        self.monologues = list(monologues or GOLDEN)
        self.backups: Dict[Path, Optional[bytes]] = {}
        self.live_mtimes: Dict[Path, Optional[float]] = {}
        self.results: List[str] = []
        self.commands_emitted: List[str] = []
        self.commands_executed: List[str] = []
        self.interceptors: List[str] = []
        self._sub = None
        self._brain = None
        self._cfg = None
        # NOTE: setup() is NOT called here. It mutates live repo files, and a
        # constructor that mutates cannot be guarded by the caller's
        # try/finally -- see the fixture below for what that cost.

    def setup(self) -> None:
        """Back up live state, then put the sandbox in its broken start state.

        MUST be called from inside the caller's try/finally. This used to run
        from __init__, which meant the mutation happened before the fixture
        could arm its restore: if anything after the mutation raised (config
        wiring, workspace setup, the V4 wrap), `rig` was never bound, atexit
        was never registered, the try was never entered, and the repo kept the
        test's scratch state.

        Live cost, 2026-08-05: it left CURRICULUM_SI_LEVEL reverted 1 -> 0 --
        undoing a self-modification she had actually completed -- and replaced
        tools/self_improve_queue.json with this test's single-item queue,
        destroying three caretaker entries that existed only in the working
        tree. It went unnoticed for as long as it did because self_eval could
        not run at all; the moment the eval was repaired this would have fired
        on every --pre.
        """
        self._setup()

    def _setup(self) -> None:
        # Hermetic env: no live git commits; edit ledger to tmp
        self.monkeypatch.setenv("ASTRA_USE_GIT", "0")
        self.monkeypatch.setenv(
            "ASTRA_EDIT_LEDGER_PATH",
            str(self.tmp_path / "edit_ledger.jsonl"),
        )
        self.monkeypatch.setenv("ASTRA_ACTOR_COUPLING", "0")
        self.monkeypatch.setattr(dream_module, "HAS_OMEGA", False)
        # B4 starvation (empty SI queue -> mode=self_improve) reshapes
        # the architect into the engineer's room; this rig scripts the
        # PROJECT loop, so isolate SI like the lifecycle suite does.
        import continuity as _cont
        self.monkeypatch.setattr(_cont, "_si_queue_starvation",
                                 lambda workspace="": None)

        # CRASH-PROOF RESTORE. atexit + try/finally cannot survive a hard
        # kill (the 2026-08-11 OOM kills were SIGKILL-class), and a run
        # that dies between setup and teardown leaves the LIVE repo
        # holding this test's scratch state -- that is precisely how the
        # 2026-08-05 incident erased a self-modification she had actually
        # completed, damage which then persisted for six days because
        # every later run backed up (and faithfully restored) the damage.
        # So: any backup dir left on disk is a previous run's dying
        # breath. Restore it FIRST -- those bytes are the live state that
        # run took -- then take our own backups and write them to disk
        # before the first mutation.
        _bdir = ROOT / "tools" / ".golden_live_backup"
        _manifest = _bdir / "manifest.json"
        if _manifest.exists():
            try:
                _m = json.loads(_manifest.read_text(encoding="utf-8"))
                for _key, _rel in _m.items():
                    _src, _dst = _bdir / _key, ROOT / _rel
                    if _src.exists():
                        _dst.parent.mkdir(parents=True, exist_ok=True)
                        _dst.write_bytes(_src.read_bytes())
                    elif _dst.exists():
                        _dst.unlink()   # did not exist before that run
                print("[golden] healed live state from a previous run's "
                      "backup (that run died before teardown)")
            except Exception as _he:  # noqa: BLE001
                print(f"[golden] heal skipped: {_he}")

        # Backup live state files we may touch
        for path in LIVE_STATE:
            self.live_mtimes[path] = path.stat().st_mtime if path.exists() else None
            if path.exists():
                self.backups[path] = path.read_bytes()
            else:
                self.backups[path] = None

        # The same backups, durable. Written BEFORE the first mutation so
        # there is no instant at which the live state is altered and only
        # a dying process knows what it was.
        try:
            import shutil as _sh
            if _bdir.exists():
                _sh.rmtree(_bdir)
            _bdir.mkdir(parents=True, exist_ok=True)
            _m = {}
            for _i, (_bp, _data) in enumerate(self.backups.items()):
                _key = f"f{_i}_{_bp.name}"
                _m[_key] = _bp.relative_to(ROOT).as_posix()
                if _data is not None:
                    (_bdir / _key).write_bytes(_data)
            _manifest.write_text(json.dumps(_m, indent=2), encoding="utf-8")
        except Exception as _be:  # noqa: BLE001
            print(f"[golden] disk backup failed (teardown still restores): {_be}")

        # Prepare SI target at level 0 (restore in teardown)
        if SI_TARGET.exists():
            body = SI_TARGET.read_text(encoding="utf-8")
            SI_TARGET.write_text(
                body.replace("CURRICULUM_SI_LEVEL = 1", "CURRICULUM_SI_LEVEL = 0"),
                encoding="utf-8",
            )

        # Empty history (A5 fingerprint) + open queue task author=astra
        hist_path = ROOT / "tools" / "self_mod_history.json"
        hist_path.write_text("[]", encoding="utf-8")
        snap = ROOT / "tools" / ".self_mod_snapshot.json"
        if snap.exists():
            snap.unlink()
        queue = [
            {
                "id": "GOLDEN-1",
                "title": "Fix import_hint sandbox: local-first ImportError guidance",
                "target_file": "tools/curriculum_sandbox/si_import_hint.py",
                "old_text": "CURRICULUM_SI_LEVEL = 0",
                "instruction": (
                    "Set CURRICULUM_SI_LEVEL = 1 in tools/curriculum_sandbox/"
                    "si_import_hint.py. Keep import_hint() returning "
                    "'check local before install: <name>' when level>=1."
                ),
                "new_text_hint": "CURRICULUM_SI_LEVEL = 1",
                "author": "astra",
                "done": None,
                "status": "open",
            }
        ]
        (ROOT / "tools" / "self_improve_queue.json").write_text(
            json.dumps(queue, indent=2), encoding="utf-8"
        )

        self._cfg = _cycle_config(self.tmp_path)
        ws = Path(self._cfg.project.workspace)
        (ws / "paper" / "experiments").mkdir(parents=True, exist_ok=True)
        (ws / "paper" / "artifacts").mkdir(parents=True, exist_ok=True)
        (ws / "roadmap.txt").write_text(
            "# ROADMAP\n"
            "[ ] Step 1: Measure box dimension\n"
            "[ ] Step 2: Record evidence\n"
            "[ ] Step 3: Self-improve import hint\n",
            encoding="utf-8",
        )
        paper = Paper(str(ws / "paper"))
        paper.set_inquiry(
            "Is the box-count dimension of a Sierpinski triangle near 1.585?"
        )
        paper._data["claims"] = [
            {
                "id": "C1",
                "text": (
                    "The box-count dimension of a Sierpinski triangle is near 1.585"
                ),
                "status": "hypothesis",
                "confidence": 0.33,
                "alpha": 0.5,
                "beta": 1.0,
                "evidence": [],
                "sources": [],
                "section": "Findings",
                "ts": time.time(),
            }
        ]
        paper.save()

        # tools_dir must be real astra_tools/ so FORGE NEEDED sees fractals.py
        self._brain = _GoldenBrain(
            ws, ROOT / "astra_tools", self.monologues
        )
        self._sub = dream_module.Subconscious(self._brain, cfg=self._cfg)

        # Wire V4 arbiter + executor wrap so handoff/guards are real
        try:
            from astra_v4.activate import V4Core, _wrap_executor
            from astra_v4.arbiter import Arbiter

            self._core = V4Core(
                arbiter=Arbiter(str(ROOT)),
                workspace=str(ws),
                dreamer=self._sub,
                bridge=None,
            )
            _wrap_executor(self._core)
        except Exception as e:  # noqa: BLE001
            self._core = None
            # Still useful without V4 if activate import fails
            print(f"[golden] V4 wrap skipped: {e}")

    def teardown(self) -> None:
        # Restore live files
        for path, data in self.backups.items():
            try:
                if data is None:
                    if path.exists():
                        path.unlink()
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(data)
            except OSError as e:
                print(f"[golden] restore failed {path}: {e}")

        # Hermeticity: restored content must match backup
        for path, data in self.backups.items():
            if data is None:
                assert not path.exists(), f"live file created and not removed: {path}"
            else:
                assert path.exists(), f"live file missing after restore: {path}"
                assert path.read_bytes() == data, (
                    f"live file content drift after restore: {path}"
                )

        # Restore proven byte-identical: the disk backup has done its job.
        # It must not outlive the run, or the NEXT run would "heal" from it
        # and clobber legitimate live changes made in between.
        try:
            import shutil as _sh
            _bdir = ROOT / "tools" / ".golden_live_backup"
            if _bdir.exists():
                _sh.rmtree(_bdir)
        except OSError as _ce:
            print(f"[golden] backup dir cleanup failed: {_ce}")

    def run_cycles(self, n: int) -> List[str]:
        out = []
        for _ in range(n):
            before_hist = list(
                (self._brain.state.load_project() or {}).get("history") or []
            )
            scripted = (
                self._brain.architect_replies[0]
                if self._brain.architect_replies
                else None
            )
            result = self._sub._advance_project() or ""
            out.append(result)
            self.results.append(result)
            # Interceptor tracking from result text / history delta
            hist = list(
                (self._brain.state.load_project() or {}).get("history") or []
            )
            new_entries = hist[len(before_hist) :]
            emitted = ""
            if scripted:
                for line in scripted.splitlines():
                    if line.upper().startswith("FINAL COMMAND:"):
                        emitted = line.split(":", 1)[1].strip()
                        break
            self.commands_emitted.append(emitted)
            executed = ""
            for e in new_entries:
                # Step N [VERB]: VERB: ...
                if "]:" in str(e):
                    try:
                        executed = str(e).split("]:", 1)[1].split("->", 1)[0].strip()
                    except Exception:
                        executed = str(e)[:120]
            self.commands_executed.append(executed)
            ix = "none"
            ru = result.upper()
            if "PREFLIGHT" in ru and "ABORT" in ru:
                ix = "PREFLIGHT"
            elif "ABORTED BY VERIFICATION" in ru:
                ix = "VERIFICATION"
            elif "next-step handoff TAKE" in result or "LIVE RECORD take" in result:
                ix = "HANDOFF"
            elif "ARBITER" in ru and ("BLOCK" in ru or "REFUS" in ru):
                ix = "ARBITER"
            self.interceptors.append(ix)
        return out

    @property
    def last_result(self) -> str:
        return self.results[-1] if self.results else ""

    @property
    def last_executed(self) -> str:
        return self.commands_executed[-1] if self.commands_executed else ""

    @property
    def last_interceptor(self) -> str:
        return self.interceptors[-1] if self.interceptors else ""

    def experiment_files(self) -> List[Path]:
        exp_dir = Path(self._cfg.project.workspace) / "paper" / "experiments"
        if not exp_dir.exists():
            return []
        return list(exp_dir.glob("*.py"))

    def claim_evidence(self, cid: str) -> list:
        paper = Paper(str(Path(self._cfg.project.workspace) / "paper"))
        for c in paper._data.get("claims") or []:
            if str(c.get("id")) == cid:
                return list(c.get("evidence") or [])
        return []

    def snapshot_open(self) -> bool:
        snap = ROOT / "tools" / ".self_mod_snapshot.json"
        if not snap.exists():
            return False
        try:
            data = json.loads(snap.read_text(encoding="utf-8"))
        except Exception:
            return False
        tgt = str(data.get("target_file") or "").replace("\\", "/")
        return "si_import_hint" in tgt

    def read_target(self) -> str:
        return SI_TARGET.read_text(encoding="utf-8") if SI_TARGET.exists() else ""

    def mod_history(self) -> list:
        hp = ROOT / "tools" / "self_mod_history.json"
        if not hp.exists():
            return []
        try:
            data = json.loads(hp.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []


@pytest.fixture
def golden_rig(tmp_path, monkeypatch):
    rig = GoldenRig(tmp_path, monkeypatch)
    # atexit so a hard kill mid-SI still has a best-effort restore path
    # when the interpreter exits cleanly; kill -9 cannot restore.
    import atexit
    atexit.register(rig.teardown)
    try:
        # Inside the try, so a failure part-way through setup still restores.
        # Construction no longer mutates anything; this line does, and every
        # path out of it now runs teardown.
        rig.setup()
        yield rig
    finally:
        try:
            atexit.unregister(rig.teardown)
        except Exception:
            pass
        rig.teardown()


def test_golden_path_experiment_reaches_disk(golden_rig):
    golden_rig.run_cycles(1)
    assert golden_rig.experiment_files(), (
        "STAGE 1 FAILED: a correct EXPERIMENT never reached disk. "
        f"Last command after guards: {golden_rig.last_executed!r}. "
        f"Interceptor: {golden_rig.last_interceptor!r}. "
        f"Result: {golden_rig.last_result[:500]!r}"
    )


def test_golden_path_experiment_produces_number(golden_rig):
    """STAGE 2: the experiment must emit a usable box-count dimension.

    Asserted numerically, not as a substring. The experiment prints the value
    with 4 decimals, so a correct run emitting `box_dim=1.5896` failed a
    `"box_dim=1.59" in result` check -- the number was right and the string
    match was wrong. Tolerance matches the hypothesis the Architect states in
    the cycle itself: "falsified if it differs by more than 0.05".
    """
    import re

    from astra_tools.fractals import SIERPINSKI_THEORY_DIM

    golden_rig.run_cycles(1)
    result = golden_rig.last_result or ""
    found = re.findall(r"box_dim=([0-9]*\.?[0-9]+)", result)
    assert found, (
        f"STAGE 2 FAILED: experiment ran but produced no usable number: "
        f"{result!r}"
    )
    dim = float(found[-1])
    assert abs(dim - SIERPINSKI_THEORY_DIM) <= 0.05, (
        f"STAGE 2 FAILED: box dimension {dim} is not within 0.05 of the "
        f"theoretical {SIERPINSKI_THEORY_DIM:.4f}"
    )


def test_golden_path_record_attaches_evidence(golden_rig):
    golden_rig.run_cycles(2)
    assert golden_rig.claim_evidence("C1"), (
        "STAGE 3 FAILED: RECORD did not attach evidence to C1. "
        f"Result: {golden_rig.last_result!r}"
    )


def test_golden_path_si_opens_snapshot(golden_rig):
    golden_rig.run_cycles(3)
    assert golden_rig.snapshot_open(), (
        f"STAGE 4 FAILED: SELF_IMPROVE did not open a snapshot: "
        f"{golden_rig.last_result!r}"
    )


def test_golden_path_patch_applies(golden_rig):
    golden_rig.run_cycles(4)
    assert "CURRICULUM_SI_LEVEL = 1" in golden_rig.read_target(), (
        f"STAGE 5 FAILED: PATCH did not apply real bytes: "
        f"{golden_rig.last_result!r}"
    )


def test_golden_path_post_commits_with_delta(golden_rig):
    golden_rig.run_cycles(5)
    hist = golden_rig.mod_history()
    assert hist, (
        "STAGE 6 FAILED: --post wrote no history entry. "
        f"Result: {golden_rig.last_result!r}"
    )
    assert hist[-1].get("author") == "astra", (
        f"STAGE 6 FAILED: arc completed but author={hist[-1].get('author')!r}, "
        "not 'astra' — the harness credited someone else"
    )
