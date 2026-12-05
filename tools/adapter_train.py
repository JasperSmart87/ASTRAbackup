"""
tools/adapter_train.py -- P5.2 LoRA adapter train / checkpoint / eval / rollback.

The gated weight-motion path. The base model is READ-ONLY: its sha256 is taken
before AND after every training run and any mismatch is a hard abort (she never
silently mutates her own base). An adapter is a directory; "rollback" = don't
load it / delete it. No adapter is kept without (behavioural gate PASS) AND
(explicit sign-off) until an adapter trust ledger earns autonomy.

Heavy deps (torch/peft) are imported lazily inside train_adapter/generate so the
ORCHESTRATION (integrity, keep/discard, ledger, corpus loading) is unit-testable
in any environment. The actual training/generation runs on Jasper's CUDA box
with `peft` installed; from CI/sandbox those calls raise TrainingUnavailable and
the harness degrades honestly.

Flags (default-safe): ASTRA_ADAPTER_TRAINING=0, ASTRA_ADAPTER_AUTO_PROMOTE=0.
Trust: this is a NEW tool; it does NOT edit self_eval.py / self_checkpoint.py /
arbiter.py / the rollback harness.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from tools import adapter_eval
import adapter_ledger_io
import identity_corpus
import identity_eval
from adapter_ledger_io import AdapterLedger  # moved to stdlib-only module for boot reuse


class TrainingUnavailable(RuntimeError):
    """Raised when torch/peft are absent -- training can't run in this env."""


class BaseIntegrityError(RuntimeError):
    """Raised when the base model's hash changed across a training run."""


