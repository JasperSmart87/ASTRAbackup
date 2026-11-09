"""File download and reading. Inherited ASTRA_* values are cleared first."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / "vendor" / "live"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(LIVE))

import file_tools  # noqa: E402
import jurist_evidence  # noqa: E402
from integrate.apply_file_read import apply  # noqa: E402


class _Response:
    def __init__(self, body=b"", status=200, redirect=False, location="", content_type="application/pdf"):
        self._body = body
        self.status_code = status
        self.is_redirect = redirect
        self.headers = {"Content-Type": content_type}
        if location:
            self.headers["Location"] = location

    def iter_content(self, _size):
        view = memoryview(self._body)
        step = 8192
        for start in range(0, len(self._body), step):
            yield bytes(view[start:start + step])

    def close(self):
        return None


class _Session:
    def __init__(self, routes):
        self.routes = routes
        self.calls = []
        self.trust_env = True

    def get(self, url, **_kwargs):
        self.calls.append(url)
        if url not in self.routes:
            raise AssertionError(url)
        return self.routes[url]

    def close(self):
        return None


def _bounded(fetch, url, timeout):
    try:
        return fetch(url, timeout=timeout)
    except Exception as exc:
        return {"status": "fetch_failed", "error": str(exc)[:180]}


def _pdf(pages):
    objects = []
    kids = []
    font_id = 3 + len(pages) * 2
    for index, line in enumerate(pages):
        content = f"BT /F1 18 Tf 20 100 Td ({line}) Tj ET".encode("ascii")
        content_id = 3 + index * 2
        page_id = content_id + 1
        kids.append(f"{page_id} 0 R")
        objects.append((content_id, b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream"))
        objects.append((page_id, (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 200] /Contents {content_id} 0 R "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> >>"
        ).encode("ascii")))
    objects.insert(0, (2, f"<< /Type /Pages /Count {len(pages)} /Kids [{' '.join(kids)}] >>".encode("ascii")))
    objects.insert(0, (1, b"<< /Type /Catalog /Pages 2 0 R >>"))
    objects.append((font_id, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"))
    blob = bytearray(b"%PDF-1.4\n")
    offsets = {}
    for number, body in objects:
        offsets[number] = len(blob)
        blob += f"{number} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
    xref = len(blob)
    blob += f"xref\n0 {len(objects)+1}\n".encode("ascii")
    blob += b"0000000000 65535 f \n"
    for number in range(1, len(objects) + 1):
        blob += f"{offsets[number]:010d} 00000 n \n".encode("ascii")
    blob += f"trailer << /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode("ascii")
    return bytes(blob)


class _Author:
    def __init__(self, name="Jaspie", ident=7):
        self.display_name = name
        self.id = ident


class _Attachment:
    def __init__(self, name, data, content_type="application/pdf", voice=False, size=None):
        self.filename = name
        self._data = data
        self.content_type = content_type
        self.voice = voice
        self.size = len(data) if size is None else size
        self.downloaded = False
        self.waveform = b"wave" if voice else None
        self.duration = 3 if voice else None

    async def read(self):
        self.downloaded = True
        return self._data

    def is_voice_message(self):
        return self.voice


class _Message:
    def __init__(self, attachments, content=""):
        self.attachments = attachments
        self.content = content
        self.author = _Author()


class FileReadTests(unittest.TestCase):
    def setUp(self):
        self._saved = {key: os.environ.get(key) for key in list(os.environ) if key.startswith("ASTRA_")}
        for key in self._saved:
            os.environ.pop(key, None)
        self.workspace = tempfile.mkdtemp(prefix="file-read-")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.workspace, ignore_errors=True))
        self.out = Path(tempfile.mkdtemp(prefix="file-apply-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.out, ignore_errors=True))
        self.manifest = apply(self.out)

    def tearDown(self):
        for key in list(os.environ):
            if key.startswith("ASTRA_"):
                os.environ.pop(key, None)
        for key, value in self._saved.items():
            if value is not None:
                os.environ[key] = value

    def test_private_targets_and_redirects_are_refused(self):
        os.environ["ASTRA_FILE_FETCH"] = "1"
        session = _Session({})
        for url in (
            "http://127.0.0.1/secret.pdf",
            "http://localhost/secret.pdf",
            "http://10.1.2.3/secret.pdf",
            "http://192.168.1.9/secret.pdf",
            "http://169.254.169.254/latest/meta-data",
        ):
            result = file_tools.fetch_file(
                url, workspace=self.workspace, public_url=jurist_evidence._public_url,
                session=session, bounded_fetch=_bounded,
            )
            self.assertFalse(result.get("saved"), url)
        self.assertEqual(session.calls, [])
        self.assertEqual(list(Path(self.workspace).rglob("*")), [])
        public = "http://8.8.8.8/paper.pdf"
        session.routes[public] = _Response(redirect=True, location="http://127.0.0.1/secret.pdf")
        result = file_tools.fetch_file(
            public, workspace=self.workspace, public_url=jurist_evidence._public_url,
            session=session, bounded_fetch=_bounded,
        )
        self.assertFalse(result.get("saved"))
        self.assertFalse(any(Path(self.workspace).rglob("*.pdf")))

    def test_oversize_and_wrong_type_leave_nothing(self):
        os.environ["ASTRA_FILE_FETCH"] = "1"
        self.assertEqual(file_tools.MAX_FILE_BYTES, 25 * 1024 * 1024)
        original = file_tools.MAX_FILE_BYTES
        file_tools.MAX_FILE_BYTES = 32
        try:
            url = "http://8.8.8.8/big.pdf"
            session = _Session({url: _Response(b"%PDF" + b"x" * 64)})
            result = file_tools.fetch_file(
                url, workspace=self.workspace, public_url=jurist_evidence._public_url,
                session=session, bounded_fetch=_bounded,
            )
            self.assertFalse(result.get("saved"))
            self.assertFalse(list(Path(self.workspace).rglob("*.partial")))
            self.assertFalse(list(Path(self.workspace).rglob("*.pdf")))
            exe = "http://1.1.1.1/tool.exe"
            session.routes[exe] = _Response(b"MZ" + b"\x00" * 20, content_type="application/octet-stream")
            refused = file_tools.fetch_file(
                exe, workspace=self.workspace, public_url=jurist_evidence._public_url,
                session=session, bounded_fetch=_bounded,
            )
            self.assertFalse(refused.get("saved"))
            self.assertIn("not", refused["fact"])
        finally:
            file_tools.MAX_FILE_BYTES = original

    def test_traversal_and_paging(self):
        os.environ["ASTRA_FILE_READ"] = "1"
        with self.assertRaises(ValueError):
            file_tools.read_document("../secret.txt", workspace=self.workspace)
        with self.assertRaises(ValueError):
            file_tools.read_document("/etc/passwd", workspace=self.workspace)
        outside = tempfile.mkdtemp(prefix="outside-file-")
        self.addCleanup(lambda: __import__("shutil").rmtree(outside, ignore_errors=True))
        Path(outside, "secret.txt").write_text("hidden", encoding="utf-8")
        link = Path(self.workspace, "escape")
        linked = False
        try:
            os.symlink(outside, link, target_is_directory=True)
            linked = True
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (1314,) and exc.errno not in (1, 13):
                raise
        if linked:
            with self.assertRaises(ValueError):
                file_tools.read_document("escape/secret.txt", workspace=self.workspace)
            os.unlink(link)
        if os.name == "nt":
            junction = Path(self.workspace, "junction")
            made = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(junction), outside],
                capture_output=True, text=True,
            )
            if made.returncode != 0:
                self.skipTest("junction was not created: " + made.stderr.strip())
            self.addCleanup(lambda: subprocess.run(["cmd", "/c", "rmdir", str(junction)], capture_output=True))
            with self.assertRaises(ValueError):
                file_tools.read_document("junction/secret.txt", workspace=self.workspace)
        pdf = _pdf(["Page one says the river is cold.", "Page two says the hill is quiet."])
        saved = file_tools.save_bytes(
            self.workspace, pdf, original_name="notes.pdf", kind="pdf", who="url", source_url=None,
        )
        first = file_tools.read_document(saved["path"], workspace=self.workspace, page=1)
        second = file_tools.read_document(saved["path"], workspace=self.workspace, page=first["next_page"])
        self.assertIn("river is cold", first["text"])
        self.assertEqual(first["next_page"], 2)
        self.assertIn("hill is quiet", second["text"])
        self.assertIsNone(second["next_page"])
        (self.out / "page1.txt").write_text(first["text"] + "\n", encoding="utf-8")
        from docx import Document
        document = Document()
        document.add_paragraph("alpha " * 1100)
        document.add_paragraph("omega tail")
        docx_path = Path(self.workspace, "long.docx")
        document.save(docx_path)
        data = docx_path.read_bytes()
        docx_path.unlink()
        stored = file_tools.save_bytes(
            self.workspace, data, original_name="long.docx", kind="docx", who="Jasper", source_url=None,
        )
        window = file_tools.read_document(stored["path"], workspace=self.workspace, offset=0)
        self.assertIsNotNone(window["next_offset"])
        more = file_tools.read_document(stored["path"], workspace=self.workspace, offset=window["next_offset"])
        self.assertNotEqual(more["text"], window["text"])
        self.assertTrue(more["text"])

    def test_discord_file_only_message_and_voice_note(self):
        pdf = _pdf(["A short page."])
        attachment = _Attachment("notes.pdf", pdf)
        message = _Message([attachment])
        self.assertEqual(asyncio.run(file_tools.discord_inbox_note(message, self.workspace)), "")
        self.assertFalse(attachment.downloaded)
        os.environ["ASTRA_FILE_INBOX_DISCORD"] = "1"
        note = asyncio.run(file_tools.discord_inbox_note(
            message, self.workspace, write_moment=lambda *args, **kwargs: None,
        ))
        self.assertTrue(attachment.downloaded)
        self.assertIn("notes.pdf", note)
        self.assertIn("sha256=", note)
        self.assertTrue(file_tools.moment_is_factual(note))
        huge = _Attachment("huge.pdf", b"%PDF", size=file_tools.MAX_FILE_BYTES + 1)
        skipped = asyncio.run(file_tools.discord_inbox_note(
            _Message([huge]), self.workspace, write_moment=lambda *args, **kwargs: None,
        ))
        self.assertFalse(huge.downloaded)
        self.assertIn("huge.pdf was not saved", skipped)
        voice = _Message([_Attachment("note.ogg", b"OggS", content_type="audio/ogg", voice=True)])
        self.assertEqual(asyncio.run(file_tools.discord_inbox_note(voice, self.workspace)), "")
        discord = (self.out / "patched" / "astra_discord.py").read_text(encoding="utf-8")
        self.assertIn("ASTRA_FILE_INBOX_DISCORD", discord)

    def test_upload_is_loopback_only(self):
        pdf = _pdf(["Uploaded page."])
        os.environ["ASTRA_FILE_INBOX_UPLOAD"] = "1"
        own = lambda value, port: bool(value) and value.startswith("http://127.0.0.1:%s" % port)
        bad = file_tools.accept_upload(
            origin="https://example.com", referer="http://127.0.0.1:5000/", port=5000,
            data=pdf, name="up.pdf", workspace=self.workspace, remote_addr="127.0.0.1", own_page=own,
        )
        self.assertFalse(bad["saved"])
        remote = file_tools.accept_upload(
            origin="http://127.0.0.1:5000/", referer="", port=5000, data=pdf, name="up.pdf",
            workspace=self.workspace, remote_addr="8.8.8.8", own_page=own,
        )
        self.assertFalse(remote["saved"])
        self.assertFalse(list(Path(self.workspace).rglob("*.pdf")))
        referer_only = file_tools.accept_upload(
            origin="", referer="http://127.0.0.1:5000/", port=5000, data=pdf, name="via-referer.pdf",
            workspace=self.workspace, remote_addr="127.0.0.1", own_page=own,
        )
        self.assertTrue(referer_only["saved"])
        moments = []
        good = file_tools.accept_upload(
            origin="http://127.0.0.1:5000/", referer="", port=5000, data=pdf, name="up.pdf",
            workspace=self.workspace, remote_addr="127.0.0.1", own_page=own,
            write_moment=lambda kind, fact, **kwargs: moments.append((kind, fact)),
        )
        self.assertTrue(good["saved"])
        side = json.loads((Path(self.workspace) / good["sidecar"]).read_text(encoding="utf-8"))
        self.assertEqual(side["who"], "Jasper")
        self.assertEqual(side["sha256"], good["sha256"])
        self.assertEqual(side["source_url"], None)
        self.assertTrue(moments)
        self.assertTrue(file_tools.moment_is_factual(moments[0][1]))
        self.assertIn("sha256=", moments[0][1])
        off = os.environ.pop("ASTRA_FILE_INBOX_UPLOAD")
        del off
        closed = file_tools.accept_upload(
            origin="http://127.0.0.1:5000/", referer="", port=5000, data=pdf, name="other.pdf",
            workspace=self.workspace, remote_addr="127.0.0.1", own_page=own,
        )
        self.assertFalse(closed["saved"])

    def test_switches_off_add_no_tools(self):
        self.assertEqual(file_tools.tool_schemas(), [])
        self.assertFalse(file_tools.wants_files("please fetch https://example.com/a.pdf"))
        fetched = file_tools.fetch_file("http://8.8.8.8/a.pdf", workspace=self.workspace, session=_Session({}))
        self.assertFalse(fetched.get("saved"))
        self.assertEqual(fetched["fact"], "file fetch is off")

    def test_docx_zip_html_drop_and_workspace(self):
        import io
        import zipfile
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("readme.txt", "not a document")
        self.assertEqual(file_tools.sniff(buffer.getvalue(), "looks.docx", ""), "")
        html = "<html><script>secret()</script><p>Visible paragraph.</p></html>"
        os.environ["ASTRA_FILE_READ"] = "1"
        saved = file_tools.save_bytes(
            self.workspace, html.encode("utf-8"), original_name="page.html", kind="html",
            who="url", source_url=None,
        )
        shown = file_tools.read_document(saved["path"], workspace=self.workspace)
        self.assertIn("Visible paragraph", shown["text"])
        self.assertNotIn("secret", shown["text"])
        text = file_tools.read_document_text(saved["path"], workspace=self.workspace)
        self.assertIsInstance(text, str)
        self.assertIn("Visible paragraph", text)
        os.environ["ASTRA_FILE_INBOX_UPLOAD"] = "1"
        drop = tempfile.mkdtemp(prefix="drop-")
        self.addCleanup(lambda: __import__("shutil").rmtree(drop, ignore_errors=True))
        Path(drop, "big.txt").write_text("x" * 40, encoding="utf-8")
        original = file_tools.MAX_FILE_BYTES
        file_tools.MAX_FILE_BYTES = 8
        try:
            self.assertEqual(file_tools.copy_drop(drop, self.workspace), [])
        finally:
            file_tools.MAX_FILE_BYTES = original
        Path(drop, "big.txt").unlink()
        Path(drop, "note.txt").write_text("hello drop", encoding="utf-8")
        copied = file_tools.copy_drop(drop, self.workspace)
        self.assertEqual([row["path"].endswith("note.txt") for row in copied], [True])
        who = [row["who"] for row in file_tools.list_inbox(self.workspace)["entries"]]
        self.assertIn("inbox_drop", who)

        class _Missing:
            CONFIG = type("C", (), {"project": type("P", (), {"workspace": "/no/such/astra_workspace"})()})()

        with self.assertRaises(ValueError):
            file_tools.workspace_dir(brain=object(), config_module=_Missing)
        discord = (self.out / "patched" / "astra_discord.py").read_text(encoding="utf-8")
        self.assertNotIn("getcwd", discord)
        self.assertIn("workspace_dir()", discord)
        dream = (self.out / "patched" / "dream_exec.py").read_text(encoding="utf-8")
        self.assertIn("read_document_text", dream)


if __name__ == "__main__":
    unittest.main()
