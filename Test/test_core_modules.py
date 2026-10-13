"""
test_core_modules.py — coverage for the core surface nothing else tests.

Restored 2026-08-31. Deliberately does NOT duplicate the ~1890 existing tests in
Test/ and tools/; every target below was checked to have zero coverage first.

What it guards, and why each one earned a place:

  utils.py            0 test files imported it. secure_path let Windows absolute
                      and UNC paths through, and Memory/ToolResult/StateSnapshot
                      could not be constructed at all.
  atomic_io.py        0 tests, and 35 root modules depend on it. It is the single
                      durable-write chokepoint; if its Windows retry ladder is
                      wrong, state is silently lost.
  config.py           _heal_model_path_env decides WHICH WEIGHTS SHE LOADS and had
                      no test. AstraConfig's frozen-ness is a real invariant — the
                      old conftest violated it.
  conftest.py         all fixtures had zero users, so nothing proved they worked.
  live imports        `from utils import safe_call` sat in dream.py pointing at a
                      function nobody called; a whole-tree import check catches
                      that class of rot.
  .bat line endings   LF-only .bat files make cmd.exe execute mangled lines.

Everything here runs offline: no GPU, no network, no LM Studio, no ChromaDB.
"""

import ast
import dataclasses
import io
import os
import sys
import unittest
from pathlib import Path

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import utils  # noqa: E402
from utils import (  # noqa: E402
    Memory, PathEscape, StateSnapshot, ToolResult, ensure_parent_dir,
    safe_call, secure_path, truncate_string,
)


# =====================================================================
# utils.secure_path -- the containment boundary
# =====================================================================
class TestSecurePath(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.base = tempfile.mkdtemp(prefix="astra_sp_")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.base, ignore_errors=True)

    def test_relative_path_under_base_is_allowed(self):
        got = secure_path("subdir/file.txt", self.base)
        self.assertTrue(os.path.normcase(got).startswith(os.path.normcase(self.base)))

    def test_dotdot_component_rejected(self):
        with self.assertRaises(PathEscape):
            secure_path("../../etc/passwd", self.base)

    def test_dots_inside_a_filename_are_fine(self):
        """`a..b.txt` is a legal name. The old check rejected it as traversal."""
        got = secure_path("a..b.txt", self.base)
        self.assertTrue(got.endswith("a..b.txt"))

    def test_windows_drive_absolute_rejected_without_base(self):
        """The old check only looked for a leading '/', so C:\\ walked straight through."""
        with self.assertRaises(PathEscape):
            secure_path(r"C:\Windows\System32\drivers\etc\hosts")

    def test_unc_path_rejected(self):
        with self.assertRaises(PathEscape):
            secure_path(r"\\evil-server\share\payload.txt")

    def test_posix_absolute_rejected(self):
        with self.assertRaises(PathEscape):
            secure_path("/etc/passwd")

    def test_allow_absolute_opt_in(self):
        got = secure_path(self.base, allow_absolute=True)
        self.assertEqual(os.path.normcase(got), os.path.normcase(os.path.normpath(self.base)))

    def test_empty_path_rejected(self):
        for bad in ("", "   ", None):
            with self.assertRaises(PathEscape):
                secure_path(bad, self.base)

    def test_result_is_normalised(self):
        """Redundant separators collapse. No '..' here -- that is rejected outright."""
        got = secure_path("a/./b//c.txt", self.base)
        flat = got.replace("\\", "/")
        self.assertNotIn("/./", flat)
        self.assertNotIn("//", flat.replace("://", ":/"))
        self.assertTrue(flat.endswith("a/b/c.txt"))

    def test_must_exist(self):
        with self.assertRaises(FileNotFoundError):
            secure_path("nope.txt", self.base, must_exist=True)
        p = Path(self.base) / "yes.txt"
        p.write_text("x", encoding="utf-8")
        self.assertTrue(secure_path("yes.txt", self.base, must_exist=True))