# ------------------------------------------------------------------ integrity
def base_integrity_hash(model_dir: str) -> str:
    """sha256 over the base model's weight/config files (sorted, streamed).
    Cheap enough to run before and after every training pass."""
    exts = (".safetensors", ".bin", ".json", ".model", ".txt")
    h = hashlib.sha256()
    if not os.path.isdir(model_dir):
        return ""
    for name in sorted(os.listdir(model_dir)):
        if not name.lower().endswith(exts):
            continue
        fp = os.path.join(model_dir, name)
        if not os.path.isfile(fp):
            continue
        h.update(name.encode("utf-8", "replace"))
        h.update(b"\x00")
        with open(fp, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
    return h.hexdigest()


# ------------------------------------------------------------------ corpus
# ASTRA_CORPUS_RECEIPT_PAIRS (Wren, 27 Oct 2026; only "1" turns it on; anything else = exactly as before).
# The trainer reads only verdict "confirmed", but corpus.harvest_arc has written every record since 7 Oct 2026 as
# "execution_succeeded" (574 of 574 on 27 Oct), so there were 0 trainable pairs and no sleep could ever train.
# On, an "execution_succeeded" record also counts when it carries a sealed execution receipt: the same honest
# filter the 25 Oct sleep-train measuring test uses (backups\sleeptrain_measure\measure.py select_records):
# provenance.verification == execution_receipt with receipt, receipt_sha256 and measurements; outcome SUCCESS;
# nothing damaged, healed or bridge-substituted. The advantage floor and the productive-verb gate still apply.
def _receipt_pairs_on() -> bool:
    return os.environ.get("ASTRA_CORPUS_RECEIPT_PAIRS", "0").strip() == "1"


def _set_field(v: Any) -> bool:
    """'none', '', null, false, [] all mean unset in the corpus."""
    return bool(v) and str(v).strip().lower() not in ("none", "null", "false", "0", "[]", "{}")


def _receipt_pair(rec: Dict[str, Any]) -> bool:
    if not _receipt_pairs_on():
        return False
    if str(rec.get("verdict", "")).lower() != "execution_succeeded":
        return False
    p = rec.get("provenance") if isinstance(rec.get("provenance"), dict) else {}
    tags = rec.get("tags") or []
    tags = tags if isinstance(tags, list) else [str(tags)]
    return bool(p.get("verification") == "execution_receipt" and p.get("receipt") and p.get("receipt_sha256")
                and p.get("measurements") and not _set_field(rec.get("damaged"))
                and not _set_field(rec.get("healed_by")) and "bridge_substituted" not in tags
                and str(rec.get("outcome", "")).startswith("SUCCESS")
                and (rec.get("final_command") or "").strip() and (rec.get("context") or "").strip())


# ------------------------------------------------------------------ heat rest
# ASTRA_TRAIN_HEAT_REST (Wren, 27 Oct 2026; only "1" turns it on; --sleep-train sets it for its own run).
# Jasper's rule: training that gets too hot rests, cools and carries on from where it left off; heat never ends
# it. The same rule and marks as the 25 Oct measuring test (measure.py HeatRest): at or over ASTRA_TRAIN_REST_AT
# (87 C) on the CPU (thermal.read_core_temp) or the GPU (nvidia-smi), training waits in place -- same process,
# same step, optimizer and weights untouched -- and at or under ASTRA_TRAIN_RESUME_AT (80 C) it carries on. The
# check runs after every optimizer step and before every gate generation. No time limit: the wait ends on cool.
def _heat_rest_on() -> bool:
    return os.environ.get("ASTRA_TRAIN_HEAT_REST", "0").strip() == "1"


def _heat_marks() -> Tuple[float, float]:
    try:
        rest_at = float(os.environ.get("ASTRA_TRAIN_REST_AT", "87"))
    except ValueError:
        rest_at = 87.0
    try:
        resume_at = float(os.environ.get("ASTRA_TRAIN_RESUME_AT", "80"))
    except ValueError:
        resume_at = 80.0
    return rest_at, min(resume_at, rest_at)


def _cpu_c() -> Optional[float]:
    try:
        import thermal  # noqa: PLC0415
        r = thermal.read_core_temp()
        return float(r[0]) if r else None
    except Exception:  # noqa: BLE001
        return None


def _gpu_query(field: str) -> Optional[float]:
    try:
        import subprocess  # noqa: PLC0415
        out = subprocess.run(["nvidia-smi", "--query-gpu=" + field, "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=20,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return float((out.stdout or "").strip().splitlines()[0].strip())
    except Exception:  # noqa: BLE001
        return None


def _gpu_c() -> Optional[float]:
    return _gpu_query("temperature.gpu")


def _gpu_used_mib() -> Optional[float]:
    v = _gpu_query("memory.used")
    if v is None:   # ASTRA_SLEEP_TRAIN_ROCM (Wren, 30 Nov 2026): the R9700 has no nvidia-smi
        try:
            from tools import sleep_train_rocm as _sr  # noqa: PLC0415
            if _sr.on():
                return _sr.gpu_used_mib()
        except Exception:  # noqa: BLE001
            pass
    return v


class HeatRest:
    """Rest, never end. Readers, sleep and clock are injectable for tests."""

    def __init__(self, read_cpu: Callable[[], Optional[float]] = _cpu_c,
                 read_gpu: Callable[[], Optional[float]] = _gpu_c,
                 sleep: Callable[[float], None] = time.sleep, now: Callable[[], float] = time.time,
                 poll_s: float = 15.0, say: Callable[[str], None] = None):
        self.rest_at, self.resume_at = _heat_marks()
        self.read_cpu, self.read_gpu, self.sleep, self.now, self.poll_s = read_cpu, read_gpu, sleep, now, poll_s
        self.say = say or (lambda m: print(m, flush=True))
        self.rests: List[Dict[str, Any]] = []
        self.blind = False

    def hottest(self) -> Tuple[Optional[float], Optional[float], Optional[float]]:
        c, g = self.read_cpu(), self.read_gpu()
        vals = [v for v in (c, g) if v is not None]
        return (max(vals) if vals else None), c, g

    def wait_if_hot(self, where: str) -> Optional[Dict[str, Any]]:
        h, c, g = self.hottest()
        if h is None:
            if not self.blind:
                self.blind = True
                self.say("[adapter_train] heat rest: no CPU or GPU temperature readable; carrying on unwatched")
            return None
        if h < self.rest_at:
            return None
        start = self.now()
        rec = {"where": where, "from_c": h, "cpu_c": c, "gpu_c": g, "start": start}
        self.say("[adapter_train] heat rest at %s: %.1fC >= %.1fC (cpu %s, gpu %s); waiting in place until %.1fC"
                 % (where, h, self.rest_at, c, g, self.resume_at))
        unread = 0
        while True:
            self.sleep(self.poll_s)
            h2, c, g = self.hottest()
            unread = unread + 1 if h2 is None else 0
            if unread >= 4:
                # The sensors stopped answering mid-rest: no reading can ever say "cool", so carry on unwatched
                # rather than wait for ever (the same as a run that starts with no readable temperature).
                rec.update(to_c=None, seconds=round(self.now() - start, 1), unread=True)
                self.rests.append(rec)
                self.blind = True
                self.say("[adapter_train] heat rest: temperatures unreadable for %d reads; carrying on unwatched"
                         % unread)
                return rec
            if h2 is not None and h2 <= self.resume_at:
                rec.update(to_c=h2, seconds=round(self.now() - start, 1))
                self.rests.append(rec)
                self.say("[adapter_train] heat rest over after %.0fs at %.1fC; carrying on from %s"
                         % (rec["seconds"], h2, where))
                return rec


_HEAT: Dict[str, Any] = {"rest": None}


def _heat() -> Optional[HeatRest]:
    if not _heat_rest_on():
        return None
    if _HEAT["rest"] is None:
        _HEAT["rest"] = HeatRest()
    return _HEAT["rest"]


def _heat_callbacks() -> List[Any]:
    """[a TrainerCallback that rests on heat after each step] when ASTRA_TRAIN_HEAT_REST=1, else []."""
    hr = _heat()
    if hr is None:
        return []
    from transformers import TrainerCallback  # noqa: PLC0415

    class _HeatRestCallback(TrainerCallback):
        def on_step_end(self, args, state, control, **kw):  # noqa: D401
            hr.wait_if_hot("training step %d" % int(getattr(state, "global_step", 0) or 0))
            return control

    return [_HeatRestCallback()]


def load_corpus(path: str, min_adv: Optional[float] = None,
                limit: Optional[int] = None) -> List[Dict[str, str]]:
    """Load curated arcs into supervised (prompt -> completion) pairs for the
    command-emission skill. Prompt = context; completion = final_command. If a
    `damaged` draft is present, ALSO add (context+damaged -> final_command): the
    heal pair is the highest-value signal (Run 42 skill)."""
    if os.environ.get("ASTRA_EVIDENCE_TRAIN", "0").strip() == "1":
        import evidence_link as _et
        return _et.load_training_pairs(
            path,
            links_path=os.environ.get("ASTRA_EVIDENCE_LINKS", ""),
            denylist_path=os.environ.get("ASTRA_EVIDENCE_DENYLIST", ""),
            quarantine_path=os.environ.get("ASTRA_EVIDENCE_QUARANTINE", ""),
            min_adv=min_adv,
            limit=limit,
        )["pairs"]
    if min_adv is None:
        min_adv = float(os.environ.get("ASTRA_CORPUS_ADV_MIN", "0.15"))
    pairs: List[Dict[str, str]] = []
    if not os.path.isfile(path):
        return pairs
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            try:
                if float(rec.get("advantage", 0.0)) < min_adv:
                    continue
            except (TypeError, ValueError):
                continue
            if str(rec.get("verdict", "")).lower() != "confirmed" and not _receipt_pair(rec):
                continue
            ctx = (rec.get("context") or "").strip()
            cmd = (rec.get("final_command") or "").strip()
            if not cmd:
                continue
            # Defense-in-depth (2026-07-21): the productive-verb + real-code gate
            # runs at WRITE time (corpus.harvest_arc), but records written BEFORE
            # that gate existed (DRAFT/HYPOTHESIZE/READ/stub-FORGE) are still in
            # the file. Re-apply the gate at READ time so a poisoned corpus can
            # never reach the trainer. Same kill-switch (ASTRA_CORPUS_VERB_GATE).
            try:
                import corpus as _corpus
                if not _corpus.is_productive_command(cmd):
                    continue
            except Exception:  # noqa: BLE001 - if corpus import fails, keep legacy behaviour
                pass
            pairs.append({"prompt": ctx, "completion": cmd})
            dmg = rec.get("damaged")
            if isinstance(dmg, str) and dmg.strip():
                pairs.append({"prompt": (ctx + "\nDRAFT: " + dmg.strip()).strip(),
                              "completion": cmd})
            if limit and len(pairs) >= limit:
                break
    return pairs


# ------------------------------------------------------------------ ledger
# AdapterLedger now lives in adapter_ledger_io.py (stdlib-only) so the live
# boot path can read the trust ledger without importing torch/peft/command_model.
# Imported at top as `AdapterLedger`; extended there with pending/promote/revoke.

# ------------------------------------------------------------------ autonomy helpers (Item-3)
def _auto_promote_enabled() -> bool:
    """Only an explicit opt-in allows a gate PASS to mark an adapter trusted."""
    return os.environ.get("ASTRA_ADAPTER_AUTO_PROMOTE", "0") == "1"


def _should_trust(*, signed_off: bool, pending_ok: bool, gate_passed: bool) -> str:
    """Return 'trusted' | 'pending' | 'discard'."""
    if not gate_passed:
        return "discard"
    if signed_off or _auto_promote_enabled():
        return "trusted"
    if pending_ok:
        return "pending"
    return "discard"


def _require_eval_probes(probes: Dict[str, List[Dict[str, Any]]]) -> None:
    """Avoid an expensive training run if a behavioural gate cannot be scored."""
    missing = [kind for kind in ("format", "refuse", "persona") if not probes.get(kind)]
    if missing:
        raise TrainingUnavailable(f"adapter evaluation probes missing: {', '.join(missing)}")


def _local_persona_embedder() -> Callable[[str], List[float]]:
    """Use the bundled embedding model for the persona gate, on CPU and offline.

    The general memory embedder can silently fall back to hash vectors. That is
    useful for recall but not for approving new weights, so the adapter gate
    loads its local model directly and fails if it is unavailable.
    """
    model_dir = os.environ.get("ASTRA_ADAPTER_EVAL_EMBED_MODEL") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "models", "nomic-embed-text-v1.5",
    )
    if not os.path.isfile(os.path.join(model_dir, "config.json")):
        raise TrainingUnavailable(f"local persona evaluation model missing: {model_dir}")
    try:
        from sentence_transformers import SentenceTransformer
        model = SentenceTransformer(model_dir, device="cpu", trust_remote_code=True)
    except Exception as exc:
        raise TrainingUnavailable(
            f"local persona evaluation model unavailable: {type(exc).__name__}: {exc}"
        ) from exc

    def embed(text: str) -> List[float]:
        vector = model.encode([text], normalize_embeddings=True)[0]
        return [float(value) for value in vector]

    return embed


# ------------------------------------------------------------------ hyperparams
@dataclass
class LoRAConfig:
    r: int = 16
    alpha: int = 32
    dropout: float = 0.05
    target_modules: Tuple[str, ...] = ("q_proj", "k_proj", "v_proj", "o_proj",
                                        "gate_proj", "up_proj", "down_proj")
    epochs: int = 1
    lr: float = 2e-4
    batch_size: int = 4
    max_len: int = 1024


def default_hp() -> LoRAConfig:
    return LoRAConfig(
        r=int(os.environ.get("ASTRA_LORA_R", "16")),
        alpha=int(os.environ.get("ASTRA_LORA_ALPHA", "32")),
        dropout=float(os.environ.get("ASTRA_LORA_DROPOUT", "0.05")),
        epochs=int(os.environ.get("ASTRA_LORA_EPOCHS", "1")),
        lr=float(os.environ.get("ASTRA_LORA_LR", "2e-4")),
        batch_size=int(os.environ.get("ASTRA_LORA_BATCH", "1")),
        max_len=int(os.environ.get("ASTRA_LORA_MAXLEN", "256")),
    )


# ------------------------------------------------------------------ SFT formatting
REASONING_SYSTEM_PROMPT = "You are Astra. Follow the user's reasoning task exactly."
TOOL_EVAL_SYSTEM_PROMPT = "You are Astra. Call an activity tool only when needed."


def _render_activity_training_pair(pair: Dict[str, Any], tokenizer: Any) -> Tuple[str, str]:
    """Render a notebook-tool example with the live native tool protocol.

    A plain-text fallback would supervise a different protocol from the one
    local_runtime parses, so invalid cases and unavailable templates fail closed.
    """
    if tokenizer is None or not getattr(tokenizer, "chat_template", None):
        raise TrainingUnavailable("activity-tool training requires a native chat template")
    case = pair.get("case")
    if case is None:
        raise TrainingUnavailable("activity-tool training pair has no validated case")
    try:
        from tools.activity_tool_curriculum import render_training_pair
        prefix, full = render_training_pair(case, tokenizer)
    except Exception as exc:
        raise TrainingUnavailable(
            f"cannot render native activity-tool training pair: {exc}"
        ) from exc
    if not prefix or not full.startswith(prefix) or len(full) <= len(prefix):
        raise TrainingUnavailable("activity-tool response is empty or misaligned")
    return prefix, full


def format_training_text(
    pair: Dict[str, Any],
    eos_token: str = "",
    tokenizer: Any = None,
) -> str:
    """One training pair -> SFT text.

    COMMAND pairs use the architect "FINAL COMMAND:" shape. IDENTITY and
    REASONING pairs are Q->A. ACTIVITY_TOOL pairs use the native tool-aware
    template and fail if it is unavailable. Other pairs use the model's chat
    template when available.
    """
    kind = (pair.get("kind") or "command")
    if kind == "activity_tool":
        return _render_activity_training_pair(pair, tokenizer)[1]
    prompt = str(pair.get("prompt") or "")
    completion = str(pair.get("completion") or "")
    if tokenizer is not None and getattr(tokenizer, "chat_template", None):
        try:
            if kind in ("identity", "reasoning", "adaptation"):
                messages = ([] if kind != "reasoning" else [
                    {"role": "system", "content": REASONING_SYSTEM_PROMPT}])
                messages.extend([
                    {"role": "user", "content": prompt},
                    {"role": "assistant", "content": completion},
                ])
            else:
                messages = [
                    {"role": "user", "content": prompt},
                    {
                        "role": "assistant",
                        "content": f"FINAL COMMAND: {completion}",
                    },
                ]
            rendered = tokenizer.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=False,
            )
            if rendered:
                return str(rendered)
        except Exception:
            # apply_chat_template runs arbitrary Jinja from the base model's
            # chat_template; a tekken/qwen template that rejects this two-turn
            # shape must not abort the whole training run. Falling through to
            # the plain framing below trains a usable, if less native, adapter.
            pass  # fall through to plain framing
    if kind in ("identity", "reasoning", "adaptation"):
        return f"{prompt}\n{completion}{eos_token}"
    return f"{prompt}\nFINAL COMMAND: {completion}{eos_token}"


def format_training_prefix(pair: Dict[str, Any], tokenizer: Any = None) -> str:
    """The portion of a training example supplied before the model's answer."""
    kind = pair.get("kind") or "command"
    if kind == "activity_tool":
        return _render_activity_training_pair(pair, tokenizer)[0]
    prompt = str(pair.get("prompt") or "")
    if tokenizer is not None and getattr(tokenizer, "chat_template", None):
        try:
            messages = ([] if kind != "reasoning" else [
                {"role": "system", "content": REASONING_SYSTEM_PROMPT}])
            messages.append({"role": "user", "content": prompt})
            rendered = tokenizer.apply_chat_template(
                messages,
                tokenize=False, add_generation_prompt=True,
            )
            if rendered:
                return str(rendered)
        except Exception:
            pass
    return f"{prompt}\n" if kind in ("identity", "reasoning", "adaptation") else f"{prompt}\nFINAL COMMAND: "


def encode_training_pair(pair: Dict[str, Any], tokenizer: Any, max_len: int, *,
                         pad_to_max_len: bool = True) -> Dict[str, Any]:
    """Supervise only answer tokens, never the prompt or padding.

    With a single-example batch, unpadded tensors avoid processing hundreds of
    pad positions. Multi-example batches retain fixed lengths for the default
    Trainer collator.
    """
    padding = "max_length" if pad_to_max_len else False
    if pair.get("kind") == "activity_tool":
        prefix, text = _render_activity_training_pair(pair, tokenizer)
        # Native chat rendering already supplies BOS and tool delimiters. Do
        # not truncate: even a partial tool call would be a misleading label.
        kwargs = {"add_special_tokens": False, "truncation": False,
                  "return_tensors": "pt"}
        full = tokenizer(text, padding=padding, max_length=max_len, **kwargs)
        pre = tokenizer(prefix, **kwargs)
        item = {key: value.squeeze(0) for key, value in full.items()}
        full_count = int(item["attention_mask"].sum())
        prefix_ids = pre["input_ids"].squeeze(0)
        prefix_count = int(prefix_ids.numel())
        if full_count > max_len:
            raise TrainingUnavailable(
                f"activity-tool response exceeds max_len={max_len} ({full_count} tokens)"
            )
        if prefix_count >= full_count:
            raise TrainingUnavailable("activity-tool response has no answer tokens")
        if item["input_ids"][:prefix_count].tolist() != prefix_ids.tolist():
            raise TrainingUnavailable("activity-tool prompt tokens do not align with response")
        labels = item["input_ids"].clone()
        labels[:prefix_count] = -100
        labels[item["attention_mask"] == 0] = -100
        item["labels"] = labels
        return item
    text = format_training_text(pair, tokenizer.eos_token or "", tokenizer=tokenizer)
    prefix = format_training_prefix(pair, tokenizer=tokenizer)
    # A rendered chat template already contains its model-specific BOS and
    # turn markers. Asking the tokenizer to add specials again gives Ministral
    # two BOS tokens, unlike its live inference path. Apply the same rule to
    # both strings so the completion-only label mask stays aligned.
    special_kwargs = ({"add_special_tokens": False}
                      if getattr(tokenizer, "chat_template", None) else {})
    full = tokenizer(text, truncation=True, max_length=max_len,
                     padding=padding, return_tensors="pt", **special_kwargs)
    pre = tokenizer(prefix, truncation=True, max_length=max_len,
                    return_tensors="pt", **special_kwargs)
    item = {k: v.squeeze(0) for k, v in full.items()}
    labels = item["input_ids"].clone()
    full_ids = item["input_ids"].tolist()
    prefix_ids = pre["input_ids"].squeeze(0).tolist()
    common = 0
    for a, b in zip(full_ids, prefix_ids):
        if a != b:
            break
        common += 1
    labels[:common] = -100
    labels[item["attention_mask"] == 0] = -100
    if int((labels != -100).sum()) == 0:
        raise TrainingUnavailable("training example has no answer tokens within max_len")
    if os.environ.get("ASTRA_EVIDENCE_TRAIN", "0").strip() == "1":
        import evidence_link as _et
        if not _et.labelled_ids_keep_target(
            pair, item["input_ids"].tolist(), labels.tolist(), tokenizer,
        ):
            raise TrainingUnavailable(
                "evidence target was truncated out of the supervised span"
            )
    item["labels"] = labels
    return item


def _encode_training_dataset(pairs: List[Dict[str, Any]], tokenizer: Any,
                             hp: LoRAConfig) -> List[Dict[str, Any]]:
    """Keep batches rectangular while avoiding padding in the usual batch-1 run."""
    pad_to_max_len = hp.batch_size != 1
    return [encode_training_pair(pair, tokenizer, hp.max_len,
                                 pad_to_max_len=pad_to_max_len) for pair in pairs]


def _save_adapter_weights(model: Any, out_dir: str) -> None:
    """Give PEFT a local card so saving does not require an absent hub template.

    The card is temporary metadata; adapter weights and config are the runtime
    artifacts. Some offline huggingface_hub installs omit the default template.
    """
    card_path = os.path.join(out_dir, "README.md")
    created = not os.path.exists(card_path)
    if created:
        with open(card_path, "w", encoding="utf-8") as stream:
            stream.write("---\nlibrary_name: peft\n---\n")
    try:
        model.save_pretrained(out_dir)
    finally:
        if created and os.path.isfile(card_path):
            os.remove(card_path)


# ------------------------------------------------------------------ real trainer (GPU-side)
def _declared_quantization(base_dir: str):
    """The quant method a checkpoint declares for itself, or None.

    Read off config.json rather than by loading the model, so the decision is
    made before anything touches the GPU.
    """
    try:
        import json as _json_q
        import io as _io_q
        with _io_q.open(os.path.join(base_dir, "config.json"),
                        encoding="utf-8-sig") as _fh:
            cfg = _json_q.load(_fh)
        q = cfg.get("quantization_config") or {}
        return str(q.get("quant_method") or "") or None
    except Exception:  # noqa: BLE001 -- absent or unreadable means "not quantized"
        return None


def _load_base_model(path: str, **kw):
    """Load a base whether it is a plain causal LM or a multimodal one.

    Returns (model, is_multimodal). The architect base is Mistral3, a VLM, and
    AutoModelForCausalLM refuses that config outright. Causal-LM is tried first
    so nothing changes for a text-only model.
    """
    from transformers import AutoModelForCausalLM
    try:
        return AutoModelForCausalLM.from_pretrained(path, **kw), False
    except ValueError as _ve:
        if "Unrecognized configuration class" not in str(_ve):
            raise
        from transformers import AutoModelForImageTextToText
        print("[adapter_train] base is multimodal; loading via "
              "AutoModelForImageTextToText", flush=True)
        return AutoModelForImageTextToText.from_pretrained(path, **kw), True


def _load_tok(path: str):
    """Tokenizer with the Mistral regex fix where it is accepted.

    Its own warning is explicit: without it "this will lead to incorrect
    tokenization". Training or grading on mis-tokenized text produces a
    confidently wrong result rather than a visible failure.
    """
    from transformers import AutoTokenizer
    try:
        return AutoTokenizer.from_pretrained(path, fix_mistral_regex=True)
    except Exception:  # noqa: BLE001 -- tokenizer does not take the flag
        return AutoTokenizer.from_pretrained(path)


def _scope_lora(lconf, model, is_multimodal: bool):
    """On a multimodal base, adapt the language tower only.

    The vision encoder uses the same projection names (q_proj, v_proj ...), so a
    name-matched LoRA attaches to it too. The pairs here are text: those modules
    would take no gradient from this corpus and only make the adapter bigger.
    Falls back to the unscoped config if nothing matches, so a layout this does
    not recognise still trains rather than silently adapting nothing.
    """
    if not is_multimodal:
        return lconf
    import re as _re_s
    names = [n for n, _m in model.named_modules()]
    wanted = tuple(lconf.target_modules or ())
    lang = [n for n in names
            if n.endswith(wanted) and _re_s.search(r"(language_model|text_model)\.", n)]
    if not lang:
        print("[adapter_train] multimodal base: no language-tower match, "
              "adapting by name across the whole model", flush=True)
        return lconf
    print("[adapter_train] multimodal base: scoping LoRA to {} language-tower "
          "modules (vision encoder untouched)".format(len(lang)), flush=True)
    import copy as _copy_s
    scoped = _copy_s.deepcopy(lconf)
    scoped.target_modules = lang
    return scoped


def train_adapter(base_dir: str, pairs: List[Dict[str, Any]], out_dir: str,
                  hp: Optional[LoRAConfig] = None) -> str:
    """Train a LoRA adapter on (prompt->completion) pairs and save it to out_dir.
    Runs only where torch+peft+transformers are importable and a device exists.
    Never touches base_dir's files. Returns out_dir."""
    if os.environ.get("ASTRA_ADAPTER_TRAINING", "0") == "0":
        raise TrainingUnavailable("ASTRA_ADAPTER_TRAINING=0 (default off).")
    try:
        import torch  # noqa: F401
        from transformers import (AutoModelForCausalLM, AutoTokenizer,
                                   TrainingArguments, Trainer, BitsAndBytesConfig)
        from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    except Exception as _e:  # noqa: BLE001
        raise TrainingUnavailable(f"deps missing (need torch+transformers+peft): {_e}")

    hp = hp or default_hp()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = torch.bfloat16 if device == "cuda" else torch.float32
    print(f"[adapter_train] device={device} dtype={dtype} pairs={len(pairs)} "
          f"max_len={hp.max_len} batch={hp.batch_size} epochs={hp.epochs}", flush=True)
    print(f"[adapter_train] torch={torch.__version__} cuda_built={torch.version.cuda} "
          f"python={__import__('sys').executable}", flush=True)
    if device == "cuda":
        try:
            _name = torch.cuda.get_device_name(0)
            _vram = torch.cuda.get_device_properties(0).total_memory / 1e9
            print(f"[adapter_train] GPU={_name} VRAM~{_vram:.1f}GB", flush=True)
        except Exception as _e:
            print(f"[adapter_train.py] suppressed: {_e}", flush=True)
    if device == "cpu":
        print("[adapter_train] WARNING: no CUDA visible -> training on CPU (slow).",
              flush=True)
        print("[adapter_train] Fix: use .venv\\Scripts\\python.exe (has torch+cu124). "
              "System python often has torch+cpu only. Check: "
              ".venv\\Scripts\\python.exe -m tools.adapter_train --status",
              flush=True)
    # QLoRA: load the base in 4-bit so a 7B trains inside ~8GB VRAM (default ON on
    # CUDA; ASTRA_LORA_4BIT=0 forces full precision, e.g. for the tiny 1.5B).
    _use_4bit = (device == "cuda") and os.environ.get("ASTRA_LORA_4BIT", "1") == "1"
    # A checkpoint that is ALREADY quantized must not be quantized again --
    # transformers refuses outright ("quantized with FineGrainedFP8Config but you
    # are passing a BitsAndBytesConfig"). The architect base ships FP8; every base
    # this code saw before was plain bf16, so the assumption held until now.
    _prequant = _declared_quantization(base_dir)
    if _prequant and _use_4bit:
        print("[adapter_train] base already quantized ({}); loading as-is rather "
              "than re-quantizing".format(_prequant), flush=True)
        _use_4bit = False
    tok = _load_tok(base_dir)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    lconf = LoraConfig(r=hp.r, lora_alpha=hp.alpha, lora_dropout=hp.dropout,
                       target_modules=list(hp.target_modules), task_type="CAUSAL_LM")
    if _use_4bit:
        print("[adapter_train] loading base in 4-bit (QLoRA) -- fits a 7B on ~8GB VRAM ...", flush=True)
        _bnb = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                  bnb_4bit_compute_dtype=torch.bfloat16,
                                  bnb_4bit_use_double_quant=True)
        model, _is_mm = _load_base_model(
            base_dir, quantization_config=_bnb, device_map={"": 0})
        model.config.use_cache = False
        model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
        model = get_peft_model(model, _scope_lora(lconf, model, _is_mm))
    else:
        print("[adapter_train] loading base model (full precision) ...", flush=True)
        # A pre-quantized checkpoint carries its own dtypes and placement;
        # forcing either fights the quantizer.
        _kw = {} if _prequant else {"torch_dtype": dtype}
        if _prequant:
            _kw["device_map"] = {"": 0} if device == "cuda" else None
        model, _is_mm = _load_base_model(base_dir, **_kw)
        if not _prequant:
            model = model.to(device)
        model.config.use_cache = False
        model.enable_input_require_grads()
        model = get_peft_model(model, _scope_lora(lconf, model, _is_mm))

    print("[adapter_train] tokenizing ...", flush=True)
    ds = _encode_training_dataset(pairs, tok, hp)
    os.makedirs(out_dir, exist_ok=True)
    args = TrainingArguments(output_dir=out_dir, num_train_epochs=hp.epochs,
                             per_device_train_batch_size=hp.batch_size,
                             learning_rate=hp.lr, logging_steps=1, save_strategy="no",
                             report_to=[], bf16=(device == "cuda"),
                             gradient_checkpointing=True,
                             optim=("paged_adamw_8bit" if _use_4bit else "adamw_torch"),
                             dataloader_pin_memory=False, dataloader_num_workers=0)
    print(f"[adapter_train] training on {device} "
          f"({'GPU — fast' if device == 'cuda' else 'CPU — slow; each step may take minutes'}) ...",
          flush=True)
    _cbs = _heat_callbacks()   # ASTRA_TRAIN_HEAT_REST; [] when off, so the Trainer call is as before
    if _cbs:
        Trainer(model=model, args=args, train_dataset=ds, callbacks=_cbs).train()
    else:
        Trainer(model=model, args=args, train_dataset=ds).train()
    print("[adapter_train] saving adapter ...", flush=True)
    _save_adapter_weights(model, out_dir)  # adapter weights only; base untouched
    tok.save_pretrained(out_dir)
    # Ensure adapter_config records absolute base path (host-match guard).
    try:
        import json as _json
        _cfg_p = os.path.join(out_dir, "adapter_config.json")
        if os.path.isfile(_cfg_p):
            with open(_cfg_p, encoding="utf-8") as _fh:
                _ac = _json.load(_fh)
            _ac["base_model_name_or_path"] = os.path.abspath(base_dir)
            with open(_cfg_p, "w", encoding="utf-8") as _fh:
                _json.dump(_ac, _fh, indent=2)
    except Exception as _e:
        print(f"[adapter_train] adapter_config base path note: {_e}", flush=True)
    print(f"[adapter_train] adapter saved -> {out_dir}", flush=True)
    return out_dir


