"""GROK_DIRECTION 2026-07-27f — close side-doors on fantasy agendas."""
from __future__ import annotations

from unittest.mock import MagicMock

import dream_prompts as dp
from dream_prompts import (
    agenda_uncomputable,
    filter_computable_fascinations,
    humans_needed_veto,
    uncomputable_topic_veto,
)


BIOPHILIC = (
    "fractal dimension of user engagement in virtual biophilic "
    "educational environments"
)


def test_agenda_uncomputable_hits_stale_biophilic_title():
    m = agenda_uncomputable(BIOPHILIC)
    assert m is not None
    assert m in (
        humans_needed_veto(BIOPHILIC),
        uncomputable_topic_veto(BIOPHILIC),
    )


def test_filter_computable_fascinations_drops_engagement_keeps_topology():
    blob = (
        "Spontaneous Fascination (user engagement in mobile applications): blah | "
        "Spontaneous Fascination (synthetic point cloud Betti): measured b0 drops | "
        "Persistent Homology of Virtual Biophilic classrooms"
    )
    filtered, n = filter_computable_fascinations(blob)
    assert n >= 2
    assert "user engagement" not in filtered.lower() or "no computable" in filtered.lower()
    assert "biophilic" not in filtered.lower()
    # computable segment should survive if it doesn't trip markers
    assert "point cloud" in filtered.lower() or "betti" in filtered.lower() or n == 3


def test_filter_all_uncomputable_returns_placeholder():
    blob = (
        "user engagement patterns | biophilic VR | educational environments survey"
    )
    filtered, n = filter_computable_fascinations(blob)
    assert n >= 1
    assert "no computable" in filtered.lower() or filtered == ""


def test_boot_reground_vacates_active_fantasy(tmp_path):
    """SIDE-DOOR 1: first advance after boot vacates uncomputable active title."""
    from dream import Subconscious

    state = MagicMock()
    project = {
        "title": BIOPHILIC,
        "step": 4,
        "history": ["old thrash"],
        "active": True,
    }
    state.load_project.return_value = dict(project)
    saved = {}

    def _save(**kw):
        saved.update(kw)
        # merge into next load
        project.update({k: v for k, v in kw.items() if v is not None})
        state.load_project.return_value = dict(project)

    state.save_project.side_effect = _save
    state.get_ego.return_value = "ego"

    vessel = MagicMock()
    vessel.search_memory.return_value = ""  # no USER DIRECTIVE

    brain = MagicMock()
    brain.state = state
    brain.vessel = vessel
    brain.persona = MagicMock()
    brain.artificer = MagicMock()
    brain.artificer.workspace = str(tmp_path)
    brain.artificer.tools_dir = str(tmp_path / "tools")
    (tmp_path / "tools").mkdir(exist_ok=True)

    sub = Subconscious.__new__(Subconscious)
    sub.brain = brain
    sub.cfg = MagicMock()
    sub._root = str(tmp_path)
    sub._boot_project_reground_done = False
    sub.omega = None
    sub.is_dreaming = False

    assert sub._maybe_reground_uncomputable_active_project(dict(project)) is True
    assert saved.get("active") is False
    assert saved.get("title") == "None"
    assert any("REGROUND" in str(h) for h in saved.get("history", []))
    # second call is no-op (once per process)
    assert sub._maybe_reground_uncomputable_active_project(
        {"title": BIOPHILIC, "active": True, "history": []}
    ) is False


def test_boot_reground_skips_computable_title():
    from dream import Subconscious

    state = MagicMock()
    vessel = MagicMock()
    vessel.search_memory.return_value = ""
    brain = MagicMock()
    brain.state = state
    brain.vessel = vessel

    sub = Subconscious.__new__(Subconscious)
    sub.brain = brain
    sub._boot_project_reground_done = False

    proj = {
        "title": "Does b0 of a Poisson point cloud drop as radius increases?",
        "active": True,
        "history": [],
    }
    assert sub._maybe_reground_uncomputable_active_project(proj) is False
    state.save_project.assert_not_called()
    assert sub._boot_project_reground_done is True


def test_boot_reground_ignores_stale_vessel_directive():
    """Vessel USER DIRECTIVE must NOT freeze an uncomputable active title."""
    from dream import Subconscious

    state = MagicMock()
    vessel = MagicMock()
    vessel.search_memory.return_value = (
        "USER DIRECTIVE: quantify user stress in virtual biophilic classrooms"
    )
    brain = MagicMock()
    brain.state = state
    brain.vessel = vessel
    saved = {}

    def _save(**kw):
        saved.update(kw)

    state.save_project.side_effect = _save

    sub = Subconscious.__new__(Subconscious)
    sub.brain = brain
    sub._boot_project_reground_done = False
    sub.user_override = "None"

    proj = {"title": BIOPHILIC, "active": True, "history": []}
    assert sub._maybe_reground_uncomputable_active_project(proj) is True
    assert saved.get("active") is False


