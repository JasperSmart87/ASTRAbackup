"""wr_patch178.py -- fix178 anchor patcher (Wren, 30 Nov 2026): voice map of who's talking + agency workshop trials.
Apply AFTER fix176 and fix177. Same rules: --check / --apply, every anchor exactly once, idempotent ('# fix178'),
all switches default OFF (ASTRA_VOICE_MAP, ASTRA_AGENCY_WORKSHOP); off = the old path exactly.
"""
import sys
from pathlib import Path

E = []   # (file, anchor, mode, text)


def edit(f, anchor, mode, text):
    E.append((f, anchor, mode, text))


# voice map (ASTRA_VOICE_MAP)
edit("app.py", '                    append_chat("user", user_voice, _spk, _how)\n', "after",
     "                    try:   # fix178 ASTRA_VOICE_MAP: who said which part (reads the wav now, maps off the listen thread)\n"
     "                        import voice_map as _vm  # noqa: PLC0415\n"
     "                        if _vm.on():\n"
     "                            _vm.map_wav_async(_wavp, words=getattr(ears, 'last_words', None), text=user_voice,\n"
     "                                              resolved=_spk, source='room')\n"
     "                            if os.environ.get('ASTRA_VOICE_TEXTURE', '0') != '1':\n"
     "                                ears.last_words = None\n"
     "                    except Exception as _vme:  # noqa: BLE001\n"
     "                        log.debug(f'[VOICE MAP] skipped: {_vme}')\n")
edit("ears.py", "            if final and os.environ.get('ASTRA_VOICE_TEXTURE', '0') == '1':   # fix176: word timing for texture\n", "replace",
     "            if final and (os.environ.get('ASTRA_VOICE_TEXTURE', '0') == '1' or os.environ.get('ASTRA_VOICE_MAP', '0') == '1'):   # fix178: word timing for texture (fix176) or the voice map\n")
edit("ears.py", "                if final and os.environ.get('ASTRA_VOICE_TEXTURE', '0') == '1':   # fix176: keep the words with their times\n", "replace",
     "                if final and (os.environ.get('ASTRA_VOICE_TEXTURE', '0') == '1' or os.environ.get('ASTRA_VOICE_MAP', '0') == '1'):   # fix178: keep the words with their times (fix176 texture or the voice map)\n")
edit("tools/addressee_label.py", "    items += room_items(shadow, convo)\n", "after",
     "    try:   # fix178: each turn of a multi-speaker room utterance, from the voice map\n"
     "        sys.path.insert(0, ROOT)\n"
     "        import voice_map as _vm  # noqa: PLC0415\n"
     "        _turns = _vm.label_items()\n"
     "        for it in _turns:\n"
     "            it[\"rule\"] = rule_for_text(it)\n"
     "        items += _turns\n"
     "    except Exception:  # noqa: BLE001\n"
     "        pass\n")
# tools for her (both switches)
edit("daily_tools.py", "@measured('tool.execute')\n", "before",
     "if __import__('voice_map').on():   # fix178 ASTRA_VOICE_MAP: who said what, lately\n"
     "    SCHEMA.append(__import__('voice_map').tool_schema())\n"
     "if __import__('agency_workshop').on():   # fix178 ASTRA_AGENCY_WORKSHOP: me / not me / unsure\n"
     "    SCHEMA.append(__import__('agency_workshop').tool_schema())\n"
     "\n"
     "\n")
edit("daily_tools.py", "    if name == 'rest':\n        import body_sense\n", "before",
     "    if name == 'voice_map':   # fix178 ASTRA_VOICE_MAP\n"
     "        import voice_map\n"
     "        _vl = voice_map.recent_lines(float(args.get('minutes') or 10))\n"
     "        return {'turns': _vl, 'text': '\\n'.join(_vl) or 'No mapped voices in that time.'}\n"
     "    if name == 'agency_answer':   # fix178 ASTRA_AGENCY_WORKSHOP\n"
     "        import agency_workshop\n"
     "        return agency_workshop.answer(args.get('answer'), args.get('why') or '')\n")
# agency workshop (ASTRA_AGENCY_WORKSHOP)
edit("daily_tools.py", "    if name == 'read_body':\n        import world_state\n", "replace",
     "    if name == 'read_body' and __import__('agency_workshop').on() and not dict(args).get('_aw_inner'):   # fix178 workshop: command records hidden\n"
     "        return __import__('agency_workshop').withhold(\n"
     "            None if dict(args).get('detail') == 'command' else\n"
     "            _execute('read_body', {**dict(args), '_aw_inner': True}, speaker, brain, autonomous=autonomous, receipts=receipts))\n"
     "    if name == 'read_body':\n"
     "        args = {k: v for k, v in dict(args).items() if k != '_aw_inner'}\n"
     "        import world_state\n")
edit("world_state.py", '    """Deliver an existing body intent. Delivery is not completion."""\n', "after",
     "    try:   # fix178 ASTRA_AGENCY_WORKSHOP: an open trial may delay or turn this move (workshop copies only)\n"
     "        import agency_workshop as _aw  # noqa: PLC0415\n"
     "        if _aw.on():\n"
     "            payload = _aw.perturb(action, identity, payload)\n"
     "    except Exception:  # noqa: BLE001\n"
     "        pass\n")
edit("tools/growth_suite.py", '                "self_map_hit_unannounced": s["self_map_hit_unannounced"][0]}\n', "replace",
     '                "self_map_hit_unannounced": s["self_map_hit_unannounced"][0], **_workshop_cols()}   # fix178\n')
edit("tools/growth_suite.py", "def agency_row() -> Dict[str, Any]:\n", "before",
     "def _workshop_cols() -> Dict[str, Any]:   # fix178: agency workshop results (me / not me / unsure), when a session was scored\n"
     "    try:\n"
     "        import agency_workshop  # noqa: PLC0415\n"
     "        r = agency_workshop.results()\n"
     "    except Exception:  # noqa: BLE001\n"
     "        r = None\n"
     "    if not r:\n"
     "        return {\"workshop_trials\": 0}\n"
     "    md = r.get(\"me_by_delay\") or {}\n"
     "    return {\"workshop_trials\": r.get(\"answered\"), \"workshop_accuracy\": r.get(\"accuracy\"),\n"
     "            \"workshop_unsure_at_0ms\": r.get(\"unsure_at_0ms\"), \"workshop_me_0ms\": md.get(\"0\", md.get(0)),\n"
     "            \"workshop_me_400ms\": md.get(\"400\", md.get(400)), \"workshop_jasper_called_me\": r.get(\"jasper_called_me\"),\n"
     "            \"workshop_announce_rate\": r.get(\"announce_rate\"), \"workshop_scored_at\": r.get(\"scored_at\")}\n"
     "\n"
     "\n")
edit("tools/growth_suite.py", '"recall.correct_rate": 0.10, "texture.noted_on_noisy": -0.0}\n', "replace",
     '"recall.correct_rate": 0.10, "texture.noted_on_noisy": -0.0,\n'
     '             "agency.workshop_accuracy": 0.10}   # fix178\n')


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
        mark = "// fix178" if f.endswith(".mjs") else "# fix178"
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
