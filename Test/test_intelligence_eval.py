import itertools
from tools.intelligence_eval import CASES, answer_from
from tools.intelligence_score import equivalent, content_answer


def test_final_answer_cannot_come_from_unfinished_thinking():
    assert answer_from('[THINK]{"answer":9}') is None
    assert answer_from('[THINK]draft[/THINK]{"answer":9}</s>') == 9
    assert answer_from('```json\n{"answer":false}\n```</s>') is False


def test_semantic_scoring_accepts_formats_without_repairing_content():
    assert equivalent({'type':'number','value':13},13)
    assert equivalent('27',27)
    assert equivalent({'x':2,'y':4},[2,4])
    assert not equivalent(False,0)
    assert not equivalent({'value':120},155)
    assert not equivalent(None,0)
    assert content_answer({'answer':None,'raw':'[THINK]draft[/THINK]["D","B"]</s>'}) == ['D','B']
    assert content_answer({'answer':None,'raw':'[THINK]{"answer":9}</s>'}) is None
    assert content_answer({'answer':None,'raw':'[THINK]draft[/THINK]Result:\n```json\n{"answer":9}\n```</s>'}) == 9
    assert content_answer({'answer':None,'raw':'[THINK]draft[/THINK]{"answer":9} but that is wrong.</s>'}) is None


def test_constraint_answer_is_independently_optimal():
    packages={'P':(6,set('AB')),'Q':(5,set('BC')),'R':(2,set('A')),'S':(3,set('C'))}
    candidates=[(sum(packages[n][0] for n in pair),list(pair))
                for pair in itertools.combinations(packages,2)
                if set.union(*(packages[n][1] for n in pair)) == set('ABC')]
    assert min(candidates)[1] == dict((name,answer) for name,_,answer in CASES)['constraint']


def test_truth_and_arithmetic_reference_answers():
    answers={name:answer for name,_,answer in CASES}
    solutions=[]
    for a,b,c in itertools.product((False,True),repeat=3):
        if a == (not b and not c) and b == (a != c) and c == b:
            solutions.append([n for n,v in zip('ABC',(a,b,c)) if v])
    assert solutions == [answers['truth']]
    assert answers['arithmetic'] == (240*(1-3/8)+36)*(1-1/6)
    assert answers['modular'] == next(n for n in range(1,141) if n%7==3 and n%5==4 and n%4==1)
