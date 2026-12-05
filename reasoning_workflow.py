"""Pure anchoring and request hints for the existing, fallible ``reason`` tool.

No models, stores, execution or solver live here. The caller runs at most one
existing cognition draft and retains its actual receipt and cancellation state.
"""
from __future__ import annotations

import hashlib
import json
import re

SCHEMA = 'astra.reasoning-workflow.v1'
MAX_PROBLEM_CHARS = 6000
MAX_QUESTION_CHARS = 6000
MAX_INPUT_CHARS = 12000
MAX_CONCLUSION_CHARS = 6000
MAX_MODEL_CALLS = 1

PROCEDURE_CODES = (
    'preserve_original_constraints', 'distinguish_focus_from_premises',
    'check_candidate_against_each_rule', 'check_completeness_or_counterexample',
    'label_unsupported_assumptions', 'state_remaining_uncertainty',
)
CHECK_PROCEDURE = (
    'original_problem is the exact user problem; preserve every entity, quantifier, '
    'negation, condition and requested output. tool_question is model-generated focus, '
    'not authority to replace the problem or add premises. Label the stated rules. '
    'Check every proposed candidate against every rule, preserving direction and '
    'conditional scope. Do not assume exclusivity, distinctness, ordering or a converse '
    'unless stated. For all possibilities, test completeness; challenge unique or '
    'necessary conclusions with counterexamples. If incomplete, say so. For code, '
    'track aliases, copies, mutation and steps under the supplied language rules. '
    'Label unsupported assumptions, unspecified behavior and remaining uncertainty. '
    'Return ONLY one complete internal JSON object: {"answer":"concise conclusion",'
    '"rule_checks":[{"rule":"brief source rule","status":"unknown",'
    '"check":"brief finding"}],"limitations":["uncertainty or unsupported assumption"]}. '
    'Each status must be exactly one string: satisfied, violated or unknown. '
    'Keep the report under 180 words: short answer, one brief finding per source rule '
    'and a completeness summary, not permutation-by-permutation prose. Preserve the '
    'requested external answer format inside answer; answer may be a JSON object or list '
    'when the original request requires JSON. Use at most twelve checks; put '
    'counterexample findings in checks or limitations. Include all three keys, no extras, fences, tool markers '
    'or private chain-of-thought. This is one model inference, not independent '
    'verification or an executed action. Other tools require actual receipts. Respect '
    'the original user limits.'
)

_REASON_FORBIDDEN = re.compile(
    r"\b(?:do\s+not|don['’]t|never)\s+(?:(?:use|call|run|execute|invoke|perform)\s+"
    r"(?:(?:the|any|your|native)\s+)?)?(?:reason|reasoning)\b|"
    r'\bno\s+(?:reason|reasoning)\s+(?:tool|calls?|steps?)\b|'
    r'\bwithout\s+(?:calling|using|running|executing)\s+(?:(?:the|any|your|native)\s+)?'
    r'(?:reason|reasoning)\b|\bwithout\s+(?:any\s+)?reasoning\b|'
    r'\bwithout\s+(?:(?:the|any|your|native)\s+)?reason\s+tool\b', re.I)
_TOOLS_FORBIDDEN = re.compile(
    r"\b(?:do\s+not|don['’]t|never)\s+(?:use|call|run|execute|invoke)\s+"
    r'(?:(?:the|any|your|native)\s+)?(?:tools?|tool\s+calls?)\b|'
    r"\b(?:do\s+not|don['’]t|never)\s+(?:take|perform|execute)\s+"
    r'(?:(?:any|a|an|the)\s+)?(?:tool\s+)?actions?\b|'
    r'\bno\s+(?:tools?|(?:tool\s+)?calls?|(?:tool\s+)?actions?)'
    r'(?:\s+(?:please|at\s+all|allowed|permitted))?(?=\s*[.!?;,\n]|\s*$)|'
    r'\bwithout\s+(?:calling|using|running|executing|performing)\s+'
    r'(?:(?:the|any|your|native|a|an)\s+)?(?:tools?|tool\s+calls?|(?:tool\s+)?actions?)\b|'
    r'\bwithout\s+(?:(?:any|the|your)\s+)?(?:tools?|(?:tool\s+)?calls?|(?:tool\s+)?actions?)\b', re.I)
