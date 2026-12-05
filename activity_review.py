"""Coordinate the existing daily agenda without creating a second thinker."""

def run(*, lock, available, brain):
    if not available() or not lock.acquire(blocking=False):
        return None
    try:
        if not available():
            return None
        if __import__('os').environ.get("ASTRA_RESEARCH_AWAKE", "0").strip() == "1":
            import research_awake
            research_awake.note_free()
        import daily_agenda
        import waking_mind   # ASTRA_SLEEP_AFTER_TURN: the dark-and-quiet sleep waits for this turn (no-op at 0)
        with waking_mind.sleep_waits():
            return daily_agenda.step(brain, interrupted=lambda: not available(), allow_discovery=True)
    finally:
        lock.release()


def recent(limit=10):
    """Use the authoritative turn journal; a review is not a completed activity."""
    import turn_journal
    rows = turn_journal.recent(100)
    return [{'id': row['id'], 'at': row['at'],
             'status': ('interrupted' if row.get('interrupted') else
                        {'rest_chosen': 'rest chosen', 'sleep_chosen': 'sleep chosen', 'opportunity_withdrawn': 'yielded',
                         'incomplete': 'incomplete'}.get(row.get('end_reason'),
                            'reviewed' if row.get('completed') else 'started')),
             'actions': len(row.get('receipts', [])),
             'end_reason': row.get('end_reason'),
             'response': row.get('response', '')}
            for row in rows if row.get('origin') in ('solo activity continuation', 'self-directed quiet choice',
                                                    'self-directed voice choice')][:limit]
