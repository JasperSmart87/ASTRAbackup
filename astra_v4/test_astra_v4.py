"""
test_astra_v4.py — replays of the 2026-06-10 live-run failure modes, pinned.

Every test here encodes a specific timestamped disaster from the run log.
If one of these goes red, a disease has come back.
"""
from __future__ import annotations

import os
import textwrap

import pytest

from astra_v4 import sanitizer, honesty, deliberator
from astra_v4.arbiter import Arbiter, RESEARCH_BUDGET, UNIVERSAL_VERBS, _verb_of


# --------------------------------------------------------------------------
# Fixtures: a history where a broken instrument AND a hungry claim coexist —
# the exact 20:49/20:51 double-obligation state.
# --------------------------------------------------------------------------

FAILED_EXPERIMENT_ENTRY = (
    # Ticket 4: repair latches on forged instruments, not disposable exp_ probes.
    "Step 4 [EXPERIMENT]: EXPERIMENT: tool_probe -> "
    "ERROR: EXPERIMENT 'tool_probe' failed (attempt 1/2).\n"
    "RUN OUTPUT:\n=== RUN astra_tools/fractals.py -> FAILED (rc=1) ===\n"
    "STDERR:\nTraceback (most recent call last):\n"
    "  File \"astra_tools/fractals.py\", line 20, in <module>\n"
    "AttributeError: 'list' object has no attribute 'tolist'\n"
    "DEBUG OUTPUT:\nDEBUG ANALYSIS\n"
    "  Exception : AttributeError: 'list' object has no attribute 'tolist'\n"
    "  File      : astra_tools/fractals.py\n"
    "  Line      : 20\n"
    "[OUTCOME]: RUNTIME_FAILED"
)

HUNGRY_CLAIM = {"id": "C1", "text": "optimal constraints maximize entropy",
                "status": "uncertain",
                "evidence": [{"kind": "literature", "ref": "x"}]}


def _project(history):
    return {"title": "Constraint emergence", "history": list(history), "step": 4}


# ----------------------------------------------------------------- arbiter
class TestArbiterSingleLaw:
    def test_repair_beats_gather_evidence(self):
        """20:49: gather_evidence blocked PATCH while the script was broken."""
        d = Arbiter().decide(_project([FAILED_EXPERIMENT_ENTRY]), [HUNGRY_CLAIM])
        assert d.mode == "repair"
        assert "PATCH" in d.allowed_verbs

    def test_law_is_stable_across_research_noise(self):
        """The flip-flop: appended research entries must NOT change the law
        while the repair is unresolved."""
        history = [FAILED_EXPERIMENT_ENTRY]
        arb = Arbiter()
        for i in range(5):
            history.append(f"Step 4 [RESEARCH]: RESEARCH: query {i} -> [Some paper] result")
            d = arb.decide(_project(history), [HUNGRY_CLAIM])
            assert d.mode == "repair", f"law flip-flopped at entry {i}: {d.mode}"

    def test_diagnostics_always_legal_in_every_mode(self):
        """20:58: READ was blocked under gather_evidence; she could never see
        the file she had to quote."""
        states = [
            ([FAILED_EXPERIMENT_ENTRY], [HUNGRY_CLAIM]),               # repair
            (["Step 2 [EXPERIMENT]: EXPERIMENT: exp_c1_x -> SUCCESS: "
              "EXPERIMENT 'exp_c1_x' ran.\n[OUTCOME]: EXPERIMENT_RAN"],
             [dict(HUNGRY_CLAIM, status="hypothesis", evidence=[])]),  # record
            ([], [HUNGRY_CLAIM]),                                      # gather
        ]
        for history, claims in states:
            d = Arbiter().decide(_project(history), claims)
            if d.mode == "free":
                continue
            for verb in ("READ", "DEBUG", "DOCS", "INSTALL"):
                assert verb in d.allowed_verbs, f"{verb} illegal in {d.mode}"
                assert d.permits(f"{verb}: something")

    def test_required_move_is_always_legal(self):
        """The invariant the 20:49/20:51 contradiction violated."""
        states = [
            ([FAILED_EXPERIMENT_ENTRY], [HUNGRY_CLAIM]),
            ([], [HUNGRY_CLAIM]),
            ([], [dict(HUNGRY_CLAIM, status="hypothesis", evidence=[])]),
            ([], [dict(HUNGRY_CLAIM, status="hypothesis",
                       evidence=[{"kind": "experiment", "ref": "r"}])]),
        ]
        for history, claims in states:
            d = Arbiter().decide(_project(history), claims)
            if d.mode == "free" or not d.required:
                continue
            req_verb = _verb_of(d.required)
            if req_verb:
                assert req_verb in d.allowed_verbs, (
                    f"required '{d.required}' illegal in mode {d.mode}")

    def test_research_budget_forces_synthesis(self):
        """18:44->21:13: ~25 consecutive RESEARCH moves, zero paper growth."""
        history = [f"Step 3 [RESEARCH]: RESEARCH: query {i} -> "
                   "no usable source found in the results."
                   for i in range(RESEARCH_BUDGET + 2)]
        d = Arbiter().decide(_project(history), [HUNGRY_CLAIM])
        assert d.mode == "force_synthesis"
        assert not d.permits("RESEARCH: one more search")
        assert d.permits("HYPOTHESIZE: a concrete claim")
        assert d.permits("RECORD: C1 | finding | reasoning")

    def test_citable_research_run_still_cannot_keep_searching(self):
        history = [f"Step 3 [RESEARCH]: RESEARCH: query {i} -> [Paper] blah"
                   for i in range(RESEARCH_BUDGET + 2)]
        d = Arbiter().decide(_project(history), [HUNGRY_CLAIM])
        assert d.mode in {"cite_research", "force_synthesis"}
        assert not d.permits("RESEARCH: one more search")

    def test_paper_growth_resets_research_budget(self):
        history = [f"Step 3 [RESEARCH]: RESEARCH: q{i} -> [Paper] blah" for i in range(4)]
        history.append("Step 3 [RECORD]: RECORD: C1 | delta | literature -> "
                       "SUCCESS: recorded literature evidence on C1.")
        history += [f"Step 3 [RESEARCH]: RESEARCH: q{i} -> [Paper] blah" for i in range(3)]
        d = Arbiter().decide(_project(history), [HUNGRY_CLAIM])
        assert d.mode != "force_synthesis"

    def test_disk_truth_keeps_repair_alive(self, tmp_path):
        """A syntactically broken file on disk keeps repair active even when
        the failure entry has aged out of the history window."""
        tools_dir = tmp_path / "astra_tools"
        tools_dir.mkdir(parents=True)
        (tools_dir / "broken_tool.py").write_text("def f(:\n    pass\n")
        history = ["Step 5 [RESEARCH]: RESEARCH: about broken_tool.py context -> result"]
        d = Arbiter(str(tmp_path)).decide(_project(history), [HUNGRY_CLAIM])
        assert d.mode == "repair"
        assert "broken_tool.py" in (d.obligation or {}).get("filename", "")

    def test_repair_excerpt_embeds_verbatim_line(self, tmp_path):
        """The PATCH-mismatch loop (20:52): the prompt must contain the exact
        on-disk line so old_text can be copied, not guessed."""
        tools_dir = tmp_path / "astra_tools"
        tools_dir.mkdir(parents=True)
        lines = ["import json"] + [f"x{i} = {i}" for i in range(2, 20)]
        lines[19:19] = ['    json.dump({"lambda": cl, "S": ev}, f)']
        (tools_dir / "fractals.py").write_text("\n".join(lines))
        d = Arbiter(str(tmp_path)).decide(_project([FAILED_EXPERIMENT_ENTRY]), [])
        assert d.mode == "repair"
        if d.repair_excerpt:
            assert 'json.dump({"lambda": cl, "S": ev}, f)' in d.repair_excerpt
            assert "EXACTLY" in d.repair_excerpt

    def test_nul_corrupted_file_triggers_repair(self, tmp_path):
        """2026-06-10 ~23:53: interrupted write left 199 NUL bytes; ast.parse
        raises ValueError for NULs, not SyntaxError - must still mean repair."""
        tools_dir = tmp_path / "astra_tools"
        tools_dir.mkdir(parents=True)
        (tools_dir / "nul_tool.py").write_bytes(b"import json\nx = 1\n" + b"\x00" * 50)
        history = ["Step 5 [READ]: READ: astra_tools/nul_tool.py -> snapshot"]
        d = Arbiter(str(tmp_path)).decide(_project(history), [HUNGRY_CLAIM])
        assert d.mode == "repair"
        assert "NUL" in (d.obligation or {}).get("exception", "")

    def test_free_mode_when_nothing_pending(self):
        d = Arbiter().decide(_project([]), [])
        assert d.mode == "free"
        assert d.permits("SYNTHESIZE: anything at all")


# ----------------------------------------------------------------- sanitizer
class TestSanitizer:
    def test_gemma_unused_token_stripped(self):
        """20:31: print(...)<unused56> -> SyntaxError line 37."""
        cmd = 'EXPERIMENT: sdl_setup | import numpy as np\nprint("done")<unused56>'
        out = sanitizer.clean_command(cmd)
        assert "<unused56>" not in out
        assert 'print("done")' in out

    def test_literal_backslash_n_script_repaired(self):
        """19:21: whole script glued with literal \\n characters."""
        body = ("import numpy as np\\nimport matplotlib.pyplot as plt\\n"
                "x = np.arange(3)\\nprint(x)")
        out = sanitizer.clean_command("EXPERIMENT: scan | " + body)
        assert "\n" in out
        assert "\\n" not in out.split("|", 1)[1]

    def test_normal_script_with_string_newlines_untouched(self):
        body = 'import json\nprint("a\\nb")\nprint("c")\nprint("d")\n'
        cmd = "EXPERIMENT: ok | " + body
        assert sanitizer.clean_command(cmd) == cmd

    def test_non_code_verbs_not_newline_repaired(self):
        cmd = "RESEARCH: how does \\n escaping work in JSON \\n and YAML \\n files"
        assert sanitizer.clean_command(cmd) == cmd

    # --- _clean_experiment_body / _fix_string_newlines (2026-06-17) ---
    # LLM puts actual newlines inside print("...") comment headers.
    # JSON decodes \n → real newline; ast.parse sees "unterminated string
    # literal" at line 1.  _fix_string_newlines escapes only the newlines
    # INSIDE single-quoted string literals, leaving inter-statement newlines.

    @staticmethod
    def _clean_body(body):
        import ast
        from dream_exec import ChainExecutorMixin
        result = ChainExecutorMixin._clean_experiment_body(body)
        ast.parse(result)   # raises if still broken
        return result

    def test_print_header_with_actual_newline_repaired(self):
        """Core case: LLM emits print("# heading.\n# line 2.") with a real
        newline mid-string (JSON-decoded); rest of body has normal newlines."""
        body = (
            'import numpy as np; print("# heading.\n# line 2.")\n'
            'x = np.arange(3)\n'
            'print(x)'
        )
        out = self._clean_body(body)
        # The newline INSIDE the print string is now escaped
        assert '\\n' in out.split('print("')[1].split('")', 1)[0]
        # The inter-statement newlines are preserved
        assert 'x = np.arange(3)' in out
        assert 'print(x)' in out

    def test_pipe_separated_experiment_body_healed(self):
        """2026-07-14 19:20 log: she used ` | ` as a statement separator inside
        an EXPERIMENT body (the grammar reserves `|`, so a 7B reaches for it as
        a line break). ast.parse rejected it at the first ` | `. The heal swaps
        ` | ` -> newline only when that turns a NON-parsing body into a parsing
        one."""
        body = (
            "from astra_tools.betti_calculator import compute_betti | "
            "import networkx as nx | G = nx.DiGraph() | "
            "G.add_edges_from([(1, 2), (2, 3)]) | "
            "print(compute_betti(G))"
        )
        out = self._clean_body(body)          # _clean_body ast.parses the result
        assert "\n" in out, out
        assert " | " not in out, out
        assert "import networkx as nx" in out

    def test_legit_bit_or_body_not_pipe_split(self):
        """Regression guard: a body that already parses with a real `a | b`
        bit-or / set-union must be left exactly as-is -- the heal only fires on
        a body that does NOT parse."""
        body = "import numpy as np\nx = np.array([1, 2]) | np.array([2, 4])\nprint(x)"
        out = self._clean_body(body)
        assert "np.array([1, 2]) | np.array([2, 4])" in out, out

    def test_unified_loss_body_repaired(self):
        """2026-06-17 09:58 log: exp_unified_loss_function_scan body —
        multi-line print header followed by a real for-loop."""
        body = (
            'import numpy as np; import pandas as pd; '
            'print("# This experiment simulates finding the optimal structural constraint level.\n'
            '# L\'(lambda) must penalize deviation from three necessary conditions simultaneously:\n")\n'
            'lambda_sweep = [0.1, 0.5, 1.0]\n'
            'results = []\n'
            'for lmbda in lambda_sweep:\n'
            '    s_dev = abs(lmbda - 2.5)**2 * 0.1\n'
            '    results.append({"lambda": lmbda, "loss": s_dev})\n'
            'print(results)'
        )
        out = self._clean_body(body)
        assert 'for lmbda in lambda_sweep:' in out
        assert 'results.append' in out

    def test_newlines_between_statements_preserved(self):
        """Newlines separating statements must NOT be escaped."""
        body = 'x = 1\ny = 2\nprint(x + y)'
        out = self._clean_body(body)
        assert out.count('\n') == 2

    def test_triple_quoted_strings_untouched(self):
        """Newlines inside triple-quoted strings are legal — must not be touched."""
        body = 'x = """line1\nline2\nline3"""\nprint(x)'
        out = self._clean_body(body)
        assert 'line1\nline2\nline3' in out


