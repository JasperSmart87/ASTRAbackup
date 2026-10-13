"""Exact, bounded arithmetic for model-selected expressions. No Python execution."""
import ast
import math
from fractions import Fraction


def calculate(expression):
    if not isinstance(expression, str) or not expression.strip() or len(expression) > 1000:
        raise ValueError('Supply an arithmetic expression of 1 to 1000 characters.')
    expression = expression.strip()
    try:
        root = ast.parse(expression, mode='eval')
    except (SyntaxError, RecursionError) as error:
        raise ValueError('Invalid arithmetic expression. Supply one numeric expression, '
                         'not an equation or assignment. Substitute known values for names '
                         'and sequence terms, and close every parenthesis.') from error
    if sum(1 for _ in ast.walk(root)) > 128:
        raise ValueError('Expression is too complex.')

    def bounded(value):
        if value.numerator.bit_length() > 4096 or value.denominator.bit_length() > 4096:
            raise ValueError('Calculation exceeds the number size limit.')
        return value

    def visit(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            if isinstance(node.value, float) and not math.isfinite(node.value):
                raise ValueError('Number is outside the supported range.')
            # Parse the source decimal exactly; do not inherit binary float error.
            literal = ast.get_source_segment(expression, node)
            if 'e' in literal.lower() and abs(int(literal.lower().split('e')[1])) > 1000:
                raise ValueError('Decimal exponent is outside the supported range.')
            return bounded(Fraction(literal))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = visit(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        if isinstance(node, ast.BinOp):
            left, right = visit(node.left), visit(node.right)
            if isinstance(node.op, ast.Add): value = left + right
            elif isinstance(node.op, ast.Sub): value = left - right
            elif isinstance(node.op, ast.Mult): value = left * right
            elif isinstance(node.op, ast.Div): value = left / right
            elif isinstance(node.op, ast.FloorDiv): value = Fraction(left // right)
            elif isinstance(node.op, ast.Mod): value = left % right
            elif isinstance(node.op, ast.Pow):
                if right.denominator != 1 or abs(right) > 32:
                    raise ValueError('Exponent must be an integer from -32 to 32.')
                value = left ** int(right)
            elif isinstance(node.op, ast.BitXor):
                raise ValueError('The ^ operator is not supported. For exponentiation use ** '
                                 '(for example, 12**2). Retry the complete expression with the intended operator.')
            else: raise ValueError('Unsupported arithmetic operator. Use + - * / // % ** only.')
            return bounded(value)
        raise ValueError('Use numbers, parentheses and + - * / // % ** only. No names or code. '
                         'pi, sqrt and other functions are unsupported. Do not retry them in another syntax. '
                         'A finite decimal approximation changes the expression; its exact fraction is not the exact original irrational value.')

    try:
        result = visit(root.body)
    except (ZeroDivisionError, OverflowError) as error:
        raise ValueError('Undefined arithmetic result.') from error
    return {'expression': expression, 'exact': str(result), 'state_changed': False,
            'meaning': 'Exact value of the supplied numeric literals only. If a decimal approximates pi or a square root, this fraction is not the exact value of the original expression. The model must check that the expression matches the task.'}
