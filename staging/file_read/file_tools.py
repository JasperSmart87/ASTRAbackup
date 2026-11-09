"""Download a public file, or accept one she is given, and read it a page at a time.

Fetch uses jurist_evidence._public_url and _bounded_fetch. Workspace reads use
the same containment rules as Artificer._secure_path. Images go through
look_at_image. Switches default off.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urljoin

FETCH = "ASTRA_FILE_FETCH"
READ = "ASTRA_FILE_READ"
DISCORD = "ASTRA_FILE_INBOX_DISCORD"
UPLOAD = "ASTRA_FILE_INBOX_UPLOAD"

MAX_FILE_BYTES = 25 * 1024 * 1024
FETCH_SECONDS = 60
PAGE_CHARS = 6000
MAX_HOPS = 4

_ALLOWED = {
    "pdf", "docx", "txt", "md", "csv", "json", "html", "htm",
    "png", "jpg", "jpeg", "webp", "gif",
}
_TEXT = {"txt", "md", "csv", "json", "html", "htm"}
_IMAGES = {"png", "jpg", "jpeg", "webp", "gif"}
_EXT = {
    "pdf": "pdf", "docx": "docx", "txt": "txt", "md": "md", "csv": "csv",
    "json": "json", "html": "html", "htm": "htm", "png": "png", "jpg": "jpg",
    "jpeg": "jpeg", "webp": "webp", "gif": "gif",
}
_MIME = {
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "text/plain": "txt",
    "text/markdown": "md",
    "text/csv": "csv",
    "application/json": "json",
    "text/html": "html",
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
}


def on(name: str) -> bool:
    return os.environ.get(name, "0").strip() == "1"


def intake_on() -> bool:
    return on(FETCH) or on(READ) or on(DISCORD) or on(UPLOAD)


def sniff(data: bytes, name: str = "", content_type: str = "") -> str:
    """Type from magic bytes, then the filename, then Content-Type."""
    head = bytes(data[:16])
    if head.startswith(b"%PDF"):
        kind = "pdf"
    elif head.startswith(b"\x89PNG\r\n\x1a\n"):
        kind = "png"
    elif head.startswith(b"\xff\xd8\xff"):
        kind = "jpg"
    elif head.startswith(b"GIF87a") or head.startswith(b"GIF89a"):
        kind = "gif"
    elif head.startswith(b"RIFF") and data[8:12] == b"WEBP":
        kind = "webp"
    elif head.startswith(b"PK\x03\x04"):
        kind = "docx" if _looks_like_docx(data, name, content_type) else ""
    elif head.startswith(b"MZ"):
        kind = ""
    else:
        kind = ""
    if not kind:
        suffix = Path(name).suffix.lower().lstrip(".")
        kind = _EXT.get(suffix, "")
        if kind == "docx" and head.startswith(b"MZ"):
            kind = ""
        if kind in _TEXT or kind in {"html", "htm"}:
            if b"\x00" in data[:800]:
                kind = ""
    if not kind:
        mime = content_type.split(";")[0].strip().lower()
        kind = _MIME.get(mime, "")
    return kind if kind in _ALLOWED else ""


def _looks_like_docx(data: bytes, name: str, content_type: str) -> bool:
    suffix = Path(name).suffix.lower()
    mime = content_type.split(";")[0].strip().lower()
    if suffix == ".docx" or "wordprocessingml" in mime:
        return b"word/" in data[:8000] or suffix == ".docx"
    return b"[Content_Types].xml" in data[:4000] and b"word/" in data[:8000]


def _clean_name(name: str) -> str:
    base = os.path.basename(str(name or "file").replace("\\", "/"))
    stem, dot, ext = base.rpartition(".")
    if not dot:
        stem, ext = base, ""
    def _keep(text: str) -> str:
        return "".join(ch for ch in text if ch.isalnum() or ch in (" ", ".", "-", "_")).strip()
    stem = _keep(stem) or "file"
    ext = _keep(ext).lower()
    return f"{stem}.{ext}" if ext else stem


def resolve_path(workspace: str, filename: str) -> tuple[str, str]:
    """Artificer._secure_path's rules: relative, no .., realpath stays inside."""
    safe = os.path.normpath(str(filename or "")).replace("\\", "/")
    if os.path.isabs(safe) or os.path.isabs(str(filename or "")):
        raise ValueError("Absolute paths are not allowed.")
    if ".." in safe.split("/"):
        raise ValueError("Path traversal detected.")
    parts = []
    for part in safe.split("/"):
        cleaned = "".join(ch for ch in part if ch.isalnum() or ch in (" ", ".", "-", "_")).rstrip()
        if cleaned:
            parts.append(cleaned)
    root_name = os.path.basename(str(workspace).rstrip("/\\"))
    if parts and parts[0] == root_name:
        parts = parts[1:]
    full = os.path.join(workspace, *parts) if parts else workspace
    try:
        root_real = os.path.normcase(os.path.realpath(workspace))
        full_real = os.path.normcase(os.path.realpath(full))
    except OSError as exc:
        raise ValueError("Path could not be resolved safely.") from exc
    if full_real != root_real and not full_real.startswith(root_real + os.sep):
        raise ValueError("Path escapes the workspace.")
    return full, "/".join(parts)


