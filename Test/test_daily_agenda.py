import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch, Mock
import activities
import daily_agenda
import turn_journal
import waking_mind


class DailyAgendaTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        for module, attribute, value in [(activities, 'PATH', root/'activities.sqlite3'),
                                          (turn_journal, 'PATH', root/'turns.sqlite3')]:
            target = patch.object(module, attribute, value)
            target.start()
            self.addCleanup(target.stop)
        target = patch.object(waking_mind, 'is_asleep', return_value=False)
        target.start()
        self.addCleanup(target.stop)

    def test_no_activity_or_human_interruption_does_not_call_model(self):
        brain = Mock()
        self.assertIsNone(daily_agenda.step(brain))
        item = activities.create('Notebook', 'Explore')
        activities.change(item['id'], 1, 'save', next_step='Inspect the easel')
        self.assertIsNone(daily_agenda.step(brain, interrupted=lambda: True))
        brain.llm.query_tools.assert_not_called()

    def test_quiet_choice_is_recorded_and_cooldown_survives_new_call(self):
        item = activities.create('Notebook', 'Explore')
        activities.change(item['id'], 1, 'save', next_step='Inspect the easel')
        with patch.object(daily_agenda.memory_agent, 'run', return_value=('I choose no action.', [])) as run:
            self.assertIsNotNone(daily_agenda.step(Mock(), now=1000))
            self.assertIsNone(daily_agenda.step(Mock(), now=1050))
            run.assert_called_once()
        self.assertEqual(turn_journal.recent()[0]['origin'], 'solo activity continuation')
        self.assertEqual(activities.get(item['id'])['revision'], 2)

    def test_paused_activity_is_not_resumed_without_user_request(self):
        item = activities.create('Notebook', 'Explore')
        activities.change(item['id'], 1, 'pause', next_step='Inspect the easel')
        brain = Mock()
        self.assertIsNone(daily_agenda.step(brain))
        brain.llm.query_tools.assert_not_called()
