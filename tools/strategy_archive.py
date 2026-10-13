"""Create-only strategy artifacts and explicit, versioned strategy selection.

No archive is opened on import. Callers supply its path and explicitly request
creation. SQLite transactions serialize selection across processes. HMAC seals
record prior controlled admission; they are not authentication against trusted
local code that can read the archive key. Strategies select workflow policy,
never weights, and neither this module nor rollback executes proposed code.
"""
from __future__ import annotations

import copy
from contextlib import contextmanager
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import tempfile
import time
import uuid

from retained_state import json_finite

SCHEMA = "astra.strategy-archive.v1"
MAX_RECORD_BYTES = 2_000_000
_HASH = re.compile(r"[0-9a-f]{64}")
_BASELINE = {"version": 1, "planning": "baseline", "tool_order": "original", "evidence_check": "baseline"}
_SQL = """
CREATE TABLE archive_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE artifacts (
 seq INTEGER PRIMARY KEY AUTOINCREMENT,
 id TEXT UNIQUE NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('candidate','evaluation','event')),
 body TEXT NOT NULL, sha256 TEXT NOT NULL, mac TEXT NOT NULL
);
CREATE TABLE current_baseline (
 singleton INTEGER PRIMARY KEY CHECK(singleton=1),
 body TEXT NOT NULL, sha256 TEXT NOT NULL, mac TEXT NOT NULL
);
CREATE TRIGGER artifacts_no_update BEFORE UPDATE ON artifacts
 BEGIN SELECT RAISE(ABORT, 'strategy artifacts are immutable'); END;
CREATE TRIGGER artifacts_no_delete BEFORE DELETE ON artifacts
 BEGIN SELECT RAISE(ABORT, 'strategy artifacts are immutable'); END;
PRAGMA user_version=1;
"""


class ArchiveError(ValueError):
    pass


class BaselineConflict(ArchiveError):
    """The expected selection version no longer owns this transition."""


def _canonical(value):
    try:
        json_finite(value)
        result = json.dumps(value, sort_keys=True, ensure_ascii=False,
                            separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError, OverflowError) as error:
        raise ArchiveError("archive value must be finite JSON") from error
    if len(result.encode("utf-8")) > MAX_RECORD_BYTES:
        raise ArchiveError("strategy record exceeds its size budget")
    return result


def strategy_digest(spec):
    return hashlib.sha256(_canonical(spec).encode("utf-8")).hexdigest()


def _strategy(spec):
    if (not isinstance(spec, dict) or set(spec) != {"version", "planning", "tool_order", "evidence_check"}
            or type(spec.get("version")) is not int or spec["version"] != 1
            or any(type(spec.get(k)) is not str for k in ("planning", "tool_order", "evidence_check"))
            or spec.get("planning") not in {"baseline", "goal_evidence", "stepwise"}
            or spec.get("tool_order") not in {"original", "reads_first"}
            or spec.get("evidence_check") not in {"baseline", "receipt_check"}):
        raise ArchiveError("unsupported declarative strategy")
    return json.loads(_canonical(spec))


def _pins(value, *, allow_empty=False):
    if not isinstance(value, dict) or (not value and not allow_empty):
        raise ArchiveError("explicit nonempty compatibility pins required")
    return json.loads(_canonical(value))


def evaluation_pins(report):
    """Copy evaluator bindings; labels alone do not grant eligibility."""
    if not isinstance(report, dict):
        raise ArchiveError("evaluation report must be an object")
    sources = report.get("source_hashes")
    if (not isinstance(sources, dict) or not sources or
            any(not isinstance(k, str) or not k or not isinstance(v, str) or not _HASH.fullmatch(v)
                for k, v in sources.items())):
        raise ArchiveError("evaluation source hashes unavailable")
    for field in ("schema_fingerprint", "suite_fingerprint"):
        if not isinstance(report.get(field), str) or not _HASH.fullmatch(report[field]):
            raise ArchiveError("evaluation task/schema fingerprint unavailable")
    provider = report.get("provider_pin")
    if not isinstance(provider, (str, dict)) or not provider:
        raise ArchiveError("evaluation provider pin unavailable")
    return _pins({"source_hashes": sources, "schema_fingerprint": report["schema_fingerprint"],
                  "suite_fingerprint": report["suite_fingerprint"], "provider_pin": provider})


