from command_model import parse_command, preflight_command, split_command_chain


def test_pipe_syntax_normalizes_write():
    result = preflight_command(
        "WRITE | exp_collatz_action_mod2_scan.py | print('ok')",
        workspace="astra_workspace",
    )
    assert result.ok
    assert result.replacement == "WRITE: exp_collatz_action_mod2_scan.py | print('ok')"


def test_missing_colon_normalizes_write_with_filename_payload():
    result = preflight_command(
        "WRITE load_data.py | print('ok')",
        workspace="astra_workspace",
    )

    assert result.ok
    assert result.replacement == "WRITE: load_data.py | print('ok')"


def test_pipe_syntax_normalizes_experiment():
    result = preflight_command(
        "EXPERIMENT | collatz_action_mod2_scan | print('ok')",
        workspace="astra_workspace",
    )
    assert result.ok
    assert result.replacement == "EXPERIMENT: collatz_action_mod2_scan | print('ok')"


def test_pipe_syntax_normalizes_later_chain_segment():
    command = "HYPOTHESIZE: claim text >> EXPERIMENT | scan | print('ok')"
    assert split_command_chain(command) == [
        "HYPOTHESIZE: claim text",
        "EXPERIMENT | scan | print('ok')",
    ]
    result = preflight_command(command, workspace="astra_workspace")
    assert result.ok
    assert result.replacement == "HYPOTHESIZE: claim text >> EXPERIMENT: scan | print('ok')"


def test_missing_colon_normalizes_later_chain_segment():
    command = "HYPOTHESIZE: claim text >> WRITE load_data.py | print('ok')"
    assert split_command_chain(command) == [
        "HYPOTHESIZE: claim text",
        "WRITE load_data.py | print('ok')",
    ]

    result = preflight_command(command, workspace="astra_workspace")

    assert result.ok
    assert result.replacement == "HYPOTHESIZE: claim text >> WRITE: load_data.py | print('ok')"


def test_patch_unanchored_rest_of_file_ellipsis_fails_preflight():
    result = preflight_command(
        "PATCH: demo.py | ... (rest of file) | print('new')",
        workspace="astra_workspace",
    )

    assert not result.ok
    assert "placeholder" in result.reason


def test_patch_anchored_ellipsis_wildcard_passes_preflight(tmp_path):
    (tmp_path / "demo.py").write_text("def f():\n    x = 1\n    return x\n", encoding="utf-8")

    result = preflight_command(
        "PATCH: demo.py | def f():\n...\n    return x | def f():\n    return 2",
        workspace=str(tmp_path),
    )

    assert result.ok


def test_script_alias_with_fenced_body_normalizes_to_experiment():
    command = (
        "WRITE_COMPLETE_SCRIPT | collatz_hausdorff_dim_scan.py\n"
        "# Complete implementation\n"
        "```python\n"
        "print('dimension', 0.5)\n"
        "```"
    )

    result = preflight_command(command, workspace="astra_workspace")

    assert result.ok
    assert result.replacement == (
        "EXPERIMENT: collatz_hausdorff_dim_scan | print('dimension', 0.5)"
    )


def test_script_alias_chain_segment_normalizes_to_experiment():
    command = (
        "HYPOTHESIZE: claim text >> WRITE_COMPLETE_SCRIPT | scan.py\n"
        "```python\n"
        "print('ok')\n"
        "```"
    )

    assert split_command_chain(command) == [
        "HYPOTHESIZE: claim text",
        "WRITE_COMPLETE_SCRIPT | scan.py\n```python\nprint('ok')\n```",
    ]

    result = preflight_command(command, workspace="astra_workspace")

    assert result.ok
    assert result.replacement == (
        "HYPOTHESIZE: claim text >> EXPERIMENT: scan | print('ok')"
    )


def test_lowercase_experiment_template_placeholder_fails_preflight():
    result = preflight_command(
        "EXPERIMENT: scan | <one complete, self-contained python script>",
        workspace="astra_workspace",
    )

    assert not result.ok
    assert "placeholder" in result.reason


