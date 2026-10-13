"""Pure current-source request boundaries, without importing native stores.

Whole-native dispatch/checkpoint tests live in the accompanying guarded
integration proof; these cases protect the small request detector itself.
"""
import ast
from pathlib import Path
import re
from types import SimpleNamespace

import pytest


def routing_functions():
    path = Path(__file__).resolve().parents[1] / 'memory_agent.py'
    tree = ast.parse(path.read_text(encoding='utf-8'))
    names = {'_calculation_forbidden', 'wants_calculation', 'requested_tool_names',
             'wants_camera', 'wants_web_search'}
    constants = {'NOTEBOOK_TOOLS', 'TOOL_GROUPS'}
    nodes = [node for node in tree.body if (
        isinstance(node, ast.FunctionDef) and node.name in names or
        isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in constants
                                            for t in node.targets))]
    namespace = {'re': re, 'project_tools': SimpleNamespace(
        PROJECT_TOOL_NAMES=frozenset(), wants_projects=lambda text: False)}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec'), namespace)
    return SimpleNamespace(**namespace)


@pytest.fixture
def routing():
    return routing_functions()


@pytest.mark.parametrize('question', [
    '7×8', '7*8', '7 x 8', '(7 + 2) * 3', '-7 // 3', '0.1 + 0.2',
    'What is 7×8?', 'What is 7/8?', "What's 7+8?", 'How much is 7÷8?',
    'Please calculate 7*8.', 'Can you calculate 7×8?',
    'Use the calculator to compute 7*8.', 'Please execute calculate.',
    "Let's test your suggestion. What is 7×8? Please execute calculate and report its result.",
    'How should Astra calculate 7×8? Execute calculate and report the returned result.',
    'How should Astra calculate 7×8 with the calculator?',
    'Evaluate 0.1 + 0.2.',
])
def test_current_numeric_or_explicit_calculate_request_offers_tool(routing, question):
    assert routing.wants_calculation(question)
    assert 'calculate' in routing.requested_tool_names(question, include_body=False)


@pytest.mark.parametrize('question', [
    'Hello Astra.', 'That was calculatedly good.', 'An uncalculated risk.',
    'A calculator-shaped toy.', 'We are speaking arithmetically.',
    'What did you calculate earlier?', 'How did you use the calculator yesterday?',
    'I use calculate at work.', 'We called calculate 7×8 yesterday.',
    'What was 7×8 last time?', 'Recall the calculation on 7×8.',
    'The date is 7/8.', 'What is the date 7/8?', 'What is version 7/8?',
    'What is 2026-10-07?', '2026-10-07',
    'Read https://example.org/calculate/7×8.',
    'https://example.org/7*8', 'What is Model7x8?', 'Describe a 7x8 poster.',
    'Evaluate this project.', 'Compute a better plan.',
    'How does calculate work?', 'How do you calculate feelings?',
])
def test_mentions_history_dates_urls_and_product_names_do_not_arm_calculator(routing, question):
    assert not routing.wants_calculation(question)
    assert 'calculate' not in routing.requested_tool_names(question, include_body=False)


@pytest.mark.parametrize('question', [
    'Do not calculate 7×8.', "Don't calculate 7×8.",
    'What is 7×8? Do not use calculate.',
    'What is 7×8? Do not execute the calculate tool.',
    'What is 7×8? Do not use any tools.',
    'What is 7×8? No tool calls.', 'What is 7×8? No action.',
    'Explain 7×8 without executing calculate.',
    'What is 7×8? Never take any actions.',
])
def test_explicit_no_action_preserves_current_limit(routing, question):
    assert routing._calculation_forbidden(question)
    assert not routing.wants_calculation(question)
    assert 'calculate' not in routing.requested_tool_names(question, include_body=False)


def test_calculator_selection_preserves_learning_tool_group_and_body_opt_in(routing):
    names = routing.requested_tool_names('Read learning status and calculate 7×8.', include_body=False)
    assert names == {'read_learning_status', 'calculate'}
    names = routing.requested_tool_names('Read learning status. Please calculate 7×8.', include_body=False)
    assert names == {'read_learning_status', 'calculate'}
    assert routing.requested_tool_names('7×8') == {'read_body', 'calculate'}