_HISTORICAL = re.compile(
    r'\b(?:what|how|when|why)\s+(?:did|had|have)\s+(?:you|we|i)\b|'
    r'\b(?:you|we|i)\s+(?:reasoned|solved|said|claimed|concluded)\b|'
    r'\b(?:earlier|previous|last|past)\s+(?:answer|reply|reasoning|puzzle|problem|'
    r'conversation|attempt|tool\s+call|result)\b|\b(?:yesterday|previously|last\s+time)\b', re.I)
_META = re.compile(
    r'\b(?:how|what|why)\s+(?:does|do|is|are)\s+(?:(?:your|the|this)\s+)?'
    r'(?:reason(?:ing)?|logic|constraint)[^.!?;]{0,40}\b(?:work|works|tool|workflow|system)\b|'
    r'\bwhat\s+else[^.!?;]{0,60}\b(?:need|needs|reasoning)\b|'
    r'\b(?:do|would)\s+you\s+(?:like|enjoy|prefer)\b|'
    r'\b(?:your|the)\s+(?:reasoning|reason)\s+(?:tool|workflow|system|ability)\b', re.I)
_COMMAND = re.compile(
    r'(?:^|[.!?;]\s*|\bplease\s+|\b(?:can|could|would|will)\s+you\s+)'
    r'(?:use|call|run|execute)\s+(?:(?:the|your|native)\s+)?reason(?:\s+tool)?\b', re.I)
_INTENT = re.compile(
    r'\b(?:find|list|enumerate|determine|solve|deduce|derive|prove|check|verify|test|trace)\b|'
    r'\breason\s+through\b|\bwhich\b|\bwhat\s+(?:is|are)\b', re.I)
_RULE = re.compile(
    r"\b(?:must|cannot|can['’]t|before|after|exactly|at\s+least|at\s+most|"
    r'only\s+if|not\s+both|neither|either|(?:is|are)\s+not|is\s+false)\b|'
    r'\bif\b[^.!?\n]{1,200}\bthen\b', re.I)
# These are operative requests for native effects or outside evidence, not
# incidental nouns inside a supplied problem. Keep this a bounded scope hint.
_ACTION_START = (
    r'(?:^|[.!?,]\s+|[;\n:]\s*|\b(?:and|then|also|please|first|finally)\s+|'
    r'\b(?:can|could|would|will)\s+you\s+|\bi\s+(?:want|need)\s+you\s+to\s+)')
_REAL_ACTION = re.compile(_ACTION_START + r'(?:'
    r'(?:save|update|edit|append|record|schedule|delete|remove)\b(?!\s*\()|'
    r'(?:read|open|inspect|check)\s+(?:(?:the|actual|local)\s+)?'
        r'(?:[a-z]:[\\/]|\.{0,2}[\\/]|[\w.-]+\.(?:py|js|ts|txt|md|json|csv|html|sql)\b)|'
    r'(?:read|fetch|open|browse|inspect|verify|check)\b[^.!?;\n]{0,100}https?://|'
    r'(?:read|open|inspect|look\s+at|observe|check)\b[^.!?;\n]{0,100}'
        r'\b(?:files?|sources?|repository|repo|codebase|workspace|notebooks?|body|'
        r'joints?|readings?|board|game|room|camera|screen|discord)\b|'
    r'(?:save|create|write|update|edit|append|record|schedule|delete|remove)\b[^.!?;\n]{0,100}'
        r'\b(?:files?|artifacts?|reports?|notes?|notebooks?|documents?|workspace|'
        r'activity|activities|project|review|records?)\b|'
    r'(?:search|browse|fetch|research|verify|check|look\s+up)\b[^.!?;\n]{0,100}'
        r'\b(?:web|online|internet|website|sources?|files?|repository|repo|discord)\b|'
    r'(?:post|send|reply|react)\b[^.!?;\n]{0,100}\b(?:discord|channel|message|reply|reaction)\b|'
    r'(?:move|approach|attend|paint|draw|rest)\b(?!\s*\()|'
    r'(?:execute|run)\s+(?:(?:the|this|a|supplied|following)\s+)?(?:program|code|script)\b|'
    r'(?:call|use|invoke|run|execute)\s+(?:(?:the|your|native|a)\s+)?'
        r'(?:[a-z][a-z0-9]*_[a-z0-9_]+|calculate|calculator|game|paint|world|discord|camera|browser)\b'
    r')', re.I)


