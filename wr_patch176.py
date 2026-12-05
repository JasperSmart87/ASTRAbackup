"""wr_patch176.py -- fix176 anchor patcher (Wren, 30 Nov 2026). Applies the growth batch hooks to a tree.

  python wr_patch176.py <tree> --check     anchors only; exit 1 if any anchor is missing or not unique
  python wr_patch176.py <tree> --apply     write (each edit once; an already-patched file is left alone)
Every hook is behind its own switch (default OFF): with all fix176 switches unset the patched code takes exactly the
old path. Markers: '# fix176' (py) / '// fix176' (js), used for idempotence.
"""
import sys
from pathlib import Path

E = []   # (file, anchor, mode, text)  mode: after | before | replace


def edit(f, anchor, mode, text):
    E.append((f, anchor, mode, text))


# ---------------------------------------------------------------- (a) body state in view
edit("proprioception.py", '        "selfTouch": _cur_touch,\n', "after",
     '        **({"hands": __import__("move_intent").clean_hands(p.get("hands"))}   # fix176 ASTRA_BODY_STATE_VIEW\n'
     '           if os.environ.get("ASTRA_BODY_STATE_VIEW", "0") == "1" and isinstance(p.get("hands"), dict) else {}),\n')
edit("body_sense.py", "        motor['learning']=learning_view(skeleton.get('schema'))\n", "after",
     "        if os.environ.get('ASTRA_BODY_STATE_VIEW', '0') == '1' and isinstance(skeleton.get('hands'), dict):   # fix176\n"
     "            motor['hands']=__import__('move_intent').hands_packet(skeleton.get('hands'), now)\n")
edit("grounded_present.py", "    if skeletal.get('available') and body_sense.posture_settled_on():\n        _posture(out, skeletal)\n", "after",
     "    if skeletal.get('available') and isinstance(skeletal.get('hands'), dict) and skeletal['hands'].get('words'):   # fix176 ASTRA_BODY_STATE_VIEW\n"
     "        out['hands'] = skeletal['hands']['words']\n"
     "    try:   # fix176 ASTRA_MOVE_INTENT: my last announced moves, intent -> expected -> what happened\n"
     "        import move_intent as _mi  # noqa: PLC0415\n"
     "        _mf = _mi.fact_lines(now)\n"
     "        if _mf:\n"
     "            out['my_recent_moves'] = _mf\n"
     "    except Exception:  # noqa: BLE001\n"
     "        pass\n")
edit("app.py", '("hands_empty_unless_asked", "ASTRA_HANDS_EMPTY_UNLESS_ASKED"),\n', "after",
     '                                                        ("body_state_view", "ASTRA_BODY_STATE_VIEW"),   # fix176: hands report for her body view\n')
edit("static/js/astra_vessel_glb.mjs", "  function _carriedKind() {\n", "before",
     "  /* fix176 ASTRA_BODY_STATE_VIEW: what her hands hold, touch or reach for, and how the last hand/move ended.\n"
     "   * Rides on the proprioception report so the server can put it in her view before she picks a move. */\n"
     "  function _handsNow() {   // fix176\n"
     "    let carrying = null; try { carrying = _carriedKind(); } catch (_) { carrying = null; }\n"
     "    const li = _lastIntent, now = Date.now() / 1000;\n"
     "    const touching = li && li.verb === \"hand_contact\" && li.outcome === \"touched\" && now - (li.at || 0) < 15 ? String(li.id || \"\") : null;\n"
     "    let reaching = null; try { reaching = _hc && _hc.id ? String(_hc.id) : null; } catch (_) { reaching = null; }\n"
     "    return { carrying: carrying ? String(carrying) : null, touching, reaching, at: now,\n"
     "      last: li ? { verb: String(li.verb || \"\"), id: String(li.id || \"\"), outcome: String(li.outcome || \"\"),\n"
     "                   source: String(li.source || \"\"), at: typeof li.at === \"number\" ? li.at : null } : null };\n"
     "  }\n")
edit("static/js/astra_vessel_glb.mjs", "        snap.bodySchema = bs.schema;\n", "after",
     "        if (settings.body_state_view && snap.proprioception) {   // fix176 ASTRA_BODY_STATE_VIEW\n"
     "          try { snap.proprioception = { ...snap.proprioception, hands: _handsNow() }; } catch (_hn) { /* optional */ }\n"
     "        }\n")

# ---------------------------------------------------------------- (a) announced moves
edit("world_state.py", "    deadline = time.monotonic() + (pad_answer_s() if action in PAD_OPS else 10)", "before",
     "    try:   # fix176 ASTRA_MOVE_INTENT: the move is logged with her words (if any) and the body before\n"
     "        import move_intent as _mi  # noqa: PLC0415\n"
     "        _mi.announce(command)\n"
     "    except Exception:  # noqa: BLE001\n"
     "        pass\n")
edit("world_state.py", "            return {'queued':True, 'completed':result['movement_completed'], 'command':command,\n", "before",
     "            try:   # fix176 ASTRA_MOVE_INTENT: expected vs what happened, back in the tool result\n"
     "                result = {**result, **__import__('move_intent').settle(command, result)}\n"
     "            except Exception:  # noqa: BLE001\n"
     "                pass\n")
edit("world_state.py", "    return {'queued': True, 'completed': False, 'command': command, 'delivery': delivery, **result,\n", "before",
     "    try:   # fix176 ASTRA_MOVE_INTENT: no answer in time is 'unclear', never a match\n"
     "        result = {**result, **__import__('move_intent').settle(command, result)}\n"
     "    except Exception:  # noqa: BLE001\n"
     "        pass\n")
