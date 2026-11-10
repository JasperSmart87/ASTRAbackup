"""Anchored patches for awake research. Does not touch a live tree unless --patch.

Inline imports in the patched files match the modules they already use:
research_request and research_awake call each other.
"""

from __future__ import annotations

import ast
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]

LIVE_GAPS = "3a60e7cfa8de98e25b8e8141ab7c68435525c9853add7638f9602224ec367de6"
FILE_TOOLS = "7f244cc28a3038703d64866426d32e6b386e0e56f970354f098e86a55ff5b1bd"
FILE_ARRIVAL = "336eba8e19138ef5eb2c0011f261bc7014d4d5d2c989774a7798aaeccd626cdd"
MEMORY = "ad912797e09081fcbfbf9a924ac2a29f490505b297e2735fca0e3765a2219185"
RESEARCH_LOOP_PREFIX = "2c49cd8b293bd62447664b0472a4e7e7c13653edd20b0ebe1f1a61d9b02d8c36"

DREAM_BRANCH = REPO / "staging" / "live_gaps" / "vendor" / "live" / "dream_exec.py"
REQUEST_BRANCH = REPO / "research_request.py"
AGENDA_BRANCH = REPO / "daily_agenda.py"
REVIEW_BRANCH = REPO / "activity_review.py"
LOOP_BRANCH = REPO / "staging" / "evidence_training" / "vendor" / "exact_src" / "research_loop.py"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _once(text: str, old: str, new: str, label: str) -> str:
    if old not in text:
        raise SystemExit(f"patch anchor missing: {label}")
    if text.count(old) != 1:
        raise SystemExit(f"patch anchor not unique: {label}")
    return text.replace(old, new, 1)


def _patch_request(text: str) -> str:
    text = _once(
        text,
        "    try:\n"
        "        age = time.time() - float(state.get(\"at\") or 0)\n"
        "    except (TypeError, ValueError):\n"
        "        return False\n"
        "    return age <= TTL_SEC\n",
        "    try:\n"
        "        age = time.time() - float(state.get(\"at\") or 0)\n"
        "    except (TypeError, ValueError):\n"
        "        return False\n"
        "    if os.environ.get(\"ASTRA_RESEARCH_AWAKE\", \"0\").strip() == \"1\":\n"
        "        try:\n"
        "            import research_awake as _ra\n"
        "            return _ra.within_free_ttl(state, TTL_SEC)\n"
        "        except Exception as _awake_err:\n"
        "            print(f\"[RESEARCH-AWAKE] ttl check fell back to wall clock: {_awake_err}\", flush=True)\n"
        "    return age <= TTL_SEC\n",
        "free ttl",
    )
    return _once(
        text,
        "def topic() -> str:\n",
        "def charge_free(now=None, continuity: float = 120.0) -> dict:\n"
        "    \"\"\"Charge one continuous free-time tick. A longer gap is downtime and is not charged.\"\"\"\n"
        "    if os.environ.get(\"ASTRA_RESEARCH_AWAKE\", \"0\").strip() != \"1\":\n"
        "        return {\"charged\": None, \"counted\": False, \"gap\": None}\n"
        "    now = time.time() if now is None else float(now)\n"
        "    state = read()\n"
        "    if not state.get(\"open\"):\n"
        "        return {\"charged\": None, \"counted\": False, \"gap\": None}\n"
        "    last = state.get(\"free_seen\")\n"
        "    try:\n"
        "        charged = float(state.get(\"free_charged\") or 0.0)\n"
        "    except (TypeError, ValueError):\n"
        "        charged = 0.0\n"
        "    gap = None\n"
        "    counted = False\n"
        "    if isinstance(last, (int, float)):\n"
        "        gap = now - float(last)\n"
        "        if 0.0 <= gap <= float(continuity):\n"
        "            charged += gap\n"
        "            counted = True\n"
        "    state[\"free_charged\"] = round(charged, 3)\n"
        "    state[\"free_seen\"] = round(now, 3)\n"
        "    try:\n"
        "        _atomic_write(STATE_PATH, state)\n"
        "    except OSError as _e:\n"
        "        print(f\"[RESEARCH-AWAKE] could not write free time: {_e}\", flush=True)\n"
        "    return {\"charged\": state[\"free_charged\"], \"counted\": counted, \"gap\": gap}\n\n\n"
        "def topic() -> str:\n",
        "charge free",
    )


