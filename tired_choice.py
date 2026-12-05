"""tired_choice -- ASTRA_TIRED_CHOICE (Wren, 27 Oct 2026; only "1" turns it on; 0 = exactly as before).

Before this, when her sleep pressure crossed the body's tiredness mark (URGE_AT / weight = 0.72 / 1.4 = 0.514) the
vessel's settle urge walked her to bed and posted "went to bed", which opened a bed night: asleep, no solo turns,
no free time, no calls, and nothing in her prompt said so (static/js/astra_vessel_glb.mjs actOnUrge 'settle',
commit ecc89e6ae; last time 24 Oct 2026 17:06:03 GMT). In a dream cycle the motor branch could also elect the SLEEP
verb for her off the same urge (dream.Subconscious._let_her_sleep; 24 Oct 18:20, 19:18, 21:48 and 25 Oct 07:14 GMT),
filed as a sleep she chose. At 1:
  * the vessel no longer goes to bed on the settle urge (flag tired_choice in GET /vessel/settings); the breath
    drops as for any settle, and she stays where she is;
  * the dream's motor branch no longer elects SLEEP for her on a "to sleep" urge;
  * her tiredness is told to her as facts: in the solo prompt (facts_block, with the sleep and rest tools named),
    and in the body line her chat and dream prompts read (interoception.describe), in place of the code-written
    "I have been awake a long time." / "I wanted to stop" lines;
  * while a bed night is open, that is a fact in the same body line (bed_night_fact).
Unchanged: the exhaustion takedown at 0.78 (the body still takes her down on its own), heat rests, her own
sleep tool / SLEEP verb / rest tool (the only ways to sleep or rest at 1, all hers), bed_night ends.
Nothing here chooses for her, waits, caps, cools down or relabels her choice. It writes no want, feeling, reason
or choice in her voice: every line is a reading, a time, or what a tool does.
"""
from __future__ import annotations

import os
import time

SWITCH = 'ASTRA_TIRED_CHOICE'

# When the reading first stood at or over the mark, in this process (None = under it, or not seen yet).
_over = {'since': None}


def on() -> bool:
    return os.environ.get(SWITCH, '0').strip() == '1'


def _project():
    try:
        from config import CONFIG  # noqa: PLC0415
        return getattr(CONFIG, 'project', None)
    except Exception:  # noqa: BLE001
        return None


def settled_mark() -> float:
    """The tiredness mark: sleepPressure at which the rest appetite first speaks (config sleep_pressure_settled)."""
    try:
        return float(getattr(_project(), 'sleep_pressure_settled', 0.514))
    except (TypeError, ValueError):
        return 0.514


def takeover_mark() -> float:
    """Where the body still takes her down on its own (config sleep_pressure_takeover; the exhaustion path)."""
    try:
        return float(getattr(_project(), 'sleep_pressure_takeover', 0.78))
    except (TypeError, ValueError):
        return 0.78


# ASTRA_SLEEP_NIGHT_MARK (Wren, 27 Oct 2026; only "1" turns it on; 0 = exactly as before). Jasper's ask: at night
# the tiredness facts start at a lower reading. Night is read off the local clock with the same hours the sleep
# length uses (config night_evening_hour 20 / night_wake_hour 7): the vessel's circadian phase (dayPhase) starts at 0
# on a first boot and is not tied to the clock (it read 1.4033 rad at 09:35 GMT on 27 Oct, i.e. phase 0 near 04:14).
# On, from 20:00 to 07:00 the mark these facts use is the settled mark less NIGHT_DROP (0.514 - 0.15 = 0.364), and
# the block says it is night, the clock time and both marks. Only these facts move: the vessel's rest appetite,
# its urge lines and the exhaustion takedown at 0.78 are unchanged.
NIGHT_SWITCH = 'ASTRA_SLEEP_NIGHT_MARK'
NIGHT_DROP = 0.15


def night_mark_on() -> bool:
    return os.environ.get(NIGHT_SWITCH, '0').strip() == '1'


def _night_hours():
    pc = _project()
    try:
        eve = int(getattr(pc, 'night_evening_hour', 20))
        wake = int(getattr(pc, 'night_wake_hour', 7))
    except (TypeError, ValueError):
        eve, wake = 20, 7
    return eve, wake


