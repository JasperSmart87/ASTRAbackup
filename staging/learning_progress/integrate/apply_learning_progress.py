"""Patch copies of the live modules. Does not touch a live tree.

Preimages for timeline, self_probe, and hippocampus are the files in
``lpaware_pack``. research_loop, omega_bridge, and novelty_reward are not in
that pack; their preimages are recorded and flagged.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
LIVE = ROOT / "vendor" / "live"
EVIDENCE = REPO / "staging" / "evidence_training"

PACK_HASHES = {
    "timeline.py": "1c808fdeba40522a5a0677a984d396a13a36a2ed3c227581164f74e288b5c4d6",
    "self_probe.py": "434e8db7fb0bd59f8bc31713acbfa6c145055b7f57384521a45312c35a08ffa6",
    "hippocampus.py": "25f1e6899c98169614b44f2b783adaa1e64aa64a695d85ba660ff4461cf52c3a",
}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _once(text: str, old: str, new: str, label: str) -> str:
    if old not in text:
        raise SystemExit(f"patch anchor missing: {label}")
    return text.replace(old, new, 1)


def _patch_timeline(text: str) -> str:
    text = _once(
        text,
        '_OPT_KINDS = {"lesson": SW_LESSONS,   # kinds that exist only while their switch is on\n'
        '              "task_verdict": SW_TASKS}\n',
        '_OPT_KINDS = {"lesson": SW_LESSONS,   # kinds that exist only while their switch is on\n'
        '              "task_verdict": SW_TASKS,\n'
        '              "learning_progress": "ASTRA_LEARNING_PROGRESS",\n'
        '              "inquiry_outcome": "ASTRA_INQUIRY_META"}\n',
        "timeline kinds",
    )
    text = _once(
        text,
        '    excl = ("project_start",) + _OWN_SECTIONS\n',
        '    excl = ("project_start", "learning_progress", "inquiry_outcome") + _OWN_SECTIONS\n',
        "timeline exclude",
    )
    text = _once(
        text,
        "    if not body and not extra:\n        return \"\"\n",
        "    if os.environ.get(\"ASTRA_LEARNING_PROGRESS_RECALL\", \"0\").strip() == \"1\":\n"
        "        try:\n"
        "            import learning_progress as _lp\n"
        "            _claims = None\n"
        "            if paper is not None and hasattr(paper, \"_data\"):\n"
        "                _claims = paper._data.get(\"claims\")\n"
        "            _lb = _lp.recall_block(project, _claims)\n"
        "            if _lb:\n"
        "                extra.append(_lb)\n"
        "        except Exception as _lpe:  # noqa: BLE001\n"
        "            log.debug(f\"[TIMELINE] learning progress skipped: {_lpe}\")\n"
        "    if not body and not extra:\n        return \"\"\n",
        "timeline recall",
    )
    text = _once(
        text,
        "    return _fit(f\"LAST TIME I RAN '{_clip(str(name).split('@')[0], 60)}' (my own timeline, newest first):\", lines, cap)\n",
        "    if (os.environ.get(\"ASTRA_LEARNING_PROGRESS\", \"0\").strip() == \"1\"\n"
        "            and os.environ.get(\"ASTRA_LEARNING_PROGRESS_RECALL\", \"0\").strip() == \"1\"\n"
        "            and os.environ.get(\"ASTRA_EXPERIMENT_RECALL\", \"0\").strip() == \"1\"):\n"
        "        try:\n"
        "            import learning_progress as _lp\n"
        "            _vals = []\n"
        "            for _m in hist:\n"
        "                _vals.extend(_lp.measurements_from_text(\" \".join(_m.get(\"numbers\") or [])).values())\n"
        "            if _vals:\n"
        "                lines.append(_lp.fact_line(str((hist[-1] or {}).get(\"claim_id\") or name), \"dim\", _vals))\n"
        "        except Exception as _lpe:  # noqa: BLE001\n"
        "            log.debug(f\"[TIMELINE] experiment progress skipped: {_lpe}\")\n"
        "    return _fit(f\"LAST TIME I RAN '{_clip(str(name).split('@')[0], 60)}' (my own timeline, newest first):\", lines, cap)\n",
        "timeline experiment",
    )
    return _once(
        text,
        "    if not lines:\n        return \"\"\n"
        "    return _fit(\"SINCE I LAST SLEPT (from my own timeline and records; read once on waking):\", lines, cap)\n",
        "    if os.environ.get(\"ASTRA_LEARNING_PROGRESS_RECALL\", \"0\").strip() == \"1\":\n"
        "        lines.append(\"Learning-progress moments, when I have written them, are under tl-lp: and are not a verdict.\")\n"
        "    if not lines:\n        return \"\"\n"
        "    return _fit(\"SINCE I LAST SLEPT (from my own timeline and records; read once on waking):\", lines, cap)\n",
        "timeline wake",
    )


def _patch_probe(text: str) -> str:
    text = _once(
        text,
        "QIDS = tuple(q for q, _ in QUESTIONS) + (\"own\",)\n",
        "QIDS = tuple(q for q, _ in QUESTIONS) + (\"own\",)\n"
        "\n\n"
        "def offered_questions():\n"
        "    \"\"\"Jasper's questions, plus the teach question only when he has turned that switch on.\"\"\"\n"
        "    rows = list(QUESTIONS)\n"
        "    if (os.environ.get(\"ASTRA_LEARNING_PROGRESS\", \"0\").strip() == \"1\"\n"
        "            and os.environ.get(\"ASTRA_LEARNING_PROGRESS_PROBE\", \"0\").strip() == \"1\"\n"
        "            and os.environ.get(\"ASTRA_SELF_PROBE\", \"0\").strip() == \"1\"):\n"
        "        rows.append((\"teach\", \"Does this still teach me? What would I have to see to know?\"))\n"
        "    return tuple(rows)\n",
        "probe function",
    )
    return _once(
        text,
        '"questions": [{"id": q, "question": t} for q, t in QUESTIONS],\n',
        '"questions": [{"id": q, "question": t} for q, t in offered_questions()],\n',
        "probe list",
    )


def _patch_hippocampus(text: str) -> str:
    return _once(
        text,
        "    return daily + _replay_watch(vessel, events)\n",
        "    line = daily + _replay_watch(vessel, events)\n"
        "    if (os.environ.get(\"ASTRA_INQUIRY_META\", \"0\").strip() == \"1\"\n"
        "            and os.environ.get(\"ASTRA_LEARNING_PROGRESS\", \"0\").strip() == \"1\"):\n"
        "        try:\n"
        "            import learning_progress as _lp\n"
        "            extra = _lp.sleep_line()\n"
        "            if extra:\n"
        "                line = line + \" \" + extra\n"
        "        except Exception:\n"
        "            pass\n"
        "    return line\n",
        "hippocampus",
    )


def _patch_research(text: str) -> str:
    return _once(
        text,
        "def judge(claim_text: str, measurements: Dict[str, Any]) -> Optional[str]:\n"
        "    \"\"\"'supported' / 'refuted' when every relevant measured value agrees /\n"
        "    disagrees with the value my claim states; None when it cannot say.\"\"\"\n"
        "    rel = stated_relation(claim_text)\n",
        "def judge(claim_text: str, measurements: Dict[str, Any], criterion: Optional[dict] = None) -> Optional[str]:\n"
        "    \"\"\"'supported' / 'refuted' when every relevant measured value agrees /\n"
        "    disagrees with the value my claim states; None when it cannot say.\"\"\"\n"
        "    if os.environ.get(\"ASTRA_CLAIM_CRITERION\", \"0\").strip() == \"1\":\n"
        "        import learning_progress as _lp\n"
        "        _got = _lp.judge_criterion(claim_text, measurements if isinstance(measurements, dict) else {}, criterion)\n"
        "        if _got is not None:\n"
        "            return _got\n"
        "    rel = stated_relation(claim_text)\n",
        "judge",
    )


def _patch_omega(text: str) -> str:
    return _once(
        text,
        "            p = Paper(os.path.join(self.sub.brain.artificer.workspace, \"paper\"))\n"
        "            if p.open_count() != 0:\n"
        "                return False\n",
        "            p = Paper(os.path.join(self.sub.brain.artificer.workspace, \"paper\"))\n"
        "            if os.environ.get(\"ASTRA_INQUIRY_SCOPE\", \"0\").strip() == \"1\":\n"
        "                import learning_progress as _lp\n"
        "                if _lp.scoped_open_count(p._data.get(\"claims\") or [], project) != 0:\n"
        "                    return False\n"
        "            elif p.open_count() != 0:\n"
        "                return False\n",
        "omega",
    )


def _patch_novelty(text: str) -> str:
    text = _once(text, "import hashlib\nimport re\n", "import hashlib\nimport os\nimport re\n", "novelty import")
    text = _once(
        text,
        "    prior_names: Optional[dict] = None,\n) -> Optional[str]:\n",
        "    prior_names: Optional[dict] = None,\n"
        "    measured: Optional[dict] = None,\n) -> Optional[str]:\n",
        "novelty signature",
    )
    return _once(
        text,
        "    if not raw.upper().lstrip().startswith(\"EXPERIMENT\"):\n"
        "        return None\n"
        "    sig = experiment_body_signature(raw)\n",
        "    if not raw.upper().lstrip().startswith(\"EXPERIMENT\"):\n"
        "        return None\n"
        "    if os.environ.get(\"ASTRA_NOVELTY_INFORMATION_GAIN\", \"0\").strip() == \"1\" and isinstance(measured, dict):\n"
        "        import learning_progress as _lp\n"
        "        _prior = list(measured.get(\"prior\") or [])\n"
        "        _value = measured.get(\"value\")\n"
        "        if _value is not None and not _lp.outcome_novel(_prior, float(_value)):\n"
        "            _fact = _lp.information_gain_fact(_prior, float(_value))\n"
        "            if os.environ.get(\"ASTRA_NOVELTY_IG_BLOCK\", \"0\").strip() == \"1\":\n"
        "                return _fact\n"
        "            return None\n"
        "    sig = experiment_body_signature(raw)\n",
        "novelty gain",
    )


def _evidence_omega() -> bytes:
    spec = importlib.util.spec_from_file_location(
        "apply_evidence_for_lp", EVIDENCE / "integrate" / "apply_staged_evidence.py",
    )
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(module)
    out = Path(tempfile.mkdtemp(prefix="lp-evidence-"))
    try:
        module.apply_staged(out)
        return (out / "patched" / "omega_bridge.py").read_bytes()
    finally:
        shutil.rmtree(out, ignore_errors=True)


def apply(out: Path) -> dict[str, object]:
    out.mkdir(parents=True, exist_ok=True)
    sources = {
        "timeline.py": (LIVE / "timeline.py").read_bytes(),
        "self_probe.py": (LIVE / "self_probe.py").read_bytes(),
        "hippocampus.py": (LIVE / "hippocampus.py").read_bytes(),
        "research_loop.py": (EVIDENCE / "vendor" / "exact_src" / "research_loop.py").read_bytes(),
        "omega_bridge.py": _evidence_omega(),
        "novelty_reward.py": (REPO / "novelty_reward.py").read_bytes(),
    }
    patchers = {
        "timeline.py": _patch_timeline,
        "self_probe.py": _patch_probe,
        "hippocampus.py": _patch_hippocampus,
        "research_loop.py": _patch_research,
        "omega_bridge.py": _patch_omega,
        "novelty_reward.py": _patch_novelty,
    }
    notes = {
        "timeline.py": "Preimage is lpaware_pack mod/timeline.py.",
        "self_probe.py": "Preimage is lpaware_pack mod/self_probe.py.",
        "hippocampus.py": "Preimage is lpaware_pack mod/hippocampus.py.",
        "research_loop.py": "Not in lpaware_pack. Preimage is the evidence-path vendor copy.",
        "omega_bridge.py": "Not in lpaware_pack. Preimage is the evidence-path patched file.",
        "novelty_reward.py": "Not in lpaware_pack. Preimage is this checkout's novelty_reward.py, the same drift as the inquiry package.",
    }
    files = {}
    pre = out / "preimage"
    patched = out / "patched"
    for name, data in sources.items():
        digest = _sha(data)
        expected = PACK_HASHES.get(name)
        if expected and digest != expected:
            raise SystemExit(f"pack hash mismatch for {name}: {digest} != {expected}")
        (pre / name).parent.mkdir(parents=True, exist_ok=True)
        (pre / name).write_bytes(data)
        text = patchers[name](data.decode("utf-8"))
        ast.parse(text)
        blob = text.encode("utf-8")
        (patched / name).parent.mkdir(parents=True, exist_ok=True)
        (patched / name).write_bytes(blob)
        files[name] = {
            "preimage_sha256": digest,
            "target_sha256": _sha(blob),
            "in_lpaware_pack": name in PACK_HASHES,
            "pack_sha256": expected,
            "note": notes[name],
        }
    manifest = {"package": "learning-progress", "applied": False, "switches_default": "off", "files": files}
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        raise SystemExit("usage: apply_learning_progress.py OUT_DIR")
    apply(Path(argv[0]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