edit("daily_tools.py", "        result = world_state.tool(**args)\n", "replace",
     "        import move_intent as _mi  # fix176 ASTRA_MOVE_INTENT: her optional intend / expect words\n"
     "        _mi_i, _mi_e = args.pop('intend', None), args.pop('expect', None)\n"
     "        if _mi.on() and args.get('action') == 'pad' and (_mi_i or _mi_e):\n"
     "            args['inputs'], _mi_i, _mi_e = _mi.join(args.get('inputs'), _mi_i, _mi_e), None, None\n"
     "        with _mi.pending(_mi_i if _mi.on() else None, _mi_e if _mi.on() else None):\n"
     "            result = world_state.tool(**args)\n")
edit("daily_tools.py", "    if name == 'pad':   # controller_primary_pkg", "after_line",
     "        args = dict(args)   # fix176 ASTRA_MOVE_INTENT: her words ride on the inputs; body_pad.world_pad splits them\n"
     "        _mi_i, _mi_e = args.pop('intend', None), args.pop('expect', None)\n"
     "        if (_mi_i or _mi_e) and __import__('move_intent').on():\n"
     "            args['inputs'] = __import__('move_intent').join(args.get('inputs'), _mi_i, _mi_e)\n")
edit("daily_tools.py", "@measured('tool.execute')\n", "before",
     "if __import__('move_intent').on():   # fix176 ASTRA_MOVE_INTENT: optional intend / expect on the move tools\n"
     "    for _tool in SCHEMA:\n"
     "        if _tool['function']['name'] in ('world', 'pad'):\n"
     "            _tool['function']['parameters']['properties'].update(__import__('move_intent').tool_props())\n"
     "if __import__('voice_texture').on():   # fix176 ASTRA_VOICE_TEXTURE: recall how a remembered moment sounded\n"
     "    SCHEMA.append(__import__('voice_texture').tool_schema())\n"
     "\n"
     "\n")
edit("daily_tools.py", "    if name == 'rest':\n        import body_sense\n", "before",
     "    if name == 'recall_texture':   # fix176 ASTRA_VOICE_TEXTURE\n"
     "        import voice_texture\n"
     "        return voice_texture.recall(**{k: v for k, v in dict(args).items() if k in ('query', 'speaker', 'moment_id', 'n')})\n")
edit("body_pad.py", "    (world_state.command -> action_outbox -> /vessel/command), and returns the body's own readback.\"\"\"\n", "after",
     "    try:   # fix176 ASTRA_MOVE_INTENT: a [[MOVE: pad ... | intend: ... | expect: ...]] line keeps her words\n"
     "        import move_intent as _mi  # noqa: PLC0415\n"
     "        if _mi.on() and isinstance(text, str) and _mi.split(text)[1:] != (None, None):\n"
     "            _cmd, _ii, _ee = _mi.split(text)\n"
     "            with _mi.pending(_ii, _ee):\n"
     "                return world_pad(_cmd)\n"
     "    except Exception:  # noqa: BLE001\n"
     "        pass\n")

# ---------------------------------------------------------------- (b) voice texture
edit("ears.py", "            return self.model.transcribe(src, **kw)\n", "replace",
     "            if final and os.environ.get('ASTRA_VOICE_TEXTURE', '0') == '1':   # fix176: word timing for texture\n"
     "                kw['word_timestamps'] = True\n"
     "            return self.model.transcribe(src, **kw)\n")
edit("ears.py", "                segments, info = _run(bool(final))\n", "after",
     "                if final and os.environ.get('ASTRA_VOICE_TEXTURE', '0') == '1':   # fix176: keep the words with their times\n"
     "                    segments = list(segments)\n"
     "                    self.last_words = [{'word': w.word, 'start': w.start, 'end': w.end, 'probability': w.probability}\n"
     "                                       for s in segments for w in (getattr(s, 'words', None) or [])]\n")
edit("app.py", '                    append_chat("user", user_voice, _spk, _how)\n', "after",
     "                    try:   # fix176 ASTRA_VOICE_TEXTURE: how it sounded, kept with the words (off the listen thread)\n"
     "                        import voice_texture as _vt  # noqa: PLC0415\n"
     "                        if _vt.on():\n"
     "                            _vt.capture_async(_wavp, words=getattr(ears, 'last_words', None), text=user_voice,\n"
     "                                              speaker=_spk, how=_how, source='room')\n"
     "                            ears.last_words = None\n"
     "                    except Exception as _vte:  # noqa: BLE001\n"
     "                        log.debug(f'[TEXTURE] skipped: {_vte}')\n")
edit("person_memory.py", "    if modality not in ('face', 'voice') or not isinstance(allowed, bool):\n", "replace",
     "    _mods = ('face', 'voice') + (('voice_texture',) if os.environ.get('ASTRA_VOICE_TEXTURE', '0') == '1' else ())   # fix176\n"
     "    if modality not in _mods or not isinstance(allowed, bool):\n")
edit("person_memory.py", "            if modality == 'voice':\n                import voices\n", "before",
     "            if modality == 'voice_texture':   # fix176: withdrawn consent removes her raw texture clips of them\n"
     "                import voice_texture\n"
     "                voice_texture.delete_clips(name)\n")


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
        mark = "// fix176" if f.endswith(".mjs") else "# fix176"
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
