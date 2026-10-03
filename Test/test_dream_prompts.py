from dream_prompts import build_architect_prompt


def _repo_root():
    """Repo root, regardless of where this test file lives.

    The suite moved from the repo root into Test/ on 2026-08-03, so
    dirname(__file__) is no longer the root. pytest.ini marks it.
    """
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d


def test_architect_prompt_documents_continuity_command():
    prompt = build_architect_prompt(
        ego="Identity: test.",
        inquiry_question="What holds continuity?",
        hypothesis="Continuity is explicit.",
        open_questions="  (none)",
        paper_block="# Paper",
        last_action_result="None",
        workspace_files=[],
        stagnation_line="",
        debugging_line="",
        meta_cognitive_block="None.",
        coping_block="None.",
        relevant_lessons="None.",
        history_block="None.",
        relevant_tools="None.",
        user_voice="None.",
        compass_block="None.",
        continuity_block="ACTIVE OBLIGATION: VERIFY CLAIM",
    )

    assert "=== CONTINUITY LEDGER" in prompt
    assert "CONTINUITY: status" in prompt
    assert "ACTIVE OBLIGATION: VERIFY CLAIM" in prompt

# ── Continuity note (Jasper's channel to a waking ASTRA, 2026-07-08) ────────
# Restarts preserve her state but interrupt her mid-thought, and the world can
# change while she sleeps. continuity_note.txt is shown ONCE (injected right
# after IDENTITY), then archived to notes_archive/ beside it. Tests use the
# ASTRA_CONTINUITY_NOTE_PATH override: this mount forbids deletes, so the
# channel must never be exercised against the real project root from tests.

_KW = dict(
    ego="Identity: test.", inquiry_question="q", hypothesis="h",
    open_questions="o", paper_block="p", last_action_result="l",
    workspace_files=[], stagnation_line="", debugging_line="",
    meta_cognitive_block="", coping_block="", relevant_lessons="",
    history_block="", relevant_tools="", user_voice="", compass_block="",
)


def _with_note_env(path):
    import os
    os.environ["ASTRA_CONTINUITY_NOTE_PATH"] = path


def _clear_note_env():
    import os
    os.environ.pop("ASTRA_CONTINUITY_NOTE_PATH", None)


def test_continuity_note_shown_once_then_archived():
    import glob
    import os
    import tempfile
    import dream_prompts as dp

    with tempfile.TemporaryDirectory() as td:
        note = os.path.join(td, "continuity_note.txt")
        with open(note, "w", encoding="utf-8") as fh:
            fh.write("TEST-NOTE-MARKER: while you rested, FORGE became always legal.")
        _with_note_env(note)
        try:
            out = dp.build_architect_prompt(**_KW)
            assert "CONTINUITY NOTE" in out
            assert "TEST-NOTE-MARKER" in out
            assert out.index("TEST-NOTE-MARKER") < out.index("=== WHAT YOU ARE ==="), (
                "note must appear right after IDENTITY")
            assert not os.path.exists(note), "note must be consumed after one showing"
            assert glob.glob(os.path.join(td, "notes_archive", "continuity_note_*.txt")), (
                "consumed note must be archived, never lost")
            out2 = dp.build_architect_prompt(**_KW)
            assert "TEST-NOTE-MARKER" not in out2, "note must be one-shot"
        finally:
            _clear_note_env()


def test_pending_note_at_default_location_survives_pytest_runs():
    # The guard: without the env override, a note at the DEFAULT location is
    # invisible to prompts built under pytest (incl. ASTRA's own self-eval
    # gate) and must never be consumed by them -- it belongs to her real waking.
    import os
    import dream_prompts as dp

    _clear_note_env()
    assert "PYTEST_CURRENT_TEST" in os.environ  # sanity: guard is active
    root = os.path.dirname(os.path.abspath(dp.__file__))
    default_note = os.path.join(root, "continuity_note.txt")

    def _read_tolerant():
        # This mount serves hot files inconsistently (exists() may race open());
        # treat any OSError as "unreadable right now", never as a test failure.
        try:
            with open(default_note, encoding="utf-8") as fh:
                return fh.read().strip()
        except OSError:
            return None

    before = _read_tolerant()
    out = dp.build_architect_prompt(**_KW)
    assert "CONTINUITY NOTE (left for you" not in out
    if before:
        assert before not in out, "pending note leaked into a pytest prompt"
        # the invariant that matters: a pytest build must never CONSUME the note
        assert os.path.exists(default_note), (
            "pending note vanished during a pytest run -- the guard failed")


def test_no_note_no_change():
    import os
    import tempfile
    import dream_prompts as dp
    with tempfile.TemporaryDirectory() as td:
        _with_note_env(os.path.join(td, "continuity_note.txt"))  # nothing there
        try:
            out = dp.build_architect_prompt(**_KW)
            assert "CONTINUITY NOTE (left for you" not in out
        finally:
            _clear_note_env()