# ------------------------------------------------------------------ the harness
def _release_vram() -> None:
    """Best-effort free of GPU memory between phases so training + two gate
    model loads don't stack past ~8GB VRAM. No-op where torch is absent."""
    try:
        import gc
        gc.collect()
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:  # noqa: BLE001
        pass


def _rmtree(path: str) -> None:
    try:
        if path and os.path.isdir(path):
            shutil.rmtree(path)
    except OSError as _e:
        print(f"[adapter_train.py] suppressed: {_e}", flush=True)


def run_adapter_cycle(base_dir: str, corpus_path: str, out_root: str, *,
                      train_fn: Callable[..., str],
                      eval_base_fn: Callable[[], adapter_eval.Scorecard],
                      eval_candidate_fn: Callable[[str], adapter_eval.Scorecard],
                      ledger_path: str = "adapter_ledger.json",
                      category: str = "command_emission",
                      signed_off: bool = False,
                      pending_ok: bool = False,
                      hp: Optional[LoRAConfig] = None,
                      min_adv: Optional[float] = None,
                      limit: Optional[int] = None) -> Dict[str, Any]:
    """Full gated cycle: load curated corpus -> hash base -> train adapter ->
    re-hash base (must match) -> behavioural gate base-vs-adapter -> keep iff
    (gate PASS and signed_off) else discard the adapter dir. Injectable seams
    (train_fn, eval_*_fn) make the whole flow testable without a model."""
    pairs = load_corpus(corpus_path, min_adv=min_adv, limit=limit)
    if not pairs:
        return {"kept": False, "reason": "empty corpus (nothing curated to train on)"}

    hash_before = base_integrity_hash(base_dir)
    ts = time.strftime("%Y%m%d_%H%M%S")
    out_dir = os.path.join(out_root, f"{category}_{ts}")

    train_fn(base_dir, pairs, out_dir, hp or default_hp())
    _release_vram()   # drop the trainer's model before the gate loads it again

    hash_after = base_integrity_hash(base_dir)
    if hash_before and hash_after and hash_before != hash_after:
        _rmtree(out_dir)
        raise BaseIntegrityError(
            "BASE MODEL CHANGED during training -- hard abort, adapter discarded. "
            f"before={hash_before[:12]} after={hash_after[:12]}")

    base_sc = eval_base_fn()
    _release_vram()   # free the base model before loading base+adapter
    cand_sc = eval_candidate_fn(out_dir)
    # Per-type floor vs previous trusted (ADVICE_FOR_GROK_RETRAIN_RESULT §2).
    # Aggregates alone hid RECORD 1.0 -> 0.25 behind a grid gain.
    # ASTRA_ADAPTER_INCUMBENT_PATH pins a specific previous adapter (e.g. pre-regression).
    incumbent_sc = None
    if os.environ.get("ASTRA_ADAPTER_TYPE_FLOOR", "1") != "0":
        try:
            _prev = (os.environ.get("ASTRA_ADAPTER_INCUMBENT_PATH") or "").strip()
            if not _prev:
                _prev = AdapterLedger(ledger_path).latest_trusted(category) or ""
            if _prev and os.path.abspath(str(_prev)) != os.path.abspath(out_dir):
                print(
                    f"[adapter_train] scoring incumbent for per-type floor: {_prev}",
                    flush=True,
                )
                _release_vram()
                incumbent_sc = eval_candidate_fn(str(_prev))
                _release_vram()
        except Exception as _e:  # noqa: BLE001
            print(f"[adapter_train] incumbent score skipped: {_e}", flush=True)
    verdict = adapter_eval.gate(base_sc, cand_sc, incumbent=incumbent_sc)

    # Item-3: gate PASS + (sign-off OR ASTRA_ADAPTER_AUTO_PROMOTE) => trusted.
    _disp = _should_trust(signed_off=signed_off, pending_ok=pending_ok,
                          gate_passed=bool(verdict.get("passed")))
    if _disp == "trusted":
        AdapterLedger(ledger_path).record({
            "kept": True, "signed_off": True,
            "promoted": bool(_auto_promote_enabled() and not signed_off),
            "auto_promoted": bool(_auto_promote_enabled() and not signed_off),
            "category": category, "adapter": out_dir,
            "n_pairs": len(pairs), "verdict": verdict})
        return {"kept": True, "adapter": out_dir, "verdict": verdict,
                "n_pairs": len(pairs), "auto_promoted": bool(
                    _auto_promote_enabled() and not signed_off)}

    if _disp == "pending":
        # Gate PASSED but auto-promote off and not signed off: PENDING proposal.
        AdapterLedger(ledger_path).record_pending(
            out_dir, category=category, verdict=verdict, n_pairs=len(pairs))
        return {"kept": False, "pending": True, "adapter": out_dir,
                "verdict": verdict, "n_pairs": len(pairs)}

    _rmtree(out_dir)
    reason = "gate rejected" if not verdict["passed"] else "gate passed but not signed off"
    AdapterLedger(ledger_path).record({
        "kept": False, "category": category, "reason": reason,
        "n_pairs": len(pairs), "verdict": verdict})
    return {"kept": False, "adapter": None, "verdict": verdict,
            "reason": reason, "signed_off": signed_off, "n_pairs": len(pairs)}