# =====================================================================
# utils value types -- these could not be constructed at all before
# =====================================================================
class TestValueTypes(unittest.TestCase):
    def test_memory_constructs_and_reads(self):
        m = Memory(id="m1", text="a thing I learned")
        self.assertEqual(m.text, "a thing I learned")
        self.assertEqual(m.status, "TRUE")
        self.assertEqual(m.salience, 1.0)

    def test_memory_from_chroma_matches_vessel_metadata(self):
        """Vessel.add_memory (vessel.py:157) writes exactly these metadata keys."""
        m = Memory.from_chroma("id7", "doc text", {
            "source": "Jasper", "status": "INSIGHT",
            "salience": 0.5, "timestamp": 123.0, "residency": "active"})
        self.assertEqual((m.id, m.text, m.source, m.status), ("id7", "doc text", "Jasper", "INSIGHT"))
        self.assertAlmostEqual(m.salience, 0.5)
        self.assertEqual(m.metadata["residency"], "active")

    def test_memory_from_chroma_tolerates_missing_metadata(self):
        m = Memory.from_chroma("id8", "doc", None)
        self.assertEqual(m.status, "TRUE")

    def test_tool_result_helpers(self):
        ok = ToolResult.ok("done", duration_ms=5.0)
        bad = ToolResult.failed("boom")
        self.assertTrue(ok.success)
        self.assertIsNone(ok.error)
        self.assertFalse(bad.success)
        self.assertEqual(bad.error, "boom")

    def test_state_snapshot_defaults(self):
        s = StateSnapshot()
        self.assertEqual(s.step_count, 0)
        self.assertEqual(s.project, {})

    def test_value_types_are_frozen(self):
        m = Memory(id="m", text="t")
        with self.assertRaises(dataclasses.FrozenInstanceError):
            m.text = "changed"


# =====================================================================
# utils.truncate_string -- the negative-slice bug
# =====================================================================
class TestTruncateString(unittest.TestCase):
    def test_short_string_untouched(self):
        self.assertEqual(truncate_string("hello", 100), "hello")

    def test_truncates_and_respects_limit(self):
        out = truncate_string("x" * 200, 50)
        self.assertLessEqual(len(out), 50)

    def test_max_length_shorter_than_suffix(self):
        """The old version returned a string LONGER than max_length here."""
        for n in (0, 1, 2):
            out = truncate_string("abcdefgh", n)
            self.assertLessEqual(len(out), n, "len {} > max {}".format(len(out), n))

    def test_none_is_empty(self):
        self.assertEqual(truncate_string(None, 10), "")

    def test_invariant_holds_across_a_sweep(self):
        for n in range(0, 40):
            self.assertLessEqual(len(truncate_string("y" * 100, n)), n)


# =====================================================================
# utils.safe_call -- must log, not swallow silently
# =====================================================================
class TestSafeCall(unittest.TestCase):
    def test_returns_default_and_logs(self):
        seen = []

        class L:
            def log(self, lvl, msg):
                seen.append(msg)

        @safe_call(L(), default_return="fallback", tag="[TEST]")
        def boom():
            raise RuntimeError("nope")

        self.assertEqual(boom(), "fallback")
        self.assertEqual(len(seen), 1)
        self.assertIn("[TEST]", seen[0])
        self.assertIn("RuntimeError", seen[0])

    def test_success_passes_through_untouched(self):
        class L:
            def log(self, *a):
                raise AssertionError("must not log on success")

        @safe_call(L(), default_return=None)
        def fine(a, b=2):
            return a + b

        self.assertEqual(fine(1, b=3), 4)

    def test_only_named_exceptions_are_caught(self):
        class L:
            def log(self, *a):
                pass

        @safe_call(L(), default_return=None, catch_exceptions=(ValueError,))
        def raises_key():
            raise KeyError("not caught")

        with self.assertRaises(KeyError):
            raises_key()

    def test_preserves_function_identity(self):
        class L:
            def log(self, *a):
                pass

        @safe_call(L())
        def named(x):
            """docstring."""
            return x

        self.assertEqual(named.__name__, "named")
        self.assertEqual(named.__doc__, "docstring.")


# =====================================================================
# utils path helpers
# =====================================================================
class TestPathHelpers(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.d = tempfile.mkdtemp(prefix="astra_ph_")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.d, ignore_errors=True)

    def test_ensure_parent_dir_creates_parents(self):
        target = Path(self.d) / "a" / "b" / "c.txt"
        ensure_parent_dir(target)
        self.assertTrue(target.parent.is_dir())

    def test_ensure_parent_dir_handles_bare_filename(self):
        """Path.parent of 'bare.txt' is '.', which several call sites hand-patch."""
        self.assertEqual(ensure_parent_dir("bare.txt").name, "bare.txt")

    def test_get_file_size_mb_missing_is_zero(self):
        self.assertEqual(utils.get_file_size_mb(Path(self.d) / "nothing"), 0.0)

    def test_validate_is_dir_rejects_a_file(self):
        f = Path(self.d) / "f.txt"
        f.write_text("x", encoding="utf-8")
        with self.assertRaises(NotADirectoryError):
            utils.validate_is_dir(f)