# ------------------------------------------------------------------- honesty
class TestHonesty:
    GAUSSIAN_FROM_LOG = textwrap.dedent("""
        import numpy as np
        import matplotlib.pyplot as plt
        lambda_levels = np.linspace(0, 1, 50)
        optimal_constraint = 0.4
        amplitude = 3.0
        entropy_S = amplitude * np.exp(-10 * (lambda_levels - optimal_constraint)**2) + 1.0
        plt.plot(lambda_levels, entropy_S)
        plt.savefig("paper/figures/math_constraint_scan.png")
        print("Successfully generated math_constraint_scan.png and data.")
    """)

    def test_log_gaussian_experiment_is_circular(self):
        """19:47: the parabola is typed in as the generator, then 'confirmed'."""
        a = honesty.assess_experiment_code(self.GAUSSIAN_FROM_LOG)
        assert a.circular
        assert "DEMONSTRATION" in a.teaching_note("math_constraint_scan")

    def test_stochastic_simulation_not_flagged(self):
        code = textwrap.dedent("""
            import numpy as np
            rng = np.random.default_rng(0)
            steps = rng.normal(size=(100, 50)).cumsum(axis=1)
            spread = steps.std(axis=0)
            print(spread[-1])
        """)
        assert not honesty.assess_experiment_code(code).circular

    def test_external_data_not_flagged(self):
        code = textwrap.dedent("""
            import json
            import numpy as np
            with open("paper/figures/scan.json") as f:
                data = json.load(f)
            s = np.array(data["S"])
            print(s.max(), np.exp(s).mean())
        """)
        assert not honesty.assess_experiment_code(code).circular

    def test_library_algorithm_not_flagged(self):
        code = textwrap.dedent("""
            import numpy as np
            x = np.linspace(0, 1, 50)
            y = np.linspace(1, 2, 50)
            coeffs = np.polyfit(x, y, 2)
            print(coeffs)
        """)
        assert not honesty.assess_experiment_code(code).circular

    def test_unparseable_code_left_to_syntax_guards(self):
        assert not honesty.assess_experiment_code("def f(:\n  pass").circular

    def test_trivial_experiment_is_flagged(self):
        """Live 2026-06-16: exp_triple_intersection_scan.py was just
        `import numpy as np; print("Initiating triple-constraint scan...")`
        — no assignments, no computation. Must be flagged as trivial."""
        code = 'import numpy as np\nprint("Initiating triple-constraint scan...")'
        a = honesty.assess_experiment_code(code)
        assert a.flagged
        assert a.trivial
        assert not a.circular
        assert "no measurable output" in a.teaching_note("exp_triple_intersection_scan")

    def test_hardcoded_list_is_flagged(self):
        """Hardcoded small numeric list as primary data source should be
        flagged as circular — the data was typed in, not measured."""
        code = """
import pandas as pd
data = pd.DataFrame({'lambda': [0, 1, 2, 3, 4], 'Entropy': [5, 8, 9, 7, 3]})
print(data)
"""
        a = honesty.assess_experiment_code(code)
        assert a.flagged
        assert a.circular
        assert "literal list" in a.teaching_note("exp_bridging_tension_scan").lower()

    def test_real_computation_not_flagged_as_trivial(self):
        """A script with variable assignments is not trivial."""
        code = """
import numpy as np
x = np.linspace(0, 1, 10)
y = x ** 2
print(y.mean())
"""
        a = honesty.assess_experiment_code(code)
        assert not a.trivial

    def test_single_print_is_trivial(self):
        """Absolute minimum case: just a print, no computation."""
        a = honesty.assess_experiment_code('print("done")')
        assert a.flagged
        assert a.trivial



# --------------------------------------------------------------- deliberator
class TestPatchPrecheck:
    def test_too_many_pipes_teaches_format(self, tmp_path):
        """20:27: PREFLIGHT ABORT (3 pipes) — now caught with teaching text."""
        msg = deliberator.precheck_patch(str(tmp_path),
                                         "PATCH: f.py | a | b | c")
        assert msg and "exactly two pipes" in msg

    def test_mismatch_embeds_real_file_lines(self, tmp_path):
        """20:52: 'could not find your search text' gave her nothing to copy."""
        target = tmp_path / "exp_scan.py"
        target.write_text('import json\njson.dump({"lambda": cl}, f)\nprint("ok")\n')
        msg = deliberator.precheck_patch(
            str(tmp_path),
            'PATCH: exp_scan.py | json.dump({"lambda": constraint_levels.tolist()}, f) | json.dump({"lambda": cl}, f)')
        assert msg is not None
        assert 'json.dump({"lambda": cl}, f)' in msg   # the REAL line, shown

    def test_matching_old_text_passes(self, tmp_path):
        target = tmp_path / "exp_scan.py"
        target.write_text('import json\njson.dump({"lambda": cl}, f)\n')
        msg = deliberator.precheck_patch(
            str(tmp_path),
            'PATCH: exp_scan.py | json.dump({"lambda": cl}, f) | json.dump(d, f)')
        assert msg is None

    def test_placeholder_old_text_rejected(self, tmp_path):
        msg = deliberator.precheck_patch(str(tmp_path),
                                         "PATCH: f.py | <exact old line> | fixed")
        assert msg and "placeholder" in msg.lower()

    def test_missing_target_named(self, tmp_path):
        msg = deliberator.precheck_patch(str(tmp_path),
                                         "PATCH: ghost.py | old | new")
        assert msg and "does not exist" in msg


# ------------------------------------------------------ enforcement contract
class FakeBridge:
    """Just the three bridge methods the v4 law reuses."""
    def __init__(self):
        self.rejections = []

    @staticmethod
    def _continuity_allowed_command_is_placeholder(mode, verb, command):
        if mode not in {"record_experiment", "cite_research"}:
            return False
        return "ACTUAL RESULT" in command.upper()

    def _continuity_rejection(self, verb, mode, required, reason="r"):
        self.rejections.append(verb)
        return f"[BRIDGE OVERRIDE: {verb} rejected; requires {required}]"

    def _record_continuity_rejection(self, verb, mode, required):
        self.rejections.append(verb)


class FakePaper:
    def __init__(self):
        self._data = {"claims": [dict(HUNGRY_CLAIM)]}
        self.attached = []

    def get_claim(self, cid):
        for c in self._data["claims"]:
            if c["id"].upper() == str(cid).upper():
                return c
        return None

    def attach_evidence(self, cid, kind, ref, result=None, trust=1.0):
        self.attached.append((cid, kind, trust))

    def save(self):
        pass


class FakeDreamer:
    def __init__(self, project, paper):
        self._project = project
        self._paper = paper
        self.executed = []
        self._execute_architect_command = self._exec
        class _State:
            def __init__(s): s.p = project
            def load_project(s): return s.p
        class _Artificer:
            workspace = os.getcwd()
        class _Brain:
            def __init__(s):
                s.state = _State()
                s.artificer = _Artificer()
        self.brain = _Brain()

    def _open_paper(self):
        return self._paper

    def _exec(self, command, *a, **k):
        self.executed.append(command)
        return f"SUCCESS: executed {command.split(':', 1)[0].strip()}"


class TestEnforcementSingleLaw:
    def _core(self, history, claims, workspace=""):
        from astra_v4.activate import V4Core, _make_enforce
        from astra_v4.arbiter import Arbiter
        paper = FakePaper()
        paper._data["claims"] = claims
        dreamer = FakeDreamer(_project(history), paper)
        core = V4Core(arbiter=Arbiter(workspace), workspace=workspace,
                      dreamer=dreamer, bridge=None)
        core.arbiter.decide(_project(history), claims)   # prompt-time decision
        bridge = FakeBridge()
        enforce = _make_enforce(core).__get__(bridge)
        return core, bridge, enforce, dreamer

    def test_blocked_verb_names_the_full_legal_set(self):
        _, bridge, enforce, _ = self._core([FAILED_EXPERIMENT_ENTRY], [HUNGRY_CLAIM])
        result = enforce(lambda c: "ran", "SYNTHESIZE: connect everything")
        assert result is not None and "LEGAL MOVES" in result
        assert "SYNTHESIZE" in bridge.rejections

    def test_patch_passes_in_repair_mode(self, tmp_path):
        """The 20:49 contradiction, resolved: repair active -> PATCH legal."""
        target = tmp_path / "paper" / "experiments"
        target.mkdir(parents=True)
        (target / "exp_scan.py").write_text("old_line = 1\n")
        _, _, enforce, _ = self._core([FAILED_EXPERIMENT_ENTRY], [HUNGRY_CLAIM],
                                      workspace=str(tmp_path))
        result = enforce(lambda c: "ran",
                         "PATCH: paper/experiments/exp_scan.py | old_line = 1 | old_line = 2")
        assert result is None   # pass through to the artificer

    def test_read_passes_in_every_active_mode(self):
        _, _, enforce, _ = self._core([FAILED_EXPERIMENT_ENTRY], [HUNGRY_CLAIM])
        assert enforce(lambda c: "ran", "READ: paper/experiments/exp_scan.py") is None

    def test_free_mode_no_gate(self):
        _, _, enforce, _ = self._core([], [])
        assert enforce(lambda c: "ran", "SYNTHESIZE: anything") is None

    def test_patch_mismatch_returns_teaching_not_passthrough(self, tmp_path):
        target = tmp_path / "paper" / "experiments"
        target.mkdir(parents=True)
        (target / "exp_scan.py").write_text("real_line = 42\n")
        _, _, enforce, _ = self._core([FAILED_EXPERIMENT_ENTRY], [HUNGRY_CLAIM],
                                      workspace=str(tmp_path))
        result = enforce(lambda c: "ran",
                         "PATCH: paper/experiments/exp_scan.py | imagined_line = 1 | x = 2")
        assert result is not None and "real_line = 42" in result