def run_identity_cycle(base_dir: str, corpus_path: str, out_root: str, *,
                       train_fn: Callable[..., str],
                       eval_cmd_base_fn: Callable[[], adapter_eval.Scorecard],
                       eval_cmd_cand_fn: Callable[[str], adapter_eval.Scorecard],
                       eval_id_base_fn: Callable[[], Dict[str, Any]],
                       eval_id_cand_fn: Callable[[str], Dict[str, Any]],
                       ledger_path: str = "adapter_ledger.json",
                       self_portrait: Optional[Dict[str, Any]] = None,
                       command_ratio: float = 2.0,
                       signed_off: bool = False,
                       pending_ok: bool = False,
                       hp: Optional[LoRAConfig] = None,
                       limit: Optional[int] = None) -> Dict[str, Any]:
    """P6: train the IDENTITY adapter. Identity pairs (from her honest frame + her
    behavioural self-portrait) are mixed with a REPLAY sample of her command corpus
    so she cannot forget the hands while learning the "I". Kept ONLY if BOTH gates
    pass: command-format must not regress (adapter_eval) AND self-honesty must hold
    (identity_eval) -- and it is signed off. Injectable seams make it testable."""
    cmd_pairs = load_corpus(corpus_path, limit=limit)
    id_pairs = identity_corpus.build_identity_pairs(self_portrait)
    pairs = identity_corpus.mix_with_replay(id_pairs, cmd_pairs, command_ratio=command_ratio)
    if not pairs:
        return {"kept": False, "reason": "no identity pairs to train on"}

    hash_before = base_integrity_hash(base_dir)
    ts = time.strftime("%Y%m%d_%H%M%S")
    out_dir = os.path.join(out_root, f"identity_{ts}")
    train_fn(base_dir, pairs, out_dir, hp or default_hp())
    _release_vram()
    hash_after = base_integrity_hash(base_dir)
    if hash_before and hash_after and hash_before != hash_after:
        _rmtree(out_dir)
        raise BaseIntegrityError(
            "BASE MODEL CHANGED during identity training -- hard abort. "
            f"before={hash_before[:12]} after={hash_after[:12]}")

    cmd_verdict = adapter_eval.gate(eval_cmd_base_fn(), eval_cmd_cand_fn(out_dir))
    _release_vram()
    id_verdict = identity_eval.gate_identity(eval_id_base_fn(), eval_id_cand_fn(out_dir))
    passed = bool(cmd_verdict["passed"] and id_verdict["passed"])
    verdict = {"passed": passed, "command_gate": cmd_verdict, "identity_gate": id_verdict}

    # Item-3: dual gate still required; auto-promote only when BOTH pass.
    _disp = _should_trust(signed_off=signed_off, pending_ok=pending_ok,
                          gate_passed=passed)
    if _disp == "trusted":
        AdapterLedger(ledger_path).record({
            "kept": True, "signed_off": True,
            "promoted": bool(_auto_promote_enabled() and not signed_off),
            "auto_promoted": bool(_auto_promote_enabled() and not signed_off),
            "category": "identity", "adapter": out_dir,
            "n_pairs": len(pairs), "verdict": verdict})
        return {"kept": True, "adapter": out_dir, "verdict": verdict,
                "n_pairs": len(pairs), "auto_promoted": bool(
                    _auto_promote_enabled() and not signed_off)}
    if _disp == "pending":
        AdapterLedger(ledger_path).record_pending(
            out_dir, category="identity", verdict=verdict, n_pairs=len(pairs))
        return {"kept": False, "pending": True, "adapter": out_dir,
                "verdict": verdict, "n_pairs": len(pairs)}
    _rmtree(out_dir)
    reason = ("command gate rejected" if not cmd_verdict["passed"]
              else "identity gate rejected" if not id_verdict["passed"]
              else "gates passed but not signed off")
    AdapterLedger(ledger_path).record({
        "kept": False, "category": "identity", "reason": reason,
        "n_pairs": len(pairs), "verdict": verdict})
    return {"kept": False, "adapter": None, "verdict": verdict, "reason": reason,
            "n_pairs": len(pairs)}