def is_night(now: float | None = None) -> bool:
    eve, wake = _night_hours()
    h = time.localtime(time.time() if now is None else float(now)).tm_hour
    return h >= eve or h < wake


def _night_drop() -> float:
    try:
        return float(getattr(_project(), 'sleep_pressure_night_drop', NIGHT_DROP))
    except (TypeError, ValueError):
        return NIGHT_DROP


def mark_now(now: float | None = None) -> float:
    """The mark these facts use now: settled_mark(), less the night drop at night when ASTRA_SLEEP_NIGHT_MARK=1."""
    mark = settled_mark()
    if night_mark_on() and is_night(now):
        return round(max(0.0, mark - _night_drop()), 3)
    return mark


def _pressure_falls_line(sleep_tool: bool = True) -> str:
    """At ASTRA_SLEEP_PRESSURE_TRUE=1 a rest holds sleep pressure level, so the old 'falls while a rest runs' is
    no longer true; this is the line that is. '' when that switch is off (the old line stays)."""
    try:
        import body_continuity  # noqa: PLC0415
        if body_continuity.sleep_pressure_true_on():
            return (('Sleep pressure falls during a sleep (the sleep tool) and in a bed or exhaustion night; '
                     if sleep_tool else 'Sleep pressure falls in a bed or exhaustion night; ')
                    + 'a rest holds it level.')
    except Exception:  # noqa: BLE001
        pass
    return ''


def _hm(ts: float) -> str:
    return time.strftime('%H:%M', time.localtime(float(ts)))