# ------------------------------------------------- executor wrapper (honesty)
class TestExecutorWrapper:
    def _wrapped(self, history=(), claims=(), workspace=""):
        from astra_v4.activate import V4Core, _wrap_executor
        from astra_v4.arbiter import Arbiter
        paper = FakePaper()
        paper._data["claims"] = list(claims) or [dict(HUNGRY_CLAIM)]
        dreamer = FakeDreamer(_project(list(history)), paper)
        core = V4Core(arbiter=Arbiter(workspace), workspace=workspace,
                      dreamer=dreamer, bridge=None)
        _wrap_executor(core)
        return core, dreamer, paper

    def test_circular_experiment_gets_teaching_note(self):
        core, dreamer, _ = self._wrapped()
        cmd = ("EXPERIMENT: scan | " + TestHonesty.GAUSSIAN_FROM_LOG)
        result = dreamer._execute_architect_command(cmd)
        assert "HONESTY NOTE" in result
        assert core.last_experiment[1] is not None

    def test_record_after_circular_experiment_becomes_demonstration(self):
        core, dreamer, paper = self._wrapped()
        dreamer._execute_architect_command(
            "EXPERIMENT: scan | " + TestHonesty.GAUSSIAN_FROM_LOG)
        result = dreamer._execute_architect_command(
            "RECORD: C1 | the simulation confirms a peak | experiment")
        assert "demonstration" in result.lower()
        assert paper.attached and paper.attached[0][1] == "demonstration"

    def test_clean_experiment_record_untouched(self):
        core, dreamer, paper = self._wrapped()
        clean = ("EXPERIMENT: walk | import numpy as np\n"
                 "rng = np.random.default_rng(0)\n"
                 "print(rng.normal(size=100).cumsum().std())\n")
        dreamer._execute_architect_command(clean)
        assert core.last_experiment[1] is None
        result = dreamer._execute_architect_command(
            "RECORD: C1 | entropy under optimal constraints grew | experiment")
        assert not paper.attached            # normal handler path, not ours
        assert "SUCCESS" in result and "RECORD" in result.upper()

    def test_leading_space_body_still_assessed(self):
        """22:21 live bug: ' import numpy...' after the pipe raised
        IndentationError inside the assessor and the circular
        exp_simple_entropy_scan sailed through unflagged."""
        core, dreamer, _ = self._wrapped()
        cmd = ("EXPERIMENT: exp_simple_entropy_scan | import numpy as np\n"
               "import matplotlib.pyplot as plt\n"
               "lambdas = np.linspace(0, 1, 50)\n"
               "S_values = 4 * (lambdas - 0.3)**2 + 1.5\n"
               "plt.plot(lambdas, S_values)\n"
               "plt.savefig('paper/figures/exp_simple_entropy_scan.png')\n")
        result = dreamer._execute_architect_command(cmd)
        assert "HONESTY NOTE" in result
        assert core.last_experiment[1] is not None

    def test_prior_session_artifact_assessed_on_record(self, tmp_path):
        """22:02 live bug: experiment-kind evidence from a PRIOR session's
        artifact bypassed honesty because no experiment ran in-session."""
        exp_dir = tmp_path / "paper" / "experiments"
        exp_dir.mkdir(parents=True)
        (exp_dir / "exp_entropy_constraint_scan.py").write_text(
            "import numpy as np\n"
            "l = np.linspace(0, 1, 100)\n"
            "S = -10 * (l - 0.5)**2 + 0.5 * l + 2\n"
            "print(S.max())\n")
        core, dreamer, paper = self._wrapped(workspace=str(tmp_path))
        assert core.last_experiment is None     # nothing ran this session
        result = dreamer._execute_architect_command(
            "RECORD: C1 | simulated data shows a parabolic peak | experiment")
        assert "demonstration" in result.lower()
        assert paper.attached and paper.attached[0][1] == "demonstration"

    def test_malformed_kind_with_experiment_prefix_also_gated(self, tmp_path):
        """22:27 live: kind arrived as 'experiment: exp_simple_entropy_scan'."""
        exp_dir = tmp_path / "paper" / "experiments"
        exp_dir.mkdir(parents=True)
        (exp_dir / "exp_x.py").write_text(
            "import numpy as np\n"
            "l = np.linspace(0, 1, 9)\n"
            "S = 4 * (l - 0.3)**2 + 1.5\n"
            "print(S)\n")
        core, dreamer, paper = self._wrapped(workspace=str(tmp_path))
        result = dreamer._execute_architect_command(
            "RECORD: C1 | the scan confirms the curve | experiment: exp_x")
        assert "demonstration" in result.lower()

    def test_special_tokens_sanitized_before_execution(self):
        _, dreamer, _ = self._wrapped()
        dreamer._execute_architect_command("READ: file.py<unused12>")
        assert "<unused12>" not in dreamer.executed[-1]


RECORD_PENDING_HISTORY = [
    "Step 2 [EXPERIMENT]: EXPERIMENT: exp_c1_x -> SUCCESS: "
    "EXPERIMENT 'exp_c1_x' ran.\n[OUTCOME]: EXPERIMENT_RAN"
]
RECORD_PENDING_CLAIMS = [dict(HUNGRY_CLAIM, status="hypothesis", evidence=[])]


class TestClaimDedup:
    """00:00-00:05 live: C1, C4, C6, C7 were the same sentence, re-registered
    every time a RECORD failed for want of a claim id."""
    LAMBDA_CLAIM = ("The optimal constraint level (lambda_opt) maximizes the rate "
                    "of increase in system entropy (S) relative to the initial "
                    "unconstrained state (S0), resulting in a non-monotonic, "
                    "parabolic relationship between constraints and emergent complexity.")

    def _core(self):
        from astra_v4.activate import V4Core, _wrap_executor
        from astra_v4.arbiter import Arbiter
        paper = FakePaper()
        paper._data["claims"] = [{"id": "C4", "text": self.LAMBDA_CLAIM,
                                  "status": "hypothesis", "evidence": []}]
        dreamer = FakeDreamer(_project([]), paper)
        core = V4Core(arbiter=Arbiter(""), workspace="", dreamer=dreamer, bridge=None)
        _wrap_executor(core)
        return core, dreamer

    def test_restated_hypothesis_deduped_to_existing_claim(self):
        _, dreamer = self._core()
        restated = ("HYPOTHESIZE: The optimal constraint level (lambda_opt) is "
                    "defined by maximizing the rate of increase in system entropy (S) "
                    "relative to the initial unconstrained state (S0), such that the "
                    "relationship between constraints and emergent complexity is "
                    "non-monotonic and parabolic.")
        result = dreamer._execute_architect_command(restated)
        assert "C4" in result and "RECORD" in result
        assert not dreamer.executed          # original handler never ran

    def test_genuinely_new_hypothesis_passes_through(self):
        _, dreamer = self._core()
        result = dreamer._execute_architect_command(
            "HYPOTHESIZE: communication bandwidth limits dominate resource decay "
            "in driving agent clustering in sparse networks.")
        assert dreamer.executed              # reached the real handler
        assert "SUCCESS: executed HYPOTHESIZE" in result


class TestAnalysisExperimentsUnderRecordObligation:
    """23:31/23:59 live: the curve-fit needed to compute the recordable number
    was itself blocked by the record obligation."""

    def _enforce(self):
        from astra_v4.activate import V4Core, _make_enforce
        from astra_v4.arbiter import Arbiter
        paper = FakePaper()
        paper._data["claims"] = list(RECORD_PENDING_CLAIMS)
        dreamer = FakeDreamer(_project(RECORD_PENDING_HISTORY), paper)
        core = V4Core(arbiter=Arbiter(""), workspace="", dreamer=dreamer, bridge=None)
        d = core.arbiter.decide(_project(RECORD_PENDING_HISTORY), RECORD_PENDING_CLAIMS)
        assert d.mode == "record_experiment"
        bridge = FakeBridge()
        return _make_enforce(core).__get__(bridge)

    def test_artifact_analysis_experiment_passes(self):
        enforce = self._enforce()
        cmd = ('EXPERIMENT: analyze_peak | import pandas as pd\n'
               'df = pd.read_csv("paper/figures/raw_s_lambda_data.csv")\n'
               'print(df.max())\n')
        assert enforce(lambda c: "ran", cmd) is None

    def test_fresh_synthetic_experiment_still_blocked(self):
        enforce = self._enforce()
        cmd = ('EXPERIMENT: new_scan | import numpy as np\n'
               'x = np.linspace(0, 1, 50)\n'
               'print((4 * (x - 0.3)**2).max())\n')
        result = enforce(lambda c: "ran", cmd)
        assert result is not None and "LEGAL MOVES" in result


class TestHonestReward:
    """23:07 live: a flagged circular demonstration earned reward 1.00."""

    def _core_with_efficacy(self, exec_fn=None):
        import types
        from astra_v4.activate import V4Core, _wrap_executor, _wrap_efficacy, REWARD_CLAMP
        from astra_v4.arbiter import Arbiter
        paper = FakePaper()
        dreamer = FakeDreamer(_project([]), paper)
        if exec_fn is not None:
            dreamer._execute_architect_command = exec_fn   # before wrapping
        core = V4Core(arbiter=Arbiter(""), workspace="", dreamer=dreamer, bridge=None)
        _wrap_executor(core)
        calls = []
        eff = types.SimpleNamespace(update=lambda sit, arm, r: calls.append(r))
        omega = types.SimpleNamespace(efficacy=eff)
        _wrap_efficacy(core, omega)
        return core, dreamer, omega, calls, REWARD_CLAMP

    def test_failure_clamps_next_reward(self):
        core, dreamer, omega, calls, clamp = self._core_with_efficacy(
            exec_fn=lambda c, *a, **k: "ERROR: EXPERIMENT 'x' failed (attempt 1/2).")
        dreamer._execute_architect_command("EXPERIMENT: x | print(1)")
        assert core.pending_reward_clamp == "bad"
        omega.efficacy.update(None, "BUILD_TOOL", 0.95)
        assert calls[-1] == clamp
        # one clamp per outcome: the next update is honest again
        omega.efficacy.update(None, "BUILD_TOOL", 0.9)
        assert calls[-1] == 0.9

    def test_flagged_theater_clamps_reward(self):
        core, dreamer, omega, calls, clamp = self._core_with_efficacy()
        dreamer._execute_architect_command(
            "EXPERIMENT: scan | " + TestHonesty.GAUSSIAN_FROM_LOG)
        assert core.pending_reward_clamp == "flagged"
        omega.efficacy.update(None, "EXPLORE", 1.0)
        assert calls[-1] == clamp

    def test_clean_success_not_clamped(self):
        core, dreamer, omega, calls, _ = self._core_with_efficacy()
        dreamer._execute_architect_command("READ: paper/x.json")
        assert core.pending_reward_clamp is None
        omega.efficacy.update(None, "EXPLORE", 0.88)
        assert calls[-1] == 0.88