def _patch_review(text: str) -> str:
    return _once(
        text,
        "        if not available():\n"
        "            return None\n"
        "        import daily_agenda\n"
        "        return daily_agenda.step(brain, interrupted=lambda: not available(), allow_discovery=True)\n",
        "        if not available():\n"
        "            return None\n"
        "        if __import__('os').environ.get(\"ASTRA_RESEARCH_AWAKE\", \"0\").strip() == \"1\":\n"
        "            import research_awake\n"
        "            research_awake.note_free()\n"
        "        import daily_agenda\n"
        "        return daily_agenda.step(brain, interrupted=lambda: not available(), allow_discovery=True)\n",
        "free tick",
    )


def _patch_agenda(text: str) -> str:
    text = _once(
        text,
        "    allowed = [s for s in daily_tools.SCHEMA if s['function']['name'] != 'observe_room']\n",
        "    if __import__('os').environ.get('ASTRA_RESEARCH_AWAKE', '0').strip() == '1':\n"
        "        import research_awake as _ra\n"
        "        _ra_fact = _ra.open_fact()\n"
        "        if _ra_fact:\n"
        "            prompt += '\\n' + _ra_fact + '\\n'\n"
        "            print('[RESEARCH-AWAKE] open request is among the quiet-time facts', flush=True)\n"
        "    allowed = [s for s in daily_tools.SCHEMA if s['function']['name'] != 'observe_room']\n"
        "    if __import__('os').environ.get('ASTRA_RESEARCH_AWAKE', '0').strip() == '1':\n"
        "        import research_awake as _ra_tool\n"
        "        if _ra_tool.open_fact():\n"
        "            allowed = list(allowed) + [_ra_tool.record_schema()]\n",
        "quiet fact",
    )
    return _once(
        text,
        "    answer, receipts = memory_agent.run(brain.llm, prompt, max_rounds=8,\n"
        "        on_receipt=checkpoint,\n"
        "        daily={'schema': allowed, 'execute': lambda name, args: daily_tools.execute(\n"
        "                   name, args, brain=brain, autonomous=True, receipts=tuple(latest_receipts)),\n"
        "               'interrupted': interrupted, 'on_model_statement': retain_statement,\n"
        "               'selective_tools': True, 'autonomous': True, 'turn_id': identity})\n"
        "    unavailable = bool(interrupted())\n",
        "    def _quiet_execute(name, args):\n"
        "        if name == 'record_measurement' and __import__('os').environ.get('ASTRA_RESEARCH_AWAKE', '0').strip() == '1':\n"
        "            import research_awake as _ra_rec\n"
        "            return _ra_rec.record_measurement(args, brain=brain, receipts=tuple(latest_receipts), interrupted=interrupted)\n"
        "        return daily_tools.execute(name, args, brain=brain, autonomous=True, receipts=tuple(latest_receipts))\n"
        "    answer, receipts = memory_agent.run(brain.llm, prompt, max_rounds=8,\n"
        "        on_receipt=checkpoint,\n"
        "        daily={'schema': allowed, 'execute': _quiet_execute,\n"
        "               'interrupted': interrupted, 'on_model_statement': retain_statement,\n"
        "               'selective_tools': True, 'autonomous': True, 'turn_id': identity})\n"
        "    unavailable = bool(interrupted())\n"
        "    if __import__('os').environ.get('ASTRA_RESEARCH_AWAKE', '0').strip() == '1':\n"
        "        import research_awake as _ra_turn\n"
        "        _ra_turn.play_quiet_turn(receipts, interrupted=unavailable, brain=brain)\n",
        "quiet turn",
    )


_VERIFY = (
    "                _verify_line = \"\"\n"
    "                if (_verdict == \"supported\"\n"
    "                        and os.environ.get(\"ASTRA_CLAIM_CRITERION_DEVIATE\", \"0\").strip() == \"1\"):\n"
    "                    try:\n"
    "                        import live_gaps as _lg_v\n"
    "                        _verify_line = _lg_v.verify_protocol(_verdict)\n"
    "                        _proj = self.brain.state.load_project()\n"
    "                        _lg_v.tick_project(_proj, _verdict)\n"
    "                        if hasattr(self.brain.state, \"save_project\"):\n"
    "                            self.brain.state.save_project(_proj)\n"
    "                    except Exception as _vte:  # noqa: BLE001\n"
    "                        log.warning(f\"[CLAIM_CRITERION] verify tick skipped: {_vte}\")\n"
    "                if _verdict and _rl_v is not None:\n"
)