def _instruction_text(text, *, keep_urls=False):
    """Discard obvious quoted/code/URL source examples for instruction hints."""
    text = re.sub(r'```.*?(?:```|$)', ' ', text, flags=re.S)
    text = re.sub(r'`[^`\n]*`', ' ', text)
    text = re.sub(r'"(?:[^"\\]|\\.)*"', ' ', text)
    text = re.sub(r"(?<!\w)'(?:[^'\\]|\\.)*'(?!\w)", ' ', text)
    text = re.sub(r'“[^”]*”|‘[^’]*’', ' ', text)
    return text if keep_urls else re.sub(r'https?://\S+', ' ', text, flags=re.I)


def _action_instruction_text(text):
    """Keep only an operative quoted tool/path operand; source quotes stay data."""
    quoted_operand = re.compile(_ACTION_START +
        r'(?:call|use|invoke|run|execute|read|open|inspect|write|save)\s+'
        r'(?:(?:the|your|native|actual|local)\s+)?'
        r'(?P<quoted>`[^`\n]{1,200}`|"[^"\n]{1,200}"|\x27[^\x27\n]{1,200}\x27)', re.I)
    def operand(match):
        quoted = match['quoted']
        target = quoted[1:-1]
        is_tool = re.fullmatch(r'[a-z][a-z0-9]*_[a-z0-9_]+|calculate|calculator|game|paint|world|discord|camera|browser', target, re.I)
        is_path = re.search(r'^(?:[a-z]:[\\/]|\.{0,2}[\\/])|\.(?:py|js|ts|txt|md|json|csv|html|sql)$', target, re.I)
        return match[0][:-len(quoted)] + target if is_tool or is_path else match[0]
    # The complete fenced/quoted example is removed afterwards even when an
    # operand inside it matched. Quoting just a real operand does not hide it.
    return _instruction_text(quoted_operand.sub(operand, text), keep_urls=True)


def tools_forbidden(text):
    """Explicit limits on all tool actions, distinct from a reason-only limit."""
    return isinstance(text, str) and bool(_TOOLS_FORBIDDEN.search(_instruction_text(text)))


def reasoning_forbidden(text):
    """A conservative explicit limit on the reason tool or all tool actions."""
    return isinstance(text, str) and (tools_forbidden(text)
                                     or bool(_REASON_FORBIDDEN.search(_instruction_text(text))))


def wants_reasoning(text):
    """A routing hint for fresh stated constraints or supplied code, not recall.

    It exposes a tool; it does not solve, extract premises, or authorize effects.
    Unknown wording can still be handled by the existing native action path.
    """
    if (not isinstance(text, str) or not text.strip()
            or len(text) > MAX_PROBLEM_CHARS or reasoning_forbidden(text)):
        return False
    current = re.sub(r'https?://\S+', '', text, flags=re.I)
    # An exact tool command is deliberate, including an explicit re-check of
    # an earlier conclusion. Ordinary mentions of that earlier work are recall.
    if _COMMAND.search(_instruction_text(current)):
        return True
    if _HISTORICAL.search(current) or _META.search(current) or not _INTENT.search(current):
        return False
    code = bool(re.search(r'\b(?:code|program|function|pseudocode|python(?:\s+statements?)?)\b', current, re.I)
                and re.search(r'\b(?:trace|step\s+through|output|print|returns?)\b', current, re.I)
                and (re.search(r'```', current) or re.search(
                    r'(?:^|[:;\n])\s*(?:[A-Za-z_]\w*\s*(?:=|:=)|'
                    r'(?:if|for|while|return|def|let)\b)', current, re.I)))
    if code:
        return True
    domain = bool(re.search(r'\b(?:constraints?|premises|logic(?:al)?\s+(?:puzzle|problem))\b', current, re.I)
                  or re.search(r'\b(?:valid|possible|permitted|satisfying)\b[^.!?\n]{0,40}'
                               r'\b(?:orders?|arrangements?|assignments?|candidates?)\b', current, re.I)
                  or (re.search(r'\b(?:all|every)\s+(?:orders?|arrangements?|assignments?)\b', current, re.I)
                      and re.search(r'\b(?:clues?|rules?)\b', current, re.I)))
    return domain and bool(_RULE.search(current))