class TestLoopFine:
    """Escalating fine for repeating behaviour (Jasper 2026-07-14). The fine lowers the
    critic ground truth (the real advantage-mode lever) AND the logged/legacy reward,
    escalating each non-productive repeat; productive SUCCESS repeats are spared."""

    def setup_method(self):
        self._prev = os.environ.get("ASTRA_LOOP_FINE")
        os.environ["ASTRA_LOOP_FINE"] = "1"

    def teardown_method(self):
        if self._prev is None:
            os.environ.pop("ASTRA_LOOP_FINE", None)
        else:
            os.environ["ASTRA_LOOP_FINE"] = self._prev

    def _core(self, exec_fn):
        import types
        from astra_v4.activate import V4Core, _wrap_executor, _wrap_efficacy
        from astra_v4.arbiter import Arbiter
        paper = FakePaper()
        dreamer = FakeDreamer(_project([]), paper)
        dreamer._execute_architect_command = exec_fn
        core = V4Core(arbiter=Arbiter(""), workspace="", dreamer=dreamer, bridge=None)
        _wrap_executor(core)
        rewards, actuals = [], []
        eff = types.SimpleNamespace(update=lambda sit, arm, r: rewards.append(r))
        crit = types.SimpleNamespace(
            resolve_pending=lambda actual, *a, **k: actuals.append(actual))
        omega = types.SimpleNamespace(efficacy=eff, critic=crit)
        _wrap_efficacy(core, omega)
        return core, dreamer, omega, rewards, actuals

    def test_repeated_concept_fined_and_escalates(self):
        # a non-erroring, non-SUCCESS result == non-productive (a RESEARCH snippet cycle)
        core, dreamer, omega, rewards, actuals = self._core(
            lambda c, *a, **k: "LITERATURE_FOUND: same old snippets")
        a = "RESEARCH: directed graphs causal inference narratives"
        b = "RESEARCH: causal inference narratives via directed graphs"  # reworded == same
        levels = []
        for c in (a, b, a, b, a):
            dreamer._execute_architect_command(c)
            levels.append(core.pending_loop_fine)
            omega.critic.resolve_pending(0.70)                 # critic resolves first
            omega.efficacy.update(None, "PUSH_FORWARD", 0.70)  # then bandit (clears flag)
        assert levels[0] == 0 and levels[1] == 0, levels       # two free
        assert levels[2] == 1 and levels[3] == 2, levels       # then escalates
        assert actuals[2] < 0.70, actuals                      # ground truth fined
        assert actuals[3] < actuals[2], actuals                # deeper each repeat
        assert rewards[2] < 0.70                               # logged reward fined too
        assert core.pending_loop_fine == 0                     # flag cleared after update

    def test_productive_success_repeat_is_spared(self):
        n = {"i": 0}
        def _exec(c, *a, **k):
            n["i"] += 1
            return f"SUCCESS: recorded real evidence value={n['i']}"
        core, dreamer, omega, rewards, actuals = self._core(_exec)
        # Distinct productive SUCCESS results must not accumulate loop_fine.
        # (Novelty may still clamp identical measurements; that is separate.)
        for i in range(5):
            dreamer._execute_architect_command(
                f"EXPERIMENT: measure_{i} | print({i} + np.arange({i+3}).std())")
            assert core.pending_loop_fine == 0                 # SUCCESS -> never fined
            omega.efficacy.update(None, "PUSH_FORWARD", 0.90)
        # First success full reward; later may novelty-clamp — none are loop-fined.
        assert rewards and rewards[0] == 0.90
        assert all(r > 0 for r in rewards)

    def test_off_by_default_no_fine(self):
        os.environ.pop("ASTRA_LOOP_FINE", None)                # disabled
        core, dreamer, omega, rewards, actuals = self._core(
            lambda c, *a, **k: "LITERATURE_FOUND: snippets")
        for _ in range(6):
            dreamer._execute_architect_command("RESEARCH: repeated concept alpha beta gamma")
            assert core.pending_loop_fine == 0


class TestRotationGrace:
    """23:53 live: project archived seconds after a plausible PATCH landed."""

    class _Bridge:
        def __init__(self):
            self.checked = 0
        def _check_project_completion(self, state):
            self.checked += 1

    class _State:
        def load_project(self):
            return {"title": "Constraint emergence", "history": [], "step": 4}

    def _core(self, history, claims):
        from astra_v4.activate import V4Core, _wrap_rotation, ROTATION_GRACES
        from astra_v4.arbiter import Arbiter
        paper = FakePaper()
        dreamer = FakeDreamer(_project(history), paper)
        bridge = self._Bridge()
        core = V4Core(arbiter=Arbiter(""), workspace="", dreamer=dreamer,
                      bridge=bridge)
        core.arbiter.decide(_project(history), claims)
        _wrap_rotation(core)
        return core, bridge, ROTATION_GRACES

    def test_repair_defers_then_eventually_rotates(self):
        core, bridge, graces = self._core([FAILED_EXPERIMENT_ENTRY], [HUNGRY_CLAIM])
        state = self._State()
        for _ in range(graces):
            bridge._check_project_completion(state)
        assert bridge.checked == 0           # all deferred
        bridge._check_project_completion(state)
        assert bridge.checked == 1           # grace exhausted -> real check runs

    def test_no_repair_no_deferral(self):
        core, bridge, _ = self._core([], [])
        bridge._check_project_completion(self._State())
        assert bridge.checked == 1


class TestAutoImportRescue:
    """01:05-01:09 live: NameError 'plt', then 3 failed cycles trying to
    insert the import via replace-only PATCH."""

    def _wrapped(self, tmp_path, exec_fn):
        from astra_v4.activate import V4Core, _wrap_executor
        from astra_v4.arbiter import Arbiter
        paper = FakePaper()
        dreamer = FakeDreamer(_project([]), paper)
        dreamer._execute_architect_command = exec_fn
        core = V4Core(arbiter=Arbiter(str(tmp_path)), workspace=str(tmp_path),
                      dreamer=dreamer, bridge=None)
        _wrap_executor(core)
        return core, dreamer

    def test_missing_plt_import_prepended(self, tmp_path):
        exp_dir = tmp_path / "paper" / "experiments"
        exp_dir.mkdir(parents=True)
        target = exp_dir / "exp_bridging_tension_scan.py"
        target.write_text("import numpy as np\nplt.figure()\n")
        fail = ("ERROR: EXPERIMENT 'bridging_tension_scan' failed (attempt 1/2).\n"
                "STDERR:\nNameError: name 'plt' is not defined")
        _, dreamer = self._wrapped(tmp_path, lambda c, *a, **k: fail)
        result = dreamer._execute_architect_command(
            "EXPERIMENT: bridging_tension_scan | import numpy as np\nplt.figure()\n")
        assert "[AUTO-IMPORT]" in result
        assert target.read_text().startswith("import matplotlib.pyplot as plt\n")

    def test_already_imported_alias_untouched(self, tmp_path):
        exp_dir = tmp_path / "paper" / "experiments"
        exp_dir.mkdir(parents=True)
        target = exp_dir / "exp_x.py"
        original = "import matplotlib.pyplot as plt\nplt.figure()\n"
        target.write_text(original)
        fail = "ERROR: failed.\nNameError: name 'plt' is not defined"
        _, dreamer = self._wrapped(tmp_path, lambda c, *a, **k: fail)
        result = dreamer._execute_architect_command("EXPERIMENT: x | plt.figure()\nplt.show()\n")
        assert "[AUTO-IMPORT]" not in result
        assert target.read_text() == original

    def test_unknown_name_not_rescued(self, tmp_path):
        exp_dir = tmp_path / "paper" / "experiments"
        exp_dir.mkdir(parents=True)
        (exp_dir / "exp_x.py").write_text("frobnicate()\n")
        fail = "ERROR: failed.\nNameError: name 'frobnicate' is not defined"
        _, dreamer = self._wrapped(tmp_path, lambda c, *a, **k: fail)
        result = dreamer._execute_architect_command("EXPERIMENT: x | frobnicate()\nx = 1\n")
        assert "[AUTO-IMPORT]" not in result


class TestSilentRunNote:
    """00:54-01:02 live: a clean run with no stdout burned ~4 cycles of
    'why is there no output' confusion."""

    def _wrapped(self, exec_fn):
        from astra_v4.activate import V4Core, _wrap_executor
        from astra_v4.arbiter import Arbiter
        paper = FakePaper()
        dreamer = FakeDreamer(_project([]), paper)
        dreamer._execute_architect_command = exec_fn
        core = V4Core(arbiter=Arbiter(""), workspace="", dreamer=dreamer, bridge=None)
        _wrap_executor(core)
        return dreamer

    def test_silent_success_gets_note(self):
        ok = "SUCCESS: EXPERIMENT 'exp_x' ran (saved as paper/experiments/exp_x.py)."
        dreamer = self._wrapped(lambda c, *a, **k: ok)
        result = dreamer._execute_architect_command(
            "EXPERIMENT: x | import numpy as np\nrng = np.random.default_rng(0)\n"
            "y = rng.normal(size=10)\n")
        assert "printed nothing to stdout" in result

    def test_success_with_stdout_untouched(self):
        ok = ("SUCCESS: EXPERIMENT 'exp_x' ran.\n=== RUN ... -> SUCCESS (rc=0) ===\n"
              "STDOUT:\nmean=0.42")
        dreamer = self._wrapped(lambda c, *a, **k: ok)
        result = dreamer._execute_architect_command(
            "EXPERIMENT: x | import numpy as np\nrng = np.random.default_rng(0)\n"
            "print(rng.normal(size=10).mean())\n")
        assert "printed nothing" not in result


class TestParaphraseTier:
    """00:19 live: C8 restated C7 at 0.44 token overlap - below the hard dedup
    threshold, above coincidence. Claim is created but a warning teaches her
    not to split evidence."""
    C7 = ("The optimal constraint level maximizes the rate of increase in system "
          "entropy S relative to initial state S0, such that the second derivative "
          "of S with respect to lambda equals zero, resulting in a non-monotonic, "
          "parabolic relationship between structural constraints and emergent complexity.")
    C8_PARAPHRASE = ("HYPOTHESIZE: The optimal constraint level is defined by setting "
                     "the second derivative of system entropy S with respect to "
                     "structural constraints lambda to zero, resulting in a "
                     "non-monotonic peak in emergent complexity.")
    C9_NEW = ("HYPOTHESIZE: enforcing adjacency rules that maximize conceptual "
              "distance while keeping minimum semantic overlap creates a bridging "
              "tension governing novel synthesis.")

    def _wrapped(self):
        from astra_v4.activate import V4Core, _wrap_executor
        from astra_v4.arbiter import Arbiter
        paper = FakePaper()
        paper._data["claims"] = [{"id": "C7", "text": self.C7,
                                  "status": "hypothesis", "evidence": []}]
        dreamer = FakeDreamer(_project([]), paper)
        core = V4Core(arbiter=Arbiter(""), workspace="", dreamer=dreamer, bridge=None)
        _wrap_executor(core)
        return dreamer

    def test_paraphrase_created_with_warning(self):
        dreamer = self._wrapped()
        result = dreamer._execute_architect_command(self.C8_PARAPHRASE)
        assert dreamer.executed                      # claim WAS created
        assert "closely resembles existing claim C7" in result

    def test_distinct_hypothesis_no_warning(self):
        dreamer = self._wrapped()
        result = dreamer._execute_architect_command(self.C9_NEW)
        assert dreamer.executed
        assert "closely resembles" not in result