def test_experiment_name_only_normalizes_to_existing_script(tmp_path):
    script = tmp_path / "paper" / "experiments" / "exp_existing_probe.py"
    script.parent.mkdir(parents=True)
    script.write_text("print('ok')", encoding="utf-8")

    result = preflight_command(
        "EXPERIMENT: existing_probe",
        workspace=str(tmp_path),
    )

    assert result.ok
    assert result.replacement == "EXPERIMENT: existing_probe | paper/experiments/exp_existing_probe.py"


def test_experiment_placeholder_body_runs_existing_script(tmp_path):
    script = tmp_path / "paper" / "experiments" / "exp_existing_probe.py"
    script.parent.mkdir(parents=True)
    script.write_text("print('ok')", encoding="utf-8")

    result = preflight_command(
        "EXPERIMENT: existing_probe | <one complete, self-contained python script>",
        workspace=str(tmp_path),
    )

    assert result.ok
    assert result.replacement == "EXPERIMENT: existing_probe | paper/experiments/exp_existing_probe.py"


def test_experiment_name_only_keeps_legacy_root_script_compatible(tmp_path):
    (tmp_path / "exp_existing_probe.py").write_text("print('ok')", encoding="utf-8")

    result = preflight_command(
        "EXPERIMENT: existing_probe",
        workspace=str(tmp_path),
    )

    assert result.ok
    assert result.replacement == "EXPERIMENT: existing_probe | exp_existing_probe.py"


def test_experiment_placeholder_intro_with_fenced_code_normalizes():
    command = (
        "INSTALL: ripser >> EXPERIMENT: exp_ph_attention_separation | "
        "<complete script below>\n"
        "```python\n"
        "print('real code')\n"
        "```"
    )

    result = preflight_command(command, workspace="astra_workspace")

    assert result.ok
    assert result.replacement == (
        "INSTALL: ripser >> EXPERIMENT: exp_ph_attention_separation | "
        "print('real code')"
    )


def test_experiment_whole_body_triple_quote_script_normalizes():
    result = preflight_command(
        "EXPERIMENT: wrapped | '''\nimport numpy as np\nprint(np.__name__)\n'''",
        workspace="astra_workspace",
    )

    assert result.ok
    assert result.replacement == (
        "EXPERIMENT: wrapped | import numpy as np\nprint(np.__name__)"
    )


def test_draft_literal_prose_placeholder_fails_preflight():
    result = preflight_command(
        (
            "DRAFT: Formal Definitions | <expanded mathematical exposition "
            "defining self-attention fixed points within Lagrangian loss manifolds>"
        ),
        workspace="astra_workspace",
    )

    assert not result.ok
    assert "placeholder" in result.reason


def test_write_html_tags_are_not_mistaken_for_placeholders():
    result = preflight_command(
        "WRITE: index.html | <div class=\"app\">Hello</div>",
        workspace="astra_workspace",
    )

    assert result.ok


def test_restore_is_known_without_workspace_warning():
    result = preflight_command(
        "RESTORE: deleted/20260606_010101/notes/safe.txt",
        workspace="astra_workspace",
    )

    assert result.ok
    assert not result.warnings


def test_continuity_status_is_known_read_only_command():
    result = preflight_command(
        "CONTINUITY: status",
        workspace="astra_workspace",
    )

    assert result.ok


def test_record_placeholder_evidence_fails_preflight():
    result = preflight_command(
        "RECORD: C1 | actual result from latest experiment | experiment",
        workspace="astra_workspace",
    )

    assert not result.ok
    assert "concrete evidence text" in result.reason


def test_cite_placeholder_evidence_fails_preflight():
    result = preflight_command(
        "CITE: C1 | actual source or finding from latest research",
        workspace="astra_workspace",
    )

    assert not result.ok
    assert "concrete evidence text" in result.reason


# ── Reasoning-model command extraction (audit 2026-07-08) ──────────────────────
# DeepSeek-R1-distill & similar reason in prose and emit near-miss verbs. These
# pin the two rescues so a good command is never again lost to FAILED_PARSE.
from command_model import lift_bare_verb_command as _lift


def test_synonym_hypothesis_remaps_to_hypothesize():
    raw = "HYPOTHESIS: Joint curvature is the structural metric."
    # U4-1: canonicalize_verb may fix this at parse time (no replacement needed),
    # or preflight may still emit a replacement — either path is correct.
    r = preflight_command(raw, workspace="astra_workspace")
    assert r.ok
    from command_model import parse_command, canonicalize_verb
    assert canonicalize_verb(raw) == "HYPOTHESIZE"
    cmd = parse_command(raw)
    assert cmd is not None and cmd.verb == "HYPOTHESIZE"
    if r.replacement:
        assert r.replacement.upper().startswith("HYPOTHESIZE:")


