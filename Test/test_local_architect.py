"""
test_local_architect.py -- P5.5 Option A routing + fallback safety (no GPU).

The one property that must never break: the local architect can NEVER break the
neural interface. Default-off routing, and an unavailable backend returns None
(caller falls back to LM Studio) rather than raising. The heavy 4-bit load itself
is GPU-side and out of scope here; these tests pin the guards around it.
"""
import os
import tempfile
import unittest

import local_architect as la


class Routing(unittest.TestCase):
    def tearDown(self):
        for k in ("ASTRA_ARCHITECT_LOCAL", "ASTRA_ARCHITECT_LOCAL_ALL"):
            os.environ.pop(k, None)

    def test_off_by_default(self):
        os.environ.pop("ASTRA_ARCHITECT_LOCAL", None)
        self.assertFalse(la.architect_local_enabled())
        self.assertFalse(la.should_route_local("architect"))

    def test_routes_architect_only_when_on(self):
        os.environ["ASTRA_ARCHITECT_LOCAL"] = "1"
        self.assertTrue(la.should_route_local("architect"))
        self.assertFalse(la.should_route_local("oracle"))
        self.assertFalse(la.should_route_local("persona"))

    def test_local_all_overrides(self):
        os.environ["ASTRA_ARCHITECT_LOCAL"] = "1"
        os.environ["ASTRA_ARCHITECT_LOCAL_ALL"] = "1"
        self.assertTrue(la.should_route_local("oracle"))
        self.assertTrue(la.should_route_local("anything"))


class FallbackSafety(unittest.TestCase):
    def test_no_model_path_unavailable(self):
        a = la.LocalArchitect(model_path="")
        self.assertFalse(a.available)
        self.assertIsNone(a.generate([{"role": "user", "content": "hi"}]))

    def test_bogus_model_path_unavailable_not_raising(self):
        a = la.LocalArchitect(model_path=os.path.join(tempfile.gettempdir(), "no_such_model_dir_zzz"))
        self.assertFalse(a.available)          # guarded, no exception
        self.assertIsNone(a.generate([{"role": "user", "content": "hi"}]))

    def test_module_generate_returns_none_when_unset(self):
        # Popping the env var is NOT enough to mean "no model": _resolve_model_path
        # deliberately prefers a repo-local models/qwen2.5-coder-7b over env
        # absolutes, so on a machine that has the weights on disk this test used
        # to load a real 7B through transformers. Express the contract directly
        # with an explicitly empty path, which __init__ honours.
        os.environ.pop("ASTRA_ARCHITECT_MODEL_PATH", None)
        prev = la.LocalArchitect._instance
        la.LocalArchitect._instance = la.LocalArchitect(model_path="")
        try:
            self.assertIsNone(la.generate([{"role": "user", "content": "hi"}]))
        finally:
            la.LocalArchitect._instance = prev


class LoadResilience(unittest.TestCase):
    """A transient load failure (VRAM briefly held by the vision model during a
    SEE) must never be cached forever -- that stranded her offline for 5h on
    2026-07-23. `available` must retry after a cooldown."""

    def tearDown(self):
        os.environ.pop("ASTRA_ARCHITECT_RETRY_S", None)

    def test_failed_load_is_retried_not_permanent(self):
        a = la.LocalArchitect(model_path="/no/such/model")
        os.environ["ASTRA_ARCHITECT_RETRY_S"] = "0"   # retry immediately
        calls = {"n": 0}

        def fake_load():
            calls["n"] += 1
            return calls["n"] >= 2   # fail once, then succeed

        a._load = fake_load
        self.assertFalse(a.available)   # 1st attempt fails -> cached False + cooldown
        self.assertTrue(a.available)    # cooldown (0s) elapsed -> retried -> ONLINE
        self.assertEqual(calls["n"], 2)

    def test_failure_holds_during_cooldown(self):
        a = la.LocalArchitect(model_path="/x")
        os.environ["ASTRA_ARCHITECT_RETRY_S"] = "9999"   # long cooldown
        calls = {"n": 0}

        def fake_load():
            calls["n"] += 1
            return False

        a._load = fake_load
        self.assertFalse(a.available)   # attempt 1
        self.assertFalse(a.available)   # still cooling down -> NO second attempt
        self.assertEqual(calls["n"], 1)

    def test_success_is_cached(self):
        a = la.LocalArchitect(model_path="/x")
        calls = {"n": 0}

        def fake_load():
            calls["n"] += 1
            return True

        a._load = fake_load
        self.assertTrue(a.available)
        self.assertTrue(a.available)
        self.assertEqual(calls["n"], 1)   # loaded once, then cached


if __name__ == "__main__":
    unittest.main()