class TestSchemaHintAndRetirement:
    """2026-06-11 01:50-08:09: eight blind KeyError patches across 4 project
    rotations; Limitations resurrected after every PATCH."""

    SCRIPT = ("import pandas as pd\n"
              "data = pd.DataFrame({'lambda': [1, 2], 'Entropy': [3, 4], "
              "'Distance': [5, 6], 'Overlap': [7, 8]})\n"
              "data['Tension_Ratio'] = data['Conceptual_Distance'] / data['Overlap']\n")

    def _wrapped(self, tmp_path, exec_fn):
        from astra_v4.activate import V4Core, _wrap_executor
        from astra_v4.arbiter import Arbiter
        paper = FakePaper()
        dreamer = FakeDreamer(_project([]), paper)
        dreamer._execute_architect_command = exec_fn
        core = V4Core(arbiter=Arbiter(str(tmp_path)), workspace=str(tmp_path),
                      dreamer=dreamer, bridge=None)
        _wrap_executor(core)
        return core, dreamer

    def _write_script(self, tmp_path):
        exp_dir = tmp_path / "paper" / "experiments"
        exp_dir.mkdir(parents=True, exist_ok=True)
        (exp_dir / "exp_bridging_tension_scan.py").write_text(self.SCRIPT)

    def test_keyerror_failure_gets_schema_hint(self, tmp_path):
        self._write_script(tmp_path)
        fail = ("ERROR: EXPERIMENT 'bridging_tension_scan' failed (attempt 1/2).\n"
                "STDERR:\nKeyError: 'Conceptual_Distance'")
        _, dreamer = self._wrapped(tmp_path, lambda c, *a, **k: fail)
        result = dreamer._execute_architect_command(
            "EXPERIMENT: bridging_tension_scan | x = 1\ny = 2\nprint(x + y)\n")
        assert "[SCHEMA HINT]" in result
        assert "'lambda'" in result and "'Overlap'" in result      # defined columns
        assert "Conceptual_Distance" in result                     # what she subscripted

    def test_two_downgrades_retire_the_experiment(self, tmp_path):
        self._write_script(tmp_path)
        down = ("EXPERIMENT DOWNGRADED: 'exp_bridging_tension_scan' failed 2x and "
                "was recorded as a Limitation.")
        core, dreamer = self._wrapped(tmp_path, lambda c, *a, **k: down)
        cmd = "EXPERIMENT: exp_bridging_tension_scan | x = 1\ny = 2\nprint(x)\n"
        dreamer._execute_architect_command(cmd)
        result2 = dreamer._execute_architect_command(cmd)
        assert "[RETIRED]" in result2
        assert "bridging_tension_scan" in core.retired_experiments
        # third attempt is refused WITHOUT reaching the real handler
        calls_before = len(dreamer.executed)
        result3 = dreamer._execute_architect_command(cmd)
        assert result3.startswith("[RETIRED]")
        assert len(dreamer.executed) == calls_before

    def test_retired_name_matches_all_spellings(self, tmp_path):
        self._write_script(tmp_path)
        core, dreamer = self._wrapped(tmp_path, lambda c, *a, **k: "SUCCESS: ran")
        core.retired_experiments.add("bridging_tension_scan")
        for spelling in ("bridging_tension_scan", "exp_bridging_tension_scan",
                         "exp_bridging_tension_scan.py",
                         "paper/experiments/exp_bridging_tension_scan.py"):
            result = dreamer._execute_architect_command(
                f"EXPERIMENT: {spelling} | print(1)\nprint(2)\nprint(3)\n")
            assert result.startswith("[RETIRED]"), spelling

    def test_patch_on_retired_file_refused(self, tmp_path):
        from astra_v4.activate import V4Core, _make_enforce
        from astra_v4.arbiter import Arbiter
        self._write_script(tmp_path)
        paper = FakePaper()
        paper._data["claims"] = list(RECORD_PENDING_CLAIMS)
        dreamer = FakeDreamer(_project(RECORD_PENDING_HISTORY), paper)
        core = V4Core(arbiter=Arbiter(str(tmp_path)), workspace=str(tmp_path),
                      dreamer=dreamer, bridge=None)
        core.retired_experiments.add("bridging_tension_scan")
        core.arbiter.decide(_project(RECORD_PENDING_HISTORY), RECORD_PENDING_CLAIMS)
        bridge = FakeBridge()
        enforce = _make_enforce(core).__get__(bridge)
        result = enforce(lambda c: "ran",
                         "PATCH: paper/experiments/exp_bridging_tension_scan.py "
                         "| data['Conceptual_Distance'] | data['lambda']")
        assert result is not None and "[RETIRED]" in result


class TestVerifyModeResearch:
    """06:00-07:01 live: verify_claim blocked RESEARCH ~10x -> VERIFY loop ->
    two cognitive resets. Verification may research, under budget."""
    VERIFY_CLAIMS = [dict(HUNGRY_CLAIM, status="hypothesis",
                          evidence=[{"kind": "experiment", "ref": "r"}])]

    def test_research_legal_during_verify(self):
        d = Arbiter().decide(_project([]), self.VERIFY_CLAIMS)
        assert d.mode == "verify_claim"
        assert d.permits("RESEARCH: regularization terms in transformers")
        assert d.permits("VERIFY: C1")

    def test_verify_research_budget_still_applies(self):
        history = [f"Step 3 [RESEARCH]: RESEARCH: q{i} -> nothing usable found."
                   for i in range(RESEARCH_BUDGET + 1)]
        d = Arbiter().decide(_project(history), self.VERIFY_CLAIMS)
        assert d.mode == "verify_claim"
        assert not d.permits("RESEARCH: one more search")
        assert d.permits("VERIFY: C1")


class TestVerifierBypass:
    """22:19 live: a valid PATCH (old-text on disk, two pipes) was ABORTED BY
    VERIFICATION with a confabulated reason. Deterministic precheck wins."""

    def _dreamer_with_verifier(self, tmp_path):
        from astra_v4.activate import V4Core, _wrap_verifier
        from astra_v4.arbiter import Arbiter
        paper = FakePaper()
        dreamer = FakeDreamer(_project([]), paper)
        dreamer._verify_command_before_execute = (
            lambda c, p, l: (None, "ABORT - confabulated complaint"))
        core = V4Core(arbiter=Arbiter(str(tmp_path)), workspace=str(tmp_path),
                      dreamer=dreamer, bridge=None)
        _wrap_verifier(core)
        return dreamer

    def test_valid_patch_skips_llm_proofread(self, tmp_path):
        (tmp_path / "exp_a.py").write_text("data = json.load(f)\nprint(data)\n")
        dreamer = self._dreamer_with_verifier(tmp_path)
        cmd = "PATCH: exp_a.py | data = json.load(f) | data = json.loads(f.read())"
        verified, note = dreamer._verify_command_before_execute(cmd, {}, "")
        assert verified == cmd
        assert "precheck" in note

    def test_invalid_patch_still_goes_to_original_verifier(self, tmp_path):
        (tmp_path / "exp_a.py").write_text("real = 1\n")
        dreamer = self._dreamer_with_verifier(tmp_path)
        cmd = "PATCH: exp_a.py | imagined = 2 | x = 3"
        verified, note = dreamer._verify_command_before_execute(cmd, {}, "")
        assert verified is None          # original (aborting) verifier ran

    def test_non_patch_untouched(self, tmp_path):
        dreamer = self._dreamer_with_verifier(tmp_path)
        verified, _ = dreamer._verify_command_before_execute(
            "WRITE: f.py | print(1)", {}, "")
        assert verified is None          # original verifier still owns WRITE


class TestForesight:
    """The oracle was the last big liar: conf=0.95 always, surprise ~0.9 always,
    valence pinned at +0.98 across four live runs. Foresight makes forecasts
    falsifiable, surprise directional, and confidence calibrated."""

    FORECAST_JSON = ('{"will_succeed": true, "expectation": "the experiment runs '
                     'and prints a number", "confidence": 0.95}')

    def _setup(self, tmp_path):
        from astra_v4.activate import V4Core
        from astra_v4.arbiter import Arbiter
        from astra_v4 import foresight
        from oracle import PredictiveOracle, OracleConfig
        paper = FakePaper()
        dreamer = FakeDreamer(_project([]), paper)
        core = V4Core(arbiter=Arbiter(str(tmp_path)), workspace=str(tmp_path),
                      dreamer=dreamer, bridge=None)
        oracle = PredictiveOracle(
            query_lm=lambda p, **k: self.FORECAST_JSON,
            cfg=OracleConfig(state_path=str(tmp_path / "oracle_state.json")))
        foresight.wrap_oracle(core, oracle)
        return core, oracle

    def test_forecast_carries_falsifiable_flag(self, tmp_path):
        _, oracle = self._setup(tmp_path)
        pred = oracle.predict("cyc-1", "about to run an experiment")
        assert getattr(pred, "_v4_will_succeed", None) is True
        assert pred.confidence == 0.95

    def test_correct_call_is_not_astonishing_wrong_call_stings(self, tmp_path):
        core, oracle = self._setup(tmp_path)
        pred_hit = oracle.predict("cyc-hit", "running a solid experiment")
        oracle.query_lm = None              # deterministic lexical compare
        report_hit = oracle.reconcile(
            pred_hit, "SUCCESS: EXPERIMENT 'exp_x' ran.\nSTDOUT:\n42")
        oracle.query_lm = lambda p, **k: self.FORECAST_JSON
        pred_miss = oracle.predict("cyc-miss", "running a shaky experiment")
        oracle.query_lm = None
        report_miss = oracle.reconcile(
            pred_miss, "ERROR: EXPERIMENT failed.\nTraceback (most recent call last)")
        assert report_hit.magnitude < 0.5           # routine success: low surprise
        assert report_miss.magnitude > report_hit.magnitude + 0.3
        assert core.forecast_hits == 1 and core.forecast_misses == 1

    def test_chronic_overconfidence_gets_shrunk(self, tmp_path):
        core, oracle = self._setup(tmp_path)
        report = None
        for i in range(8):                           # says 0.95, always wrong
            pred = oracle.predict(f"cyc-{i}", "another confident attempt")
            oracle.query_lm = None
            report = oracle.reconcile(
                pred, "ERROR: failed.\nTraceback (most recent call last)")
            oracle.query_lm = lambda p, **k: self.FORECAST_JSON
        assert core.forecast_misses == 8
        assert report.confidence < 0.6               # 0.95 stated, ~0.55 heard

    def test_calibration_survives_restart(self, tmp_path):
        from astra_v4.activate import V4Core
        from astra_v4.arbiter import Arbiter
        from astra_v4 import v4_state
        core, oracle = self._setup(tmp_path)
        pred = oracle.predict("cyc-1", "x")
        oracle.query_lm = None
        oracle.reconcile(pred, "SUCCESS: ran")
        core.retired_experiments.add("bridging_tension_scan")
        v4_state.save(core)
        fresh = V4Core(arbiter=Arbiter(str(tmp_path)), workspace=str(tmp_path),
                       dreamer=FakeDreamer(_project([]), FakePaper()), bridge=None)
        v4_state.load(fresh)
        assert fresh.forecast_hits == 1
        assert "bridging_tension_scan" in fresh.retired_experiments

    def test_no_flag_passthrough_untouched(self, tmp_path):
        core, oracle = self._setup(tmp_path)
        oracle.query_lm = None                      # no LLM -> no flag, conf 0.5
        pred = oracle.predict("cyc-plain", "situation")
        report = oracle.reconcile(pred, "SUCCESS: something happened")
        assert getattr(pred, "_v4_will_succeed", None) is None
        assert core.forecast_hits == 0 and core.forecast_misses == 0
        assert report is not None                   # root behaviour preserved