def reasoning_only(text):
    """Whether supplied reasoning can finish without a requested real action.

    Default body readers and source tools triggered by words such as ``Python``
    are availability, not user requests. Explicit compound evidence/effect
    requests stay on the normal native action loop. This is no solver or proof
    that every possible source is self-contained.
    """
    if not wants_reasoning(text):
        return False
    supplied_code = bool(re.search(
        r'\b(?:code|program|function|pseudocode|python(?:\s+statements?)?)\b', text, re.I)
        and (re.search(r'```', text) or re.search(
            r'(?:^|[:;\n])\s*(?:[A-Za-z_]\w*\s*(?:=|:=)|'
            r'(?:if|for|while|return|def|let)\b)', text, re.I)))
    if not supplied_code and not _RULE.search(text):
        return False
    instructions = _action_instruction_text(text)
    return not bool(_REAL_ACTION.search(instructions))


def _text(value, label, maximum):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError(f'{label} must be nonempty text of at most {maximum} characters; nothing is truncated.')
    try:
        value.encode('utf-8')
    except UnicodeError as error:
        raise ValueError(f'{label} is not valid Unicode text.') from error
    return value


def prepare(original_problem, tool_question):
    """Keep both sources verbatim. The caller appends CHECK_PROCEDURE to system.

    Character bounds are not a tokenizer guarantee; the existing combined-context
    capacity still decides whether this complete packet fits. No source is cut.
    """
    original = _text(original_problem, 'Original problem', MAX_PROBLEM_CHARS)
    question = _text(tool_question, 'Tool question', MAX_QUESTION_CHARS)
    if len(original) + len(question) > MAX_INPUT_CHARS:
        raise ValueError('The complete anchored reasoning input exceeds its character limit; nothing is truncated.')
    if reasoning_forbidden(original):
        raise ValueError('The original request forbids reasoning-tool execution; nothing was reasoned by this helper.')
    return {'schema': SCHEMA, 'original_problem': original, 'tool_question': question,
            'tool_question_authority': 'focus_only',
            'original_problem_sha256': hashlib.sha256(original.encode('utf-8')).hexdigest(),
            'tool_question_sha256': hashlib.sha256(question.encode('utf-8')).hexdigest(),
            'original_problem_chars': len(original), 'tool_question_chars': len(question)}


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate reasoning output fields are ambiguous.')
        result[key] = value
    return result


def _answer(value):
    """Canonical bounded answer text; nested JSON remains data, never authority."""
    if isinstance(value, str):
        answer = _text(value, 'Reasoning answer', 1500)
        return answer, [answer]
    if not isinstance(value, (dict, list)):
        raise ValueError('Reasoning answer is nonempty text or a bounded JSON object or list.')
    texts = []
    nodes = 0
    def visit(item, depth=0):
        nonlocal nodes
        nodes += 1
        if nodes > 128 or depth > 6:
            raise ValueError('Structured reasoning answer exceeds its recursive bounds.')
        if isinstance(item, dict):
            if len(item) > 64:
                raise ValueError('Structured reasoning answer has too many object fields.')
            for key, child in item.items():
                texts.append(_text(key, 'Structured answer key', 160))
                visit(child, depth + 1)
        elif isinstance(item, list):
            if len(item) > 64:
                raise ValueError('Structured reasoning answer has too many list items.')
            for child in item:
                visit(child, depth + 1)
        elif isinstance(item, str):
            if item:
                texts.append(_text(item, 'Structured answer text', 1500))
        elif item is not None and type(item) not in (bool, int, float):
            raise ValueError('Structured reasoning answer contains an unsupported value.')
    visit(value)
    try:
        answer = json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    except (ValueError, OverflowError, RecursionError) as error:
        raise ValueError('Structured reasoning answer must be finite complete JSON.') from error
    return _text(answer, 'Reasoning answer', 1500), texts


