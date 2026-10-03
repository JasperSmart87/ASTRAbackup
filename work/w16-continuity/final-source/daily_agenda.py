"""One bounded continuation during existing free-time checks. No new scheduler."""
import json
import time
import activities
import daily_tools
import memory_agent
import turn_journal
import waking_mind


def _intention_facts():
    """The few whitelisted facts a trigger may read: current body quantities
    with their observed times. Nothing else is handed to a trigger."""
    try:
        import body_sense
        sensed = body_sense.read()
        inside = sensed.get('internal', {}) if isinstance(sensed, dict) else {}
        levels = inside.get('levels', {}) if inside.get('available') else {}
        stamp = inside.get('sampled_at')
        return {'quantities': {k: {'value': v, 'observed_time': stamp} for k, v in levels.items()
                               if isinstance(v, (int, float))}}
    except Exception:  # noqa: BLE001
        return {}


def step(brain, interrupted=lambda: False, now=None):
    now = time.time() if now is None else now
    if interrupted() or waking_mind.is_asleep():
        return None
    available = [i for i in activities.listing() if activities.ready_for_review(i, now)]
    # W06: commitments whose condition was met are an invitation to decide,
    # raised here, on the existing free-time check, not by a new scheduler.
    try:
        import intentions
        intentions.evaluate(now=now, facts=_intention_facts(), events=[])
        due = intentions.open_opportunities()
    except Exception:  # noqa: BLE001
        due = []
    if not available and not due:
        return None
    with activities.database() as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS agenda (name TEXT PRIMARY KEY, next_at REAL)')
        row = db.execute("SELECT next_at FROM agenda WHERE name='daily'").fetchone()
        if row and now < row[0]:
            return None
        db.execute("INSERT INTO agenda VALUES ('daily',?) ON CONFLICT(name) DO UPDATE SET next_at=excluded.next_at",
                   (now + 300,))
    choices = [{k:i.get(k) for k in ('id', 'title', 'purpose', 'state', 'next_step', 'revision', 'review_at')} for i in available[:3]]
    # W07: everything eligible is a candidate with its provenance; one is focal
    # this cycle, chosen fairly; the focus is broadcast to consumers that report
    # what changed in them. The choice of what to DO stays hers.
    # W09: recent timed rests become episodes (idempotent; revisions kept).
    try:
        import episodes
        episodes.compile_recent_rests(limit=4)
        # W10: the rest regularity is learned from those episodes only, refitted
        # as a new version, and pending rest predictions are settled from the
        # rows' own endpoints.
        import predictions, recovery_memory
        learned = predictions.learn_from_rest_episodes(episodes.recent(8, kind='timed_rest'))
        if learned['observations_added']:
            predictions.TableLearner(predictions.REST_LEARNER).fit(note='quiet-time refit from rest episodes')
        predictions.resolve_rest_predictions(recovery_memory.recent(limit=4, now=now))
    except Exception:  # noqa: BLE001
        pass
    focal, focus_line, pressure_items = None, '', []
    try:
        import workspace
        space = workspace.default()
        for item in available:
            due_at = item.get('review_at')
            space.offer(workspace.Candidate('activity', item['id'], producer='activities',
                policy='review_due' if item.get('state') == 'paused' else 'active_activity',
                event_id=f"review_at:{due_at}" if due_at else None, eligible_at=float(due_at or now),
                title=item.get('title', ''), payload={'state': item.get('state'), 'revision': item.get('revision')}))
        # W11: pressures in her body, the machine and her working room are
        # candidates too, with their provenance. They invite; they do not act.
        try:
            import resources
            pressure_items = resources.pressures(resources.families(now=now), now=now)
            for cand in resources.to_candidates(pressure_items):
                space.offer(cand)
        except Exception:  # noqa: BLE001
            pressure_items = []
        for o in due:
            space.offer(workspace.Candidate('commitment', o['intention_id'], producer='intentions', policy=o['kind'],
                event_id=o.get('trigger_id'), eligible_at=float(o.get('raised_at') or now), is_commitment=True,
                title=o['kind'], payload={'opportunity_id': o['opportunity_id']}))
        space.subscribe('ledger', _ledger_consumer)
        space.subscribe('intentions', _intentions_consumer)
        focal = space.select(now=now)
        if focal is not None:
            facts = _intention_facts()
            space.broadcast(focal, {'quantities': facts.get('quantities', {}), 'now': now})
            focus_line = ('\nIn focus this cycle: ' + (focal.get('title') or focal['ref'])
                          + f" (eligible because {focal['policy']}). The others are listed for context only.\n")
    except Exception:  # noqa: BLE001
        focal, focus_line = None, ''
    commitments = ''
    try:
        import resources
        pressure_text = resources.describe_for_prompt(pressure_items) if pressure_items else ''
        quiet = resources.scheduler()
        quiet.opened(now)
    except Exception:  # noqa: BLE001
        pressure_text = ''
    if pressure_text:
        commitments += chr(10) + pressure_text + chr(10)
    if due:
        try:
            import intentions
            commitments = '\n' + intentions.describe_for_prompt(due[:3]) + '\n'
        except Exception:  # noqa: BLE001
            commitments = ''
    prompt = ('This is your quiet time; no human is speaking. These are your saved solo activities: '
              + json.dumps(choices) + focus_line + commitments + '\nChoose whether to continue one small useful step, change its next step, '
              'or rest. You may choose no action. Read before editing. Use tools for every action. '
              'Keep notebook additions short and based on observed tool results. '
              'A due review invites a decision; it does not resume paused work or prove a condition occurred. '
              'Do not call a human statement or personal-memory tool for this internal turn.')
    allowed = [s for s in daily_tools.SCHEMA if s['function']['name'] != 'observe_room']
    identity = turn_journal.record('', prompt, 'In progress.', [], origin='solo activity continuation', completed=False)
    if due:
        try:
            import intentions
            intentions.mark_presented([o['opportunity_id'] for o in due[:3]], identity)
        except Exception:  # noqa: BLE001
            pass
    statements = []
    latest_receipts = []
    def checkpoint(rows):
        latest_receipts[:] = rows
        turn_journal.checkpoint(identity, rows, model_statements=statements)
    def retain_statement(text):
        statements.append({'text': text, 'at': time.time(),
                           'source': 'native model output without tool calls',
                           'verified': False})
        turn_journal.checkpoint(identity, latest_receipts, model_statements=statements)
    # Reading the plan, checking its condition, selecting tools and observing
    # can consume four rounds before the model has any chance to revise it.
    answer, receipts = memory_agent.run(brain.llm, prompt, max_rounds=8,
        on_receipt=checkpoint,
        daily={'schema': allowed, 'execute': lambda name, args: daily_tools.execute(name, args, brain=brain),
               'interrupted': interrupted, 'on_model_statement': retain_statement,
               'selective_tools': True, 'autonomous': True})
    turn_journal.checkpoint(identity, receipts, answer or '', completed=True, model_statements=statements)
    # W07: what path the cycle took, what was done, and what is still open.
    try:
        import workspace
        outcome = workspace.outcome_from_receipts(receipts, interrupted=bool(interrupted()))
        progress = [f"{(r.get('call') or {}).get('name') or (r.get('arguments') or {}).get('action')}: ok"
                    for r in receipts if r.get('success')]
        outstanding = [s['text'][:120] for s in statements if not s.get('verified')]
        if outcome['outcome'] in ('incomplete', 'interrupted'):
            outstanding.append(outcome.get('reason', outcome['outcome']))
        cont = workspace.continuation(progress=progress, outstanding=outstanding,
                                      native_finished=any((r.get('arguments') or {}).get('action') == 'finish_task' for r in receipts))
        workspace.default().record_cycle({'turn_id': identity, 'at': time.time(), 'focal': dict(focal) if focal else None,
                                          'outcome': outcome, 'continuation': cont})
    except Exception:  # noqa: BLE001
        pass
    return {'id': identity, 'response': answer, 'actions': len(receipts)}


def _ledger_consumer(message):
    """The focus is an event in the continuity ledger: which item, why, from which event."""
    import continuity_ledger, evidence_contract as ec
    f = message['focal']
    r = continuity_ledger.append(ec.envelope('focus', {'candidate_id': f.get('candidate_id'), 'kind': f.get('kind'), 'ref': f.get('ref'),
                                                       'policy': f.get('policy'), 'event_id': f.get('event_id')},
                                             producer_id='workspace', source_category='system',
                                             dedup_key=f"focus:{f.get('candidate_id')}"))
    return {'ledger_sequence': r.get('committed_sequence')} if r.get('accepted') else None


def _intentions_consumer(message):
    """Focal evidence reaches the commitments: a focus on an item is an event
    a trigger may name, and the body quantities are the facts."""
    import intentions
    f = message['focal']
    raised = intentions.evaluate(now=message['evidence'].get('now'), facts={'quantities': message['evidence'].get('quantities', {})},
                                 events=[{'event_id': f"focus:{f.get('candidate_id')}", 'event_type': f"focus_{f.get('kind')}"}])
    return {'opportunities_raised': len(raised)} if raised else None
