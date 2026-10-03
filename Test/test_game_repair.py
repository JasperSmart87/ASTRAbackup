from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import game_repair


class GameRepairTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.source = game_repair.TARGET.read_text(encoding='utf-8')
        self.target = root/'sokoban.py'
        self.target.write_text(self.source, encoding='utf-8')
        for key, value in [('TARGET', self.target), ('EVIDENCE', root/'evidence')]:
            p = patch.object(game_repair, key, value)
            p.start()
            self.addCleanup(p.stop)

    def test_bad_candidate_is_rejected_without_touching_source(self):
        result = game_repair.tool('propose', 'return "\\n".join([head] + lines + tail)', 'return ""')
        self.assertFalse(result['applied'])
        self.assertEqual(result['after']['passed'], 0)
        self.assertEqual(self.target.read_text(encoding='utf-8'), self.source)

    def test_candidate_cannot_change_another_function(self):
        with self.assertRaises(ValueError):
            game_repair.tool('propose', 'def progress(', 'def changed_progress(')
        self.assertEqual(self.target.read_text(encoding='utf-8'), self.source)

    def test_candidate_cannot_escape_to_module_scope(self):
        with self.assertRaises(ValueError):
            game_repair.tool('propose', 'return "\\n".join([head] + lines + tail)',
                             'return ""\n\ndef unrelated():\n    return 1')
        self.assertEqual(self.target.read_text(encoding='utf-8'), self.source)
