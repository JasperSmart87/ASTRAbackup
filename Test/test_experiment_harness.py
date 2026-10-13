import json
import re
from pathlib import Path
from types import SimpleNamespace

from dream_exec import ChainExecutorMixin
from log import _console_safe_text


class FakeArtificer:
    def __init__(self, workspace: Path, install_result: str = "SUCCESS: Installed."):
        self.workspace = str(workspace)
        self.install_result = install_result
        self.installed = []

    def write_document(self, filename: str, body: str) -> str:
        path = Path(self.workspace) / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        return f"SUCCESS: Wrote {filename}."

    def install_package(self, package_name: str) -> str:
        self.installed.append(package_name)
        return self.install_result


class FakeCoder:
    def __init__(self, run_results, debug_result: str = "DEBUG ANALYSIS"):
        self.run_results = list(run_results)
        self.debug_result = debug_result
        self.run_calls = []
        self.debug_calls = []

    def run(self, target: str, args: str = "") -> str:
        self.run_calls.append((target, args))
        if self.run_results:
            return self.run_results.pop(0)
        return "=== RUN target -> SUCCESS (rc=0) ===\nSTDOUT:\nok"

    def debug(self, target: str) -> str:
        self.debug_calls.append(target)
        return self.debug_result


class ResultWritingCoder(FakeCoder):
    def __init__(self, workspace: Path, run_results, result_name: str, payload: dict):
        super().__init__(run_results)
        self.workspace = workspace
        self.result_name = result_name
        self.payload = payload

    def run(self, target: str, args: str = "") -> str:
        result_dir = self.workspace / "paper" / "artifacts"
        result_dir.mkdir(parents=True, exist_ok=True)
        (result_dir / f"{self.result_name}.json").write_text(
            json.dumps(self.payload),
            encoding="utf-8",
        )
        return super().run(target, args)


class Harness(ChainExecutorMixin):
    def __init__(self, workspace: Path, coder: FakeCoder, artificer: FakeArtificer):
        self.brain = SimpleNamespace(coder=coder, artificer=artificer)


def make_harness(tmp_path, run_results, debug_result="DEBUG ANALYSIS", install_result="SUCCESS: Installed."):
    artificer = FakeArtificer(tmp_path, install_result=install_result)
    coder = FakeCoder(run_results, debug_result=debug_result)
    return Harness(tmp_path, coder, artificer), coder, artificer


def artifact(tmp_path, name):
    return json.loads((tmp_path / "paper" / "artifacts" / f"{name}.json").read_text())


def test_experiment_rejects_placeholder_body(tmp_path):
    harness, _, _ = make_harness(tmp_path, [])

    result = harness._execute_architect_command("EXPERIMENT: empty | <script>")

    assert "placeholder" in result or "empty" in result
    assert "RESULT_REF: paper/artifacts/empty.json" in result
    assert artifact(tmp_path, "empty")["status"] == "rejected_placeholder"


def test_experiment_rejects_lowercase_template_placeholder_from_prompt(tmp_path):
    harness, _, _ = make_harness(tmp_path, [])

    result = harness._execute_architect_command(
        "EXPERIMENT: lower_template | <one complete, self-contained python script>"
    )

    assert "empty or only placeholder text" in result
    assert "RESULT_REF: paper/artifacts/lower_template.json" in result
    assert artifact(tmp_path, "lower_template")["status"] == "rejected_placeholder"


def test_experiment_name_only_runs_existing_script(tmp_path):
    script = tmp_path / "paper" / "experiments" / "exp_existing_probe.py"
    script.parent.mkdir(parents=True)
    script.write_text("print('ok')", encoding="utf-8")
    success = "=== RUN exp_existing_probe.py -> SUCCESS (rc=0) ===\nSTDOUT:\nok"
    harness, coder, _ = make_harness(tmp_path, [success])

    result = harness._execute_architect_command("EXPERIMENT: existing_probe")

    assert "SUCCESS: EXPERIMENT 'existing_probe' ran" in result
    assert coder.run_calls == [("paper/experiments/exp_existing_probe.py", "")]
    data = artifact(tmp_path, "existing_probe")
    assert data["status"] == "success"
    assert data["script_path"] == "paper/experiments/exp_existing_probe.py"


def test_experiment_placeholder_body_runs_existing_script(tmp_path):
    script = tmp_path / "paper" / "experiments" / "exp_existing_probe.py"
    script.parent.mkdir(parents=True)
    script.write_text("print('ok')", encoding="utf-8")
    success = "=== RUN exp_existing_probe.py -> SUCCESS (rc=0) ===\nSTDOUT:\nok"
    harness, coder, _ = make_harness(tmp_path, [success])

    result = harness._execute_architect_command(
        "EXPERIMENT: existing_probe | <one complete, self-contained python script>"
    )

    assert "SUCCESS: EXPERIMENT 'existing_probe' ran" in result
    assert coder.run_calls == [("paper/experiments/exp_existing_probe.py", "")]
    data = artifact(tmp_path, "existing_probe")
    assert data["status"] == "success"