def test_lift_bare_cite_from_prose():
    raw = "CITE: paper/claim_0000162762\nThis is legal because it needs no prior state."
    assert _lift(raw) == "CITE: paper/claim_0000162762"


def test_lift_first_verb_from_multi_verb_response():
    raw = ("HYPOTHESIS: dissonance matters.\n"
           "RESEARCH: plot.py | import numpy\n"
           "DRAFT: exp.py | # x")
    lifted = _lift(raw)
    assert lifted is not None and lifted.upper().startswith("HYPOTHESIS:")


def test_lift_returns_none_on_pure_prose():
    assert _lift("Based on your research, here are some steps to run experiments.") is None


def test_lifted_command_survives_preflight():
    raw = "Here is my move.\nRESEARCH: topological tears in narrative manifolds\nThat should help."
    lifted = _lift(raw)
    assert lifted is not None
    assert preflight_command(lifted, workspace="astra_workspace").ok


# ── Phantom-PATCH redirect (audit 2026-07-08, help-the-model) ──────────────────
# A 7B looped trying to PATCH a file a failed EXPERIMENT never wrote. PATCH on a
# target that neither exists nor has a close match is redirected to the create path.
import os as _os
import tempfile as _tf


def test_patch_phantom_file_redirects():
    with _tf.TemporaryDirectory() as td:
        r = preflight_command("PATCH: paper/experiments/betti_analyzer.py | fix | stuff",
                              workspace=td, history=[])
        assert not r.ok
        assert "does not exist" in (r.reason or "")
        assert "EXPERIMENT" in (r.reason or "") or "WRITE" in (r.reason or "")


def test_patch_close_match_not_blocked():
    # A name/extension slip with a close existing file must still reach the
    # downstream fuzzy resolver (not hard-blocked as a phantom).
    with _tf.TemporaryDirectory() as td:
        _os.makedirs(_os.path.join(td, "paper", "experiments"), exist_ok=True)
        with open(_os.path.join(td, "paper", "experiments", "exp_entropy_scan.py"), "w") as fh:
            fh.write("print(1)\n")
        r = preflight_command("PATCH: entropy_scan.py | print(1) | print(2)",
                              workspace=td, history=[])
        assert r.ok, r.reason


def test_patch_existing_file_passes():
    with _tf.TemporaryDirectory() as td:
        with open(_os.path.join(td, "real.py"), "w") as fh:
            fh.write("x = 1\n")
        r = preflight_command("PATCH: real.py | x = 1 | x = 2", workspace=td, history=[])
        assert r.ok, r.reason

# ── RESEARCH-about-local-file translation (second skin, 2026-07-08) ────────
# Live 20:59-21:24: she web-searched her own scripts by name three times
# ("How does ... `exp_simple_feedback_loop.py` compute entropy?") and the web,
# never having seen the file, returned segfault/ltrace noise that got
# confabulated into KNOWN FACTS. A query naming an on-disk .py file is an
# intention to KNOW THE FILE -- preflight now translates it to READ.

def test_research_naming_local_file_translates_to_read():
    import os as _os, tempfile as _tf
    with _tf.TemporaryDirectory() as td:
        _os.makedirs(_os.path.join(td, "paper", "experiments"))
        with open(_os.path.join(td, "paper", "experiments", "exp_loop.py"), "w") as fh:
            fh.write("import numpy as np\n")
        r = preflight_command(
            "RESEARCH: How does the feedback loop in `exp_loop.py` compute entropy?",
            workspace=td)
        assert r.ok
        assert r.replacement == "READ: paper/experiments/exp_loop.py", r.replacement
        assert r.warnings and "cannot see your workspace" in r.warnings[0]


