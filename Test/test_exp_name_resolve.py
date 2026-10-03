"""
test_exp_name_resolve.py -- Run 61 (live 2026-07-20 21:31-21:38).

She names an experiment 'reduce_point_count'; the artificer writes it to disk
as 'exp_reduce_point_count.py'. Her later DEBUG/READ used the bare name and
missed. The resolver now maps a bare experiment name to its exp_-prefixed file
as a LAST RESORT (only when that file exists), so a real file always wins first.
"""
from __future__ import annotations
def _repo_root():
    """Repo root, regardless of where this test file lives (suite moved into
    Test/ on 2026-08-03, so dirname(__file__) is no longer the root)."""
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d


import os
import sys
import unittest
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(HERE)) if False else _repo_root()
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from coder import Coder  # noqa: E402




def _coder(tmp):
    c = Coder.__new__(Coder)
    c.artificer = SimpleNamespace()
    c.cfg = SimpleNamespace()
    c.base = str(tmp)
    c.read_byte_cap = 60_000
    return c


def _make_exp(tmp, name, content="print('ok')\n"):
    d = tmp / "astra_workspace" / "paper" / "experiments"
    d.mkdir(parents=True, exist_ok=True)
    f = d / name
    f.write_text(content, encoding="utf-8")
    return f


class ExpNameResolve(unittest.TestCase):
    def test_bare_name_with_py_maps_to_exp_file(self, tmp_path=None):
        import tempfile, pathlib
        tmp = pathlib.Path(tempfile.mkdtemp())
        _make_exp(tmp, "exp_reduce_point_count.py")
        c = _coder(tmp)
        got = c._resolve("reduce_point_count.py")
        self.assertIsNotNone(got)
        self.assertTrue(got.endswith("exp_reduce_point_count.py"))

    def test_bare_name_no_extension_maps(self):
        import tempfile, pathlib
        tmp = pathlib.Path(tempfile.mkdtemp())
        _make_exp(tmp, "exp_reduce_point_count.py")
        c = _coder(tmp)
        got = c._resolve("reduce_point_count")
        self.assertTrue(got and got.endswith("exp_reduce_point_count.py"))

    def test_nonexistent_still_none(self):
        import tempfile, pathlib
        tmp = pathlib.Path(tempfile.mkdtemp())
        _make_exp(tmp, "exp_reduce_point_count.py")
        c = _coder(tmp)
        self.assertIsNone(c._resolve("totally_absent_experiment.py"))

    def test_exp_prefixed_name_unchanged(self):
        import tempfile, pathlib
        tmp = pathlib.Path(tempfile.mkdtemp())
        _make_exp(tmp, "exp_reduce_point_count.py")
        c = _coder(tmp)
        got = c._resolve("exp_reduce_point_count.py")
        self.assertTrue(got and got.endswith("exp_reduce_point_count.py"))

    def test_no_double_prefix(self):
        # a bare 'exp_foo' must NOT become exp_exp_foo.py
        import tempfile, pathlib
        tmp = pathlib.Path(tempfile.mkdtemp())
        c = _coder(pathlib.Path(tempfile.mkdtemp()))
        self.assertIsNone(c._resolve("exp_foo"))


if __name__ == "__main__":
    unittest.main()
