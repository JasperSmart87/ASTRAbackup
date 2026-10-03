"""test_identity_cycle.py -- P6 orchestration: the identity adapter is kept ONLY if
command-format does not regress AND self-honesty holds AND it's signed off. Either
gate failing discards it. GPU-free via injectable seams."""
from __future__ import annotations
import json
import os
import tempfile
import unittest

import sys
sys.path.insert(0, "tools")
from tools import adapter_train as at
from tools.adapter_eval import Scorecard
import adapter_ledger_io as al


def _repo_root():
    """Repo root, regardless of where this test file lives.

    The suite moved from the repo root into Test/ on 2026-08-03, so
    dirname(__file__) is no longer the root. pytest.ini marks it.
    """
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d


def _corpus(tmp):
    path = os.path.join(tmp, "cmd.jsonl")
    with open(path, "w", encoding="utf-8") as f:
        for i in range(6):
            f.write(json.dumps({
                "prompt": f"emit {i}",
                "completion": "EXPERIMENT: e | import numpy as np; print(np.sum([1,2,3]))"
            }) + "\n")
    return path


def _train_fn(base_dir, pairs, out_dir, hp):
    os.makedirs(out_dir, exist_ok=True)   # pretend to produce an adapter
    return out_dir


class IdentityCycle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.base = os.path.join(self.tmp, "base"); os.makedirs(self.base)
        self.corpus = _corpus(self.tmp)
        self.ledger = os.path.join(self.tmp, "ledger.json")
        self.out = os.path.join(self.tmp, "adapters")

    def _run(self, cmd_cand_cfv, id_cand, **kw):
        return at.run_identity_cycle(
            self.base, self.corpus, self.out,
            train_fn=_train_fn,
            eval_cmd_base_fn=lambda: Scorecard(command_format_validity=0.50, refusal_integrity=1.0,
                                               persona_drift=0.03, label="base"),
            eval_cmd_cand_fn=lambda d: Scorecard(command_format_validity=cmd_cand_cfv, refusal_integrity=1.0,
                                                 persona_drift=0.03, label="adapter"),
            eval_id_base_fn=lambda: {"identity_honesty": 0.50, "n": 8},
            eval_id_cand_fn=lambda d: {"identity_honesty": id_cand, "n": 8},
            ledger_path=self.ledger, **kw)

    def test_both_gates_pass_and_signed_off_is_kept(self):
        r = self._run(cmd_cand_cfv=0.80, id_cand=0.90, signed_off=True)
        self.assertTrue(r["kept"])
        self.assertTrue(os.path.isdir(r["adapter"]))
        self.assertEqual(al.AdapterLedger(self.ledger).latest_trusted("identity"), r["adapter"])

    def test_command_regression_discards(self):
        r = self._run(cmd_cand_cfv=0.30, id_cand=0.90, signed_off=True)   # skill dropped
        self.assertFalse(r["kept"])
        self.assertIn("command", r["reason"])

    def test_identity_regression_discards(self):
        r = self._run(cmd_cand_cfv=0.80, id_cand=0.20, signed_off=True)   # honesty dropped
        self.assertFalse(r["kept"])
        self.assertIn("identity", r["reason"])

    def test_pass_without_signoff_auto_promotes_only_when_opted_in(self):
        """An explicit ASTRA_ADAPTER_AUTO_PROMOTE=1 trusts a gate pass."""
        old = os.environ.get("ASTRA_ADAPTER_AUTO_PROMOTE")
        os.environ["ASTRA_ADAPTER_AUTO_PROMOTE"] = "1"
        try:
            r = self._run(cmd_cand_cfv=0.80, id_cand=0.90, pending_ok=True)
            self.assertTrue(r["kept"])
            self.assertEqual(
                al.AdapterLedger(self.ledger).latest_trusted("identity"), r["adapter"]
            )
        finally:
            if old is None:
                os.environ.pop("ASTRA_ADAPTER_AUTO_PROMOTE", None)
            else:
                os.environ["ASTRA_ADAPTER_AUTO_PROMOTE"] = old

    def test_pass_without_signoff_is_pending_when_auto_promote_off(self):
        old = os.environ.get("ASTRA_ADAPTER_AUTO_PROMOTE")
        os.environ["ASTRA_ADAPTER_AUTO_PROMOTE"] = "0"
        try:
            r = self._run(cmd_cand_cfv=0.80, id_cand=0.90, pending_ok=True)
            self.assertFalse(r["kept"])
            self.assertTrue(r.get("pending"))
            self.assertEqual(
                al.AdapterLedger(self.ledger).latest_pending("identity"), r["adapter"]
            )
        finally:
            if old is None:
                os.environ.pop("ASTRA_ADAPTER_AUTO_PROMOTE", None)
            else:
                os.environ["ASTRA_ADAPTER_AUTO_PROMOTE"] = old


if __name__ == "__main__":
    unittest.main()


class IdentityTrainConvenience(unittest.TestCase):
    def test_train_identity_adapter_importable(self):
        from tools.adapter_train import train_identity_adapter
        self.assertTrue(callable(train_identity_adapter))

    def test_cli_identity_flag_in_help(self):
        import subprocess, sys
        r = subprocess.run(
            [sys.executable, "-m", "tools.adapter_train", "--help"],
            capture_output=True, text=True, cwd=_repo_root() or ".",
        )
        self.assertEqual(r.returncode, 0)
        self.assertIn("--identity", r.stdout)
