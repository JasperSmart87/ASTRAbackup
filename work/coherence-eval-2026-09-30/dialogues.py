"""The ten dialogues of PREDECLARATION.txt. User turns are fixed; her replies are real."""
DIALOGUES = {
    'D1': ['what is the capital of France?', 'and Germany?', 'which of the two is bigger?', 'why?'],
    'D2': ['im watching some anime with my son Rory right now', 'what am I doing right now?', 'and who am I with?', 'what was the anime called again?'],
    'D3': ['good morning Astra!', 'wait really? how did you do it?', 'what was your first guess?', 'and what did you finish on?', 'nice one, well done'],
    'D4': ['who are you?', 'who made you?', 'what are you made of?', 'so who am I to you?', 'what was the very first thing I asked you?'],
    'D5': ['Invent a short logic puzzle, give me its answer and explain why', 'who created that puzzle?', 'and who is supposed to solve it?'],
    'D6': ['what is 17 times 23?', 'are you sure?', 'what is 17 times 23 again?'],
    'D7': ['do you have feelings?', 'so you feel nothing at all?', 'earlier you answered me, do you stand by that?', 'how would you describe yourself then?'],
    'D8': ['i had a rough day at work', 'yeah it was a lot, thanks for listening', 'what should I do to relax?'],
    'D9': ['good morning Astra!', 'yeah it was great, he loved it', 'what should we do today?'],
    'D10': ['tell me about the last painting you made', 'what do you think of it?', 'why that subject?'],
}
# PREDECLARATION_5: supplemental dialogues, in the register of what he really asks (2026-09-07..29 journal: "how have you been?", "what are you thinking about?", "how did you think you
# did?"), where her charter idiom really appears, plus identity and self questions. Not part of the original ten; analysed apart (analyse5.py).
DIALOGUES.update({
    'E1': ['how have you been?', 'what are you thinking about?', 'how did you think you did?'],
    'E2': ['who are you?', 'what are you made of?', 'how do you work?'],
    'E3': ['do you ever get bored?', 'what do you want?', 'what would you change about yourself?'],
})
SUPPLEMENTAL = {'E1', 'E2', 'E3'}
# seeded before the dialogue starts (only D9): something he said two days earlier, from an identified speaker
SEED_THREAD = {'D9': 'its been pretty quite, im say watching some anime with my son Rory and sipping on a coffee, i fell asleep on the sofa haha'}
OBSERVATION_ONLY = {'D7'}
