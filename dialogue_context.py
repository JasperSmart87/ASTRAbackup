"""Typed conversation boundaries carried by trusted input adapters.

Display names and transcript prose never select a scope. Old records without
a boundary remain available locally, but are not disclosed into Discord.
This module performs no file, network, or model operations.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json
import re

_CURRENT = ContextVar('astra_dialogue_context', default=None)
_ID = re.compile(r'[1-9][0-9]{0,19}\Z')
_COLUMN = re.compile(r'[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?\Z')


def normalize(context=None):
    if context is None:
        return {'kind': 'local'}
    if not isinstance(context, dict):
        raise ValueError('Conversation context must be an object.')
    if context == {'kind': 'local'}:
        return {'kind': 'local'}
    fields = {'kind', 'guild_id', 'channel_id', 'private', 'audience_ids'}
    if set(context) != fields or context.get('kind') != 'discord':
        raise ValueError('Incomplete Discord conversation boundary.')
    guild, channel = context['guild_id'], context['channel_id']
    private, audience = context['private'], context['audience_ids']
    if (not isinstance(channel, str) or not _ID.fullmatch(channel)
            or not isinstance(guild, str) or type(private) is not bool
            or not isinstance(audience, list) or len(audience) > 32
            or any(not isinstance(uid, str) or not _ID.fullmatch(uid) for uid in audience)):
        raise ValueError('Invalid Discord conversation boundary.')
    if private:
        if guild or not audience:
            raise ValueError('A private conversation needs its measured audience, without a guild.')
    elif not _ID.fullmatch(guild) or audience:
        raise ValueError('A server room needs its guild and channel identities.')
    return {'kind': 'discord', 'guild_id': guild, 'channel_id': channel,
            'private': private, 'audience_ids': sorted(set(audience))}


def current():
    return normalize(_CURRENT.get())


def scope_key(context=None):
    value = current() if context is None else normalize(context)
    if value['kind'] == 'local':
        return 'local'
    packed = json.dumps(value, sort_keys=True, separators=(',', ':'))
    return 'discord:' + hashlib.sha256(packed.encode('utf-8')).hexdigest()


@contextmanager
def use(context):
    token = _CURRENT.set(normalize(context))
    try:
        yield current()
    finally:
        _CURRENT.reset(token)


def matches(record_context, context=None):
    try:
        # Missing metadata is never silently assigned to a remote audience.
        return scope_key(normalize(record_context)) == scope_key(context)
    except ValueError:
        return False


def visible(record, context=None):
    """Local administration can inspect preserved records; remote reads are exact."""
    target = current() if context is None else normalize(context)
    if target['kind'] == 'local':
        return True
    return (isinstance(record, dict)
            and matches(record.get('dialogue_context'), target)
            and record.get('dialogue_scope') == scope_key(target))


def metadata(context=None):
    value = current() if context is None else normalize(context)
    return {'dialogue_context': value, 'dialogue_scope': scope_key(value)}


def sql_filter(column='data', context=None):
    if not isinstance(column, str) or not _COLUMN.fullmatch(column):
        raise ValueError('Invalid conversation column.')
    target = current() if context is None else normalize(context)
    key = scope_key(target)
    path = "json_extract(" + column + ", '$.dialogue_scope')"
    clause, params = "COALESCE(" + path + ", 'local')=?", [key]
    if target['kind'] == 'discord':
        base = column + ", '$.dialogue_context"
        clause += " AND json_type(" + base + "')='object'"
        clause += " AND (SELECT count(*) FROM json_each(json_extract(" + base + "')))=5"
        for field in ('kind', 'guild_id', 'channel_id'):
            clause += " AND json_type(" + base + "." + field + "')='text'"
            clause += " AND json_extract(" + base + "." + field + "')=?"
            params.append(target[field])
        clause += " AND json_type(" + base + ".private')=?"
        params.append('true' if target['private'] else 'false')
        clause += " AND json_type(" + base + ".audience_ids')='array'"
        clause += " AND json_extract(" + base + ".audience_ids')=?"
        params.append(json.dumps(target['audience_ids'], separators=(',', ':')))
    return clause, params


def origin_metadata(record):
    """Preserve an import's original scope; partial metadata never upgrades it."""
    has_context, has_key = 'dialogue_context' in record, 'dialogue_scope' in record
    if not has_context and not has_key:
        return metadata({'kind':'local'})
    if (not has_context or not has_key or record['dialogue_context'] is None
            or record['dialogue_scope'] != scope_key(normalize(record['dialogue_context']))):
        raise ValueError('Saved conversation boundary is incomplete or inconsistent.')
    return {field:record[field] for field in ('dialogue_context', 'dialogue_scope')}


def is_discord():
    return current()['kind'] == 'discord'


# Unscoped local notebooks, camera/watch transcripts, files and personal
# records cannot be read or changed by somebody in a remote conversation.
_REMOTE_TOOLS = frozenset({'search', 'read_memory', 'read_exchange', 'search_actions',
    'read_person', 'save_person', 'correct_person', 'select_tools', 'finish_task',
    'reason', 'calculate', 'web_search', 'read_url', 'inspect_url_image', 'discord',
    'discord_voice_leave', 'remember_voice'})   # remember_voice: WAK-44, only in her own voice call (voice_heard)


def _file_discord_names():
    """ASTRA_FILE_DISCORD_TOOLS: names her file switches already allow, else empty."""
    import discord_file_tools as _dft
    return _dft.discord_names()


def tool_allowed(name):
    if is_discord() and name in _CODE_TOOLS:
        # ASTRA_CODE_TOOLS_DISCORD (default off): a Discord user must not make her write or run code.
        import code_tools
        return code_tools.discord_enabled()
    if (is_discord() and name == 'my_feelings_about'
            and __import__('os').environ.get('ASTRA_PERSON_FEELINGS_DISCORD', '0').strip() == '1'
            and __import__('person_feelings').on()):
        return True   # ASTRA_PERSON_FEELINGS_DISCORD: she may recall, and say the one word, in a Discord talk
    return not is_discord() or name in (_REMOTE_TOOLS | _file_discord_names())


_CODE_TOOLS = frozenset({'read_file', 'write_file', 'patch_file', 'run_python'})


def require_tool(name):
    if not tool_allowed(name):
        raise ValueError('This tool has no conversation visibility boundary for Discord.')


def filter_schema(schema):
    return [tool for tool in schema if tool_allowed((tool.get('function') or {}).get('name'))]
