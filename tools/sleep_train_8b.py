"""Bed-sleep training on her 8B by the route proven in isolated run 3 -- package bed_train_8b_pkg (Wren, 28 Oct 2026).

Switch ASTRA_SLEEP_TRAIN_8B: only "1" turns it on. It is read from the user environment in the registry
(HKCU\\Environment) first and then from this process, so setting it takes effect at her next chosen sleep without
a restart of run_astra.bat. Unset or anything else: tools.adapter_train --sleep-train runs exactly as before.

Where it plugs in: run_astra.bat :sleep_train_real -> python -m tools.adapter_train --sleep-train --night-sec N
-> sleep_train(). That function is unchanged. It still stops her llama-server (model_server.stop, as her final
shutdown does; her next boot starts it again), waits until the card is free, waits for the measuring test, counts
curated pairs and writes how much of the night is left. With the switch on, only three of its hooks change:
  count      -> her curated pairs (tools.adapter_train.load_corpus, the same source as before)
  watermark  -> this route's own watermark in the work folder (her adapter_corpus_watermark.json is not touched)
  train      -> this orchestrator, instead of process_training_request (3B bf16 + qwen2.5-1.5b)

The orchestrator imports no torch. It:
  1. freezes the pairs for this run (runs\\<id>\\pairs.jsonl) so a run that spans nights trains on fixed data;
  2. trains in a CHILD python process (python -m tools.sleep_train_8b --child): 8B bf16 loaded as 4-bit NF4 with
     pread shard reads, vision tower dropped, input embedding moved to CPU (accelerate hook removed), LoRA rank 8
     on q/k/v/o/gate/up/down, paged 8-bit AdamW lr 1e-4, packed 1024-token sequences, loss on her command only,
     heat REST (pause >= rest-at, carry on <= 80 C) from LHM GPU core, hotspot, memory junction and CPU Tctl.
     The child saves a checkpoint, frees its model (del, gc, empty_cache) and exits. Exiting is what gives the
     memory back: in run 3 the in-process free left 9 GB private and 5.6 GB reserved on the card;
  3. while the child runs, polls every 5 s: GPU hotspot >= 105 C for 30 s -> stops the child (checkpoint kept);
     app.py starting or HANDBACK -> the child stops itself, and is stopped after 90 s if it has not;
  4. only after the child has exited, and only with >= 2048 MiB of RAM available, converts the adapter to GGUF
     (llama.cpp 4413a1924 = b11580), checks every tensor name against her base GGUF, and test-loads it on a
     separate port (8099) at scale 0, checking that a default request equals the base reply;
  5. writes runs\\<id>\\result.json and latest.json. It NEVER attaches the adapter to her server.

A run that the night cuts short carries on from its checkpoint at her next chosen sleep. The watermark moves only
when a run is fully done (trained, converted, test-loaded). Nothing is written in her tree by this module.
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import importlib.util
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

SWITCH = "ASTRA_SLEEP_TRAIN_8B"
DEFAULT_WORK = r"C:\Astra\sleep_train_8b"
MEASURE_SHA = "873c3d0623ce20b63dfbd94a276ffce7d767f33d3de68f2bb122d2743d09bdbb"   # run 3, 28 Oct 2026
ROOT = Path(__file__).resolve().parent.parent
SYSTEM_MSG = "You are ASTRA."          # run 3's; keeps Mistral's 527-token default system prompt out
ANSWER_PREFIX = "FINAL COMMAND: "      # her command pairs' answer shape (adapter_train.format_training_text)
DEVICE = "cuda"                        # the box tests set "cpu"

DEFAULTS = dict(seq=1024, rank=8, lr=1e-4, rest_at=95.0, resume_at=80.0, hot_max_c=105.0, hot_sec=30.0,
                ram_min_mib=2048.0, ram_wait_s=120.0, finish_reserve_s=900.0, min_train_s=600.0,
                test_min_s=300.0, port=8099, ckpt_every=10, ce_chunk=128, poll_s=5.0, wake_grace_s=90.0)


# ----------------------------------------------------------------------------- switches
def user_env(name: str, environ=None, reg=None) -> Optional[str]:
    """HKCU\\Environment first (current even if run_astra.bat started before it was set), then this process."""
    environ = os.environ if environ is None else environ
    if reg is None:
        reg = _reg_user_env
    try:
        v = reg(name)
    except Exception:  # noqa: BLE001
        v = None
    if v is not None:
        return str(v)
    return environ.get(name)


def _reg_user_env(name: str) -> Optional[str]:
    if os.name != "nt":
        return None
    import winreg  # noqa: PLC0415
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            return str(winreg.QueryValueEx(k, name)[0])
    except OSError:
        return None


def on(**kw) -> bool:
    return (user_env(SWITCH, **kw) or "").strip() == "1"


def options(**kw) -> Dict[str, Any]:
    o = dict(DEFAULTS)
    for key, env in (("rest_at", "ASTRA_TRAIN_REST_AT"), ("resume_at", "ASTRA_TRAIN_RESUME_AT")):
        v = user_env(env, **kw)
        if v not in (None, ""):
            try:
                o[key] = float(v)
            except ValueError:
                pass
    o["resume_at"] = min(o["resume_at"], o["rest_at"])
    try:
        o["epochs"] = max(1, int(user_env("ASTRA_LORA_EPOCHS", **kw) or "1"))
    except ValueError:
        o["epochs"] = 1
    return o


def work_dir() -> Path:
    return Path(os.environ.get("ASTRA_SLEEP_TRAIN_8B_DIR") or DEFAULT_WORK)


# ----------------------------------------------------------------------------- small helpers
def gmt(ts=None) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S GMT", time.gmtime(ts if ts is not None else time.time()))


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def write_json(path, obj) -> None:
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
    def __init__(self, work: Path, echo: bool = True):
        self.path, self.echo = Path(work) / "run.log", echo
        Path(work).mkdir(parents=True, exist_ok=True)

    def __call__(self, msg: str) -> None:
        line = "[%s] [sleep_train_8b] %s" % (gmt(), msg)
        if self.echo:
            print(line, flush=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(line + "\n")


def load_measure(work: Path):
    """The run-3 measure.py copied into the work folder, loaded only if its sha256 is the proven one.
    Its HERE is the work folder, so its converter path and HANDBACK file are the work folder's."""
    path = Path(work) / "measure.py"
    got = sha256_file(path)
    if got != MEASURE_SHA:
        raise RuntimeError("measure.py sha256 %s is not the run-3 file %s" % (got, MEASURE_SHA))
    spec = importlib.util.spec_from_file_location("sleep_train_8b_measure", str(path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def cpu_reader(M) -> Callable[[], Any]:
    """The CPU reading for heat rests: LHM 'Core (Tctl/Tdie)' when LHM answers (her thermal.read_core_temp reports
    the hottest sensor it finds, which followed the GPU core in run 3); her thermal reader only as the fallback."""
    def read():
        lh = M.lhm_temps()
        if lh and lh.get("cpu") is not None:
            return float(lh["cpu"]), "LHM Core (Tctl/Tdie)"
        c, src = M.cpu_c()
        return c, "thermal.read_core_temp (LHM CPU not readable): %s" % src
    return read


# ----------------------------------------------------------------------------- data
def curated_pairs(corpus_path: Optional[str] = None) -> List[Dict[str, str]]:
    """Her curated pairs, exactly as --sleep-train counts them (adapter_train.curated_pair_count -> load_corpus)."""
    from tools import adapter_train as at  # noqa: PLC0415
    corpus_path = corpus_path or os.environ.get("ASTRA_CORPUS_PATH", "training_corpus.jsonl")
    pairs = at.load_corpus(corpus_path)
    if os.environ.get("ASTRA_EVIDENCE_TRAIN", "0").strip() == "1":
        import evidence_link as _et
        return _et.receive_sleep_pairs(pairs)
    return pairs


def _ids(x):
    if isinstance(x, dict) or hasattr(x, "keys"):
        x = x["input_ids"]
    if x and isinstance(x[0], list):
        x = x[0]
    return list(x)


def encode_pair(tok, pair, seq):
    msgs = [{"role": "system", "content": SYSTEM_MSG}, {"role": "user", "content": pair["prompt"]}]
    p = _ids(tok.apply_chat_template(msgs, tokenize=True, add_generation_prompt=True))
    full = _ids(tok.apply_chat_template(msgs + [{"role": "assistant", "content": ANSWER_PREFIX + pair["completion"]}],
                                        tokenize=True))
    if full[:len(p)] != p:
        full = p + _ids(tok(ANSWER_PREFIX + pair["completion"], add_special_tokens=False)) + [tok.eos_token_id]
    lab = [-100] * len(p) + full[len(p):]
    full, lab = full[:seq], lab[:seq]
    if os.environ.get("ASTRA_EVIDENCE_TRAIN", "0").strip() == "1":
        import evidence_link as _et
        if not _et.labelled_ids_keep_target(pair, full, lab, tok):
            return [], []
    return full, lab


def whole_rows_on() -> bool:
    return os.environ.get("ASTRA_PACK_WHOLE_ROWS", "1").strip().lower() not in ("0", "off", "false", "no")


def pack_whole_rows(examples, seq, epochs=1, min_labels=1):
    """ASTRA_PACK_WHOLE_ROWS (default on): a row is never cut at a sequence boundary, so every supervised reply is
    learned with its own prompt in front of it (trial 6 with the stream chop: 15 cuts, 3 inside a reply, 1,801 of
    9,327 label tokens trained with their prompt in the previous sequence). A row longer than seq is chopped as before."""
    out, ids, lab = [], [], []

    def flush():
        if ids and sum(1 for t in lab[1:] if t != -100) >= min_labels:
            out.append((list(ids), list(lab)))
        ids.clear()
        lab.clear()

    for _ in range(max(1, int(epochs))):
        for a, b in examples:
            if ids and len(ids) + len(a) > seq:
                flush()
            ids += a
            lab += b
            while len(ids) > seq:                      # only a row longer than seq itself
                out.append((ids[:seq], lab[:seq]))
                ids[:], lab[:] = ids[seq:], lab[seq:]
    flush()
    return out


def pack(examples, seq, epochs=1, min_labels=1):
    """All examples, `epochs` times, as one stream chopped into `seq`-token sequences (run 3's packing).
    A sequence with no command token in it is dropped (nothing to learn, and its loss has no gradient).
    ASTRA_PACK_WHOLE_ROWS=1 (default) packs whole rows instead (see pack_whole_rows); 0 = this stream chop."""
    if whole_rows_on():
        return pack_whole_rows(examples, seq, epochs, min_labels)
    ids, lab = [], []
    for _ in range(max(1, int(epochs))):
        for a, b in examples:
            ids += a
            lab += b
    out = []
    for k in range(0, len(ids), seq):
        s, l = ids[k:k + seq], lab[k:k + seq]
        if sum(1 for t in l[1:] if t != -100) >= min_labels:
            out.append((s, l))
    return out


def seqs_sha(seqs) -> str:
    h = hashlib.sha256()
    for s, l in seqs:
        h.update(json.dumps([s, l], separators=(",", ":")).encode())
    return h.hexdigest()


def plan(n_tokens: int, seq: int, epochs: int) -> int:
    return int(math.ceil(n_tokens * max(1, epochs) / float(seq)))


# ----------------------------------------------------------------------------- state
def state_path(work: Path) -> Path:
    return Path(work) / "state.json"


def read_state(work: Path) -> Dict[str, Any]:
    st = read_json(state_path(work), {}) or {}
    st.setdefault("watermark", 0)
    st.setdefault("history", [])
    return st


def unfinished(st: Dict[str, Any]) -> bool:
    r = st.get("run") or {}
    return bool(r) and r.get("phase") not in (None, "done", "abandoned")


REBASE_SWITCH = "ASTRA_SLEEP_WATERMARK_REBASE"


def rebase_on(**kw) -> bool:
    return (user_env(REBASE_SWITCH, **kw) or "").strip() == "1"


def watermark_for_sleep_train(work: Path, n: int, **kw) -> int:
    """sleep_train() trains only when count - watermark >= 1. A run left unfinished on an earlier night
    must carry on even if no pair is new, so it reports one pair short.

    ASTRA_SLEEP_WATERMARK_REBASE (ubturnlook77, Wren, 28 Nov 2026; only "1" turns it on): when the curated-pair
    count is BELOW the stored watermark and no run is unfinished, the count has been re-defined or has shrunk
    (seen in logs/sleep_train.log: 454 -> 185 -> 0 on 9-11 Nov, after the evidence-linked pair reader went live).
    The stored number is then on another scale: counting "new since" against it would hold training off until
    the new count passed the old one, although the rule is "any new pair". The watermark is lowered to the
    count, once, and the change is kept in state.json history. Off: exactly as before."""
    st = read_state(work)
    w = int(st.get("watermark") or 0)
    if n < w and not unfinished(st) and rebase_on(**kw):
        st["watermark"] = n
        st["history"] = (st.get("history") or [])[-30:] + [{"at": gmt(), "event": "watermark_rebased", "from": w, "to": n}]
        write_json(state_path(work), st)
        w = n
    return min(w, n - 1) if unfinished(st) else w


# ----------------------------------------------------------------------------- child (torch)
def child_main(run_dir: Path, work: Path, deadline: float) -> int:
    """Trains in its own process; exits when done, out of time, she wakes, HANDBACK, or it is stopped."""
    run_dir, work = Path(run_dir), Path(work)
    o = options()
    log = Log(run_dir, echo=True)
    res: Dict[str, Any] = {"pid": os.getpid(), "started": gmt(), "deadline": gmt(deadline), "options": o}
    write_json(run_dir / "child_result.json", res)
    M = load_measure(work)
    import torch  # noqa: PLC0415
    pm = opt = model = None
    loss = ids = lab = None
    heat = M.HeatRest(o["rest_at"], o["resume_at"], read_cpu=cpu_reader(M))
    sampler = M.Sampler()
    sampler.start()
    ckdir = str(run_dir / "checkpoint")
    tr: Dict[str, Any] = {"steps_done": 0, "loss": [], "sec_per_step": []}
    res["train"] = tr
    try:
        tok = M.load_tokenizer()
        pairs = [json.loads(x) for x in open(run_dir / "pairs.jsonl", encoding="utf-8") if x.strip()]
        examples = [encode_pair(tok, p, o["seq"]) for p in pairs]
        seqs = pack(examples, o["seq"], o["epochs"])
        data = {"pairs": len(pairs), "tokens": sum(len(e[0]) for e in examples), "steps_total": len(seqs),
                "label_tokens": sum(sum(1 for t in s[1] if t != -100) for s in seqs), "sha": seqs_sha(seqs),
                "seq": o["seq"], "epochs": o["epochs"]}
        old = read_json(run_dir / "data.json")
        if old and old.get("sha") != data["sha"] and os.path.isdir(ckdir):
            import shutil  # noqa: PLC0415
            shutil.rmtree(ckdir, ignore_errors=True)
            log("data changed since the checkpoint was written; starting this run again from step 0")
        write_json(run_dir / "data.json", data)
        res["data"] = data
        log("data: %d pairs, %d tokens -> %d steps of %d tokens" % (data["pairs"], data["tokens"],
                                                                    data["steps_total"], o["seq"]))
        torch.cuda.reset_peak_memory_stats()
        res["ram_before_load"] = M._ram_now()
        model = M.load_model(M.Results(str(run_dir / "load.json")))
        pm = M.add_lora(model, o["rank"])
        M._no_model_card(pm)
        import bitsandbytes as bnb  # noqa: PLC0415
        opt = bnb.optim.PagedAdamW8bit([p for p in pm.parameters() if p.requires_grad], lr=o["lr"])
        start = 0
        if os.path.isfile(os.path.join(ckdir, "train_state.json")):
            ck = M.load_ckpt(pm, opt, ckdir)
            start = int(ck.get("step", 0))
            tr.update({k: ck[k] for k in ("loss", "sec_per_step") if k in ck})
            tr["resumed_from_step"] = start
            log("resumed from step %d" % start)
        tr["steps_done"] = start

        def ckpt(why):
            M.save_ckpt(pm, opt, {"step": tr["steps_done"], "why": why, "at": gmt(), "loss": tr["loss"],
                                  "sec_per_step": tr["sec_per_step"]}, ckdir)
            tr["last_checkpoint"] = {"step": tr["steps_done"], "why": why, "at": gmt()}
            write_json(run_dir / "child_result.json", res)

        def keep_waiting():
            if M.her_app_running():
                return "she_wakes"
            if M.handback_requested():
                return "handback"
            if time.time() > deadline:
                return "out_of_time"
            return None

        yielded = None
        pm.train()
        for step in range(start, len(seqs)):
            w = keep_waiting()
            recent = tr["sec_per_step"][-3:]
            last = (sum(recent) / len(recent)) if recent else 60.0
            if w is None and time.time() + 1.5 * last > deadline:
                w = "out_of_time"
            if w:
                yielded = w
                break
            r = heat.maybe_rest(step, ckpt, keep_waiting)
            tr["heat_rests"] = len(heat.rests)
            if r != "carry_on":
                yielded = r
                break
            ids = torch.tensor([seqs[step][0]], device=DEVICE)
            lab = torch.tensor([seqs[step][1]], device=DEVICE)
            torch.cuda.synchronize()
            t0 = time.perf_counter()
            loss = M.step_loss(pm, ids, lab, o["ce_chunk"])
            loss.backward()
            opt.step()
            opt.zero_grad(set_to_none=True)
            torch.cuda.synchronize()
            dt = time.perf_counter() - t0
            tr["steps_done"] = step + 1
            tr["sec_per_step"].append(round(dt, 2))
            tr["loss"].append(round(float(loss.item()), 4))
            tr["cuda"] = M.cuda_mem()
            if (step + 1) % 10 == 0 or step + 1 == len(seqs):
                log("step %d/%d %.2fs loss %.3f" % (step + 1, len(seqs), dt, loss.item()))
            if (step + 1) % o["ckpt_every"] == 0:
                ckpt("periodic")
        if tr["steps_done"] > start or yielded:
            ckpt(yielded or "finished")
        tr["yielded"] = yielded
        tr["finished"] = tr["steps_done"] >= len(seqs)
        if tr["finished"]:
            M._no_model_card(pm)
            pm.save_pretrained(str(run_dir / "adapter"))
            res["adapter"] = str(run_dir / "adapter")
    except Exception as e:  # noqa: BLE001
        import traceback  # noqa: PLC0415
        res["error"] = "%s: %s" % (type(e).__name__, str(e)[:600])
        res["oom"] = bool(M.is_oom(e))
        res["trace"] = traceback.format_exc()[-3000:]
        log("error: " + res["error"])
    finally:
        pm = opt = model = None
        loss = ids = lab = None
        gc.collect()
        try:
            torch.cuda.empty_cache()
            res["cuda_after_free"] = M.cuda_mem()
        except Exception:  # noqa: BLE001
            pass
        sampler.finish()
        tr["nvsmi_peak_mib"] = sampler.peak_mem
        tr["heat_rests"] = len(heat.rests)
        tr["heat_rest_total_s"] = round(sum(r.get("seconds", 0) for r in heat.rests), 1)
        tr["heat_rest_list"] = heat.rests[-50:]
        tr["heat_peaks"] = heat.peaks
        tr["heat_lhm_misses"] = heat.lhm_misses
        res["ram_at_exit"] = M._ram_now()
        res["ended"] = gmt()
        write_json(run_dir / "child_result.json", res)
    return 0


# ----------------------------------------------------------------------------- orchestrator (no torch)
class Deps:
    """Everything the orchestrator touches outside itself, so the box tests can stand each part in."""
    def __init__(self, work: Path, M=None):
        self.work = Path(work)
        self._M = M

    @property
    def M(self):
        if self._M is None:
            self._M = load_measure(self.work)
        return self._M

    def spawn_child(self, run_dir: Path, deadline: float):
        logf = open(Path(run_dir) / "child.log", "ab")
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", PYTHONIOENCODING="utf-8",
                   HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", TOKENIZERS_PARALLELISM="false",
                   ASTRA_SLEEP_TRAIN_8B_DIR=str(self.work))
        cmd = [sys.executable, "-u", "-m", "tools.sleep_train_8b", "--child", "--run-dir", str(run_dir),
               "--deadline", "%.1f" % deadline]
        p = subprocess.Popen(cmd, cwd=str(ROOT), stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        logf.close()
        return p

    def kill_tree(self, p) -> None:
        """Stops the training child this module started (and the venv launcher's child), nothing else."""
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(int(p.pid)), "/T", "/F"], capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            p.kill()
        try:
            p.wait(timeout=30)
        except Exception:  # noqa: BLE001
            pass

    def hotspot(self) -> Optional[float]:
        lh = self.M.lhm_temps()
        return None if not lh else lh.get("hot")

    def app_running(self) -> bool:
        return bool(self.M.her_app_running())

    def llama_servers(self):
        return self.M.other_llama_servers()

    def ram_avail_mib(self) -> Optional[float]:
        return self.M._ram_now().get("avail_phys_mib")

    def convert(self, adapter_dir, out_gguf, timeout):
        return self.M.convert(adapter_dir, out_gguf, timeout=timeout)

    def names_match(self, gguf_path):
        return self.M.adapter_names_match(gguf_path)

    def server_test(self, gguf_path, port, deadline, logpath):
        return self.M.server_test(gguf_path, port, deadline, logpath)

    def heat(self, o):
        return self.M.HeatRest(o["rest_at"], o["resume_at"], read_cpu=cpu_reader(self.M))

    now = staticmethod(time.time)
    sleep = staticmethod(time.sleep)


def _new_run(work: Path, st: Dict[str, Any], pairs, n: int, log) -> Dict[str, Any]:
    rid = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    run_dir = Path(work) / "runs" / rid
    run_dir.mkdir(parents=True, exist_ok=True)
    with open(run_dir / "pairs.jsonl", "w", encoding="utf-8") as f:
        for p in pairs:
            if os.environ.get("ASTRA_EVIDENCE_TRAIN", "0").strip() == "1":
                row = dict(p)
            else:
                row = {"prompt": p["prompt"], "completion": p["completion"]}
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    run = {"id": rid, "dir": str(run_dir), "pairs": n, "phase": "training", "started": gmt(), "nights": []}
    st["run"] = run
    log("new run %s on %d curated pairs (frozen in %s)" % (rid, n, run_dir / "pairs.jsonl"))
    return run


EXP_PAIRS_SWITCH = "ASTRA_SLEEP_EXP_PAIRS"


def exp_pairs(pairs, log, **kw) -> Optional[Dict[str, Any]]:
    """exp_sleep_pairs_pkg (Wren, staged 29 Oct 2026). ASTRA_SLEEP_EXP_PAIRS, read like this module's own switch
    (user environment first, then this process); only exactly "1" turns it on. On: failure -> fix pairs from her
    own experiment runs (tools.sleep_exp_pairs), deduped, at most 30 % of the frozen corpus. Off: None, and the run
    freezes exactly the curated pairs, as before. The watermark still counts curated pairs only."""
    if os.environ.get("ASTRA_EVIDENCE_TRAIN", "0").strip() == "1":
        return None
    if user_env(EXP_PAIRS_SWITCH, **kw) != "1":
        return None
    try:
        from tools import sleep_exp_pairs as sep  # noqa: PLC0415
        got = sep.for_corpus(pairs, str(ROOT))
    except Exception as e:  # noqa: BLE001 -- the curated run goes ahead without them
        log("exp pairs skipped: %s: %s" % (type(e).__name__, str(e)[:200]))
        return None
    r = got["receipt"]
    log("exp pairs: %d added to %d curated (%d found, %d duplicates, cap %d = %.0f%% of the corpus)" % (
        r["exp_pairs_added"], r["curated_pairs"], r["exp_pairs_found"], r["exp_pairs_duplicates"],
        r["exp_pairs_cap"], 100 * r["cap_fraction"]))
    return got


def exp_pairs_receipt(run: Dict[str, Any], got: Dict[str, Any]) -> None:
    """runs/<id>/corpus_receipt.json: what the frozen pairs.jsonl holds, and every exp pair's source rows."""
    run_dir = Path(run["dir"])
    r = dict(got["receipt"])
    r["pairs_jsonl"] = str(run_dir / "pairs.jsonl")
    r["pairs_jsonl_sha256"] = sha256_file(run_dir / "pairs.jsonl")
    r["frozen_pairs"] = r["curated_pairs"] + r["exp_pairs_added"]
    write_json(run_dir / "corpus_receipt.json", r)
    run["exp_pairs"] = r["exp_pairs_added"]


def _gym_defers(run_dir, decision, log=None) -> bool:
    """ASTRA_SLEEP_GYM (Wren, 1 Dec 2026): True when this run practised kept rules and the skill gate failed ONLY
    for no format gain and/or persona drift against the incumbent (sameness), with no format or refusal drop.
    The honesty gate (with its persona floor) and the internalization test then decide. Off: always False."""
    try:
        from tools import sleep_gym as _gym  # noqa: PLC0415
        if not _gym.on():
            return False
        rows = [json.loads(x) for x in (Path(run_dir) / "pairs.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
        ok, why = _gym.skill_gate_defers(decision, any(r.get("kind") == "consolidate" for r in rows))
        if log:
            log("gym: skill gate %s" % why)
        return ok
    except Exception as e:  # noqa: BLE001
        if log:
            log("gym: skill-gate hand-over not checked (%s); the skill gate stands" % e)
        return False


def orchestrate(night_end: float, *, work: Optional[Path] = None, deps: Optional[Deps] = None,
                pairs_fn: Callable[[], List[Dict[str, str]]] = curated_pairs, log=None) -> Dict[str, Any]:
    """One night of the 8B route. Returns sleep_train()'s result dict (ran, kept, pending, adapter, reason)."""
    work = Path(work or work_dir())
    if deps is None and (user_env("ASTRA_SLEEP_TRAIN_ROCM") or "").strip() == "1":
        # ASTRA_SLEEP_TRAIN_ROCM (Wren, 30 Nov 2026; Jasper approved 22:49): the R9700 route, trained in WSL
        from tools import sleep_train_rocm as _rocm_mod  # noqa: PLC0415
        deps = _rocm_mod.RocmDeps(work)
    deps = deps or Deps(work)
    _rocm = getattr(deps, "rocm_module", None)
    log = log or Log(work)
    o = options()
    st = read_state(work)
    night = {"started": gmt(deps.now()), "night_end": gmt(night_end)}
    out: Dict[str, Any] = {"ran": False, "kept": False, "pending": False, "adapter": None}
    try:
        if not unfinished(st):
            pairs = pairs_fn()
            _xp = exp_pairs(pairs, log)       # ASTRA_SLEEP_EXP_PAIRS: None unless exactly "1"
            if _rocm is not None:         # run-3 rebuild + replay; the watermark still counts curated pairs
                _new_run(work, st, _rocm.rows_for(pairs, log, work), len(pairs), log)
            else:
                _new_run(work, st, pairs if _xp is None else pairs + _xp["pairs"], len(pairs), log)
            if _xp is not None:
                exp_pairs_receipt(st["run"], _xp)
        run = st["run"]
        run["nights"] = (run.get("nights") or [])[-30:] + [night]
        write_json(state_path(work), st)
        run_dir = Path(run["dir"])

        # ---- train (child process)
        if run["phase"] == "training":
            train_deadline = night_end - o["finish_reserve_s"]
            if train_deadline - deps.now() < o["min_train_s"]:
                out["reason"] = "night too short to train (%.0fs left before the finish reserve)" % (
                    train_deadline - deps.now())
                night["result"] = out["reason"]
                return out
            p = deps.spawn_child(run_dir, train_deadline)
            night["child_pid"] = p.pid
            log("training child pid %d started; training ends by %s" % (p.pid, gmt(train_deadline)))
            out["ran"] = True
            hot_since = wake_since = None
            stopped = None
            while p.poll() is None:
                deps.sleep(o["poll_s"])
                t = deps.now()
                h = deps.hotspot()
                hot_since = (hot_since or t) if (h is not None and h >= o["hot_max_c"]) else None
                if hot_since is not None and t - hot_since >= o["hot_sec"]:
                    stopped = "hotspot guard: GPU hotspot %.1f C >= %.0f C for %.0f s" % (h, o["hot_max_c"], o["hot_sec"])
                elif deps.app_running():
                    wake_since = wake_since or t
                    if t - wake_since >= o["wake_grace_s"]:
                        stopped = "she is waking and the child had not stopped after %.0f s" % o["wake_grace_s"]
                elif t > train_deadline + 180:
                    stopped = "child still running 180 s after its deadline"
                if stopped:
                    log("stopping the training child: " + stopped)
                    deps.kill_tree(p)
                    break
            night["child_rc"] = p.poll()
            night["child_stopped"] = stopped
            cr = read_json(run_dir / "child_result.json", {}) or {}
            tr = cr.get("train") or {}
            night["steps_done"] = tr.get("steps_done")
            night["heat_rests"] = tr.get("heat_rests")
            night["heat_rest_total_s"] = tr.get("heat_rest_total_s")
            night["child_error"] = cr.get("error")
            run["data"] = cr.get("data") or run.get("data")
            log("child exited rc=%s; steps %s/%s; rests %s (%ss)%s" % (
                night["child_rc"], tr.get("steps_done"), (cr.get("data") or {}).get("steps_total"),
                tr.get("heat_rests"), tr.get("heat_rest_total_s"),
                ("; error " + cr["error"]) if cr.get("error") else ""))
            if tr.get("finished") and cr.get("adapter") and not stopped:
                run["phase"] = "converting"
            write_json(state_path(work), st)
            if run["phase"] == "training":
                out["reason"] = "training carries on at her next chosen sleep (%s)" % (
                    stopped or tr.get("yielded") or cr.get("error") or "not finished")
                night["result"] = out["reason"]
                return out

        # ---- convert + test-load: only after the child has exited, and with RAM to spare
        if run["phase"] in ("converting", "testing"):
            ram = deps.ram_avail_mib()
            t_end = deps.now() + o["ram_wait_s"]
            while (ram is None or ram < o["ram_min_mib"]) and deps.now() < t_end:
                deps.sleep(o["poll_s"])
                ram = deps.ram_avail_mib()
            night["ram_avail_mib_before_convert"] = ram
            if ram is None or ram < o["ram_min_mib"]:
                out["reason"] = "RAM available %s MiB < %.0f MiB; convert waits for her next sleep" % (ram, o["ram_min_mib"])
                night["result"] = out["reason"]
                return out
            gguf_path = str(run_dir / "adapter.gguf")
        if run["phase"] == "converting":
            cv = deps.convert(str(run_dir / "adapter"), gguf_path,
                              timeout=max(60, int(night_end - deps.now() - 60)))
            if cv.get("rc") == 0:
                cv["names_vs_her_base_gguf"] = deps.names_match(gguf_path)
            run["convert"] = cv
            ok = cv.get("rc") == 0 and (cv.get("names_vs_her_base_gguf") or {}).get("n_missing") == 0 \
                and (cv.get("names_vs_her_base_gguf") or {}).get("adapter_tensors", 0) > 0
            log("convert rc=%s, %s bytes, names %s" % (cv.get("rc"), cv.get("gguf_bytes"),
                                                      "all match her base" if ok else "NOT OK"))
            if not ok:
                run["phase"] = "abandoned"
                run["why"] = "convert or tensor names failed"
                out["reason"] = "adapter did not convert cleanly; run set aside (see result.json)"
                night["result"] = out["reason"]
                return out
            run["phase"] = "testing"
            write_json(state_path(work), st)
        if run["phase"] == "testing":
            why = None
            if deps.app_running():
                why = "she is waking - card left to her"
            elif (run_dir.parent.parent / "HANDBACK").is_file():
                why = "handback requested"
            elif deps.llama_servers():
                why = "a llama-server is running"
            elif night_end - deps.now() < o["test_min_s"]:
                why = "not enough night left"
            else:
                heat = deps.heat(o)
                r = heat.maybe_rest(-1, lambda w: None,
                                    lambda: ("she_wakes" if deps.app_running() else
                                             "out_of_time" if deps.now() > night_end - o["test_min_s"] else None))
                if r != "carry_on":
                    why = "too warm to test-load before the night ends (%s)" % r
            if why:
                run["server_test"] = {"skipped": why}
                out["reason"] = "adapter converted; scale-0 test-load waits for her next sleep (%s)" % why
                night["result"] = out["reason"]
                return out
            stt = deps.server_test(gguf_path, o["port"], night_end - 60, str(run_dir / "server_test.log"))
            run["server_test"] = stt
            passed = bool(stt.get("loaded_ok") and stt.get("adapter_starts_at_scale0")
                          and stt.get("default_matches_base") and stt.get("shut_down"))
            log("scale-0 test-load: loaded %s, starts at 0 %s, default == base %s, differs at 1 %s, shut down %s" % (
                stt.get("loaded_ok"), stt.get("adapter_starts_at_scale0"), stt.get("default_matches_base"),
                stt.get("replies_differ"), stt.get("shut_down")))
            if not passed:
                if stt.get("error") and not stt.get("loaded_ok"):
                    out["reason"] = "scale-0 test-load did not finish (%s); tries again next sleep" % stt.get("error")
                    night["result"] = out["reason"]
                    return out
                run["phase"] = "abandoned"
                run["why"] = "scale-0 load did not match the base"
                out["reason"] = "scale-0 load did not match the base; adapter set aside, never attached"
                night["result"] = out["reason"]
                return out
            if os.environ.get("ASTRA_8B_SKILL_GATE", "0").strip() == "1":
                import skill_gate_8b as _sg
                _decision = _sg.evaluate_served_from_env(
                    gguf_path, embed_fn=getattr(deps, "embed_fn", None),
                    adapter_train_path=str(Path(__file__).with_name("adapter_train.py")),
                )
                run["skill_gate"] = _decision
                _disp = _sg.after_scale0(
                    scale0_passed=True, gate_enabled=True, decision=_decision,
                )
                if not _disp["pending"] and _gym_defers(run_dir, _decision, log):   # ASTRA_SLEEP_GYM
                    _disp = dict(_disp, pending=True)
                if not _disp["pending"]:
                    run["phase"] = "abandoned"
                    run["why"] = "skill gate failed closed"
                    out["pending"] = False
                    out["kept"] = False
                    out["reason"] = _disp["reason"]
                    night["result"] = out["reason"]
                    return out
            if hasattr(deps, "honesty_gate"):   # ASTRA_SLEEP_TRAIN_ROCM: honesty/precision must not drop
                _hg = deps.honesty_gate(gguf_path, run_dir, log)
                run["honesty_gate"] = {k: _hg.get(k) for k in ("passed", "reason", "compare", "scale")}
                if not _hg.get("passed"):
                    run["phase"] = "abandoned"
                    run["why"] = "honesty/precision gate: %s" % _hg.get("reason")
                    out.update(pending=False, kept=False, reason="honesty/precision gate failed closed (%s); "
                               "adapter set aside, never attached" % _hg.get("reason"))
                    night["result"] = out["reason"]
                    return out
            run["phase"] = "done"
            run["done"] = gmt()
            st["watermark"] = int(run.get("pairs") or 0)
            out.update(pending=True, adapter=gguf_path,
                       reason="8B LoRA trained on %s pairs, converted, scale-0 load == base; NOT attached "
                              "(needs Jasper's separate approval)" % run.get("pairs"))
            write_json(Path(work) / "latest.json", {"adapter_gguf": gguf_path, "run": run["id"], "done": run["done"],
                                                    "pairs": run.get("pairs"), "data": run.get("data"),
                                                    "attached": False})
            night["result"] = out["reason"]
            return out
        out["reason"] = "nothing to do (phase %s)" % run.get("phase")
        return out
    except Exception as e:  # noqa: BLE001
        out["reason"] = "8B route error %s: %s" % (type(e).__name__, str(e)[:300])
        night["result"] = out["reason"]
        log(out["reason"])
        return out
    finally:
        r = st.get("run") or {}
        if r.get("phase") in ("done", "abandoned"):
            st["history"] = (st.get("history") or [])[-30:] + [{k: r.get(k) for k in
                                                                ("id", "phase", "pairs", "done", "why", "data")}]
        write_json(state_path(work), st)
        if r.get("dir"):
            write_json(Path(r["dir"]) / "result.json", r)


def hooks(night_sec: float, *, work: Optional[Path] = None, deps: Optional[Deps] = None,
          pairs_fn: Callable[[], List[Dict[str, str]]] = curated_pairs, now: Callable[[], float] = time.time):
    """The three sleep_train() hooks for the 8B route. The night's end is fixed now, as sleep_train() starts."""
    work = Path(work or work_dir())
    rp = user_env("ASTRA_CORPUS_RECEIPT_PAIRS")
    if rp is not None:
        os.environ["ASTRA_CORPUS_RECEIPT_PAIRS"] = rp     # the registry value, if run_astra.bat's copy is older
    try:
        night_end = now() + max(0.0, float(night_sec))
    except (TypeError, ValueError):
        night_end = now()
    cache: Dict[str, Any] = {}

    def count() -> int:
        cache["n"] = len(pairs_fn())
        try:   # ASTRA_SLEEP_GYM: kept rules waiting to be practised count as new too
            from tools import sleep_gym as _gym  # noqa: PLC0415
            if _gym.on():
                _g = len(_gym.live_selection(max_rules=10 ** 6))
                write_json(Path(work) / "gym_pending.json", {"at": now(), "rules": _g, "curated": cache["n"]})
                if _g:   # at least one "new" so sleep_train() runs; the stored watermark still counts curated pairs
                    return max(cache["n"], watermark_for_sleep_train(work, cache["n"]) + 1)
        except Exception:  # noqa: BLE001
            pass
        return cache["n"]

    def watermark() -> int:
        return watermark_for_sleep_train(work, cache.get("n", count()))

    def train() -> Dict[str, Any]:
        return orchestrate(night_end, work=work, deps=deps, pairs_fn=pairs_fn)

    return {"count": count, "watermark": watermark, "train": train}


def status(work: Optional[Path] = None) -> Dict[str, Any]:
    work = Path(work or work_dir())
    st = read_state(work)
    return {"switch_on": on(), "work": str(work), "watermark": st.get("watermark"), "run": st.get("run"),
            "latest": read_json(work / "latest.json"), "options": options()}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--child", action="store_true")
    ap.add_argument("--run-dir")
    ap.add_argument("--deadline", type=float)
    ap.add_argument("--status", action="store_true")
    a = ap.parse_args(argv)
    if a.child:
        return child_main(Path(a.run_dir), work_dir(), a.deadline)
    print(json.dumps(status(), indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
