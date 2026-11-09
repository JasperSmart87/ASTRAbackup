"""Patch the live preimages from the file-read pack. Does not touch a live tree."""

from __future__ import annotations

import ast
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / "vendor" / "live"

PACK_HASHES = {
    "daily_tools.py": "41035b08bc3ddee2c66d149c2af384819e0bf6399ec1faee00332b842cd682d9",
    "memory_agent.py": "cfead634f5f48ad26adba565f188f66cb2bd920b3c9f0d22550424e6984fe385",
    "astra_discord.py": "76178511c78c2852b59050fc9f72b7a23dc90540ef263cd380a9e042d5458525",
    "dream_exec.py": "8afe42418e03b5cc73b00a31a1797c6eca9abdcb77f3fa398ac5a34134dd4bc0",
    "app.py": "83ede1ddd9fb7de79759563a6920d0e19fc1eb4f9dd33a1e595b45d2f53ad555",
    "templates/index.html": "73440f644c09b001d3284dd75d632bd07f145e13769ad941077e1fc445eedb77",
}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _once(text: str, old: str, new: str, label: str) -> str:
    if old not in text:
        raise SystemExit(f"patch anchor missing: {label}")
    return text.replace(old, new, 1)


def _patch_daily(text: str) -> str:
    text = _once(
        text,
        "def _execute(name, args, speaker='', brain=None, *, autonomous=False, receipts=()):\n",
        "import file_tools as _file_tools\n"
        "SCHEMA.extend(_file_tools.tool_schemas())\n"
        "\n\n"
        "def _execute(name, args, speaker='', brain=None, *, autonomous=False, receipts=()):\n"
        "    if name in ('fetch_file', 'read_document', 'list_inbox'):\n"
        "        return _file_tools.execute(name, args, brain)\n",
        "daily",
    )
    return text


def _patch_memory(text: str) -> str:
    text = _once(
        text,
        "if __import__('self_probe').on():\n"
        "    TOOL_GROUPS['self'] = set(TOOL_GROUPS.get('self') or ()) | {'probe_myself'}   # ASTRA_SELF_PROBE (Wren, 28 Oct 2026)\n",
        "if __import__('self_probe').on():\n"
        "    TOOL_GROUPS['self'] = set(TOOL_GROUPS.get('self') or ()) | {'probe_myself'}   # ASTRA_SELF_PROBE (Wren, 28 Oct 2026)\n"
        "_file_names = set()\n"
        "if os.environ.get('ASTRA_FILE_FETCH', '0').strip() == '1':\n"
        "    _file_names.add('fetch_file')\n"
        "if os.environ.get('ASTRA_FILE_READ', '0').strip() == '1':\n"
        "    _file_names.add('read_document')\n"
        "if _file_names or os.environ.get('ASTRA_FILE_INBOX_DISCORD', '0').strip() == '1' or os.environ.get('ASTRA_FILE_INBOX_UPLOAD', '0').strip() == '1':\n"
        "    _file_names.add('list_inbox')\n"
        "if _file_names:\n"
        "    TOOL_GROUPS['files'] = _file_names\n",
        "memory groups",
    )
    return _once(
        text,
        "    if wants_web_search(text):\n"
        "        names.update(TOOL_GROUPS['web'])\n",
        "    if wants_web_search(text):\n"
        "        names.update(TOOL_GROUPS['web'])\n"
        "    if 'files' in TOOL_GROUPS and __import__('file_tools').wants_files(text):\n"
        "        names.update(TOOL_GROUPS['files'])\n",
        "memory select",
    )


def _patch_discord(text: str) -> str:
    return _once(
        text,
        "    inbound.identify(user)\n"
        "    row = row_from(message, int(user.id), allow)\n",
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
        "discord",
    )


def _patch_dream(text: str) -> str:
    return _once(
        text,
        "                filename = payload\n"
        "                if getattr(self.brain, \"coder\", None) is not None:\n"
        "                    result = self.brain.coder.read_code(filename)\n",
        "                filename = payload\n"
        "                if os.environ.get(\"ASTRA_FILE_READ\", \"0\").strip() == \"1\":\n"
        "                    import file_tools as _fr\n"
        "                    if _fr.paged_read_wanted(filename):\n"
        "                        return _fr.read_document_text(\n"
        "                            filename, workspace=self.brain.artificer.workspace, page=1,\n"
        "                            look_at_image=getattr(self.brain.artificer, \"look_at_image\", None),\n"
        "                        )\n"
        "                if getattr(self.brain, \"coder\", None) is not None:\n"
        "                    result = self.brain.coder.read_code(filename)\n",
        "dream",
    )


def _patch_app(text: str) -> str:
    return _once(
        text,
        "    app.register_blueprint(_wren_image_button.blueprint(\n"
        "        CONFIG.web.port,\n"
        "        lambda: getattr(getattr(brain, \"artificer\", None), \"_comfy_tool\", None)))\n",
        "    app.register_blueprint(_wren_image_button.blueprint(\n"
        "        CONFIG.web.port,\n"
        "        lambda: getattr(getattr(brain, \"artificer\", None), \"_comfy_tool\", None)))\n"
        "if os.environ.get(\"ASTRA_FILE_INBOX_UPLOAD\", \"0\").strip() == \"1\":\n"
        "    import file_tools as _file_tools\n"
        "    app.register_blueprint(_file_tools.blueprint(CONFIG.web.port))\n",
        "app",
    )


def _patch_html(text: str) -> str:
    return _once(
        text,
        '<script src="/static/js/astra_image_button.js"></script><!-- ASTRA_WEB_IMAGE_BUTTON: inert unless the switch is on -->\n',
        '<script src="/static/js/astra_image_button.js"></script><!-- ASTRA_WEB_IMAGE_BUTTON: inert unless the switch is on -->\n'
        '    <script src="/static/js/astra_file_button.js"></script><!-- ASTRA_FILE_INBOX_UPLOAD: inert unless the switch is on -->\n',
        "html",
    )


PATCHERS = {
    "daily_tools.py": _patch_daily,
    "memory_agent.py": _patch_memory,
    "astra_discord.py": _patch_discord,
    "dream_exec.py": _patch_dream,
    "app.py": _patch_app,
    "templates/index.html": _patch_html,
}


def apply(out: Path) -> dict[str, object]:
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    for name, patcher in PATCHERS.items():
        data = (LIVE / name).read_bytes()
        digest = _sha(data)
        expected = PACK_HASHES[name]
        if digest != expected:
            raise SystemExit(f"pack hash mismatch for {name}: {digest} != {expected}")
        pre = out / "preimage" / name
        pre.parent.mkdir(parents=True, exist_ok=True)
        pre.write_bytes(data)
        text = patcher(data.decode("utf-8"))
        if name.endswith(".py"):
            ast.parse(text)
        blob = text.encode("utf-8")
        patched = out / "patched" / name
        patched.parent.mkdir(parents=True, exist_ok=True)
        patched.write_bytes(blob)
        files[name] = {
            "preimage_sha256": digest,
            "target_sha256": _sha(blob),
            "in_fileread_pack": True,
            "pack_sha256": expected,
        }
    manifest = {
        "package": "file-read",
        "applied": False,
        "switches_default": "off",
        "libs": {"pypdf": "7.0.0", "python-docx": "1.2.0"},
        "files": files,
    }
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        raise SystemExit("usage: apply_file_read.py OUT_DIR")
    apply(Path(argv[0]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
