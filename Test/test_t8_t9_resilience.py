# -*- coding: utf-8 -*-
"""Ticket 8b runtime smoke (f-string NameError) + Ticket 9 dream_watcher resilience.

py_compile cannot catch NameError inside f-strings — they only fire when
executed. These tests actually run the synthesis prompt path and the watcher
loop so the 5-hour-outage class cannot land again unnoticed.
"""
from __future__ import annotations

import os
import threading
import types
import unittest
from unittest.mock import MagicMock, patch


class SynthesisPromptRuntimeSmoke(unittest.TestCase):
    """Ticket 8b: building the grand-design f-string must not NameError."""

    def test_advance_project_synthesis_fstring_executes(self):
        import dream

        captured = {}

        inst = dream.Subconscious.__new__(dream.Subconscious)
        inst._root = os.path.dirname(os.path.abspath(dream.__file__))

        state = MagicMock()
        state.load_project.return_value = {"active": False, "title": "None"}
        state.get_ego.return_value = "EGO_LINE"
        state.save_project = MagicMock()

        vessel = MagicMock()
        vessel.search_memory.return_value = []

        brain = MagicMock()
        brain.state = state
        brain.vessel = vessel
        brain.omega = None
        brain.query_lm = lambda prompt, temp=0.8: (
            captured.setdefault("prompt", prompt)
            or "What is the box-count dimension of a Sierpinski gasket?"
        )
        # query_lm above is wrong: setdefault returns the value after set on
        # first call which is the prompt itself. Fix with a real function:
        def _qlm(prompt, temp=0.8):
            captured["prompt"] = prompt
            return "What is the box-count dimension of a Sierpinski gasket?"

        brain.query_lm = _qlm
        inst.brain = brain

        # Keep the synthesis branch short and deterministic after the f-string.
        inst._recent_abandoned_themes = lambda: []
        inst._value_pull = lambda: []
        inst._pipeline_failure_digest = lambda: ("", None)
        inst._self_directed_agenda_hints = lambda: ""
        inst._deterministic_project_proposal = lambda: None
        inst._is_offline = lambda _t: False
        inst._theme_too_similar = lambda *_a, **_k: False
        # After title is chosen, roadmap/init may run — stub heavy side effects.
        if hasattr(inst, "_initialize_roadmap"):
            inst._initialize_roadmap = lambda *_a, **_k: None
        if hasattr(inst, "_load_roadmap"):
            inst._load_roadmap = lambda: ""
        # If later stages need artificer/workspace, give a temp-ish stub
        brain.artificer = types.SimpleNamespace(workspace=inst._root)

        # Force early return after project is minted: wrap save_project so we
        # don't need the full project pipeline. Easiest path: make query_lm
        # fire, then raise a controlled StopIteration from save_project after
        # we have the prompt.
        state.save_project.side_effect = lambda **kw: (_ for _ in ()).throw(
            RuntimeError("STOP_AFTER_SYNTH")
        )

        try:
            inst._advance_project()
        except RuntimeError as e:
            self.assertEqual(str(e), "STOP_AFTER_SYNTH")
        except Exception as e:  # noqa: BLE001
            # The bug we care about is NameError on toolkit_capability.
            if isinstance(e, NameError) and "toolkit_capability" in str(e):
                self.fail("Ticket 8b regression: f-string NameError: %s" % e)
            # Other failures after the prompt was built are acceptable for this smoke.
            if "prompt" not in captured:
                raise

        self.assertIn("prompt", captured, "synthesis never reached query_lm / prompt build")
        prompt = captured["prompt"]
        # Placeholder must have been interpolated, not left raw.
        self.assertNotIn("{toolkit_capability}", prompt)
        self.assertTrue(
            "TOOLKIT" in prompt or "astra_tools" in prompt,
            "toolkit capability missing from synthesis prompt",
        )
        self.assertIn("EGO_LINE", prompt)

    def test_toolkit_capability_block_usable_in_fstring(self):
        """Minimal direct runtime check of the exact crash shape."""
        import dream

        inst = dream.Subconscious.__new__(dream.Subconscious)
        inst._root = os.path.dirname(os.path.abspath(dream.__file__))
        toolkit_capability = inst._toolkit_capability_block() or "TOOLKIT: fallback"
        ego, user_voice, recent_dreams = "ego", "None", []
        # Exact class of crash: f-string evaluation
        text = f"{ego}\n{user_voice}\n{recent_dreams}\n{toolkit_capability}"
        self.assertIn("ego", text)
        self.assertTrue("TOOLKIT" in text or "astra_tools" in text)