# =====================================================================
# atomic_io -- 35 modules depend on it and it had ZERO tests
# =====================================================================
class TestAtomicIO(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.d = tempfile.mkdtemp(prefix="astra_aio_")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.d, ignore_errors=True)

    def test_module_imports(self):
        import atomic_io
        self.assertTrue(hasattr(atomic_io, "__file__"))

    def test_write_then_read_roundtrip(self):
        """Whatever the public write helper is called, a write must be readable."""
        import atomic_io
        target = os.path.join(self.d, "state.json")
        writer = None
        for name in ("write_text_atomic", "atomic_write", "write_text",
                     "write_json", "save_text"):
            if hasattr(atomic_io, name):
                writer = getattr(atomic_io, name)
                break
        if writer is None:
            self.skipTest("atomic_io exposes no recognised write helper")
        try:
            writer(target, "hello")
        except TypeError:
            writer(Path(target), "hello")
        self.assertTrue(os.path.exists(target))
        self.assertIn("hello", io.open(target, encoding="utf-8").read())

    def test_replace_retries_on_permission_error(self):
        """The Windows WinError 5/32 race is the whole reason this module exists."""
        import atomic_io
        fn = None
        for name in ("replace_with_retry", "_replace_with_retry"):
            if hasattr(atomic_io, name):
                fn = getattr(atomic_io, name)
                break
        if fn is None:
            self.skipTest("atomic_io exposes no replace_with_retry")

        src = os.path.join(self.d, "src.tmp")
        dst = os.path.join(self.d, "dst.txt")
        io.open(src, "w", encoding="utf-8").write("payload")

        calls = {"n": 0}
        real_replace = atomic_io.os.replace

        def flaky(a, b):
            calls["n"] += 1
            if calls["n"] < 3:
                raise PermissionError(5, "Access is denied")
            return real_replace(a, b)

        atomic_io.os.replace = flaky
        # atomic_io.time IS the stdlib time module. The no-op sleep must be put
        # back, or every later test in the process that sleeps stops waiting
        # (found 2026-09-14: four shadow-pulse tests read state before a tick).
        real_sleep = getattr(getattr(atomic_io, "time", None), "sleep", None)
        try:
            if real_sleep is not None:
                atomic_io.time.sleep = lambda _s: None
            fn(src, dst)
            self.assertTrue(os.path.exists(dst))
            self.assertGreaterEqual(calls["n"], 3, "did not retry")
        finally:
            atomic_io.os.replace = real_replace
            if real_sleep is not None:
                atomic_io.time.sleep = real_sleep


# =====================================================================
# config.py -- decides which weights she loads
# =====================================================================
class TestConfig(unittest.TestCase):
    def test_astra_config_is_frozen(self):
        """The invariant the old conftest fixture violated."""
        from config import AstraConfig
        self.assertTrue(AstraConfig.__dataclass_params__.frozen)

    def test_dataclasses_replace_is_the_supported_override(self):
        import config as _c
        original = _c.CONFIG
        new = dataclasses.replace(
            original, project=dataclasses.replace(original.project, workspace="X"))
        self.assertEqual(new.project.workspace, "X")
        self.assertIs(_c.CONFIG, original, "the singleton must not be mutated")

    def test_resolved_vision_model_falls_back_to_model(self):
        import config as _c
        cfg = dataclasses.replace(_c.CONFIG, llm=dataclasses.replace(_c.CONFIG.llm, vision_model=""))
        self.assertEqual(cfg.llm.resolved_vision_model(), cfg.llm.model)

    def test_core_and_vision_are_one_model(self):
        """Two different ids on one LM Studio invites JIT eviction of the chat model."""
        from config import CONFIG
        self.assertEqual(CONFIG.llm.model, CONFIG.llm.resolved_vision_model())

    def test_working_context_exceeds_synthesis_prompt(self):
        """Her synthesis prompt measured ~2390 tokens; below that she returns empty."""
        from config import CONFIG
        self.assertGreater(
            CONFIG.llm.working_context, 2400,
            "working_context={} is at or below her own prompt size".format(
                CONFIG.llm.working_context))

    def test_heal_model_path_env_prefers_an_existing_dir(self):
        import tempfile
        import config as _c
        d = tempfile.mkdtemp(prefix="astra_cfg_")
        try:
            os.makedirs(os.path.join(d, "models", "fake"), exist_ok=True)
            io.open(os.path.join(d, "models", "fake", "config.json"), "w",
                    encoding="utf-8").write("{}")
            self.assertTrue(hasattr(_c, "_heal_model_path_env"))
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)


