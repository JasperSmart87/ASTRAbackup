"""Patch the post-file-read preimages. Does not touch a live tree."""

from __future__ import annotations

import ast
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / "vendor" / "live"

PACK = {
    "astra_discord.py": "84337bf4a66e2b6e426a47a5518274d1e05b6a381748e946e1b1443efabe4e4c",
    "memory_agent.py": "72abea8563d096e614455b63f42220eab5f42ec8d1a291aa848a09f4154d2b8c",
    "file_tools.py": "09505cdfb90c7354adf5f113bff18b6a9016d3874d41e07c68fae32daea32057",
    "daily_tools.py": "c4b3cec61b4db23fcf85dc8a1bc67275fd5d324ad407f06b375fdeb4141bbea7",
    "app.py": "f83332776adc9a3babdac587567213e0c6704c62b0c309b08d14466c5c88f6dc",
    "dream_exec.py": "893909ffa1de6f97107f415abd5d9492f1048ee579f503aef0aab4b2bdab3284",
    "templates/index.html": "8cf049dcd5c82a485965067fabdc842ffebe4b5c17940c26cef80de79a88a195",
    "static/js/astra_file_button.js": "6d11158b7ff6f94aeac97ae174a75306009ce936b6d145a36a5fc566563f166c",
    "project_tools.py": "8221c62130103090f661e3ade37dd0e85deec480bcc084d429ec74e2405b32c5",
}

UNCHANGED = (
    "daily_tools.py",
    "app.py",
    "dream_exec.py",
    "templates/index.html",
    "project_tools.py",
)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _once(text: str, old: str, new: str, label: str) -> str:
    if old not in text:
        raise SystemExit(f"patch anchor missing: {label}")
    if text.count(old) != 1:
        raise SystemExit(f"patch anchor not unique: {label}")
    return text.replace(old, new, 1)


def _patch_discord(text: str) -> str:
    return _once(
        text,
        "    inbound.identify(user)\n"
        "    _file_text = None\n"
        "    if (os.environ.get('ASTRA_FILE_INBOX_DISCORD', '0').strip() == '1'\n"
        "            and not str(getattr(message, 'content', '') or '').strip()):\n"
        "        import file_tools as _ft\n"
        "        try:\n"
        "            _file_text = await _ft.discord_inbox_note(message, _ft.workspace_dir())\n"
        "        except Exception as _fte:\n"
        "            _log(f'file inbox: {type(_fte).__name__}: {str(_fte)[:120]}')\n"
        "            _file_text = None\n"
        "    row = row_from(message, int(user.id), allow, text_override=_file_text)\n",
        "    inbound.identify(user)\n"
        "    _file_text = None\n"
        "    _inbox_on = os.environ.get('ASTRA_FILE_INBOX_DISCORD', '0').strip() == '1'\n"
        "    _arrival_on = os.environ.get('ASTRA_FILE_ARRIVAL_EVENT', '0').strip() == '1'\n"
        "    _caption = str(getattr(message, 'content', '') or '')\n"
        "    if _inbox_on and (_arrival_on or not _caption.strip()):\n"
        "        import file_tools as _ft\n"
        "        try:\n"
        "            _saved = await _ft.discord_inbox_note(message, _ft.workspace_dir())\n"
        "        except Exception as _fte:\n"
        "            _log(f'file inbox: {type(_fte).__name__}: {str(_fte)[:120]}')\n"
        "            _saved = None\n"
        "        import file_arrival as _fa\n"
        "        _file_text = _fa.speech_override(_saved, _caption, _arrival_on)\n"
        "    row = row_from(message, int(user.id), allow, text_override=_file_text)\n",
        "discord",
    )


