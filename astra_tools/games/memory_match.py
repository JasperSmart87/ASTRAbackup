"""Six hidden pairs. Only flipped or matched cards enter observations."""
import copy
import random
from ._table import Illegal

NAME = 'memory_match'
MAX_MOVES = 120
RULES = ('MEMORY MATCH. Twelve cards hide six pairs. PLAY: flip <1-12> reveals one card. '
         'Choose a second different card to attempt a pair. Matches stay face up; mismatches '
         'hide on the next flip. Remember observed positions. Win with as few pair attempts '
         'as possible. Six attempts is the best possible score. No undo or reset. '
         'PLAY: consider reviews only cards already observed and costs me no move.')


def new(seed):
    cards = ['sun', 'moon', 'leaf', 'star', 'wave', 'bird'] * 2
    random.Random(seed).shuffle(cards)
    return {'cards': cards, 'matched': [], 'visible': [], 'attempts': 0, 'observations': []}


def legal(state):
    blocked = set(state['matched']) | (set(state['visible']) if len(state['visible']) == 1 else set())
    return ['flip ' + str(i + 1) for i in range(12) if i not in blocked] + ['consider']


def consider(state, tokens=()):
    observations = [o for o in state['observations'] if o['position']-1 not in state['matched']]
    return 'Previously observed unmatched cards: ' + (', '.join(
        str(o['position']) + '=' + o['face'] for o in observations) or 'none')


def public(state):
    shown = set(state['matched']) | set(state['visible'])
    return {'cards': [{'position': i + 1, 'face': face if i in shown else None,
                       'matched': i in state['matched']} for i, face in enumerate(state['cards'])],
            'attempts': state['attempts'], 'pairs': len(state['matched']) // 2,
            'pairs_total': 6, 'observations': copy.deepcopy(state['observations'])}


def render(state):
    view = public(state)
    return (' '.join(str(c['position']) + ':' + (c['face'] or '?') for c in view['cards'])
            + f"\nPairs {view['pairs']}/6; pair attempts {view['attempts']}."
            + '\nPreviously observed cards: ' + ', '.join(
                str(c['position']) + '=' + c['face'] for c in view['observations']))


def act(state, tokens):
    if len(tokens) != 2 or tokens[0].lower() != 'flip':
        raise Illegal('Use flip followed by one card number, 1 to 12.')
    try:
        position = int(tokens[1]) - 1
    except ValueError:
        raise Illegal('Card positions are integers, 1 to 12.') from None
    if not 0 <= position < 12 or position in state['matched'] or (
            len(state['visible']) == 1 and position == state['visible'][0]):
        raise Illegal('Choose a different unmatched card, 1 to 12.')
    result = copy.deepcopy(state)
    if len(result['visible']) == 2:
        result['visible'] = []
    result['visible'].append(position)
    observed = {'position': position + 1, 'face': result['cards'][position]}
    if observed not in result['observations']:
        result['observations'].append(observed)
    message = f"Card {position + 1}: {result['cards'][position]}."
    if len(result['visible']) == 2:
        result['attempts'] += 1
        a, b = result['visible']
        if result['cards'][a] == result['cards'][b]:
            result['matched'].extend([a, b])
            message += ' Pair matched.'
        else:
            message += ' No match. Both will hide on the next flip.'
    return result, message + '\n' + render(result), 'won' if len(result['matched']) == 12 else None


def progress(state):
    return len(state['matched']) / 12