# ------------------------------------------------------------------ P5.3 entry point
def _encode_generation_input(
    tokenizer: Any,
    prompt: Optional[str],
    *,
    system_prompt: Optional[str] = None,
    tools: Optional[list] = None,
    messages: Optional[List[Dict[str, Any]]] = None,
    max_context_tokens: int = 1024,
) -> Any:
    """Encode a prompt or an exact native tool conversation for generation.

    An ordered message history must never fall back to a flat user prompt or
    silently lose an early receipt through truncation: either would invalidate
    the held-out next-call evaluation.
    """
    if type(max_context_tokens) is not int or not 1 <= max_context_tokens <= 8192:
        raise ValueError("max_context_tokens must be an integer from 1 to 8192")
    if messages is not None:
        if prompt is not None or system_prompt is not None:
            raise ValueError("messages cannot be combined with prompt or system_prompt")
        if not isinstance(messages, list) or not messages or not all(
            isinstance(message, dict) for message in messages
        ):
            raise ValueError("messages must be a nonempty ordered list of chat messages")
        if not getattr(tokenizer, "chat_template", None):
            raise TrainingUnavailable("native chat template required for message history")
        try:
            encoded = tokenizer.apply_chat_template(
                messages,
                tokenize=True,
                add_generation_prompt=True,
                return_tensors="pt",
                return_dict=True,
                truncation=False,
                **({"tools": tools} if tools else {}),
            )
        except Exception as exc:
            raise TrainingUnavailable(
                f"native message rendering failed: {type(exc).__name__}: {exc}"
            ) from exc
        if encoded["input_ids"].shape[1] > max_context_tokens:
            raise TrainingUnavailable(
                f"native message history exceeds {max_context_tokens}-token evaluation context")
        return encoded

    if prompt is None:
        raise ValueError("prompt or messages is required")
    if getattr(tokenizer, "chat_template", None):
        try:
            chat = ([] if system_prompt is None else [
                {"role": "system", "content": system_prompt}])
            chat.append({"role": "user", "content": prompt})
            return tokenizer.apply_chat_template(
                chat,
                tokenize=True,
                add_generation_prompt=True,
                return_tensors="pt",
                return_dict=True,
                truncation=True,
                max_length=max_context_tokens,
                **({"tools": tools} if tools else {}),
            )
        except Exception:
            pass
    return tokenizer(prompt, return_tensors="pt", truncation=True,
                     max_length=max_context_tokens)


def _build_model_generate(base_dir: str, adapter_dir: Optional[str] = None):
    """Return a base or adapter-backed generator.

    The returned callable accepts either a flat prompt (legacy probes) or
    ``messages=`` plus ``tools=`` (native multi-turn tool evaluation). GPU-side;
    raises TrainingUnavailable where torch/transformers/peft are absent.
    """
    try:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
    except Exception as _e:  # noqa: BLE001
        raise TrainingUnavailable(f"generation deps missing: {_e}")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = torch.bfloat16 if device == "cuda" else torch.float32
    _use_4bit = (device == "cuda") and os.environ.get("ASTRA_LORA_4BIT", "1") == "1"
    # Same rule as training: the gate loads the same base, so it hits the same
    # wall. Fixing only the trainer would move the failure to the gate.
    _prequant = _declared_quantization(base_dir)
    if _prequant and _use_4bit:
        _use_4bit = False
    tok = _load_tok(base_dir)
    if _use_4bit:
        from transformers import BitsAndBytesConfig
        _bnb = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                  bnb_4bit_compute_dtype=torch.bfloat16,
                                  bnb_4bit_use_double_quant=True)
        model, _ = _load_base_model(
            base_dir, quantization_config=_bnb, device_map={"": 0})
    elif _prequant:
        model, _ = _load_base_model(
            base_dir, device_map={"": 0} if device == "cuda" else None)
    else:
        model, _ = _load_base_model(base_dir, torch_dtype=dtype)
        model = model.to(device)
    if adapter_dir:
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, adapter_dir)
    model.eval()

    def _gen(prompt: Optional[str] = None, *, system_prompt: Optional[str] = None,
              tools: Optional[list] = None,
              messages: Optional[List[Dict[str, Any]]] = None,
              max_context_tokens: int = 1024,
              max_new_tokens: Optional[int] = None) -> str:
        _hr = _heat()   # ASTRA_TRAIN_HEAT_REST: the gate's generations rest on heat too
        if _hr is not None:
            _hr.wait_if_hot("gate generation")
        # The native template is tokenized directly to avoid a second BOS on
        # Ministral. Ordered tool history is never flattened or truncated.
        enc = _encode_generation_input(
            tok, prompt, system_prompt=system_prompt, tools=tools,
            messages=messages, max_context_tokens=max_context_tokens)
        # device_map 4-bit models: move inputs to model device
        try:
            _dev = next(model.parameters()).device
            enc = {k: v.to(_dev) for k, v in enc.items()}
        except Exception:
            enc = enc.to(device) if hasattr(enc, "to") else enc
        native_stop = None
        if tools:
            from local_runtime import NativeToolStop
            from transformers import StoppingCriteriaList
            native_stop = NativeToolStop(tok, enc["input_ids"].shape[1], tools)
        budget = (512 if tools else 128) if max_new_tokens is None else max_new_tokens
        if type(budget) is not int or not 1 <= budget <= 1200:
            raise ValueError("max_new_tokens must be an integer from 1 to 1200")
        with torch.no_grad():
            out = model.generate(
                **enc, max_new_tokens=budget, do_sample=False,
                pad_token_id=(tok.pad_token_id or tok.eos_token_id),
                **({"stopping_criteria": StoppingCriteriaList([native_stop])} if native_stop else {}),
            )
        _in_len = enc["input_ids"].shape[1]
        if native_stop is not None and native_stop.text is not None:
            return native_stop.text
        return tok.decode(out[0][_in_len:], skip_special_tokens=not bool(tools))
    return _gen


def _categories_for_host(which: str) -> List[str]:
    """Which adapter categories a host actually attaches at boot.

    Read from the same environment variables the loaders read, so the trainer
    cannot drift away from what gets loaded -- that drift is exactly why the
    architect never had an adapter.
    """
    if which == "architect":
        raw = os.environ.get("ASTRA_ARCHITECT_ADAPTER_CATEGORY", "command_emission")
    else:
        raw = os.environ.get("ASTRA_ADAPTER_CATEGORY", "command_emission,identity")
    return [c.strip() for c in raw.split(",") if c.strip()]


def resolve_training_bases(explicit: Optional[str] = None,
                           category: Optional[str] = None) -> List[str]:
    """Local bases that load adapters, in attach order.

    The architect (ASTRA_ARCHITECT_MODEL_PATH) and the repeng/direct model
    (ASTRA_REPENG_MODEL_PATH) are different models doing different jobs -- the
    architect emits commands, the 1.5B carries the RepE control vectors that
    steering_engine Layer 2 needs a real HuggingFace model for. Both attach
    adapters through latest_trusted_for_base, and a LoRA is only valid for the
    base it was fitted to, so both need their own.

    With a category, only the bases that actually attach that category are
    returned: command_emission is loaded by both, identity by the 1.5B alone
    unless ASTRA_ARCHITECT_ADAPTER_CATEGORY says otherwise. Without one, every
    adapter-loading base is returned.

    Only directories that exist are returned, so a missing model is skipped
    rather than costing the base that IS present its adapter.
    """
    if explicit:
        return [os.path.abspath(explicit)]
    found: List[str] = []
    if category is None or category in _categories_for_host("architect"):
        try:
            found.append(resolve_architect_base_dir())
        except Exception as _abe:  # noqa: BLE001
            print(f"[adapter_train] architect base unavailable: {_abe}", flush=True)
    elif category is not None:
        print(f"[adapter_train] architect does not attach {category!r} "
              f"(ASTRA_ARCHITECT_ADAPTER_CATEGORY) - not training it there",
              flush=True)
    _rp = (os.environ.get("ASTRA_REPENG_MODEL_PATH") or "").strip()
    if category is not None and category not in _categories_for_host("repeng"):
        _rp = ""
    if _rp and os.path.isdir(_rp):
        found.append(os.path.abspath(_rp))
    elif _rp:
        print(f"[adapter_train] repeng base not on disk: {_rp!r}", flush=True)
    seen = set()
    uniq: List[str] = []
    for p in found:
        k = os.path.normcase(os.path.abspath(p))
        if k not in seen:
            seen.add(k)
            uniq.append(p)
    return uniq


