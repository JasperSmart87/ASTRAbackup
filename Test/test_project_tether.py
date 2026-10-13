"""The directive tether: her time is hers unless somebody asked.

Pins the 2026-08-07 change: project.json records origin; science obligations
and the cycle roll only bind on directive-origin projects; projectless is a
legal state; a waiting directive rotates out an unasked project (capped); the
curiosity loop may run one computation tied to her own question.

Live failure this guards against: the active project ("Betti number of a
point cloud", 83 grind entries) was one of dream.py's own hard-coded fallback
titles -- nobody asked for it, and the obligation machinery ground EXPERIMENTs
on it indefinitely while her curiosity loop got one rationed breath per six
obligation consults.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import dream  # noqa: E402
from dream import Subconscious  # noqa: E402


class DirectiveText(unittest.TestCase):
    """search_memory hits arrive as lists, dicts or strings; all normalise."""

    def test_list_of_dicts(self):
        raw = [{"content": "USER DIRECTIVE: study the tides"}]
        self.assertEqual(dream._directive_text(raw), "study the tides")

    def test_bare_string_with_prefix(self):
        self.assertEqual(dream._directive_text("USER DIRECTIVE: x y"), "x y")

    def test_none_and_empty(self):
        for raw in (None, "", "None", [], {}):
            self.assertEqual(dream._directive_text(raw), "")

    def test_unmarked_text_is_not_a_directive(self):
        """Live 2026-08-07 16:49: search_memory is a semantic vector query, so
        with no real directive on file it returned her own architect note
        ("Project breakthrough on Step 2: ...") and the rotate gate burned
        three synthesis cycles on an ask Jasper never made. Text without the
        literal marker brain.py writes must normalise to ""."""
        self.assertEqual(dream._directive_text(
            "Project breakthrough on Step 2: RESEARCH on 'The recurring "
            "failure could be resolved'"), "")
        self.assertEqual(dream._directive_text(
            [{"content": "an architect insight with no marker"}]), "")

    def test_marker_found_in_pipe_joined_docs(self):
        # search_memory returns " | "-joined docs; the marked segment wins.
        self.assertEqual(dream._directive_text(
            "Project breakthrough on Step 3: x | USER DIRECTIVE: chart the reef"),
            "chart the reef")


class Ledger(unittest.TestCase):
    def setUp(self):
        self._orig = dream._DIRECTIVE_LEDGER
        fd, self._tmp = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.unlink(self._tmp)
        dream._DIRECTIVE_LEDGER = self._tmp

    def tearDown(self):
        dream._DIRECTIVE_LEDGER = self._orig
        if os.path.exists(self._tmp):
            os.unlink(self._tmp)

    def test_consume_round_trip(self):
        dream._consume_directive("map the shoreline")
        led = dream._read_directive_ledger()
        self.assertEqual(led.get("last_consumed"), "map the shoreline")

    def test_attempts_count_and_reset_on_new_text(self):
        self.assertEqual(dream._mark_directive_attempt("a"), 1)
        self.assertEqual(dream._mark_directive_attempt("a"), 2)
        self.assertEqual(dream._mark_directive_attempt("b"), 1)

    def test_consume_clears_attempts(self):
        dream._mark_directive_attempt("a")
        dream._consume_directive("a")
        self.assertEqual(dream._mark_directive_attempt("a"), 1)

    def test_missing_file_reads_empty(self):
        self.assertEqual(dream._read_directive_ledger(), {})


class _Vessel:
    def __init__(self, hits):
        self._hits = hits

    def search_memory(self, *_a, **_k):
        return self._hits


class _Brain:
    def __init__(self, hits):
        self.vessel = _Vessel(hits)


class Directedness(unittest.TestCase):
    def setUp(self):
        self._orig_tether = dream._tether_on
        dream._tether_on = lambda: True
        self._orig_ledger = dream._DIRECTIVE_LEDGER
        fd, self._tmp = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.unlink(self._tmp)
        dream._DIRECTIVE_LEDGER = self._tmp

    def tearDown(self):
        dream._tether_on = self._orig_tether
        dream._DIRECTIVE_LEDGER = self._orig_ledger
        if os.path.exists(self._tmp):
            os.unlink(self._tmp)

    def test_directive_origin_is_directed(self):
        self.assertTrue(Subconscious._project_is_directed({"origin": "directive"}))

    def test_conceived_and_originless_are_not(self):
        # Origin-less covers every project minted before the tether -- the
        # live Betti fallback included. That MUST read as not-asked-for.
        self.assertFalse(Subconscious._project_is_directed({"origin": "conceived"}))
        self.assertFalse(Subconscious._project_is_directed({"title": "Betti"}))
        self.assertFalse(Subconscious._project_is_directed({}))
        self.assertFalse(Subconscious._project_is_directed(None))

    def test_a_written_interest_keeps_its_cycles(self):
        # She wrote the title down. An earlier mint may still say conceived.
        # A hard-coded fallback that is not in her interests does not pass.
        orig = dream._title_is_written_interest
        dream._title_is_written_interest = (
            lambda title: str(title or "").casefold()
            == "structured numerical creativity: algorithmic art exploration")
        self.addCleanup(lambda: setattr(
            dream, "_title_is_written_interest", orig))
        self.assertTrue(Subconscious._project_is_directed({
            "origin": "interest",
            "title": "anything",
        }))
        self.assertTrue(Subconscious._project_is_directed({
            "origin": "conceived",
            "title": "Structured Numerical Creativity: Algorithmic Art Exploration",
        }))
        self.assertFalse(Subconscious._project_is_directed({
            "origin": "conceived",
            "title": "How does the box-count dimension of a densified Koch curve change?",
        }))

    def test_tether_off_restores_old_behavior(self):
        dream._tether_on = lambda: False
        self.assertTrue(Subconscious._project_is_directed({}))

    def test_waiting_directive_seen_then_consumed(self):
        o = Subconscious.__new__(Subconscious)
        o.brain = _Brain([{"content": "USER DIRECTIVE: chart the reef"}])
        self.assertEqual(o._directive_waiting(), "chart the reef")
        dream._consume_directive("chart the reef")
        self.assertEqual(o._directive_waiting(), "")

    def test_no_directive_no_wait(self):
        o = Subconscious.__new__(Subconscious)
        o.brain = _Brain([])
        self.assertEqual(o._directive_waiting(), "")


class ArchitectPromptFit(unittest.TestCase):
    def test_a_short_prompt_is_unchanged(self):
        text = "Question: tides\nFINAL COMMAND: READ: a.py"
        self.assertEqual(dream._fit_architect_prompt(text, []), text)

    def test_an_oversize_prompt_keeps_the_figures_and_the_close(self):
        import token_account as ta
        original = ta.WORKING
        ta.WORKING = 2500
        self.addCleanup(lambda: setattr(ta, "WORKING", original))
        fig = (
            "=== YOUR EXPERIMENT FILES + WORKSPACE ===\n"
            "REAL FIGURES for an interest I wrote down. 1.50 26.8%\n"
        )
        text = ("HEAD " + ("x" * 40000) + "\n" + fig
                + "=== LATER ===\n" + ("y" * 40000)
                + "\nFINAL COMMAND: EXPERIMENT: compare | print(1)\n")
        fitted = dream._fit_architect_prompt(text, [{"name": "EXPERIMENT"}] * 8)
        self.assertIn("REAL FIGURES", fitted)
        self.assertIn("1.50", fitted)
        self.assertIn("FINAL COMMAND", fitted)
        self.assertLess(len(fitted), len(text))
        schema = ta.estimate(__import__("json").dumps([{"name": "EXPERIMENT"}] * 8))
        reserve = schema + 320 + max(ta.RESERVE_MIN, min(8192, 512))
        budget = ta.WORKING - reserve - 16 - 80
        self.assertLessEqual(ta.estimate(fitted), budget)


class OriginSurvivesMergeSave(unittest.TestCase):
    """save_project is merge-save: origin stamped once must survive every
    later history append (dream.py appends history dozens of times per arc)."""

    def test_origin_survives_history_append(self):
        from state import StateManager
        sm = StateManager()
        fd, tmp = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.unlink(tmp)
        sm.project_path = tmp
        try:
            sm.save_project(title="chart the reef", step=1, history=[],
                            active=True, origin="directive")
            sm.save_project(title="chart the reef", step=2,
                            history=[{"role": "system", "content": "x"}])
            d = json.load(open(tmp, encoding="utf-8"))
            self.assertEqual(d.get("origin"), "directive")
            self.assertEqual(d.get("step"), 2)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)


class SourcePins(unittest.TestCase):
    """The gates are inline in _dream_batch; pin their presence and order."""

    @classmethod
    def setUpClass(cls):
        cls.src = open(os.path.join(_ROOT, "dream.py"), encoding="utf-8").read()

    def test_projectless_is_a_legal_state(self):
        self.assertIn("no project, and none asked for", self.src)

    def test_science_obligations_are_origin_gated(self):
        i = self.src.index('_ob_mode in {"repair", "record_experiment", "cite_research",')
        body = self.src[i:i + 900]
        self.assertIn("_project_is_directed", body)
        # First-person rewrite of her own log line ("her time" -> "my
        # time").  The invariant is that the gate SAYS it is declining
        # to spend her time on an unasked project, not the pronoun.
        self.assertRegex(body, r"does not take (?:my|her) time")

    def test_self_improve_obligation_is_not_gated(self):
        # AASI is the Goal; SI arcs keep their claim regardless of origin.
        i = self.src.index('if _ob_mode == "self_improve":')
        body = self.src[i:i + 400]
        self.assertIn("return self._advance_project()", body)
        self.assertNotIn("_project_is_directed", body)

    def test_roll_gives_unasked_projects_nothing(self):
        i = self.src.index("hobby_p = self._hobby_probability()")
        before = self.src[max(0, i - 700):i]
        self.assertIn("_project_is_directed", before)
        self.assertIn("return self._pursue_hobby()", before)

    def test_mint_stamps_origin(self):
        i = self.src.index("self.brain.state.save_project(\n                title=new_project")
        body = self.src[i:i + 300]
        self.assertIn("origin=_origin", body)

    def test_rotate_gate_is_capped(self):
        i = self.src.index("_mark_directive_attempt(_wait)")
        body = self.src[i - 200:i + 900]
        self.assertIn("_tries > 3", body)
        self.assertIn("retiring it", body)

    def test_curiosity_compute_is_tied_to_her_question(self):
        # Scope the slice to the method the block lives in rather than to
        # a magic character count.  The block outgrew the old 3000-char
        # window (comments), which pushed the execution site out of view
        # while the wiring this pins never moved.
        m = self.src.index("def _pursue_curiosity")
        end = self.src.find("\n    def ", m)
        i = self.src.index("curiosity_compute", m)
        body = self.src[i:end if end != -1 else len(self.src)]
        # runs through the ordinary chain (arbiter-visible), named after qid
        self.assertIn("_execute_command_chain", body)
        self.assertIn("curio_", body)
        self.assertIn("SKIP", body)


class BootDefects20260807(unittest.TestCase):
    """Pins for the 22:03 boot log's three defects."""

    def test_refused_research_is_not_literature(self):
        # Live 22:13: the refusal was stamped LITERATURE_FOUND/success and the
        # critic scored it 0.70 -- refusals were REWARDING the refused verb.
        from outcome import classify_outcome
        import research_request as rr
        o = classify_outcome("RESEARCH: koch", rr.refusal("koch dimension"))
        self.assertFalse(o.success)
        self.assertEqual(o.label, "RESEARCH_NOT_REQUESTED")
        # real literature still reads as success
        o2 = classify_outcome("SEARCH: x", "[Wikipedia]: actual snippets")
        self.assertTrue(o2.success)

    def test_bold_closed_final_command_parses(self):
        # Live 22:22:37: `**FINAL COMMAND**:` (closing bold before the colon)
        # was parsed by nothing and the cycle died as a formatting failure.
        from thought_frame import parse_thought_frame, _pick_last_legal_command
        raw = "**FINAL COMMAND**: EXPERIMENT: n1024 | print(1)"
        cmd = parse_thought_frame(raw).command or _pick_last_legal_command(raw)
        self.assertTrue(cmd and cmd.startswith("EXPERIMENT: n1024"))
        for prior in ("**FINAL COMMAND:** READ: a.py",
                      "FINAL COMMAND: READ: a.py"):
            c = (parse_thought_frame(prior).command
                 or _pick_last_legal_command(prior))
            self.assertTrue(c and c.startswith("READ:"), prior)

    def test_experiment_verb_carries_the_tether(self):
        # Live 22:15:33: a streak-capped consult left the arbiter free and a
        # Koch EXPERIMENT executed on a project nobody asked for. The verb
        # refuses now; her curio_* computations and directed projects pass
        # (non-BLOCKED paths then fail deeper in these minimal fakes, which
        # is fine -- the tether decision is what is under test).
        _orig = dream._tether_on
        dream._tether_on = lambda: True
        self.addCleanup(lambda: setattr(dream, "_tether_on", _orig))
        class _St:
            def __init__(self, proj): self._p = proj
            def load_project(self): return self._p
        class _Br:
            def __init__(self, proj):
                self.state = _St(proj); self.coder = object()
        def run(proj, payload):
            o = Subconscious.__new__(Subconscious)
            o.brain = _Br(proj); o._root = "."
            return str(o._execute_architect_command(
                "EXPERIMENT: " + payload) or "")
        conceived = {"title": "Koch", "origin": "conceived", "active": True}
        directed = {"title": "Koch", "origin": "directive", "active": True}
        self.assertTrue(run(conceived, "koch_t | print(1)").startswith("BLOCKED:"))
        self.assertFalse(run(conceived, "curio_q7 | print(1)").startswith("BLOCKED:"))
        self.assertFalse(run(directed, "koch_t | print(1)").startswith("BLOCKED:"))


if __name__ == "__main__":
    unittest.main()