def _inbox_dir(workspace: str, when: datetime) -> str:
    folder = os.path.join(workspace, "inbox", when.strftime("%Y%m%d"))
    os.makedirs(folder, exist_ok=True)
    return folder


def save_bytes(
    workspace: str,
    data: bytes,
    *,
    original_name: str,
    kind: str,
    who: str,
    source_url: str | None,
    when: datetime | None = None,
    write_moment: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    if kind not in _ALLOWED:
        raise ValueError(f"{original_name or 'file'} is not a type that can be saved.")
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("The file is larger than the save limit.")
    moment = when or datetime.now().astimezone()
    folder = _inbox_dir(workspace, moment)
    name = _clean_name(original_name if "." in original_name else f"{original_name}.{kind}")
    stem, dot, ext = name.rpartition(".")
    candidate = name
    path = os.path.join(folder, candidate)
    suffix = 2
    while os.path.exists(path):
        candidate = f"{stem}-{suffix}.{ext}" if dot else f"{name}-{suffix}"
        path = os.path.join(folder, candidate)
        suffix += 1
    partial = path + ".partial"
    try:
        with open(partial, "wb") as handle:
            handle.write(data)
        os.replace(partial, path)
    except Exception:
        if os.path.exists(partial):
            os.remove(partial)
        raise
    digest = hashlib.sha256(data).hexdigest()
    relative = os.path.relpath(path, workspace).replace("\\", "/")
    side_name = (candidate.rpartition(".")[0] if "." in candidate else candidate) + ".json"
    side_path = os.path.join(folder, side_name)
    sidecar = {
        "source_url": source_url,
        "sha256": digest,
        "type": kind,
        "bytes": len(data),
        "saved_at": moment.isoformat(timespec="seconds"),
        "who": who,
        "original_name": original_name,
        "workspace_path": relative,
    }
    with open(side_path, "w", encoding="utf-8") as handle:
        json.dump(sidecar, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    fact = (
        f"saved {candidate} type={kind} bytes={len(data)} sha256={digest} "
        f"from {who} path={relative}"
    )
    if write_moment is not None:
        write_moment("note", fact, numbers=[digest, str(len(data))], name=candidate)
    return {
        "path": relative,
        "sha256": digest,
        "type": kind,
        "bytes": len(data),
        "sidecar": os.path.relpath(side_path, workspace).replace("\\", "/"),
        "next": {"tool": "read_document", "path": relative, "page": 1},
        "fact": fact,
    }


def _stream_get(session: Any, url: str, public_url: Callable[[str], str], deadline: float) -> tuple[bytes, str, str]:
    import time
    current = url
    for _hop in range(MAX_HOPS):
        current = public_url(current)
        response = session.get(
            current, timeout=max(0.1, deadline - time.monotonic()),
            stream=True, allow_redirects=False, headers={"User-Agent": "ASTRA-Research/1.0"},
        )
        try:
            if getattr(response, "is_redirect", False):
                current = urljoin(current, response.headers.get("Location", ""))
                continue
            status = int(getattr(response, "status_code", 0))
            if status != 200:
                raise ValueError(f"The server answered {status}.")
            content_type = str(response.headers.get("Content-Type", ""))
            body = bytearray()
            for chunk in response.iter_content(8192):
                if not chunk:
                    continue
                if time.monotonic() >= deadline:
                    raise TimeoutError("File fetch deadline exceeded")
                body.extend(chunk)
                if len(body) > MAX_FILE_BYTES:
                    raise ValueError("The file is larger than the save limit.")
            return bytes(body), current, content_type
        finally:
            close = getattr(response, "close", None)
            if close:
                close()
    raise ValueError("Source exceeded redirect limit")


def fetch_file(
    url: str,
    *,
    workspace: str,
    public_url: Callable[[str], str] | None = None,
    session: Any = None,
    bounded_fetch: Callable[..., Any] | None = None,
    who: str = "url",
    write_moment: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    if not on(FETCH):
        return {"saved": False, "fact": "file fetch is off"}
    import time
    if public_url is None:
        import jurist_evidence
        public_url = jurist_evidence._public_url
    owns_session = session is None
    if owns_session:
        import requests
        session = requests.Session()
        session.trust_env = False

    def _run(target: str, timeout: float = FETCH_SECONDS) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        data, final, content_type = _stream_get(session, target, public_url, deadline)
        kind = sniff(data, final, content_type)
        if not kind:
            return {"saved": False, "fact": "The file type is not one that can be saved.", "type": ""}
        name = os.path.basename(final.split("?", 1)[0]) or f"download.{kind}"
        saved = save_bytes(
            workspace, data, original_name=name, kind=kind, who=who,
            source_url=final, write_moment=write_moment,
        )
        saved["saved"] = True
        return saved

    try:
        if bounded_fetch is None:
            import jurist_evidence
            bounded_fetch = jurist_evidence._bounded_fetch
        result = bounded_fetch(_run, url, FETCH_SECONDS)
    finally:
        if owns_session:
            session.close()
    if not isinstance(result, dict):
        return {"saved": False, "fact": "The file was not saved."}
    if result.get("status") in {"timeout", "fetch_failed"}:
        return {"saved": False, "fact": str(result.get("error") or result.get("status"))}
    return result


def _pdf_page(path: str, page: int) -> dict[str, Any]:
    from pypdf import PdfReader
    reader = PdfReader(path)
    total = len(reader.pages)
    if page < 1 or page > total:
        raise ValueError(f"Page {page} is outside 1..{total}.")
    text = reader.pages[page - 1].extract_text() or ""
    if not text.strip():
        text = "This page has no extractable text."
    return {
        "page": page,
        "next_page": page + 1 if page < total else None,
        "text": text,
        "total_pages": total,
    }


def _docx_window(path: str, offset: int) -> dict[str, Any]:
    from docx import Document
    parts = [paragraph.text for paragraph in Document(path).paragraphs]
    text = "\n".join(parts)
    window = text[offset:offset + PAGE_CHARS]
    nxt = offset + PAGE_CHARS if offset + PAGE_CHARS < len(text) else None
    return {"offset": offset, "next_offset": nxt, "text": window, "total_chars": len(text)}


def _text_window(path: str, offset: int) -> dict[str, Any]:
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    window = text[offset:offset + PAGE_CHARS]
    nxt = offset + PAGE_CHARS if offset + PAGE_CHARS < len(text) else None
    return {"offset": offset, "next_offset": nxt, "text": window, "total_chars": len(text)}


def read_document(
    path: str,
    *,
    workspace: str,
    page: int = 1,
    offset: int = 0,
    look_at_image: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    if not on(READ):
        return {"read": False, "fact": "file read is off"}
    full, relative = resolve_path(workspace, path)
    if not os.path.isfile(full):
        raise ValueError("The path is not a file in the workspace.")
    data = Path(full).read_bytes()
    kind = sniff(data, relative, "")
    if not kind:
        raise ValueError("The file type is not one that can be read.")
    digest = hashlib.sha256(data).hexdigest()
    body: dict[str, Any]
    if kind == "pdf":
        body = _pdf_page(full, int(page or 1))
    elif kind == "docx":
        body = _docx_window(full, int(offset or 0))
    elif kind in _IMAGES:
        if look_at_image is None:
            raise ValueError("Image reading needs look_at_image.")
        seen = look_at_image(relative)
        body = {"description": seen if isinstance(seen, str) else str(seen), "page": 1, "next_page": None}
    else:
        body = _text_window(full, int(offset or 0))
    return {"path": relative, "type": kind, "sha256": digest, "read": True, **body}


def list_inbox(workspace: str, *, offset: int = 0, limit: int = 20) -> dict[str, Any]:
    if not intake_on():
        return {"entries": [], "next_offset": None}
    rows = []
    root = os.path.join(workspace, "inbox")
    if os.path.isdir(root):
        for dirpath, _dirs, files in os.walk(root):
            for name in files:
                if not name.endswith(".json"):
                    continue
                try:
                    row = json.loads(Path(os.path.join(dirpath, name)).read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if isinstance(row, dict) and row.get("sha256"):
                    rows.append(row)
    rows.sort(key=lambda row: str(row.get("saved_at") or ""))
    page = rows[offset:offset + limit]
    nxt = offset + limit if offset + limit < len(rows) else None
    return {"entries": page, "next_offset": nxt, "total": len(rows)}


def paged_read_wanted(path: str) -> bool:
    suffix = Path(str(path or "")).suffix.lower().lstrip(".")
    relative = str(path or "").replace("\\", "/").lstrip("/")
    return suffix in {"pdf", "docx"} or suffix in _IMAGES or relative.startswith("inbox/")


def discord_inbox_note(message: Any, workspace: str, *, write_moment: Callable[..., Any] | None = None) -> str:
    """Facts for a file-bearing Discord message. Empty when there is nothing new to keep."""
    if not on(DISCORD):
        return ""
    import voice_notes
    voice = voice_notes.voice_attachment(message)
    attachments = list(getattr(message, "attachments", None) or [])
    if voice is not None and all(att is voice for att in attachments):
        return ""
    author = getattr(message, "author", None)
    who = str(getattr(author, "display_name", None) or getattr(author, "name", None) or getattr(author, "id", "discord"))
    notes = []
    for attachment in attachments:
        if attachment is voice:
            continue
        name = str(getattr(attachment, "filename", "") or "file")
        data = b""
        read = getattr(attachment, "read_bytes", None)
        if callable(read):
            data = bytes(read())
        kind = sniff(data, name, str(getattr(attachment, "content_type", "") or ""))
        if not data or not kind or len(data) > MAX_FILE_BYTES:
            notes.append(f"{name} was not saved.")
            continue
        saved = save_bytes(
            workspace, data, original_name=name, kind=kind, who=who,
            source_url=None, write_moment=write_moment,
        )
        notes.append(saved["fact"])
    return " ".join(notes)[:2000]


def accept_upload(
    *,
    origin: str,
    referer: str,
    port: int,
    data: bytes,
    name: str,
    workspace: str,
    own_page: Callable[[str, int], bool] | None = None,
    write_moment: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    if not on(UPLOAD):
        return {"saved": False, "fact": "upload is off"}
    if own_page is None:
        from wren_image_button import _own_page as own_page
    if not (own_page(origin, port) or own_page(referer, port)):
        return {"saved": False, "fact": "upload is only accepted from the loopback page"}
    kind = sniff(data, name, "")
    if not kind or len(data) > MAX_FILE_BYTES:
        return {"saved": False, "fact": f"{name or 'file'} was not saved."}
    saved = save_bytes(
        workspace, data, original_name=name, kind=kind, who="Jasper",
        source_url=None, write_moment=write_moment,
    )
    saved["saved"] = True
    return saved


def copy_drop(drop: str, workspace: str, *, write_moment: Callable[..., Any] | None = None) -> list[dict[str, Any]]:
    """Copy new allow-listed files from a drop folder. Does not create the folder."""
    if not on(UPLOAD) or not drop or not os.path.isdir(drop):
        return []
    saved = []
    for name in sorted(os.listdir(drop)):
        source = os.path.join(drop, name)
        if not os.path.isfile(source):
            continue
        data = Path(source).read_bytes()
        kind = sniff(data, name, "")
        if not kind or len(data) > MAX_FILE_BYTES:
            continue
        digest = hashlib.sha256(data).hexdigest()
        if _inbox_has_sha(workspace, digest):
            continue
        saved.append(save_bytes(
            workspace, data, original_name=name, kind=kind, who="inbox_drop",
            source_url=None, write_moment=write_moment,
        ))
    return saved


def _inbox_has_sha(workspace: str, digest: str) -> bool:
    root = os.path.join(workspace, "inbox")
    if not os.path.isdir(root):
        return False
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            if not name.endswith(".json"):
                continue
            try:
                row = json.loads(Path(os.path.join(dirpath, name)).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(row, dict) and row.get("sha256") == digest:
                return True
    return False


def wants_files(text: str) -> bool:
    if not intake_on():
        return False
    raw = str(text or "")
    if re.search(r"https?://\S+\.(?:pdf|docx|txt|md|csv|png|jpe?g|webp|gif)\b", raw, re.I):
        return True
    return bool(re.search(r"\b(?:inbox|the file you sent|the pdf|this pdf|this docx)\b", raw, re.I))


def tool_schemas() -> list[dict[str, Any]]:
    rows = []
    if on(FETCH):
        rows.append({
            "type": "function",
            "function": {
                "name": "fetch_file",
                "description": "Download one public file into the workspace inbox and return its path, type, size, and sha256.",
                "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"], "additionalProperties": False},
            },
        })
    if on(READ):
        rows.append({
            "type": "function",
            "function": {
                "name": "read_document",
                "description": "Read one page or one window of a workspace file, including the inbox. Returns the next page when there is more.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "page": {"type": "integer", "minimum": 1},
                        "offset": {"type": "integer", "minimum": 0},
                    },
                    "required": ["path"],
                    "additionalProperties": False,
                },
            },
        })
    if intake_on():
        rows.append({
            "type": "function",
            "function": {
                "name": "list_inbox",
                "description": "List files saved in the workspace inbox.",
                "parameters": {
                    "type": "object",
                    "properties": {"offset": {"type": "integer", "minimum": 0}},
                    "required": [],
                    "additionalProperties": False,
                },
            },
        })
    return rows


def execute(name: str, args: dict[str, Any], brain: Any = None, *, workspace: str = "") -> dict[str, Any]:
    if brain is not None and not workspace:
        artificer = getattr(brain, "artificer", None)
        workspace = str(getattr(artificer, "workspace", "") or "")
    if name == "fetch_file":
        return fetch_file(str(args.get("url") or ""), workspace=workspace)
    if name == "read_document":
        look = None
        artificer = getattr(brain, "artificer", None) if brain is not None else None
        if artificer is not None and callable(getattr(artificer, "look_at_image", None)):
            look = artificer.look_at_image
        return read_document(
            str(args.get("path") or ""), workspace=workspace,
            page=int(args.get("page") or 1), offset=int(args.get("offset") or 0),
            look_at_image=look,
        )
    if name == "list_inbox":
        return list_inbox(workspace, offset=int(args.get("offset") or 0))
    raise ValueError(f"Unknown file tool {name}.")


_CANNED = ("i have a document for you", "you should read", "here is a summary of the whole file")


def blueprint(port: int):
    """Loopback upload route. Imported only when ASTRA_FILE_INBOX_UPLOAD is on."""
    from flask import Blueprint, jsonify, request
    page = Blueprint("file_inbox", __name__)

    @page.route("/api/file_inbox_status")
    def status():
        return jsonify({"on": on(UPLOAD)})

    @page.route("/api/file_upload", methods=["POST"])
    def upload():
        workspace = os.environ.get("ASTRA_WORKSPACE", "")
        uploaded = request.files.get("file")
        data = uploaded.read() if uploaded is not None else b""
        name = uploaded.filename if uploaded is not None else ""
        result = accept_upload(
            origin=request.headers.get("Origin", ""),
            referer=request.headers.get("Referer", ""),
            port=port, data=data, name=name or "", workspace=workspace,
        )
        code = 200 if result.get("saved") else 403
        return jsonify(result), code

    return page


def moment_is_factual(text: str) -> bool:
    low = text.lower()
    return not any(phrase in low for phrase in _CANNED)
