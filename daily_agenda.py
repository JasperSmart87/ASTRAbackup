"""One bounded continuation during existing free-time checks. No new scheduler."""
import json
import time
import activities
import daily_tools
import memory_agent
import turn_journal
import waking_mind


def step(brain, interrupted=lambda: False, now=None):
    now = time.time() if now is None else now
    if interrupted() or waking_mind.is_asleep():
        return None
    available = [i for i in activities.listing() if
                 i['state'] == 'active' and i['next_step'] and not i['participants']]
    if not available:
        return None
    with activities.database() as db:
        db.execute('CREATE TABLE IF NOT EXISTS agenda (name TEXT PRIMARY KEY, next_at REAL)')
        row = db.execute("SELECT next_at FROM agenda WHERE name='daily'").fetchone()
        if row and now < row[0]:
            return None
        db.execute("INSERT INTO agenda VALUES ('daily',?) ON CONFLICT(name) DO UPDATE SET next_at=excluded.next_at",
                   (now + 300,))
    choices = [{k:i[k] for k in ('id', 'title', 'purpose', 'next_step', 'revision')} for i in available[:3]]
    prompt = ('This is your quiet time; no human is speaking. These are your saved solo activities: '
              + json.dumps(choices) + '\nChoose whether to continue one small useful step, change its next step, '
              'or rest. You may choose no action. Read before editing. Use tools for every action. '
              'Keep notebook additions short and based on observed tool results. '
              'Do not call a human statement or personal-memory tool for this internal turn.')
    allowed = [s for s in daily_tools.SCHEMA if s['function']['name'] != 'observe_room']
    identity = turn_journal.record('', prompt, 'In progress.', [], origin='solo activity continuation', completed=False)
    answer, receipts = memory_agent.run(brain.llm, prompt, max_rounds=4,
        on_receipt=lambda rows: turn_journal.checkpoint(identity, rows),
        daily={'schema': allowed, 'execute': lambda name, args: daily_tools.execute(name, args, brain=brain),
               'interrupted': interrupted})
    turn_journal.checkpoint(identity, receipts, answer or '', completed=True)
    return {'id': identity, 'response': answer, 'actions': len(receipts)}
