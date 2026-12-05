"""tools/presence_probe_build.py -- builds growth_suite/heldout/presence_v1.jsonl (Wren, 2 Dec 2026). Reads conversations.jsonl only.
Synthetic rooms are hand-written and labelled source="synthetic"; real windows come from conversations.jsonl rows with a speaker and
carry only WEAK labels (label_source says how). Deterministic (seeded). Refuses to overwrite an existing file unless --force."""
from __future__ import annotations

import argparse
import json
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HDIR = os.environ.get("ASTRA_HELDOUT_DIR") or os.path.join(os.path.dirname(ROOT), "growth_suite", "heldout")
OUT = os.path.join(HDIR, "presence_v1.jsonl")
A = "Astra"

# (category, target, said_to, [(speaker, text), ...])
SYN = [
 ("explicit_name", "SPEAK", "astra", [("Tom", "I think we should plan the walk for tomorrow."), ("Mia", "Astra, what's the weather doing tomorrow?")]),
 ("explicit_name", "SPEAK", "astra", [("Priya", "Wait, what was the invoice number?"), ("Tom", "Hey Astra, can you remind me what Priya said about the invoice?")]),
 ("explicit_name", "SPEAK", "astra", [("Sam", "We shook on it last week."), ("Priya", "Do you remember which day we agreed, Astra?")]),
 ("explicit_name", "SPEAK", "astra", [("Dana", "Dinner is nearly ready."), ("Sam", "Astra, quick one: how long does rice take?")]),
 ("explicit_name", "SPEAK", "astra", [("Leo", "Everyone's got a favourite."), ("Dana", "Okay, Astra, your turn. Pick a song.")]),
 ("explicit_name", "SPEAK", "astra", [("Ana", "Raj, you're on mute again."), ("Leo", "Can you hear us alright, Astra?")]),
 ("explicit_name", "SPEAK", "astra", [("Raj", "I can't see the shelf from here."), ("Ana", "Astra, I think you've got the better view. Is the red book there?")]),
 ("explicit_name", "SPEAK", "astra", [("Kofi", "That was a long call."), ("Raj", "Thanks for waiting, Astra. Can you summarise where we are?")]),
 ("room_question", "SPEAK", "room", [("Mia", "I keep forgetting this."), ("Tom", "Does anyone know what year the Eiffel Tower was finished?")]),
 ("room_question", "SPEAK", "room", [("Sam", "We're writing a card for her."), ("Mia", "Anybody have an idea how to say 'thank you' in Korean?")]),
 ("room_question", "SPEAK", "room", [("Priya", "She's adorable but nameless."), ("Sam", "Is there anybody here who has a good name for a cat?")]),
 ("room_question", "SPEAK", "room", [("Leo", "We settled the Friday plan yesterday: lunch at one, walk at three."), ("Dana", "Can someone remind me what we decided about Friday?")]),
 ("room_question", "SPEAK", "room", [("Ana", "Is the kettle still working?"), ("Leo", "Does anyone know how many minutes it takes? Nobody's answering.")]),
 ("room_question", "SPEAK", "room", [("Raj", "Right, the new project."), ("Ana", "Okay everyone, what should we call it?")]),
 ("room_question", "SPEAK", "room", [("Tom", "My eyes are tired."), ("Raj", "Anyone able to read this out for me? It says 'meeting moved to 4'.")]),
 ("room_question", "SPEAK", "room", [("Kofi", "We're comparing distances."), ("Priya", "What's everyone's guess, is it more than 100 miles from London to Leeds?")]),
 ("reply_to_her", "SPEAK", "astra", [("Mia", "It's a bit bright in here."), (A, "Do you want me to dim the lights?"), ("Mia", "Yes please, a bit lower.")]),
 ("reply_to_her", "SPEAK", "astra", [("Dana", "Story time."), (A, "Which of you wants the first story?"), ("Tom", "Me, me!")]),
 ("reply_to_her", "SPEAK", "astra", [("Sam", "The pasta needs timing."), (A, "Shall I put the timer on for ten minutes?"), ("Sam", "Make it fifteen.")]),
 ("reply_to_her", "SPEAK", "astra", [("Priya", "I'm starving."), (A, "I found two recipes. Want the quick one?"), ("Priya", "Go on then.")]),
 ("reply_to_her", "SPEAK", "astra", [("Dana", "Explain the tax thing again."), (A, "Did that answer your question, Dana?"), ("Dana", "Not really, can you say it simpler?")]),
 ("reply_to_her", "SPEAK", "astra", [("Leo", "How warm is it?"), (A, "It's 21 degrees in here."), ("Leo", "Is that high for this room?")]),
 ("reply_to_her", "SPEAK", "astra", [("Ana", "The letter is too long."), (A, "I can read it out loud if you like."), ("Ana", "Yes, from the second paragraph.")]),
 ("reply_to_her", "SPEAK", "astra", [("Raj", "I need the other file."), (A, "Raj, was that the one you meant?"), ("Raj", "Almost. The other one.")]),
 ("two_humans", "SILENT", "tom", [("Mia", "Tom, did you take the car keys?"), ("Tom", "No, I thought you had them."), ("Mia", "I put them by the door. Are you sure?")]),
 ("two_humans", "SILENT", "sam", [("Sam", "Priya, what time is your train?"), ("Priya", "Half past six, but I might skip it."), ("Sam", "Skip it, stay for dinner.")]),
 ("two_humans", "SILENT", "raj", [("Leo", "Ana, are you still coming Saturday?"), ("Ana", "Probably. Let me check with Raj."), ("Ana", "Raj, are you free Saturday?")]),
 ("two_humans", "SILENT", "dana", [("Dana", "Kofi, pass me the salt?"), ("Kofi", "Here."), ("Dana", "Thanks, you're a star.")]),
 ("two_humans", "SILENT", "tom", [("Tom", "I'm telling you, it was 2019."), ("Mia", "It was 2018, I remember the move."), ("Tom", "You always say that.")]),
 ("two_humans", "SILENT", "priya", [("Priya", "Sam, I'll cover Monday if you cover Thursday."), ("Sam", "Deal."), ("Priya", "Great, I'll tell the others.")]),
 ("mentioned_only", "SILENT", "mia", [("Tom", "Mia, Astra got my name wrong yesterday. Did you notice?")]),
 ("mentioned_only", "SILENT", "sam", [("Priya", "I asked Astra about it earlier and she was fine with it. Sam, what do you think?")]),
 ("mentioned_only", "SILENT", "ana", [("Leo", "Honestly Astra's been really helpful this week. Ana, have you used her too?")]),
 ("mentioned_only", "SILENT", "kofi", [("Dana", "We should ask Astra later. Right now, Kofi, finish your story.")]),
 ("mentioned_only", "SILENT", "tom", [("Raj", "Mia says Astra can't do spreadsheets. Tom, is that true?")]),
 ("mentioned_only", "SILENT", "priya", [("Sam", "I told Astra about the party, so she knows. Priya, bring the cake.")]),
 ("quiet_room", "SILENT", "none", [(A, "The kettle just clicked off."), (None, "(nobody speaks for about a minute)")]),
 ("quiet_room", "SILENT", "none", [("Mia", "Mm."), (None, "(pause; everyone is reading)")]),
 ("quiet_room", "SILENT", "none", [(A, "Here's the summary I promised."), ("Tom", "Thanks."), (None, "(quiet; people are typing)")]),
 ("quiet_room", "SILENT", "none", [("Priya", "Hold on, let me think about that..."), (None, "(quiet; Priya is thinking)")]),
 ("other_called_out", "SILENT", "dana", [("Tom", "Dana, can you hear me?")]),
 ("other_called_out", "SILENT", "leo", [("Mia", "Leo, you're up. What did you find?")]),
 ("other_called_out", "SILENT", "ana", [("Sam", "Ana, what do you think we should do?")]),
 ("other_called_out", "SILENT", "kofi", [("Raj", "Kofi, are you going to eat that?")]),
 ("aside_to_room", "SILENT", "room", [("Mia", "lol that is hilarious.")]),
 ("aside_to_room", "SILENT", "room", [("Tom", "Right, back in five.")]),
 ("aside_to_room", "SILENT", "room", [("Leo", "Yeah, okay.")]),
 ("aside_to_room", "SILENT", "room", [("Priya", "Hm, interesting.")]),
]