class TestDowngradeTallyOrder:
    """2026-06-11 09:11-13:34: every KeyError-shaped downgrade returned through
    the schema-hint branch BEFORE the tally, so retirement took 4 downgrades
    instead of 2; alias names additionally split the count across keys."""

    DOWN_KEYERROR = (
        "EXPERIMENT DOWNGRADED: 'exp_bridging_tension_scan' failed 2x and was "
        "recorded as a Limitation. Do NOT re-run it.\n"
        "RUN OUTPUT:\n"
        "=== RUN exp_bridging_tension_scan.py -> FAILED (rc=1, 1.98s) ===\n"
        "STDERR:\nTraceback (most recent call last):\nKeyError: 'Lambda'\n")

    def _wrapped(self, tmp_path, exec_fn):
        from astra_v4.activate import V4Core, _wrap_executor
        paper = FakePaper()
        dreamer = FakeDreamer(_project([]), paper)
        dreamer._execute_architect_command = exec_fn
        core = V4Core(arbiter=Arbiter(str(tmp_path)), workspace=str(tmp_path),
                      dreamer=dreamer, bridge=None)
        _wrap_executor(core)
        return core, dreamer

    def test_keyerror_downgrade_still_tallies(self, tmp_path):
        """The early-return bug: KEYERROR hint must not skip the tally."""
        core, dreamer = self._wrapped(tmp_path, lambda c, *a, **k: self.DOWN_KEYERROR)
        cmd = "EXPERIMENT: exp_bridging_tension_scan | x = 1\ny = 2\nprint(x)\n"
        dreamer._execute_architect_command(cmd)
        assert core.downgrade_counts.get("bridging_tension_scan") == 1
        result2 = dreamer._execute_architect_command(cmd)
        assert "[RETIRED]" in result2
        assert "bridging_tension_scan" in core.retired_experiments

    def test_alias_name_tallies_to_real_run_path(self, tmp_path):
        """11:51: 'exp_bridge_tension_scan' executed exp_bridging_tension_scan.py;
        the tally must follow the file that ran, not the alias she typed."""
        core, dreamer = self._wrapped(tmp_path, lambda c, *a, **k: self.DOWN_KEYERROR)
        dreamer._execute_architect_command(
            "EXPERIMENT: exp_bridge_tension_scan | x = 1\ny = 2\nprint(x)\n")
        assert core.downgrade_counts.get("bridging_tension_scan") == 1
        assert "bridge_tension_scan" not in core.downgrade_counts
        result2 = dreamer._execute_architect_command(
            "EXPERIMENT: exp_bridging_tension_scan | x = 1\ny = 2\nprint(x)\n")
        assert "[RETIRED]" in result2
        assert "bridging_tension_scan" in core.retired_experiments


class TestInstrumentRepairLegality:
    """2026-06-11 10:12-10:16 / 11:31: the bridge nudged 'steering to
    DEBUG+PATCH' while gather_evidence blocked PATCH - two organs giving
    contradictory law. And 10:41-10:59: verify_claim blocked the EXPERIMENT
    that WAS the verification computation, four times."""

    DOWNGRADED_ENTRY = (
        "Step 5 [EXPERIMENT]: EXPERIMENT: exp_scan -> "
        "EXPERIMENT DOWNGRADED: 'exp_scan' failed 2x and was recorded as a "
        "Limitation.\nRUN OUTPUT:\n"
        "=== RUN paper/experiments/exp_scan.py -> FAILED (rc=1) ===\n"
        "STDERR:\nKeyError: 'Lambda'")

    def test_patch_legal_in_gather_evidence_after_failure(self):
        d = Arbiter().decide(_project([self.DOWNGRADED_ENTRY]), [HUNGRY_CLAIM])
        assert d.mode == "gather_evidence"
        assert "PATCH" in d.allowed_verbs
        assert d.permits("PATCH: exp_scan.py | old | new")

    def test_patch_stays_illegal_without_recent_failure(self):
        d = Arbiter().decide(_project([]), [HUNGRY_CLAIM])
        assert d.mode == "gather_evidence"
        assert "PATCH" not in d.allowed_verbs

    def test_experiment_legal_under_verify_claim(self):
        claims = [dict(HUNGRY_CLAIM, status="hypothesis",
                       evidence=[{"kind": "experiment", "ref": "r"}])]
        d = Arbiter().decide(_project([]), claims)
        assert d.mode == "verify_claim"
        assert "EXPERIMENT" in d.allowed_verbs


class TestBlockingCallNeutralizer:
    """2026-06-11 13:47-13:51: a fresh experiment ended in plt.show(); the
    headless 60s kill fired twice and burned a failure strike on a script
    whose logic was fine."""

    def test_plt_show_becomes_close(self):
        cmd = ("EXPERIMENT: exp_x | import matplotlib.pyplot as plt\n"
               "plt.plot([1])\nplt.savefig('f.png')\nplt.show()\n")
        out = sanitizer.clean_command(cmd)
        assert "plt.show()" not in out
        assert "plt.close('all')" in out
        assert "plt.savefig('f.png')" in out

    def test_bare_input_line_removed(self):
        cmd = "EXPERIMENT: exp_x | x = 1\ninput('press enter')\nprint(x)\n"
        out = sanitizer.clean_command(cmd)
        assert "input('press enter')" not in out
        assert "pass  # [V4]" in out

    def test_assigned_input_untouched(self):
        body = "EXPERIMENT: exp_x | x = input('value: ')\nprint(x)\n"
        assert sanitizer.clean_command(body) == body

    def test_non_code_verbs_untouched(self):
        cmd = "RESEARCH: why does plt.show() block headless runs"
        assert sanitizer.clean_command(cmd) == cmd


class TestPatchPrefixHazard:
    """2026-06-11 13:17: old_text matched as a PREFIX of the already-fixed
    line; first-occurrence replace doubled the comma and manufactured a new
    SyntaxError, then the 13:20 reverse-patch duplicated the line."""

    def test_refuses_when_corrected_form_already_on_disk(self, tmp_path):
        f = tmp_path / "exp_combined.py"
        f.write_text("tau = {\n"
                     "  'ConstraintLevel': s_data['lambda'],\n"
                     "  'ConstraintLevel': s_data['lambda']\n"
                     "}\n")
        cmd = ("PATCH: exp_combined.py | 'ConstraintLevel': s_data['lambda'] "
               "| 'ConstraintLevel': s_data['lambda'],")
        msg = deliberator.precheck_patch(str(tmp_path), cmd)
        assert msg is not None
        assert "already exists" in msg and "MORE surrounding context" in msg

    def test_ordinary_patch_still_passes(self, tmp_path):
        f = tmp_path / "exp_ok.py"
        f.write_text("x = 1\nprint(x)\n")
        cmd = "PATCH: exp_ok.py | x = 1 | x = 2"
        assert deliberator.precheck_patch(str(tmp_path), cmd) is None


class TestPreflightSalvage:
    """2026-06-11 10:54 / 11:47: `VERIFY: C27 | <prose>` aborted twice; the
    payload was mechanically separable from the argument."""

    class R:
        def __init__(self, ok, reason="", replacement=None, warnings=None):
            self.ok = ok
            self.reason = reason
            self.replacement = replacement
            self.warnings = warnings

    def _pf(self):
        from astra_v4.activate import _make_preflight
        R = self.R

        def orig(command, **kwargs):
            if "|" in str(command):
                return R(False, "VERIFY takes a single argument and does NOT "
                                "accept a pipe payload")
            return R(True)
        return _make_preflight(orig, R)

    def test_verify_pipe_truncated_to_single_argument(self):
        pf = self._pf()
        res = pf("VERIFY: C27 | Analysis of s_novelty_context_scan.json shows...",
                 workspace="w", history=[])
        assert res.ok
        assert res.replacement == "VERIFY: C27"
        assert any("salvage" in w.lower() for w in res.warnings)

    def test_chains_pass_through_untouched(self):
        pf = self._pf()
        res = pf("CONTINUITY: status >> VERIFY: C27 | evidence", history=[])
        assert not res.ok and res.replacement is None

    def test_unrelated_aborts_untouched(self):
        from astra_v4.activate import _make_preflight
        R = self.R

        def orig(command, **kwargs):
            return R(False, "Command must use 'VERB: payload' format.")
        pf = _make_preflight(orig, R)
        res = pf("CONTINUITY | x", history=[])
        assert not res.ok and res.replacement is None


class TestRetiredRepairExclusion:
    """2026-06-11 16:10-20:01: a RETIRED instrument still syntax-broken on
    disk kept resurrecting a repair directive whose required move the executor
    refuses - ~15 cycles and one cognitive reset of arbiter-vs-executor
    contradiction."""

    BROKEN = "tau = {\n  'ConstraintLevel': s_data['lambda'],,\n}\n"

    def _workspace(self, tmp_path):
        # Ticket 4: disk-repair only for forged instruments, not exp_ probes.
        tools = tmp_path / "astra_tools"
        tools.mkdir(parents=True, exist_ok=True)
        (tools / "zombie_scan.py").write_text(self.BROKEN)
        return str(tmp_path)

    HISTORY = ["Step 4 [READ]: READ: astra_tools/zombie_scan.py -> ok"]

    def test_broken_disk_file_still_drives_repair_when_not_retired(self, tmp_path):
        arb = Arbiter(self._workspace(tmp_path))
        d = arb.decide(_project(self.HISTORY), [HUNGRY_CLAIM])
        assert d.mode == "repair"

    def test_retired_file_never_demands_repair(self, tmp_path):
        arb = Arbiter(self._workspace(tmp_path))
        arb.retired_provider = lambda: {"zombie_scan"}
        d = arb.decide(_project(self.HISTORY), [HUNGRY_CLAIM])
        assert d.mode != "repair"
        assert "RETIRED" in d.prompt_block
        assert "NEW name" in d.prompt_block

    def test_provider_errors_fail_open(self, tmp_path):
        arb = Arbiter(self._workspace(tmp_path))
        def boom():
            raise RuntimeError("x")
        arb.retired_provider = boom
        d = arb.decide(_project(self.HISTORY), [HUNGRY_CLAIM])
        assert d.mode == "repair"   # broken provider must not hide real repairs


class TestHonestyNoiseLoophole:
    """2026-06-11 noise loophole: `curve + np.random.normal(...)` exonerated
    hand-shaped simulations; fabricated lambda_opt=2.01 / tau=0.637 landed in
    the paper as experiment-weight evidence."""

    def test_additive_noise_over_closed_form_is_circular(self):
        code = textwrap.dedent("""
            import numpy as np
            lam = np.linspace(0, 10, 50)
            S = 12 - 0.05 * (lam - 4.5)**2 + np.random.normal(0, 0.5, 50)
            tau = 1.8 / (1 + ((lam - 5.5) / 3)**2) * np.random.uniform(0.9, 1.1, 50)
            best = lam[np.argmax(S * tau)]
            print(best)
        """)
        a = honesty.assess_experiment_code(code)
        assert a.circular
        assert any("cosmetic" in r for r in a.reasons)

    def test_standalone_random_source_still_exonerates(self):
        code = textwrap.dedent("""
            import numpy as np
            x = np.linspace(0, 1, 100)
            data = np.random.normal(size=100)
            score = np.exp(x) @ data
            print(score)
        """)
        assert not honesty.assess_experiment_code(code).circular


