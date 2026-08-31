"""Watch-mode overlay (Jasper's reference layout, live):

- app pushes a `watch` SSE event on/off so the vessel knows a sitting
  started;
- while watching she PLANTS -- no self-wandering (the reducedMotion
  precedent: alive and responsive, not roaming) -- posture, gesture and
  idle emotion stay;
- overlay mode grows a slim reply pill: type to her over the video
  without touching the window layout (F8 still toggles click-through);
- the overlay window docks itself to the watched window's corner and
  follows if that window moves; a hand-parked spot is respected until
  the target moves again.
"""
import io
import py_compile

# ---------------- app.py: the watch event reaches the vessel ----------------
src = io.open("app.py", encoding="utf-8-sig").read()
old = '            log.info("[WATCH] off")\n'
assert src.count(old) == 1, "watch off anchor"
src = src.replace(old, old + '            push_event("watch", {"on": False})\n')
old = '        log.info("[WATCH] on: " + str(_WATCH.get("title") or ""))\n'
assert src.count(old) == 1, "watch on anchor"
src = src.replace(old, old + (
    '        push_event("watch", {"on": True,\n'
    '                             "title": str(_WATCH.get("title") or "")})\n'))
io.open("app.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("app.py", doraise=True)
print("app: watch events pushed")

# ---------------- glb: plant while watching, stay expressive ----------------
p = "static/js/astra_vessel_glb.mjs"
src = io.open(p, encoding="utf-8-sig").read()
old = "  let reducedMotion = false;\n"
assert src.count(old) == 1
new = ("  let reducedMotion = false;\n"
       "  /* Watching (a sitting is on): she PLANTS -- no self-wandering,\n"
       "   * same damping as reduced motion -- but posture, gesture and idle\n"
       "   * emotion stay. Static, still expressive (Jasper, 2026-08-24). */\n"
       "  let watchMode = false;\n"
       "  function applyWatchMode(on) {\n"
       "    watchMode = !!on;\n"
       "    document.documentElement.classList.toggle(\"watch-mode\", watchMode);\n"
       "    try {\n"
       "      if (typeof loco !== \"undefined\" && loco) {\n"
       "        loco.autoWander = !reducedMotion && !watchMode;\n"
       "        if (watchMode) loco.goTo(loco.pos.x, loco.pos.z);\n"
       "      }\n"
       "    } catch (_) {}\n"
       "  }\n")
src = src.replace(old, new)

old = "      loco.autoWander = !reducedMotion;\n"
assert src.count(old) == 1, "autoWander anchor"
src = src.replace(old, "      loco.autoWander = !reducedMotion && !watchMode;\n")

old = '          } else if (msg.type === "astra-mood" || msg.type === "mood") {\n'
assert src.count(old) == 1, "mood branch anchor"
new = ('          } else if (msg.type === "watch") {\n'
       '            applyWatchMode(!!(msg.data && msg.data.on));\n'
       '          } else if (msg.type === "astra-mood" || msg.type === "mood") {\n')
src = src.replace(old, new)
io.open(p, "w", encoding="utf-8", newline="\n").write(src)
b = io.open(p, encoding="utf-8-sig").read()
assert b.count("{") == b.count("}") and b.count("(") == b.count(")")
print("glb: watch plants her, braces balanced")

# ---------------- chat: slim reply pill in overlay mode ---------------------
p = "static/js/astra_vessel_chat.mjs"
src = io.open(p, encoding="utf-8-sig").read()
old = "  if (overlay) setOpen(false);\n"
assert src.count(old) == 1
new = ("  if (overlay) {\n"
       "    // Overlay rides other windows: a slim reply pill, no log --\n"
       "    // type to her in place, the video never shifts.\n"
       "    panel.classList.add(\"slim\");\n"
       "    setOpen(true);\n"
       "  }\n")
src = src.replace(old, new)
io.open(p, "w", encoding="utf-8", newline="\n").write(src)
b = io.open(p, encoding="utf-8-sig").read()
assert b.count("{") == b.count("}") and b.count("(") == b.count(")")
print("chat: slim pill in overlay")

# ---------------- vessel.html: overlay chat visible + pill styling ----------
p = "templates/vessel.html"
src = io.open(p, encoding="utf-8-sig").read()
old = ("    body.mode-overlay #vessel-debug,\n"
       "    body.mode-overlay #vessel-chat,\n"
       "    body.mode-overlay #vessel-sees,\n")
assert src.count(old) == 1, "hide-list anchor"
new = ("    body.mode-overlay #vessel-debug,\n"
       "    body.mode-overlay #vessel-sees,\n")
src = src.replace(old, new)

old = "    body.mode-overlay #vessel-overlays { bottom: 18px; width: min(90%, 560px); }\n"
assert src.count(old) == 1, "old overlays anchor"
new = ("    body.mode-overlay #vessel-overlays { bottom: 64px; width: min(90%, 560px); }\n"
       "    /* Slim reply pill: over the video, no log, no layout shift. */\n"
       "    body.mode-overlay #vessel-chat.slim {\n"
       "        left: 50%; top: auto; bottom: 10px; transform: translateX(-50%);\n"
       "        width: min(94%, 560px); background: none; padding: 0;\n"
       "        pointer-events: none; }\n"
       "    body.mode-overlay #vessel-chat.slim #vessel-chat-log,\n"
       "    body.mode-overlay #vessel-chat.slim #vessel-chat-toggle,\n"
       "    body.mode-overlay #vessel-chat.slim #vessel-chat-wait {\n"
       "        display: none !important; }\n"
       "    body.mode-overlay #vessel-chat.slim #vessel-chat-form {\n"
       "        pointer-events: auto; display: flex; gap: 6px; }\n"
       "    body.mode-overlay #vessel-chat.slim #vessel-chat-input {\n"
       "        flex: 1; background: rgba(8, 10, 16, 0.78);\n"
       "        border: 1px solid rgba(200, 180, 230, 0.35); border-radius: 999px;\n"
       "        color: #f2ecfd; padding: 9px 16px; font: 14px/1.3 \"Segoe UI\",\n"
       "        system-ui, sans-serif; outline: none; }\n"
       "    body.mode-overlay #vessel-chat.slim #vessel-chat-send {\n"
       "        border-radius: 999px; padding: 9px 14px; }\n")
src = src.replace(old, new)
io.open(p, "w", encoding="utf-8", newline="\n").write(src)
b = io.open(p, encoding="utf-8-sig").read()
assert b.count("{") == b.count("}")
print("vessel.html: pill styled, braces balanced")

# ---------------- vessel_overlay.py: dock to the watched window -------------
p = "vessel_overlay.py"
src = io.open(p, encoding="utf-8-sig").read()
old = ("    def after_start() -> None:\n"
       "        state[\"hwnd\"] = _hwnd_of(window)\n"
       "        apply(False)\n"
       "        threading.Thread(target=hotkeys, daemon=True).start()\n")
assert src.count(old) == 1, "after_start anchor"
new = ("    def dock_to_watch() -> None:\n"
       "        \"\"\"While a Watch sitting is on, sit in the watched window's\n"
       "        corner and follow it when it moves. A hand-parked spot is\n"
       "        respected until the target window itself moves again.\"\"\"\n"
       "        import json as _json\n"
       "        user32 = ctypes.windll.user32\n"
       "\n"
       "        class RECT(ctypes.Structure):\n"
       "            _fields_ = [(\"left\", wintypes.LONG), (\"top\", wintypes.LONG),\n"
       "                        (\"right\", wintypes.LONG), (\"bottom\", wintypes.LONG)]\n"
       "        last = {\"rect\": None, \"on\": False}\n"
       "        W, H = 480, 820\n"
       "        while True:\n"
       "            time.sleep(2.0)\n"
       "            try:\n"
       "                with urllib.request.urlopen(\n"
       "                        \"http://127.0.0.1:5000/api/watch\", timeout=2) as r:\n"
       "                    st = _json.loads(r.read().decode(\"utf-8\", \"replace\"))\n"
       "            except Exception:\n"
       "                continue\n"
       "            on = bool(st.get(\"on\"))\n"
       "            hw = int(st.get(\"hwnd\") or 0)\n"
       "            if not on or not hw:\n"
       "                last[\"on\"] = False\n"
       "                continue\n"
       "            rc = RECT()\n"
       "            if not user32.GetWindowRect(hw, ctypes.byref(rc)):\n"
       "                continue\n"
       "            rect = (rc.left, rc.top, rc.right, rc.bottom)\n"
       "            if last[\"on\"] and rect == last[\"rect\"]:\n"
       "                continue\n"
       "            last[\"on\"] = True\n"
       "            last[\"rect\"] = rect\n"
       "            oh = state[\"hwnd\"] or _hwnd_of(window)\n"
       "            state[\"hwnd\"] = oh\n"
       "            if not oh:\n"
       "                continue\n"
       "            x = max(rc.left, rc.right - W - 12)\n"
       "            y = max(rc.top, rc.bottom - H - 12)\n"
       "            user32.MoveWindow(oh, x, y, W, H, True)\n"
       "            print(f\"[overlay] docked to the watched window at {x},{y}\")\n"
       "\n"
       "    def after_start() -> None:\n"
       "        state[\"hwnd\"] = _hwnd_of(window)\n"
       "        apply(False)\n"
       "        threading.Thread(target=hotkeys, daemon=True).start()\n"
       "        threading.Thread(target=dock_to_watch, daemon=True).start()\n")
src = src.replace(old, new)
io.open(p, "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile(p, doraise=True)
print("overlay: docks to the watched window")