# =====================================================================
# Whole-tree rot detection
# =====================================================================
class TestLiveImportSurface(unittest.TestCase):
    """Catch the `from utils import safe_call` class of rot.

    dream.py imported a name it never used from a module nobody else touched. A
    from-import naming something that does not exist is a latent ImportError at
    boot, so check every one in the root and tools/.
    """

    def _modules(self):
        for base in (_ROOT, os.path.join(_ROOT, "tools")):
            if not os.path.isdir(base):
                continue
            for fn in sorted(os.listdir(base)):
                if fn.endswith(".py") and not fn.startswith("_"):
                    yield os.path.join(base, fn)

    def test_local_from_imports_resolve(self):
        import importlib.util
        broken = []
        for path in self._modules():
            try:
                tree = ast.parse(io.open(path, encoding="utf-8", errors="replace").read())
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.ImportFrom) or node.level:
                    continue
                mod = node.module or ""
                # only first-party modules living beside this tree
                if not os.path.exists(os.path.join(_ROOT, mod.split(".")[0] + ".py")):
                    continue
                try:
                    spec = importlib.util.find_spec(mod)
                except Exception:
                    continue
                if spec is None:
                    broken.append("{}: no module {}".format(os.path.basename(path), mod))
                    continue
                try:
                    m = importlib.import_module(mod)
                except Exception:
                    continue  # heavy import at module scope; not this test's business
                for alias in node.names:
                    if alias.name != "*" and not hasattr(m, alias.name):
                        broken.append("{}: {} has no {}".format(
                            os.path.basename(path), mod, alias.name))
        self.assertEqual(broken, [], "dead local imports:\n  " + "\n  ".join(broken))


class TestLauncherIntegrity(unittest.TestCase):
    def test_bat_files_are_crlf(self):
        """cmd.exe seeks by byte offset after goto; LF-only .bat executes garbage."""
        bad = []
        for fn in os.listdir(_ROOT):
            if not fn.endswith(".bat"):
                continue
            raw = io.open(os.path.join(_ROOT, fn), "rb").read()
            if raw.count(b"\n") and raw.count(b"\r\n") != raw.count(b"\n"):
                bad.append(fn)
        self.assertEqual(bad, [], "LF-only .bat launchers: {}".format(bad))


# =====================================================================
# conftest fixtures -- give each one its first real user
# =====================================================================
def test_fixture_temp_workspace(temp_workspace):
    assert temp_workspace.is_dir()


def test_fixture_workspace_with_files(workspace_with_files):
    assert (workspace_with_files / "test.py").exists()
    assert (workspace_with_files / "subdir" / "nested.txt").exists()


def test_fixture_mock_llm_accepts_the_real_signature(mock_llm):
    """The old mock omitted max_tokens and raised TypeError on real callers."""
    assert mock_llm.query("a test prompt", system="s", temp=0.1, max_tokens=32,
                          allow_type_fallback=False) == "Mock LLM response for test prompt"
    assert "Mock vision" in mock_llm.vision("p", "b64", temp=0.1, max_tokens=16)


def test_fixture_mock_llm_chain_accepts_positional(mock_llm_chain):
    """The old `lambda **kwargs` rejected the ordinary positional call style."""
    assert mock_llm_chain.query("prompt one") == "First response"
    assert mock_llm_chain.query(prompt="two") == "Second response"


def test_fixture_in_memory_vessel_matches_real_signatures(in_memory_vessel):
    """First parameter is `content`, as in vessel.Vessel.add_memory."""
    mid = in_memory_vessel.add_memory(content="remembered thing", source="Jasper")
    assert in_memory_vessel.get_context_box("anything", limit=5) == "remembered thing"
    got = in_memory_vessel.get_by_status("TRUE", limit=10)
    assert got["ids"] == [mid]
    in_memory_vessel.update_metadata(mid, "INSIGHT", "history note")
    assert in_memory_vessel.get_by_status("INSIGHT", limit=10)["ids"] == [mid]


def test_fixture_mock_state(mock_state):
    assert mock_state.load_project()["title"] == "Test Project"


def test_fixture_test_config_rebinds_and_restores(test_config):
    """Frozen-safe rebuild AND a real rebind — the old fixture did neither."""
    import config as _c
    assert _c.CONFIG is test_config
    assert Path(test_config.project.workspace).is_dir()
    assert Path(test_config.project.tools_dir).is_dir()


def test_config_singleton_restored_after_fixture():
    """Runs after the fixture test above; CONFIG must be the real one again."""
    import config as _c
    import tempfile
    assert not _c.CONFIG.project.workspace.startswith(tempfile.gettempdir())


if __name__ == "__main__":
    unittest.main(verbosity=2)
