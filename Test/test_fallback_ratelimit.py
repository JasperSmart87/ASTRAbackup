"""
test_fallback_ratelimit.py -- pins the deterministic-fallback rate limit
(live 2026-07-09 12:47-13:09): every refused duplicate HYPOTHESIZE
substituted the SAME required-move RESEARCH inside the executor -- AFTER
preflight had already run -- so it bypassed every repeat cap and re-searched
the identical query for the Nth time.

The helper is pinned in BOTH activate copies (root is boot-live via bare
import; astra_v4/ is the package/test copy -- E13 dual-copy rule).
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
import types
import unittest

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import activate as _root_activate  # noqa: E402
from astra_v4 import activate as _pkg_activate  # noqa: E402




class FallbackRateLimit(unittest.TestCase):
    def _check(self, mod):
        core = types.SimpleNamespace()
        fb = "RESEARCH: the root question"
        # First substitution is allowed (and recorded).
        self.assertFalse(mod._fallback_rate_limited(core, fb))
        # Immediate repeat of the SAME fallback is suppressed.
        self.assertTrue(mod._fallback_rate_limited(core, fb))
        # A DIFFERENT fallback is still allowed.
        self.assertFalse(mod._fallback_rate_limited(core, "VERIFY: C1"))
        # Window elapsed -> allowed again.
        core._fallback_history[fb] = 0.0
        self.assertFalse(mod._fallback_rate_limited(core, fb))

    def test_root_copy(self):
        self._check(_root_activate)

    def test_package_copy(self):
        self._check(_pkg_activate)

    def test_unwritable_core_never_breaks_cognition(self):
        class _Frozen:
            __slots__ = ()
        self.assertFalse(_root_activate._fallback_rate_limited(_Frozen(), "X: y"))


if __name__ == "__main__":
    unittest.main()


class MetaClaimGate(unittest.TestCase):
    """Live 2026-07-09 13:16-13:30: C9/C10/C11 were all 'define the project
    scope' variants -- plans, not claims. Meta-claims can never earn
    experimental evidence, so they dedupe forever and feed the fallback
    treadmill. The gate refuses them with teaching, in BOTH copies."""

    _PLANS = [
        "Define the project scope and objectives in a document, focusing on deliverables",
        "Define a more specific research question based on the existing literature",
        "Synthesize key findings from the literature to identify relevant themes",
        "result=0.5804306594556281 indicates a specific testable claim worth recording",
    ]
    _REAL = [
        "The Betti-1 count of the topic graph rises as documents are shuffled",
        "Semantic entropy of the corpus decreases after topological smoothing",
        "compute_betti_from_embeddings returns 2 for the synthetic torus dataset",
    ]

    def _check(self, mod):
        for p in self._PLANS:
            msg = mod._meta_claim_rejection(p)
            self.assertIsNotNone(msg, p)
            self.assertIn("no claim was created", msg)
            self.assertIn("EXPERIMENT", msg)  # teaches the way out
        for r in self._REAL:
            self.assertIsNone(mod._meta_claim_rejection(r), r)

    def test_root_copy_meta_gate(self):
        self._check(_root_activate)

    def test_package_copy_meta_gate(self):
        self._check(_pkg_activate)