class DreamWatcherResilience(unittest.TestCase):
    """Ticket 9: one cycle exception must not kill the watcher thread."""

    def test_watcher_continues_after_cycle_exception(self):
        import app

        calls = {"n": 0}
        events = []

        class BoomThenDone:
            is_dreaming = False
            _sleep_requested = False

            def run_cycle(self):
                calls["n"] += 1
                if calls["n"] == 1:
                    raise NameError("toolkit_capability is not defined")
                # Second successful path then break the infinite loop
                raise SystemExit("watcher-survived")

        class FakeLock:
            def locked(self):
                return False

        # Force idle threshold always met (CONFIG.dream is frozen)
        import time as _time
        import types as _types
        import waking_mind as _wm
        import commissioning
        old_interaction = app.last_interaction_time
        app.last_interaction_time = _time.time() - 10**9
        old_dreamer = app.dreamer
        old_lock = app.cognitive_lock
        # Swap the WHOLE module reference for a shim. The old code did
        # `app.time.sleep = ...`, and app.time IS the stdlib time module, so
        # that no-op leaked into every other thread in the pytest process --
        # and, because the loop below never returned, was never restored.
        old_time = app.time
        old_push = app.push_event
        # dream_watcher gates on these two BEFORE it can ever reach run_cycle
        # (app.py:1498 `if watch_on or not asleep: time.sleep(2); continue`).
        # Unpatched, is_asleep() reads the live interoception.json, which says
        # awake -- so with sleep() a no-op the watcher spun on that guard forever
        # and hung the whole run. Pin both so the branch under test is reached.
        old_watch = app.watch_status
        old_is_asleep = _wm.is_asleep
        old_env_snapshot = _wm.env_snapshot

        try:
            app.dreamer = BoomThenDone()
            app.cognitive_lock = FakeLock()
            # Bounded no-op sleep: a future regression that stops the watcher
            # reaching run_cycle must FAIL here, never hang the whole suite.
            #
            # The guard derives from BaseException on purpose. app.py wraps one
            # of its sleep sites in `except Exception: pass` (app.py:1511-1516),
            # so an AssertionError raised in there would be silently eaten and
            # the guard would under-count. That branch is unreachable today, but
            # a BaseException cannot be swallowed by the codebase's blanket
            # handlers, so the guard stays honest if it ever becomes reachable.
            spins = {"n": 0}

            class _SpinGuard(BaseException):
                pass

            def _no_sleep(_s):
                spins["n"] += 1
                if spins["n"] > 200:
                    raise _SpinGuard(
                        "dream_watcher spun 200x without reaching run_cycle")

            # Copy the WHOLE time module surface, overriding only sleep. A
            # 2-attribute SimpleNamespace was a trap: app.py also calls
            # time.strftime (app.py:2924), and an AttributeError there would be
            # swallowed by app.py's broad handlers and look like a logic bug.
            app.time = _types.SimpleNamespace(**{**vars(_time), "sleep": _no_sleep})
            app.push_event = lambda kind, payload=None: events.append((kind, payload))
            app.watch_status = lambda: {"on": False}
            _wm.is_asleep = lambda *a, **k: True
            _wm.env_snapshot = lambda *a, **k: {"asleep": False}

            # Reach the exception-recovery path through the real permission
            # and pause gates. Separate full-core regressions verify denial;
            # an accidentally paused fixture does not exercise resilience.
            real_allowed = commissioning.allowed
            with patch.object(app, '_dream_paused', False), \
                    patch.object(app, '_shutting_down', False), \
                    patch.object(commissioning, 'allowed',
                                 side_effect=lambda key: True if key == 'bounded_autonomy' else real_allowed(key)):
                with self.assertRaises(SystemExit) as cm:
                    app.dream_watcher()
            self.assertEqual(str(cm.exception), "watcher-survived")
            self.assertGreaterEqual(calls["n"], 2)
            # First cycle should have logged a dream_error event
            kinds = [k for k, _ in events]
            self.assertIn("dream_error", kinds)
        finally:
            app.dreamer = old_dreamer
            app.cognitive_lock = old_lock
            app.time = old_time
            app.push_event = old_push
            app.watch_status = old_watch
            _wm.is_asleep = old_is_asleep
            _wm.env_snapshot = old_env_snapshot
            app.last_interaction_time = old_interaction


if __name__ == "__main__":
    unittest.main()
