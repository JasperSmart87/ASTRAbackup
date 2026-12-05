"""Build the inquiry-choice copies. Does not touch a live tree.

Preimages are the files named in the spec. ``dream_exec.py`` and
``omega_bridge.py`` are the evidence-path bytes (the applier output of
``staging/evidence_training``). ``novelty_reward.py`` in this checkout is not
the spec hash; the drift is recorded and this file is the base that is patched.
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
EVIDENCE = REPO / "staging" / "evidence_training"

SPEC_HASHES = {
    "dream_exec.py": "8afe42418e03b5cc73b00a31a1797c6eca9abdcb77f3fa398ac5a34134dd4bc0",
    "omega_bridge.py": "abce12b8f762dded77e1ada0f43c3eda70d1779bcc6c383c13140df3bfe8e8c1",
    "research_loop.py": "16ff800b0766387be7c11049dfc66083c6a8ef721c77938d9c5e2a86de85a874",
    "continuity.py": "1f2a6957222bdddf3734ea8ffccf90f018c2cd0841d81c7441bdec578880d00b",
    "paper.py": "482e83f3f776aa978f10c37c5bb37c543e909c8428ef2fcb1255d4da8a620ed7",
    "evidence_link.py": "a38681e3a262610abf9c2d020a600e6f23101f5327e6a6fbd85b8cad62a3b06d",
    "novelty_reward.py": "dd73fa324f32605911af78914a90f7297ddf4d4c4619e932bae71435494814f9",
}

SOURCES = {
    "research_loop.py": EVIDENCE / "vendor" / "exact_src" / "research_loop.py",
    "continuity.py": REPO / "staging" / "command_recovery" / "vendor" / "exact_src" / "continuity.py",
    "novelty_reward.py": REPO / "novelty_reward.py",
}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _evidence_live() -> dict[str, bytes]:
    spec = importlib.util.spec_from_file_location(
        "apply_evidence_for_inquiry", EVIDENCE / "integrate" / "apply_staged_evidence.py",
    )
    if spec is None or spec.loader is None:
        raise SystemExit("evidence applier is missing")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    out = Path(tempfile.mkdtemp(prefix="inquiry-evidence-"))
    try:
        module.apply_staged(out)
        found = {}
        for name in ("dream_exec.py", "omega_bridge.py"):
            found[name] = (out / "patched" / name).read_bytes()
        return found
    finally:
        shutil.rmtree(out, ignore_errors=True)


def _replace_once(text: str, old: str, new: str, label: str) -> str:
    if old not in text:
        raise SystemExit(f"patch anchor missing: {label}")
    return text.replace(old, new, 1)


def _patch_novelty(text: str) -> str:
    text = _replace_once(text, "import hashlib\nimport re\n", "import hashlib\nimport os\nimport re\n", "novelty import")
    return _replace_once(
        text,
        "    if not raw.upper().lstrip().startswith(\"EXPERIMENT\"):\n"
        "        return None\n"
        "    sig = experiment_body_signature(raw)\n",
        "    if not raw.upper().lstrip().startswith(\"EXPERIMENT\"):\n"
        "        return None\n"
        "    if os.environ.get(\"ASTRA_FAMILY_RETUNE_BLOCK\", \"0\").strip() == \"1\":\n"
        "        import inquiry_choice as _ic\n"
        "        _note = _ic.family_nudge(raw, history, prior_names)\n"
        "        if _note:\n"
        "            return _note\n"
        "    sig = experiment_body_signature(raw)\n",
        "novelty block",
    )


def _patch_research(text: str) -> str:
    return _replace_once(
        text,
        "def judge(claim_text: str, measurements: Dict[str, Any]) -> Optional[str]:\n"
        "    \"\"\"'supported' / 'refuted' when every relevant measured value agrees /\n"
        "    disagrees with the value my claim states; None when it cannot say.\"\"\"\n"
        "    rel = stated_relation(claim_text)\n",
        "def judge(claim_text: str, measurements: Dict[str, Any]) -> Optional[str]:\n"
        "    \"\"\"'supported' / 'refuted' when every relevant measured value agrees /\n"
        "    disagrees with the value my claim states; None when it cannot say.\"\"\"\n"
        "    if os.environ.get(\"ASTRA_JUDGE_COMPOUND\", \"0\").strip() == \"1\":\n"
        "        import inquiry_choice as _ic\n"
        "        _compound = _ic.compound_judge(claim_text, measurements)\n"
        "        if _compound is not None:\n"
        "            return _compound\n"
        "    rel = stated_relation(claim_text)\n",
        "judge",
    )


def _patch_continuity(text: str) -> str:
    return _replace_once(
        text,
        "def format_obligation_for_prompt(obligation: Optional[Dict[str, Any]]) -> str:\n",
        "def format_obligation_for_prompt(obligation: Optional[Dict[str, Any]]) -> str:\n"
        "    text = _format_obligation_for_prompt(obligation)\n"
        "    if os.environ.get(\"ASTRA_INQUIRY_CHOICE\", \"0\").strip() != \"1\":\n"
        "        return text\n"
        "    try:\n"
        "        import inquiry_choice as _ic\n"
        "    except Exception:\n"
        "        return text\n"
        "    extra = _ic.choice_for_obligation(obligation)\n"
        "    if not extra:\n"
        "        return text\n"
        "    return text.rstrip() + \"\\n\\n\" + extra\n"
        "\n\n"
        "def _format_obligation_for_prompt(obligation: Optional[Dict[str, Any]]) -> str:\n",
        "continuity",
    )


def _patch_omega(text: str) -> str:
    return _replace_once(
        text,
        "            p = Paper(os.path.join(self.sub.brain.artificer.workspace, \"paper\"))\n"
        "            if p.open_count() != 0:\n"
        "                return False\n",
        "            p = Paper(os.path.join(self.sub.brain.artificer.workspace, \"paper\"))\n"
        "            if os.environ.get(\"ASTRA_INQUIRY_PER_PROJECT\", \"0\").strip() == \"1\":\n"
        "                import inquiry_choice as _ic\n"
        "                return _ic.per_project_exhausted(project, open_count=p.open_count())\n"
        "            if p.open_count() != 0:\n"
        "                return False\n",
        "omega",
    )


def _patch_dream(text: str) -> str:
    old = (
        "                return ExecutionReport(f\"SUCCESS: EXPERIMENT '{name}' ran (saved as {fname}). \"\n"
        "                        + proof_note +\n"
        "                        f\"RESULT_REF: {artifact_ref}. Use RECORD: C# | <experiment summary> \"\n"
        "                        f\"| experiment | {artifact_ref} to attach named measurements to its bound claim. \"\n"
        "                        f\"With several claims, run EXPERIMENT: name@C# | <code>. \"\n"
        "                        f\"READ {fname} for the full script.\\n{_preflight_note}{run_res}\", execution_receipt, command)\n"
    )
    new = (
        "                _success = (f\"SUCCESS: EXPERIMENT '{name}' ran (saved as {fname}). \"\n"
        "                        + proof_note +\n"
        "                        f\"RESULT_REF: {artifact_ref}. Use RECORD: C# | <experiment summary> \"\n"
        "                        f\"| experiment | {artifact_ref} to attach named measurements to its bound claim. \"\n"
        "                        f\"With several claims, run EXPERIMENT: name@C# | <code>. \"\n"
        "                        f\"READ {fname} for the full script.\\n{_preflight_note}{run_res}\")\n"
        "                if os.environ.get(\"ASTRA_BIND_PROMPT\", \"0\").strip() == \"1\" and claim_id is None:\n"
        "                    try:\n"
        "                        import inquiry_choice as _ic_bind\n"
        "                        _open_ids = [c.get(\"id\") for c in (self._open_paper().open_questions() or [])]\n"
        "                        _bind_line = _ic_bind.bind_prompt_line(str(command), _open_ids)\n"
        "                        if _bind_line:\n"
        "                            _success += \"\\n\" + _bind_line\n"
        "                    except Exception as _ibe:\n"
        "                        log.warning(f\"[BIND_PROMPT] skipped: {type(_ibe).__name__}: {_ibe}\")\n"
        "                if (os.environ.get(\"ASTRA_EVIDENCE_PENDING\", \"0\").strip() == \"1\"\n"
        "                        and claim_target is not None and execution_receipt is not None):\n"
        "                    try:\n"
        "                        import inquiry_choice as _ic_pend\n"
        "                        _pending_path = os.environ.get(\"ASTRA_EVIDENCE_LINKS\", \"\").strip()\n"
        "                        _row = _ic_pend.pending_record(\n"
        "                            run_id=str(execution_receipt.get(\"run_id\") or \"\"),\n"
        "                            claim_id=str(claim_target.get(\"id\") or \"\"),\n"
        "                            name=str(name),\n"
        "                            artifact_ref=str(artifact_ref),\n"
        "                        )\n"
        "                        if _row and _pending_path:\n"
        "                            _ic_pend.append_pending(_pending_path, _row)\n"
        "                    except Exception as _ipe:\n"
        "                        log.warning(f\"[EVIDENCE_PENDING] skipped: {type(_ipe).__name__}: {_ipe}\")\n"
        "                return ExecutionReport(_success, execution_receipt, command)\n"
    )
    return _replace_once(text, old, new, "dream success")


PATCHERS = {
    "novelty_reward.py": _patch_novelty,
    "research_loop.py": _patch_research,
    "continuity.py": _patch_continuity,
    "omega_bridge.py": _patch_omega,
    "dream_exec.py": _patch_dream,
}


def apply(out: Path) -> dict[str, object]:
    out.mkdir(parents=True, exist_ok=True)
    live = _evidence_live()
    files: dict[str, bytes] = dict(live)
    for name, path in SOURCES.items():
        files[name] = path.read_bytes()
    pre = out / "preimage"
    patched = out / "patched"
    manifest_files = {}
    notes = {
        "novelty_reward.py": (
            "The spec hash dd73fa32 is not in this checkout. "
            "This preimage is the novelty_reward.py that is here; the cited functions "
            "are experiment_body_signature and should_block_experiment."
        ),
        "evidence_link.py": (
            "Not patched. The spec hash a38681e3 is the package before the run-3 "
            "label change. note_from_record is unchanged."
        ),
    }
    for name, data in files.items():
        digest = _sha256(data)
        spec_hash = SPEC_HASHES.get(name)
        if name != "novelty_reward.py" and spec_hash and digest != spec_hash:
            raise SystemExit(f"preimage mismatch for {name}: {digest} != {spec_hash}")
        target = pre / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        if name in PATCHERS:
            text = PATCHERS[name](data.decode("utf-8"))
            ast.parse(text)
            blob = text.encode("utf-8")
        else:
            blob = data
        (patched / name).parent.mkdir(parents=True, exist_ok=True)
        (patched / name).write_bytes(blob)
        manifest_files[name] = {
            "preimage_sha256": digest,
            "target_sha256": _sha256(blob),
            "spec_sha256": spec_hash,
            "spec_match": digest == spec_hash,
            "patched": name in PATCHERS,
            "note": notes.get(name, ""),
        }
    evidence = (EVIDENCE / "evidence_link.py").read_bytes()
    manifest_files["evidence_link.py"] = {
        "preimage_sha256": _sha256(evidence),
        "target_sha256": _sha256(evidence),
        "spec_sha256": SPEC_HASHES["evidence_link.py"],
        "spec_match": _sha256(evidence) == SPEC_HASHES["evidence_link.py"],
        "patched": False,
        "note": notes["evidence_link.py"],
    }
    manifest = {
        "package": "inquiry-choice",
        "applied": False,
        "switches_default": "off",
        "files": manifest_files,
    }
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        raise SystemExit("usage: apply_inquiry_choice.py OUT_DIR")
    apply(Path(argv[0]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
