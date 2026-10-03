"""The spoken stream and the final reply use one sentence ledger."""
from unittest.mock import Mock

from conversation_reply import SentenceDelivery, finish
from speech_early import plan_delivery


def test_partial_bold_heading_waits_and_is_not_spoken_twice():
    heard = []
    delivery = SentenceDelivery(heard.append)
    raw = ('First, assess the available inputs.\n\n'
           '### **1. Real-World Interaction and Feedback**\n'
           'Sensors can supply new observations.\nDONE')
    for char in raw:
        delivery.feed(char)
    text, status = finish(Mock(), 'What is needed?', 'Astra', raw,
                          emit=delivery.emit)
    assert status == 'done'
    assert delivery.transcript(text) == text
    assert heard.count('First, assess the available inputs.') == 1
    assert heard.count('### 1.') == 1
    assert not any('**' in sentence for sentence in heard)
    assert sum('Sensors can supply new observations.' in sentence
               for sentence in heard) == 1
    to_play, _, chat, note = plan_delivery(text, ' '.join(heard), '', True)
    assert to_play == ''
    assert chat == text
    assert 'diverged' not in note


def test_bold_marker_already_spoken_is_ignored_when_final_text_is_compared():
    heard = []
    delivery = SentenceDelivery(heard.append)
    delivery.awaiting_final = ['### **1.']
    delivery.emit('### 1.')
    assert heard == []
    assert delivery.awaiting_final == []
    to_play, _, chat, note = plan_delivery('### 1. The next point.',
                                           '### **1.', '', True)
    assert to_play == 'The next point.'
    assert chat == '### 1. The next point.'
    assert 'diverged' not in note


def test_dropped_streamed_heading_does_not_repeat_every_later_sentence():
    heard = []
    delivery = SentenceDelivery(heard.append)
    delivery.awaiting_final = ['Draft heading.', 'The first point.', 'The next point.']
    delivery.emit('The first point.')
    delivery.emit('The next point.')
    assert heard == []
    assert delivery.awaiting_final == []
