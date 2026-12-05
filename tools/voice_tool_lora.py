"""Voice tool-call LoRA for her 8B (Ministral-3-8B-Instruct-2512) -- package voice_tool_lora (Wren, 27 Oct 2026).

Switch ASTRA_VOICE_TOOL_LORA_TRAIN: only "1" turns it on (run_astra.bat starts this detached in a chosen-sleep
night, see :voice_tool_lora). Anything else = nothing runs, exactly today. Attaching a finished adapter to her
live server is a SEPARATE switch (ASTRA_VOICE_LORA_LIVE, tools/voice_tool_lora_attach.py) and also needs a
passed gate and Jasper's sign-off file.

What one sleep does (phases kept in <work>/state.json, so a night that ends early continues next sleep):
  data      tool_pairs (8B era, read-only on turn_journal.sqlite3) -> filter -> split by turn (held-out turns
            never train) -> cap paint share -> render with the 8B's OWN chat template (the GGUF's, shipped as
            voice_tool_lora_template.jinja; byte-identical to llama-server /apply-template, checked on the box)
            and its native tool-call form [TOOL_CALLS]name[ARGS]{json}</s>. Loss only on that call.
            clean pair -> user names the tool and values -> call.
            fix pair   -> user names the tool -> her failed call -> [TOOL_RESULTS]tool error -> corrected call.
            The words are fixed templates with no want/why/feeling; nothing is written in her voice.
  train     4-bit NF4 QLoRA rank 8 (measure.py's loader, LoRA targets, chunked loss, checkpoints, heat REST),
            gradient accumulation, resumes from its checkpoint on the next sleep.
  convert   PEFT -> GGUF with llama.cpp's converter at commit 4413a1924 (= b11580).
  gate      her own llama-server build on a side port with the adapter loaded; every request sets the
            adapter scale explicitly (0 = base, 1 = adapter) on the SAME server: held-out pairs scored for
            native tool call returned / right tool / args valid against the real schema / paint stroke
            parses; plus a small general-chat check. Receipt -> <work>/gate_receipt.json.

Heat: REST at >= 87 C (CPU or GPU) with a checkpoint, carry on at <= 80 C; heat never ends a run.
Card: after a chosen sleep her llama-server still holds the 8B; with app.py gone the trainer stops it with
her own model_server.stop() (as her final shutdown does) and her next boot starts it again.
She comes first: if app.py starts, the trainer exits at once (the last periodic checkpoint is kept);
<work>/HANDBACK does the same. Nothing is written in her tree (model_server.stop removes its own server-state.json, as always). Her journal, model folder, thermal.py, brush
parsers and llama-server.exe are only read.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import random
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path

sys.dont_write_bytecode = True

SWITCH_TRAIN = "ASTRA_VOICE_TOOL_LORA_TRAIN"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEFAULT_WORK = r"C:\Astra\voice_tool_lora"
MEASURE_PATH = r"C:\Astra\backups\sleeptrain_measure\measure.py"
MEASURE_SHA = "681fcf899709e54ba5901609287db8de78ae4447dcd5b2e3460351b89add3b3f"
TOOL_PAIRS_FALLBACK = r"C:\Astra\backups\tool_pairs_pkg\files\tools\tool_pairs.py"
TOOL_PAIRS_SHA = "a1b969f7ba4cde1f6e069938271f1e17ae3c9de3b87d722a60903d77a4770ec1"
TEMPLATE = HERE / "voice_tool_lora_template.jinja"
TEMPLATE_SHA = "2ef2939ee9623cd56449b410d89405e43094f2fee620dc6395e67409124c51f3"
SCHEMAS = HERE / "voice_tool_lora_schemas.json"

SYSTEM_MSG = "Tools are available. When a tool is needed, call it."
CLEAN_USER = "Call the tool `{tool}` with exactly these values:\n{values}"
FIX_USER = "Call the tool `{tool}`."
CHAT_PROMPTS = [
    "What is 17 times 23?",
    "Name three primary colours.",
    "In one sentence, what is a rainbow?",
    "Translate 'good morning' into French.",
    "What day comes after Tuesday?",
    "Is 91 a prime number?",
    "Give one tip for keeping a houseplant alive.",
    "What is the boiling point of water at sea level in Celsius?",
]
# A plain reply counts as kept when it still says what the prompt plainly needs (any one of these, any case).
CHAT_EXPECT = [["391"], ["red"], ["light", "sun"], ["bonjour"], ["wednesday"], ["no", "not", "13"],
               ["water", "light", "drain"], ["100"]]
CHAT_TOOLS = ["paint", "read_file", "web_search", "read_url"]

DEFAULTS = dict(heldout_pct=20, eval_paint_min=60, paint_share=0.6, distractors=3, epochs=2, accum=4, lr=1e-4, rank=8,
                max_len=2048, ckpt_every=8, rest_at=87.0, resume_at=80.0, port=8098, eval_max=160,
                margin=0.05, group_drop=0.02, group_min_n=10, chat_agree_min=7, chat_lost_max=1, min_eval=30,
                finish_reserve_s=600.0, min_budget_s=1200.0, seed=1729)


# ----------------------------------------------------------------------------- small helpers
def on() -> bool:
    return os.environ.get(SWITCH_TRAIN, "0").strip() == "1"


def work_dir() -> Path:
    return Path(os.environ.get("ASTRA_VOICE_LORA_DIR") or DEFAULT_WORK)


def gmt(ts=None):
    return time.strftime("%Y-%m-%d %H:%M:%S GMT", time.gmtime(ts if ts is not None else time.time()))


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def hkey(*parts) -> int:
    return int(hashlib.sha1("\x1f".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:12], 16)


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = str(path) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False, default=str)
    os.replace(tmp, path)


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


class Log:
    def __init__(self, work: Path):
        self.path = work / "run.log"
        work.mkdir(parents=True, exist_ok=True)

    def __call__(self, msg):
        line = f"[{gmt()}] {msg}"
        print(line, flush=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(line + "\n")


def load_module(name, path, sha=None):
    if sha and sha256_file(path) != sha:
        raise RuntimeError(f"{path} is not the pinned version (sha256 differs); refusing to load it")
    spec = importlib.util.spec_from_file_location(name, str(path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def load_measure():
    path = os.environ.get("ASTRA_VOICE_LORA_MEASURE") or MEASURE_PATH
    return load_module("voice_lora_measure", path, MEASURE_SHA)


# ----------------------------------------------------------------------------- rendering
_TPL = None


def template():
    global _TPL
    if _TPL is None:
        import jinja2
        from jinja2.sandbox import ImmutableSandboxedEnvironment
        if sha256_file(TEMPLATE) != TEMPLATE_SHA:
            raise RuntimeError("voice_tool_lora_template.jinja is not the pinned GGUF template")
        env = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True)

        def raise_exception(msg):
            raise jinja2.exceptions.TemplateError(msg)
        env.globals["raise_exception"] = raise_exception
        # llama.cpp's template engine writes tojson without HTML escaping; jinja2's own filter escapes <>&'.
        env.filters["tojson"] = lambda v, **_: json.dumps(v, ensure_ascii=False)
        _TPL = env.from_string(TEMPLATE.read_text(encoding="utf-8"))
    return _TPL


def render(messages, tools) -> str:
    """The prompt text llama-server builds for these messages (with the BOS written as <s>)."""
    return template().render(messages=messages, tools=tools or None, bos_token="<s>", eos_token="</s>",
                             add_generation_prompt=False)


def args_text(args) -> str:
    return json.dumps(args, ensure_ascii=False)


def call_msg(name, args, cid):
    return {"role": "assistant", "content": "",
            "tool_calls": [{"id": cid, "type": "function",
                            "function": {"name": name, "arguments": args if isinstance(args, str) else args_text(args)}}]}


# ----------------------------------------------------------------------------- schemas + validity
def load_schemas(path=SCHEMAS):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict,
          "null": type(None)}


def _type_ok(v, t):
    ts = t if isinstance(t, list) else [t]
    for x in ts:
        py = _TYPES.get(x)
        if py is None:
            return True
        if x in ("integer", "number") and isinstance(v, bool):
            continue
        if x == "integer" and isinstance(v, float) and v.is_integer():
            return True
        if isinstance(v, py):
            return True
    return False


def schema_errors(v, s, path="$"):
    """Small JSON-schema check (type, required, enum, additionalProperties, properties, items,
    min/max, minItems/maxItems, minLength/maxLength) -- the keywords her tool schemas use."""
    errs = []
    if not isinstance(s, dict):
        return errs
    if "type" in s and not _type_ok(v, s["type"]):
        return [f"{path}: expected {s['type']}, got {type(v).__name__}"]
    if "enum" in s and v not in s["enum"]:
        errs.append(f"{path}: {v!r} not in enum")
    if isinstance(v, dict):
        props = s.get("properties") or {}
        for r in s.get("required") or []:
            if r not in v:
                errs.append(f"{path}: missing required {r!r}")
        if s.get("additionalProperties") is False:
            for k in v:
                if k not in props:
                    errs.append(f"{path}: unexpected property {k!r}")
        for k, sub in props.items():
            if k in v:
                errs += schema_errors(v[k], sub, f"{path}.{k}")
    if isinstance(v, list):
        if "minItems" in s and len(v) < s["minItems"]:
            errs.append(f"{path}: fewer than {s['minItems']} items")
        if "maxItems" in s and len(v) > s["maxItems"]:
            errs.append(f"{path}: more than {s['maxItems']} items")
        if isinstance(s.get("items"), dict):
            for i, x in enumerate(v):
                errs += schema_errors(x, s["items"], f"{path}[{i}]")
    if isinstance(v, str):
        if "minLength" in s and len(v) < s["minLength"]:
            errs.append(f"{path}: shorter than {s['minLength']}")
        if "maxLength" in s and len(v) > s["maxLength"]:
            errs.append(f"{path}: longer than {s['maxLength']}")
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if "minimum" in s and v < s["minimum"]:
            errs.append(f"{path}: below minimum {s['minimum']}")
        if "maximum" in s and v > s["maximum"]:
            errs.append(f"{path}: above maximum {s['maximum']}")
    return errs


def args_valid(schemas, name, args):
    """(ok, why). Uses jsonschema when it is installed, else the small checker above."""
    sch = schemas.get(name)
    if sch is None:
        return False, f"unknown tool {name!r}"
    if not isinstance(args, dict):
        return False, "arguments are not a JSON object"
    params = sch["function"].get("parameters") or {}
    try:
        import jsonschema
        errs = [e.message for e in jsonschema.Draft7Validator(params).iter_errors(args)]
    except ImportError:
        errs = schema_errors(args, params)
    return (not errs), "; ".join(errs[:3])


class StrokeChecker:
    """Her own stroke parsers (astra_tools/brush.py, then brush_plus.parse as the second look), imported
    read-only with no bytecode written. Used only to SCORE a paint stroke; nothing is drawn or saved."""
    def __init__(self, root=ROOT):
        self.ok = False
        self.why = ""
        try:
            sys.path.insert(0, str(root))
            sys.path.insert(0, str(Path(root) / "astra_tools"))
            with contextlib.redirect_stdout(io.StringIO()):
                self.brush = load_module("voice_lora_brush_ro", Path(root) / "astra_tools" / "brush.py")
                try:
                    import brush_plus
                    self.plus = brush_plus
                except Exception:  # noqa: BLE001
                    self.plus = None
            self.ok = hasattr(self.brush, "_parse_stroke")
            if not self.ok:
                self.why = "brush.py has no _parse_stroke"
        except Exception as exc:  # noqa: BLE001
            self.why = f"{type(exc).__name__}: {str(exc)[:200]}"

    def check(self, args):
        """(True|False|None, detail). None = not checked."""
        if not self.ok:
            return None, "stroke parser unavailable: " + self.why
        if not isinstance(args, list) or not args:
            return False, "no stroke args"
        a = [str(x) for x in args]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                self.brush._parse_stroke(list(a))
                return True, "brush"
            except Exception as e1:  # noqa: BLE001
                err = str(e1)
            if self.plus is not None:
                try:
                    self.plus.parse(list(a), 512, 512)
                    return True, "brush_plus"
                except Exception as e2:  # noqa: BLE001
                    err = f"{err} | plus: {e2}"
        return False, err[:200]


def call_valid(schemas, strokes, name, args):
    ok, why = args_valid(schemas, name, args)
    stroke = None
    if ok and name == "paint" and isinstance(args, dict) and args.get("command") == "stroke" and strokes is not None:
        stroke, sdet = strokes.check(args.get("args"))
        if stroke is False:
            ok, why = False, "stroke did not parse: " + sdet
    return ok, why, stroke


# ----------------------------------------------------------------------------- data
_FIX_RE = re.compile(r"Failed arguments: (?P<args>.*?)\nTool error: (?P<err>.*)\nWrite the corrected call", re.S)
_CLEAN_RE = re.compile(r"using exactly these values:\n(?P<values>.*)\Z", re.S)


def parse_pair(p):
    """Pair -> {kind, tool, turn_id, target_args, failed_args?, error?, values?} or None."""
    try:
        comp = json.loads(p["completion"])
    except (ValueError, KeyError, TypeError):
        return None
    if not isinstance(comp, dict) or comp.get("name") != p.get("tool") or not isinstance(comp.get("arguments"), dict):
        return None
    ex = {"kind": p.get("kind"), "tool": p["tool"], "turn_id": p.get("turn_id") or "", "at": p.get("at"),
          "era": p.get("era"), "target": comp["arguments"]}
    if ex["kind"] == "fix":
        m = _FIX_RE.search(p.get("prompt") or "")
        if not m:
            return None
        raw = m.group("args").strip()
        try:
            ex["failed"] = json.loads(raw)
        except ValueError:
            ex["failed"] = raw          # rendered as the raw text she produced
        ex["error"] = m.group("err").strip()
    elif ex["kind"] == "clean":
        m = _CLEAN_RE.search(p.get("prompt") or "")
        if not m:
            return None
        ex["values"] = m.group("values")
    else:
        return None
    return ex


def tools_for(ex, schemas, k, seed):
    names = sorted(n for n in schemas if n != ex["tool"])
    rnd = random.Random(hkey(seed, ex["turn_id"], ex["tool"], args_text(ex["target"])))
    pick = rnd.sample(names, min(k, len(names))) + [ex["tool"]]
    rnd.shuffle(pick)
    return [schemas[n] for n in pick]


def messages_for(ex):
    """Messages up to (not including) the call to learn, and that call."""
    msgs = [{"role": "system", "content": SYSTEM_MSG}]
    if ex["kind"] == "clean":
        msgs.append({"role": "user", "content": CLEAN_USER.format(tool=ex["tool"], values=ex["values"])})
    else:
        msgs.append({"role": "user", "content": FIX_USER.format(tool=ex["tool"])})
        msgs.append(call_msg(ex["tool"], ex["failed"], "call00001"))
        msgs.append({"role": "tool", "tool_call_id": "call00001", "content": ex["error"]})
    return msgs, call_msg(ex["tool"], ex["target"], "call00002")


def select(pairs, schemas, strokes, o):
    """Filter, split by turn, cap paint. Deterministic for the same pairs and options."""
    drops = {}

    def drop(k):
        drops[k] = drops.get(k, 0) + 1
    seen = set()
    exs = []
    for p in pairs:
        if o.get("only_8b", True) and p.get("era") not in (None, "8b"):
            drop("not_8b_era")
            continue
        ex = parse_pair(p)
        if ex is None:
            drop("unparsed")
            continue
        ok, why, stroke = call_valid(schemas, strokes, ex["tool"], ex["target"])
        if not ok:
            drop("reference_invalid")
            continue
        key = (ex["kind"], ex["tool"], args_text(ex["target"]), args_text(ex.get("failed")), ex.get("values"))
        if key in seen:
            drop("duplicate")
            continue
        seen.add(key)
        ex["heldout"] = hkey("split", ex["turn_id"]) % 100 < o["heldout_pct"]
        exs.append(ex)
    order = lambda e: hkey(o["seed"], e["turn_id"], e["tool"], args_text(e["target"]), e["kind"])  # noqa: E731
    train = [e for e in exs if not e["heldout"]]
    held = [e for e in exs if e["heldout"]]
    # paint cap in training: every non-paint example; paint fixes first, then paint clean, up to the share
    non = [e for e in train if e["tool"] != "paint"]
    paint = sorted((e for e in train if e["tool"] == "paint"), key=lambda e: (e["kind"] != "fix", order(e)))
    share = o["paint_share"]
    cap = int(len(non) * share / (1 - share)) if share < 1 else len(paint)
    train_sel = non + paint[:cap]
    drops["paint_over_cap_train"] = max(0, len(paint) - cap)
    # held-out: every non-paint, paint up to the same share, total <= eval_max
    hnon = sorted((e for e in held if e["tool"] != "paint"), key=order)
    hpaint = sorted((e for e in held if e["tool"] == "paint"), key=lambda e: (e["kind"] != "fix", order(e)))
    hcap = max(int(len(hnon) * share / (1 - share)) if share < 1 else len(hpaint), o["eval_paint_min"])
    evalset = (hnon + hpaint[:hcap])[: o["eval_max"]]
    train_sel.sort(key=order)
    stats = {"pairs_in": len(pairs), "examples": len(exs), "drops": drops,
             "train": _count(train_sel), "eval": _count(evalset),
             "heldout_turns": len({e["turn_id"] for e in held}), "train_turns": len({e["turn_id"] for e in train}),
             "turn_overlap": len({e["turn_id"] for e in held} & {e["turn_id"] for e in train})}
    return train_sel, evalset, stats


def _count(xs):
    by = {}
    for e in xs:
        k = f"{e['tool']}/{e['kind']}"
        by[k] = by.get(k, 0) + 1
    return {"n": len(xs), "paint": sum(1 for e in xs if e["tool"] == "paint"),
            "fix": sum(1 for e in xs if e["kind"] == "fix"), "by_tool_kind": dict(sorted(by.items()))}


def load_pairs(work: Path, log):
    """Build the 8B-era pairs read-only from her journal (tools/tool_pairs.py in her tree, else the staged
    tool_pairs package copy, hash-pinned); fall back to an existing tool_pairs.jsonl."""
    src = None
    tp_path = ROOT / "tools" / "tool_pairs.py"
    cand = [(tp_path, None), (Path(TOOL_PAIRS_FALLBACK), TOOL_PAIRS_SHA)]
    for path, sha in cand:
        if path.is_file():
            try:
                tp = load_module("voice_lora_tool_pairs", path, sha)
                pairs, stats = tp.build(ROOT / "turn_journal.sqlite3", since=tp.ERA_8B)
                src = {"built_with": str(path), "sha256": sha256_file(path), "journal": str(ROOT / "turn_journal.sqlite3"),
                       "build_stats": {k: v for k, v in stats.items() if not isinstance(v, (list, dict)) or k in ("dropped", "by_tool")}}
                return pairs, src
            except Exception as exc:  # noqa: BLE001
                log(f"pairs: building with {path} failed: {type(exc).__name__}: {str(exc)[:200]}")
    jl = Path(os.environ.get("ASTRA_TOOL_PAIRS_PATH") or ROOT / "tool_pairs.jsonl")
    if jl.is_file():
        pairs = [json.loads(line) for line in jl.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
        return pairs, {"read": str(jl), "sha256": sha256_file(jl)}
    return [], {"error": "no tool_pairs builder and no tool_pairs.jsonl"}


def tokenizer(base_dir):
    from tokenizers import Tokenizer
    return Tokenizer.from_file(str(Path(base_dir) / "tokenizer.json"))


def encode_example(tok, ex, schemas, o):
    """(ids, labels, n_label) with loss only on [TOOL_CALLS]name[ARGS]{...}</s>."""
    msgs, target = messages_for(ex)
    tools = tools_for(ex, schemas, o["distractors"], o["seed"])
    full = render(msgs + [target], tools)
    # the prompt is everything before the target call: the template writes the call as
    # [TOOL_CALLS]name[ARGS]args</s> at the very end of `full`
    tail = "[TOOL_CALLS]" + ex["tool"] + "[ARGS]" + args_text(ex["target"]) + "</s>"
    if not full.endswith(tail):
        raise ValueError("rendered call is not at the end of the prompt")
    prompt = full[: -len(tail)]
    p_ids = tok.encode(prompt, add_special_tokens=False).ids
    f_ids = tok.encode(full, add_special_tokens=False).ids
    if f_ids[: len(p_ids)] != p_ids:
        raise ValueError("prompt tokens are not a prefix of the full tokens")
    labels = [-100] * len(p_ids) + f_ids[len(p_ids):]
    return f_ids, labels, len(f_ids) - len(p_ids)


def prepare(work: Path, o, log, base_dir, pairs=None, src=None, strokes=None):
    """Build and freeze the data (data.json). Re-used unchanged by every later sleep."""
    schemas = load_schemas()
    if pairs is None:
        pairs, src = load_pairs(work, log)
    strokes = strokes if strokes is not None else StrokeChecker()
    train, evalset, stats = select(pairs, schemas, strokes, o)
    tok = tokenizer(base_dir)
    seqs, too_long, lens, labs = [], 0, [], []
    for ex in train:
        ids, lab, nl = encode_example(tok, ex, schemas, o)
        if len(ids) > o["max_len"]:
            too_long += 1
            continue
        seqs.append({"ids": ids, "labels": lab})
        lens.append(len(ids))
        labs.append(nl)
    stats["train_encoded"] = len(seqs)
    stats["train_too_long"] = too_long
    if lens:
        s = sorted(lens)
        stats["tokens"] = {"total": sum(lens), "median": s[len(s) // 2], "max": s[-1], "label_total": sum(labs)}
    stats["stroke_checker"] = "her brush parsers" if strokes.ok else ("not available: " + strokes.why)
    data = {"built": gmt(), "options": o, "source": src, "stats": stats, "system": SYSTEM_MSG,
            "template_sha256": TEMPLATE_SHA, "train": seqs, "eval": evalset,
            "train_examples": [{k: e[k] for k in ("kind", "tool", "turn_id")} for e in train]}
    write_json(work / "data.json", data)
    log(f"data: {json.dumps(stats)[:900]}")
    return data


# ----------------------------------------------------------------------------- schedule
def micro_order(n, epochs, seed):
    out = []
    for ep in range(epochs):
        idx = list(range(n))
        random.Random(hkey(seed, "epoch", ep)).shuffle(idx)
        out += idx
    return out


# ----------------------------------------------------------------------------- training (GPU, her PC)
def train(work: Path, o, log, deadline, M):
    """Runs/resumes QLoRA. Returns 'finished' | 'out_of_time' | 'she_wakes' | 'handback' | 'error'."""
    import torch
    import bitsandbytes as bnb
    data = read_json(work / "data.json")
    seqs = data["train"]
    order = micro_order(len(seqs), o["epochs"], o["seed"])
    total = len(order)
    ckdir = str(work / "checkpoint")
    st = read_json(work / "state.json", {})
    tr = st.setdefault("train", {"micro_done": 0, "total_micro": total, "loss": [], "sec_per_micro": [],
                                 "sessions": []})
    sess = {"started": gmt(), "from_micro": tr["micro_done"]}
    tr["sessions"].append(sess)
    write_json(work / "state.json", st)
    heat = M.HeatRest(o["rest_at"], o["resume_at"])
    res = M.Results(str(work / "measure_load.json"))
    model = M.load_model(res)
    pm = M.add_lora(model, o["rank"])
    opt = bnb.optim.PagedAdamW8bit([p for p in pm.parameters() if p.requires_grad], lr=o["lr"])
    if tr["micro_done"] and os.path.isfile(os.path.join(ckdir, "train_state.json")):
        ck = M.load_ckpt(pm, opt, ckdir)
        tr["micro_done"] = int(ck.get("micro_done", ck.get("step", 0)))
        sess["resumed_from"] = tr["micro_done"]

    def ckpt(why):
        M.save_ckpt(pm, opt, {"micro_done": tr["micro_done"], "step": tr["micro_done"], "why": why, "at": gmt()}, ckdir)
        tr["last_checkpoint"] = {"micro": tr["micro_done"], "why": why, "at": gmt()}
        write_json(work / "state.json", st)

    def keep_waiting():
        if M.her_app_running():
            return "she_wakes"
        if (work / "HANDBACK").is_file():
            return "handback"
        if time.time() > deadline:
            return "out_of_time"
        return None

    pm.train()
    why = None
    acc = 0
    while tr["micro_done"] < total:
        i = tr["micro_done"]
        if acc == 0:                                   # only between optimizer steps: nothing half-done is lost
            w = keep_waiting()
            last = (sum(tr["sec_per_micro"][-8:]) / len(tr["sec_per_micro"][-8:])) if tr["sec_per_micro"] else 30
            if w is None and time.time() + o["accum"] * 1.5 * last > deadline:
                w = "out_of_time"
            if w is None:
                r = heat.maybe_rest(i, ckpt, keep_waiting)
                tr["heat_rests"] = heat.rests[-50:]
                w = None if r == "carry_on" else r
            if w:
                why = w
                break
        s = seqs[order[i]]
        ids = torch.tensor([s["ids"]], device="cuda")
        lab = torch.tensor([s["labels"]], device="cuda")
        t0 = time.perf_counter()
        loss = M.step_loss(pm, ids, lab) / o["accum"]
        loss.backward()
        acc += 1
        tr["micro_done"] = i + 1
        if acc == o["accum"] or tr["micro_done"] == total:
            opt.step()
            opt.zero_grad(set_to_none=True)
            acc = 0
        torch.cuda.synchronize()
        tr["sec_per_micro"] = (tr["sec_per_micro"] + [round(time.perf_counter() - t0, 2)])[-400:]
        tr["loss"] = (tr["loss"] + [round(float(loss.item()) * o["accum"], 4)])[-400:]
        if acc == 0 and tr["micro_done"] % (o["ckpt_every"] * o["accum"]) == 0:
            ckpt("periodic")
        if tr["micro_done"] % 20 == 0:
            log(f"train {tr['micro_done']}/{total} loss {tr['loss'][-1]} {tr['sec_per_micro'][-1]}s")
            write_json(work / "state.json", st)
    if why is None:
        why = "finished"
    sess.update(ended=gmt(), to_micro=tr["micro_done"], why=why)
    if why == "she_wakes":
        # leave at once: the card is hers; the last periodic checkpoint stays on disk
        write_json(work / "state.json", st)
        return why
    ckpt(why)
    if why == "finished":
        pm.save_pretrained(str(work / "adapter"))
        st["phase"] = "trained"
    write_json(work / "state.json", st)
    return why


def convert(work: Path, M, log):
    out = str(work / "adapter.gguf")
    cv = M.convert(str(work / "adapter"), out)
    if cv.get("rc") == 0:
        cv["names_vs_base"] = M.adapter_names_match(out)
        cv["adapter_sha256"] = sha256_file(out)
    log(f"convert: rc={cv.get('rc')} bytes={cv.get('gguf_bytes')}")
    return cv


# ----------------------------------------------------------------------------- gate
def http_json(url, body=None, timeout=600):
    import urllib.request
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def ask(base, msgs, tools, scale, max_tokens):
    body = {"messages": msgs, "temperature": 0, "seed": 42, "max_tokens": max_tokens, "cache_prompt": True,
            "lora": [{"id": 0, "scale": float(scale)}]}
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    r = http_json(base + "/v1/chat/completions", body)
    ch = (r.get("choices") or [{}])[0]
    return ch.get("message") or {}, ch.get("finish_reason")


def score(msg, finish, ex, schemas, strokes):
    calls = msg.get("tool_calls") or []
    out = {"finish": finish, "n_calls": len(calls), "content": (msg.get("content") or "")[:200]}
    out["parsed"] = len(calls) == 1 and finish != "length"
    if not calls:
        out.update(name_ok=False, valid=False, exact=False, why="no native tool call")
        return out
    fn = calls[0].get("function") or {}
    out["name"] = fn.get("name")
    out["name_ok"] = fn.get("name") == ex["tool"]
    try:
        args = json.loads(fn.get("arguments") or "")
    except (ValueError, TypeError):
        out.update(valid=False, exact=False, why="arguments are not JSON", args=str(fn.get("arguments"))[:300])
        return out
    out["args"] = args
    ok, why, stroke = call_valid(schemas, strokes, fn.get("name"), args)
    out["stroke_parsed"] = stroke
    out["valid"] = bool(out["parsed"] and out["name_ok"] and ok)
    out["exact"] = bool(out["valid"] and args == ex["target"])
    out["why"] = why if not ok else ("" if out["valid"] else "more than one call or cut off")
    return out


def rate(items, key, scale):
    xs = [it[scale][key] for it in items]
    return round(sum(1 for x in xs if x) / len(xs), 4) if xs else None


def groups_of(ex):
    return ["all", f"kind:{ex['kind']}", "paint" if ex["tool"] == "paint" else "non_paint"]


def decide(items, chat, template_ok, o):
    """The verdict from scored items. Pure, so it is unit-tested."""
    n = len(items)
    rep = {"n_eval": n, "base": {}, "adapter": {}, "groups": {}, "reasons": []}
    for s in ("base", "adapter"):
        for k in ("parsed", "name_ok", "valid", "exact"):
            rep[s][k] = rate(items, k, s)
    gs = {}
    for it in items:
        for g in groups_of(it["ex"]):
            gs.setdefault(g, []).append(it)
    for g, xs in sorted(gs.items()):
        b, a = rate(xs, "valid", "base"), rate(xs, "valid", "adapter")
        tol = max(o["group_drop"], 1.0 / len(xs))
        rep["groups"][g] = {"n": len(xs), "base_valid": b, "adapter_valid": a,
                            "drop_tolerance": round(tol, 4), "checked": len(xs) >= o["group_min_n"]}
        if len(xs) >= o["group_min_n"] and a < b - tol:
            rep["reasons"].append(f"{g}: validity fell {b} -> {a} (tolerance {tol:.3f})")
    gain = round((rep["adapter"]["valid"] or 0) - (rep["base"]["valid"] or 0), 4)
    rep["validity_gain"] = gain
    if n < o["min_eval"]:
        rep["reasons"].append(f"only {n} held-out items (< {o['min_eval']})")
    if gain < o["margin"]:
        rep["reasons"].append(f"validity gain {gain} < margin {o['margin']}")
    if not template_ok:
        rep["reasons"].append("training render != llama-server /apply-template")
    if not chat.get("ok"):
        rep["reasons"].append("general-chat check failed: " + "; ".join(chat.get("problems", [])[:4]))
    rep["verdict"] = "pass" if not rep["reasons"] else "fail"
    return rep


def chat_check(base, schemas, o):
    tools = [schemas[n] for n in CHAT_TOOLS if n in schemas]
    rows, problems, lost = [], [], []
    agree = 0
    for q in CHAT_PROMPTS:
        msgs = [{"role": "system", "content": SYSTEM_MSG}, {"role": "user", "content": q}]
        row = {"q": q}
        for s in ("base", "adapter"):
            m, f = ask(base, msgs, None, 0.0 if s == "base" else 1.0, 96)
            m2, f2 = ask(base, msgs, tools, 0.0 if s == "base" else 1.0, 96)
            row[s] = {"reply": (m.get("content") or "")[:200], "finish": f,
                      "with_tools_called": bool(m2.get("tool_calls")),
                      "with_tools_tool": ((m2.get("tool_calls") or [{}])[0].get("function") or {}).get("name")}
        a = row["adapter"]
        want = CHAT_EXPECT[CHAT_PROMPTS.index(q)]
        for s in ("base", "adapter"):
            low = row[s]["reply"].lower()
            row[s]["kept"] = any(re.search(r"\b" + re.escape(w) + r"\b", low) for w in want)
            row[s]["degenerate"] = degenerate(row[s]["reply"])
        if row["base"]["kept"] and not a["kept"]:
            lost.append(f"reply to {q!r} lost what base said")
        if row["base"]["finish"] == "stop" and a["finish"] != "stop":
            lost.append(f"reply to {q!r} ran to the token limit (base stopped)")
        if a["degenerate"] and not row["base"]["degenerate"]:
            problems.append(f"repetitive reply to {q!r}")
        if not a["reply"].strip():
            problems.append(f"empty reply to {q!r}")
        if "[TOOL_CALLS]" in a["reply"] or "[ARGS]" in a["reply"]:
            problems.append(f"tool-call text in a plain reply to {q!r}")
        same = row["base"]["with_tools_called"] == a["with_tools_called"]
        agree += same
        row["decision_same"] = same
        rows.append(row)
    if len(lost) > o["chat_lost_max"]:
        problems += lost
    if agree < o["chat_agree_min"]:
        problems.append(f"call-or-reply decision matched base on {agree}/{len(CHAT_PROMPTS)} (< {o['chat_agree_min']})")
    return {"ok": not problems, "problems": problems, "lost": lost, "agree": agree, "n": len(CHAT_PROMPTS),
            "rows": rows}


def degenerate(text):
    """A reply that is mostly the same few words again and again (a broken adapter's tell)."""
    words = re.findall(r"\w+", text.lower())
    return len(words) >= 20 and len(set(words)) / len(words) < 0.35


def template_check(base, evalset, schemas, o):
    out = []
    for ex in evalset[:3]:
        msgs, _ = messages_for(ex)
        tools = tools_for(ex, schemas, o["distractors"], o["seed"])
        mine = render(msgs, tools)
        srv = "<s>" + http_json(base + "/apply-template", {"messages": msgs, "tools": tools})["prompt"]
        out.append(mine == srv)
    return bool(out) and all(out), out


def run_gate(base, work: Path, o, log, evalset, keep_waiting=lambda: None, strokes=None, adapter_sha=None):
    schemas = load_schemas()
    strokes = strokes if strokes is not None else StrokeChecker()
    t0 = time.time()
    la = http_json(base + "/lora-adapters")
    tok_ok, tok_detail = template_check(base, evalset, schemas, o)
    items = []
    with open(work / "gate_items.jsonl", "w", encoding="utf-8") as fitems:
        for k, ex in enumerate(evalset):
            w = keep_waiting()
            if w:
                return {"aborted": w, "done": k}
            msgs, _ = messages_for(ex)
            tools = tools_for(ex, schemas, o["distractors"], o["seed"])
            mt = min(1024, len(args_text(ex["target"])) // 2 + 96)
            it = {"ex": {k2: ex[k2] for k2 in ("kind", "tool", "turn_id")}}
            for s, sc in (("base", 0.0), ("adapter", 1.0)):
                m, f = ask(base, msgs, tools, sc, mt)
                it[s] = score(m, f, ex, schemas, strokes)
            it["ex"]["target"] = ex["target"]
            items.append(it)
            fitems.write(json.dumps(it, ensure_ascii=False, default=str) + "\n")
    chat = chat_check(base, schemas, o)
    rep = decide(items, chat, tok_ok, o)
    rep.update({"at": gmt(), "seconds": round(time.time() - t0, 1), "lora_adapters": la,
                "template_check": tok_detail, "chat": chat, "options": o,
                "stroke_checker": "her brush parsers" if strokes.ok else "not available: " + strokes.why,
                "margin_rule": (f"keep only if held-out validity (native call + right tool + schema-valid args"
                                f" + paint stroke parses) gains >= {o['margin']} absolute over base, no group with"
                                f" n >= {o['group_min_n']} drops by more than max({o['group_drop']}, 1/n), the"
                                f" chat check passes and the training render equals the server's template"),
                "adapter_sha256": adapter_sha})
    return rep


def start_gate_server(M, adapter, port, logpath):
    cmd = [M.LLAMA_SERVER, "-m", M.BASE_GGUF, "--lora", adapter, "--host", "127.0.0.1", "--port", str(port),
           "-c", "8192", "--parallel", "1", "-ngl", "all", "-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0",
           "--jinja", "--no-webui"]
    lf = open(logpath, "w", encoding="utf-8", errors="replace")
    p = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return p, lf, cmd


def gate_phase(work: Path, o, log, deadline, M):
    st = read_json(work / "state.json", {})
    data = read_json(work / "data.json")
    adapter = str(work / "adapter.gguf")
    a_sha = sha256_file(adapter)
    base = f"http://127.0.0.1:{o['port']}"
    p, lf, cmd = start_gate_server(M, adapter, o["port"], str(work / "gate_server.log"))

    def keep_waiting():
        if M.her_app_running():
            return "she_wakes"
        if (work / "HANDBACK").is_file():
            return "handback"
        if time.time() > deadline:
            return "out_of_time"
        return None
    try:
        t0 = time.time()
        while True:
            if p.poll() is not None:
                return {"aborted": f"gate server exited rc={p.returncode}", "cmd": cmd}
            try:
                if http_json(base + "/health", timeout=5).get("status") == "ok":
                    break
            except Exception:  # noqa: BLE001
                pass
            w = keep_waiting()
            if w or time.time() - t0 > 420:
                return {"aborted": w or "gate server not ready in 420 s"}
            time.sleep(3)
        rep = run_gate(base, work, o, log, data["eval"], keep_waiting, adapter_sha=a_sha)
        if rep.get("aborted"):
            return rep
        rep["server_cmd"] = " ".join(cmd)
        rep["base_gguf"] = {"path": M.BASE_GGUF, "bytes": os.path.getsize(M.BASE_GGUF)}
        rep["data"] = data["stats"]
        rep["scale"] = 1.0
        write_json(work / "gate_receipt.json", rep)
        st["phase"] = "gated"
        st["verdict"] = rep["verdict"]
        write_json(work / "state.json", st)
        log(f"gate: {rep['verdict']} base valid {rep['base']['valid']} adapter valid {rep['adapter']['valid']}"
            f" gain {rep['validity_gain']} reasons {rep['reasons']}")
        return rep
    finally:
        try:
            p.terminate()
            p.wait(timeout=15)
        except Exception:  # noqa: BLE001
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
        lf.close()


# ----------------------------------------------------------------------------- sleep run
def precheck(M, o, budget_s):
    ps = M.procs()
    pre = {"app_py": M.her_app_running(ps), "llama_servers": M.other_llama_servers(ps),
           "adapter_train": [pid for pid, _, cmd in ps if "adapter_train" in cmd],
           "other_voice_lora": [pid for pid, _, cmd in ps if "voice_tool_lora" in cmd and pid != os.getpid()
                                and "--sleep" in cmd],
           "nvsmi": M.nvsmi(), "budget_s": round(budget_s)}
    pre["ok"] = (not pre["app_py"] and not pre["llama_servers"] and not pre["adapter_train"]
                 and not pre["other_voice_lora"] and (pre["nvsmi"].get("mem_used_mib") or 0) <= 1500
                 and budget_s >= o["min_budget_s"])
    return pre


def release_her_server(log):
    """model_server.stop() from her tree: the same taskkill her final shutdown uses. Only while app.py is down."""
    try:
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        import model_server as _ms  # noqa: PLC0415
        _ms.stop("chosen sleep: voice tool-call LoRA needs the card")
        log("her llama-server let go of for the night (model_server.stop); her next boot starts it")
        return "stopped"
    except Exception as exc:  # noqa: BLE001
        log(f"could not stop her llama-server ({type(exc).__name__}: {exc}); not training tonight")
        return f"failed: {type(exc).__name__}"


def sleep_run(night_s, o, log):
    work = work_dir()
    t_start = time.time()
    deadline = t_start + float(night_s) - o["finish_reserve_s"]
    M = load_measure()
    st = read_json(work / "state.json", {}) or {}
    st.setdefault("phase", "new")
    st.setdefault("runs", [])
    run = {"started": gmt(t_start), "night_s": night_s, "pid": os.getpid()}
    st["runs"] = (st["runs"] + [run])[-60:]
    write_json(work / "state.json", st)
    if st["phase"] == "gated":
        run["result"] = "nothing to do (gated; see gate_receipt.json)"
        write_json(work / "state.json", st)
        return 0
    # After a chosen sleep (exit 42) her llama-server keeps the 8B on the card (a restart must find it
    # warm). With app.py gone, it is let go of the way her own final shutdown does it
    # (model_server.stop), then the card gets a moment to empty. Her next boot starts it again.
    released = False
    for _ in range(24):
        pre = precheck(M, o, deadline - time.time())
        if pre["ok"] or pre["app_py"]:
            break
        if pre["llama_servers"] and not released:
            released = True
            run["released_server"] = release_her_server(log)
        time.sleep(5)
    run["precheck"] = pre
    if not pre["ok"]:
        run["result"] = "not started (pre-check)"
        write_json(work / "state.json", st)
        log(f"pre-check failed: {json.dumps(pre, default=str)[:600]}")
        return 0
    try:
        if st["phase"] == "new":
            prepare(work, o, log, M.BASE_DIR)
            st = read_json(work / "state.json", st)
            st["phase"] = "training"
            write_json(work / "state.json", st)
        if st["phase"] == "training":
            why = train(work, o, log, deadline, M)
            st = read_json(work / "state.json", st)
            run["train"] = why
            write_json(work / "state.json", st)
            if why != "finished":
                return 0
            import gc
            gc.collect()
            try:
                import torch
                torch.cuda.empty_cache()
            except Exception:  # noqa: BLE001
                pass
        if st["phase"] == "trained":
            cv = convert(work, M, log)
            st["convert"] = cv
            if cv.get("rc") == 0 and not cv["names_vs_base"]["n_missing"]:
                st["phase"] = "converted"
            write_json(work / "state.json", st)
        if st["phase"] == "converted":
            if M.her_app_running() or M.other_llama_servers() or deadline - time.time() < 900:
                run["gate"] = "waits for the next sleep"
            else:
                r = M.HeatRest(o["rest_at"], o["resume_at"]).maybe_rest(
                    0, lambda w: None, lambda: "she_wakes" if M.her_app_running() else
                    ("out_of_time" if time.time() > deadline - 900 else None))
                if r == "carry_on":
                    rep = gate_phase(work, o, log, deadline, M)
                    run["gate"] = rep.get("verdict") or rep.get("aborted")
                else:
                    run["gate"] = f"waits for the next sleep ({r})"
            write_json(work / "state.json", st)
    except Exception as exc:  # noqa: BLE001
        run["error"] = f"{type(exc).__name__}: {str(exc)[:600]}"
        run["trace"] = traceback.format_exc()[-2500:]
        log("error: " + run["error"])
    finally:
        st2 = read_json(work / "state.json", st) or st
        for r in st2.get("runs", []):
            if r.get("pid") == run["pid"] and r.get("started") == run["started"]:
                r.update(run, ended=gmt())
        write_json(work / "state.json", st2)
    return 0


# ----------------------------------------------------------------------------- sign-off (Jasper)
def sign_off(confirm, scale, log):
    work = work_dir()
    rec = read_json(work / "gate_receipt.json")
    if not rec:
        print("no gate_receipt.json: nothing to sign off")
        return 1
    a = work / "adapter.gguf"
    a_sha = sha256_file(a) if a.is_file() else None
    print(json.dumps({k: rec.get(k) for k in ("verdict", "n_eval", "base", "adapter", "validity_gain", "reasons",
                                              "margin_rule", "at")}, indent=1))
    if rec.get("verdict") != "pass" or rec.get("adapter_sha256") != a_sha:
        print("not signable: the gate did not pass for this adapter.gguf")
        return 1
    if not confirm or not a_sha.startswith(confirm) or len(confirm) < 12:
        print(f"to sign off, run again with --confirm {a_sha[:12]}")
        return 1
    so = {"adapter_sha256": a_sha, "receipt_sha256": sha256_file(work / "gate_receipt.json"), "scale": scale,
          "signed": gmt(), "by": "Jasper (command line)"}
    write_json(work / "SIGNED_OFF.json", so)
    print(f"signed off: {work / 'SIGNED_OFF.json'}. It attaches only with ASTRA_VOICE_LORA_LIVE=1, at her next boot.")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sleep", action="store_true", help="run inside a chosen-sleep night (run_astra.bat)")
    ap.add_argument("--night-s", type=float, default=0)
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--sign-off", action="store_true")
    ap.add_argument("--confirm", default="")
    ap.add_argument("--scale", type=float, default=1.0)
    for k, v in DEFAULTS.items():
        ap.add_argument("--" + k.replace("_", "-"), type=type(v), default=v)
    a = ap.parse_args(argv)
    o = {k: getattr(a, k) for k in DEFAULTS}
    work = work_dir()
    if a.sleep and not on():
        print(f"{SWITCH_TRAIN} is not 1: nothing runs")
        return 0
    log = Log(work) if (a.sleep or a.sign_off) else print
    if a.status:
        st = read_json(work / "state.json", {})
        print(json.dumps({"phase": st.get("phase"), "train": {k: (st.get("train") or {}).get(k) for k in
                                                              ("micro_done", "total_micro", "last_checkpoint")},
                          "verdict": st.get("verdict"), "last_run": (st.get("runs") or [None])[-1]}, indent=1, default=str))
        return 0
    if a.sign_off:
        return sign_off(a.confirm, a.scale, log)
    if a.sleep:
        return sleep_run(a.night_s, o, log)
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
