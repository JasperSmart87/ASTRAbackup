"""Bounded recent audio context, with original clips and source boundaries."""
from __future__ import annotations


def recent_clips(session, now, *, seconds=60, max_clips=24, max_chars=3200):
    """Keep whole clips. Do not invent punctuation or join uncertain ASR words.

    A time window retains the subject before a short clause. A character budget
    bounds prompt cost; it drops oldest whole clips, never half a transcript.
    Do not import an earlier audio process into the current source's context.
    """
    selected = []
    chars = 0
    current = session.get('audio_source') or {}
    keys = ('root_pid', 'pid', 'created', 'mode')
    for item in reversed(session.get('heard') or []):
        age = now - float(item.get('at') or 0)
        if age < 0 or age > seconds:
            continue
        source = item.get('source') or {}
        if any(key in source and key in current and source[key] != current[key] for key in keys):
            break  # A source switch also ends a continuous context window.
        text = str(item.get('text') or '')
        if not text:
            continue
        if len(selected) >= max_clips or chars + len(text) > max_chars:
            break
        selected.append(item)
        chars += len(text)
    return list(reversed(selected))


def context_description(clips, now):
    """Expose time coverage without claiming the clips form a complete sentence."""
    return {'window_seconds':60,
            'oldest_clip_age_seconds':round(now-float(clips[0]['at']), 1) if clips else None,
            'guidance':('Clips are ordered oldest to newest. Earlier clips provide the subject of later phrases. '
                        'Each clip is an automatic transcript and may start or end inside a sentence. '
                        'Punctuation does not prove a sentence was complete. Do not fill missing words, '
                        'expand unexplained acronyms, or turn a speaker claim into a verified fact.')}