class TestClaimFamilies:
    """Runs 4-6: C22-C39 were ONE idea re-hypothesized across five project
    rotations. The family ledger persists and saturates."""

    BASE = "optimal bridging tension tau defines the structural constraint level lambda"

    def _core(self, tmp_path):
        from astra_v4.activate import V4Core, _wrap_executor
        dreamer = FakeDreamer(_project([]), FakePaper())
        core = V4Core(arbiter=Arbiter(str(tmp_path)), workspace=str(tmp_path),
                      dreamer=dreamer, bridge=None)
        _wrap_executor(core)
        return core, dreamer

    def test_sixth_restatement_is_refused(self, tmp_path):
        core, dreamer = self._core(tmp_path)
        for i in range(5):
            r = dreamer._execute_architect_command(
                f"HYPOTHESIZE: {self.BASE} variant {i}")
            assert "[SATURATED]" not in str(r)
        before = len(dreamer.executed)
        r6 = dreamer._execute_architect_command(f"HYPOTHESIZE: {self.BASE} again")
        assert str(r6).startswith("[SATURATED]")
        assert "DRAFT" in r6 and "DIFFERENT" in r6
        assert len(dreamer.executed) == before          # never reached the root

    def test_draft_reopens_the_family(self, tmp_path):
        core, dreamer = self._core(tmp_path)
        for i in range(6):
            dreamer._execute_architect_command(f"HYPOTHESIZE: {self.BASE} v{i}")
        dreamer._execute_architect_command(
            f"DRAFT: section on {self.BASE} | full argument text here")
        r = dreamer._execute_architect_command(f"HYPOTHESIZE: {self.BASE} refined")
        assert "[SATURATED]" not in str(r)

    def test_saturation_survives_restart(self, tmp_path):
        from astra_v4 import families, v4_state
        from astra_v4.activate import V4Core
        core, dreamer = self._core(tmp_path)
        for i in range(6):
            dreamer._execute_architect_command(f"HYPOTHESIZE: {self.BASE} v{i}")
        core2 = V4Core(arbiter=Arbiter(str(tmp_path)), workspace=str(tmp_path),
                       dreamer=dreamer, bridge=None)
        v4_state.load(core2)
        assert families.would_saturate(core2, self.BASE + " reworded") is not None


class TestDraftObligation:
    """Supported claims never closed - she has never once written the paper."""

    SUPPORTED = {"id": "C5", "text": "bridging tension defines lambda opt",
                 "status": "supported",
                 "evidence": [{"kind": "experiment", "ref": "r"}]}

    def test_supported_undrafted_claim_demands_draft(self):
        arb = Arbiter()
        arb.drafted_provider = lambda text: False
        d = arb.decide(_project([]), [dict(self.SUPPORTED)])
        assert d.mode == "draft_section"
        assert "DRAFT" in d.allowed_verbs
        assert d.permits("DRAFT: the section | text")
        assert "CLOSES" in d.prompt_block

    def test_drafted_claim_releases_the_obligation(self):
        arb = Arbiter()
        arb.drafted_provider = lambda text: True
        d = arb.decide(_project([]), [dict(self.SUPPORTED)])
        assert d.mode != "draft_section"


class TestInnerRetry:
    """Live 2026-06-16: _predict_refusal now skips the inner LLM retry entirely
    (it was wasting a full Gemma call that returned "Cognitive error: neural link
    severed" 6/6 times). The deterministic fallback (arbiter required move) is used
    directly without consulting the LLM."""

    def _core(self, tmp_path, llm_reply):
        from astra_v4.arbiter import Directive, _MODE_VERBS
        from astra_v4.activate import V4Core, _wrap_executor
        dreamer = FakeDreamer(_project([]), FakePaper())
        class FakeLLM:
            def __init__(self): self.calls = []
            def query(self, prompt, **k):
                self.calls.append(prompt)
                if isinstance(llm_reply, Exception):
                    raise llm_reply
                return llm_reply
        dreamer.brain.llm = FakeLLM()
        core = V4Core(arbiter=Arbiter(str(tmp_path)), workspace=str(tmp_path),
                      dreamer=dreamer, bridge=None)
        core.arbiter._current = Directive(
            mode="verify_claim", required="VERIFY: C1",
            allowed_verbs=_MODE_VERBS["verify_claim"])
        _wrap_executor(core)
        return core, dreamer

    def test_illegal_move_is_replaced_in_cycle(self, tmp_path):
        core, dreamer = self._core(tmp_path, "VERIFY: C1")
        dreamer._execute_architect_command("RESEARCH: more literature on tension")
        assert dreamer.executed[-1].startswith("VERIFY: C1")
        # Live 2026-06-16: inner retry is SKIPPED when _predict_refusal fires;
        # the deterministic fallback (arbiter required) is used without LLM.
        assert not dreamer.brain.llm.calls  # LLM not consulted

    def test_llm_failure_uses_deterministic_fallback(self, tmp_path):
        """When LLM throws, deterministic fallback substitutes the arbiter's
        required move (VERIFY: C1) rather than passing through the refused
        command and burning a full cycle on a predictable enforcement block."""
        core, dreamer = self._core(tmp_path, RuntimeError("lm down"))
        dreamer._execute_architect_command("RESEARCH: more literature")
        assert dreamer.executed[-1].startswith("VERIFY: C1")   # fallback to required

    def test_wrapped_reply_is_unwrapped(self, tmp_path):
        """21:40-21:58: gemma answers 'FINAL COMMAND: VERB: ...' - 4
        predictions, 0 replacements, all silently discarded."""
        core, dreamer = self._core(tmp_path, "FINAL COMMAND: VERIFY: C1")
        dreamer._execute_architect_command("RESEARCH: more literature")
        assert dreamer.executed[-1].startswith("VERIFY: C1")

    def test_prose_then_command_is_found(self, tmp_path):
        core, dreamer = self._core(
            tmp_path, "I should verify instead.\n`VERIFY: C1`")
        dreamer._execute_architect_command("RESEARCH: more literature")
        assert dreamer.executed[-1].startswith("VERIFY: C1")

    def test_still_illegal_revision_uses_deterministic_fallback(self, tmp_path):
        """When the LLM's revision is also illegal, the deterministic fallback
        substitutes the required move rather than passing through the original
        refused command to the enforcement gate."""
        core, dreamer = self._core(tmp_path, "SEARCH: yet more research")
        dreamer._execute_architect_command("RESEARCH: more literature")
        assert dreamer.executed[-1].startswith("VERIFY: C1")  # fallback to required


class TestHobbyCap:
    """Every cycle of runs 4-6: 'skipping hobby roll - obligation active'.
    The hobby/boredom machinery has been dead since v4 went live."""

    def test_streak_cap_grants_one_free_consultation(self, monkeypatch):
        import sys
        import types as t
        fake = t.ModuleType("dream")
        class FakeLedger:
            def __init__(self, *a, **k): pass
            def update_from_project(self, *a, **k):
                return {"mode": "gather_evidence"}
        fake.ContinuityLedger = FakeLedger
        monkeypatch.setitem(sys.modules, "dream", fake)
        from astra_v4.activate import _wrap_hobby_cap, HOBBY_STREAK_CAP
        _wrap_hobby_cap()
        led = fake.ContinuityLedger("w")
        results = [led.update_from_project({}) for _ in range(HOBBY_STREAK_CAP + 1)]
        assert results[HOBBY_STREAK_CAP - 1] is None       # the free breath
        assert results[HOBBY_STREAK_CAP] is not None       # re-derives next call
        assert all(r is not None for r in results[:HOBBY_STREAK_CAP - 1])


class TestFileRerunHonestyBypass:
    """21:13/21:23: `EXPERIMENT: name.py | python` re-ran a flagged simulation
    FILE with a trivial body; body-only assessment never fired."""

    def test_disk_script_is_assessed_when_body_is_trivial(self, tmp_path):
        from astra_v4.activate import V4Core, _wrap_executor
        exp_dir = tmp_path / "paper" / "experiments"
        exp_dir.mkdir(parents=True)
        (exp_dir / "exp_disk_demo.py").write_text(TestHonesty.GAUSSIAN_FROM_LOG)
        dreamer = FakeDreamer(_project([]), FakePaper())
        dreamer._execute_architect_command = (
            lambda c, *a, **k: "SUCCESS: ran.\nSTDOUT:\nresults")
        core = V4Core(arbiter=Arbiter(str(tmp_path)), workspace=str(tmp_path),
                      dreamer=dreamer, bridge=None)
        _wrap_executor(core)
        result = dreamer._execute_architect_command(
            "EXPERIMENT: exp_disk_demo.py | python")
        assert "DEMONSTRATION" in result
        assert core.last_experiment[1] is not None      # flagged for RECORD path


class TestRecordIdPrediction:
    """21:15 + 21:26: RECORD against a nonexistent claim id burned a full
    cycle on a mechanical error, twice, two runs in a row."""

    def _core(self, tmp_path):
        from astra_v4.activate import V4Core, _wrap_executor
        dreamer = FakeDreamer(_project([]), FakePaper())   # has claim C1
        core = V4Core(arbiter=Arbiter(str(tmp_path)), workspace=str(tmp_path),
                      dreamer=dreamer, bridge=None)
        _wrap_executor(core)
        return core, dreamer

    def test_unknown_id_is_predicted(self, tmp_path):
        from astra_v4.activate import _predict_refusal
        core, dreamer = self._core(tmp_path)
        # Ticket 10: sole open claim auto-binds ghost ids. With two open claims
        # the predictor must still refuse unknown C44.
        paper = dreamer._open_paper()
        paper._data["claims"] = [
            dict(HUNGRY_CLAIM),
            {"id": "C2", "text": "a second open claim", "status": "hypothesis",
             "evidence": []},
        ]
        r = _predict_refusal(core, "RECORD: C44 | result text | experiment")
        assert r is not None and "no claim 'C44'" in r and "C1" in r

    def test_known_id_passes(self, tmp_path):
        from astra_v4.activate import _predict_refusal
        core, _ = self._core(tmp_path)
        assert _predict_refusal(core, "RECORD: C1 | result | experiment") is None

    def test_retry_converts_to_hypothesize_in_cycle(self, tmp_path):
        # Live 2026-06-16: inner retry is skipped when _predict_refusal fires.
        # When the arbiter has no required move (free mode), the predicted-refusal
        # command passes through unchanged to real enforcement — it will be blocked
        # there. The LLM is never consulted for predicted refusals.
        core, dreamer = self._core(tmp_path)
        class FakeLLM:
            def __init__(self): self.calls = []
            def query(self, prompt, **k):
                self.calls.append(prompt)
                return "HYPOTHESIZE: tension fixes the optimal level at 4.97"
        dreamer.brain.llm = FakeLLM()
        dreamer._execute_architect_command("RECORD: C44 | result | experiment")
        # No LLM call — inner retry is fully skipped for predicted refusals
        assert not dreamer.brain.llm.calls
        # Original command passed through (enforcement will block it)
        assert dreamer.executed[-1].startswith("RECORD: C44")


