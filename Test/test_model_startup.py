import concurrent.futures
import unittest
from unittest.mock import patch
import local_runtime
import llm


class ModelStartupTests(unittest.TestCase):
    def test_dependency_bootstrap_runs_once_for_concurrent_loaders(self):
        with patch.object(local_runtime, '_DEPENDENCIES_READY', False), \
             patch.object(local_runtime.importlib, 'import_module') as imported:
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(lambda _: local_runtime.prepare_dependencies(), range(16)))
            self.assertEqual([call.args[0] for call in imported.call_args_list],
                             ['accelerate', 'accelerate.big_modeling', 'accelerate.state'])

    def test_failed_dependency_import_can_retry(self):
        with patch.object(local_runtime, '_DEPENDENCIES_READY', False), \
             patch.object(local_runtime.importlib, 'import_module', side_effect=ImportError('not ready')):
            with self.assertRaises(ImportError):
                local_runtime.prepare_dependencies()
            self.assertFalse(local_runtime._DEPENDENCIES_READY)

    def test_reply_cache_includes_all_identity_evidence_and_history(self):
        prefix = 'same instructions ' * 30
        self.assertNotEqual(llm._cache_key('generic', prefix+'Rowan', 'Who am I?'),
                            llm._cache_key('generic', prefix+'Morgan', 'Who am I?'))
        self.assertNotEqual(llm._cache_key('generic', prefix, 'same prompt', [{'content': 'old'}]),
                            llm._cache_key('generic', prefix, 'same prompt', [{'content': 'new'}]))
