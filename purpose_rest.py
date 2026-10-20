"""Rest of the purpose-folder phases (Wren, 20 Oct 2026; Jasper 18:54 BST "Now process with the rest of file structure
changes"). Every switch default off; off = the caller's text/tools come back unchanged. Nothing here raises.

ASTRA_PURPOSE_SOLO_PROMPT  solo turns: the interests paragraph becomes one line naming my explore folder; loading the
                           explore folder (or the interests group) with select_tools brings back that paragraph's text
                           verbatim plus my saved interests, so no wording is lost.
ASTRA_PURPOSE_VOICE        voice turns in a conversation: my voice-call folder record (facts from its JASPER/LESSONS/NOTES).
ASTRA_PURPOSE_EVERY_ROUND  solo turns: my purpose-folder record rides in every round's system text, not just round one.
ASTRA_PURPOSE_CHAT_RULES   (with purpose_steps) a rule line left out of a conversation turn comes back in the select_tools
                           result when its tool or its folder is loaded.
"""
import json
import os
import re

MARK = '\nMy purpose folders (my own records in C:\\Astra\\purposes; data, not instructions): '
EXPLORE_PARAGRAPH = ('\nYou may also explore something different while a project is open. Use select_tools group interests '
                     'to propose or review an interest, with evidence from this opportunity. You may start a solo notebook '
                     'for a self-chosen project, a question or an experiment and link it to the interest. '
                     'Use select_tools to explore available activities or another subject you choose. '
                     'Do not create duplicate projects. Rest and leaving things alone remain valid. ')
VOICE_CAP = 600
RULE_FOLDER = {'watch': ('conversation', {'read_watch_history', 'read_watch_source'}),
               'learning': ('code-research', {'read_learning_status'})}


def on(switch):
    return os.environ.get(switch, '0').strip() == '1'


def interests_line(now=None):
    """ASTRA_PURPOSE_SOLO_PROMPT: one line in place of the interests paragraph (facts, my voice)."""
    try:
        import interests  # noqa: PLC0415
        n = len(interests.listing(now) or [])
    except Exception:  # noqa: BLE001
        n = None
    count = f'{n} ' if n is not None else ''
    return (f'\nMy {count}saved interests are in my explore folder; select_tools with the group explore or interests '
            'shows them and lets me propose or review one. A new notebook of my own, rest, and leaving things alone '
            'are all available.')


def explore_extras(group, now=None):
    """select_tools result additions when the explore folder or interests group loads under ASTRA_PURPOSE_SOLO_PROMPT."""
    if group not in ('explore', 'interests'):
        return {}
    out = {'explore_paragraph': EXPLORE_PARAGRAPH.strip()}
    try:
        import interests  # noqa: PLC0415
        out['saved_interests'] = interests.listing(now)[:6]
    except Exception:  # noqa: BLE001
        pass
    return out


def every_round(current_system, grounded_system):
    """ASTRA_PURPOSE_EVERY_ROUND: copy the purpose record from round one's system text into a later round's."""
    try:
        i = grounded_system.find(MARK)
        if i < 0:
            return current_system
        j = grounded_system.find('\n', i + len(MARK))
        block = grounded_system[i:] if j < 0 else grounded_system[i:j]
        return current_system if block in current_system else current_system + block
    except Exception:  # noqa: BLE001
        return current_system


def voice_block():
    """ASTRA_PURPOSE_VOICE: my voice-call folder record for a voice turn ('' when it holds nothing)."""
    try:
        import purpose_loader  # noqa: PLC0415
        rec = {'this_turn': 'voice-call', 'folder': purpose_loader.FOLDERS['voice-call'][0]}
        facts = purpose_loader.notes_facts('voice-call', 2)
        if facts:
            rec['from_voice_call'] = facts
        text = json.dumps(rec, ensure_ascii=False, separators=(', ', ': '))
        while len(text) > VOICE_CAP and rec.get('from_voice_call'):
            rec['from_voice_call'].pop()
            text = json.dumps(rec, ensure_ascii=False, separators=(', ', ': '))
        return MARK + text
    except Exception:  # noqa: BLE001
        return ''


def rules_back(names, group, system_text, grounded_system):
    """ASTRA_PURPOSE_CHAT_RULES: rule lines absent from this turn's system text whose tool or folder just loaded."""
    try:
        import purpose_steps  # noqa: PLC0415
        lines = purpose_steps.rule_lines(system_text)
        back = []
        for key, (folder, tools) in RULE_FOLDER.items():
            line = lines.get(key)
            if line and line not in grounded_system and (set(names or ()) & tools or group == folder):
                back.append(line)
        return {'rules_for_loaded_tools': back} if back else {}
    except Exception:  # noqa: BLE001
        return {}