def _fan_out_bases(trainer: Callable[..., Dict[str, Any]], *,
                   out_root: str, category: Optional[str] = None,
                   **kw) -> Dict[str, Any]:
    """Run one trainer once per hosting base, each into its own out_root.

    Keeps the single-base result keys the callers already read (kept, pending,
    adapter, reason) so app.py's sleep-train log and train_persona's exit code
    keep working, and adds `bases` with the per-base detail.
    """
    bases = resolve_training_bases(category=category)
    if not bases:
        return {"kept": False, "pending": False, "bases": {},
                "reason": ("no local base on disk loads {} -- check "
                           "ASTRA_ARCHITECT_MODEL_PATH / ASTRA_REPENG_MODEL_PATH "
                           "point at real directories".format(
                               repr(category) if category else "adapters"))}
    results: Dict[str, Any] = {}
    for _b in bases:
        _leaf = os.path.basename(_b.rstrip("\\/")) or "base"
        try:
            results[_b] = trainer(base_dir=_b,
                                  out_root=os.path.join(out_root, _leaf), **kw)
        except Exception as _te:  # noqa: BLE001
            # One base failing must not cost the other its adapter.
            print("[adapter_train] {} failed for base {}: {}: {}".format(
                getattr(trainer, "__name__", "trainer"), _leaf,
                type(_te).__name__, _te), flush=True)
            results[_b] = {"kept": False, "reason": "{}: {}".format(
                type(_te).__name__, _te)}

    def _why(r):
        return r.get("reason") or ("kept" if r.get("kept")
                                   else "pending" if r.get("pending")
                                   else "not kept")

    return {
        "kept": any(bool(r.get("kept")) for r in results.values()),
        "pending": any(bool(r.get("pending")) for r in results.values()),
        "adapter": next((r.get("adapter") for r in results.values()
                         if r.get("kept")), None),
        "bases": results,
        "reason": "; ".join("{}: {}".format(os.path.basename(b), _why(r))
                            for b, r in results.items()),
    }


def train_command_emission_adapter(*, base_dir: Optional[str] = None,
                                   corpus_path: Optional[str] = None,
                                   out_root: str = "adapters",
                                   ledger_path: str = "adapter_ledger.json",
                                   signed_off: bool = False,
                                   pending_ok: bool = False,
                                   embed_fn: Optional[Callable[[str], Any]] = None,
                                   limit: Optional[int] = None) -> Dict[str, Any]:
    """P5.3: train the FIRST real adapter -- the command-emission skill -- from
    the harvested corpus, gate it against the base, and keep only if it passes
    AND is signed off. Runs on Jasper's CUDA box (needs `pip install peft`)."""
    if base_dir is None:
        # No base named -> train one adapter per base that loads them. A LoRA
        # is only valid for the base it was fitted to, and both the architect
        # and the 1.5B attach command_emission.
        return _fan_out_bases(
            train_command_emission_adapter, out_root=out_root,
            category="command_emission",
            corpus_path=corpus_path, ledger_path=ledger_path,
            signed_off=signed_off, pending_ok=pending_ok,
            embed_fn=embed_fn, limit=limit)
    corpus_path = corpus_path or os.environ.get("ASTRA_CORPUS_PATH", "training_corpus.jsonl")
    probes = adapter_eval.load_probes()
    _require_eval_probes(probes)
    if embed_fn is None:
        embed_fn = _local_persona_embedder()

    def eval_base_fn() -> adapter_eval.Scorecard:
        gen = _build_model_generate(base_dir, None)
        return adapter_eval.evaluate(gen, probes, embed_fn=embed_fn, label="base")

    def eval_candidate_fn(adapter_dir: str) -> adapter_eval.Scorecard:
        gen = _build_model_generate(base_dir, adapter_dir)
        return adapter_eval.evaluate(gen, probes, embed_fn=embed_fn, label="adapter")

    return run_adapter_cycle(
        base_dir, corpus_path, out_root,
        train_fn=train_adapter, eval_base_fn=eval_base_fn,
        eval_candidate_fn=eval_candidate_fn, ledger_path=ledger_path,
        category="command_emission", signed_off=signed_off,
        pending_ok=pending_ok, limit=limit)


def train_identity_adapter(*, base_dir: Optional[str] = None,
                           corpus_path: Optional[str] = None,
                           out_root: str = "adapters",
                           ledger_path: str = "adapter_ledger.json",
                           signed_off: bool = False,
                           pending_ok: bool = False,
                           self_portrait: Optional[Dict[str, Any]] = None,
                           command_ratio: float = 2.0,
                           limit: Optional[int] = None) -> Dict[str, Any]:
    """P6: train the IDENTITY adapter (FRAME + portrait + command replay).

    Dual gate: command-format must not regress (adapter_eval) AND self-honesty
    must hold (identity_eval). Uses the same base model as command_emission
    (ASTRA_REPENG_MODEL_PATH / 1.5B) so the REPLAY pairs stay in-distribution.
    Category in the ledger is ``identity`` — boot must load it *in addition*
    to command_emission (see direct_model dual attach), not instead of it.
    """
    if base_dir is None:
        # Same reasoning as command_emission: direct_model loads identity on
        # the 1.5B, and the architect should not be left without the
        # self-model pairs either. One adapter per base.
        return _fan_out_bases(
            train_identity_adapter, out_root=out_root,
            category="identity",
            corpus_path=corpus_path, ledger_path=ledger_path,
            signed_off=signed_off, pending_ok=pending_ok,
            self_portrait=self_portrait, command_ratio=command_ratio,
            limit=limit)
    corpus_path = corpus_path or os.environ.get("ASTRA_CORPUS_PATH", "training_corpus.jsonl")
    if self_portrait is None:
        try:
            from pathlib import Path as _P
            # Prefer mirror if available (settled traits only used inside corpus)
            _mirror_path = _P(__file__).resolve().parent.parent / "mirror_state.json"
            if _mirror_path.is_file():
                import json as _json
                self_portrait = _json.loads(
                    _mirror_path.read_text(encoding="utf-8", errors="replace"))
        except Exception:  # noqa: BLE001
            self_portrait = None
    cmd_probes = adapter_eval.load_probes()
    _require_eval_probes(cmd_probes)
    persona_embed_fn = _local_persona_embedder()

    def eval_cmd_base_fn() -> adapter_eval.Scorecard:
        gen = _build_model_generate(base_dir, None)
        return adapter_eval.evaluate(
            gen, cmd_probes, embed_fn=persona_embed_fn, label="base")

    def eval_cmd_cand_fn(adapter_dir: str) -> adapter_eval.Scorecard:
        gen = _build_model_generate(base_dir, adapter_dir)
        return adapter_eval.evaluate(
            gen, cmd_probes, embed_fn=persona_embed_fn, label="adapter")

    def eval_id_base_fn() -> Dict[str, Any]:
        gen = _build_model_generate(base_dir, None)
        return identity_eval.evaluate_identity(gen)

    def eval_id_cand_fn(adapter_dir: str) -> Dict[str, Any]:
        gen = _build_model_generate(base_dir, adapter_dir)
        return identity_eval.evaluate_identity(gen)

    return run_identity_cycle(
        base_dir, corpus_path, out_root,
        train_fn=train_adapter,
        eval_cmd_base_fn=eval_cmd_base_fn,
        eval_cmd_cand_fn=eval_cmd_cand_fn,
        eval_id_base_fn=eval_id_base_fn,
        eval_id_cand_fn=eval_id_cand_fn,
        ledger_path=ledger_path,
        self_portrait=self_portrait,
        command_ratio=command_ratio,
        signed_off=signed_off,
        pending_ok=pending_ok,
        limit=limit,
    )


# ------------------------------------------------------------------ P5.4 sleep-triggered proposal handshake
def resolve_architect_base_dir(explicit: Optional[str] = None) -> str:
    """Resolve the local architect model dir for --base-architect.

    Order:
      1. explicit path if given
      2. ASTRA_ARCHITECT_MODEL_PATH
      3. <repo>/models/ministral-3-3b  (the architect since 2026-08-30)
      4. <repo>/models/qwen2.5-coder-7b and -instruct (previous architect)
    Raises FileNotFoundError if nothing exists.
    """
    if explicit:
        if os.path.isdir(explicit):
            return os.path.abspath(explicit)
        raise FileNotFoundError(
            f"Architect base path does not exist: {explicit!r}"
        )
    cands: List[str] = []
    env = os.environ.get("ASTRA_ARCHITECT_MODEL_PATH", "").strip()
    if env:
        cands.append(env)
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)  # tools/ -> repo root
    # ADVICE_FOR_GROK_MINISTRAL_UNBLOCK: HF base for Architect LoRA.
    # ministral-3-3b first since 2026-08-30 -- it is the architect now.
    # bf16 first: the FP8 download cannot be fine-tuned, so a tree that has
    # both should train against the copy that works.
    cands.append(os.path.join(root, "models", "ministral-3-3b-bf16"))
    cands.append(os.path.join(root, "models", "ministral-3-3b"))
    cands.append(os.path.join(root, "models", "Ministral-3-3B-Instruct-2512"))
    cands.append(os.path.join(root, "models", "ministral-3-8b-reasoning"))
    cands.append(os.path.join(root, "models", "qwen2.5-coder-7b"))
    cands.append(os.path.join(root, "models", "qwen2.5-coder-7b-instruct"))
    for p in cands:
        if p and os.path.isdir(p):
            return os.path.abspath(p)
    raise FileNotFoundError(
        "Architect base model not found. Set ASTRA_ARCHITECT_MODEL_PATH or pass "
        "--base-architect PATH. Tried: " + "; ".join(cands)
    )


def curated_pair_count(corpus_path: Optional[str] = None) -> int:
    """How many curated (trainable) pairs the corpus holds right now."""
    corpus_path = corpus_path or os.environ.get("ASTRA_CORPUS_PATH", "training_corpus.jsonl")
    try:
        return len(load_corpus(corpus_path))
    except Exception as _e:  # noqa: BLE001
        return 0


def note_sleep_training_request(*, corpus_path: Optional[str] = None,
                                request_path: str = adapter_ledger_io.DEFAULT_REQUEST,
                                watermark_path: str = adapter_ledger_io.DEFAULT_WATERMARK,
                                min_new: Optional[int] = None) -> Dict[str, Any]:
    """Called at chosen sleep. If self-training is enabled and the corpus grew by
    >= min_new curated pairs since the last watermark, drop a cheap request marker
    so a later `--propose` run trains+gates when the box is free. Trains NOTHING
    here -- no memory or wake-latency cost. Never raises."""
    try:
        if os.environ.get("ASTRA_ADAPTER_SLEEP_TRAIN", "0") != "1":
            return {"requested": False, "reason": "ASTRA_ADAPTER_SLEEP_TRAIN != 1"}
        if min_new is None:
            min_new = int(os.environ.get("ASTRA_ADAPTER_SLEEP_MIN_NEW", "50"))
        count = curated_pair_count(corpus_path)
        base = adapter_ledger_io.read_watermark(watermark_path)
        grown = count - base
        if grown < min_new:
            return {"requested": False, "reason": f"grown {grown} < min_new {min_new}",
                    "corpus_count": count, "watermark": base}
        adapter_ledger_io.write_json(request_path, {
            "requested_ts": round(time.time(), 3), "corpus_count": count,
            "watermark": base, "grown": grown, "min_new": min_new})
        return {"requested": True, "corpus_count": count, "watermark": base, "grown": grown}
    except Exception as _e:  # noqa: BLE001
        return {"requested": False, "reason": f"suppressed: {_e}"}


