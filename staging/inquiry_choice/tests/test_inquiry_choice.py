"""Inquiry choice. Inherited ASTRA_* variables are cleared before each test."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "c29_freedom"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "staging" / "evidence_training"))
sys.path.insert(0, str(REPO / "staging" / "evidence_training" / "vendor" / "exact_src"))

import evidence_link  # noqa: E402
import inquiry_choice  # noqa: E402
import novelty_reward as nov  # noqa: E402
from integrate.apply_inquiry_choice import apply  # noqa: E402

BODY = (
    "from astra_tools.fractals import sierpinski, box_count_dimension\n"
    "print(box_count_dimension(sierpinski(n_points={n})))"
)


def _command(n: int, **kwargs: int) -> str:
    extra = "".join(f", {key}={value}" for key, value in kwargs.items())
    body = BODY.format(n=n).replace(")", extra + ")", 1)
    return f"EXPERIMENT: verify_n_{n} | {body}"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class InquiryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = {key: os.environ.get(key) for key in list(os.environ) if key.startswith("ASTRA_")}
        for key in self._saved:
            os.environ.pop(key, None)
        self.out = Path(tempfile.mkdtemp(prefix="inquiry-apply-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.out, ignore_errors=True))
        self.manifest = apply(self.out)
        self.patched_nov = _load("inquiry_novelty", self.out / "patched" / "novelty_reward.py")
        self.patched_loop = _load("inquiry_research_loop", self.out / "patched" / "research_loop.py")

    def tearDown(self) -> None:
        for key in list(os.environ):
            if key.startswith("ASTRA_"):
                os.environ.pop(key, None)
        for key, value in self._saved.items():
            if value is not None:
                os.environ[key] = value

    def test_family_signature_ignores_point_count_and_keeps_structure(self) -> None:
        same = [_command(n) for n in (2048, 4096, 8192)]
        exact = [nov.experiment_body_signature(cmd) for cmd in same]
        self.assertEqual(len(set(exact)), 3)
        families = [inquiry_choice.family_signature(cmd) for cmd in same]
        self.assertEqual(len(set(families)), 1)
        ordered = inquiry_choice.family_signature(_command(2048, order=4))
        self.assertNotEqual(ordered, families[0])
        wider = inquiry_choice.family_signature(_command(2048, k_max=8))
        self.assertNotEqual(wider, families[0])

    def test_family_nudge_is_honest_and_the_hard_block_stays_off(self) -> None:
        prior = "Step 1 [EXPERIMENT]: " + _command(2048) + " -> SUCCESS: box_dim=1.5812 drift_from_1.59=0.0088"
        later = _command(4096)
        self.assertIsNone(inquiry_choice.family_nudge(later, [prior]))
        self.assertIsNone(self.patched_nov.should_block_experiment(later, [prior]))
        os.environ["ASTRA_FAMILY_RETUNE"] = "1"
        text = inquiry_choice.family_nudge(later, [prior])
        self.assertIsNotNone(text)
        self.assertIn("verify_n_2048", text)
        self.assertIn("0.0088", text)
        self.assertNotIn("failed", text.lower())
        self.assertIsNone(self.patched_nov.should_block_experiment(later, [prior]))
        os.environ["ASTRA_FAMILY_RETUNE_BLOCK"] = "1"
        blocked = self.patched_nov.should_block_experiment(later, [prior])
        self.assertEqual(blocked, inquiry_choice.family_nudge(later, [prior]))
        self.assertNotIn("failed", blocked.lower())

    def test_switch_off_keeps_the_exact_block(self) -> None:
        cmd = (
            "EXPERIMENT: dim1 | from astra_tools.fractals import sierpinski, "
            "box_count_dimension\nprint(box_count_dimension(sierpinski(5000)))"
        )
        hist = ["Step 1 [EXPERIMENT]: " + cmd + " -> SUCCESS: EXPERIMENT_RAN box_dimension=1.58"]
        self.assertEqual(
            self.patched_nov.should_block_experiment(cmd, hist),
            nov.should_block_experiment(cmd, hist),
        )
        self.assertIn("ALREADY MEASURED", nov.should_block_experiment(cmd, hist))

    def test_saturation_offers_a_choice_and_does_not_settle(self) -> None:
        rows = [
            {"drift": 0.0088, "n_points": 2048.0, "ts": 1},
            {"drift": 0.0161, "n_points": 4096.0, "ts": 2},
            {"drift": 0.0014, "n_points": 8192.0, "ts": 3},
        ]
        claim = {"id": "C29", "text": "box dimension", "confidence": 0.9675, "evidence": []}
        self.assertFalse(inquiry_choice.consider(claim, rows[:2], cycle=2)["show"])
        self.assertFalse(inquiry_choice.consider(claim, rows, cycle=3)["show"])
        os.environ["ASTRA_INQUIRY_CHOICE"] = "1"
        self.assertFalse(inquiry_choice.consider(claim, rows[:2], cycle=2)["show"])
        wide = [dict(rows[0]), dict(rows[1]), {"drift": 0.20, "n_points": 8192.0, "ts": 3}]
        self.assertFalse(inquiry_choice.consider(claim, wide, cycle=3)["show"])
        reasoning = [{"kind": "reasoning", "result": "drift_from_1.59=0.01", "ts": 1}]
        self.assertFalse(inquiry_choice.saturated(inquiry_choice.experiment_measurements(
            {"evidence": reasoning})))
        shown = inquiry_choice.consider(claim, rows, cycle=3, open_claims=[
            {"id": "C6", "text": "The Betti-0 genus of a helix point cloud stays connected."},
        ])
        self.assertTrue(shown["show"])
        self.assertIn("VERIFY C29", shown["text"])
        self.assertIn("keep measuring", shown["text"])
        self.assertIn("0.9675", shown["text"])
        self.assertNotIn("resolve_claim", shown["text"])
        again = inquiry_choice.consider(claim, rows, cycle=4, state=shown["state"])
        self.assertFalse(again["show"])
        later = inquiry_choice.consider(claim, rows, cycle=23, state=shown["state"])
        self.assertTrue(later["show"])
        source = (ROOT / "inquiry_choice.py").read_text(encoding="utf-8")
        self.assertNotIn("paper.settle", source)
        self.assertNotIn("apply_verdict", source)
        self.assertNotIn("resolve_claim", source)

    def test_compound_judge_stays_off_and_then_reads_the_drift(self) -> None:
        claim = json.loads((FIXTURES / "c29_claim.json").read_text(encoding="utf-8"))
        text = claim["text"]
        self.assertIsNone(self.patched_loop.stated_relation(text))
        measurements = {"dim": 1.5812, "drift_from_1.59": 0.0088, "n_points": 2048}
        self.assertIsNone(self.patched_loop.judge(text, measurements))
        os.environ["ASTRA_JUDGE_COMPOUND"] = "1"
        self.assertEqual(self.patched_loop.judge(text, measurements), "supported")
        self.assertEqual(
            self.patched_loop.judge(text, {"drift_from_1.59": 0.08, "n_points": 2048}),
            "refuted",
        )
        single = "The measured width will be less than 0.05."
        self.assertEqual(self.patched_loop.stated_relation(single), ("lt", 0.05))
        self.assertEqual(self.patched_loop.judge(single, {"width": 0.01}), "supported")

    def test_bind_prompt_does_not_invent_a_claim(self) -> None:
        self.assertEqual(inquiry_choice.bind_prompt_line("EXPERIMENT: a | print(1)", ["C1", "C2"]), "")
        os.environ["ASTRA_BIND_PROMPT"] = "1"
        line = inquiry_choice.bind_prompt_line("EXPERIMENT: a | print(1)", ["C1", "C2"])
        self.assertIn("@C#", line)
        self.assertNotIn("bound to", line.lower())
        self.assertEqual(inquiry_choice.bind_prompt_line("EXPERIMENT: a@C2 | print(1)", ["C1", "C2"]), "")
        self.assertIsNone(inquiry_choice.pending_record(
            run_id="abc", claim_id="", name="curiosity", artifact_ref="paper/artifacts/runs/abc.json",
        ))
        os.environ["ASTRA_EVIDENCE_PENDING"] = "1"
        self.assertIsNone(inquiry_choice.pending_record(
            run_id="abc", claim_id="", name="curiosity", artifact_ref="paper/artifacts/runs/abc.json",
        ))
        row = inquiry_choice.pending_record(
            run_id="abc", claim_id="C29", name="verify_n_4096",
            artifact_ref="paper/artifacts/runs/abc.json",
        )
        self.assertEqual(row["type"], "pending_record")
        directory = self.out / "links"
        path = directory / "links.jsonl"
        self.assertTrue(inquiry_choice.append_pending(str(path), row))
        self.assertFalse(inquiry_choice.append_pending(str(path), row))
        corpus = directory / "corpus.jsonl"
        corpus.write_text("", encoding="utf-8")
        loaded = evidence_link.load_training_pairs(str(corpus), links_path=str(path))
        self.assertEqual(loaded["pairs"], [])

    def test_note_from_record_appends_once(self) -> None:
        path = self.out / "record-links.jsonl"
        provenance = {"run_id": "11111111-1111-4111-8111-111111111111", "measurements": {"dimension": 0}}
        first = evidence_link.note_from_record(
            provenance, "C1", "a claim", "dimension=0", None,
            artifact_ref="paper/artifacts/runs/11111111-1111-4111-8111-111111111111.json",
            links_path=str(path),
        )
        second = evidence_link.note_from_record(
            provenance, "C1", "a claim", "dimension=0", None,
            artifact_ref="paper/artifacts/runs/11111111-1111-4111-8111-111111111111.json",
            links_path=str(path),
        )
        self.assertEqual(first["status"], "linked")
        self.assertEqual(second["status"], "duplicate")
        self.assertEqual(sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip()), 1)

    def test_alternative_skips_parked_claims(self) -> None:
        stuck = json.loads((FIXTURES / "claim_stuck.json").read_text(encoding="utf-8"))
        claims = json.loads((FIXTURES / "open_claims.json").read_text(encoding="utf-8"))
        claim = json.loads((FIXTURES / "c29_claim.json").read_text(encoding="utf-8"))
        chosen = inquiry_choice.choose_alternative(
            claims, claim["text"], stuck, tool_words={"betti", "genus", "helix", "fractal"},
            current_id="C29",
        )
        self.assertIsNotNone(chosen)
        self.assertNotIn(chosen["id"], inquiry_choice.parked_ids(stuck))
        self.assertTrue(any(word in chosen["text"].lower() for word in ("betti", "menger", "helix")))

    def test_per_project_exhaustion_waits_for_her_choice(self) -> None:
        self.assertFalse(inquiry_choice.per_project_exhausted({"history": ["x"] * 20}, open_count=28))
        os.environ["ASTRA_INQUIRY_PER_PROJECT"] = "1"
        self.assertFalse(inquiry_choice.per_project_exhausted(
            {"inquiry_choice": {"answer": "keep"}}, open_count=0,
        ))
        self.assertTrue(inquiry_choice.per_project_exhausted(
            {"inquiry_choice": {"answer": "switch"}}, open_count=28,
        ))
        omega = (self.out / "patched" / "omega_bridge.py").read_text(encoding="utf-8")
        self.assertIn("ASTRA_INQUIRY_PER_PROJECT", omega)
        self.assertLess(omega.index("ASTRA_INQUIRY_PER_PROJECT"), omega.index("if p.open_count() != 0:"))

    def test_verify_settles_the_fixture_claim_without_this_module(self) -> None:
        import paper
        claim = json.loads((FIXTURES / "c29_claim.json").read_text(encoding="utf-8"))
        book = paper.Paper(str(self.out / "paper"))
        stored = {key: claim[key] for key in ("id", "text", "status", "confidence", "evidence")}
        book._data["claims"] = [stored]
        self.assertEqual(book.settle("C29"), "supported")
        self.assertEqual(book.get_claim("C29")["status"], "supported")

    def test_replay_offers_after_the_third_consistent_experiment(self) -> None:
        claim = json.loads((FIXTURES / "c29_claim.json").read_text(encoding="utf-8"))
        history = [
            json.loads(line) for line in (FIXTURES / "history_events.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        open_claims = json.loads((FIXTURES / "open_claims.json").read_text(encoding="utf-8"))
        stuck = json.loads((FIXTURES / "claim_stuck.json").read_text(encoding="utf-8"))
        rows = inquiry_choice.experiment_measurements(claim)
        qualified = [row for row in rows if isinstance(row.get("drift"), float) and row["drift"] < 0.05]
        self.assertGreaterEqual(len(qualified), 3)
        third = qualified[2]
        when = datetime.fromtimestamp(third["ts"], UTC).strftime("%Y-%m-%d %H:%M")
        self.assertEqual(when, "2026-10-26 18:34")
        self.assertEqual(
            [datetime.fromtimestamp(row["ts"], UTC).strftime("%Y-%m-%d %H:%M") for row in qualified[:3]],
            ["2026-10-24 19:58", "2026-10-24 20:41", "2026-10-26 18:34"],
        )
        os.environ["ASTRA_INQUIRY_CHOICE"] = "1"
        report = inquiry_choice.replay(claim, history, open_claims=open_claims, stuck=stuck)
        self.assertTrue(report["offers"])
        first = report["offers"][0]
        self.assertNotEqual(first["history_index"], 13)
        self.assertGreater(first["history_index"], 1206)
        self.assertEqual(first["history_index"], 2101)
        self.assertIn("VERIFY C29", first["text"])
        self.assertIn("0.9675", first["text"])
        self.assertIn("keep measuring", first["text"])
        self.assertNotIn("CONCEIVE_NEW", first["text"])
        gaps = [
            report["offers"][index]["cycle"] - report["offers"][index - 1]["cycle"]
            for index in range(1, len(report["offers"]))
        ]
        self.assertTrue(gaps)
        self.assertTrue(all(gap >= 20 for gap in gaps))
        later = [
            event for event in history
            if int(event.get("i") or 0) > first["history_index"]
            and event.get("name") in {"verify_n_4096", "verify_n_8192"}
        ]
        self.assertTrue(later)
        os.environ["ASTRA_FAMILY_RETUNE"] = "1"
        prior = "Step 2 [EXPERIMENT]: " + _command(2048) + " -> SUCCESS: box_dim=1.5812 drift_from_1.59=0.0088"
        for name, n in (("verify_n_4096", 4096), ("verify_n_8192", 8192)):
            note = inquiry_choice.family_nudge(_command(n), [prior])
            self.assertIsNotNone(note, name)
            self.assertNotIn("failed", note.lower())
        conceive = next(event for event in history if event.get("i") == 13)
        self.assertEqual(conceive.get("tags"), ["CONCEIVE_NEW"])
        self.assertTrue(all(offer["history_index"] != 13 for offer in report["offers"]))
        (self.out / "replay.json").write_text(json.dumps({
            "first_history_index": first["history_index"],
            "first_when": when,
            "offers": len(report["offers"]),
            "text": first["text"],
        }, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