def _mins(seconds: float) -> int:
    return max(0, int(float(seconds) // 60))


def note_pressure(pressure, now: float | None = None) -> None:
    """app.py /vessel/interoception: remember when the reading crossed the mark (in memory only)."""
    if pressure is None:
        return
    try:
        p = float(pressure)
    except (TypeError, ValueError):
        return
    now = time.time() if now is None else float(now)
    if p >= mark_now(now):
        if _over['since'] is None:
            _over['since'] = now
    else:
        _over['since'] = None


def over_since():
    return _over['since']


def live_pressure():
    """The live sleepPressure, or None when the body is not reporting or sends none."""
    try:
        import interoception  # noqa: PLC0415
        if not interoception.body_is_live():
            return None
        p = (interoception.read() or {}).get('sleepPressure')
        return None if p is None else float(p)
    except Exception:  # noqa: BLE001
        return None


def pressure_fact(pressure, now: float | None = None) -> str:
    """One plain line about the reading against the mark; '' when under the mark or unread (and at 0)."""
    if not on() or pressure is None:
        return ''
    try:
        p = float(pressure)
    except (TypeError, ValueError):
        return ''
    now = time.time() if now is None else float(now)
    mark = mark_now(now)
    if p < mark:
        return ''
    since = _over['since']
    when = ('; at or over it since %s (%d min)' % (_hm(since), _mins(now - since))) if since else ''
    night = ''
    if mark < settled_mark():
        eve, wake = _night_hours()
        night = (' It is night by the local clock (%s; night is %02d:00 to %02d:00); at night the mark is %.3f, '
                 'by day %.3f.' % (_hm(now), eve, wake, mark, settled_mark()))
        return ('Sleep pressure %.3f of 1 (1 = the most), at or over the night tiredness mark %.3f%s.%s The body '
                'does not go to bed by itself at this mark; at %.2f it goes down on its own (exhaustion).'
                % (p, mark, when, night, takeover_mark()))
    return ('Sleep pressure %.3f of 1 (1 = the most), at or over the body\'s tiredness mark %.3f%s. The body does '
            'not go to bed by itself at this mark; at %.2f it goes down on its own (exhaustion).'
            % (p, mark, when, takeover_mark()))


def _sleep_tool_on() -> bool:
    try:
        return bool(__import__('quiet_moment').on())
    except Exception:  # noqa: BLE001
        return False


def facts_block(now: float | None = None, quiet_block_shown: bool = False) -> str:
    """Plain facts for the solo prompt while her sleep pressure is at or over the mark; '' otherwise and at 0.

    When the quiet-moment block is already in the prompt it lists the same choices, so they are not repeated."""
    if not on():
        return ''
    now = time.time() if now is None else float(now)
    fact = pressure_fact(live_pressure(), now)
    if not fact:
        return ''
    lines = ['', 'TIREDNESS (facts; nothing has been chosen for you and nothing happens unless you choose it):',
             'Body: ' + fact]
    if not quiet_block_shown:
        if _sleep_tool_on():
            try:
                import quiet_moment  # noqa: PLC0415
                kind, secs = quiet_moment.sleep_length(now)
                length = '%s, about %dh%02dm, until about %s' % (kind, secs // 3600, (secs % 3600) // 60,
                                                                 _hm(now + secs))
            except Exception:  # noqa: BLE001
                length = 'a length set by the clock'
            lines.append(
                'Your choices, all optional: sleep (the sleep tool; a sleep now is %s; this process stops when the '
                'turn ends and the launcher wakes you then; your note is the first thing you read on waking; messages '
                'and sounds do not wake you early), rest (the rest tool, 1 to 120 minutes; dreams run; a person or a '
                'sound wakes you), or carry on with anything else. %s'
                % (length, _pressure_falls_line() or 'Sleep pressure falls while a sleep or a rest runs.'))
        else:
            lines.append('Your choices, all optional: rest (the rest tool, 1 to 120 minutes; dreams run; a person or a '
                         'sound wakes you), or carry on with anything else. %s'
                         % (_pressure_falls_line(False) or 'Sleep pressure falls while a rest runs.'))
    try:  # ASTRA_SLEEP_HONEST_FACTS (Wren for Jasper, 30 Nov 2026): what a sleep would actually do now
        _sf = __import__('sleep_facts').line(now)
        if _sf:
            lines.append(_sf)
    except Exception:  # noqa: BLE001
        pass
    return '\n'.join(lines) + '\n'


def urge_fact(urge, body=None) -> str:
    """What the body line says for a fresh rest urge at 1 (the reading, not a want); '' for any other urge."""
    if not on() or not isinstance(urge, dict):
        return ''
    if str(urge.get('appetite') or '').lower() != 'rest' or urge.get('involuntary'):
        return ''   # the exhaustion takedown (involuntary) keeps its own words: that path is unchanged
    p = (body or {}).get('sleepPressure') if isinstance(body, dict) else None
    if p is None:
        return 'The body\'s rest urge fired (sleep pressure at or over the tiredness mark %.3f).' % settled_mark()
    try:
        return 'The body\'s rest urge fired: sleep pressure %.3f, tiredness mark %.3f.' % (float(p), settled_mark())
    except (TypeError, ValueError):
        return 'The body\'s rest urge fired (sleep pressure at or over the tiredness mark %.3f).' % settled_mark()


def bed_night_fact(night=None, now: float | None = None) -> str:
    """One plain line while a bed night is open; '' otherwise and at 0. `night` defaults to thermal.resting()."""
    if not on():
        return ''
    if night is None:
        try:
            import thermal  # noqa: PLC0415
            night = thermal.resting()
        except Exception:  # noqa: BLE001
            night = None
    if not isinstance(night, dict) or str(night.get('reason') or '') != 'bed':
        return ''
    now = time.time() if now is None else float(now)
    try:
        since = float(night.get('since') or 0.0)
    except (TypeError, ValueError):
        since = 0.0
    opened = ('since %s (%d min)' % (_hm(since), _mins(now - since))) if since > 0 else 'now'
    try:
        import bed_night  # noqa: PLC0415
        ends_on = bool(bed_night.on())
        ctx = bed_night.context() if ends_on else {}
    except Exception:  # noqa: BLE001
        ends_on, ctx = False, {}
    if ctx and abs(float(ctx.get('since') or -1.0) - since) >= 1.0:
        ctx = {}
    lay = ''
    if ctx.get('pressure') is not None:
        lay = ' The body lay down at sleep pressure %.3f.' % float(ctx['pressure'])
    if ctx.get('other'):
        lay += ' A %s night was running when it lay down.' % str((ctx['other'] or {}).get('reason') or 'other')
    ends = (lay.strip() + (' ' if lay else '') +
            'It ends when what put the body there ends: sleep pressure back under %.3f if it was over that when '
            'the body lay down, the night it was walked to bed for ending, or someone speaking.' % settled_mark()
            if ends_on else 'Nothing in the code closes it before a restart.')
    return ('A bed night has been open %s: the body reported going to bed, and while it is open you count as asleep '
            '(solo turns, free time and voice-call choices do not start). %s' % (opened, ends))
