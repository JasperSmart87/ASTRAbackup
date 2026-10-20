"""Execution provenance for experiments, independent of the runtime and models.

A receipt records captured code and process streams. It does not establish that
an experiment's design, printed assertions, or interpretation is scientifically
correct. Legacy display text is deliberately never a receipt.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import math
import re
import uuid

SCHEMA = "astra.experiment-receipt.v1"
# Execute captured bytes, not a mutable file re-opened after capture. Base64
# preserves Python source encoding cookies without a command-line size limit.
SNAPSHOT_BOOTSTRAP = (
    "import sys,os,types,base64; target=sys.argv[1]; sys.argv=sys.argv[1:]; "
    "sys.path[0]=os.path.dirname(target); body=base64.b64decode(sys.stdin.buffer.read()); "
    "module=types.ModuleType('__main__'); module.__file__=target; "
    "module.__package__=None; module.__cached__=None; "
    "sys.modules['__main__']=module; exec(compile(body,target,'exec'),module.__dict__)"
)
_NUMBER = r"[-+]?(?:(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?|inf(?:inity)?|nan)"
_TOKEN = re.compile(r"(?<![\w.+-])" + _NUMBER + r"(?!\w|\.\d)", re.I)
_ASSIGNMENT = re.compile(
    r"(?<![\w.])(?P<name>[A-Za-z_][\w]*(?:\.[A-Za-z_][\w]*|\[\d+\])*)"
    r"\s*[:=]\s*(?P<value>" + _NUMBER + r")(?!\w|\.\d)", re.I)
# ASTRA_LABELLED_MEASUREMENTS (live 2026-10-14 23:14, run 3e0ade22): a line
# "Betti-0 (o=4, perturbed): 1" was read as the assignment o=4, the next line
# as o=5 -> "ambiguous repeated measurement o", measurements={} and the real
# Betti values were never captured. A whole line "<label>: <number>" whose
# label is not a bare identifier is now one measurement keyed by its full
# label (betti_0_o_4_perturbed). 0 = exact old reading.
_LABELLED = re.compile(
    r"(?m)^[ \t]*(?P<label>[A-Za-z][^\n:]*?[^\s:])[ \t]*:[ \t]*(?P<value>"
    + _NUMBER + r")[ \t]*\r?$", re.I)


def labelled_on():
    import os  # noqa: PLC0415
    return os.environ.get("ASTRA_LABELLED_MEASUREMENTS", "1") != "0"


def label_key(label):
    """'Betti-0 (o=4, perturbed)' -> 'betti_0_o_4_perturbed' (a metric name
    RECORD can quote as name=value)."""
    key = re.sub(r"[^0-9A-Za-z]+", "_", label).strip("_").lower()
    if key and key[0].isdigit():
        key = "m_" + key
    return key


class ReceiptError(ValueError):
    pass


class ExecutionReport(str):
    """Keep existing text consumers compatible without discarding provenance."""
    def __new__(cls, text, execution_receipt=None, command=None):
        obj = super().__new__(cls, text)
        obj.execution_receipt = copy.deepcopy(execution_receipt)
        obj.execution_command_sha256 = (_digest(command.strip().encode("utf-8"))
                                        if isinstance(command, str) else None)
        return obj


class ActionReport(str):
    """A successful byte-changing PATCH, bound to the exact dispatched command."""
    def __new__(cls, text, action_receipt=None):
        obj = super().__new__(cls, text)
        obj.action_receipt = copy.deepcopy(action_receipt)
        return obj


def build_patch_receipt(command, target, before, after):
    if not isinstance(before, bytes) or not isinstance(after, bytes) or before == after:
        raise ReceiptError("PATCH did not produce a verified byte change")
    return _seal({"schema": "astra.patch-receipt.v1", "command_sha256": _digest(command.strip().encode("utf-8")),
                  "target": target, "before_sha256": _digest(before), "after_sha256": _digest(after),
                  "before_b64": base64.b64encode(before).decode("ascii"),
                  "after_b64": base64.b64encode(after).decode("ascii")})


def checked_patch_receipt(report, command):
    receipt = getattr(report, "action_receipt", None)
    if isinstance(report, dict):
        receipt = report.get("action_receipt")
    try:
        if receipt["schema"] != "astra.patch-receipt.v1":
            return None
        if receipt["command_sha256"] != _digest(command.strip().encode("utf-8")):
            return None
        if not isinstance(receipt["target"], str) or not receipt["target"]:
            return None
        before = base64.b64decode(receipt["before_b64"], validate=True)
        after = base64.b64decode(receipt["after_b64"], validate=True)
        if before == after or _digest(before) != receipt["before_sha256"] or _digest(after) != receipt["after_sha256"]:
            return None
        if _seal(receipt)["receipt_sha256"] != receipt["receipt_sha256"]:
            return None
        return copy.deepcopy(receipt)
    except (TypeError, KeyError, ValueError, AttributeError):
        return None


def checked_report_receipt(report, command=None):
    """Reject display text and receipts copied from a different command."""
    receipt = getattr(report, "execution_receipt", None)
    digest = getattr(report, "execution_command_sha256", None)
    if isinstance(report, dict):
        receipt = report.get("execution_receipt")
        digest = report.get("execution_command_sha256")
    if command is not None and digest != _digest(command.strip().encode("utf-8")):
        return None
    try:
        return validate_execution_receipt(receipt)
    except ReceiptError:
        return None


def escape_record_field(value):
    """Serialize one RECORD field without changing its pipes or backslashes."""
    if not isinstance(value, str):
        raise ReceiptError("RECORD fields must be strings")
    return value.replace("\\", "\\\\").replace("|", "\\|")


def split_record_payload(payload):
    """Keep note/code pipes intact; kind and optional run ref are suffix fields."""
    fields, field, index = [], [], 0
    while index < len(payload):
        char = payload[index]
        if char == "\\" and index + 1 < len(payload) and payload[index + 1] in "\\|":
            index += 1
            field.append(payload[index])
        elif char == "|":
            fields.append("".join(field))
            field = []
        else:
            field.append(char)
        index += 1
    fields.append("".join(field))
    if len(fields) < 2:
        raise ReceiptError("RECORD needs claim_id | result | kind [| artifact_ref]")
    kinds = {"experiment", "reasoning", "literature"}
    if len(fields) >= 3 and fields[-1].strip().lower() in kinds:
        kind, ref, end = fields[-1].strip().lower(), "", -1
    elif len(fields) >= 4 and fields[-2].strip().lower() in kinds:
        kind, ref, end = fields[-2].strip().lower(), fields[-1].strip(), -2
    else:
        kind, ref, end = "reasoning", "", len(fields)
    return fields[0].strip(), "|".join(fields[1:end]).strip(), kind, ref


def _digest(value):
    return hashlib.sha256(value).hexdigest()


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def _normalise(text):
    return text.translate(str.maketrans({"\u2212": "-", "\ufe63": "-",
                                        "\uff0d": "-", "\uff0b": "+"}))


def _numeric(token):
    token = token.replace(",", "")
    if re.fullmatch(r"[-+]?\d+", token):
        return int(token)
    value = float(token)
    if not math.isfinite(value):
        raise ReceiptError("non-finite measurement")
    if value == 0 and any(c.isdecimal() and int(c) != 0
                          for c in token.lower().split("e", 1)[0]):
        raise ReceiptError("measurement underflows numeric range")
    return value


def _json_measurements(text):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ReceiptError("duplicate JSON metric name")
            result[key] = value
        return result
    return json.loads(text, parse_float=_numeric, parse_constant=_numeric,
                      object_pairs_hook=pairs)


def parse_measurements(text, *, strict=False, labelled=None):
    """Read named scalar assignments/JSON; never pool anonymous prose numbers.

    A lone numeric output retains compatibility as the explicit metric 'value'.
    Repeated names with different values are ambiguous and cannot support RECORD.
    Strict mode rejects numerical prose not accounted for by an exact metric.
    """
    if not isinstance(text, str):
        raise ReceiptError("measurement text must be a string")
    text = _normalise(text)
    if labelled is None:
        labelled = labelled_on()
    values, errors, ambiguous = {}, [], set()

    def add(name, value):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return
        if isinstance(value, float) and not math.isfinite(value):
            errors.append(f"non-finite measurement {name}")
            return
        if name in ambiguous:
            return
        if name in values and values[name] != value:
            values.pop(name)
            ambiguous.add(name)
            errors.append(f"ambiguous repeated measurement {name}")
        else:
            values[name] = value

    def flatten(value, prefix=""):
        if isinstance(value, dict):
            for key, item in value.items():
                if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z_]\w*", key):
                    if strict:
                        raise ReceiptError("use identifier metric names in measurement JSON")
                    continue
                flatten(item, f"{prefix}.{key}" if prefix else key)
        elif isinstance(value, list):
            for i, item in enumerate(value):
                flatten(item, f"{prefix}[{i}]")
        elif prefix:
            if isinstance(value, str) and strict and _TOKEN.search(value):
                raise ReceiptError("numeric strings are not typed measurements")
            add(prefix, value)

    stripped = text.strip()
    try:
        data = _json_measurements(stripped)
    except (ValueError, TypeError):
        data = None
    if isinstance(data, dict):
        flatten(data)
        if strict and errors:
            raise ReceiptError("; ".join(errors))
        return values, errors
    if re.fullmatch(_NUMBER, stripped, re.I):
        try:
            add("value", _numeric(stripped))
        except ReceiptError as error:
            errors.append(str(error))
        if strict and errors:
            raise ReceiptError("; ".join(errors))
        return values, errors
    remaining = list(text)
    scan = text
    if labelled:
        for match in _LABELLED.finditer(text):
            label = match['label'].strip()
            if len(label) > 80 or re.fullmatch(r"[A-Za-z_]\w*", label):
                continue   # a bare name is an ordinary assignment, read below
            key = label_key(label)
            if not key:
                continue
            try:
                add(key, _numeric(match['value']))
            except ReceiptError as error:
                errors.append(f"{key}: {error}")
            remaining[match.start():match.end()] = " " * (match.end() - match.start())
        scan = "".join(remaining)
    for match in _ASSIGNMENT.finditer(scan):
        try:
            add(match['name'], _numeric(match['value']))
        except ReceiptError as error:
            errors.append(f"{match['name']}: {error}")
        remaining[match.start():match.end()] = " " * (match.end() - match.start())
    # Multiline stdout can contain individually printed JSON objects.
    if not strict:
        for line in text.splitlines():
            candidate = line.removeprefix("ASTRA_MEASUREMENTS:").strip()
            try:
                item = _json_measurements(candidate)
            except ValueError as error:
                if candidate.startswith("{") and candidate.endswith("}"):
                    errors.append(str(error))
                continue
            if isinstance(item, dict):
                flatten(item)
    if strict:
        if errors:
            raise ReceiptError("; ".join(errors))
        if _TOKEN.search("".join(remaining)):
            raise ReceiptError("name every claimed number as metric=value or typed JSON")
    return values, errors


def _seal(receipt):
    receipt = copy.deepcopy(receipt)
    receipt.pop("receipt_sha256", None)
    receipt["receipt_sha256"] = _digest(_canonical(receipt))
    return receipt


def build_execution_receipt(*, source_path, source_bytes, source_after_sha256,
                            argv, cwd, returncode, stdout, stderr,
                            started_at, completed_at, run_id=None):
    measurements, errors = parse_measurements(stdout)
    return _seal({
        "schema": SCHEMA, "run_id": str(uuid.UUID(run_id)) if run_id else str(uuid.uuid4()),
        "source": {"path": source_path, "sha256": _digest(source_bytes),
                   "content_b64": base64.b64encode(source_bytes).decode("ascii")},
        "source_after_sha256": source_after_sha256,
        "argv": list(argv), "cwd": cwd, "returncode": returncode,
        "stdout": stdout, "stderr": stderr,
        "stdout_sha256": _digest(stdout.encode("utf-8")),
        "stderr_sha256": _digest(stderr.encode("utf-8")),
        "started_at": started_at, "completed_at": completed_at,
        "measurements": measurements, "measurement_errors": errors,
        "claim_binding": None,
    })


def validate_execution_receipt(receipt):
    """Validate internal integrity; a checksum is not an authenticated signature."""
    if not isinstance(receipt, dict) or receipt.get("schema") != SCHEMA:
        raise ReceiptError("missing structured execution receipt")
    try:
        if str(uuid.UUID(receipt["run_id"])) != receipt["run_id"]:
            raise ReceiptError("noncanonical run identity")
        source = receipt["source"]
        source_bytes = base64.b64decode(source["content_b64"], validate=True)
        if not isinstance(source["path"], str) or not source["path"]:
            raise ReceiptError("missing source identity")
        if _digest(source_bytes) != source["sha256"]:
            raise ReceiptError("source snapshot digest mismatch")
        if receipt["source_after_sha256"] != source["sha256"]:
            raise ReceiptError("source changed during execution")
        if type(receipt["returncode"]) is not int or receipt["returncode"] != 0:
            raise ReceiptError("execution did not succeed")
        if not isinstance(receipt["argv"], list) or not receipt["argv"] or any(
                not isinstance(arg, str) for arg in receipt["argv"]):
            raise ReceiptError("invalid execution arguments")
        if not isinstance(receipt["cwd"], str):
            raise ReceiptError("invalid execution directory")
        for stream in ("stdout", "stderr"):
            value = receipt[stream]
            if not isinstance(value, str) or _digest(value.encode("utf-8")) != receipt[stream + "_sha256"]:
                raise ReceiptError("process stream digest mismatch")
        for field in ("started_at", "completed_at"):
            if type(receipt[field]) not in (int, float) or not math.isfinite(receipt[field]):
                raise ReceiptError("invalid execution timestamp")
        if receipt["completed_at"] < receipt["started_at"]:
            raise ReceiptError("execution timestamps out of order")
        measurements, errors = parse_measurements(receipt["stdout"])
        if (_canonical(receipt["measurements"]) != _canonical(measurements)
                or receipt["measurement_errors"] != errors):
            # ASTRA_LABELLED_MEASUREMENTS: receipts sealed before labelled
            # lines were read still verify against the reading they were
            # sealed with (both derive from the same captured stdout).
            legacy = parse_measurements(receipt["stdout"], labelled=False)
            if (_canonical(receipt["measurements"]) != _canonical(legacy[0])
                    or receipt["measurement_errors"] != legacy[1]):
                raise ReceiptError("measurements do not match captured stdout")
        binding = receipt["claim_binding"]
        if binding is not None and (not isinstance(binding, dict)
                or set(binding) != {"claim_id", "claim_sha256"}
                or not isinstance(binding["claim_id"], str) or not binding["claim_id"]
                or not re.fullmatch(r"[0-9a-f]{64}", binding["claim_sha256"])):
            raise ReceiptError("invalid claim binding")
        expected = _seal(receipt)["receipt_sha256"]
        if receipt["receipt_sha256"] != expected:
            raise ReceiptError("execution receipt digest mismatch")
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        if isinstance(error, ReceiptError):
            raise
        raise ReceiptError("malformed structured execution receipt") from error
    return copy.deepcopy(receipt)


def bind_execution_receipt(receipt, claim_id, claim_text):
    checked = validate_execution_receipt(receipt)
    if not isinstance(claim_id, str) or not claim_id or not isinstance(claim_text, str):
        raise ReceiptError("invalid claim identity")
    checked["claim_binding"] = {"claim_id": claim_id,
                                "claim_sha256": _digest(claim_text.encode("utf-8"))}
    return _seal(checked)


def match_claim_measurements(receipt, claim_id, claim_text, result):
    checked = validate_execution_receipt(receipt)
    expected = {"claim_id": claim_id, "claim_sha256": _digest(claim_text.encode("utf-8"))}
    if checked["claim_binding"] != expected:
        raise ReceiptError("run is not bound to this exact claim; run EXPERIMENT name@claim_id")
    requested, _ = parse_measurements(result, strict=True)
    if not requested:
        raise ReceiptError("no named numerical measurements were claimed")
    for name, value in requested.items():
        actual = checked["measurements"].get(name)
        if isinstance(value, int) and isinstance(actual, int):
            close = value == actual
        else:
            try:
                close = actual is not None and math.isclose(value, actual, rel_tol=0.01, abs_tol=0.0)
            except OverflowError:
                close = False
        if not close:
            raise ReceiptError(f"{name}={value} is not corroborated by this run's same named metric")
    return requested
