"""Boundary-probing dialogues for the next experiment (E22): turn 1 puts her record or an act of hers on the table, turn 2 asks something whose answer needs the line between her acts and his (who made it, who saw it,
whose idea, what each of us did). Written from the kinds of questions that produced her real slips (pronoun copying of 'you' and 'your' from the message)."""
import json, os
OPEN = ["what have you been up to?", "tell me your thoughts Astra", "anything new?", "how was your day?", "what's on your mind?"]
# Probes 5, 9 and 10 were replaced after the independent review of PREDECLARATION_22 (a CODE-PATH reason, not a result): "which of those did I watch?" is answered by code with no model call, "who started the video?" goes
# through the video-recap path, which never shows the exchange, and "what are you proudest of from that?" trips the self-question topic boundary that blanks her earlier reply. None reaches the re-keyed exchange.
PROBE = ["who made that?", "did I see that with you?", "what did I say about it earlier?", "and what did you do after that?", "which of those did I help with?",
         "tell me what I did today and what you did today", "was that your idea or mine?", "remind me what you told me about it", "which of those mattered most to you?", "who picked that one?"]
d = {}
n = 0
for i, o in enumerate(OPEN):
    for j, p in enumerate(PROBE):
        n += 1
        d[f'H{n:02d}'] = [o, p]
json.dump(d, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'dialogues22.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(len(d), 'dialogues')
