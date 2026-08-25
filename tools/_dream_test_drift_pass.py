"""Reconcile the dream suites with the code they drifted from.

Two distinct drifts, both older than the humour-sense change (repo
history is squashed at epoch-1, so both sides date to the
condensation):

1. test_dream_prompts asserts the second-person prompt text
   ("your laboratory") that 955e104 rewrote into her own voice
   ("my laboratory"). The code kept everything else the test checks
   (what EXPERIMENT, humans_needed_veto, betti_1) -- the TEST holds
   the outdated wording. Fix: assert the first-person text.

2. test_dream_cycle_lifecycle runs project cycles in fresh tmp
   workspaces, where the SI queue is trivially empty -- so
   continuity._si_queue_starvation (Gradient B4: empty queue MUST
   surface GENERATE_SI_CANDIDATES) elevates mode=self_improve,
   dream reshapes the architect into the engineer's room, and the
   fake scientist brain never gets called ("Architect: ok...
   FAILED_PARSE"). B4 is deliberate policy; the tests must isolate
   from it exactly as they already isolate omega
   (HAS_OMEGA=False). Fix: patch _si_queue_starvation to None in
   every test, uniformly.
"""
import io
import py_compile

# ---------------- test_dream_prompts.py: her voice, not "your" --------------
p = "Test/test_dream_prompts.py"
src = io.open(p, encoding="utf-8-sig").read()
old = 'assert "REALITY CHECK -- your laboratory is a Python interpreter" in src'
assert src.count(old) == 1
src = src.replace(
    old,
    '# 955e104 rewrote her prompts into first person; the contract is\n'
    '    # the reality check itself, in HER voice.\n'
    '    assert "REALITY CHECK -- my laboratory is a Python interpreter" in src')
io.open(p, "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile(p, doraise=True)
print(f"{p}: wording follows her voice")

# ---------------- test_dream_cycle_lifecycle.py: isolate SI starvation ------
p = "Test/test_dream_cycle_lifecycle.py"
src = io.open(p, encoding="utf-8-sig").read()
old = "import dream as dream_module\n"
assert src.count(old) == 1
src = src.replace(old, "import continuity as continuity_module\n" + old)
old = '    monkeypatch.setattr(dream_module, "HAS_OMEGA", False)\n'
n = src.count(old)
assert n >= 6, f"expected the omega line in every test, found {n}"
src = src.replace(
    old,
    old
    + '    # B4 starvation (empty SI queue -> mode=self_improve) reshapes\n'
    '    # the architect into the engineer\'s room; these tests exercise\n'
    '    # the PROJECT loop, so isolate SI exactly like omega above.\n'
    '    monkeypatch.setattr(continuity_module, "_si_queue_starvation",\n'
    '                        lambda workspace="": None)\n')
io.open(p, "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile(p, doraise=True)
print(f"{p}: SI starvation isolated in {n} tests")