# ---------------------------------------------------------------------------
# Offline-aware MUST-list (live 2026-07-09 10:59-11:01): evidence mode LISTED
# RESEARCH/SEARCH as legal while the offline hint said do-not-reissue; the
# louder instruction won and ~6 cycles burned on dead DNS.
# ---------------------------------------------------------------------------

def test_offline_web_filter_online_is_noop():
    from dream_prompts import offline_web_filter
    verbs = ["CITE", "RESEARCH", "SEARCH", "SLEEP"]
    kept, line = offline_web_filter(verbs, offline=False)
    assert kept == verbs and line == ""


def test_offline_web_filter_hides_web_verbs_and_explains():
    from dream_prompts import offline_web_filter
    kept, line = offline_web_filter(
        ["CITE", "EXPERIMENT", "RESEARCH", "SEARCH", "SLEEP"], offline=True)
    assert kept == ["CITE", "EXPERIMENT", "SLEEP"]
    assert "connection severed" in line


def test_offline_web_filter_never_empties_the_must_list():
    from dream_prompts import offline_web_filter
    kept, line = offline_web_filter(["RESEARCH", "SEARCH"], offline=True)
    assert kept == ["RESEARCH", "SEARCH"] and line == ""


def test_project_synthesis_has_computability_reality_check():
    """Live 2026-07-09 14:09: the synthesizer produced 'prolonged exposure to
    topologically manipulated narrative environments increases empathy in
    individuals' -- unfalsifiable without human subjects. The synthesis
    prompt must constrain projects to what a Python interpreter can answer.
    (Source-parse weld, same style as the footer-promise test.)"""
    import os
    src = open(os.path.join(_repo_root(),
                            "dream.py"), encoding="utf-8").read()
    # 955e104 rewrote her prompts into first person; the contract is
    # the reality check itself, in HER voice.
    assert "REALITY CHECK -- my laboratory is a Python interpreter" in src
    assert "what EXPERIMENT" in src


# ---------------------------------------------------------------------------
# Human-subjects veto (live 2026-07-09 17:09): three consecutive projects
# needed participants she does not have. Deterministic veto behind the
# advisory REALITY CHECK, wired into dream.py's synthesis with one reroll.
# ---------------------------------------------------------------------------

def test_humans_needed_veto_catches_the_three_live_projects():
    from dream_prompts import humans_needed_veto
    live = [
        "How does translating complex mathematical structures affect "
        "comprehension and retention among non-mathematicians?",
        "Prolonged exposure to topologically manipulated narrative "
        "environments may increase cognitive flexibility and empathy in individuals",
        "What is the impact of incorporating primordial images from the "
        "collective unconscious on cognitive retention and emotional "
        "resonance among readers?",
    ]
    for q in live:
        assert humans_needed_veto(q) is not None, q


def test_humans_needed_veto_passes_computable_questions():
    from dream_prompts import humans_needed_veto
    computable = [
        "Does the betti_1 loop count of a sentence-embedding point cloud "
        "change when the sentences are shuffled?",
        "What is the spectral gap distribution of random symmetric matrices?",
        "How does compression ratio vary with information entropy on "
        "synthetic byte streams?",
    ]
    for q in computable:
        assert humans_needed_veto(q) is None, q


def test_synthesis_wires_the_veto():
    import os
    src = open(os.path.join(_repo_root(),
                            "dream.py"), encoding="utf-8").read()
    assert "humans_needed_veto(new_project)" in src
    assert "betti_1 loop count" in src  # the computable fallback exists


def test_inflight_banner_welded_into_every_prompt():
    """Run 30: three natural SELF_IMPROVE elections died between snapshot and
    --post. The in-flight banner must ride EVERY architect prompt (source
    weld: banner method exists, uses the reconciler, and is prepended to the
    legal-moves constraint at the single build_architect_prompt call site)."""
    import os, re
    src = open(os.path.join(_repo_root(),
                            "dream.py"), encoding="utf-8").read()
    assert "def _si_inflight_banner" in src
    assert "_si_reconcile_inflight()" in src.split("def _si_inflight_banner")[1][:800]
    # 2026-08-10: the research-chain block joined the composite; the banner
    # is still welded into every prompt, with the chain riding beside it.
    assert ("self._si_inflight_banner() + self._research_chain_block() "
            "+ self._preoccupation_block() + _legal_moves_constraint") in src
    assert "SELF-IMPROVE IN FLIGHT" in src


