"""wr_patch177.py -- fix177 anchor patcher (Wren, 30 Nov 2026): retrieval budget + texture replay priority.
Apply AFTER fix176. Same rules: --check / --apply, every anchor exactly once, idempotent ('# fix177'), all switches
default OFF (ASTRA_RETRIEVAL_BUDGET, ASTRA_TEXTURE_REPLAY); off = the old path exactly.
"""
import sys
from pathlib import Path

E = []   # (file, anchor, mode, text)


def edit(f, anchor, mode, text):
    E.append((f, anchor, mode, text))


# retrieval budget (ASTRA_RETRIEVAL_BUDGET)
edit("memory_bundle.py", "def build_memory_bundle(vessel: Any, state: Any, query: str, *, limit: int = 3) -> str:\n", "after",
     "    try:   # fix177 ASTRA_RETRIEVAL_BUDGET: relevance + recency + importance on a per-turn cap; any error = old path\n"
     "        import retrieval_budget as _rb  # noqa: PLC0415\n"
     "        if _rb.on():\n"
     "            return _rb.build_bundle(vessel, state, query, limit=limit)\n"
     "    except Exception:  # noqa: BLE001\n"
     "        pass\n")
edit("daily_tools.py", "@measured('tool.execute')\n", "before",
     "if __import__('retrieval_budget').on():   # fix177 ASTRA_RETRIEVAL_BUDGET: her urgent queue and topic tags\n"
     "    SCHEMA.extend(__import__('retrieval_budget').tool_schemas())\n"
     "\n"
     "\n")
edit("daily_tools.py", "    if name == 'rest':\n        import body_sense\n", "before",
     "    if name in ('memory_queue', 'memory_tag'):   # fix177 ASTRA_RETRIEVAL_BUDGET\n"
     "        import retrieval_budget\n"
     "        return retrieval_budget.tool(name, args)\n")
# texture peaks -> replay priority (ASTRA_TEXTURE_REPLAY)
edit("dream.py", '    def _cls_sleep_replay(self) -> None:\n        """Sleep pattern: fade, do not forget; replay repeats into skill/fact."""\n', "after",
     "        try:   # fix177 ASTRA_TEXTURE_REPLAY: marked voice moments get replay priority before this round's fade\n"
     "            import texture_replay as _tr  # noqa: PLC0415\n"
     "            _trl = _tr.sleep_pass(getattr(self.brain, 'vessel', None))\n"
     "            if _trl:\n"
     "                log.info('[DREAM] ' + _trl)\n"
     "        except Exception as _tre:  # noqa: BLE001\n"
     "            log.debug('[DREAM] texture replay skipped: ' + str(_tre))\n")


def run(tree, apply):
    tree = Path(tree)
    bad = 0
    by_file = {}
    for f, a, m, t in E:
        by_file.setdefault(f, []).append((a, m, t))
    for f, eds in by_file.items():
        p = tree / f
        if not p.exists():
            print("MISSING FILE", f)
            bad += 1
            continue
        s = p.read_text(encoding="utf-8")
        nl = "\r\n" if "\r\n" in s else "\n"
        s = s.replace("\r\n", "\n")
        mark = "// fix177" if f.endswith(".mjs") else "# fix177"
        if mark in s:
            print("already patched", f)
            continue
        for a, m, t in eds:
            c = s.count(a)
            if c != 1:
                print(f"ANCHOR x{c}", f, repr(a[:70]))
                bad += 1
                continue
            if m == "after":
                s = s.replace(a, a + t)
            elif m == "before":
                s = s.replace(a, t + a)
            elif m == "replace":
                s = s.replace(a, t)
            elif m == "after_line":
                i = s.index(a)
                j = s.index("\n", i) + 1
                s = s[:j] + t + s[j:]
        if apply and not bad:
            p.write_text(s.replace("\n", nl), encoding="utf-8", newline="")
            print("patched", f)
    return bad


if __name__ == "__main__":
    tree, mode = sys.argv[1], sys.argv[2]
    n = run(tree, mode == "--apply")
    print("anchor problems:", n)
    sys.exit(1 if n else 0)