def _patch_memory(text: str) -> str:
    text = _once(
        text,
        "    draft_conflict = reply_draft_conflict(initial, action_states)\n",
        "    draft_conflict = reply_draft_conflict(initial, action_states)\n"
        "    if os.environ.get('ASTRA_ACTION_CLAIM_GROUND', '0').strip() == '1':\n"
        "        import file_arrival as _fa_ground\n"
        "        initial, draft_conflict, action_states = _fa_ground.prepare_revision(\n"
        "            initial, draft_conflict, action_states, receipts)\n",
        "ground prepare",
    )
    text = _once(
        text,
        "    evidence['live_watch'] = watch_memory.conversation_evidence() if watch_evidence is None else watch_evidence\n",
        "    evidence['live_watch'] = watch_memory.conversation_evidence() if watch_evidence is None else watch_evidence\n"
        "    if os.environ.get('ASTRA_FILE_ARRIVAL_EVENT', '0').strip() == '1':\n"
        "        import file_arrival as _fa_arr\n"
        "        _file_arrivals = _fa_arr.recent_events()\n"
        "        if _file_arrivals:\n"
        "            evidence['file_arrivals'] = _file_arrivals\n",
        "arrival evidence",
    )
    text = _once(
        text,
        "    if prepared_complete and draft_conflict:\n"
        "        # The bounded inference is over. A conflicting prepared answer is\n"
        "        # refused, never regenerated or released as a completed action claim.\n"
        "        raw = 'I could not produce a reply consistent with the recorded tool outcomes.'\n",
        "    if prepared_complete and draft_conflict and not (\n"
        "            os.environ.get('ASTRA_ACTION_CLAIM_GROUND', '0').strip() == '1'\n"
        "            and isinstance(draft_conflict, dict)\n"
        "            and draft_conflict.get('reason') == 'unsupported_action'):\n"
        "        # The bounded inference is over. A conflicting prepared answer is\n"
        "        # refused, never regenerated or released as a completed action claim.\n"
        "        raw = 'I could not produce a reply consistent with the recorded tool outcomes.'\n",
        "prepared canned",
    )
    text = _once(
        text,
        "            repair_failed = True\n"
        "            raw = 'I could not produce a reply consistent with the recorded tool outcomes.'\n",
        "            repair_failed = True\n"
        "            if (os.environ.get('ASTRA_ACTION_CLAIM_GROUND', '0').strip() == '1'\n"
        "                    and isinstance(draft_conflict, dict)\n"
        "                    and draft_conflict.get('reason') == 'unsupported_action'):\n"
        "                raw = ''\n"
        "            else:\n"
        "                raw = 'I could not produce a reply consistent with the recorded tool outcomes.'\n",
        "repair canned",
    )
    text = _once(
        text,
        "    if repeated_conflict:\n"
        "        # A final generation is still model prose. Do not certify or release\n"
        "        # a contradiction, and do not retry outside the bounded call.\n"
        "        raw = 'I could not produce a reply consistent with the recorded tool outcomes.'\n",
        "    if os.environ.get('ASTRA_ACTION_CLAIM_GROUND', '0').strip() == '1':\n"
        "        import file_arrival as _fa_done\n"
        "        _settled = _fa_done.settle_text(raw, receipts, draft_conflict)\n"
        "        if _settled is not None:\n"
        "            raw = _settled\n"
        "            repeated_conflict = False\n"
        "    if repeated_conflict:\n"
        "        # A final generation is still model prose. Do not certify or release\n"
        "        # a contradiction, and do not retry outside the bounded call.\n"
        "        raw = 'I could not produce a reply consistent with the recorded tool outcomes.'\n",
        "settle",
    )
    text = _once(
        text,
        "        daily = project_tools.extend_daily(daily, user_text)\n",
        "        daily = project_tools.extend_daily(daily, user_text)\n"
        "        if os.environ.get('ASTRA_FILE_READ_ROUTE', '0').strip() == '1':\n"
        "            import file_arrival as _fa_route\n"
        "            daily = _fa_route.extend_read_route(daily, user_text)\n",
        "route",
    )
    return _once(
        text,
        "                    text, status = finish(llm, user_text, continuation_context, content, **{k: v for k, v in conversation.items() if k not in ('discord_room', 'browser_facts')})\n",
        "                    if (os.environ.get('ASTRA_ACTION_CLAIM_GROUND', '0').strip() == '1'\n"
        "                            and __import__('file_arrival').unsupported(content, receipts)):\n"
        "                        return reply(llm, user_text, context, statements, receipts, conversation,\n"
        "                                     initial=content, watch_evidence=live_watch, body_evidence=body_now,\n"
        "                                     affect_snapshot=affect_snapshot,\n"
        "                                     present=(present('reply') if use_present else None)), receipts\n"
        "                    text, status = finish(llm, user_text, continuation_context, content, **{k: v for k, v in conversation.items() if k not in ('discord_room', 'browser_facts')})\n",
        "no-tool claim",
    )