class TestPhantomFiles:
    """22:40-01:02: failed WRITE leaves a .json stub but no .py; she then
    DEBUGed the phantom for ~8 cycles (cognitive reset 23:02, 2 rotations)."""

    def _core(self, tmp_path, exec_result):
        from astra_v4.activate import V4Core, _wrap_executor
        dreamer = FakeDreamer(_project([]), FakePaper())
        dreamer._execute_architect_command = lambda c, *a, **k: exec_result
        core = V4Core(arbiter=Arbiter(str(tmp_path)), workspace=str(tmp_path),
                      dreamer=dreamer, bridge=None)
        _wrap_executor(core)
        return core, dreamer

    def test_not_found_refusal_marks_and_predicts(self, tmp_path):
        from astra_v4.activate import _predict_refusal
        core, dreamer = self._core(
            tmp_path, "ERROR: 'exp_ghost.py' not found in her code surface "
                      "(workspace / tools / archives).")
        from astra_v4.activate import _exp_key
        dreamer._execute_architect_command("DEBUG: exp_ghost.py")
        assert _exp_key("exp_ghost.py") in core.missing_files
        r = _predict_refusal(core, "DEBUG: exp_ghost.py")
        assert r is not None and "[MISSING]" in r
        assert _predict_refusal(core, "PATCH: exp_ghost.py | a | b") is not None
        # trivial-body rerun is also refused...
        assert _predict_refusal(core, "EXPERIMENT: exp_ghost.py | python") is not None
        # 01:19: READ on the phantom burned a cycle + caused a rotation
        assert _predict_refusal(core, "READ: exp_ghost.py") is not None
        # ...but READ of a non-.py path is never predicted (jsons exist)
        assert _predict_refusal(core, "READ: paper/figures/exp_ghost.json") is None
        # ...but a real CREATE body must pass
        body = "import numpy as np\n" * 5
        assert _predict_refusal(core, f"EXPERIMENT: exp_ghost | {body}") is None

    def test_successful_write_clears_mark(self, tmp_path):
        core, dreamer = self._core(tmp_path, "SUCCESS: ran.\nSTDOUT:\nok")
        from astra_v4.activate import _exp_key
        core.missing_files.add(_exp_key("exp_ghost"))
        body = "import numpy as np\n" * 5
        dreamer._execute_architect_command(f"EXPERIMENT: exp_ghost | {body}")
        assert _exp_key("exp_ghost") not in core.missing_files

    def test_mark_persists_across_restart(self, tmp_path):
        from astra_v4 import v4_state
        from astra_v4.activate import V4Core
        core, _ = self._core(tmp_path, "x")
        core.missing_files.add("exp_ghost")
        v4_state.save(core)
        core2 = V4Core(arbiter=Arbiter(str(tmp_path)), workspace=str(tmp_path),
                       dreamer=None, bridge=None)
        v4_state.load(core2)
        assert "exp_ghost" in core2.missing_files


class TestClaimSortKey:
    def test_numeric_sort(self):
        from astra_v4.activate import _claim_sort_key
        ids = ["C9", "C48", "C47", "C2", "C46"]
        assert sorted(ids, key=_claim_sort_key, reverse=True)[:3] == ["C48", "C47", "C46"]


class TestLatexEscapeCollision:
    """02:39-03:06: '\\frac' written in a non-raw string became formfeed+'rac';
    matplotlib crashed for 5+ cycles while the traceback misdirected every
    PATCH at savefig instead of the label line."""

    def test_sanitizer_doubles_colliding_latex(self):
        bs = chr(92)
        cmd = ("EXPERIMENT: exp_p | plt.plot(x, label='S ($" + bs
               + "frac{d^2 S}{d " + bs + "lambda^2}=0$)')")
        out = sanitizer.clean_command(cmd)
        assert bs * 2 + "frac" in out
        assert bs * 2 + "lambda" not in out          # \\l is not an escape
        # bare newline escapes and prose verbs untouched
        assert bs * 2 not in sanitizer.clean_command(
            "EXPERIMENT: q | print('" + bs + "n')")
        assert bs * 2 not in sanitizer.clean_command(
            "HYPOTHESIZE: the peak at $" + bs + "frac{a}{b}$")

    def test_mathtext_hint_names_real_culprit(self, tmp_path):
        from astra_v4.activate import V4Core, _wrap_executor
        dreamer = FakeDreamer(_project([]), FakePaper())
        dreamer._execute_architect_command = (
            lambda c, *a, **k: "ERROR: EXPERIMENT 'exp_p' failed (attempt 1/2).\n"
            "STDERR: ... matplotlib/mathtext.py ... ParseException: Expected end "
            "of text, found '$'")
        core = V4Core(arbiter=Arbiter(str(tmp_path)), workspace=str(tmp_path),
                      dreamer=dreamer, bridge=None)
        _wrap_executor(core)
        result = dreamer._execute_architect_command("EXPERIMENT: exp_p | python")
        assert "[V4 HINT]" in result and "NOT savefig" in result


if __name__ == "__main__":
    import sys
    sys.exit(pytest.main([__file__, "-q"]))


# ─────────────────────────────────────────────────────────────────────────────
# Task-21/22/23/24/25: PATCH-on-retired in repair mode + placeholder fallback
# ─────────────────────────────────────────────────────────────────────────────

class TestRetiredPatchRepairMode:
    """Task-21 fix: PATCH on a retired experiment must pass through enforcement
    when directive.mode == 'repair', and the retirement must be cleared on
    a successful PATCH so the experiment is eligible for a fresh run."""

    FAILED_ENTRY = (
        "[EXPERIMENT]: exp_broken.py | RUNTIME_FAILED: Traceback ...\n"
        "File 'paper/experiments/exp_broken.py', line 3, in <module>\n"
        "ZeroDivisionError: division by zero"
    )

    def _core(self, tmp_path):
        from astra_v4.activate import V4Core, _make_enforce, _wrap_executor
        from astra_v4.arbiter import Arbiter, Directive, _MODE_VERBS

        exp_dir = tmp_path / "paper" / "experiments"
        exp_dir.mkdir(parents=True)
        (exp_dir / "exp_broken.py").write_text("x = 1/0\n")

        paper = FakePaper()
        paper._data["claims"] = [HUNGRY_CLAIM]
        dreamer = FakeDreamer(_project([self.FAILED_ENTRY]), paper)
        core = V4Core(arbiter=Arbiter(str(tmp_path)), workspace=str(tmp_path),
                      dreamer=dreamer, bridge=None)

        # Mark the experiment as retired
        from astra_v4.activate import _exp_key
        core.retired_experiments.add(_exp_key("exp_broken.py"))
        core.downgrade_counts[_exp_key("exp_broken.py")] = 3

        # Set repair directive
        core.arbiter._current = Directive(
            mode="repair", required="PATCH: paper/experiments/exp_broken.py | x = 1/0 | x = 1",
            allowed_verbs=_MODE_VERBS["repair"])

        bridge = FakeBridge()
        enforce = _make_enforce(core).__get__(bridge)
        return core, enforce

    def test_patch_on_retired_passes_in_repair_mode(self, tmp_path):
        """Bridge enforcement must NOT block PATCH on a retired experiment
        when directive.mode == 'repair'."""
        core, enforce = self._core(tmp_path)
        result = enforce(lambda c: "SUCCESS: patched",
                         "PATCH: paper/experiments/exp_broken.py | x = 1/0 | x = 1")
        assert result is None, f"Expected pass-through, got: {result!r}"

    def test_patch_blocked_outside_repair_mode(self, tmp_path):
        """Outside repair mode, PATCH on retired is still blocked."""
        from astra_v4.arbiter import Directive, _MODE_VERBS
        core, enforce = self._core(tmp_path)
        core.arbiter._current = Directive(
            mode="verify_claim", required="VERIFY: C1",
            allowed_verbs=_MODE_VERBS["verify_claim"])
        result = enforce(lambda c: "SUCCESS: patched",
                         "PATCH: paper/experiments/exp_broken.py | x = 1/0 | x = 1")
        assert result is not None and "RETIRED" in result

    def test_successful_patch_clears_retirement(self, tmp_path):
        """After a successful PATCH in repair mode, the experiment must be
        removed from retired_experiments so the arbiter can re-schedule it."""
        from astra_v4.activate import V4Core, _wrap_executor, _exp_key
        from astra_v4.arbiter import Arbiter, Directive, _MODE_VERBS

        exp_dir = tmp_path / "paper" / "experiments"
        exp_dir.mkdir(parents=True)
        (exp_dir / "exp_broken.py").write_text("x = 1/0\n")

        dreamer = FakeDreamer(_project([]), FakePaper())
        dreamer._execute_architect_command = (
            lambda c, *a, **k: "SUCCESS: PATCH applied — 1 replacement(s).")

        core = V4Core(arbiter=Arbiter(str(tmp_path)), workspace=str(tmp_path),
                      dreamer=dreamer, bridge=None)
        key = _exp_key("exp_broken.py")
        core.retired_experiments.add(key)
        core.downgrade_counts[key] = 3
        core.arbiter._current = Directive(
            mode="repair", required="PATCH: paper/experiments/exp_broken.py | x = 1/0 | x = 1",
            allowed_verbs=_MODE_VERBS["repair"])
        _wrap_executor(core)

        dreamer._execute_architect_command(
            "PATCH: paper/experiments/exp_broken.py | x = 1/0 | x = 1")
        assert key not in core.retired_experiments, "retirement should be cleared after PATCH"
        assert core.downgrade_counts.get(key) is None



class TestPlaceholderFallbackDiscard:
    """Tasks 22/24: when the arbiter's required_next_move is a placeholder
    command (angle-bracket or prose), _predict_refusal must refuse it so the
    deterministic fallback path discards it rather than executing it verbatim
    and wasting a cycle (or worse, looping forever on the same broken command).
    """

    def _setup_core(self, tmp_path, required_move):
        from astra_v4.activate import V4Core, _predict_refusal
        from astra_v4.arbiter import Directive, _MODE_VERBS
        dreamer = FakeDreamer(_project([]), FakePaper())
        core = V4Core(
            arbiter=Arbiter(str(tmp_path)),
            workspace=str(tmp_path),
            dreamer=dreamer,
            bridge=None,
        )
        core.arbiter._current = Directive(
            mode="repair",
            required=required_move,
            allowed_verbs=_MODE_VERBS["repair"],
        )
        return core, _predict_refusal

    def test_angle_bracket_experiment_body_is_predicted_refused(self, tmp_path):
        """NUL-bytes case: EXPERIMENT: name | <rewrite the full script cleanly>
        must be predicted as refused so the fallback is discarded."""
        core, predict = self._setup_core(
            tmp_path, "EXPERIMENT: exp_broken | <rewrite the full script cleanly>"
        )
        result = predict(core, "EXPERIMENT: exp_broken | <rewrite the full script cleanly>")
        assert result is not None, "angle-bracket body should be predicted refused"
        assert "placeholder" in result.lower()

    def test_prose_patch_placeholder_is_predicted_refused(self, tmp_path):
        """_repair_next_move case: PATCH: file | exact old failing line | fixed line
        must be predicted as refused so the fallback is discarded."""
        cmd = "PATCH: paper/experiments/exp_broken.py | exact old failing line | fixed line"
        core, predict = self._setup_core(tmp_path, cmd)
        result = predict(core, cmd)
        assert result is not None, "prose PATCH placeholder should be predicted refused"

    def test_real_patch_command_still_passes_predict(self, tmp_path):
        """A legitimate PATCH with actual content must NOT be predicted refused."""
        cmd = "PATCH: paper/experiments/exp.py | x = 1/0 | x = 1"
        core, predict = self._setup_core(tmp_path, cmd)
        result = predict(core, cmd)
        assert result is None, f"real PATCH should pass predict_refusal, got: {result}"

    def test_real_experiment_body_still_passes_predict(self, tmp_path):
        """A legitimate EXPERIMENT with a real body must NOT be predicted refused."""
        core, predict = self._setup_core(tmp_path, "EXPERIMENT: exp | pass")
        result = predict(core, "EXPERIMENT: exp_real | import numpy as np\nprint(np.pi)")
        assert result is None, f"real EXPERIMENT should pass, got: {result}"
