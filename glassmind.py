"""
glassmind.py — The Glass Mind: a read-only window into Astra's predictive self.

Because v3-Ω makes every mood shift, belief, and action trace back to a measured
SurpriseReport, Astra's inner state is — for the first time — fully introspectable. This
module exposes it over the existing Flask dashboard as two tiny, read-only JSON endpoints
and serves the companion panel (glassmind.html).

It is deliberately decoupled: it takes a *callable* that returns the live Subconscious (or
its .omega), so it neither imports dream.py nor holds a stale reference. Wire it in my
app factory with one line:

    from glassmind import init_glassmind
    init_glassmind(app, lambda: subconscious)

Endpoints:
    GET /omega/introspect   → current baseline, regime, exploration pressure, the recent
                              surprise series, and the learned value of each intervention
                              for a handful of representative situations.
    GET /omega/glassmind    → the self-contained HTML panel (glassmind.html).

Everything degrades gracefully: if Ω isn't wired (omega is None), the endpoint returns
{"available": false} and the panel shows a friendly "predictive layer offline" state.
"""

from __future__ import annotations

import json
import os
from typing import Any, Callable, Optional


def build_introspection(omega: Any) -> dict:
    """Assemble the full introspection payload from a live Omega facade. Pure / testable."""
    if omega is None:
        return {"available": False, "reason": "omega not wired"}

    payload: dict = {"available": True}

    # --- Oracle: baseline, regime, exploration pressure, recent surprise series ---
    try:
        payload["oracle"] = omega.oracle.introspect()
    except Exception as e:  # noqa: BLE001
        payload["oracle"] = {"error": str(e)}
    try:
        payload["surprise_series"] = [
            {"magnitude": round(r.magnitude, 4),
             "valence": round(r.valence, 4),
             "regime": r.regime}
            for r in getattr(omega.oracle, "history", [])
        ]
    except Exception:  # noqa: BLE001
        payload["surprise_series"] = []

    # --- Efficacy: learned intervention values across representative situations ---
    try:
        from efficacy import Situation  # local import; same package
        situations = {
            "stuck_high_err_confused": Situation(True, "stalled", "high", "confused"),
            "steady_nominal": Situation(False, "steady", "low", "nominal"),
            "surging_flow": Situation(False, "surging", "low", "flow"),
        }
        payload["efficacy"] = {
            label: {"values": omega.efficacy.report(sit),
                    "best": omega.efficacy.best_known(sit)[0]}
            for label, sit in situations.items()
        }
    except Exception as e:  # noqa: BLE001
        payload["efficacy"] = {"error": str(e)}

    # --- Affect snapshot, if the mood layer is present ---
    try:
        if getattr(omega, "affect", None) is not None and hasattr(omega.affect, "snapshot"):
            payload["affect"] = omega.affect.snapshot()
    except Exception:  # noqa: BLE001
        pass

    return payload


def build_continuity_payload(workspace: str, project: Optional[dict] = None) -> dict:
    """Read-only continuity snapshot for dashboard/API surfaces."""
    try:
        from continuity import ContinuityLedger, format_obligation_for_prompt
        ledger = ContinuityLedger(workspace)
        claims = []
        try:
            # Paper() creates its directories; this path only reads existing
            # claim data and never initializes a manuscript during a poll.
            with open(os.path.join(workspace, "paper", "claims.json"),
                      "r", encoding="utf-8") as fh:
                paper_data = json.load(fh)
            if isinstance(paper_data, dict):
                claims = list(paper_data.get("claims") or [])
        except Exception:  # noqa: BLE001
            claims = []
        data = ledger.load(preserve_unreadable=False)
        obligation = (
            # A state view is a READ. This used to persist on every poll,
            # so three browser pollers collided on os.replace and her
            # ledger was renamed aside and continued empty (2026-09-02).
            ledger.update_from_project(project, claims=claims, persist=False)
            if project is not None else
            data.get("active_obligation")
        )
        events = list(data.get("events") or [])
        return {
            "available": True,
            "active_obligation": obligation,
            "prompt": format_obligation_for_prompt(obligation),
            "recent_events": events[-5:],
            "event_count": len(events),
            "path": ledger.path,
        }
    except Exception as e:  # noqa: BLE001
        return {
            "available": False,
            "reason": f"{type(e).__name__}: {e}",
            "active_obligation": None,
            "prompt": "Continuity ledger unavailable.",
            "recent_events": [],
            "event_count": 0,
        }


