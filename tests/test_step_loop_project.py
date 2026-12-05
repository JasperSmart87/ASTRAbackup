"""ASTRA_STEP_LOOP_PROJECT: project experiments walk the same step loop as curiosity (Wren 2026-12-01)."""
import json

import pytest

import step_loop as sl


class Brain:
    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts = []

    def query_lm(self, prompt, system=None, temp=0.4):
        self.prompts.append(prompt)
        return self.replies.pop(0) if self.replies else ''


class Sub:
    def __init__(self, replies, runs=None):
        self.brain = Brain(replies)
        self.runs = []
        self.outputs = list(runs or [])

    def _is_offline(self, r):
        return False

    def _assistant_leak(self, r):
        return False

    def _execute_command_chain(self, cmd):
        self.runs.append(cmd)
        return self.outputs.pop(0) if self.outputs else 'n=4000 box_dim=1.5871'

    def _curio_fix_once(self, name, code, raw):
        return raw

    def _conversation_yield(self):
        return False


@pytest.fixture(autouse=True)
def chains(tmp_path, monkeypatch):
    p = tmp_path / 'step_chains.jsonl'
    monkeypatch.setenv('ASTRA_STEP_CHAINS', str(p))
    monkeypatch.setenv('ASTRA_STEP_LOOP', '1')
    monkeypatch.setenv('ASTRA_STEP_LOOP_PROJECT', '1')
    return p


PROJECT = {'title': 'Fractal dimensions', 'step': 7}
CMD = ("EXPERIMENT: edge_n2048 @C28 | from astra_tools.fractals import sierpinski, box_count_dimension; "
       "p=sierpinski(2048); print(box_count_dimension(p))")
RESULT = 'n=2048 box_dim=1.5612 drift_from_1.59=0.0288'


def test_experiment_name():
    assert sl.experiment_name(CMD) == 'edge_n2048'
    assert sl.experiment_name('EXPERIMENT: my run-2 | x') == 'my_run_2'


def test_project_chain_compute_runs_as_named_experiment_and_is_saved(chains):
    sub = Sub(['WHY: check a bigger n\nDO: COMPUTE:\nfrom astra_tools.fractals import sierpinski, box_count_dimension\n'
               'print(box_count_dimension(sierpinski(4000)))',
               'WHY: both runs\nDO: ANSWER: drift stays small: 1.5612 at 2048 and 1.5871 at 4000',
               'KEEP'])
    rec = sl.run_project(sub, PROJECT, CMD, RESULT, 'drift below 0.05')
    assert sub.runs and sub.runs[0].startswith('EXPERIMENT: edge_n2048_step1 | ')
    assert rec['origin'] == 'project' and rec['grounded'] and rec['end'] == 'answered'
    assert rec['steps'][0]['seed'] and '1.5612' in rec['steps'][0]['result']     # her run as written is step 0
    rows = [json.loads(x) for x in chains.read_text(encoding='utf-8').splitlines()]
    assert len(rows) == 1 and rows[0]['origin'] == 'project' and rows[0]['id'] == rec['id']
    note = rec['history_note']
    assert note.startswith('[MY STEPS AFTER THIS EXPERIMENT]') and 'review keep' in note and '1.5871' in note


def test_unsupported_review_digs_further():
    sub = Sub(['DO: ANSWER: the drift is 0.0288',
               'UNSUPPORTED\nDO: COMPUTE:\nprint(1)',
               'DO: COMPUTE:\nprint("n=8000 box_dim=1.5850")',
               'DO: ANSWER: at n=8000 box_dim=1.5850',
               'KEEP'], runs=['n=8000 box_dim=1.5850'])
    rec = sl.run_project(sub, PROJECT, CMD, RESULT, '')
    reviews = [t.get('review') for t in rec['turns'] if t['verb'] == 'REVIEW']
    assert reviews[0] == 'unsupported' and rec['grounded'] and '1.5850' in rec['answer']
    assert sub.runs == ['EXPERIMENT: edge_n2048_step2 | print("n=8000 box_dim=1.5850")']


def test_unfalsifiable_is_an_honest_stop():
    sub = Sub(['DO: ANSWER: the drift is 0.0288 so the carpet is self-similar',
               'UNFALSIFIABLE: one sample size cannot settle self-similarity'])
    rec = sl.run_project(sub, PROJECT, CMD, RESULT, '')
    assert rec['end'] == 'unfalsifiable' and 'honest stop' in rec['history_note']
    assert not sub.runs


def test_switch_off_runs_nothing(monkeypatch, chains):
    monkeypatch.setenv('ASTRA_STEP_LOOP_PROJECT', '0')
    sub = Sub(['DO: ANSWER: 0.0288'])
    assert sl.run_project(sub, PROJECT, CMD, RESULT, '') is None
    assert not chains.exists() and not sub.brain.prompts


def test_never_records_for_her():
    sub = Sub(['DO: COMPUTE:\nprint(2)', 'DO: ANSWER: 1.5612 at 2048', 'KEEP'])
    sl.run_project(sub, PROJECT, CMD, RESULT, '')
    assert not any(r.lstrip().upper().startswith('RECORD') for r in sub.runs)


def test_dream_hook_is_wired_after_her_run_and_before_history():
    src = open('dream.py', encoding='utf-8').read()
    hook = src.index('_slp.run_project(self, project, command, action_log, thought')
    assert src.index('_advance_project_run_verified(_po_predicted') < hook < src.index('# --- CLEAN LIGHTWEIGHT ACTION LOGGER ---')
    assert src.index('# --- CLEAN LIGHTWEIGHT ACTION LOGGER ---') < src.index("new_history_entry = f\"Step {project['step']} [{command.split(':')[0]}]")


def test_her_experiment_imports_reach_the_step_prompt():
    assert sl.experiment_imports(CMD) == ("For COMPUTE, the imports my experiment used: "
                                          "from astra_tools.fractals import sierpinski, box_count_dimension")
    sub = Sub(['DO: ANSWER: 1.5612 at 2048', 'KEEP'])
    sl.run_project(sub, PROJECT, CMD, RESULT, '')
    assert 'from astra_tools.fractals import sierpinski, box_count_dimension' in sub.brain.prompts[0]