def _row(name: str, pre: str, target: str, patched: bool) -> dict[str, object]:
    return {
        "preimage_sha256": pre,
        "target_sha256": target,
        "patched": patched,
        "in_spec": True,
    }


def apply(out: Path) -> dict[str, object]:
    out.mkdir(parents=True, exist_ok=True)
    files: dict[str, dict[str, object]] = {}
    patched_text = {
        "astra_discord.py": _patch_discord((LIVE / "astra_discord.py").read_text(encoding="utf-8")),
        "memory_agent.py": _patch_memory((LIVE / "memory_agent.py").read_text(encoding="utf-8")),
    }
    for name, patch in patched_text.items():
        data = (LIVE / name).read_bytes()
        digest = _sha(data)
        if digest != PACK[name]:
            raise SystemExit(f"preimage mismatch for {name}: {digest}")
        ast.parse(patch)
        pre = out / "preimage" / name
        pre.parent.mkdir(parents=True, exist_ok=True)
        pre.write_bytes(data)
        blob = patch.encode("utf-8")
        dest = out / "patched" / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(blob)
        files[name] = _row(name, digest, _sha(blob), True)
    copies = {
        "file_tools.py": ROOT / "file_tools.py",
        "file_arrival.py": ROOT / "file_arrival.py",
        "static/js/astra_file_button.js": ROOT / "static" / "js" / "astra_file_button.js",
    }
    for name, source in copies.items():
        blob = source.read_bytes()
        if name.endswith(".py"):
            ast.parse(blob.decode("utf-8"))
        dest = out / "patched" / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(blob)
        if name == "file_arrival.py":
            files[name] = {
                "preimage_sha256": None,
                "target_sha256": _sha(blob),
                "patched": True,
                "new": True,
            }
            continue
        pre_bytes = (LIVE / name).read_bytes()
        digest = _sha(pre_bytes)
        if digest != PACK[name]:
            raise SystemExit(f"preimage mismatch for {name}: {digest}")
        pre = out / "preimage" / name
        pre.parent.mkdir(parents=True, exist_ok=True)
        pre.write_bytes(pre_bytes)
        files[name] = _row(name, digest, _sha(blob), True)
    for name in UNCHANGED:
        files[name] = _row(name, PACK[name], PACK[name], False)
    manifest = {
        "package": "file-arrival",
        "applied": False,
        "switches_default": "off",
        "switches": [
            "ASTRA_FILE_ARRIVAL_EVENT",
            "ASTRA_FILE_READ_ROUTE",
            "ASTRA_ACTION_CLAIM_GROUND",
        ],
        "learning_progress_files_touched": False,
        "project_tools_note": (
            "project_tools.py 8221c621… was not in this checkout and is not modified. "
            "Inbox routing wraps daily execute after project_tools.extend_daily. "
            "Discord skips extend_daily, and select_tools only keeps names already in daily['schema'], "
            "so read_workspace_file and list_workspace_files are not callable on the Discord path. "
            "dialogue_context.filter_schema does not add them."
        ),
        "ui_plus_menu_note": (
            "app.py and templates/index.html picked up ASTRA_UI_PLUS_MENU on 10 Nov 08:13. "
            "This package does not patch them and must not overwrite those bytes."
        ),
        "switches_together": (
            "ASTRA_FILE_ARRIVAL_EVENT, ASTRA_FILE_READ_ROUTE, and ASTRA_ACTION_CLAIM_GROUND "
            "are meant to go on together. The one automatic read looks up unread arrivals, "
            "which recent_events returns only while ASTRA_FILE_ARRIVAL_EVENT is on."
        ),
        "files": files,
    }
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (ROOT / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        raise SystemExit("usage: apply_file_arrival.py OUT_DIR")
    apply(Path(argv[0]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