def _paper_snapshot(paper_dir: str):
    """Validated, constructor-free view: GET never creates or repairs a book."""
    from paper import Paper, validate_paper_data, validate_references_data
    data = {"question": "", "hypothesis": "", "sections": {},
            "claims": [], "limitations": [], "meta": {}}
    refs = []
    try:
        with open(os.path.join(paper_dir, "claims.json"), encoding="utf-8") as handle:
            data.update(validate_paper_data(json.load(handle)))
    except FileNotFoundError:
        pass
    try:
        with open(os.path.join(paper_dir, "references.json"), encoding="utf-8") as handle:
            refs = validate_references_data(json.load(handle))["references"]
    except FileNotFoundError:
        pass
    snapshot = Paper.__new__(Paper)
    snapshot._data = data
    snapshot._refs = refs
    return snapshot


def init_glassmind(app, get_subconscious: Callable[[], Any],
                   html_path: Optional[str] = None) -> None:
    """
    Register the Glass Mind routes on an existing Flask `app`.

    get_subconscious() must return the live Subconscious (or any object exposing `.omega`),
    or None if it isn't constructed yet.
    """
    from flask import Response, jsonify  # imported here so the module loads without Flask

    here = os.path.dirname(os.path.abspath(__file__))
    html_file = html_path or os.path.join(here, "glassmind.html")

    def _omega():
        sub = get_subconscious()
        if sub is None:
            return None
        return getattr(sub, "omega", None) if not hasattr(sub, "oracle") else sub

    @app.route("/omega/introspect")
    def omega_introspect():  # noqa: ANN202
        return jsonify(build_introspection(_omega()))

    @app.route("/omega/glassmind")
    def omega_glassmind():  # noqa: ANN202
        try:
            with open(html_file, "r", encoding="utf-8") as f:
                return Response(f.read(), mimetype="text/html")
        except FileNotFoundError:
            return Response("<h1>Glass Mind panel not found.</h1>", mimetype="text/html",
                            status=404)

    @app.route("/omega/paper")
    def omega_paper():  # noqa: ANN202
        # Read-only data view of the living research paper (question + claim ledger).
        try:
            sub = get_subconscious()
            p = _paper_snapshot(os.path.join(sub.brain.artificer.workspace, "paper"))
            return jsonify({
                "question": p.question,
                "open_questions": p.open_count(),
                "resolved": p.resolved_count(),
                "claims": p._data.get("claims", []),
                "limitations": p._data.get("limitations", []),
                "markdown": p.render_markdown(),
            })
        except Exception as e:  # noqa: BLE001
            return jsonify({"error": f"{type(e).__name__}: {e}"})

    @app.route("/omega/paper.html")
    def omega_paper_html():  # noqa: ANN202
        # A self-refreshing window onto the manuscript as it grows.
        from html import escape as _escape
        try:
            sub = get_subconscious()
            p = _paper_snapshot(os.path.join(sub.brain.artificer.workspace, "paper"))
            body = p.render_markdown()
        except Exception as e:  # noqa: BLE001
            body = f"(no paper yet: {type(e).__name__}: {e})"
        html_doc = (
            "<html><head><title>ASTRA - paper</title>"
            "<meta http-equiv='refresh' content='15'>"
            "<style>body{background:#0b0b0f;color:#d8d8e0;"
            "font:14px/1.6 ui-monospace,SFMono-Regular,monospace;"
            "max-width:820px;margin:2rem auto;padding:0 1rem}</style></head>"
            "<body><pre style='white-space:pre-wrap'>" + _escape(body) + "</pre></body></html>"
        )
        return Response(html_doc, mimetype="text/html")

    @app.route("/omega/continuity")
    def omega_continuity():  # noqa: ANN202
        try:
            sub = get_subconscious()
            project = sub.brain.state.load_project()
            workspace = sub.brain.artificer.workspace
            return jsonify(build_continuity_payload(workspace, project))
        except Exception as e:  # noqa: BLE001
            return jsonify({
                "available": False,
                "reason": f"{type(e).__name__}: {e}",
                "active_obligation": None,
                "prompt": "Continuity ledger unavailable.",
                "recent_events": [],
                "event_count": 0,
            })

    # ── MAGNUM OPUS: the Mirror — the self-portrait dashboard ─────────────────────
    @app.route("/omega/mirror")
    def omega_mirror():  # noqa: ANN202
        """JSON view of Astra's observational self-model: trait posteriors, recent
        self-surprise, the standing meta-question (if any)."""
        try:
            omega = _omega()
            if omega is None or getattr(omega, "mirror", None) is None:
                return jsonify({"available": False, "reason": "mirror not wired"})
            payload = {"available": True}
            payload.update(omega.mirror.introspect())
            mq = omega.mirror.meta_question(consume=False)
            if mq:
                payload["meta_question"] = mq
            return jsonify(payload)
        except Exception as e:  # noqa: BLE001
            return jsonify({"available": False, "reason": f"{type(e).__name__}: {e}"})

    @app.route("/omega/mirror.html")
    def omega_mirror_html():  # noqa: ANN202
        """Self-refreshing human-readable view of the self-portrait — meant for the
        same dashboard surface the paper view uses, in the same visual idiom."""
        from html import escape as _escape
        try:
            omega = _omega()
            if omega is None or getattr(omega, "mirror", None) is None:
                body = "(mirror not wired)"
            else:
                p = omega.mirror.self_portrait()
                mq = omega.mirror.meta_question(consume=False)
                lines = ["# The Mirror — observational self\n",
                         f"_{p.get('narrative', '')}_\n",
                         f"recent self-surprise: **{p.get('recent_self_surprise', 0)}**  ",
                         f"recent self-valence: **{p.get('recent_self_valence', 0)}**  ",
                         f"history depth: {p.get('history_len', 0)}\n",
                         "\n## Observed tendencies\n"]
                for name, t in sorted((p.get("traits") or {}).items()):
                    settled = "settled" if t.get("settled") else "tentative"
                    lines.append(
                        f"- **{name}**: {t.get('score', 0):.2f} "
                        f"(±{t.get('uncertainty', 0):.2f}, n={t.get('samples', 0)}, {settled})"
                    )
                if mq:
                    lines.append(f"\n## Standing meta-question\n> {mq}\n")
                body = "\n".join(lines)
        except Exception as e:  # noqa: BLE001
            body = f"(mirror unavailable: {type(e).__name__}: {e})"
        html_doc = (
            "<html><head><title>ASTRA - mirror</title>"
            "<meta http-equiv='refresh' content='15'>"
            "<style>body{background:#0b0b0f;color:#d8d8e0;"
            "font:14px/1.6 ui-monospace,SFMono-Regular,monospace;"
            "max-width:820px;margin:2rem auto;padding:0 1rem}"
            "h1,h2{color:#a8b8e8} blockquote{color:#e8c878;border-left:2px solid #e8c878;"
            "padding-left:0.8rem;margin-left:0}</style></head>"
            "<body><pre style='white-space:pre-wrap'>" + _escape(body) + "</pre></body></html>"
        )
        return Response(html_doc, mimetype="text/html")


__all__ = ["init_glassmind", "build_introspection", "build_continuity_payload"]
