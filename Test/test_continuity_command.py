from dream_exec import ChainExecutorMixin


class _Art:
    def __init__(self, workspace):
        self.workspace = str(workspace)


class _State:
    def __init__(self):
        self.project = {
            "title": "Continuity Command",
            "step": 2,
            "history": [
                "Step 2 [EXPERIMENT]: EXPERIMENT: exp_c1_signal -> "
                "SUCCESS: EXPERIMENT 'exp_c1_signal' ran.\n[OUTCOME]: EXPERIMENT_RAN"
            ],
            "active": True,
        }

    def load_project(self):
        return dict(self.project)


class _Brain:
    def __init__(self, workspace):
        self.artificer = _Art(workspace)
        self.state = _State()
        self.coder = None


class _Sub(ChainExecutorMixin):
    def __init__(self, workspace):
        self.brain = _Brain(workspace)


def test_continuity_command_reports_active_record_obligation(tmp_path):
    paper_dir = tmp_path / "paper"
    paper_dir.mkdir()
    (paper_dir / "claims.json").write_text(
        """
{
  "question": "continuity",
  "hypothesis": "",
  "sections": {},
  "claims": [
    {
      "id": "C1",
      "text": "signal rises",
      "status": "hypothesis",
      "confidence": 0.3,
      "evidence": []
    }
  ],
  "limitations": [],
  "meta": {}
}
""".strip(),
        encoding="utf-8",
    )
    sub = _Sub(tmp_path)

    result = sub._execute_architect_command("CONTINUITY: status")

    assert result.startswith("SUCCESS: CONTINUITY STATUS")
    assert "ACTIVE OBLIGATION: RECORD EXPERIMENT RESULT" in result
    assert "RECORD: C1 | actual result from latest experiment | experiment" in result
    assert "Recent continuity events:" in result