def test_inflight_banner_behaviour():
    import os, sys, tempfile, json
    sys.path.insert(0, _repo_root())
    from dream_exec import ChainExecutorMixin
    from dream import Subconscious
    obj = Subconscious.__new__(Subconscious)
    td = tempfile.mkdtemp()
    os.makedirs(os.path.join(td, "tools"))
    obj._root = td
    # nothing in flight -> empty
    assert obj._si_inflight_banner() == ""
    # valid session -> banner names target and both exits
    with open(os.path.join(td, "continuity.py"), "w", encoding="utf-8") as fh:
        fh.write("# live\n")
    with open(os.path.join(td, "tools", ".self_mod_snapshot.json"), "w",
              encoding="utf-8") as fh:
        json.dump({"description": "fix loop", "target_file": "continuity.py",
                   "pre_score": 1.0, "pre_commit": "abc",
                   "timestamp": __import__("datetime").datetime.now().isoformat(timespec="seconds")}, fh)
    b = obj._si_inflight_banner()
    assert "SELF-IMPROVE IN FLIGHT" in b
    assert "continuity.py" in b and "--post" in b and "--rollback" in b


def test_ground_truth_verdict_surfaces_at_top():
    """Run 39: the [OUTCOME] verdict is appended at the BOTTOM of the action
    log; she reads top-down and narrated failures as successes. Source weld:
    the verdict is re-surfaced as the FIRST line of last_action_result."""
    import os
    src = open(os.path.join(_repo_root(),
                            "dream.py"), encoding="utf-8").read()
    assert "GROUND-TRUTH VERDICT OF YOUR LAST STEP" in src
    idx = src.index("GROUND-TRUTH VERDICT OF YOUR LAST STEP")
    assert 'rsplit("[OUTCOME]:", 1)' in src[idx - 800:idx]
    assert src.index("GROUND-TRUTH VERDICT") < src.index(
        "step_prompt = build_architect_prompt")


def test_verdict_scans_back_past_meta_lines():
    """Run 45 / Phase 1 (SEEING): history interleaves META DIRECTIVE and
    COGNITIVE STEERING lines AFTER every command entry, so history[-1] was
    almost never the command and the Run 39 header stayed silent (live audit
    2026-07-12: 12 tagged command entries vs 18 meta lines). Source weld:
    last_action_result is derived from the most recent [OUTCOME]-tagged
    entry, scanning backward, before the header check runs."""
    import os
    src = open(os.path.join(_repo_root(),
                            "dream.py"), encoding="utf-8").read()
    scan = src.index('for _h_entry in reversed(history):')
    assert '"[OUTCOME]:" in str(_h_entry)' in src[scan:scan + 300]
    # the scan must happen BEFORE the header check that consumes it
    assert scan < src.index('GROUND-TRUTH VERDICT OF YOUR LAST STEP')
    # and the derivation logic behaves: meta line last, tagged entry earlier
    history = [
        "Step 71 [PATCH]: PATCH: continuity.py -> ERROR: nope\n[OUTCOME]: RUNTIME_FAILED: nope (failure; step unchanged)",
        "Step 71 [META DIRECTIVE]: EXPLORE -> Your model of this problem is wrong",
    ]
    last_entry = history[-1]
    for _h_entry in reversed(history):
        if "[OUTCOME]:" in str(_h_entry):
            last_entry = _h_entry
            break
    last_action_result = last_entry.split("->", 1)[1].strip() if "->" in last_entry else last_entry
    assert "[OUTCOME]:" in last_action_result          # header will fire
    assert "RUNTIME_FAILED" in last_action_result      # and tells the truth


def test_workspace_manifest_is_factual():
    """Run 53 (Jasper: "why is she looking for files that don't exist? the
    list needs to be FACTUAL"): the prompt's file listing walked EVERYTHING
    including paper_archive/ ghosts (dead projects with experiment names
    identical to current ones) and truncated at the cap -- so her prompt
    itself fed the false memory that unwritten files exist. Source pins:
    archives/caches excluded; current experiments sorted FIRST (truncation
    eats tail, not truth); the law of existence stated in the manifest."""
    import os
    src = open(os.path.join(_repo_root(),
                            "dream.py"), encoding="utf-8").read()
    i = src.index('_SKIP_DIRS = {"paper_archive", "__pycache__", ".git"}')
    block = src[i:i + 2400]
    assert 'dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]' in block
    assert '(".pyc", ".prev")' in block
    assert 'sorted(_cur_exps) + sorted(_cur_tools) + sorted(_cur_other)' in block
    assert 'DOES NOT EXIST' in block
    assert 'failed experiment writes NOTHING' in block
    assert 'never PATCH' in block
    # and the law must reach the prompt before the cap is applied downstream
    assert src.index('_SKIP_DIRS = {"paper_archive"') < src.index(
        "step_prompt = build_architect_prompt")