def _patch_dream(text: str) -> str:
    if _VERIFY in text:
        text = _once(text, _VERIFY, "                if _verdict and _rl_v is not None:\n", "old verify block")
    text = _once(
        text,
        "                _verdict = None\n"
        "                _rl_v = None\n"
        "                if (kind == \"experiment\" and provenance\n"
        "                        and provenance.get(\"verification\") == \"execution_receipt\"):\n"
        "                    try:\n"
        "                        import research_loop as _rl_v\n"
        "                        if _rl_v.resolve_on():\n"
        "                            _verdict = _rl_v.judge(c.get(\"text\"),\n"
        "                                                   provenance.get(\"measurements\") or {})\n"
        "                    except Exception as _rve:  # noqa: BLE001\n"
        "                        log.warning(f\"[CLAIM_RESOLVE] verdict skipped: {_rve}\")\n"
        "                        _verdict = None\n",
        "                _verdict = None\n"
        "                _verify_line = \"\"\n"
        "                if (kind == \"experiment\" and provenance\n"
        "                        and provenance.get(\"verification\") == \"execution_receipt\"):\n"
        "                    try:\n"
        "                        import research_awake as _ra_judge\n"
        "                        _verdict = _ra_judge.judge_measurement(\n"
        "                            str(c.get(\"text\") or \"\"),\n"
        "                            provenance.get(\"measurements\") or {})\n"
        "                    except Exception as _rve:  # noqa: BLE001\n"
        "                        log.warning(f\"[CLAIM_RESOLVE] verdict skipped: {_rve}\")\n"
        "                        _verdict = None\n",
        "shared judge",
    )
    text = _once(
        text,
        "                if _verdict and _rl_v is not None:\n"
        "                    if not _rl_v.apply_verdict(paper, resolved_cid, _verdict,\n"
        "                                               str(provenance.get(\"run_id\") or \"\"),\n"
        "                                               _rl_v.stated_relation(c.get(\"text\")),\n"
        "                                               provenance.get(\"measurements\")):\n"
        "                        _verdict = None\n",
        "                if _verdict:\n"
        "                    try:\n"
        "                        import research_awake as _ra_done\n"
        "                        _done = _ra_done.finish_verdict(\n"
        "                            paper, resolved_cid, str(c.get(\"text\") or \"\"), _verdict,\n"
        "                            provenance.get(\"measurements\") or {},\n"
        "                            str(provenance.get(\"run_id\") or \"\"),\n"
        "                            project=self.brain.state.load_project(),\n"
        "                            save_project=getattr(self.brain.state, \"save_project\", None))\n"
        "                        _verdict = _done.get(\"verdict\")\n"
        "                        _verify_line = _done.get(\"verify_line\") or \"\"\n"
        "                    except Exception as _rve:  # noqa: BLE001\n"
        "                        log.warning(f\"[CLAIM_RESOLVE] verdict skipped: {_rve}\")\n"
        "                        _verdict = None\n",
        "shared settle",
    )
    if "+ _verify_line)" not in text:
        text = _once(
            text,
            "                           if _verdict else \"\"))\n",
            "                           if _verdict else \"\") + _verify_line)\n",
            "verify return",
        )
    return text


def patch_text(name: str, text: str) -> str:
    if name == "research_request.py":
        return _patch_request(text)
    if name == "activity_review.py":
        return _patch_review(text)
    if name == "daily_agenda.py":
        return _patch_agenda(text)
    if name == "dream_exec.py":
        return _patch_dream(text)
    raise SystemExit(f"{name} is not patched from a live anchor")


def _gaps_dream(source: str) -> str:
    sys.path.insert(0, str(REPO / "staging" / "live_gaps"))
    from integrate.apply_live_gaps import _patch_dream as gaps_patch

    return gaps_patch(source)