def test_experiment_name_only_keeps_legacy_root_script_compatible(tmp_path):
    (tmp_path / "exp_existing_probe.py").write_text("print('ok')", encoding="utf-8")
    success = "=== RUN exp_existing_probe.py -> SUCCESS (rc=0) ===\nSTDOUT:\nok"
    harness, coder, _ = make_harness(tmp_path, [success])

    result = harness._execute_architect_command("EXPERIMENT: existing_probe")

    assert "SUCCESS: EXPERIMENT 'existing_probe' ran" in result
    assert coder.run_calls == [("exp_existing_probe.py", "")]


def test_experiment_cleans_markdown_fence():
    body = ChainExecutorMixin._clean_experiment_body("```python\nprint('ok')\n```")

    assert body == "print('ok')"


def test_experiment_cleans_whole_body_triple_quote_wrapper():
    body = ChainExecutorMixin._clean_experiment_body("'''\nimport math\nprint(math.pi)\n'''")

    assert body == "import math\nprint(math.pi)"


def test_experiment_syntax_preflight_reports_line_and_column(tmp_path):
    harness, _, _ = make_harness(tmp_path, [])

    result = harness._execute_architect_command("EXPERIMENT: bad_syntax | def nope(:\n    pass")

    # run16 folded the dedicated "invalid Python before write"
    # preflight into the one static batch (dream_exec.py:5737-5753), so
    # that literal is stale while the contract is not. The refusal must
    # still be an ERROR that names the parse failure AND its position --
    # the position is what stops her guessing blind at the next cycle.
    assert result.lstrip().upper().startswith("ERROR")
    assert re.search(r"syntax error \(line \d+, col \d+\)", result)
    assert "line 1, col" in result
    assert not (tmp_path / "paper" / "experiments" / "exp_bad_syntax.py").exists()
    data = artifact(tmp_path, "bad_syntax")
    assert data["status"] == "syntax_error"
    assert "line 1, col" in data["debug_summary"]


def test_failed_experiment_returns_run_and_debug_analysis(tmp_path):
    run_result = (
        "=== RUN exp_runtime.py -> FAILED (rc=1, astra_workspace/exp_runtime.py) ===\n"
        "STDERR:\nTraceback (most recent call last):\n"
        "  File \"exp_runtime.py\", line 1, in <module>\n"
        "ValueError: nope"
    )
    debug = (
        "DEBUG ANALYSIS\n"
        "  Exception : ValueError: nope\n"
        "  File      : astra_workspace/exp_runtime.py\n"
        "  Line      : 1\n"
        "  Source    : raise ValueError('nope')"
    )
    harness, coder, _ = make_harness(tmp_path, [run_result], debug_result=debug)

    result = harness._execute_architect_command("EXPERIMENT: runtime | raise ValueError('nope')")

    assert "ERROR: EXPERIMENT 'runtime' failed" in result
    assert "RUN OUTPUT:" in result
    assert "DEBUG OUTPUT:" in result
    assert "ValueError: nope" in result
    assert coder.debug_calls == ["paper/experiments/exp_runtime.py"]
    data = artifact(tmp_path, "runtime")
    assert data["status"] == "failed"
    assert "ValueError: nope" in data["debug_summary"]


def test_chained_experiment_preserves_repairable_failure_output(tmp_path):
    long_tail = "DETAIL-" + ("x" * 700)
    run_result = f"=== RUN exp_chain.py -> FAILED (rc=1) ===\nSTDERR:\n{long_tail}"
    debug = "DEBUG ANALYSIS\n  Exception : RuntimeError: chain failure\n  Source    : raise RuntimeError('x')"
    harness, _, _ = make_harness(tmp_path, [run_result], debug_result=debug)

    result = harness._execute_command_chain(
        "HYPOTHESIZE: chain claim >> EXPERIMENT: chain | raise RuntimeError('x')"
    )

    assert "[CHAIN HALTED at step 2]" in result
    assert long_tail in result
    assert "DEBUG ANALYSIS" in result


def test_missing_dependency_auto_installs_and_retries(tmp_path):
    missing = (
        "=== RUN exp_dep.py -> FAILED (rc=1) ===\n"
        "STDERR:\nModuleNotFoundError: No module named 'yaml'"
    )
    success = "=== RUN exp_dep.py -> SUCCESS (rc=0) ===\nSTDOUT:\nok"
    harness, coder, artificer = make_harness(tmp_path, [missing, success])

    result = harness._execute_architect_command("EXPERIMENT: dep | import yaml\nprint('ok')")

    assert "SUCCESS: EXPERIMENT 'dep' ran" in result
    assert artificer.installed == ["PyYAML"]
    assert [call[0] for call in coder.run_calls] == [
        "paper/experiments/exp_dep.py",
        "paper/experiments/exp_dep.py",
    ]
    data = artifact(tmp_path, "dep")
    assert data["status"] == "success"
    assert data["attempts"] == 2
    assert data["installed_packages"][0]["package"] == "PyYAML"