def test_search_with_explicit_local_path_translates_to_read():
    import os as _os, tempfile as _tf
    with _tf.TemporaryDirectory() as td:
        _os.makedirs(_os.path.join(td, "paper", "experiments"))
        with open(_os.path.join(td, "paper", "experiments", "exp_loop.py"), "w") as fh:
            fh.write("x = 1\n")
        r = preflight_command(
            "SEARCH: why does paper/experiments/exp_loop.py print nothing",
            workspace=td)
        assert r.ok
        assert r.replacement == "READ: paper/experiments/exp_loop.py", r.replacement


def test_research_about_nonlocal_topic_passes_untouched():
    import tempfile as _tf
    with _tf.TemporaryDirectory() as td:
        r = preflight_command(
            "RESEARCH: libraries that can compute Betti numbers from real data",
            workspace=td)
        assert r.ok
        assert r.replacement is None, r.replacement


def test_research_naming_nonexistent_file_passes_untouched():
    import tempfile as _tf
    with _tf.TemporaryDirectory() as td:
        r = preflight_command(
            "RESEARCH: what does some_module.py from scikit-learn do internally",
            workspace=td)
        assert r.ok
        assert r.replacement is None, r.replacement


# ---------------------------------------------------------------------------
# Markdown-emphasis verb debris (live 2026-07-09 10:46): '**FINAL COMMAND:**'
# with the verb on the next line arrived as verb '**\nFORGE' -> unknown verb,
# cycle wasted. parse_command now strips decoration from the verb token only.
# ---------------------------------------------------------------------------

def test_bold_tag_with_verb_on_next_line_parses():
    c = parse_command(
        "**\nFORGE: paper/tools/check_dependencies.py | import subprocess")
    assert c is not None and c.verb == "FORGE"


def test_bold_wrapped_verb_inline_parses():
    c = parse_command("**EXPERIMENT**: probe | print(1)")
    assert c is not None and c.verb == "EXPERIMENT"


def test_underscore_inside_verb_survives_stripping():
    c = parse_command("EXECUTE_TOOL: betti_calculator")
    assert c is not None and c.verb == "EXECUTE_TOOL"


def test_slash_joined_verb_resolves_to_first_known_component():
    # Live 2026-07-09 12:23: the offline hint's "FORGE/EXECUTE_TOOL" phrasing
    # taught a literal compound verb that preflight rejected.
    c = parse_command("FORGE/EXECUTE_TOOL: local_topo_calculator.py | code")
    assert c is not None and c.verb == "FORGE"
    c2 = parse_command("READ/GREP/DOCS: astra_tools/betti_calculator.py")
    assert c2 is not None and c2.verb == "READ"


# ---------------------------------------------------------------------------
# Identical web queries are deterministic (live 2026-07-09 12:42-12:53: same
# scholarly RESEARCH re-issued ~8x in 12 minutes). Third occurrence must stop
# prescriptively; non-web verbs keep the old warning-only behaviour.
# ---------------------------------------------------------------------------

def test_third_identical_research_blocked_prescriptively():
    cmd = "RESEARCH: identify libraries for computing semantic entropy"
    hist = [cmd, "READ: x.py", cmd]
    r = preflight_command(cmd, workspace="/tmp", history=hist)
    assert not r.ok
    assert "SAME snippets" in r.reason
    assert "HYPOTHESIZE" in r.reason  # teaches the way out


def test_second_identical_research_still_allowed():
    cmd = "RESEARCH: identify libraries for computing semantic entropy"
    r = preflight_command(cmd, workspace="/tmp", history=[cmd])
    assert r.ok


def test_third_identical_non_web_verb_warns_but_passes():
    cmd = "REFLECT: the same thought again"
    hist = [cmd, cmd]
    r = preflight_command(cmd, workspace="/tmp", history=hist)
    assert r.ok
    assert any("times in recent history" in w for w in (r.warnings or []))


# ---------------------------------------------------------------------------
# Novelty gate (live 2026-07-09 12:53-13:11): ~15 rephrasings of the same
# scholarly query in one hour, each dodging the exact-match cap by rewording.
# A web query must contain at least one concept not already searched.
# ---------------------------------------------------------------------------

_REPHRASE_HISTORY = [
    "RESEARCH: Identify existing tools that can compute semantic entropy from topic networks locally.",
    "RESEARCH: Identify specific libraries for computing semantic entropy using topological data analysis and Grothendieck topoi.",
    "RESEARCH: How can topological data analysis tools and libraries be effectively applied to modeling semantic entropy counteraction?",
]