def apply(out: Path) -> dict[str, object]:
    out.mkdir(parents=True, exist_ok=True)
    module = (ROOT / "research_awake.py").read_bytes()
    ast.parse(module.decode("utf-8"))
    (out / "patched").mkdir(parents=True, exist_ok=True)
    (out / "patched" / "research_awake.py").write_bytes(module)
    files: dict[str, dict[str, object]] = {
        "research_awake.py": {"preimage_sha256": None, "target_sha256": _sha(module), "new": True},
        "live_gaps.py": {"preimage_sha256": LIVE_GAPS, "patched": False, "note": "Installed file-follow module. Checked, not written."},
        "file_tools.py": {"preimage_sha256": FILE_TOOLS, "patched": False, "note": "Installed file-follow target. Checked, not written."},
        "file_arrival.py": {"preimage_sha256": FILE_ARRIVAL, "patched": False, "note": "Installed file-follow target. Checked, not written."},
        "memory_agent.py": {"preimage_sha256": MEMORY, "patched": False, "note": "Installed file-follow target. Checked, not written."},
    }
    specs = {
        "research_request.py": REQUEST_BRANCH,
        "activity_review.py": REVIEW_BRANCH,
        "daily_agenda.py": AGENDA_BRANCH,
    }
    for name, path in specs.items():
        data = path.read_bytes()
        digest = _sha(data)
        patched = patch_text(name, data.decode("utf-8").replace("\r\n", "\n"))
        ast.parse(patched)
        blob = patched.encode("utf-8")
        (out / "patched" / name).write_bytes(blob)
        files[name] = {
            "preimage_sha256": digest,
            "target_sha256": _sha(blob),
            "patched": True,
            "note": "Pre-image is the file on this branch. The installer aborts if the live file differs.",
        }
    dream = DREAM_BRANCH.read_bytes()
    dream_text = dream.decode("utf-8").replace("\r\n", "\n")
    dream_hash = _sha(dream)
    direct = patch_text("dream_exec.py", dream_text)
    ast.parse(direct)
    descended = patch_text("dream_exec.py", _gaps_dream(dream_text))
    ast.parse(descended)
    files["dream_exec.py"] = {
        "preimage_sha256": dream_hash,
        "accepted_preimage_sha256": [dream_hash, _sha(_gaps_dream(dream_text).encode("utf-8"))],
        "target_sha256": [_sha(direct.encode("utf-8")), _sha(descended.encode("utf-8"))],
        "patched": True,
        "note": (
            "Branch vendor staging/live_gaps/vendor/live/dream_exec.py, and the same file "
            "after the live-gaps dream patch. Any other hash aborts."
        ),
    }
    loop = LOOP_BRANCH.read_bytes()
    files["research_loop.py"] = {
        "branch_preimage_sha256": _sha(loop),
        "live_prefix": RESEARCH_LOOP_PREFIX,
        "patched": False,
        "note": (
            "This checkout's research_loop.py is the branch copy and is not the live file. "
            "The installer does not write it. It aborts unless the live hash is "
            "2c49cd8b293bd62447664b0472a4e7e7c13653edd20b0ebe1f1a61d9b02d8c36."
        ),
    }
    manifest = {
        "package": "research-awake",
        "applied": False,
        "switches_default": "off",
        "switches": ["ASTRA_RESEARCH_AWAKE"],
        "scheduler": "activity_review.run, called from the existing games_watcher free-time check. No new loop.",
        "ttl": "With the switch on, TTL charges only continuous free-time ticks. A gap over 120s is downtime and is not charged, so a restart does not expire the request. With the switch off, wall-clock TTL is unchanged.",
        "files": files,
    }
    text = json.dumps(manifest, indent=2) + "\n"
    (out / "MANIFEST.json").write_text(text, encoding="utf-8")
    (ROOT / "MANIFEST.json").write_text(text, encoding="utf-8")
    return manifest


def _allowed(row: dict, digest: str) -> bool:
    if row.get("live_prefix") and digest.startswith(str(row["live_prefix"])):
        return True
    accepted = list(row.get("accepted_preimage_sha256") or [])
    if row.get("preimage_sha256"):
        accepted.append(row["preimage_sha256"])
    if row.get("branch_preimage_sha256"):
        accepted.append(row["branch_preimage_sha256"])
    return digest in accepted


def patch_live_file(path: Path, manifest: dict) -> dict[str, str]:
    name = path.name
    row = manifest["files"].get(name)
    if not row or not row.get("patched"):
        raise SystemExit(f"{name} is not patched from a live anchor")
    data = path.read_bytes()
    digest = _sha(data)
    if not _allowed(row, digest):
        raise SystemExit(f"preimage mismatch for {name}: {digest}")
    crlf = b"\r\n" in data
    patched = patch_text(name, data.decode("utf-8").replace("\r\n", "\n"))
    ast.parse(patched)
    blob = patched.replace("\n", "\r\n").encode("utf-8") if crlf else patched.encode("utf-8")
    path.write_bytes(blob)
    return {"preimage_sha256": digest, "target_sha256": _sha(blob)}


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "--patch":
        manifest = json.loads(Path(argv[2]).read_text(encoding="utf-8")) if len(argv) == 3 else json.loads((ROOT / "MANIFEST.json").read_text(encoding="utf-8"))
        result = patch_live_file(Path(argv[1]), manifest)
        print(result["preimage_sha256"])
        print(result["target_sha256"])
        return 0
    if len(argv) != 1:
        raise SystemExit("usage: apply_research_awake.py OUT_DIR | apply_research_awake.py --patch LIVE_FILE [MANIFEST]")
    apply(Path(argv[0]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
