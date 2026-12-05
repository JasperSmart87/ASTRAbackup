"""Copy the handoff sources and apply the evidence-training edits to that copy.

This does not write the workspace root, the vendored sources, or a live Astra
tree. The destination must be outside this repository. Rollback restores the
copy from the preimage bytes stored beside it, and only when the copy still
matches the hash this applier wrote.
"""

from __future__ import annotations

import ast
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_VENDOR = ROOT / "vendor" / "exact_src"
WORKSPACE = Path("/workspace").resolve()

PATCHED = (
    "corpus.py",
    "omega_bridge.py",
    "dream_exec.py",
    "tools/adapter_train.py",
    "tools/sleep_train_8b.py",
)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _refuse_destination(out: Path) -> Path:
    resolved = out.resolve()
    if resolved == WORKSPACE or WORKSPACE in resolved.parents:
        raise SystemExit(f"refusing to write inside the workspace: {resolved}")
    if resolved == ROOT or ROOT in resolved.parents:
        raise SystemExit(f"refusing to write inside the staged package: {resolved}")
    if resolved.exists() and any(resolved.iterdir()):
        raise SystemExit(f"refusing to write into a non-empty directory: {resolved}")
    return resolved


def _replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected one match, found {count}")
    return text.replace(old, new, 1)


