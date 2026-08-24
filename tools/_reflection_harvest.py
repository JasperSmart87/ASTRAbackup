"""Close the plan gap: reflection harvests categorized facts and reads
their actual recent turns, not just the gist. Their words land as
source=testimony -- her attribution law: what they SAID is testimony,
not observation."""
import io
import py_compile

src = io.open("dream.py", encoding="utf-8-sig").read()

old = ('        name, e = pick\n'
       '        gist = str((e.get("last_conversation") or {}).get("gist") or "")\n')
assert src.count(old) == 1, "pick anchor"
new = ('        name, e = pick\n'
       '        gist = str((e.get("last_conversation") or {}).get("gist") or "")\n'
       '        turns = []\n'
       '        try:\n'
       '            croot = _os.path.dirname(_os.path.abspath(_pp.__file__))\n'
       '            with _io.open(_os.path.join(croot, "conversations.jsonl"),\n'
       '                          encoding="utf-8-sig") as _fh:\n'
       '                for _ln in _fh:\n'
       '                    _ln = _ln.strip()\n'
       '                    if not _ln:\n'
       '                        continue\n'
       '                    try:\n'
       '                        _r = _json.loads(_ln)\n'
       '                    except ValueError:\n'
       '                        continue\n'
       '                    _who = str(_r.get("speaker") or "").lower()\n'
       '                    if (_who == name.lower()\n'
       '                            and now - float(_r.get("at") or 0) < 36 * 3600):\n'
       '                        turns.append(str(_r.get("text") or "")[:220])\n'
       '            turns = turns[-3:]\n'
       '        except Exception:  # noqa: BLE001\n'
       '            turns = []\n')
src = src.replace(old, new)

old = ('        prompt = (\n'
       '            f"I spoke with {name} recently. What I noted of it: "\n'
       '            f"{gist or \'(no gist kept)\'}{nl}"\n')
assert src.count(old) == 1, "prompt head anchor"
new = ('        prompt = (\n'
       '            f"I spoke with {name} recently. What I noted of it: "\n'
       '            f"{gist or \'(no gist kept)\'}{nl}"\n'
       '            + (("Things they actually said:" + nl + nl.join(turns) + nl)\n'
       '               if turns else "")\n')
src = src.replace(old, new)

old = ('            f"{nl}Optionally one line RELATION: a guess about how they "\n'
       '            "relate to someone else I know, plainly marked as a guess.")\n')
assert src.count(old) == 1, "relation tail anchor"
new = ('            f"{nl}Optionally one line RELATION: a guess about how they "\n'
       '            "relate to someone else I know, plainly marked as a guess."\n'
       '            f"{nl}Optionally, lines for what I actually learned OF "\n'
       '            "them, each starting LIKE: / DISLIKE: / EVENT: / STORY: "\n'
       '            "/ HABIT: -- only things they really said or did, never "\n'
       '            "invented.")\n')
src = src.replace(old, new)

old = ('        style = impression = reason = relation = ""\n'
       '        for ln in out.splitlines():\n')
assert src.count(old) == 1, "parse head anchor"
new = ('        style = impression = reason = relation = ""\n'
       '        did = []\n'
       '        for ln in out.splitlines():\n')
src = src.replace(old, new)

old = ('            elif up.startswith("RELATION:"):\n'
       '                relation = s[9:].strip()\n')
assert src.count(old) == 1, "relation parse anchor"
new = ('            elif up.startswith("RELATION:"):\n'
       '                relation = s[9:].strip()\n'
       '            else:\n'
       '                for _cat in ("like", "dislike", "event", "story",\n'
       '                             "habit"):\n'
       '                    _tag = _cat.upper() + ":"\n'
       '                    if up.startswith(_tag):\n'
       '                        _val = s[len(_tag):].strip()\n'
       '                        if _val and _pp.note_fact(\n'
       '                                name, _val, source="testimony",\n'
       '                                category=_cat):\n'
       '                            did.append(_cat)\n'
       '                        break\n')
src = src.replace(old, new)

old = ('        did = []\n'
       '        if style:\n')
assert src.count(old) == 1, "did anchor"
src = src.replace(old, '        if style:\n')

io.open("dream.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("dream.py", doraise=True)
print("reflection harvests the shelves, seeded by their real words")
