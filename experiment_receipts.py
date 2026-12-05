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


# ASTRA_HER_COMMAND_LANDS (staged 24 Oct 2026; 0 = as before). RECORD also reads:
#   * metric names with a decimal part, as her runs print them (drift_from_1.59=0.026252);
#   * a leading JSON object followed by a note ({"box_dim": 1.56} (deviation < 0.05));
#   * numbers in the note that are quoted from the claim's own text (0.05, 1.59, 2048 in C29).
# Every claimed metric is still matched against the bound run's sealed, hash-checked stdout;
# any other unnamed number is still refused. A RECORD the old reading accepts reads exactly as before.
_RECORD_NAME = r"[A-Za-z_]\w*(?:\.\d+\w*|\.[A-Za-z_]\w*|\[\d+\])*"
_RECORD_KEY = re.compile(r"[A-Za-z_]\w*(?:\.\d+\w*)*")
_RECORD_ASSIGNMENT = re.compile(
    r"(?<![\w.])(?P<name>" + _RECORD_NAME + r")"
    r"\s*[:=]\s*(?P<value>" + _NUMBER + r")(?!\w|\.\d)", re.I)


def her_command_lands():
    import os  # noqa: PLC0415
    return os.environ.get("ASTRA_HER_COMMAND_LANDS", "1").strip().lower() not in ("0", "off", "false", "no")


def parse_record_measurements(text, claim_text=""):
    """Strict reading of a RECORD result field. Old reading first; the wider reading
    (see ASTRA_HER_COMMAND_LANDS above) only when the old one refuses and the switch is on."""
    try:
        return parse_measurements(text, strict=True)
    except ReceiptError:
        if not her_command_lands() or not isinstance(text, str):
            raise
    text = _normalise(text)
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
                if not isinstance(key, str) or not _RECORD_KEY.fullmatch(key):
                    raise ReceiptError("use identifier metric names in measurement JSON")
                flatten(item, f"{prefix}.{key}" if prefix else key)
        elif isinstance(value, list):
            for i, item in enumerate(value):
                flatten(item, f"{prefix}[{i}]")
        elif prefix:
            if isinstance(value, str) and _TOKEN.search(value):
                raise ReceiptError("numeric strings are not typed measurements")
            add(prefix, value)

    note = text
    stripped = text.strip()
    if stripped.startswith("{"):
        def pairs(items):
            result = {}
            for key, value in items:
                if key in result:
                    raise ReceiptError("duplicate JSON metric name")
                result[key] = value
            return result
        try:
            data, end = json.JSONDecoder(parse_float=_numeric, parse_constant=_numeric,
                                         object_pairs_hook=pairs).raw_decode(stripped)
        except ValueError as error:
            if isinstance(error, ReceiptError):
                raise
            data, end = None, 0
        if isinstance(data, dict):
            flatten(data)
            note = stripped[end:]
    remaining = list(note)
    for match in _RECORD_ASSIGNMENT.finditer(note):
        try:
            add(match['name'], _numeric(match['value']))
        except ReceiptError as error:
            errors.append(f"{match['name']}: {error}")
        remaining[match.start():match.end()] = " " * (match.end() - match.start())
    if errors:
        raise ReceiptError("; ".join(errors))
    quoted = set()
    for token in _TOKEN.findall(_normalise(str(claim_text or ""))):
        try:
            quoted.add(_numeric(token))
        except ReceiptError:
            continue
    for match in _TOKEN.finditer("".join(remaining)):
        try:
            number = _numeric(match.group())
        except ReceiptError:
            number = None
        if number is None or number not in quoted:
            raise ReceiptError("name every claimed number as metric=value or typed JSON")
    return values, errors


def _stdout_record_names(stdout):
    """Name=value pairs in a run's verified stdout whose names carry a decimal part
    (drift_from_1.59=...), which the sealed reading skips. Ambiguous names are dropped."""
    found, ambiguous = {}, set()
    for match in _RECORD_ASSIGNMENT.finditer(_normalise(stdout or "")):
        name = match['name']
        try:
            value = _numeric(match['value'])
        except ReceiptError:
            continue
        if name in found and found[name] != value:
            ambiguous.add(name)
        found.setdefault(name, value)
    return {k: v for k, v in found.items() if k not in ambiguous}


_STDOUT_LABEL = re.compile(r"(?<![\w.=])([A-Za-z]+(?:_[A-Za-z]+)*)_(\d+)(?![\w.=])")


def _stdout_label_ints(stdout):
    """ASTRA_RECORD_BINDS_RUN: a whole stdout token name_<digits> (her run printed n_160000) read as
    name=<that integer>. Integers only, exact match only; a name printed with two values is dropped."""
    found, ambiguous = {}, set()
    for match in _STDOUT_LABEL.finditer(_normalise(stdout or "")):
        name, value = match.group(1), int(match.group(2))
        if name in found and found[name] != value:
            ambiguous.add(name)
        found.setdefault(name, value)
    return {k: v for k, v in found.items() if k not in ambiguous}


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


