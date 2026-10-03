"""Score answer meaning separately from the diagnostic runner's strict format.

These normalizations accept common typed wrappers and coordinate objects.
They do not read reasoning text or repair a wrong computed answer.
"""
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def normalize(value):
    if isinstance(value, dict):
        if set(value) <= {'type', 'value'} and 'value' in value:
            return normalize(value['value'])
        if len(value) == 1:
            return normalize(next(iter(value.values())))
        if set(value) == {'x', 'y'}:
            return [normalize(value[k]) for k in ('x', 'y')]
        if set(value) == {'Mira believes the key is', 'where it actually is'}:
            return [normalize(value[k]) for k in ('Mira believes the key is', 'where it actually is')]
        return value
    if isinstance(value, list):
        return [normalize(x) for x in value]
    if isinstance(value, str):
        value = value.strip()
        try:
            number = float(value)
            if math.isfinite(number):
                return number
        except ValueError:
            pass
        return value.casefold()
    return value


def equivalent(actual, expected):
    actual, expected = normalize(actual), normalize(expected)
    if isinstance(actual, bool) or isinstance(expected, bool):
        return type(actual) is type(expected) and actual == expected
    return actual is not None and actual == expected


def score(path):
    report = json.loads(Path(path).read_text(encoding='utf-8'))
    rows = [{'case': row['case'], 'content_passed': equivalent(content_answer(row), row['expected']),
             'strict_passed': row['passed'], 'seconds': row['seconds'],
             'output_tokens': row['output_tokens']} for row in report['results']]
    return {'model':report['model'], 'total':len(rows),
            'content_passed':sum(r['content_passed'] for r in rows),
            'strict_passed':sum(r['strict_passed'] for r in rows), 'results':rows}


def content_answer(row):
    if row['answer'] is not None:
        return row['answer']
    from local_runtime import final_content
    try:
        text = final_content(row['raw'].strip().removesuffix('</s>').strip())
        while text.endswith('[/THINK]'):
            text = text[:-len('[/THINK]')].rstrip()
        if text.startswith('```'):
            text = text.split('\n',1)[-1].rsplit('```',1)[0].strip()
        try:
            value = json.loads(text)
        except ValueError:
            # A valid final JSON answer may follow an explanation. Never
            # extract an intermediate object with more prose after it.
            decoder = json.JSONDecoder()
            for index, character in enumerate(text):
                if character not in '{[':
                    continue
                try:
                    candidate, end = decoder.raw_decode(text[index:])
                    if text[index+end:].strip() in ('', '```'):
                        value = candidate
                        break
                except ValueError:
                    continue
            else:
                return None
        return value.get('answer', value) if isinstance(value,dict) else value
    except (ValueError, KeyError):
        return None


if __name__ == '__main__':
    import sys
    print(json.dumps(score(sys.argv[1]), indent=2))
