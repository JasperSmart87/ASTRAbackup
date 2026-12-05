"""Real native view regressions, with no live server or stored body mutation."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent


class NativeViewLifecycleTests(unittest.TestCase):
    def test_hidden_old_view_releases_only_by_ordinary_body_lease_expiry(self):
        spec = importlib.util.spec_from_file_location('body_lease_view_fixture', ROOT / 'body_telemetry.py')
        body = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(body)
        def packet(identity):
            return {'publisher': {'id': identity}, 'bodySchema': {'measurementVersion': 6}}
        research = types.SimpleNamespace(is_canonical=lambda: True)
        envelope = types.SimpleNamespace(body_packet_envelope=lambda *args, **kwargs: {})
        writes = []
        with patch.dict(sys.modules, {'research': research, 'evidence_contract': envelope}):
            old = body.record(packet('chat-portrait'), writes.append, now=100)[1]
            self.assertTrue(old['accepted'])
            refused = body.record(packet('body-room'), writes.append, now=109.9)[1]
            self.assertFalse(refused['accepted'])
            self.assertEqual(refused['reason'], 'another_vessel_is_reporting')
            # A hidden portrait stops heartbeat. No force-release or shared ID.
            self.assertIsNone(body.owner(now=110.1))
            new = body.record(packet('body-room'), writes.append, now=110.1)[1]
            self.assertTrue(new['accepted'])
            self.assertGreater(new['ownership_epoch'], old['ownership_epoch'])
            refused = body.record(packet('chat-portrait'), writes.append, now=110.2)[1]
            self.assertFalse(refused['accepted'])
            self.assertEqual(len(writes), 2)
            self.assertEqual(body.owner(now=110.2), 'body-room')

    def test_actual_native_javascript_lifecycle(self):
        node = os.environ.get('NOVA_TEST_NODE') or shutil.which('node')
        if not node:
            self.skipTest('Node.js unavailable; run test_native_view_lifecycle.mjs explicitly')
        result = subprocess.run([node, '--test', str(ROOT / 'Test/test_native_view_lifecycle.mjs')],
                                capture_output=True, text=True, timeout=25)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