# ASTRA_RECORD_BINDS_RUN (staged 24 Oct 2026; 0 = as before). Her RECORD's last field may be the kind word
# followed by what she ran ("experiment paper/experiments/exp_edge_n160000.py", "experiment <run id>"). The old
# reading needed the field to be exactly a kind word, so this one fell through to kind "reasoning" with no word
# to her. Now: kind experiment, and the script/run she names is the reference. A script path binds to the newest
# sealed run of that exact script (dream_exec._runs_of_script); every named number is still checked against that
# run's sealed stdout. A RECORD that names no kind still lands as reasoning, and the reply now says so.
_RECORD_REF_LIKE = re.compile(
    r"[\w./\\:-]+\.(?:py|json)|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_RECORD_KIND_LEAD = re.compile(r"\s*(experiment|reasoning|literature)\b[\s:=,-]*(.*)", re.I | re.S)


def record_binds_run():
    import os  # noqa: PLC0415
    return os.environ.get("ASTRA_RECORD_BINDS_RUN", "1").strip().lower() not in ("0", "off", "false", "no")


def record_kind_note(payload):
    """Why this RECORD is stored as reasoning when she did not choose that word ('' when she did)."""
    try:
        return _split_record(payload)[4]
    except ReceiptError:
        return ""


def split_record_payload(payload):
    """Keep note/code pipes intact; kind and optional run ref are suffix fields."""
    return _split_record(payload)[:4]


# ASTRA_RECORD_FINDS_RUN_BY_NAME (staged 25 Oct 2026; 0 = as before). 07:06:53: she wrote
# "RECORD: C29 | ... | experiment edge_n320000" -- edge_n320000 is the name she gave the EXPERIMENT, and
# her sealed run 77401ae1 carries exactly that name -- but a bare name was not a run id, file or .py, so
# it was stored as reasoning without a look. Now a bare run name is looked up among her sealed runs of
# that name (dream_exec._runs_named); it is stored as experiment only when one of them shows every number
# she wrote under the names it printed. Otherwise it is stored as reasoning exactly as before, and the
# note says which run was found and what it printed.
_RECORD_RUN_NAME = re.compile(r"[A-Za-z0-9][\w.-]{0,79}(?:@[A-Za-z]?\d+)?")


def record_finds_run_by_name():
    import os  # noqa: PLC0415
    return os.environ.get("ASTRA_RECORD_FINDS_RUN_BY_NAME", "1").strip().lower() not in ("0", "off", "false", "no")


def record_named_run(payload):
    """(result without the kind field, run name) when the kind field is 'experiment <bare run name>', else None."""
    if not (record_binds_run() and record_finds_run_by_name()):
        return None
    try:
        fields = _record_fields(payload)
    except Exception:  # noqa: BLE001
        return None
    kinds = {"experiment", "reasoning", "literature"}
    if len(fields) < 3 or fields[-1].strip().lower() in kinds:
        return None
    if len(fields) >= 4 and fields[-2].strip().lower() in kinds:
        return None
    lead = _RECORD_KIND_LEAD.fullmatch(fields[-1])
    if not lead:   # ASTRA_RECORD_BARE_RUN_NAME (Wren, 1 Dec 2026; ASTRA_RECORD_LATE_BIND package)
        try:
            import record_bind as _rb  # noqa: PLC0415
            return _rb.bare_run_name(fields)
        except Exception:  # noqa: BLE001
            return None
    if lead.group(1).lower() != "experiment":
        return None
    cited = lead.group(2).strip().strip("`'\"").strip()
    if not cited or _RECORD_REF_LIKE.fullmatch(cited) or not _RECORD_RUN_NAME.fullmatch(cited):
        return None
    return "|".join(fields[1:-1]).strip(), cited.split("@", 1)[0]


def _record_fields(payload):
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
    return fields


def _split_record(payload):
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
        lead = _RECORD_KIND_LEAD.fullmatch(fields[-1]) if len(fields) >= 3 and record_binds_run() else None
        if lead and lead.group(1).lower() == "experiment":
            cited = lead.group(2).strip().strip("`'\"").strip()
            if _RECORD_REF_LIKE.fullmatch(cited):
                return fields[0].strip(), "|".join(fields[1:-1]).strip(), "experiment", cited, ""
            note = (f"'experiment {cited[:60]}' names no run id, run file or .py script I can check, so this is "
                    f"stored as reasoning and was not checked against a run")
            return fields[0].strip(), "|".join(fields[1:]).strip(), "reasoning", "", note
        if lead and lead.group(2).strip():   # "reasoning ..." / "literature ...": her kind, her whole text
            return fields[0].strip(), "|".join(fields[1:]).strip(), lead.group(1).lower(), "", ""
        note = ("" if not record_binds_run() else
                "no kind was named (last field experiment, reasoning or literature), so this is stored as "
                "reasoning and was not checked against a run")
        return fields[0].strip(), "|".join(fields[1:]).strip(), "reasoning", "", note
    return fields[0].strip(), "|".join(fields[1:end]).strip(), kind, ref, ""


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
    if her_command_lands():
        requested, _ = parse_record_measurements(result, claim_text)
        printed = _stdout_record_names(checked["stdout"])
    else:
        requested, _ = parse_measurements(result, strict=True)
        printed = {}
    if not requested:
        raise ReceiptError("no named numerical measurements were claimed")
    for name, value in requested.items():
        actual = checked["measurements"].get(name)
        if actual is None:
            actual = printed.get(name)
        if actual is None and isinstance(value, int) and record_binds_run():   # ASTRA_RECORD_BINDS_RUN
            actual = _stdout_label_ints(checked["stdout"]).get(name)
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
