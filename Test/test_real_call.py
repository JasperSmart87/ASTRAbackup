"""ASTRA_REAL_CALL (24 Oct 2026; 0 = as before): a [SIGNATURE] refusal names the real functions that take the keyword
she used; the project cycle's progress block and loop-break derive read the open project's own experiment script (named in
project.json history), not the newest unrelated one (curio_*, friction_*)."""
import json, os, sys, time
import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import forge_facts as ff  # noqa: E402
import exp_habits as eh  # noqa: E402

TOOLS = os.path.join(HERE, "astra_tools")
HER_BODY = ("from astra_tools.fractals import sierpinski, box_count_dimension\npoints = sierpinski(order=3)\n"
            "dim = box_count_dimension(points)\nprint(f\"Order 3 Sierpinski dimension: {dim:.4f} (theoretical ~1.59)\")")
OLD = ("[SIGNATURE] line 2: astra_tools.fractals.sierpinski(n_points=10000, seed=0, n=None) has no parameter `order`. "
       "It would raise TypeError.\nChange the call to the real parameters above and re-run the EXPERIMENT. Nothing was run.")


@pytest.fixture
def sw(monkeypatch):
    def set_(v):
        monkeypatch.setenv("ASTRA_REAL_CALL", v)
    return set_


def test_her_call_names_sierpinski_carpet_first(sw):
    sw("1")
    out = ff.kwarg_issues(TOOLS, HER_BODY)
    lines = out.splitlines()
    assert lines[0] == OLD.splitlines()[0]
    assert lines[1].startswith("`order` is taken by: sierpinski_carpet(order=3, noise_scale=0.0) [astra_tools.fractals], ")
    assert "koch_curve(order=4, scale=1.0, n_points=0) [astra_tools.fractals]" in lines[1]
    assert lines[-1] == OLD.splitlines()[-1]


def test_switch_off_is_the_old_text(sw):
    sw("0")
    assert ff.kwarg_issues(TOOLS, HER_BODY) == OLD


def test_keyword_no_function_takes_adds_nothing(sw):
    sw("1")
    out = ff.kwarg_issues(TOOLS, "from astra_tools.fractals import sierpinski\nsierpinski(zzqq=1)")
    assert "taken by" not in out and "has no parameter `zzqq`" in out


def test_clean_call_untouched(sw):
    sw("1")
    assert ff.kwarg_issues(TOOLS, "from astra_tools.fractals import sierpinski_carpet\nsierpinski_carpet(order=3)") == ""


def _ws(tmp_path, names, monkeypatch, project=("edge_n500",), active=True):
    d = tmp_path / "paper" / "experiments"
    d.mkdir(parents=True)
    now = time.time()
    for i, n in enumerate(names):            # later in the list = newer
        (d / f"exp_{n}.py").write_text(f"print('{n}')\n", encoding="utf-8")
        (d / f"{n}.progress.jsonl").write_text(json.dumps({"step": 1, "script_version": 1, "passed": False,
                                                           "tried": n, "output": "x"}) + "\n", encoding="utf-8")
        for f in (d / f"exp_{n}.py", d / f"{n}.progress.jsonl"):
            os.utime(f, (now - 600 + i * 60, now - 600 + i * 60))
    pj = tmp_path / "project.json"
    hist = ["Step 1 [CONTINUITY]: CONTINUITY: status -> SUCCESS"] + [
        f"Step 1 [EXPERIMENT]: EXPERIMENT: {n} | from astra_tools.fractals import sierpinski -> OBSERVED" for n in project]
    pj.write_text(json.dumps({"title": "C29", "step": 1, "history": hist, "active": active, "claim_id": "C29"}), encoding="utf-8")
    monkeypatch.setattr(eh, "_PROJECT_JSON", str(pj))
    return str(tmp_path)


# her real 24 Oct 08:43 BST folder shape: newest curio_*, then friction_*, an old August script; her project's
# EXPERIMENTs (validate_sierpinski_*) were refused before a script was written.
REAL = ["lm_self_instrument", "friction_fr_cede11facd", "curio_qd979f78b5c", "curio_qd20b8a2bbe"]
HER_PROJECT = ("validate_sierpinski_order3", "validate_sierpinski_dim", "verify_sierpinski")


def test_her_real_folder_shows_no_unrelated_script(tmp_path, sw, monkeypatch):
    ws = _ws(tmp_path, REAL, monkeypatch, project=HER_PROJECT)
    sw("1")
    assert eh._latest_script_name(ws) == ""
    assert eh.progress_context(ws) == ""
    sw("0")
    assert eh._latest_script_name(ws) == "curio_qd20b8a2bbe"
    assert "PROGRESS LOG -- curio_qd20b8a2bbe" in eh.progress_context(ws)


def test_project_script_not_curio(tmp_path, sw, monkeypatch):
    ws = _ws(tmp_path, ["edge_n500", "friction_fr_x", "curio_q7bd501e19b"], monkeypatch)
    sw("1")
    assert eh.latest_active_experiment(ws) == "edge_n500"
    assert eh._latest_script_name(ws) == "edge_n500"
    assert "PROGRESS LOG -- edge_n500" in eh.progress_context(ws)
    sw("0")
    assert eh.latest_active_experiment(ws) == "curio_q7bd501e19b"
    assert eh._latest_script_name(ws) == "curio_q7bd501e19b"


def test_project_script_without_progress_log(tmp_path, sw, monkeypatch):
    ws = _ws(tmp_path, ["curio_q7bd501e19b"], monkeypatch)
    (tmp_path / "paper" / "experiments" / "exp_edge_n500.py").write_text("print(1)\n", encoding="utf-8")
    os.utime(tmp_path / "paper" / "experiments" / "exp_edge_n500.py", (time.time() - 90000,) * 2)
    sw("1")
    assert eh._latest_script_name(ws) == "edge_n500"


def test_no_open_project_shows_none(tmp_path, sw, monkeypatch):
    ws = _ws(tmp_path, ["edge_n500", "curio_q7bd501e19b"], monkeypatch, active=False)
    sw("1")
    assert eh._latest_script_name(ws) == "" and eh.progress_context(ws) == ""


def test_derive_prompt_reads_project_script(tmp_path, sw, monkeypatch):
    ws = _ws(tmp_path, ["edge_n500", "curio_q7bd501e19b"], monkeypatch)
    sw("1")
    seen = {}

    class B:
        def query_lm(self, prompt, **k):
            seen["p"] = prompt
            return "NEXT: x"

    class O:
        brain = B()
    eh.derive_next_step(O(), ["Step 1 [EXPERIMENT]: ..."], "CONTINUITY: status", ws)
    assert "MY LATEST SCRIPT (edge_n500)" in seen["p"] and "curio" not in seen["p"]


def test_curio_failure_path_still_names_its_script(tmp_path, sw, monkeypatch):
    ws = _ws(tmp_path, ["edge_n500", "curio_q7bd501e19b"], monkeypatch)
    sw("1")
    assert "PROGRESS LOG -- curio_q7bd501e19b" in eh.progress_context(ws, "curio_q7bd501e19b")