def test_explicit_install_uses_safe_alias_mapping(tmp_path):
    harness, _, artificer = make_harness(tmp_path, [])

    result = harness._execute_architect_command("INSTALL: yaml")

    assert result == "SUCCESS: Installed."
    assert artificer.installed == ["PyYAML"]


def test_explicit_install_rejects_multi_package_text(tmp_path):
    harness, _, artificer = make_harness(tmp_path, [])

    result = harness._execute_architect_command("INSTALL: numpy pandas")

    assert result.startswith("ERROR: INSTALL accepts one sanitized package name only")
    assert artificer.installed == []


def test_explicit_install_rejects_pip_flags_and_version_specs(tmp_path):
    harness, _, artificer = make_harness(tmp_path, [])

    flag_result = harness._execute_architect_command("INSTALL: --upgrade")
    version_result = harness._execute_architect_command("INSTALL: numpy==2.0")

    assert flag_result.startswith("ERROR: INSTALL accepts one sanitized package name only")
    assert version_result.startswith("ERROR: INSTALL accepts one sanitized package name only")
    assert artificer.installed == []


def test_successful_experiment_writes_result_artifact(tmp_path):
    success = "=== RUN exp_success.py -> SUCCESS (rc=0) ===\nSTDOUT:\n42"
    harness, _, _ = make_harness(tmp_path, [success])

    result = harness._execute_architect_command("EXPERIMENT: success | print(42)")

    assert "RESULT_REF: paper/artifacts/success.json" in result
    data = artifact(tmp_path, "success")
    assert data["status"] == "success"
    assert data["script_path"] == "paper/experiments/exp_success.py"
    assert "42" in data["run_output"]


def test_record_experiment_evidence_allowed_from_durable_success_artifact_after_restart(tmp_path):
    harness, _, _ = make_harness(tmp_path, [])
    paper = harness._open_paper()
    cid = paper.add_claim("signal rises")
    paper.save()
    from experiment_receipts import build_execution_receipt, bind_execution_receipt
    import hashlib
    source = b"print(compute_measurement())\n"
    receipt = build_execution_receipt(source_path="fixture.py", source_bytes=source,
        source_after_sha256=hashlib.sha256(source).hexdigest(), argv=["python","fixture.py"],
        cwd=str(tmp_path), returncode=0, stdout="42", stderr="", started_at=1, completed_at=2)
    receipt = bind_execution_receipt(receipt, cid, "signal rises")
    figures_dir = tmp_path / "paper" / "artifacts"
    figures_dir.mkdir(parents=True, exist_ok=True)
    (figures_dir / "success.json").write_text(
        json.dumps({
            "name": "success",
            "status": "success",
            "execution_receipt": receipt,
            "run_output": "=== RUN exp_success.py -> SUCCESS (rc=0) ===\nSTDOUT:\n42",
        }),
        encoding="utf-8",
    )

    result = harness._execute_architect_command(
        f"RECORD: {cid} | 42 | experiment"
    )

    assert "SUCCESS: recorded experiment evidence" in result
    claim = harness._open_paper().get_claim(cid)
    assert claim["evidence"][0]["kind"] == "experiment"
    assert claim["evidence"][0]["result"] == "42"


def test_successful_experiment_preserves_script_written_json_result(tmp_path):
    script_payload = {"metric": 0.01037, "iterations": 1}
    coder = ResultWritingCoder(
        tmp_path,
        ["=== RUN exp_resultful.py -> SUCCESS (rc=0) ===\nSTDOUT:\nwrote json"],
        "resultful",
        script_payload,
    )
    artificer = FakeArtificer(tmp_path)
    harness = Harness(tmp_path, coder, artificer)

    result = harness._execute_architect_command("EXPERIMENT: resultful | print('ok')")

    assert "RESULT_REF: paper/artifacts/resultful.json" in result
    data = artifact(tmp_path, "resultful")
    assert data["status"] == "success"
    assert data["script_result"] == script_payload


def test_console_safe_text_repairs_mojibake_samples():
    samples = {
        "I\u00e2\u20ac\u2122m": "I'm",
        "Poincar\u00c3\u00a9": "Poincare",
        "R\u00c2\u00b2": "R2",
        "00:26:57 \u00c2\u00b7 night": "00:26:57 - night",
        "\u03bb \u03c0 \u211d \u222b \u2260": "lambda pi R integral !=",
    }

    for raw, expected in samples.items():
        assert _console_safe_text(raw) == expected