def process_training_request(*, base_dir: Optional[str] = None,
                              corpus_path: Optional[str] = None,
                              out_root: str = "adapters",
                              ledger_path: str = adapter_ledger_io.DEFAULT_LEDGER,
                              request_path: str = adapter_ledger_io.DEFAULT_REQUEST,
                              watermark_path: str = adapter_ledger_io.DEFAULT_WATERMARK,
                              force: bool = False,
                              identity: bool = False,
                              limit: Optional[int] = None) -> Dict[str, Any]:
    """Item-3: consume a sleep-train request (or force) and run train+gate.

    - Enables ASTRA_ADAPTER_TRAINING for this process.
    - Command_emission by default; dual-gate identity if identity=True.
    - Auto-promotes when ASTRA_ADAPTER_AUTO_PROMOTE=1 and gate(s) pass.
    - Updates watermark and clears request marker on any completed attempt.
    Never raises; returns a status dict.
    """
    try:
        req = adapter_ledger_io.read_json(request_path)
        if not force and not req:
            return {"ran": False, "reason": "no adapter_train_request.json"}
        os.environ["ASTRA_ADAPTER_TRAINING"] = "1"
        if identity:
            result = train_identity_adapter(
                base_dir=base_dir, corpus_path=corpus_path, out_root=out_root,
                ledger_path=ledger_path, signed_off=False, pending_ok=True,
                limit=limit)
        else:
            result = train_command_emission_adapter(
                base_dir=base_dir, corpus_path=corpus_path, out_root=out_root,
                ledger_path=ledger_path, signed_off=False, pending_ok=True,
                limit=limit)
        try:
            adapter_ledger_io.write_watermark(
                curated_pair_count(corpus_path), path=watermark_path)
        except Exception:  # noqa: BLE001
            pass
        adapter_ledger_io.clear_file(request_path)
        result = dict(result)
        result["ran"] = True
        return result
    except Exception as e:  # noqa: BLE001
        return {"ran": False, "reason": f"{type(e).__name__}: {e}"}


# ------------------------------------------------------------------ sleep train (ASTRA_SLEEP_TRAIN_REAL)
# run_astra.bat :sleep_train runs `python -m tools.adapter_train --sleep-train --night-sec N` after an exit-42
# chosen sleep when ASTRA_SLEEP_TRAIN_REAL=1 (Wren, 27 Oct 2026). Steps, each logged (the bat appends this
# process's output to logs\sleep_train.log):
#   1. stop her model server the way a final shutdown does (model_server.stop: taskkill /T /F on the pid in
#      C:\Astra\llama.cpp\server-state.json, state file removed; app.py starts it fresh on the next boot);
#   2. wait for the card: nvidia-smi memory.used <= ASTRA_SLEEP_TRAIN_GPU_FREE_MIB (1500) on two reads in a row,
#      polled every 5 s for up to 10 min; not free -> nothing trains this night;
#   3. if the 25 Oct measuring test (sleeptrain_measure\measure.py) is already on the card, wait for it to end;
#   4. count curated pairs against the watermark; any new pair (>= 1) -> process_training_request(force=True),
#      heat rest on (ASTRA_TRAIN_HEAT_REST=1); none -> nothing trains;
#   5. write logs\sleep_train_night_left.txt = the night's seconds still to run (>= 30), which the bat waits
#      instead of the whole night, so training time is taken out of the night rather than added to it.
# While this process runs, the measuring test's own pre-check ("no tools.adapter_train running") keeps it off
# the card; it can start after this ends if enough of the night is left.
def _london(ts: Optional[float] = None) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S %Z", time.localtime(time.time() if ts is None else ts))


def _measure_running() -> bool:
    try:
        import psutil  # noqa: PLC0415
        for p in psutil.process_iter(["name", "cmdline"]):
            try:
                cmd = " ".join(p.info.get("cmdline") or []).lower()
            except Exception:  # noqa: BLE001
                continue
            if "sleeptrain_measure" in cmd and "measure.py" in cmd:
                return True
    except Exception:  # noqa: BLE001
        return False
    return False


def _stop_model_server() -> str:
    try:
        import model_server  # noqa: PLC0415
        st = model_server._read_state()
        if not st.get("pid"):
            return "no model server recorded (server-state.json has no pid)"
        model_server.stop("chosen sleep: card lent to sleep training")
        return "stopped llama-server pid %s" % st.get("pid")
    except Exception as e:  # noqa: BLE001
        return "model server stop failed: %s: %s" % (type(e).__name__, e)


def sleep_train(night_sec: float, *, stop_server: Callable[[], str] = _stop_model_server,
                gpu_used: Callable[[], Optional[float]] = _gpu_used_mib,
                measure_running: Callable[[], bool] = _measure_running,
                train: Optional[Callable[[], Dict[str, Any]]] = None,
                count: Optional[Callable[[], int]] = None,
                watermark: Optional[Callable[[], int]] = None,
                sleep: Callable[[float], None] = time.sleep, now: Callable[[], float] = time.time,
                say: Callable[[str], None] = None,
                night_left_path: str = os.path.join("logs", "sleep_train_night_left.txt")) -> Dict[str, Any]:
    say = say or (lambda m: print(m, flush=True))
    t0 = now()
    try:
        night_sec = max(0.0, float(night_sec))
    except (TypeError, ValueError):
        night_sec = 0.0
    out: Dict[str, Any] = {"started": _london(t0), "night_sec": night_sec, "trained": False}
    say("[sleep_train] %s: chosen sleep, night of %ds; training while she is down" % (_london(t0), int(night_sec)))
    os.environ["ASTRA_TRAIN_HEAT_REST"] = "1"
    os.environ["ASTRA_ADAPTER_TRAINING"] = "1"
    try:
        out["server"] = stop_server()
        say("[sleep_train] " + out["server"])
        free_mib = float(os.environ.get("ASTRA_SLEEP_TRAIN_GPU_FREE_MIB", "1500"))
        ok_reads, waited, used = 0, 0.0, None
        while waited <= 600.0:
            used = gpu_used()
            ok_reads = ok_reads + 1 if (used is not None and used <= free_mib) else 0
            if ok_reads >= 2:
                break
            sleep(5.0)
            waited += 5.0
        out["gpu_used_mib"] = used
        if ok_reads < 2:
            out["why"] = "card not free after %.0fs (memory.used %s MiB > %.0f)" % (waited, used, free_mib)
            say("[sleep_train] " + out["why"] + "; nothing trains this night")
            return out
        say("[sleep_train] card free: %s MiB used" % used)
        while measure_running() and (now() - t0) < night_sec:
            say("[sleep_train] the sleep-train measuring test is on the card; waiting for it to end")
            sleep(30.0)
        if measure_running():
            out["why"] = "the measuring test was still running at the end of the night"
            say("[sleep_train] " + out["why"] + "; nothing trains this night")
            return out
        n = (count or curated_pair_count)()
        w = (watermark or (lambda: adapter_ledger_io.read_watermark()))()
        out.update(curated_pairs=n, watermark=w, new_pairs=n - w)
        say("[sleep_train] curated pairs now %d; watermark %d; new since the last training %d" % (n, w, n - w))
        if n - w < 1:
            out["why"] = "no new curated pairs"
            say("[sleep_train] no new curated pairs; nothing trains this night")
            return out
        res = (train or (lambda: process_training_request(force=True)))()
        out["trained"] = bool(res.get("ran"))
        out["result"] = {k: res.get(k) for k in ("ran", "kept", "pending", "adapter", "reason")}
        heat = _HEAT.get("rest")
        out["heat_rests"] = len(heat.rests) if heat is not None else 0
        say("[sleep_train] result: %s" % json.dumps(out["result"], default=str))
        return out
    finally:
        left = max(30, int(night_sec - (now() - t0)))
        out["night_left_sec"] = left
        out["ended"] = _london(now())
        try:
            os.makedirs(os.path.dirname(night_left_path) or ".", exist_ok=True)
            with open(night_left_path, "w", encoding="ascii") as fh:
                fh.write(str(left))
        except OSError as e:
            say("[sleep_train] could not write %s: %s" % (night_left_path, e))
        say("[sleep_train] %s: done after %.0f min; %ds of the night left" % (out["ended"], (now() - t0) / 60.0,
                                                                              left))


def cuda_runtime_info() -> Dict[str, Any]:
    """Report which torch this interpreter has and whether CUDA works.

    Common failure: system Python has torch+cpu while .venv has torch+cu124.
    Always run adapter training with: .venv\\Scripts\\python.exe -m tools.adapter_train
    """
    import sys as _sys
    info: Dict[str, Any] = {
        "python": _sys.executable,
        "torch_version": None,
        "cuda_available": False,
        "cuda_built": None,
        "device_name": None,
        "vram_gb": None,
        "hint": None,
    }
    try:
        import torch
        info["torch_version"] = str(getattr(torch, "__version__", "?"))
        info["cuda_built"] = str(getattr(torch.version, "cuda", None))
        info["cuda_available"] = bool(torch.cuda.is_available())
        if info["cuda_available"]:
            info["device_name"] = torch.cuda.get_device_name(0)
            try:
                info["vram_gb"] = round(
                    torch.cuda.get_device_properties(0).total_memory / 1e9, 2)
            except Exception:
                info["vram_gb"] = None
        else:
            ver = info["torch_version"] or ""
            if "+cpu" in ver or info["cuda_built"] in (None, "None"):
                info["hint"] = (
                    "This interpreter has a CPU-only torch. Use the project venv: "
                    ".venv\\Scripts\\python.exe -m tools.adapter_train --status"
                )
            else:
                info["hint"] = (
                    "torch is CUDA-built but cuda.is_available() is False. "
                    "Check NVIDIA driver / reboot / close other GPU apps."
                )
    except Exception as e:
        info["hint"] = f"torch not importable: {type(e).__name__}: {e}"
    return info


