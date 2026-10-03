"""speech_ledger.py -- what was said, sentence by sentence, with how far it got (W12).

A sentence handed to the voice is `queued`; when the voice begins synthesis
it is `synthesis`; when the audio plays it is `played` or `cancelled` with
how many seconds were heard. A draft that never became a whole sentence is
never in here. The transcript of a turn is the sentences that were at least
queued; the delivered transcript is only those that played. Text completion
and audio completion are separate columns and stay so.
"""
from __future__ import annotations

import collections
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

STATUSES = ('queued', 'synthesis', 'playback_start', 'played', 'cancelled', 'not_played')


class SpeechLedger:
    def __init__(self, keep: int = 400):
        self._lock = threading.Lock()
        self.rows: collections.deque = collections.deque(maxlen=keep)
        self.current_turn: Optional[str] = None

    def begin_turn(self, turn_id: Optional[str] = None) -> str:
        with self._lock:
            self.current_turn = turn_id or f'turn-{uuid.uuid4().hex[:10]}'
            return self.current_turn

    def queued(self, text: str, *, source_generation_id: Optional[str] = None, turn_id: Optional[str] = None, now: Optional[float] = None) -> Dict[str, Any]:
        now = time.time() if now is None else now
        text = (text or '').strip()
        if not text:
            raise ValueError('an empty sentence is not queued')
        row = {'sentence_id': f'sent-{uuid.uuid4().hex[:10]}', 'turn_id': turn_id or self.current_turn, 'text': text,
               'source_generation_id': source_generation_id, 'created_time': now, 'queued_time': now, 'synthesis_time': None,
               'playback_start': None, 'playback_end': None, 'seconds_heard': None, 'cancellation_reason': None,
               'delivery_status': 'queued', 'text_complete': True, 'audio_complete': False}
        with self._lock:
            self.rows.append(row)
        return dict(row)

    def _find(self, text: str) -> Optional[Dict[str, Any]]:
        t = (text or '').strip()
        for row in reversed(self.rows):
            if row['text'] == t and row['delivery_status'] in ('queued', 'synthesis', 'playback_start'):
                return row
        return None

    def synthesis(self, text: str, *, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
        now = time.time() if now is None else now
        with self._lock:
            row = self._find(text)
            if row:
                row.update(synthesis_time=now, delivery_status='synthesis')
            return dict(row) if row else None

    def playback_started(self, *, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
        """The voice plays sentences in order; the one in synthesis starts."""
        now = time.time() if now is None else now
        with self._lock:
            for row in reversed(self.rows):
                if row['delivery_status'] == 'synthesis':
                    row.update(playback_start=now, delivery_status='playback_start')
                    return dict(row)
        return None

    def playback_ended(self, *, finished: bool, seconds: float, reason: str = '', now: Optional[float] = None) -> Optional[Dict[str, Any]]:
        now = time.time() if now is None else now
        with self._lock:
            for row in reversed(self.rows):
                if row['delivery_status'] == 'playback_start':
                    row.update(playback_end=now, seconds_heard=round(float(seconds), 3),
                               delivery_status='played' if finished else 'cancelled', audio_complete=bool(finished),
                               cancellation_reason=(reason or None) if not finished else None)
                    return dict(row)
        return None

    def close_turn(self, turn_id: Optional[str] = None) -> Dict[str, Any]:
        """Anything still queued at the end of a turn was not played."""
        turn_id = turn_id or self.current_turn
        with self._lock:
            n = 0
            for row in self.rows:
                if row['turn_id'] == turn_id and row['delivery_status'] in ('queued', 'synthesis'):
                    row['delivery_status'] = 'not_played'
                    n += 1
        return {'turn_id': turn_id, 'not_played': n}

    def turn_rows(self, turn_id: Optional[str] = None) -> List[Dict[str, Any]]:
        turn_id = turn_id or self.current_turn
        with self._lock:
            return [dict(r) for r in self.rows if r['turn_id'] == turn_id]

    def transcript(self, turn_id: Optional[str] = None, *, delivered_only: bool = False) -> str:
        rows = self.turn_rows(turn_id)
        if delivered_only:
            rows = [r for r in rows if r['delivery_status'] == 'played']
        return ' '.join(r['text'] for r in rows)

    def coverage(self, turn_id: str, *, intended_text: str, journal_text: str) -> Dict[str, Any]:
        """Do the intended words, the delivery rows and the durable turn agree? (T095)"""
        rows = self.turn_rows(turn_id)
        queued = [r['text'] for r in rows]
        played = [r['text'] for r in rows if r['delivery_status'] == 'played']
        missing_from_journal = [t for t in queued if t not in (journal_text or '')]
        not_intended = [t for t in queued if t not in (intended_text or '')]
        return {'turn_id': turn_id, 'sentences_queued': len(queued), 'sentences_played': len(played),
                'not_played': [r['text'] for r in rows if r['delivery_status'] in ('not_played', 'cancelled')],
                'missing_from_journal': missing_from_journal, 'queued_but_not_in_intended_text': not_intended,
                'consistent': not missing_from_journal and not not_intended,
                'note': 'agreement between the three records says nothing about whether the words were true'}


_LEDGER: Optional[SpeechLedger] = None


def ledger() -> SpeechLedger:
    global _LEDGER
    if _LEDGER is None:
        _LEDGER = SpeechLedger()
    return _LEDGER