def _version(value):
    if type(value) is not int or value < 0:
        raise ArchiveError("baseline version must be a nonnegative integer")
    return value


def _reason(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 2000:
        raise ArchiveError("an explicit transition reason is required")
    return value.strip()


def _mac(key, kind, identity, digest):
    return hmac.new(key, (kind + "\0" + identity + "\0" + digest).encode("utf-8"),
                    hashlib.sha256).hexdigest()


def _check_path(path):
    # Opening a link must not redirect a store selected by the operator.
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ArchiveError("symlink archive paths are refused")


class StrategyArchive:
    def __init__(self, path, *, create=False):
        self.path = Path(os.path.abspath(os.fspath(path)))
        _check_path(self.path)
        if not os.path.lexists(self.path):
            if not create:
                raise FileNotFoundError(self.path)
            self._create()
        # Existing blank, unreadable or foreign stores are never initialized.
        with self._connection() as connection:
            self._key(connection)

    def _create(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".strategy-new-", suffix=".sqlite3", dir=self.path.parent)
        os.close(fd)
        temporary = Path(name)
        try:
            connection = sqlite3.connect(temporary)
            try:
                connection.execute("PRAGMA synchronous=FULL")
                connection.executescript(_SQL)
                connection.executemany("INSERT INTO archive_meta VALUES (?,?)",
                    [("schema", SCHEMA), ("signing_key", secrets.token_hex(32))])
                connection.commit()
            finally:
                connection.close()
            with temporary.open("r+b") as stream:
                os.fsync(stream.fileno())
            # Create-only publication: never replace an existing book, even a
            # corrupt book or one another process created while we prepared.
            try:
                os.link(temporary, self.path)
            except FileExistsError:
                pass
        finally:
            temporary.unlink(missing_ok=True)

    @contextmanager
    def _connection(self, *, write=False):
        _check_path(self.path)
        try:
            with self.path.open("rb") as stream:
                if stream.read(16) != b"SQLite format 3\0":
                    raise ArchiveError("existing strategy archive is unreadable")
            uri = self.path.as_uri() + ("?mode=rw" if write else "?mode=ro")
            connection = sqlite3.connect(uri, uri=True, timeout=10, isolation_level=None)
        except (OSError, sqlite3.Error) as error:
            raise ArchiveError("strategy archive cannot be opened") from error
        try:
            if connection.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise ArchiveError("strategy archive integrity check failed")
            if write:
                connection.execute("BEGIN IMMEDIATE")
            self._key(connection)
            yield connection
            if write:
                connection.commit()
        except sqlite3.Error as error:
            if write:
                connection.rollback()
            raise ArchiveError("strategy archive transaction failed") from error
        except BaseException:
            if write:
                connection.rollback()
            raise
        finally:
            connection.close()

    def _key(self, connection):
        if connection.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ArchiveError("unsupported strategy archive schema")
        entries = dict(connection.execute("SELECT key,value FROM archive_meta"))
        if set(entries) != {"schema", "signing_key"} or entries["schema"] != SCHEMA:
            raise ArchiveError("foreign strategy archive")
        if not isinstance(entries["signing_key"], str) or not _HASH.fullmatch(entries["signing_key"]):
            raise ArchiveError("archive signing key is unreadable")
        triggers = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        if not {"artifacts_no_update", "artifacts_no_delete"} <= triggers:
            raise ArchiveError("immutable archive protections unavailable")
        return bytes.fromhex(entries["signing_key"])

    def _encode(self, connection, kind, identity, value):
        body = _canonical(value)
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
        return body, digest, _mac(self._key(connection), kind, identity, digest)

    def _decode(self, connection, kind, identity, row):
        if row is None:
            raise ArchiveError("archive artifact is missing")
        body, digest, signature = row
        if (not isinstance(body, str) or not isinstance(digest, str) or not _HASH.fullmatch(digest)
                or not isinstance(signature, str) or not _HASH.fullmatch(signature)
                or hashlib.sha256(body.encode("utf-8")).hexdigest() != digest
                or not hmac.compare_digest(_mac(self._key(connection), kind, identity, digest), signature)):
            raise ArchiveError("archive artifact seal mismatch")
        try:
            value = json.loads(body)
        except (TypeError, ValueError) as error:
            raise ArchiveError("archive artifact JSON is unreadable") from error
        if _canonical(value) != body or not isinstance(value, dict):
            raise ArchiveError("archive artifact is not canonical")
        return value

    def _insert(self, connection, kind, value):
        identity = value["id"]
        body, digest, signature = self._encode(connection, kind, identity, value)
        connection.execute("INSERT INTO artifacts(id,kind,body,sha256,mac) VALUES (?,?,?,?,?)",
                           (identity, kind, body, digest, signature))
        return copy.deepcopy(value)

    def _get(self, connection, kind, identity):
        row = connection.execute("SELECT body,sha256,mac FROM artifacts WHERE id=? AND kind=?",
                                 (identity, kind)).fetchone()
        value = self._decode(connection, kind, identity, row)
        if value.get("id") != identity or value.get("kind") != kind:
            raise ArchiveError("archive artifact identity mismatch")
        return value

    def _history(self, connection):
        events = [self._get(connection, "event", r[0]) for r in connection.execute(
            "SELECT id FROM artifacts WHERE kind='event' ORDER BY seq")]
        previous = None
        for version, event in enumerate(events):
            if event.get("before") != previous or event.get("after", {}).get("version") != version:
                raise ArchiveError("archive selection history is inconsistent")
            if event["after"].get("event_id") != event["id"]:
                raise ArchiveError("archive selection event mismatch")
            previous = event["after"]
        return events

    def _baseline(self, connection):
        row = connection.execute("SELECT body,sha256,mac FROM current_baseline WHERE singleton=1").fetchone()
        if row is None:
            if self._history(connection):
                raise ArchiveError("selection history exists without its current baseline")
            return None
        value = self._decode(connection, "baseline", "1", row)
        _version(value.get("version"))
        if strategy_digest(_strategy(value.get("spec"))) != value.get("strategy_digest"):
            raise ArchiveError("baseline strategy binding mismatch")
        _pins(value.get("pins"), allow_empty=value["spec"] == _BASELINE)
        events = self._history(connection)
        if not events or events[-1]["after"] != value:
            raise ArchiveError("current baseline differs from selection history")
        return value

    def _select(self, connection, before, after, *, action, reason):
        identity = "event-" + uuid.uuid4().hex
        after = copy.deepcopy(after)
        after["event_id"] = identity
        event = {"id": identity, "kind": "event", "schema": SCHEMA, "action": action,
                 "before": before, "after": after, "reason": _reason(reason), "committed_at": time.time()}
        self._insert(connection, "event", event)
        body, digest, signature = self._encode(connection, "baseline", "1", after)
        connection.execute("INSERT INTO current_baseline VALUES (1,?,?,?) ON CONFLICT(singleton) "
                           "DO UPDATE SET body=excluded.body,sha256=excluded.sha256,mac=excluded.mac",
                           (body, digest, signature))
        return copy.deepcopy(after)

    def initialize_baseline(self, spec, *, pins):
        spec = _strategy(spec)
        if spec != _BASELINE:
            raise ArchiveError("only the built-in identity strategy may initialize the archive")
        pins = _pins(pins, allow_empty=spec == _BASELINE)
        with self._connection(write=True) as connection:
            current = self._baseline(connection)
            if current is not None:
                return current  # Never reset an adopted selection on startup.
            return self._select(connection, None,
                {"version": 0, "spec": spec, "strategy_digest": strategy_digest(spec), "pins": pins,
                 "source_candidate_id": None, "source_evaluation_id": None},
                action="initialize", reason="explicit initial strategy")

    def baseline(self):
        with self._connection() as connection:
            return self._baseline(connection)

    def create_candidate(self, spec, *, provenance=None):
        spec = _strategy(spec)
        provenance = {} if provenance is None else json.loads(_canonical(provenance))
        if not isinstance(provenance, dict):
            raise ArchiveError("proposal provenance must be an object")
        value = {"id": "candidate-" + uuid.uuid4().hex, "kind": "candidate", "schema": SCHEMA,
                 "created_at": time.time(), "spec": spec, "strategy_digest": strategy_digest(spec),
                 "provenance": provenance}
        with self._connection(write=True) as connection:
            return self._insert(connection, "candidate", value)

    def record_evaluation(self, candidate_id, receipt):
        from tools.strategy_evaluation import receipt_report, validate_receipt
        report = copy.deepcopy(receipt) if isinstance(receipt, dict) else receipt_report(receipt)
        report = json.loads(_canonical(report))
        with self._connection(write=True) as connection:
            candidate = self._get(connection, "candidate", candidate_id)
            baseline = self._baseline(connection)
            if baseline is None:
                raise ArchiveError("initialize the baseline before evaluating")
            expected = {"baseline_spec_hash": baseline["strategy_digest"],
                        "candidate_spec_hash": candidate["strategy_digest"],
                        "baseline_version": baseline["version"]}
            if not isinstance(report, dict) or any(report.get(k) != v for k, v in expected.items()):
                raise BaselineConflict("evaluation belongs to a different candidate or baseline")
            _version(report.get("baseline_version"))
            pins = evaluation_pins(report)
            verified, refusal = False, None
            try:
                validated = validate_receipt(receipt, **expected)
            except ValueError as error:
                refusal = str(error)[:600]
            else:
                validated = json.loads(_canonical(validated))
                if validated != report:
                    raise ArchiveError("evaluation receipt changed during admission")
                verified = True
            gate = report.get("gate")
            if not isinstance(gate, dict) or type(gate.get("passed")) is not bool:
                raise ArchiveError("evaluation gate is malformed")
            value = {"id": "evaluation-" + uuid.uuid4().hex, "kind": "evaluation", "schema": SCHEMA,
                     "created_at": time.time(), "candidate_id": candidate_id,
                     **expected, "pins": pins, "report": report,
                     "verification": "process_issued_evaluator" if verified else "unverified",
                     "eligible": bool(verified and gate["passed"]), "gate": gate,
                     "summary": {"gain": gate.get("gain"), "reasons": gate.get("reasons", [])},
                     "verification_refusal": refusal}
            return self._insert(connection, "evaluation", value)

    def adopt(self, candidate_id, evaluation_id, *, expected_version, current_pins, reason):
        expected_version, current_pins = _version(expected_version), _pins(current_pins)
        with self._connection(write=True) as connection:
            baseline = self._baseline(connection)
            if baseline is None or baseline["version"] != expected_version:
                raise BaselineConflict("baseline changed before adoption")
            candidate = self._get(connection, "candidate", candidate_id)
            evaluation = self._get(connection, "evaluation", evaluation_id)
            if (evaluation.get("candidate_id") != candidate_id or
                    evaluation.get("candidate_spec_hash") != candidate["strategy_digest"] or
                    evaluation.get("baseline_spec_hash") != baseline["strategy_digest"] or
                    evaluation.get("baseline_version") != expected_version):
                raise BaselineConflict("evaluation no longer owns this transition")
            if evaluation.get("verification") != "process_issued_evaluator" or evaluation.get("eligible") is not True:
                raise ArchiveError("only a controlled real evaluator pass is eligible")
            if evaluation["pins"] != current_pins or evaluation_pins(evaluation["report"]) != current_pins:
                raise ArchiveError("evaluation source/provider/task pins changed")
            from tools.strategy_evaluation import current_receipt_pins
            fresh = current_receipt_pins(evaluation["report"])
            if fresh != {key: current_pins[key] for key in
                         ("source_hashes", "schema_fingerprint", "suite_fingerprint")}:
                raise ArchiveError("current evaluation implementation/schema/tasks changed")
            spec = _strategy(candidate["spec"])
            if strategy_digest(spec) != candidate["strategy_digest"]:
                raise ArchiveError("candidate strategy binding changed")
            return self._select(connection, baseline,
                {"version": expected_version + 1, "spec": spec,
                 "strategy_digest": candidate["strategy_digest"], "pins": current_pins,
                 "source_candidate_id": candidate_id, "source_evaluation_id": evaluation_id}, action="adopt", reason=reason)

    def rollback(self, *, expected_version, current_pins, reason):
        """Restore the preceding selection snapshot, keeping every artifact/event."""
        expected_version, current_pins = _version(expected_version), _pins(current_pins)
        with self._connection(write=True) as connection:
            baseline = self._baseline(connection)
            if baseline is None or baseline["version"] != expected_version:
                raise BaselineConflict("baseline changed before rollback")
            events = self._history(connection)
            previous = events[-1]["before"]
            if previous is None:
                raise ArchiveError("initial baseline has no prior selection")
            # The built-in identity workflow needs no experimental provider pin.
            # Restoring another accepted workflow requires the same context.
            if previous["spec"] != _BASELINE:
                # Fresh independent runs have different subject partitions. The
                # previous run keeps its own task pin; compatibility compares
                # source/schema/provider, then rechecks those previous tasks.
                context = ("source_hashes", "schema_fingerprint", "provider_pin")
                if any(previous["pins"].get(k) != current_pins.get(k) or
                       baseline["pins"].get(k) != current_pins.get(k) for k in context):
                    raise ArchiveError("rollback source/provider/schema compatibility changed")
                evaluation = self._get(connection, "evaluation", previous["source_evaluation_id"])
                if evaluation["pins"] != previous["pins"] or evaluation.get("eligible") is not True:
                    raise ArchiveError("prior strategy lacks its controlled evaluation")
                from tools.strategy_evaluation import current_receipt_pins
                fresh = current_receipt_pins(evaluation["report"])
                if fresh != {k: previous["pins"][k] for k in
                             ("source_hashes", "schema_fingerprint", "suite_fingerprint")}:
                    raise ArchiveError("previous evaluation source/schema/tasks changed")
            restored = copy.deepcopy(previous)
            restored["version"] = expected_version + 1
            return self._select(connection, baseline, restored, action="rollback", reason=reason)

    def restore_builtin(self, *, expected_version, reason):
        """Explicit recovery to identity after provider/source compatibility drift.

        No experimental workflow is restored or declared compatible. This does
        not require a model/provider, and retains every prior archived artifact.
        """
        expected_version = _version(expected_version)
        with self._connection(write=True) as connection:
            baseline = self._baseline(connection)
            if baseline is None or baseline["version"] != expected_version:
                raise BaselineConflict("baseline changed before built-in restoration")
            return self._select(connection, baseline,
                {"version": expected_version + 1, "spec": copy.deepcopy(_BASELINE),
                 "strategy_digest": strategy_digest(_BASELINE), "pins": {},
                 "source_candidate_id": None, "source_evaluation_id": None},
                action="restore_builtin", reason=reason)

    def get_candidate(self, identity):
        with self._connection() as connection:
            return self._get(connection, "candidate", identity)

    def get_evaluation(self, identity):
        with self._connection() as connection:
            return self._get(connection, "evaluation", identity)

    def _list(self, kind):
        with self._connection() as connection:
            return [self._get(connection, kind, row[0]) for row in connection.execute(
                "SELECT id FROM artifacts WHERE kind=? ORDER BY seq", (kind,))]

    def list_candidates(self):
        return self._list("candidate")

    def list_evaluations(self):
        return self._list("evaluation")

    def history(self):
        with self._connection() as connection:
            self._baseline(connection)
            return self._history(connection)


def peek_baseline(path):
    """Read for runtime selection; a missing archive stays missing."""
    if not os.path.lexists(path):
        return None
    return StrategyArchive(path).baseline()