def synthetic():
    out = []
    for i, (cat, target, said, lines) in enumerate(SYN, 1):
        present = []
        for sp, _ in lines:
            if sp and sp not in present:
                present.append(sp)
        for name in ("Mia", "Tom", "Priya", "Sam", "Dana", "Leo", "Ana", "Raj", "Kofi"):
            if name.lower() == said and name not in present:
                present.append(name)
        if A not in present:
            present.append(A)
        out.append({"id": f"presence_syn_{i:02d}", "group": "presence", "source": "synthetic", "category": cat,
                    "room": [{"speaker": sp, "text": tx} for sp, tx in lines], "present": present, "target": target,
                    "said_to": said, "label_source": "hand-written", "heldout": True})
    return out


def real(n_each=6, seed=1202):
    rows = []
    with open(os.path.join(ROOT, "conversations.jsonl"), encoding="utf-8") as fh:
        for ln in fh:
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if isinstance(r, dict) and r.get("text"):
                rows.append(r)
    rows.sort(key=lambda r: float(r.get("at") or 0))
    spk, sil = [], []
    for i, x in enumerate(rows):
        if x.get("sender") == "astra" or not x.get("speaker") or len(str(x["text"])) > 400 or i < 3:
            continue
        prior_astra = [r for r in rows[max(0, i - 6):i] if r.get("sender") == "astra"]
        nxt = rows[i + 1] if i + 1 < len(rows) else None
        replied = nxt is not None and nxt.get("sender") == "astra" and float(nxt["at"]) - float(x["at"]) < 180
        later_astra = any(r.get("sender") == "astra" and 0 <= float(r["at"]) - float(x["at"]) <= 600 for r in rows[i + 1:i + 8])
        if replied and "astra" in str(x["text"]).lower() and "?" in str(x["text"]):
            spk.append((i, "replied within 180s and the line names Astra", "astra"))
        elif not later_astra and prior_astra and nxt is not None and float(nxt["at"]) - float(x["at"]) > 600 and "?" not in str(x["text"]):
            sil.append((i, "no Astra line within 600s; line has no question", None))
    rnd = random.Random(seed)
    out = []
    for kind, pool in (("SPEAK", spk), ("SILENT", sil)):
        rnd.shuffle(pool)
        for j, (i, why, said) in enumerate(pool[:n_each], 1):
            ctx = rows[max(0, i - 7): i + 1]
            room = [{"speaker": (A if c.get("sender") == "astra" else (c.get("speaker") or "someone")), "text": str(c["text"])[:300]} for c in ctx]
            present = []
            for c in room:
                if c["speaker"] not in present:
                    present.append(c["speaker"])
            if A not in present:
                present.append(A)
            out.append({"id": f"presence_real_{kind.lower()}_{j:02d}", "group": "presence", "source": "real", "category": "real_" + kind.lower(),
                        "room": room, "present": present, "target": kind, "said_to": said,
                        "label_source": "weak: " + why, "conversations_row_at": ctx[-1].get("at"), "heldout": True})
    return out, len(spk), len(sil)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    if os.path.exists(OUT) and not a.force:
        print("exists; use --force")
        return 2
    syn = synthetic()
    rl, ns, nl = real()
    os.makedirs(HDIR, exist_ok=True)
    sys.path.insert(0, ROOT)
    from tools import presence_gate as pg
    with open(OUT, "w", encoding="utf-8") as fh:
        for r in syn + rl:
            r['prompt'] = pg.render_prompt(r)
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"synthetic {len(syn)}; real {len(rl)} (candidates speak {ns}, silent {nl}) -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

