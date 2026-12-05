"""ASTRA_SOLO_BUDGET_FACT (Wren P4, 22 Oct 2026; default 1, 0 = before).

A quiet (solo) turn has a budget of action rounds (8 on 22 Oct), then one wrap-up round. Before this, each
round said "This bounded opportunity has N action rounds remaining" with steering ("keep the step small ...
then call finish_task"; at 3 or fewer "do not start another investigation"; at 2 or fewer with
ASTRA_SOLO_WRAPUP_SAVE "save now instead of using more tools"). It never said what happens when the rounds run
out. With this switch the round says it as a fact, the way ASTRA_PAINT_BUDGET_FACT does for a paint sitting:
the round number, the rounds left, what the wrap-up round allows, and the options. Nothing is ordered; the
tools, the budget and the wrap-up round itself are unchanged. The wrap-up round's own text is unchanged.
"""
import os


def on():
    return str(os.environ.get('ASTRA_SOLO_BUDGET_FACT', '1')).strip().lower() not in ('0', 'off', 'false', 'no')


def line(round_index, max_rounds, wrapup=True, wrapup_tools=()):
    r = max(1, int(round_index))
    n = max(1, int(max_rounds))
    left = max(0, n - r + 1)
    s = f'\nThis quiet turn (fact): action round {r} of {n}; {left} left, counting this one.'
    tools = ', '.join(wrapup_tools or ())
    if wrapup:
        s += ((f' After round {n} comes one wrap-up round in which only {tools} can run; then the turn ends. '
               if tools else f' After round {n} comes one wrap-up round; then the turn ends. ')
              + 'My notebooks stay as they are unless I save a note, and an open canvas stays open.')
    else:
        s += f' After round {n} the turn ends.'
    s += (' Options at any round: carry on with my work; save a note of what I observed and my next step '
          '(update_activity); pause the activity (set_activity_review); or stop (finish_task).')
    if left == 1:
        s += ' This is my last action round.'
    s += ' Measured expressions and values are copied exactly as measured.'
    return s
