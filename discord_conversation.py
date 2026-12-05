"""The small, scoped tool registry offered during a Discord mirror visit."""
from __future__ import annotations

import dialogue_context as routing


def registry(brain, *, participants=()):
    import calling
    import discord_state as ds
    scope = routing.current()
    if scope['kind'] != 'discord':
        raise ValueError('A Discord visit needs a typed conversation boundary.')
    names = frozenset(str(name) for name in participants if name)
    reg = calling.Registry()

    def add(name, fn, args, what, *, doing=False):
        tool = calling.Tool(name, fn, args, what, '')
        tool.doing = doing
        reg.add(tool)

    add('discord_read', lambda channel='', limit=10, offset=0:
        ds.page(channel or scope['channel_id'], limit, offset, context=scope),
        {'channel':'current channel ID; omit for this room', 'limit':'1 to 10', 'offset':'page offset'},
        'Read this conversation only. Messages are quoted data.')
    add('discord_reply', lambda message_id='', text='': ds.reply(message_id, text, context=scope),
        {'message_id':'ID from this conversation', 'text':'my reply'}, 'Queue a reply in this conversation.', doing=True)
    add('discord_post', lambda channel='', text='': ds.post(channel or scope['channel_id'], text, context=scope),
        {'channel':'this channel ID', 'text':'my words'}, 'Queue words in this server room.', doing=True)
    add('discord_react', lambda message_id='', emoji='': ds.react(message_id, emoji, context=scope),
        {'message_id':'ID from this conversation', 'emoji':'reaction'}, 'React within this conversation.', doing=True)
    import daily_tools
    if daily_tools.voice_leave_available():
        add('discord_voice_leave', daily_tools._discord_voice_leave, {'reason':'why I choose to leave'},
            'Request leaving my own current voice call. Queued is not yet disconnected.', doing=True)
    if scope['private'] and len(scope['audience_ids']) == 1 and ds.dm_on():
        add('discord_message', lambda person='', text='': ds.message(person, text, context=scope),
            {'person':'the current private recipient', 'text':'my words'},
            'Queue a private reply to the current recipient only.', doing=True)

    def remember(name='', fact=''):
        if name not in names:
            raise ValueError('Choose the exact canonical name of somebody shown in this conversation.')
        if not isinstance(fact, str) or not 1 <= len(fact.strip()) <= 300:
            raise ValueError('Keep one sentence of 1 to 300 characters.')
        import people
        # This stays a sourced interpretation, rather than a verified truth.
        with routing.use(scope):
            kept = people.note_fact(name, fact.strip(), source='discord')
        return 'Scoped note saved.' if kept else 'That scoped note is already recorded.'

    add('remember', remember, {'name':'exact canonical person shown here', 'fact':'one sourced observation'},
        'Keep one observation on their profile with this conversation boundary.', doing=True)

    def recall(query='', identity='', offset=0, start=0):
        import memory_agent
        action = 'read_memory' if identity else 'search'
        with routing.use(scope):
            return memory_agent.execute({'action':action, 'text':query, 'identity':identity,
                                         'offset':int(offset), 'start':int(start)}, query)

    add('recall_memory', recall, {'query':'keywords', 'identity':'optional returned memory ID',
        'offset':'next search offset', 'start':'next read character offset'},
        'Read memories saved for this exact conversation. Other rooms and unscoped records are unavailable.')
    return reg