def _edits(text: str, name: str) -> str:
    if name == "corpus.py":
        return _replace_once(
            text,
            "        if not is_productive_command(final_command):\n"
            "            return None\n"
            "        if reward is not None and not _is_num(reward):\n",
            "        if not is_productive_command(final_command):\n"
            "            return None\n"
            "        if os.environ.get(\"ASTRA_EVIDENCE_TRAIN\", \"0\").strip() == \"1\":\n"
            "            import evidence_link as _et\n"
            "            if _et.context_is_placeholder(context):\n"
            "                return None\n"
            "            if isinstance(state, dict) and _et.context_is_placeholder(str(state.get(\"situation\") or \"\")):\n"
            "                state = {key: value for key, value in state.items() if key != \"situation\"}\n"
            "        if reward is not None and not _is_num(reward):\n",
            name,
        )
    if name == "omega_bridge.py":
        return _replace_once(
            text,
            "            state_ctx = {}\n"
            "            try:\n"
            "                sit = getattr(handle, \"situation\", None)\n"
            "                if sit is not None:\n"
            "                    state_ctx = {\"situation\": str(sit)[:120]}\n"
            "            except Exception:  # noqa: BLE001\n"
            "                state_ctx = {}\n",
            "            state_ctx = {}\n"
            "            try:\n"
            "                sit = getattr(handle, \"situation\", None)\n"
            "                if sit is not None:\n"
            "                    if os.environ.get(\"ASTRA_EVIDENCE_TRAIN\", \"0\").strip() == \"1\":\n"
            "                        import evidence_link as _et\n"
            "                        _sit = _et.serialise_situation(sit)\n"
            "                        if _sit:\n"
            "                            state_ctx = {\"situation\": _sit}\n"
            "                    else:\n"
            "                        state_ctx = {\"situation\": str(sit)[:120]}\n"
            "            except Exception:  # noqa: BLE001\n"
            "                state_ctx = {}\n",
            name,
        )
    if name == "dream_exec.py":
        text = _replace_once(
            text,
            "                paper.attach_evidence(resolved_cid, kind, ref=result[:60], result=result,\n"
            "                                      trust=self._source_weight(kind), provenance=provenance,\n"
            "                                      supports=(_verdict != \"refuted\"), **_attach_kw)\n",
            "                _evidence_ref = result[:60]\n"
            "                if os.environ.get(\"ASTRA_EVIDENCE_TRAIN\", \"0\").strip() == \"1\":\n"
            "                    try:\n"
            "                        import evidence_link as _et\n"
            "                        _evidence_ref = _et.record_ref(provenance, artifact_ref, result)\n"
            "                    except Exception as _et_err:  # noqa: BLE001 -- the paper row still attaches\n"
            "                        log.warning(f\"[EVIDENCE] full result ref unavailable: \"\n"
            "                                    f\"{type(_et_err).__name__}: {_et_err}\")\n"
            "                paper.attach_evidence(resolved_cid, kind, ref=_evidence_ref, result=result,\n"
            "                                      trust=self._source_weight(kind), provenance=provenance,\n"
            "                                      supports=(_verdict != \"refuted\"), **_attach_kw)\n",
            name + " attach",
        )
        return _replace_once(
            text,
            "                paper.save()\n"
            "                try:  # ASTRA_TIMELINE_MOMENTS: the accepted RECORD, with what it rests on\n",
            "                paper.save()\n"
            "                if os.environ.get(\"ASTRA_EVIDENCE_TRAIN\", \"0\").strip() == \"1\":\n"
            "                    try:\n"
            "                        import evidence_link as _et_link\n"
            "                        _et_link.note_from_record(\n"
            "                            provenance, resolved_cid, str(c.get(\"text\") or \"\"),\n"
            "                            result, _verdict, artifact_ref=artifact_ref,\n"
            "                        )\n"
            "                    except Exception as _et_err:  # noqa: BLE001 -- pending, not a fabricated target\n"
            "                        log.warning(f\"[EVIDENCE] verdict link not written: \"\n"
            "                                    f\"{type(_et_err).__name__}: {_et_err}\")\n"
            "                try:  # ASTRA_TIMELINE_MOMENTS: the accepted RECORD, with what it rests on\n",
            name + " link",
        )
    if name == "tools/adapter_train.py":
        text = _replace_once(
            text,
            "    heal pair is the highest-value signal (Run 42 skill).\"\"\"\n"
            "    if min_adv is None:\n",
            "    heal pair is the highest-value signal (Run 42 skill).\"\"\"\n"
            "    if os.environ.get(\"ASTRA_EVIDENCE_TRAIN\", \"0\").strip() == \"1\":\n"
            "        import evidence_link as _et\n"
            "        return _et.load_training_pairs(\n"
            "            path,\n"
            "            links_path=os.environ.get(\"ASTRA_EVIDENCE_LINKS\", \"\"),\n"
            "            denylist_path=os.environ.get(\"ASTRA_EVIDENCE_DENYLIST\", \"\"),\n"
            "            quarantine_path=os.environ.get(\"ASTRA_EVIDENCE_QUARANTINE\", \"\"),\n"
            "            min_adv=min_adv,\n"
            "            limit=limit,\n"
            "        )[\"pairs\"]\n"
            "    if min_adv is None:\n",
            name + " load",
        )
        return _replace_once(
            text,
            "    if int((labels != -100).sum()) == 0:\n"
            "        raise TrainingUnavailable(\"training example has no answer tokens within max_len\")\n"
            "    item[\"labels\"] = labels\n"
            "    return item\n",
            "    if int((labels != -100).sum()) == 0:\n"
            "        raise TrainingUnavailable(\"training example has no answer tokens within max_len\")\n"
            "    if os.environ.get(\"ASTRA_EVIDENCE_TRAIN\", \"0\").strip() == \"1\":\n"
            "        import evidence_link as _et\n"
            "        if not _et.labelled_ids_keep_target(\n"
            "            pair, item[\"input_ids\"].tolist(), labels.tolist(), tokenizer,\n"
            "        ):\n"
            "            raise TrainingUnavailable(\n"
            "                \"evidence target was truncated out of the supervised span\"\n"
            "            )\n"
            "    item[\"labels\"] = labels\n"
            "    return item\n",
            name + " labels",
        )
    if name == "tools/sleep_train_8b.py":
        text = _replace_once(
            text,
            "    corpus_path = corpus_path or os.environ.get(\"ASTRA_CORPUS_PATH\", \"training_corpus.jsonl\")\n"
            "    return at.load_corpus(corpus_path)\n",
            "    corpus_path = corpus_path or os.environ.get(\"ASTRA_CORPUS_PATH\", \"training_corpus.jsonl\")\n"
            "    pairs = at.load_corpus(corpus_path)\n"
            "    if os.environ.get(\"ASTRA_EVIDENCE_TRAIN\", \"0\").strip() == \"1\":\n"
            "        import evidence_link as _et\n"
            "        import run3_data as _r3\n"
            "        return _r3.rebuild_training_rows(_et.receive_sleep_pairs(pairs))\n"
            "    return pairs\n",
            name + " curated",
        )
        text = _replace_once(
            text,
            "    with open(run_dir / \"pairs.jsonl\", \"w\", encoding=\"utf-8\") as f:\n"
            "        for p in pairs:\n"
            "            f.write(json.dumps({\"prompt\": p[\"prompt\"], \"completion\": p[\"completion\"]}, ensure_ascii=False) + \"\\n\")\n",
            "    with open(run_dir / \"pairs.jsonl\", \"w\", encoding=\"utf-8\") as f:\n"
            "        for p in pairs:\n"
            "            if os.environ.get(\"ASTRA_EVIDENCE_TRAIN\", \"0\").strip() == \"1\":\n"
            "                row = dict(p)\n"
            "            else:\n"
            "                row = {\"prompt\": p[\"prompt\"], \"completion\": p[\"completion\"]}\n"
            "            f.write(json.dumps(row, ensure_ascii=False) + \"\\n\")\n",
            name + " freeze",
        )
        text = _replace_once(
            text,
            "    lab = [-100] * len(p) + full[len(p):]\n"
            "    return full[:seq], lab[:seq]\n",
            "    lab = [-100] * len(p) + full[len(p):]\n"
            "    if os.environ.get(\"ASTRA_EVIDENCE_TRAIN\", \"0\").strip() == \"1\":\n"
            "        import evidence_link as _et\n"
            "        import run3_data as _r3\n"
            "        user, assistant = _r3.supervised_texts(pair)\n"
            "        if not assistant:\n"
            "            return [], []\n"
            "        msgs = [{\"role\": \"system\", \"content\": SYSTEM_MSG}, {\"role\": \"user\", \"content\": user}]\n"
            "        p = _ids(tok.apply_chat_template(msgs, tokenize=True, add_generation_prompt=True))\n"
            "        full = _ids(tok.apply_chat_template(\n"
            "            msgs + [{\"role\": \"assistant\", \"content\": assistant}], tokenize=True))\n"
            "        if full[:len(p)] != p:\n"
            "            full = p + _ids(tok(assistant, add_special_tokens=False)) + [tok.eos_token_id]\n"
            "        lab = [-100] * len(p) + full[len(p):]\n"
            "        full, lab = full[:seq], lab[:seq]\n"
            "        if pair.get(\"kind\") != \"replay\" and not _et.labelled_ids_keep_target(\n"
            "            dict(pair, prompt=user), full, lab, tok):\n"
            "            return [], []\n"
            "        return full, lab\n"
            "    return full[:seq], lab[:seq]\n",
            name + " encode",
        )
        text = _replace_once(
            text,
            "    freezes exactly the curated pairs, as before. The watermark still counts curated pairs only.\"\"\"\n"
            "    if user_env(EXP_PAIRS_SWITCH, **kw) != \"1\":\n",
            "    freezes exactly the curated pairs, as before. The watermark still counts curated pairs only.\"\"\"\n"
            "    if os.environ.get(\"ASTRA_EVIDENCE_TRAIN\", \"0\").strip() == \"1\":\n"
            "        return None\n"
            "    if user_env(EXP_PAIRS_SWITCH, **kw) != \"1\":\n",
            name + " exp",
        )
        return _replace_once(
            text,
            "                out[\"reason\"] = \"scale-0 load did not match the base; adapter set aside, never attached\"\n"
            "                night[\"result\"] = out[\"reason\"]\n"
            "                return out\n"
            "            run[\"phase\"] = \"done\"\n",
            "                out[\"reason\"] = \"scale-0 load did not match the base; adapter set aside, never attached\"\n"
            "                night[\"result\"] = out[\"reason\"]\n"
            "                return out\n"
            "            if os.environ.get(\"ASTRA_8B_SKILL_GATE\", \"0\").strip() == \"1\":\n"
            "                import skill_gate_8b as _sg\n"
            "                _decision = _sg.evaluate_served_from_env(\n"
            "                    gguf_path, embed_fn=getattr(deps, \"embed_fn\", None),\n"
            "                    adapter_train_path=str(Path(__file__).with_name(\"adapter_train.py\")),\n"
            "                    probe_path=str(run_dir / \"skill_gate_probes.json\"),\n"
            "                )\n"
            "                run[\"skill_gate\"] = _decision\n"
            "                _disp = _sg.after_scale0(\n"
            "                    scale0_passed=True, gate_enabled=True, decision=_decision,\n"
            "                )\n"
            "                if not _disp[\"pending\"]:\n"
            "                    run[\"phase\"] = \"abandoned\"\n"
            "                    run[\"why\"] = \"skill gate failed closed\"\n"
            "                    out[\"pending\"] = False\n"
            "                    out[\"kept\"] = False\n"
            "                    out[\"reason\"] = _disp[\"reason\"]\n"
            "                    night[\"result\"] = out[\"reason\"]\n"
            "                    return out\n"
            "            run[\"phase\"] = \"done\"\n",
            name + " skill-gate",
        )
    raise SystemExit(f"no edit for {name}")


