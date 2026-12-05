"""Anchored repairs. Does not touch a live tree unless called with --patch.

Inline imports of live_gaps stay inside the patched functions because those
modules already import each other.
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
JURIST = "11af5304089b24ea4d0c1595384fb5a1aed00670618b27e9c3d90a3dc90b45e7"
URL_PREFIX = "835f2269"
AGENDA_LIVE = "8b9431aca6b1f99644e41a1c92e2ca1583c6dbc2fa493ba6efe3b8c69a084785"
REVIEW_LIVE = "0db4d5fe1f55d13eaecf680abbb459c08448da79ecc6f42dc493edc79e7da919"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _once(text: str, old: str, new: str, label: str) -> str:
    if old not in text:
        raise SystemExit(f"patch anchor missing: {label}")
    if text.count(old) != 1:
        raise SystemExit(f"patch anchor not unique: {label}")
    return text.replace(old, new, 1)


def _patch_url(text: str) -> str:
    return _once(
        text,
        "os.environ.get('ASTRA_FILE_URL_FETCH'",
        "__import__('os').environ.get('ASTRA_FILE_URL_FETCH'",
        "url os",
    )


def _patch_jurist(text: str) -> str:
    text = _once(
        text,
        "_CHROME_TAGS = ('nav', 'header', 'footer', 'aside')\n",
        "_CHROME_TAGS = ('nav', 'header', 'footer', 'aside')\n"
        "_DOC_HREF = re.compile(r\"\\.(?:pdf|docx)\\b|/(?:pdf|abs)/\\d{4}\\.\\d{4,5}\", re.I)\n",
        "doc href",
    )
    text = _once(
        text,
        "        self.links = []\n"
        "        self.images = []\n",
        "        self.links = []\n"
        "        self.images = []\n"
        "        self._link_href = None\n",
        "link slot",
    )
    text = _once(
        text,
        "            if href and len(self.links) < 60:\n"
        "                self.links.append(href)\n",
        "            if href and len(self.links) < 60:\n"
        "                self.links.append(href)\n"
        "                self._link_href = href\n",
        "link href",
    )
    return _once(
        text,
        "    def handle_endtag(self, tag):\n"
        "        if tag in self.hidden:\n",
        "    def handle_endtag(self, tag):\n"
        "        if tag == 'a' and self._link_href:\n"
        "            if os.environ.get('ASTRA_FILE_LINK_TEXT', '0').strip() == '1' and _DOC_HREF.search(self._link_href):\n"
        "                note = '-> ' + self._link_href\n"
        "                self.parts.append(note)\n"
        "                if not self.chrome:\n"
        "                    self.content_parts.append(note)\n"
        "            self._link_href = None\n"
        "        if tag in self.hidden:\n",
        "link text",
    )


def _patch_memory(text: str) -> str:
    text = _once(
        text,
        "    if re.search(r'\\b(?:look at|see|inspect|describe)\\s+(?:my|our|the)\\s+(?:face|expression|clothes|shirt|room)\\b|\\b(?:use|check|look through)\\s+(?:the |your )?camera\\b', text, re.I):\n"
        "        return True\n"
        "    # ASTRA_SEE_WORDING_OFFERS_CAMERA (default on, 2026-10-13): 'Can you see me? The old silver key in front of\n",
        "    if re.search(r'\\b(?:look at|see|inspect|describe)\\s+(?:my|our|the)\\s+(?:face|expression|clothes|shirt|room)\\b|\\b(?:use|check|look through)\\s+(?:the |your )?camera\\b', text, re.I):\n"
        "        return True\n"
        "    if __import__('os').environ.get('ASTRA_CAMERA_SKIP_PAGE', '0').strip() == '1':\n"
        "        import live_gaps as _lg_cam\n"
        "        if _lg_cam.page_not_camera(text):\n"
        "            return False\n"
        "    # ASTRA_SEE_WORDING_OFFERS_CAMERA (default on, 2026-10-13): 'Can you see me? The old silver key in front of\n",
        "camera skip",
    )
    return _once(
        text,
        "            current_tools = base_schema + active_daily + ([SELECT_TOOLS] if daily else [])\n",
        "            if (__import__('os').environ.get('ASTRA_FILE_RESULT_OFFER', '0').strip() == '1'\n"
        "                    and 'files' in TOOL_GROUPS and daily):\n"
        "                import live_gaps as _lg_offer\n"
        "                if any(_lg_offer.result_has_document(r) for r in receipts):\n"
        "                    _offer = set(TOOL_GROUPS['files'])\n"
        "                    _have = {t['function']['name'] for t in active_daily}\n"
        "                    active_daily = list(active_daily) + [\n"
        "                        t for t in daily['schema']\n"
        "                        if t['function']['name'] in _offer and t['function']['name'] not in _have]\n"
        "            current_tools = base_schema + active_daily + ([SELECT_TOOLS] if daily else [])\n",
        "result offer",
    )


def patch_text(name: str, text: str) -> str:
    if name == "url_tools.py":
        return _patch_url(text)
    if name == "jurist_evidence.py":
        return _patch_jurist(text)
    if name == "memory_agent.py":
        return _patch_memory(text)
    raise SystemExit(f"{name} is not patched from a live anchor")


def _memory_live() -> str:
    sys.path.insert(0, str(REPO / "staging" / "file_follow"))
    from integrate.apply_file_follow import _patch_memory as follow_patch

    source = (REPO / "staging" / "file_follow" / "vendor" / "memory_agent_arrival.py").read_text(encoding="utf-8")
    text = follow_patch(source)
    digest = _sha(text.encode("utf-8"))
    if digest != MEMORY:
        raise SystemExit(f"memory preimage drifted: {digest}")
    return text


def apply(out: Path) -> dict[str, object]:
    out.mkdir(parents=True, exist_ok=True)
    module = (ROOT / "live_gaps.py").read_bytes()
    ast.parse(module.decode("utf-8"))
    (out / "patched").mkdir(parents=True, exist_ok=True)
    (out / "patched" / "live_gaps.py").write_bytes(module)
    url = _patch_url((ROOT / "vendor" / "url_tools_broken.py").read_text(encoding="utf-8"))
    ast.parse(url)
    (out / "patched" / "url_tools.py").write_text(url, encoding="utf-8")
    jurist_src = (ROOT / "vendor" / "jurist_evidence.py").read_bytes()
    if _sha(jurist_src) != JURIST:
        raise SystemExit("vendored jurist preimage mismatch")
    jurist = _patch_jurist(jurist_src.decode("utf-8").replace("\r\n", "\n"))
    ast.parse(jurist)
    (out / "patched" / "jurist_evidence.py").write_text(jurist, encoding="utf-8")
    memory = _patch_memory(_memory_live())
    ast.parse(memory)
    files = {
        "live_gaps.py": {
            "preimage_sha256": LIVE_GAPS,
            "target_sha256": _sha(module),
            "patched": True,
        },
        "url_tools.py": {
            "live_prefix": URL_PREFIX,
            "patched": True,
            "note": (
                "Live hash prefix 835f2269. The full hash is not in this checkout. "
                "The repair replaces os.environ.get('ASTRA_FILE_URL_FETCH' with __import__('os'), "
                "because that line runs only when status is not read."
            ),
        },
        "jurist_evidence.py": {
            "preimage_sha256": JURIST,
            "target_sha256": _sha(jurist.encode("utf-8")),
            "patched": True,
            "note": "Branch copy from the file-read pack. Not confirmed on the machine. A mismatch aborts.",
        },
        "memory_agent.py": {
            "preimage_sha256": MEMORY,
            "target_sha256": _sha(memory.encode("utf-8")),
            "patched": True,
        },
        "file_tools.py": {"preimage_sha256": FILE_TOOLS, "patched": False},
        "file_arrival.py": {"preimage_sha256": FILE_ARRIVAL, "patched": False},
        "activity_review.py": {
            "live_sha256": REVIEW_LIVE,
            "patched": False,
            "note": "Live file is not in this checkout. Not patched. The branch copy is 2a373623.",
        },
        "daily_agenda.py": {
            "live_sha256": AGENDA_LIVE,
            "patched": False,
            "note": "Live file is not in this checkout. Not patched. The branch copy is 8116bee2.",
        },
    }
    manifest = {
        "package": "live-fixes",
        "applied": False,
        "switches_default": "off",
        "switches": [
            "ASTRA_FILE_INTENT_WIDE",
            "ASTRA_FILE_RESULT_OFFER",
            "ASTRA_FILE_LINK_TEXT",
            "ASTRA_CAMERA_SKIP_PAGE",
        ],
        "unconditional": "The url_tools os repair has no switch.",
        "files": files,
    }
    text = json.dumps(manifest, indent=2) + "\n"
    (out / "MANIFEST.json").write_text(text, encoding="utf-8")
    (ROOT / "MANIFEST.json").write_text(text, encoding="utf-8")
    return manifest


def patch_live_file(path: Path, manifest: dict) -> dict[str, str]:
    name = path.name
    row = manifest["files"].get(name)
    if not row or not row.get("patched"):
        raise SystemExit(f"{name} is not patched from a live anchor")
    data = path.read_bytes()
    digest = _sha(data)
    if row.get("live_prefix"):
        if not digest.startswith(str(row["live_prefix"])):
            raise SystemExit(f"preimage mismatch for {name}: {digest}")
    elif digest != row.get("preimage_sha256"):
        raise SystemExit(f"preimage mismatch for {name}: {digest}")
    crlf = b"\r\n" in data
    patched = patch_text(name, data.decode("utf-8").replace("\r\n", "\n"))
    ast.parse(patched)
    blob = patched.replace("\n", "\r\n").encode("utf-8") if crlf else patched.encode("utf-8")
    path.write_bytes(blob)
    return {"preimage_sha256": digest, "target_sha256": _sha(blob)}


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "--patch":
        manifest_path = Path(argv[2]) if len(argv) == 3 else ROOT / "MANIFEST.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        result = patch_live_file(Path(argv[1]), manifest)
        print(result["preimage_sha256"])
        print(result["target_sha256"])
        return 0
    if len(argv) != 1:
        raise SystemExit("usage: apply_live_fixes.py OUT_DIR | apply_live_fixes.py --patch LIVE_FILE [MANIFEST]")
    apply(Path(argv[0]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