def test_rephrased_query_with_no_new_concepts_blocked():
    r = preflight_command(
        "RESEARCH: Identify if any existing libraries can be adapted to "
        "measure semantic entropy using topological data analysis and "
        "Grothendieck topoi.",
        workspace="/tmp", history=_REPHRASE_HISTORY)
    assert not r.ok
    assert "NO new concepts" in r.reason
    assert "ripser" in r.reason  # teaches what a new concept looks like


def test_query_with_one_new_concept_allowed():
    r = preflight_command(
        "RESEARCH: does the ripser python package expose betti numbers directly",
        workspace="/tmp", history=_REPHRASE_HISTORY)
    assert r.ok, r.reason


def test_fresh_topic_with_few_prior_queries_allowed():
    r = preflight_command(
        "RESEARCH: semantic entropy topological analysis",
        workspace="/tmp", history=_REPHRASE_HISTORY[:2])
    assert r.ok, r.reason


def test_non_web_verbs_ignore_novelty_gate():
    r = preflight_command(
        "REFLECT: semantic entropy topological grothendieck topoi networks",
        workspace="/tmp", history=_REPHRASE_HISTORY)
    assert r.ok


# ---------------------------------------------------------------------------
# Run 62 (live 2026-07-20 22:28-22:37): she evaded the exact-repeat guard by
# re-issuing the same web query with one or two words swapped ~8x. The
# novelty guard now blocks a query that reuses >= ~75% of recently searched
# content words (a rephrase), while still allowing a genuinely new concept
# cluster through.
# ---------------------------------------------------------------------------

def test_rephrased_research_blocked_after_repeats():
    base = ("RESEARCH: Identify a specific measurable quantity to compute "
            "using persistent homology for fractal patterns")
    hist = [
        "RESEARCH: Identify the specific measurable quantity to compute using "
        "persistent homology for fractal patterns",
        "RESEARCH: compute a specific measurable quantity using persistent "
        "homology for fractal patterns",
        "RESEARCH: Identify what specific measurable quantity persistent "
        "homology fractal patterns compute",
    ]
    r = preflight_command(base, workspace="/tmp", history=hist)
    assert not r.ok
    assert "no new concept" in r.reason.lower(), r.reason


def test_genuinely_new_concept_research_allowed_after_repeats():
    hist = [
        "RESEARCH: Identify a specific measurable quantity to compute using "
        "persistent homology for fractal patterns",
        "RESEARCH: Identify the specific measurable quantity using persistent "
        "homology for fractal patterns",
        "RESEARCH: compute specific measurable quantity persistent homology "
        "fractal patterns",
    ]
    r = preflight_command(
        "RESEARCH: benchmark ripser gudhi runtime memory on point clouds",
        workspace="/tmp", history=hist)
    assert r.ok, r.reason


def test_novelty_guard_dormant_before_three_priors():
    # fewer than min_prior recent web queries -> fresh topic, never blocked
    hist = [
        "RESEARCH: persistent homology fractal patterns measurable quantity",
    ]
    r = preflight_command(
        "RESEARCH: persistent homology fractal patterns measurable quantity",
        workspace="/tmp", history=hist)
    assert r.ok, r.reason


# ---------------------------------------------------------------------------
# Run 69 (live 2026-07-20 23:57): a multi-pipe PATCH ("file | code | code |
# code", 9B using | as a line separator) to a NONEXISTENT file is a create --
# nothing to corrupt -- so it converts to EXPERIMENT (creates + runs + heals).
# A multi-pipe PATCH to an EXISTING file stays a teaching abort (ambiguous).
# ---------------------------------------------------------------------------

def test_multipipe_patch_absent_file_converts_to_experiment():
    import tempfile as _tf
    with _tf.TemporaryDirectory() as td:
        r = preflight_command(
            "PATCH: paper/experiments/betti_calc.py | import numpy as np | "
            "data = np.random.rand(10, 2) | print(data.mean())",
            workspace=td)
        assert r.ok, r.reason
        assert r.replacement.startswith("EXPERIMENT: betti_calc | "), r.replacement
        assert "import numpy as np" in r.replacement
        assert "print(data.mean())" in r.replacement
        assert "|" not in r.replacement.split("|", 1)[1]  # body has no pipes left


