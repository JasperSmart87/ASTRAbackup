# Sandbox working copy of Jasper's ASTRA tree

Source: `astra_v4.zip` attached 2026-08-01.

This directory is the **host project tree** available inside the Grok Build sandbox
at `/workspace/astra`. It is **not** your live Windows path; changes here do not
auto-sync to `C:\Users\Jaspe\.grok\worktrees\...` until you copy them back.

## Layout
- Core organs: `app.py`, `brain.py`, `dream*.py`, `omega_bridge.py`, …
- v4 law layer: `astra_v4/`
- Instruments: `astra_tools/` (and shadow under `astra_workspace/astra_tools/`)
- Workspace runtime: `astra_workspace/`

## Repairs already applied in this copy
- Both `fractals.py` paths unified (chaos-game + `SIERPINSKI_THEORY_DIM`)
- `tool_hygiene.py` import-time call guard
- `artificer.py` wired to full hygiene

Drop-in pack for Windows: `/workspace/artifacts/astra-fractals-repair.zip`

## Shipping rule (Jasper)
When preparing host-side changes for Windows Astra:
- Always write / ship the **entire file**, never partial snippets.
- Prefer full drop-in files inside a zip (`templates/…`, `static/js/…`, `app.py`, etc.).
- Apply scripts may copy whole files; do not ask the user to paste fragments into the middle of a module.
