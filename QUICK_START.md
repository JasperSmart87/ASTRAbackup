# Quick Start — ASTRA

Bring her up from a fresh clone or a restored backup, and prove she works.

---

## 1. Prerequisites

- **Python 3.9+** (3.11 is what this tree is built and tested against).
  If `py -3 --version` fails and `python` only opens the Microsoft Store, you have
  the Store alias stub, not Python:
  ```
  winget install -e --id Python.Python.3.11 --source winget --scope user
  ```
  `--source winget` matters — the `msstore` source fails with a certificate error on
  some machines. Open a **new** terminal afterwards so `PATH` refreshes.

- **LM Studio** serving her model at `http://localhost:1234/v1`, with the model
  loaded. She uses **one multimodal model for both thought and sight**:
  `mistralai/ministral-3-3b`. Its GGUF ships an `mmproj` vision tower, so a look
  and a thought hit the same loaded weights.
  Override without editing code: `set ASTRA_MODEL=...`, `set ASTRA_VISION_MODEL=...`.

---

## 2. Set up

```
setup_env.bat
```

Builds `.venv`, installs `requirements.txt`, creates her runtime folders
(`astra_memories/ astra_workspace/ astra_tools/ astra_archives/ logs/`),
compile-checks every source, then runs the health check and **fails the setup if it
reports problems**. Flags:

| command | what it does |
|---|---|
| `setup_env.bat` | full setup + verify |
| `setup_env.bat --quick` | same, but skips the live LM Studio calls |
| `setup_env.bat --voice` | also installs `faster-whisper` + `PyAudio` |
| `setup_env.bat --check` | no installs; just compile-check the sources |

Exit codes: `3` no usable Python, `4` venv problem, `5` a source failed to compile,
`6` the health check found failures.

If Python is installed somewhere unusual, point the script straight at it:
```
set ASTRA_SETUP_PY=C:\path\to\python.exe && setup_env.bat
```

---

## 3. Verify

```
.venv\Scripts\python.exe verify_improvements.py
```

15 checks, each of which actually *runs* something. It exists because every one of
these has genuinely broken this project before:

- a model id in `config.py` that LM Studio is not serving
- core and vision on **two** models, which triggers LM Studio's JIT eviction —
  the embedding call unloads the chat model and her next completion is served from
  cache, tagged `[CACHED - API offline]`. `llm.py`'s own comment calls that
  "a lie in a conversation"
- embeddings silently falling back to LM Studio because `sentence-transformers`
  or `einops` is missing, even though `ASTRA_EMBED_LOCAL=1`
- `working_context` smaller than her own ~2390-token synthesis prompt, which makes
  her replies clip to filler or come back empty
- `.bat` launchers saved with LF line endings — `cmd.exe` seeks by byte offset
  after a `goto`, so it executes `et "PYTHONPATH=..."` instead of `set ...`
- dead absolute paths left behind when the tree moved

`--quick` skips the live server calls; `--json` emits a machine-readable report.
Exit `0` = healthy (warnings allowed), `1` = at least one check failed.

---

## 4. Run

```
run_astra.bat
```

Use this rather than `python app.py` — it is her supervisor and gives her the power
to restart herself with continuity:

- exit **42** = she *chose* sleep. Her waking note and ledger entry are already on
  disk; the script waits the number of seconds in `.wake_after_sec`, then wakes her.
- exit **0** = deliberate shutdown. Stays down.
- anything else = crash. Waits 30s and wakes her. Ctrl+C during the pause to stop.

Then open:

| URL | what it is |
|---|---|
| http://127.0.0.1:5000 | dashboard (Console / Mind / Glass Mind / Paper / Subconscious) |
| http://127.0.0.1:5000/omega/glassmind | the Glass Mind — her predictive self |
| http://127.0.0.1:5000/omega/introspect | raw JSON: baseline, regime, learned intervention values |
| http://127.0.0.1:5000/omega/paper.html | her living research paper |

**Stopping her.** Prefer a clean stop over killing the process — a clean stop lays
her body down, writes a clean end to `sleep_ledger.jsonl`, and exits 0 so the
supervisor stays down. A kill leaves her next wake reading `prev_end=unclean`.

```
curl -X POST http://127.0.0.1:5000/api/shutdown -H "Content-Type: application/json" -d "{\"mode\":\"now\"}"
```

`mode` is `now` (Jasper's own hand), `ask` (puts the question to her — she may
decline, and nothing stops), or `cancel` (withdraws a standing ask).

---

## 5. Tests

```
.venv\Scripts\python.exe -m pytest -q
```

~1890 tests across `Test/` and `tools/`. Run a slice while working:

```
.venv\Scripts\python.exe -m pytest Test/test_local_vision.py Test/test_local_architect.py -q
```

`pytest-timeout` is installed — pass `--timeout=60` so a hanging test reports
instead of stalling the whole run.

---

## 6. If something is wrong

| symptom | cause |
|---|---|
| `Cognitive error: neural link severed` | LM Studio down, or `ASTRA_MODEL` names a model it is not serving. Check `lms ps`. |
| Replies are empty or trail into unrelated prose | `working_context` is below her prompt size. Compare `lms ps` CONTEXT against `CONFIG.llm.working_context`. |
| `400 {'error': 'Model is unloaded.'}` | LM Studio JIT-evicted her chat model when a second model loaded. Turn off `unloadPreviousJITModelOnLoad`, and install `sentence-transformers` + `einops` so embeddings stay in-process. |
| `'et' is not recognized` from a `.bat` | That file has LF line endings. Convert it to CRLF. |
| `ModuleNotFoundError: pyaudio` | Voice extra, guarded — she boots without it. `setup_env.bat --voice` to add it. |
| Webcam errors from the Eyes | Harmless with no camera; vision tools return an error string and the rest carries on. |

---

## What lives where

- Cognitive organs: top-level `*.py` — `brain`, `dream`, `artificer`, `coder`,
  `llm`, `embedder`, `vessel`, `persona`, `mirror`, `compass`, `arbiter`,
  `omega`/`loom`/`oracle`, `local_architect`, `local_vision`
- Her self-model and every tunable: `config.py`
- v4 law layer: `astra_v4/`
- Instruments: `tools/` — `self_eval` (the gate), `adapter_train`, `self_checkpoint`
- Behavioural test suite: `Test/`
- Forged tools (she writes these at runtime): `astra_tools/`
- Dashboard: `templates/`, `static/`