def test_multipipe_patch_existing_file_still_teaches():
    import os as _os, tempfile as _tf
    with _tf.TemporaryDirectory() as td:
        d = _os.path.join(td, "paper", "experiments")
        _os.makedirs(d)
        with open(_os.path.join(d, "exp_real.py"), "w") as fh:
            fh.write("x = 1\n")
        r = preflight_command(
            "PATCH: paper/experiments/exp_real.py | a | b | c",
            workspace=td)
        assert not r.ok
        assert "too many" in r.reason.lower()


# ---------------------------------------------------------------------------
# Run 84 (live 2026-07-21 22:59-23:29): the novelty guard was DEAD in real
# runs -- history is stored as "Step N [VERB]: <summary> -> <log>", but the
# guard used an anchored re.match expecting the entry to START with
# "RESEARCH:", so `prior` was always empty and ~10 rephrased-research cycles
# ran unchecked across two projects. These tests use the REAL history format
# (the earlier novelty tests used raw "RESEARCH: ..." strings, which is why
# they passed while live behaviour looped). re.search now reads the embedded
# query, and the window is widened since web queries are interleaved.
# ---------------------------------------------------------------------------

_REAL_FORMAT_RESEARCH_HISTORY = [
    "Step 1 [RESEARCH]: RESEARCH: Identify specific computational efficiency "
    "metrics to measure for fractal generation. -> SUCCESS: found literature snippets",
    "Step 2 [HYPOTHESIZE]: HYPOTHESIZE: Define computational efficiency metrics "
    "-> registered claim C1",
    "Step 3 [EYES]: observed physical surroundings -> visual insight acquired",
    "Step 4 [RESEARCH]: RESEARCH: Identify existing literature on computational "
    "efficiency metrics for fractal generation. -> SUCCESS: snippets returned",
    "Step 5 [RECORD]: RECORD: C1 | literature review | literature -> recorded",
    "Step 6 [RESEARCH]: RESEARCH: Explore existing literature on computational "
    "efficiency metrics for fractal generation. -> SUCCESS: snippets returned",
]


def test_novelty_guard_fires_on_real_history_format():
    # The exact live loop: a fourth rephrase adding only "based"/"review".
    r = preflight_command(
        "RESEARCH: Identify specific computational efficiency metrics to measure "
        "for fractal generation based on the literature review.",
        workspace="/tmp", history=_REAL_FORMAT_RESEARCH_HISTORY)
    assert not r.ok
    assert "no new concept" in r.reason.lower(), r.reason


def test_genuinely_new_concept_passes_real_history_format():
    r = preflight_command(
        "RESEARCH: does the ripser python package expose betti barcodes directly",
        workspace="/tmp", history=_REAL_FORMAT_RESEARCH_HISTORY)
    assert r.ok, r.reason


def test_interleaved_research_still_seen_across_wider_window():
    # web queries separated by many non-web cycles must still be counted
    hist = []
    for i in range(3):
        hist.append(f"Step {i*4+1} [RESEARCH]: RESEARCH: measure fractal "
                    f"generation efficiency metrics -> SUCCESS")
        hist.append(f"Step {i*4+2} [EYES]: observed surroundings -> insight")
        hist.append(f"Step {i*4+3} [HYPOTHESIZE]: HYPOTHESIZE: a claim -> C{i}")
        hist.append(f"Step {i*4+4} [EXPERIMENT]: EXPERIMENT: e | print(1) -> ok")
    r = preflight_command(
        "RESEARCH: measure fractal generation efficiency metrics now",
        workspace="/tmp", history=hist)
    assert not r.ok
    assert "no new concept" in r.reason.lower(), r.reason

def test_experiment_arrow_normalizes_to_pipe():
    """Live 2026-07-31: history-echo EXPERIMENT: name -> code becomes pipe form."""
    result = preflight_command(
        "EXPERIMENT: box_dimension_scaling -> from astra_tools.fractals import sierpinski; print(1)",
        workspace="astra_workspace",
    )
    assert result.ok, result.reason
    assert result.replacement is not None
    assert "|" in result.replacement
    assert "->" not in result.replacement.split(":", 1)[1]
    assert result.replacement.startswith("EXPERIMENT: box_dimension_scaling |")

