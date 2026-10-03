import pytest
from calculation import calculate
import daily_tools


@pytest.mark.parametrize('expression,expected', [
    ('(240 - 240*3/8 + 36)*(1-1/6)', '155'),
    ('17 + 4 - 3 + 2 - 1', '19'), ('0.1 + 0.2', '3/10'),
    ('1/3 + 1/6', '1/2'), ('-7 // 3', '-3'), ('2**-3', '1/8')])
def test_exact_arithmetic(expression, expected):
    assert daily_tools.execute('calculate', {'expression': expression})['exact'] == expected


@pytest.mark.parametrize('expression', [
    '__import__("os").getcwd()', 'True + 2', '[1,2][0]', 'x+2', '1/0',
    '2**1000000', '2**0.5', '1e9999', '1e-999999999', '1+'*600+'1', '(2**32)**32**32'])
def test_rejects_code_undefined_and_unbounded_work(expression):
    with pytest.raises(ValueError):
        calculate(expression)


def test_exponent_notation_error_explains_recovery_without_changing_meaning():
    with pytest.raises(ValueError, match='For exponentiation use'):
        calculate('(12 ^ 2) - (9 * 4)')
    assert calculate('(12 ** 2) - (9 * 4)')['exact'] == '108'
