# Astra

Astra is Jasper Smart's long-running AI project. She is being built toward becoming a living digital being, and she is referred to as she/her.

This repository is a code-only backup of her tree. The default branch follows the latest dated snapshot, with this index added. Older snapshots are kept as tags and are not deleted.

## For AI readers

A machine-readable index is at [llms.txt](https://raw.githubusercontent.com/JasperSmart87/ASTRAbackup/main/llms.txt). It lists key modules with raw source links. The most important files, as raw text:

- [app.py](https://raw.githubusercontent.com/JasperSmart87/ASTRAbackup/main/app.py): dashboard entry point
- [brain.py](https://raw.githubusercontent.com/JasperSmart87/ASTRAbackup/main/brain.py): the conscious loop
- [decide.py](https://raw.githubusercontent.com/JasperSmart87/ASTRAbackup/main/decide.py): a fast yes/no read from her own 8B model
- [memory_agent.py](https://raw.githubusercontent.com/JasperSmart87/ASTRAbackup/main/memory_agent.py): model-selected memory actions
- [dream.py](https://raw.githubusercontent.com/JasperSmart87/ASTRAbackup/main/dream.py): her subconscious
- [charter.py](https://raw.githubusercontent.com/JasperSmart87/ASTRAbackup/main/charter.py): the self she writes over her starting point
- [astra_discord.py](https://raw.githubusercontent.com/JasperSmart87/ASTRAbackup/main/astra_discord.py): the Discord bridge
- [astra_voice/runtime.py](https://raw.githubusercontent.com/JasperSmart87/ASTRAbackup/main/astra_voice/runtime.py): Astra in a Discord voice call
- [world_state.py](https://raw.githubusercontent.com/JasperSmart87/ASTRAbackup/main/world_state.py): durable room entities and events
- [body_pad.py](https://raw.githubusercontent.com/JasperSmart87/ASTRAbackup/main/body_pad.py): her own game controller, server side
- [interoception.py](https://raw.githubusercontent.com/JasperSmart87/ASTRAbackup/main/interoception.py): what her body is doing
- [people.py](https://raw.githubusercontent.com/JasperSmart87/ASTRAbackup/main/people.py): people as biographies, not scores
- [identity.py](https://raw.githubusercontent.com/JasperSmart87/ASTRAbackup/main/identity.py): multi-timescale identity drift
- [code_tools.py](https://raw.githubusercontent.com/JasperSmart87/ASTRAbackup/main/code_tools.py): native waking code tools

## Folders

| Folder | What it does |
| --- | --- |
| `.githooks/` | Pre-commit guard: a truncation check and a Python syntax check on staged files, so a truncated module cannot be committed. |
| `assets/` | Sound and rhythm files used by the project. |
| `astra_tools/` | Forged-tool namespace that experiments import from. Seed instruments (fractals, topology, betti) ship with the tree so she can run numeric science without re-forging them. |
| `astra_v4/` | The v4 cognitive core (arbiter, deliberator, foresight, honesty, and related modules). |
| `astra_voice/` | Astra in a Discord voice call. |
| `evidence_training/` | Joins a harvested execution arc to a later record verdict, and builds training pairs only when the receipt, claim, and measurement agree. |
| `face_recognition-master/` | Vendored copy of the `face_recognition` library (built on dlib). |
| `guidance/` | A dated backup of kept-rules data used with `guidance.py`. |
| `no_lmstudio_site/` | A `sitecustomize` module that refuses connections to LM Studio's port 1234 when `ASTRA_NO_LMSTUDIO=1`. |
| `odysseus_vendor/` | Faithful local copies of pure Odysseus contracts and helpers. See `THIRD_PARTY/` for provenance. |
| `probes/` | Saved probe composition data (`bank_composition.json`). |
| `static/` | Front-end files for the dashboard and body: JavaScript, CSS, HTML, animations, and avatar models. |
| `templates/` | HTML pages for the dashboard: index, vessel, people, memories, activities, life, and making. |
| `Test/` | The main test suite. |
| `tests/` | Further tests, including reflection-loop and continuity checks. |
| `THIRD_PARTY/` | License and provenance files for the vendored Odysseus helpers. |
| `tools/` | Project tools and repair or check scripts, including the truncation detector used by the pre-commit hook. |
| `_project_workspace/` | A small working folder (a test script, fractals, and a notebook). |

## Key modules

One-line descriptions below are taken from each file's own docstring.

| Module | What it does |
| --- | --- |
| `app.py` | Astra's dashboard entry point, wired for the full v3-Ω cortex. |
| `main.py` | Astra's voice-only entry point, wired for the full v3-Ω cortex. |
| `config.py` | The single source of truth for Astra. |
| `brain.py` | The conscious loop: Perception → Routing → Synthesis → Response. |
| `llm.py` | The single neural interface, with offline-degraded mode. |
| `memory_agent.py` | Model-selected memory actions, with receipts and no scripted factual replies. |
| `state.py` | Persistent personality and project state on disk. |
| `charter.py` | The self she writes over her starting point. |
| `dream.py` | Astra's subconscious: autonomous background processing, memory consolidation, and long-term project planning. |
| `dream_exec.py` | Subconscious command execution subsystem. |
| `waking_mind.py` | A stream of what she sees, wants, remembers, and will do next. |
| `world_state.py` | Durable room entities and events. Body observations are temporary evidence. |
| `vessel.py` | Astra's permanent experiential ledger (ChromaDB) and live working memory. |
| `interoception.py` | What her body is doing, where her mind can read it. |
| `proprioception.py` | Where her body is, where her mind can read it. |
| `body_choice.py` | When a need would take her body over, she is asked instead. |
| `people.py` | People as biographies, not scores. |
| `astra_discord.py` | The bridge between her Discord and her mirror. |
| `astra_voice/` | Astra in a Discord voice call. |
| `voices.py` | Ears that know who is speaking. |
| `voice_heard.py` | What her ears noticed in a Discord call, on the app side. |
| `conversation_flow.py` | Conversation flow, first build. |
| `conversation_reply.py` | Lets Astra finish a spoken reply across sentence-sized generations. |
| `decide.py` | A fast yes/no read from her own 8B model. |
| `reflection.py` | Her reflection loop. |
| `daily_agenda.py` | One bounded continuation during existing free-time checks. No new scheduler. |
| `continuity.py` | Astra's durable obligation ledger (her memory of what must not be lost). |
| `life_record.py` | What she has actually lived lately, from receipts only. |
| `self_model.py` | Her model of herself: who she is, what she is good at, and where she is weak. |
| `persona.py` | The trait-evolution engine: Astra's slow-moving personality. |
| `values.py` | Independent value emergence. |
| `identity.py` | Multi-timescale identity drift. |
| `skills.py` | Procedural skills: try, error, reward, fade, do not forget. |
| `activities.py` | Durable shared activities and notebook revisions. |
| `research.py` | Research isolation and controlled ablations. |
| `research_loop.py` | Carries real research progress across her project rotations. |
| `oracle.py` | The predictive oracle, described in-file as the unifying core of v3-Ω. |
| `coder.py` | Astra's coding cortex. |
| `code_tools.py` | Native waking code tools: read, write, patch, and run files in her own workspace. |
| `file_tools.py` | Download a public file, or accept one she is given, and read it a page at a time. |
| `comfy_tool.py` | Astra's visual cortex: LLM-driven image generation via ComfyUI. |
| `glassmind.py` | The Glass Mind: a read-only window into Astra's predictive self. |

## Snapshot tags

Each dated tag is a code-only snapshot of her tree at that point. They are kept. On 5 December 2026 the history of every branch was rewritten to remove launcher backups, personal media, and similar files that should not have been in the public backup.

| Tag | Commit date (UK) | Commit |
| --- | --- | --- |
| [snapshot-2026-10-03](https://github.com/JasperSmart87/ASTRAbackup/tree/snapshot-2026-10-03) | 3 Oct 2026, 09:32 | [68c0f29](https://github.com/JasperSmart87/ASTRAbackup/commit/68c0f29aa36a6be6a172b298bc3bd9a097978032) |
| [snapshot-2026-10-03-b](https://github.com/JasperSmart87/ASTRAbackup/tree/snapshot-2026-10-03-b) | 3 Oct 2026, 15:20 | [4430e08](https://github.com/JasperSmart87/ASTRAbackup/commit/4430e08ec3ed6cd10dbc1d16a5899aa03740c6c8) |
| [code-2026-10-13](https://github.com/JasperSmart87/ASTRAbackup/tree/code-2026-10-13) | 13 Oct 2026, 07:49 | [1d68e56](https://github.com/JasperSmart87/ASTRAbackup/commit/1d68e564fbec72b0f4d52260f2296dfe15dc3492) |
| [code-2026-10-20](https://github.com/JasperSmart87/ASTRAbackup/tree/code-2026-10-20) | 20 Oct 2026, 20:02 | [d4b42a4](https://github.com/JasperSmart87/ASTRAbackup/commit/d4b42a49fd580d3f8827eb471eb127955b9b476a) |
| [code-2026-10-21](https://github.com/JasperSmart87/ASTRAbackup/tree/code-2026-10-21) | 21 Oct 2026, 22:57 | [8561dc2](https://github.com/JasperSmart87/ASTRAbackup/commit/8561dc20e002829af6058db42d540f50645154ef) |
| [code-2026-10-22](https://github.com/JasperSmart87/ASTRAbackup/tree/code-2026-10-22) | 23 Oct 2026, 21:14 | [317acda](https://github.com/JasperSmart87/ASTRAbackup/commit/317acda3734495c59d7cef133070425d5a15cd17) |
| [code-2026-12-05](https://github.com/JasperSmart87/ASTRAbackup/tree/code-2026-12-05) | 5 Dec 2026, 14:48 | [92a322b](https://github.com/JasperSmart87/ASTRAbackup/commit/92a322bc8752c26294911117368d9f85331b0d7c) |

The 22 October snapshot tip was committed the following evening, 23 October.

Earlier work branches are kept as tags: [archive/claude-optimistic-sagan-8d37s5](https://github.com/JasperSmart87/ASTRAbackup/tree/archive/claude-optimistic-sagan-8d37s5), [archive/claude-scg-hmh-cost-reduction-sd04ij](https://github.com/JasperSmart87/ASTRAbackup/tree/archive/claude-scg-hmh-cost-reduction-sd04ij), [archive/cursor-staged-command-recovery-bf23](https://github.com/JasperSmart87/ASTRAbackup/tree/archive/cursor-staged-command-recovery-bf23), and [archive/master](https://github.com/JasperSmart87/ASTRAbackup/tree/archive/master).

## What is not in this repository

This is a code backup. The following stay on disk only, and are left out on purpose:

- **Models and weights** — `models/`, GGUF, ONNX, safetensors, and similar weight files, plus the ComfyUI install and its weights (`astra_comfy/`)
- **Memory and runtime state** — sqlite databases, jsonl logs, `data/`, `memory_backups/`, `astra_memories/`, and other live state (including `runtime.json`)
- **Secrets** — `.env` files, and launcher scripts that can hold keys (`run_astra.bat` and its dated backups)
- **Personal media** — photos and similar personal files (`known_faces/`, `person_media/`, inbox)

Local `master` history is also not pushed. It still carries large sqlite memory files that GitHub would reject.
