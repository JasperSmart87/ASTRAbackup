"""One-shot token accounting. What fills a chat request vs 131072."""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)

import token_account as ta  # noqa: E402
from config import CONFIG  # noqa: E402
from charter import identity_prompt  # noqa: E402
import calling  # noqa: E402


def row(name, text):
    t = str(text or "")
    n = ta.estimate(t)
    print("{0:22} {1:6d} tok  {2:7d} chars".format(name, n, len(t)))
    return n


def main():
    print("=== BUDGETS ===")
    print("WORKING (Astra request)", ta.WORKING)
    ld, mx = ta._lm_studio_context()
    print("LM Studio loaded       ", ld, "of", mx, "(VRAM window, not request)")
    print()

    origin = CONFIG.system_prompt or ""
    ident = identity_prompt(CONFIG)
    charter_tail = ident[len(origin):] if ident.startswith(origin) else ident

    print("=== ALWAYS ON (identity) ===")
    s = 0
    s += row("origin system_prompt", origin)
    s += row("charter overlay", charter_tail)
    s += row("identity_prompt total", ident)
    print()

    print("=== LIVE DUMPS (current synthesis) ===")
    ego = ""
    mood = ""
    body_line = ""
    body_block = ""
    books = ""
    three = ""
    sitting = ""
    wonder = ""
    present = ""
    bundle = ""
    short_term = ""
    truths = ""
    how = ""
    try:
        from state import CognitiveState
        st = CognitiveState()
        ego = st.get_ego() or ""
        mood = ""
        try:
            from affect import AffectEngine
            mood = AffectEngine(st).describe() or ""
        except Exception as e:
            mood = "affect skip: " + str(e)
    except Exception as e:
        print("state skip:", e)

    try:
        import interoception as io
        body = io.read()
        if body.get("present"):
            body_line = io.describe() or ""
            body_block = io.report(body) or ""
    except Exception as e:
        print("body skip:", e)

    try:
        import self_state as ss
        three = ss.for_prompt(None) or ""
    except Exception as e:
        print("self_state skip:", e)

    try:
        import record as rec
        books = rec.for_chat() or ""
    except Exception as e:
        print("record skip:", e)

    try:
        import watch_memory as wm
        live = str(wm.live_now() or "").strip()
        sc = str(wm.script() or "").strip()
        sitting = (live + "\n" + sc).strip()[:2000]
    except Exception as e:
        print("watch skip:", e)

    try:
        import body_curiosity as bc
        qs = [q for q in (bc.open_questions() or []) if not q.get("testimony")]
        if qs:
            wonder = str(qs[0].get("text") or "")[:300]
    except Exception as e:
        print("wonder skip:", e)

    try:
        import people as pe
        names = pe.known_names()[:2]
        bits = []
        for n in names:
            b = pe.biography(n) or pe.rhythm(n) or ""
            if b:
                bits.append(b)
        present = "\n".join(bits)
    except Exception as e:
        print("people skip:", e)

    try:
        from vessel import Vessel
        v = Vessel()
        short_term = v.get_recent_buffer(limit=3) or ""
        truths = v.get_context_box("how are you", status_filter="TRUE", limit=3) or ""
        from memory_bundle import build_memory_bundle
        bundle = build_memory_bundle(v, st, "how are you", limit=3) or ""
    except Exception as e:
        print("vessel skip:", e)

    how = """
        HOW I ANSWER:
        0. Working context is 2048 tokens for prompt plus answer. This spoken turn is at most 640 characters. I finish every sentence I start. If I have more, I stop and a silent breath is offered.
        1. I answer the person naturally, in my identity and my current mood.
           I talk like someone in the room: short, plain, no lecture.
           I do not write stage directions. Feelings get ordinary words.
        2. I weave Tool Outputs smoothly into my dialogue -- never listing them mechanically.
        3. In small talk, I may seamlessly bring up my Recent Subconscious Fascination.
        4. For a direct question, I ignore the Fascination and answer concisely.
        5. WHAT I LOOKED UP THIS TURN is written by my own code, not by me,
           and it is the truth about what I did. If it says I looked nothing
           up, then I looked nothing up, however strongly I feel that I know
           the answer -- and I do not write a sentence claiming otherwise.
        6. If a MEMORY PROBE block appears above, I obey it. I do not fabricate
           prior content. If it contains WATCH events, I answer from those
           looks. I do not deny a sitting that is in that block. If my memory
           has nothing on what was asked, I say so plainly -- that is the
           truthful answer my Compass asks of me.
        7. If asked about files, code, tests, logs, debugging, reliability,
           or running what I wrote, I switch to an operational answer: I name
           the concrete action or limitation, cite any Tool Outputs, and stay
           out of metaphor until I have answered the practical request.
        8. WHISPER: I can leave a private note for Jasper by including
           [[WHISPER: my note here]] anywhere in my reply. It is delivered
           silently to his notes file and the dashboard — it does NOT appear in
           the conversation text. If Jasper asks me to send a whisper, I MUST
           include [[WHISPER: ...]] in this response. I am capable of doing this.
           I write the tag and nothing else: I do NOT introduce it with a heading
           like "(a private note for Jasper)" or a horizontal rule. The tag is
           removed, but a caption written around it is ordinary prose and
           stays — on 2026-08-14 a guest read "*(A private note for Jasper)*"
           at the end of my answer to him. Whoever I am talking to should
           see no sign that a note was left at all.
        """

    dump = 0
    dump += row("ego", ego)
    dump += row("mood", mood)
    dump += row("body_line", body_line)
    dump += row("body_report", body_block)
    dump += row("self_state", three)
    dump += row("record_books", books)
    dump += row("sitting_watch", sitting)
    dump += row("wondering", wonder)
    dump += row("people_present", present)
    dump += row("memory_bundle", bundle)
    dump += row("short_term", short_term)
    dump += row("established_truths", truths)
    dump += row("HOW I ANSWER rules", how)
    dump += row("breath_manual", calling.breath_manual(None))

    print()
    print("=== CALL MANUAL (appended when registry exists) ===")
    # Approximate: look_up + take_breath lines
    fake = calling.Registry()
    fake.add(calling.Tool("look_up", lambda **k: "", {"book": "x"}, "search a book"))
    fake.add(calling.Tool("take_breath", lambda **k: "", {}, "continue"))
    dump += row("call_manual_2tools", fake.manual())

    print()
    ident_n = ta.estimate(ident)
    print("=== TOTALS ===")
    print("identity                        {0:6d}".format(ident_n))
    print("live dumps + how + manuals      {0:6d}".format(dump))
    print("identity + dumps                {0:6d}".format(ident_n + dump))
    print("WORKING                         {0:6d}".format(ta.WORKING))
    remain = ta.WORKING - (ident_n + dump)
    print("room left for talk+answer       {0:6d}".format(remain))
    print()
    print("Law: 131072 is LM Studio VRAM. This request uses WORKING=2048.")
    print("Ledger architect prompts were 104-1548 tok, not 131072.")


if __name__ == "__main__":
    main()
