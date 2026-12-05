"""Dashboard controls for explicit, bounded strategy-learning jobs."""
from __future__ import annotations

from copy import deepcopy
import threading
import time
import uuid

from flask import Blueprint, jsonify, request
from strategy_workflow import BASELINE, strategy_digest
import strategy_runtime
from tools.strategy_archive import StrategyArchive, BaselineConflict
from tools.strategy_evaluation import RuntimeGenerationProvider, current_receipt_pins, SCOPE
from tools import strategy_search


def register(app, get_llm, *, archive_path=None, search_fn=None):
    path = strategy_runtime.DEFAULT_ARCHIVE if archive_path is None else archive_path
    from pathlib import Path
    path = Path(path)
    search_fn = search_fn or strategy_search.search
    routes = Blueprint("strategy_learning", __name__)
    lock = threading.RLock()
    event = threading.Event()
    job = {"id": None, "status": "idle", "phase": None, "error": None, "result": None}
    running = {"queued", "running", "cancelling"}

    def backend():
        llm = None
        try:
            llm = get_llm()
            provider = RuntimeGenerationProvider(llm)
            return llm, {"ready": True, "model": provider.provider_pin["model"],
                "reason": "Local native client configured; a real generation is checked during search."}
        except Exception as error:
            return llm, {"ready": False, "model": None,
                "reason": f"{type(error).__name__}: {error}"[:300]}

    def inputs(allowed):
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or set(body) - set(allowed):
            raise ValueError("request must contain only the supported JSON fields")
        return body

    def response_error(error, code=400):
        return jsonify(ok=False, error=f"{type(error).__name__}: {error}"[:600]), code

    def is_busy():
        return job["status"] in running

    @routes.get("/api/strategy/state")
    def state():
        llm, link = backend()
        active = {"version": 0, "spec": deepcopy(BASELINE), "strategy_digest": strategy_digest(BASELINE),
                  "source_candidate_id": None, "pins": {}}
        archive_state = {"candidates": [], "evaluations": [], "last_comparison": None}
        error = None
        if path.exists():
            try:
                store = StrategyArchive(path, create=False)
                active = store.baseline() or active
                archive_state["candidates"] = store.list_candidates()[-20:]
                # Hidden evaluation traces remain in the local sealed archive;
                # the dashboard receives comparisons, never proposer feedback.
                current_provider = RuntimeGenerationProvider(llm) if link["ready"] else None
                for evaluation in store.list_evaluations()[-20:]:
                    visible = {key: value for key, value in evaluation.items() if key not in {"report", "pins"}}
                    if visible["eligible"]:
                        try:
                            if current_provider is None:
                                raise ValueError("native provider unavailable")
                            fresh = current_receipt_pins(evaluation["report"], current_provider)
                            if fresh != evaluation["pins"]:
                                raise ValueError("source/provider/task pins changed; new comparison required")
                        except Exception as exc:
                            visible["eligible"] = False
                            visible["current_eligibility_refusal"] = str(exc)[:300]
                    archive_state["evaluations"].append(visible)
                effective = strategy_runtime.load_snapshot(llm, archive_path=path)
                active["runtime_compatible"] = effective.get("fallback_reason") is None
                active["compatibility_error"] = effective.get("fallback_reason")
                archive_state["last_comparison"] = (archive_state["evaluations"][-1]
                    if archive_state["evaluations"] else None)
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"[:600]
        with lock:
            current_job = deepcopy(job)
        return jsonify(ok=error is None, available=True, active=active, archive=archive_state,
            runtime=strategy_runtime.status(), job=current_job, backend=link,
            policy={"auto_adopt": False, "max_candidates": 2, "max_calls_per_comparison": 64,
                    "scope": SCOPE}, error=error)

    @routes.post("/api/strategy/search")
    def start():
        try:
            body = inputs({"max_candidates"})
            count = body.get("max_candidates", 2)
            if type(count) is not int or not 1 <= count <= 2:
                raise ValueError("max_candidates must be 1 or 2")
            llm, link = backend()
            if not link["ready"]:
                return jsonify(ok=False, error=link["reason"]), 503
            with lock:
                if is_busy():
                    return jsonify(ok=False, error="A strategy job is already running."), 409
                event.clear()
                job.update(id=uuid.uuid4().hex, status="queued", phase="propose", error=None,
                           result=None, progress=None, started_at=time.time(), finished_at=None)

                def progress(value):
                    with lock:
                        job["phase"] = value.get("phase", job["phase"])
                        job["progress"] = deepcopy(value)

                def work():
                    with lock:
                        if not event.is_set():
                            job["status"] = "running"
                    final = {"status": "failed", "error": "Strategy worker stopped unexpectedly."}
                    try:
                        result = search_fn(llm, archive_path=path, max_candidates=count,
                                           cancelled=event.is_set, progress=progress)
                        final = {"status": "cancelled" if event.is_set() else "completed", "result": result}
                    except Exception as error:
                        final = {"status": "cancelled" if event.is_set() else "failed",
                                 "error": f"{type(error).__name__}: {error}"[:600]}
                    finally:
                        with lock:
                            if event.is_set():
                                final["status"] = "cancelled"
                            job.update(**final, finished_at=time.time())
                worker = threading.Thread(target=work, name="astra-strategy-search", daemon=True)
                try:
                    worker.start()
                except Exception as error:
                    job.update(status="failed", error=f"{type(error).__name__}: {error}"[:600], finished_at=time.time())
                    raise
                identity = job["id"]
            return jsonify(ok=True, job_id=identity, auto_adopt=False), 202
        except Exception as error:
            return response_error(error)

    @routes.post("/api/strategy/cancel")
    def cancel():
        try:
            inputs(set())
            with lock:
                if not is_busy():
                    return jsonify(ok=True, status=job["status"], cancellation_requested=False)
                event.set()
                job["status"] = "cancelling"
            return jsonify(ok=True, cancellation_requested=True,
                reason="Stops at the next call boundary; an in-flight request has a 60-second timeout.")
        except Exception as error:
            return response_error(error)

    @routes.post("/api/strategy/adopt")
    def adopt():
        try:
            body = inputs({"candidate_id", "evaluation_id", "expected_version"})
            if (set(body) != {"candidate_id", "evaluation_id", "expected_version"} or
                    any(not isinstance(body[key], str) or not body[key] for key in ("candidate_id", "evaluation_id")) or
                    type(body["expected_version"]) is not int or body["expected_version"] < 0):
                raise ValueError("adoption needs exact candidate/evaluation IDs and expected_version")
            with lock:
                if is_busy():
                    return jsonify(ok=False, error="Wait for the comparison job to finish."), 409
                llm, link = backend()
                if not link["ready"]:
                    return jsonify(ok=False, error=link["reason"]), 503
                selected = strategy_search.adopt(llm, **body, archive_path=path, reason="explicit dashboard adoption")
            return jsonify(ok=True, active=selected,
                           effect="Selected for the next native tool turn; current turn retains its snapshot.")
        except BaselineConflict as error:
            return response_error(error, 409)
        except Exception as error:
            return response_error(error)

    @routes.post("/api/strategy/rollback")
    def rollback():
        try:
            body = inputs({"expected_version", "reason", "target"})
            if ({"expected_version", "reason"} - set(body) or type(body["expected_version"]) is not int or
                    body["expected_version"] < 0 or not isinstance(body["reason"], str) or not body["reason"].strip()):
                raise ValueError("rollback needs expected_version and an explicit reason")
            if body.get("target", "previous") not in ("previous", "builtin"):
                raise ValueError("rollback target must be previous or builtin")
            with lock:
                if is_busy():
                    return jsonify(ok=False, error="Wait for the comparison job to finish."), 409
                selected = strategy_search.rollback(None if body.get("target") == "builtin" else get_llm(), **body, archive_path=path)
            return jsonify(ok=True, active=selected)
        except BaselineConflict as error:
            return response_error(error, 409)
        except Exception as error:
            return response_error(error)

    app.register_blueprint(routes)
    return {"job": job, "lock": lock, "cancel": event}