def apply_staged(out: Path, vendor: Path | None = None) -> dict[str, object]:
    destination = _refuse_destination(out)
    source = (vendor or DEFAULT_VENDOR).resolve()
    hashes = json.loads((ROOT / "vendor" / "HASHES.json").read_text(encoding="utf-8"))
    destination.mkdir(parents=True, exist_ok=True)
    preimage = destination / "preimage"
    patched = destination / "patched"
    applied: dict[str, dict[str, str]] = {}
    for name in sorted(hashes):
        file = source / name
        data = file.read_bytes()
        digest = _sha256(data)
        if digest != hashes[name]:
            raise SystemExit(f"preimage mismatch for {name}: {digest} != {hashes[name]}")
        target = preimage / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        if name in PATCHED:
            text = _edits(data.decode("utf-8"), name)
            ast.parse(text)
            blob = text.encode("utf-8")
            patched_file = patched / name
            patched_file.parent.mkdir(parents=True, exist_ok=True)
            patched_file.write_bytes(blob)
            applied[name] = {"preimage_sha256": digest, "patched_sha256": _sha256(blob)}
    manifest = {
        "switch": "ASTRA_EVIDENCE_TRAIN",
        "default": "off",
        "applied": False,
        "note": "Copy only. The live tree was not modified.",
        "files": applied,
    }
    (destination / "APPLIED.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def rollback_staged(out: Path) -> dict[str, str]:
    destination = out.resolve()
    if destination == WORKSPACE or WORKSPACE in destination.parents:
        raise SystemExit(f"refusing to roll back inside the workspace: {destination}")
    manifest = json.loads((destination / "APPLIED.json").read_text(encoding="utf-8"))
    restored: dict[str, str] = {}
    for name, row in manifest["files"].items():
        current = destination / "patched" / name
        preimage = destination / "preimage" / name
        if _sha256(current.read_bytes()) != row["patched_sha256"]:
            raise SystemExit(f"rollback refused, patched bytes changed: {name}")
        if _sha256(preimage.read_bytes()) != row["preimage_sha256"]:
            raise SystemExit(f"rollback refused, preimage bytes changed: {name}")
        current.write_bytes(preimage.read_bytes())
        restored[name] = row["preimage_sha256"]
    return restored


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in {"apply", "rollback"}:
        raise SystemExit("usage: apply_staged_evidence.py apply|rollback OUT")
    out = Path(argv[1])
    if argv[0] == "apply":
        apply_staged(out)
    else:
        rollback_staged(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