def test_boot_reground_skips_when_live_user_override_present():
    from dream import Subconscious

    state = MagicMock()
    vessel = MagicMock()
    brain = MagicMock()
    brain.state = state
    brain.vessel = vessel

    sub = Subconscious.__new__(Subconscious)
    sub.brain = brain
    sub._boot_project_reground_done = False
    sub.user_override = "study whatever Jasper just typed"

    proj = {"title": BIOPHILIC, "active": True, "history": []}
    assert sub._maybe_reground_uncomputable_active_project(proj) is False
    state.save_project.assert_not_called()


def test_live_stress_classroom_title_is_uncomputable():
    q = (
        "What is the computational method to quantify the impact of varying "
        "degrees of interactivity and playful activities on user stress levels "
        "in virtual biophilic classrooms?"
    )
    assert agenda_uncomputable(q) is not None


def test_agenda_mint_path_has_hard_veto():
    """SIDE-DOOR 2a: no research agenda may be adopted without the hard veto.

    27f pinned this to Subconscious._pursue_hobby because that WAS the mint --
    the Spontaneous Fascination Engine invented a topic from mood and then
    chased it onto the web. That engine was deliberately removed from the
    hobby path (its own docstring narrates the change): a wander is now optics
    or a body question and sets no project at all, and agenda minting lives in
    Artificer.conceive_new_project.

    Pinning a veto to a function NAME is exactly what rotted here, so this
    pins the invariant instead, in two halves:

      A. the hobby path still mints nothing -- the original side door stays
         shut, and re-adding a mint or a web reach there fails this test;
      B. wherever the mint is, the veto judges the minted title AND the
         reroll, and the hard-coded fallback title is one the veto itself
         accepts -- checked by RUNNING agenda_uncomputable on the literal the
         source actually falls back to, so it cannot decay into a prose pin.
    """
    import ast
    import inspect
    import textwrap

    from artificer import Artificer
    from dream import Subconscious

    def _body(fn):
        """Function body as code, docstring and comments stripped.

        Both functions' docstrings NARRATE the removed web loop; that prose
        must not read as the web loop still being wired up.
        """
        node = ast.parse(textwrap.dedent(inspect.getsource(fn))).body[0]
        body = list(node.body)
        if (body and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)):
            body = body[1:]
        return "\n".join(ast.unparse(n) for n in body), node

    def _called(node):
        f = node.func
        if isinstance(f, ast.Name):
            return f.id
        if isinstance(f, ast.Attribute):
            return f.attr
        return ""

    # --- A. the wander mints nothing -------------------------------------
    hobby_code, _ = _body(Subconscious._pursue_hobby)
    for mint in ("conceive_new_project", "web_search", "save_project",
                 "llm.query"):
        assert mint not in hobby_code, (
            f"{mint!r} is back in the hobby path -- free time that mints or "
            f"chases an agenda must carry the SIDE-DOOR 2a veto"
        )

    # --- B. the live mint vetoes twice and lands computable ---------------
    # Named on purpose: if the mint moves again this must fail loudly rather
    # than pass by finding nothing left to check.
    _mint_code, mint_node = _body(Artificer.conceive_new_project)
    names = [_called(n) for n in ast.walk(mint_node) if isinstance(n, ast.Call)]

    assert names.count("query") >= 2, (
        "a vetoed mint must reroll -- one model call cannot recover from a "
        "topic this lab cannot measure"
    )
    for veto in ("humans_needed_veto", "uncomputable_topic_veto"):
        assert names.count(veto) >= 2, (
            f"{veto} must judge BOTH the first mint and the reroll; "
            f"found {names.count(veto)} call(s)"
        )

    mint_vars = set()
    for n in ast.walk(mint_node):
        if isinstance(n, ast.Assign) and "llm.query" in ast.unparse(n.value):
            mint_vars |= {t.id for t in n.targets if isinstance(t, ast.Name)}
    assert mint_vars, "could not find the model call that mints the title"

    fallbacks = [
        n.value.value
        for n in ast.walk(mint_node)
        if isinstance(n, ast.Assign)
        and isinstance(n.value, ast.Constant)
        and isinstance(n.value.value, str)
        and any(isinstance(t, ast.Name) and t.id in mint_vars
                for t in n.targets)
    ]
    assert fallbacks, (
        "when the reroll is uncomputable too, the mint must fall back to a "
        "hard-coded computable title -- there is none"
    )
    for title in fallbacks:
        assert agenda_uncomputable(title) is None, (
            f"the mint's own fallback agenda is uncomputable: {title[:90]!r}"
        )


def test_filter_fascination_seeds_method_uses_helper():
    from dream import Subconscious

    sub = Subconscious.__new__(Subconscious)
    out = sub._filter_fascination_seeds(
        "biophilic engagement junk | topology of random graphs is fine"
    )
    assert "biophilic" not in out.lower()
    assert "topology" in out.lower() or "random graphs" in out.lower()
