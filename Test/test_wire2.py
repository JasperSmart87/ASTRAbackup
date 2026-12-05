"""Wiring tier 2 (2026-10-12): each reconnected function runs at its switch's
default and the old path is unchanged at 0."""
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


# ---------------------------------------------------------------- recent_clips
def _session(now):
    heard = [{'text': f'clip {i}', 'at': now - 100 + i * 10, 'kind': 'transcript', 'source': {}} for i in range(10)]
    return {'id': 's1', 'title': 't', 'heard': heard, 'looks': [], 'audio_source': {}}


def test_recent_clips_feeds_live_evidence(monkeypatch):
    import watch_memory as wm
    now = time.time()
    monkeypatch.setattr(wm, 'snapshot', lambda: _session(now))
    monkeypatch.setattr(time, 'time', lambda: now)
    monkeypatch.delenv('ASTRA_WATCH_RECENT_CLIPS', raising=False)
    ev = wm.live_evidence()
    texts = [h['text'] for h in ev['audio_transcripts']]
    assert texts == [f'clip {i}' for i in range(4, 10)]  # whole clips within 60 s, oldest first
    assert ev['audio_context_window']['window_seconds'] == 60


def test_recent_clips_off_is_old_pick(monkeypatch):
    import watch_memory as wm
    now = time.time()
    monkeypatch.setattr(wm, 'snapshot', lambda: _session(now))
    monkeypatch.setattr(time, 'time', lambda: now)
    monkeypatch.setenv('ASTRA_WATCH_RECENT_CLIPS', '0')
    ev = wm.live_evidence()
    assert [h['text'] for h in ev['audio_transcripts']] == [f'clip {i}' for i in range(5, 10)]
    assert 'audio_context_window' not in ev


# ---------------------------------------------------------------- compile_command
def test_compile_recent_commands(tmp_path, monkeypatch):
    import action_outbox, episodes
    monkeypatch.setattr(episodes, 'PATH', tmp_path / 'episodes.sqlite3')
    monkeypatch.setattr(action_outbox, 'PATH', tmp_path / 'outbox.sqlite3')
    rows = [{'request_id': 'req-a', 'command_id': 'cmd-1', 'issue_time': 10.0, 'expiry': 70.0, 'status': 'completed',
             'source': 'native', 'authorisation': 'native choice'},
            {'request_id': 'req-b', 'command_id': None, 'issue_time': 11.0, 'status': 'queued', 'source': 'native'}]
    monkeypatch.setattr(action_outbox, 'recent', lambda limit=20: rows)
    seen = []
    def history(limit=8, command_id=None, since=0, publisher_id=None):
        seen.append(command_id)
        return [{'command_id': 'cmd-1', 'at': 12.0, 'event_id': 'e1', 'outcome': 'completed'}]
    ids = episodes.compile_recent_commands(limit=4, history=history)
    assert ids == ['ep-cmd-req-a'] and seen == ['cmd-1']
    assert episodes.recent(5, kind='command')[0]['coverage'] == {'receipts': 1}
    assert episodes.compile_recent_commands(limit=4, history=history) == ['ep-cmd-req-a']  # idempotent


# ---------------------------------------------------------------- set_goal_status
def _compass(monkeypatch, wants):
    import compass
    c = object.__new__(compass.Compass)
    c._lock = threading.RLock()
    c._wants = list(wants)
    monkeypatch.setattr(c, '_save', lambda: None, raising=False)
    return c


def test_removed_want_abandons_its_goal(tmp_path, monkeypatch):
    import intentions
    monkeypatch.setattr(intentions, 'PATH', tmp_path / 'intentions.sqlite3')
    monkeypatch.delenv('ASTRA_GOAL_STATUS_MIRROR', raising=False)
    g = intentions.propose('learn to paint skies', origin='native')
    intentions.adopt(g['goal_id'], decision_id='compass_want', by='native', activate=False)
    c = _compass(monkeypatch, [{'want': 'learn to paint skies', 'gate': 'am I sharing what I paint?'}])
    assert c.remove_want('learn to paint skies').startswith('SUCCESS')
    assert intentions.goals()[0]['status'] == 'abandoned'


def test_removed_want_switch_off(tmp_path, monkeypatch):
    import intentions
    monkeypatch.setattr(intentions, 'PATH', tmp_path / 'intentions.sqlite3')
    monkeypatch.setenv('ASTRA_GOAL_STATUS_MIRROR', '0')
    g = intentions.propose('learn to paint skies', origin='native')
    intentions.adopt(g['goal_id'], decision_id='compass_want', by='native', activate=False)
    c = _compass(monkeypatch, [{'want': 'learn to paint skies', 'gate': 'am I sharing what I paint?'}])
    c.remove_want('learn to paint skies')
    assert intentions.goals()[0]['status'] == 'waiting'


# ---------------------------------------------------------------- novelty nudge
class _Oracle:
    def boredom(self):
        return 0.0


class _Omega:
    oracle = _Oracle()

    def exploration_pressure(self, lo, hi):
        return 0.30


class _Brain:
    state = None
    frontier = None


def _hobby():
    import dream
    fake = type('D', (), {'omega': _Omega(), 'brain': _Brain()})()
    return dream.Subconscious._hobby_probability(fake)


def test_novelty_nudge_on(monkeypatch):
    import trait_influence
    monkeypatch.delenv('ASTRA_NOVELTY_NUDGE', raising=False)
    monkeypatch.setattr(trait_influence.TraitInfluence, 'frontier_novelty_nudge', lambda self, p, lo=0.0, hi=0.08: p + 0.05)
    assert _hobby() == pytest.approx(0.35)


def test_novelty_nudge_off(monkeypatch):
    import trait_influence
    monkeypatch.setenv('ASTRA_NOVELTY_NUDGE', '0')
    monkeypatch.setattr(trait_influence.TraitInfluence, 'frontier_novelty_nudge', lambda self, p, lo=0.0, hi=0.08: p + 0.05)
    assert _hobby() == pytest.approx(0.30)


# ---------------------------------------------------------------- rollback CLI
def test_ops_rollback_learner_and_claim(tmp_path, monkeypatch, capsys):
    import predictions
    from tools import astra_ops
    monkeypatch.setattr(predictions, 'PATH', tmp_path / 'predictions.sqlite3')
    monkeypatch.delenv('ASTRA_OPS_ROLLBACK', raising=False)
    calls = []
    monkeypatch.setattr(predictions.TableLearner, 'rollback', lambda self, v: calls.append((self.name, v)) or {'version': v})
    monkeypatch.setattr(predictions, 'rollback_claim', lambda cid, v: calls.append((cid, v)) or {'claim_id': cid, 'version': 9})
    assert astra_ops.main(['rollback', 'learner', 'rest', '--version', '2']) == 0
    assert astra_ops.main(['rollback', 'claim', 'c1', '--version', '1']) == 0
    assert calls == [('rest', 2), ('c1', 1)]
    assert '[ROLLBACK]' in capsys.readouterr().err


def test_ops_rollback_switch_off(monkeypatch):
    from tools import astra_ops
    monkeypatch.setenv('ASTRA_OPS_ROLLBACK', '0')
    assert astra_ops.main(['rollback', 'learner', 'rest', '--version', '2']) == 2