def parse_conclusion(raw):
    """Validate bounded complete output structure, never the reasoning's truth."""
    raw = _text(raw, 'Reasoning conclusion', MAX_CONCLUSION_CHARS)
    fence = re.fullmatch(r'\s*```json[ \t]*\r?\n([\s\S]+?)\r?\n```[ \t]*\s*', raw)
    if fence:
        raw = fence[1]
    try:
        value = json.loads(raw, object_pairs_hook=_object,
                           parse_constant=lambda _name: (_ for _ in ()).throw(ValueError()))
    except (ValueError, RecursionError) as error:
        raise ValueError('Reasoning output must be one complete JSON report, not a truncated or tool-shaped draft.') from error
    if not isinstance(value, dict) or set(value) != {'answer', 'rule_checks', 'limitations'}:
        raise ValueError('Reasoning report needs exactly answer, rule_checks and limitations.')
    answer, texts = _answer(value['answer'])
    checks = value['rule_checks']
    limitations = value['limitations']
    if not isinstance(checks, list) or len(checks) > 12:
        raise ValueError('Reasoning report has at most twelve brief model checks.')
    if not isinstance(limitations, list) or len(limitations) > 8:
        raise ValueError('Reasoning report has at most eight brief limitations.')
    rows = []
    for check in checks:
        if not isinstance(check, dict) or set(check) != {'rule', 'status', 'check'}:
            raise ValueError('Each model check needs exactly rule, status and check.')
        if not isinstance(check['status'], str) or check['status'] not in ('satisfied', 'violated', 'unknown'):
            raise ValueError('Model check status is satisfied, violated or unknown.')
        rule = _text(check['rule'], 'Source rule label', 160)
        finding = _text(check['check'], 'Model check finding', 240)
        rows.append({'rule': rule, 'status': check['status'], 'check': finding})
        texts.extend((rule, finding))
    notes = [_text(note, 'Model limitation', 300) for note in limitations]
    if not rows and not notes:
        raise ValueError('A reasoning report needs a model check or an explicit limitation.')
    texts.extend(notes)
    if any(re.search(r'\[/?THINK\]|\[TOOL_CALLS\]|\[ARGS\]|<\|(?:tool|python)|\bCALL:',
                     text, re.I) for text in texts):
        raise ValueError('A raw tool marker or private reasoning draft is not a conclusion.')
    return {'answer': answer, 'rule_checks': rows, 'limitations': notes}


def is_usable_conclusion(raw):
    """Whether output is complete and well formed, not whether it is correct."""
    try:
        parse_conclusion(raw)
        return True
    except (ValueError, TypeError):
        return False


def result(conclusion, original_problem, tool_question):
    """Receipt projection of a real returned draft, not a validity certificate.

    Actual call success/cancellation belongs to the caller's execution receipt.
    The requested procedure alone never establishes that a rule was checked.
    """
    anchored = prepare(original_problem, tool_question)
    report = parse_conclusion(conclusion)
    provenance = {key: anchored[key] for key in (
        'schema', 'original_problem_sha256', 'tool_question_sha256',
        'original_problem_chars', 'tool_question_chars', 'tool_question_authority')}
    return {'conclusion': report['answer'], 'model_rule_checks': report['rule_checks'],
            'model_limitations': report['limitations'], 'verified': False, 'state_changed': False,
            'reasoning_workflow': {**provenance,
                'procedure_requested': list(PROCEDURE_CODES),
                'check_status': 'model_inference_unverified',
                'independent_verification': 'none'}}