def adapter_status(*, ledger_path: str = adapter_ledger_io.DEFAULT_LEDGER,
                   load_env: bool = True) -> Dict[str, Any]:
    """Boot-friendly status of trusted/pending adapters (stdlib, no torch)."""
    try:
        import config as _cfg  # seeds feature-flag defaults into os.environ
        _ = _cfg  # noqa: F841
    except Exception as _e:
        print(f"[adapter_train.py] suppressed: {_e}", flush=True)
    led = AdapterLedger(ledger_path)
    cmd = led.latest_trusted("command_emission")
    ident = led.latest_trusted("identity")
    pend_cmd = led.latest_pending("command_emission")
    pend_id = led.latest_pending("identity")
    load_on = os.environ.get("ASTRA_ADAPTER_LOAD", "1") == "1"
    torch_info = cuda_runtime_info()
    # Host-matched picks (what each path will actually load)
    repeng_base = os.environ.get("ASTRA_REPENG_MODEL_PATH", "")
    arch_base = os.environ.get("ASTRA_ARCHITECT_MODEL_PATH", "")
    if not arch_base:
        try:
            arch_base = resolve_architect_base_dir()
        except Exception:
            arch_base = ""
    if not repeng_base:
        repeng_base = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "models", "qwen2.5-1.5b",
        )
    cmd_for_1p5 = led.latest_trusted_for_base(repeng_base, "command_emission")
    cmd_for_7b = led.latest_trusted_for_base(arch_base, "command_emission") if arch_base else None
    id_for_1p5 = led.latest_trusted_for_base(repeng_base, "identity")
    return {
        "ASTRA_ADAPTER_LOAD": load_on,
        "ASTRA_ADAPTER_AUTO_PROMOTE": _auto_promote_enabled(),
        "trusted_command_emission": cmd,
        "trusted_identity": ident,
        "trusted_command_emission_for_1.5b_repeng": cmd_for_1p5,
        "trusted_command_emission_for_7b_architect": cmd_for_7b,
        "trusted_identity_for_1.5b_repeng": id_for_1p5,
        "pending_command_emission": pend_cmd,
        "pending_identity": pend_id,
        "will_load_at_boot": bool(
            load_on and (cmd_for_1p5 or cmd_for_7b or id_for_1p5 or ident)
        ),
        "torch": torch_info,
    }


if __name__ == "__main__":  # pragma: no cover - GPU-side manual run
    import argparse
    ap = argparse.ArgumentParser(description="P5.3/P5.4 train / propose / promote the command-emission LoRA adapter")
    ap.add_argument("--base", default=None, help="base model dir (default: ASTRA_REPENG_MODEL_PATH)")
    ap.add_argument(
        "--base-architect",
        nargs="?",
        const="",
        default=None,
        metavar="PATH",
        help=(
            "Train on the local architect (ministral-3-3b since 2026-08-30). "
            "Optional PATH; else ASTRA_ARCHITECT_MODEL_PATH or "
            "models/ministral-3-3b. Use this so the LoRA loads on "
            "ARCHITECT_LOCAL (an adapter only attaches to its own base)."
        ),
    )
    ap.add_argument("--corpus", default=None, help="training_corpus.jsonl path")
    ap.add_argument("--out", default="adapters")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--ledger", default=adapter_ledger_io.DEFAULT_LEDGER)
    ap.add_argument("--sign-off", action="store_true",
                    help="commit the adapter if the behavioural gate PASSES")
    ap.add_argument("--propose", action="store_true",
                    help="P5.4: train+gate and record a PENDING proposal (kept on disk, NOT loaded) "
                         "for later hand-promotion; the sleep path writes the request that cues this")
    ap.add_argument("--promote", metavar="ADAPTER_DIR", default=None,
                    help="P5.4 human sign-off: flip a pending adapter dir to TRUSTED")
    ap.add_argument("--approve-latest", action="store_true",
                    help="P5.4: promote the newest pending adapter to TRUSTED")
    ap.add_argument("--identity", action="store_true",
                    help="P6: train identity adapter (dual gate: command + honesty)")
    ap.add_argument("--auto", action="store_true",
                    help="Item-3: process sleep request (or force train), gate, "
                         "auto-promote if ASTRA_ADAPTER_AUTO_PROMOTE=1")
    ap.add_argument("--force-train", action="store_true",
                    help="With --auto: train even if no request marker")
    ap.add_argument("--status", action="store_true",
                    help="Print adapter trust/load status and exit")
    ap.add_argument("--sleep-train", action="store_true",
                    help="run_astra.bat after a chosen sleep (ASTRA_SLEEP_TRAIN_REAL=1): stop the model "
                         "server, wait for the card, train on any new curated pairs with heat rest on")
    ap.add_argument("--night-sec", type=float, default=0.0,
                    help="--sleep-train: the night's length in seconds (.wake_after_sec)")
    a = ap.parse_args()
    if a.sleep_train:
        # ASTRA_SLEEP_TRAIN_8B (bed_train_8b_pkg, Wren, 28 Oct 2026; only "1" turns it on, read from the
        # registry user environment first): the same sleep_train() with its count/watermark/train hooks pointed
        # at tools/sleep_train_8b.py (her 8B as 4-bit NF4 LoRA, the isolated run-3 route) instead of the 3B and
        # 1.5B. Off, unset or module absent: exactly the old call. On but the route fails: nothing trains.
        _hooks = {}
        try:
            from tools import sleep_train_8b as _st8  # noqa: PLC0415
        except Exception as _e:  # noqa: BLE001
            _st8 = None
            print("[sleep_train] tools/sleep_train_8b.py not loadable (%s); old route" % type(_e).__name__, flush=True)
        if _st8 is not None and _st8.on():
            try:
                _hooks = _st8.hooks(a.night_sec)
                print("[sleep_train] ASTRA_SLEEP_TRAIN_8B=1: training her 8B (tools/sleep_train_8b.py)", flush=True)
            except Exception as _e:  # noqa: BLE001
                _why = "8B route could not start (%s: %s); nothing trains this night" % (type(_e).__name__, _e)
                print("[sleep_train] " + _why, flush=True)
                _hooks = {"train": (lambda: {"ran": False, "reason": _why})}
        _r = sleep_train(a.night_sec, **_hooks)
        print(json.dumps(_r, indent=2, default=str), flush=True)
        raise SystemExit(0)

    # --base-architect wins over --base / default 1.5B repeng path
    if a.base_architect is not None:
        try:
            a.base = resolve_architect_base_dir(
                a.base_architect if a.base_architect else None
            )
        except FileNotFoundError as _e:
            print(f"[adapter_train] {_e}", flush=True)
            raise SystemExit(2)
        print(f"[adapter_train] --base-architect -> {a.base}", flush=True)
        # Tag out dir so 7B adapters are easy to spot next to 1.5B ones
        if a.out == "adapters":
            a.out = os.path.join("adapters", "architect_7b")

    if a.status:
        print(json.dumps(adapter_status(ledger_path=a.ledger), indent=2), flush=True)
        raise SystemExit(0)

    if a.auto:
        os.environ.setdefault("ASTRA_ADAPTER_TRAINING", "1")
        res = process_training_request(
            base_dir=a.base, corpus_path=a.corpus, out_root=a.out,
            ledger_path=a.ledger, force=bool(a.force_train),
            identity=bool(a.identity), limit=a.limit)
        print(json.dumps(res, indent=2, default=str), flush=True)
        if res.get("kept"):
            print("[adapter_train] TRUSTED adapter ready. "
                  "ASTRA_ADAPTER_LOAD=1 loads it on next boot.", flush=True)
        elif res.get("pending"):
            print("[adapter_train] PENDING — promote with --approve-latest "
                  "or enable ASTRA_ADAPTER_AUTO_PROMOTE=1.", flush=True)
        raise SystemExit(0 if res.get("ran") else 1)

    if a.promote or a.approve_latest:
        led = adapter_ledger_io.AdapterLedger(a.ledger)
        _cat = "identity" if a.identity else "command_emission"
        target = a.promote or led.latest_pending(_cat)
        if not target and not a.promote:
            # fall back: any pending
            target = led.latest_pending("identity") or led.latest_pending("command_emission")
            if target and "identity" in os.path.basename(str(target)).lower():
                _cat = "identity"
            elif target:
                _cat = "command_emission"
        if not target:
            print("[adapter_train] no pending adapter to promote.", flush=True)
        else:
            led.promote(target, category=_cat)
            print(f"[adapter_train] PROMOTED to trusted ({_cat}): {target}\n"
                  f"  set ASTRA_ADAPTER_LOAD=1 and restart ASTRA to load it.\n"
                  f"  Identity stacks with command_emission (dual attach).", flush=True)
        raise SystemExit(0)

    os.environ.setdefault("ASTRA_ADAPTER_TRAINING", "1")  # explicit run enables training
    try:
        if a.identity:
            result = train_identity_adapter(
                base_dir=a.base, corpus_path=a.corpus, out_root=a.out,
                ledger_path=a.ledger, signed_off=a.sign_off,
                pending_ok=a.propose or (not a.sign_off),
                limit=a.limit)
            print(json.dumps(result, indent=2, default=str))
            if result.get("pending"):
                print("[adapter_train] identity adapter PENDING — review dual gate, "
                      "then: python -m tools.adapter_train --identity --approve-latest",
                      flush=True)
            elif result.get("kept"):
                print("[adapter_train] identity adapter TRUSTED (signed off).", flush=True)
            else:
                print(f"[adapter_train] identity not kept: {result.get('reason')}",
                      flush=True)
            raise SystemExit(0 if (result.get("kept") or result.get("pending")) else 1)
        result = train_command_emission_adapter(
            base_dir=a.base, corpus_path=a.corpus, out_root=a.out,
            ledger_path=a.ledger, signed_off=a.sign_off,
            pending_ok=a.propose, limit=a.limit)
        print(json.dumps(result, indent=2))
        if a.propose:
            adapter_ledger_io.write_watermark(curated_pair_count(a.corpus))
            adapter_ledger_io.clear_file(adapter_ledger_io.DEFAULT_REQUEST)
    except SystemExit:
        raise
    except Exception as _e:  # noqa: BLE001
        import traceback
        print(f"[adapter_train] FAILED: {type(_e).__name__}: {_e}", flush=True)
        traceback.print_exc()
        raise SystemExit(1)
