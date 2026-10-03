"""Ordered source evidence for narrative recall, with explicit coverage limits.

This is an index of observations, not a second set of generated memories.
Never turn an inferred relationship or a spoken plan into a witnessed event.
"""
import hashlib
import json
import re
import math
from collections import Counter
from collections import defaultdict
from difflib import SequenceMatcher


_STOP = set('the a an and or to of in on at it is was were did do does what why how '
            'who when where video watch watched clip film tell me about happened '
            'then first last story narrative please she he they their that this'.split())
_TURN = re.compile(r'\b(but|instead|because|however|until|refused|failed|changed|'
                   r'returned|discovered|realised|realized|revealed|never|not|'
                   r'cancelled|canceled|decided|plan|planned|finally)\b', re.I)


def _terminal_dialogue(text):
    return bool(re.search(r'[.!?][\"\'\)\]]*$', str(text or '').strip()))


def _word_tokens(text):
    return re.findall(r"[^\s]+", str(text or '').strip())


def _merge_dialogue_text(previous, current):
    """Join overlapping ASR windows without inventing missing words."""
    left = str(previous or '').strip()
    right = str(current or '').strip()
    if not left:
        return right
    if not right:
        return left
    lt = _word_tokens(left)
    rt = _word_tokens(right)
    # Rolling ASR re-emits a short tail. Remove the longest exact word overlap.
    overlap = 0
    for size in range(min(len(lt), len(rt)), 0, -1):
        if [x.casefold().strip('"\'.,!?;:') for x in lt[-size:]] == [
                x.casefold().strip('"\'.,!?;:') for x in rt[:size]]:
            overlap = size
            break
    if overlap:
        return ' '.join(lt + rt[overlap:]).strip()
    # A word cut at the window edge may be present as a prefix in the next
    # window ("lo" -> "loyalty", or "my-" -> "my name"). Replace the
    # partial token with the complete token rather than duplicating it.
    tail = lt[-1].rstrip('-—…') if lt else ''
    head = rt[0] if rt else ''
    if (len(tail) >= 2 and head.casefold().startswith(tail.casefold())
            and (len(head) > len(tail) or head.casefold() == tail.casefold())):
        return ' '.join(lt[:-1] + rt).strip()
    return (left + ' ' + right).strip()


def _can_join_dialogue(previous, current):
    if (previous.get('watch_session_id') != current.get('watch_session_id')
            and (previous.get('watch_session_id') is not None
                 or current.get('watch_session_id') is not None)):
        return False
    try:
        delta = float(current.get('at') or 0) - float(previous.get('at') or 0)
    except (TypeError, ValueError):
        return False
    if delta < 0 or delta > 8.0:
        return False
    left = str(previous.get('text') or '').strip()
    right = str(current.get('text') or '').strip()
    if not left or not right:
        return False
    # A re-emitted window may contain the complete prior sentence. Keep the
    # newer decode in that case; otherwise do not glue a fresh lowercase line
    # onto a sentence that already ended cleanly.
    if right.casefold() == left.casefold():
        return False
    if right.casefold().startswith(left.casefold()):
        return True
    if _terminal_dialogue(left):
        return False
    if left.endswith(('-', '—', '…')) or re.match(r'^[a-z]', right):
        return True
    lt = _word_tokens(left)
    rt = _word_tokens(right)
    if lt and rt:
        tail = lt[-1].rstrip('-—…').casefold().strip('"\'.,!?;:')
        head = rt[0].casefold().strip('"\'.,!?;:')
        if len(tail) >= 2 and (tail == head or head.startswith(tail) or tail.startswith(head)):
            return True
    return False


def _assemble_audio_rows(rows):
    """Collapse adjacent rolling-ASR fragments into readable source units.

    The raw timeline remains append-only. This view is a deterministic
    presentation layer: it removes overlap, joins only nearby fragments from
    the same sitting, and never crosses an audio gap or a viewing boundary.
    """
    output = []
    pending = None

    def flush():
        nonlocal pending
        if pending is not None:
            output.append(pending)
            pending = None

    for original in rows:
        row = dict(original)
        if row.get('kind') != 'audio' or row.get('audio_kind', 'transcript') != 'transcript':
            flush()
            output.append(row)
            continue
        if pending is not None and _can_join_dialogue(pending, row):
            pending['text'] = _merge_dialogue_text(pending.get('text'), row.get('text'))
            pending['fragment_count'] = int(pending.get('fragment_count') or 1) + 1
            if row.get('duration_s') is not None:
                pending['duration_s'] = float(pending.get('duration_s') or 0) + float(row.get('duration_s') or 0)
            if row.get('audio_quality') == 'weak_asr' or 'uncertain' in str(row.get('label') or '').lower():
                pending['audio_quality'] = 'weak_asr'
                pending['label'] = (str(pending.get('label') or '') + ' uncertain').strip()
        else:
            flush()
            pending = row
    flush()
    return output


def dialogue_text(rows):
    """Return the saved speech as a de-duplicated, chronological excerpt."""
    lines = []
    for row in _assemble_audio_rows(rows):
        if row.get('kind') != 'audio' or row.get('audio_kind', 'transcript') != 'transcript':
            continue
        text = str(row.get('text') or '').strip()
        if not text:
            continue
        if row.get('audio_quality') == 'weak_asr' or 'uncertain' in str(row.get('label') or '').lower():
            text = '[uncertain] ' + text
        lines.append(text)
    return '\n'.join(lines)


def dialogue_excerpt(rows, max_chars=10000):
    """Return a bounded ordered transcript for a model or history response.

    The durable timeline keeps every assembled line.  This view keeps the
    beginning and ending of a long transcript together, with an explicit
    marker for any middle that could not fit the caller's prompt budget.  An
    empty string is never used to mean "there was no speech"; callers can
    inspect ``dialogue_excerpt_complete`` alongside this value.
    """
    full = dialogue_text(rows)
    try:
        limit = max(800, int(max_chars))
    except (TypeError, ValueError):
        limit = 10000
    if len(full) <= limit:
        return full
    lines = full.splitlines()
    marker = '[middle dialogue omitted from this prompt; saved in the Watch record]'
    if len(marker) >= limit:
        return full[:limit].rstrip()
    # Keep complete line boundaries wherever possible.  The split is weighted
    # toward the start because the opening establishes the subject and the
    # end carries the latest supported state.
    remaining = limit - len(marker) - 2
    first_budget = max(1, int(remaining * 0.58))
    last_budget = max(1, remaining - first_budget)
    first = []
    used = 0
    for line in lines:
        extra = len(line) + (1 if first else 0)
        if used + extra > first_budget:
            break
        first.append(line)
        used += extra
    last = []
    used = 0
    for line in reversed(lines):
        extra = len(line) + (1 if last else 0)
        if used + extra > last_budget:
            break
        last.append(line)
        used += extra
    last.reverse()
    if not first:
        first = [lines[0][:first_budget]]
    if not last:
        last = [lines[-1][-last_budget:]]
    return '\n'.join(first + [marker] + last)


def _reconcile_replayed_dialogue(units):
    """Use repeated viewings to correct a clearly outvoted ASR fragment."""
    numbers = [int(unit.get('viewing_number') or 0) for unit in units
               if unit.get('channel') == 'dialogue' and unit.get('viewing_number') is not None]
    if len(set(numbers)) < 2:
        return units
    latest = max(numbers)
    older = [unit for unit in units if unit.get('channel') == 'dialogue'
             and int(unit.get('viewing_number') or 0) < latest]
    for unit in units:
        if unit.get('channel') != 'dialogue' or int(unit.get('viewing_number') or 0) != latest:
            continue
        try:
            elapsed = float(unit.get('viewing_elapsed_seconds') or 0)
        except (TypeError, ValueError):
            continue
        nearby = [candidate for candidate in older
                  if abs(float(candidate.get('viewing_elapsed_seconds') or 0) - elapsed) <= 8.0]
        if len(nearby) < 2:
            continue
        normalized_latest = ' '.join(str(unit.get('text') or '').casefold().split())
        latest_words_for_match = set(re.findall(r'[a-z0-9]+', normalized_latest))
        groups = defaultdict(list)
        alternatives = []
        for candidate in nearby:
            normalized = ' '.join(str(candidate.get('text') or '').casefold().split())
            if normalized:
                groups[normalized].append(candidate)
                similarity = SequenceMatcher(None, normalized_latest, normalized).ratio()
                words = set(re.findall(r'[a-z0-9]+', normalized))
                common = len(words & latest_words_for_match)
                if common >= 2 and (similarity >= 0.30 or common >= 3):
                    alternatives.append((similarity, candidate))
        if not groups:
            continue
        if alternatives:
            alternatives.sort(key=lambda item:(item[0], len(str(item[1].get('text') or ''))), reverse=True)
            seen = set()
            unit['replay_alternatives'] = []
            for _score, candidate in alternatives:
                text = str(candidate.get('text') or '').strip()
                if not text or text.casefold() in seen:
                    continue
                seen.add(text.casefold())
                unit['replay_alternatives'].append({
                    'viewing_number': int(candidate.get('viewing_number') or 0),
                    'text': text,
                })
                if len(unit['replay_alternatives']) >= 2:
                    break
        consensus = max(groups.items(), key=lambda item:(len(item[1]), len(item[0])))
        latest_words = set(re.findall(r'[a-z0-9]+', normalized_latest))
        consensus_words = set(re.findall(r'[a-z0-9]+', consensus[0]))
        similar = SequenceMatcher(None, normalized_latest, consensus[0]).ratio()
        if (len(consensus[1]) >= 2 and consensus[0] != normalized_latest
                and similar >= 0.35 and len(latest_words & consensus_words) >= 2):
            source = max(consensus[1], key=lambda candidate: len(str(candidate.get('text') or '')))
            unit['raw_text'] = unit.get('text')
            unit['text'] = source.get('text')
            unit['replay_consensus'] = True
            unit['replay_source_viewings'] = sorted({int(item.get('viewing_number') or 0)
                                                     for item in consensus[1]})
    return units


def _capture_coverage(rows):
    """Summarise what Watch actually sampled, separate from prompt selection.

    A visual sequence intentionally analyses only representative frames from a
    bounded capture buffer.  Keep that distinction visible to the model: a
    low analysed count is not the same thing as a missing recording, while a
    discarded count means the rolling buffer really did evict frames.
    """
    visual = [row for row in rows if row.get('kind') in ('visual_sequence', 'gap', 'visual_pending')]
    sequences = [row for row in visual if row.get('kind') == 'visual_sequence']
    def total(key):
        return sum(max(0, int(row.get(key) or 0)) for row in sequences)
    captured = total('captured_frames')
    analysed = total('analysed_frames')
    discarded = total('discarded_frames')
    pending = sum(row.get('kind') == 'visual_pending' for row in visual)
    gaps = sum(row.get('kind') == 'gap' for row in visual)
    span = 0.0
    stamps = []
    for row in visual:
        try:
            start = float(row.get('at') or 0)
            end = float(row.get('end') if row.get('end') is not None else start)
        except (TypeError, ValueError):
            continue
        if end >= start:
            span += end - start
            stamps.extend((start, end))
    return {
        'scope': 'sampled visual frames, not a continuous video recording',
        'visual_sequences': len(sequences),
        'captured_frames': captured,
        'analysed_frames': analysed,
        'discarded_frames': discarded,
        'analysis_ratio': round(analysed / captured, 3) if captured else None,
        'pending_visual_sequences': pending,
        'visual_gaps': gaps,
        'sampled_span_seconds': round(span, 2),
        'first_sample_at': min(stamps) if stamps else None,
        'last_sample_at': max(stamps) if stamps else None,
        'partial_capture': bool(discarded or pending or gaps),
    }


def _audio_gap_coverage(rows):
    """Describe missing soundtrack evidence without claiming missing speech."""
    gaps = [row for row in rows if row.get('kind') == 'audio_gap']
    seconds = 0.0
    intervals = []
    for row in gaps:
        try:
            start = float(row.get('at') or 0)
            duration = float(row.get('duration_s') or 0)
            end = float(row.get('end')) if row.get('end') is not None else start + duration
        except (TypeError, ValueError):
            continue
        duration = max(0.0, duration or end - start)
        seconds += duration
        intervals.append({'at': start, 'end': end, 'duration_s': round(duration, 2),
                          'reason': str(row.get('reason') or '').strip()})
    return {
        'scope': 'intervals with no reliable soundtrack transcript; silence, music, capture loss, and ASR failure remain possible',
        'count': len(gaps),
        'seconds': round(seconds, 2),
        'intervals': intervals[:24],
        'partial_dialogue_capture': bool(gaps),
    }


def followup_query(question, dialogue, speaker, now):
    """Resolve a nearby pronoun question from this speaker's topic, not claims."""
    if not speaker or not re.match(r'\s*(why|how|who|what|did|was|were|and)\b',question,re.I):
        return question
    if not re.search(r'\b(he|she|they|it|that|them|his|her|their|then)\b',question,re.I):
        return question
    for exchange in reversed(dialogue.get('exchanges',[])):
        if exchange.get('from') != speaker:
            continue
        if not 0 <= now-float(exchange.get('at') or 0) <= 600:
            break
        previous = str(exchange.get('said') or '')
        if re.search(r'\b(video|watched|clip|film|narrative)\b',previous,re.I):
            return question+'\nPrior question identifying the video topic: '+previous
        break
    return question


def _words(text):
    return set(re.findall(r"[a-z0-9]+", str(text).lower())) - _STOP


def sources(rows):
    """Stable references survive delayed audio arriving out of capture order."""
    rows = _assemble_audio_rows(rows)
    result = []
    finished={r.get('job_id') for r in rows if r.get('kind')=='visual_complete'}
    for row in rows:
        kind = row.get('kind')
        if kind=='visual_pending':
            if row.get('job_id') in finished: continue
            kind='gap'
        if kind == 'audio' and row.get('audio_kind', 'transcript') != 'transcript':
            continue
        if kind not in ('audio', 'audio_gap', 'visual_sequence', 'visual_observation', 'gap'):
            continue
        text = str(row.get('text') or row.get('reason') or '').strip()
        if not text:
            continue
        at = float(row.get('at') or 0)
        started = row.get('viewing_started')
        try:
            viewing_elapsed = max(0.0, at - float(started)) if started is not None else None
        except (TypeError, ValueError):
            viewing_elapsed = None
        channel = 'dialogue' if kind == 'audio' else ('gap' if kind in ('gap', 'audio_gap') else 'visual')
        # Sequence captions have their own capture times; do not give all three
        # images the first frame's time or imply that they were simultaneous.
        frames = re.findall(r'(?:^|\n)Frame \d+ at \+([\d.]+)s: (.*)', text)
        pieces = [(at+float(delta), line) for delta, line in frames] if frames else [(at, text)]
        if kind=='gap' and row.get('frames'):
            pieces=[(float(frame['at']),text) for frame in row['frames']]
        for stamp, line in pieces:
            # Long transcripts are split, never clipped before indexing.
            parts = re.split(r'(?<=[.!?])\s+', line)
            chunks = []; current = ''
            for part in parts:
                if current and len(current)+len(part) > 700:
                    chunks.append(current); current = ''
                while len(part) > 900:
                    end = part.rfind(' ', 0, 900)
                    end = end if end > 0 else 900
                    if current: chunks.append(current); current = ''
                    chunks.append(part[:end]); part = part[end:].lstrip()
                current = (current+' '+part).strip()
            if current: chunks.append(current)
            for index, chunk in enumerate(chunks):
                source_channel = 'gap' if 'No reliable observation returned for this frame.' in chunk else channel
                identity = f'{source_channel}|{stamp}|{index}|{chunk}'
                item={'ref':hashlib.sha256(identity.encode()).hexdigest()[:12],
                      'at':stamp, 'channel':source_channel, 'text':chunk}
                if channel == 'dialogue':
                    quality = row.get('audio_quality') or (
                        'uncertain' if 'uncertain' in str(row.get('label') or '').lower()
                        else 'automatic')
                    item['quality'] = quality
                if row.get('fragment_count'):
                    item['fragment_count'] = int(row.get('fragment_count') or 1)
                if row.get('raw_text'):
                    item['raw_text'] = row.get('raw_text')
                if row.get('replay_consensus'):
                    item['replay_consensus'] = True
                    item['replay_source_viewings'] = row.get('replay_source_viewings')
                if row.get('replay_alternatives'):
                    item['replay_alternatives'] = row.get('replay_alternatives')
                if row.get('watch_session_id'):
                    item['watch_session_id'] = row.get('watch_session_id')
                if row.get('viewing_number') is not None:
                    item['viewing_number'] = row.get('viewing_number')
                if viewing_elapsed is not None:
                    item['viewing_elapsed_seconds'] = round(viewing_elapsed, 2)
                result.append(item)
                for frame in row.get('frames',[]):
                    if abs(float(frame.get('at') or 0)-stamp) < .02:
                        result[-1]['frame_file'] = frame.get('file')
                        break
    if any(item.get('viewing_number') is not None for item in result):
        return sorted(result, key=lambda item:(int(item.get('viewing_number') or 0),
                                               float(item.get('viewing_elapsed_seconds') or 0),
                                               item['at']))
    return sorted(result, key=lambda item:item['at'])


def build(rows, question='', budget=12000):
    """Keep full short stories; retrieve across the entire record for long ones.

    Select by time coverage, turning points and the question, then restore time
    order. No generated summary is allowed to overwrite the source record.
    """
    units = sources(rows)
    if not units:
        return {'timeline':[], 'coverage':{'source_units':0,'included_units':0,
                                         'complete_record_in_context':True,
                                         'capture':_capture_coverage(rows),
                                         'audio_gaps':_audio_gap_coverage(rows)}}
    repeated_viewings = any(unit.get('viewing_number') is not None for unit in units)
    if repeated_viewings:
        # Wall-clock timestamps can be days apart even when the same video is
        # replayed. Use a compact viewing-order timebase so an older sitting
        # cannot crowd the newest ending out of the prompt.
        offset = 0.0
        numbers = sorted({int(unit.get('viewing_number') or 0) for unit in units})
        for number in numbers:
            group = [unit for unit in units if int(unit.get('viewing_number') or 0) == number]
            elapsed = [float(unit.get('viewing_elapsed_seconds') or 0) for unit in group]
            for unit in group:
                unit['seconds'] = round(offset + float(unit.get('viewing_elapsed_seconds') or 0), 2)
                unit.pop('at', None)
            offset += (max(elapsed) if elapsed else 0.0) + 1.0
    else:
        origin = units[0]['at']
        for unit in units:
            unit['seconds'] = round(unit.pop('at')-origin, 2)
    raw_count = len(units)
    # Preserve repetitions explicitly, but do not spend the whole model
    # context repeating an unchanged transcript. Only consecutive, exact
    # dialogue copies are grouped; a distinct intervening event breaks a run.
    grouped=[]
    for unit in units:
        if (grouped and unit['channel']=='dialogue' and grouped[-1]['channel']=='dialogue'
                and unit['text']==grouped[-1]['text']
                and unit.get('watch_session_id') == grouped[-1].get('watch_session_id')):
            grouped[-1].setdefault('repeat_seconds',[]).append(unit['seconds'])
        else:
            grouped.append(unit)
    units=grouped
    units = _reconcile_replayed_dialogue(units)
    costs = [len(u['text'])+35+len(str(u.get('repeat_seconds',[]))) for u in units]
    total = sum(costs)
    selected = set()
    used = 0

    def include(index):
        nonlocal used
        if index not in selected and used+costs[index] <= budget:
            selected.add(index); used += costs[index]

    if total <= budget:
        selected.update(range(len(units)))
    else:
        terms = _words(question)
        vocabulary = [_words(u['text']) for u in units]
        frequencies = Counter(word for words in vocabulary for word in words)
        novelty = [sum(math.log((len(units)+1)/(frequencies[word]+1)) for word in words)
                   /max(1,len(words)) for words in vocabulary]
        scores = [len(terms & words) for words in vocabulary]
        # Reserve both endpoints and key question matches before background.
        include(0); include(len(units)-1)
        dialogue = [i for i,u in enumerate(units) if u['channel']=='dialogue']
        # Short STT fragments need their neighbours to form whole sentences.
        # Retain all speech when it fits, before repeated screen captions.
        if sum(costs[i] for i in dialogue) + used <= budget:
            for i in dialogue: include(i)
        else:
            # Preserve the closing exchange even if later silent frames exist.
            for i in dialogue[-8:]: include(i)
        hits = sorted(range(len(units)), key=lambda i:(scores[i], i), reverse=True)
        for i in hits[:6]:
            if scores[i] < 1: break
            include(i)
            # A nearby correction or explicit speaker turn changes meaning.
            if i > 0: include(i-1)
            if i+1 < len(units): include(i+1)
            if used > budget*.45: break
        # Repeated background speech must not crowd out a unique event in the
        # middle when the user asks a broad recap with no search keywords.
        for i in sorted(range(len(units)), key=lambda i:novelty[i], reverse=True)[:6]:
            include(i)
        # Chapters span source order, so dense speech doesn't erase quiet scenes.
        chapter_count = min(12, max(1, len(units)//4))
        chapters = [list(range(i*len(units)//chapter_count,
                               (i+1)*len(units)//chapter_count)) for i in range(chapter_count)]
        for chapter in chapters:
            best = max(chapter, key=lambda i:(bool(_TURN.search(units[i]['text'])), scores[i], novelty[i], -i))
            include(best)
        # Fill fairly from every chapter, including visual context and gaps.
        ranked = [sorted(c, key=lambda i:(units[i]['channel']=='gap', scores[i],
                    bool(_TURN.search(units[i]['text'])), novelty[i], units[i]['channel']=='visual', -i), reverse=True)
                  for c in chapters]
        for depth in range(max(map(len, ranked))):
            for chapter in ranked:
                if depth < len(chapter): include(chapter[depth])
    included = [units[i] for i in sorted(selected)]
    missing = []; first = None
    for i in range(len(units)+1):
        if i < len(units) and i not in selected:
            if first is None: first = i
        elif first is not None:
            missing.append({'from_seconds':units[first]['seconds'],
                            'to_seconds':(units[i-1].get('repeat_seconds') or [units[i-1]['seconds']])[-1],
                            'source_units':sum(1+len(u.get('repeat_seconds',[])) for u in units[first:i])})
            first = None
    ending_observed = any(bool(row.get('ending_observed')) for row in rows)
    capture = _capture_coverage(rows)
    capture['partial_capture'] = bool(capture['partial_capture']
                                      or not capture['captured_frames']
                                      or not capture['analysed_frames'])
    return {'timeline':included,
            'capture_events':[r for r in rows if r.get('kind')=='audio_source_change'],
            'coverage':{'source_units':raw_count, 'included_units':len(included),
                        'omissions_are':'saved evidence omitted from this prompt, not missing capture',
                        'timebase':('viewing order with seconds reset for each replayed viewing'
                                    if repeated_viewings else 'capture timestamps relative to the first source event'),
                        'video_ending_observed':True if ending_observed else None,
                        'capture':capture,
                        'audio_gaps':_audio_gap_coverage(rows),
                        'all_recorded_dialogue_in_context':all(i in selected for i,u in enumerate(units) if u['channel']=='dialogue'),
                        'represented_source_units':sum(1+len(u.get('repeat_seconds',[])) for u in included),
                        'complete_record_in_context':len(included)==len(units),
                        'recorded_span_seconds':(units[-1].get('repeat_seconds') or [units[-1]['seconds']])[-1],
                        'omitted_ranges':missing[:24], 'omitted_range_count':len(missing)},
            'guidance':'This is timestamped source evidence, not an omniscient account. '
                       'Dialogue is automatic transcription with uncertain speaker attribution; '
                       'visual records are model interpretations of sampled frames. '
                       'A spoken plan, accusation or prediction is not its completion. '
                       'Track who wants what, obstacles, changes, and the last supported state. '
                       'Later corrections may replace earlier beliefs. Do not fuse characters across cuts '
                       'without evidence. Missing events and scene transitions do not prove a cause. '
                       'The coverage.capture block reports sampled, analysed and evicted visual frames; '
                       'it is the limit of what Watch actually observed, not a claim of continuous recording. '
                       'repeat_seconds records exact repeated dialogue, not new inferred actions. '
                       'When a video was watched more than once, viewing_number and watch_session_id '
                       'mark separate sittings; wall-clock distance between them is not video elapsed time. '
                       'The window title is an unverified label, not story evidence. '
                       'Audio-gap entries mark intervals where no reliable transcript was captured. '
                       'They do not prove that anyone spoke or that the video was edited; treat the next '
                       'recorded line as a new observed segment and do not bridge a cause or action across the interval. '
                       'Context omissions are not recording gaps. Never claim the video was cut off '
                       'because some saved items were omitted from this prompt. '
                       'An unknown video ending means unknown, not interrupted. '
                       'Only explicit capture events establish recording interruptions.'}


def reinspect(llm, evidence, question, limit=4):
    """Answer visual detail questions from archived pixels, not captions alone.

    Read only frame files explicitly referenced by this session's timeline.
    The new readings stay labelled as interpretations, not verified facts.
    """
    if 'frame_rechecks' in evidence:
        return evidence
    visual_question=re.sub(r'\b(?:last|first)\s+(?:video|film|clip)\b','',question,flags=re.I)
    unprocessed=any(item.get('channel')=='gap' and item.get('frame_file') for item in evidence.get('timeline',[]))
    if not evidence.get('session_id') or (not unprocessed and not re.search(
            r'\b(who|where|first|last|holding|held|carrying|carry|wearing|visible|see|saw|look|shown)\b',visual_question,re.I)):
        return evidence
    if not callable(getattr(llm,'vision',None)):
        return evidence
    candidates=[]; seen=set()
    for item in evidence.get('timeline',[]):
        name=item.get('frame_file')
        if name and name not in seen:
            candidates.append(item); seen.add(name)
    if not candidates: return evidence
    import watch_timeline
    import base64
    directory=watch_timeline.folder(evidence['session_id']).resolve()
    permitted={f.get('file') for row in watch_timeline.all_events(evidence['session_id'])
               for f in row.get('frames',[])}
    if len(candidates)>limit:
        candidates=[candidates[round(i*(len(candidates)-1)/(limit-1))] for i in range(limit)]
    checks=[]
    focus = ', '.join(sorted(_words(question)-set(
        'describe sequence has have visible end last first video recorded event events'.split())))[:250]
    for item in candidates:
        name=item['frame_file']
        path=(directory/name).resolve()
        if name not in permitted or path.parent!=directory or not path.is_file():
            continue
        caption=str(llm.vision(
            'Inspect only this single archived image. Describe visible people and separate objects relevant '
            'to the question, including who holds or touches what. Distinguish an object from clothing; '
            'say if unclear. The question may mention things not in this image: do not assume they exist. '
            'Do not infer earlier or later events, identities, intentions, or unseen destinations. '
            'This is one frame, so report its present contents rather than saying it is not a video. '
            'Use at most two short factual sentences. Details of interest, only if visible: '+focus,
            {'images':[base64.b64encode(path.read_bytes()).decode()],
             'max_edge':512,'context_edge':512,'background':False},max_tokens=110) or '').strip()
        if caption and not caption.startswith(('VISION UNAVAILABLE','SYSTEM ERROR','ERROR:')):
            checks.append({'ref':item['ref'],'seconds':item['seconds'],'description':caption})
    return {**evidence,'frame_rechecks':checks,
            'recheck_guidance':'These are question-focused re-readings of the original saved frames. '
            'Use their specific visual details to revisit generic captions. If the readings conflict '
            'and the detail remains uncertain, report uncertainty; do not claim a definite identity or action.'}


def modality_hint(evidence):
    channels={item.get('channel') for item in evidence.get('timeline',[])}-{'gap'}
    if evidence.get('recorded_dialogue'): channels.add('dialogue')
    if evidence.get('frame_rechecks') or evidence.get('current_view',{}).get('image_observation',{}).get('description'):
        channels.add('visual')
    if channels=={'dialogue'}:
        return ('SOURCE LIMIT: You have ONLY recorded speech, NO visual observations. '
                'Attribute events to the speaker or narration. Do not say visual evidence shows them, '
                'even if the speaker describes an image. A statement about an image is still speech.')
    if channels=={'visual'}:
        return ('SOURCE LIMIT: You have ONLY sampled images, NO recorded dialogue. '
                'Do not invent spoken words, motives or destinations. Describe each distinct visible state '
                'in capture order, including intermediate states and the final absence of an object.')
    if not channels and evidence.get('coverage',{}).get('audio_gaps',{}).get('count'):
        return ('SOURCE LIMIT: No reliable dialogue was captured in the recorded intervals. '
                'Audio-gap entries are uncertainty markers; do not invent the missing speech or its cause.')
    return 'Keep speech claims and visual observations distinct, even when both concern the same event.'


def model_view(evidence):
    """Keep evidence text, remove file bookkeeping from the model's budget."""
    packet=dict(evidence)
    packet['timeline']=[{k:v for k,v in item.items() if k not in ('ref','frame_file')}
                        for item in evidence.get('timeline',[])]
    if 'frame_rechecks' in packet:
        packet['frame_rechecks']=[{k:v for k,v in item.items() if k!='ref'}
                                  for item in packet['frame_rechecks']]
    if 'coverage' in packet:
        packet['coverage']={k:v for k,v in packet['coverage'].items() if k!='omitted_ranges'}
    return packet


def prompt_view(evidence, max_chars=15000):
    """Bound Watch evidence before it enters a model prompt.

    ``build`` already selects by story value, but a direct history tool call
    can still carry a large saved timeline.  Preserve endpoints, dialogue and
    explicit gaps first, then remove middle visual repetitions until the
    rendered evidence fits the local architect's working context.
    """
    packet = model_view(evidence)
    try:
        limit = max(6000, int(max_chars))
    except (TypeError, ValueError):
        limit = 15000
    timeline = list(packet.get('timeline') or [])
    if len(json.dumps(packet, ensure_ascii=False, separators=(',', ':'))) <= limit:
        return packet
    if timeline:
        keep = list(range(len(timeline)))
        protected = {0, len(timeline) - 1}
        protected.update(i for i, row in enumerate(timeline)
                         if row.get('channel') in ('dialogue', 'gap'))
        # Visual repetition is the cheapest context to remove. If dialogue
        # itself is very long, the loop falls back to trimming its middle too.
        while (len(json.dumps({**packet, 'timeline':[timeline[i] for i in keep]},
                              ensure_ascii=False, separators=(',', ':'))) > limit
               and len(keep) > 8):
            removable = [i for i in keep if i not in protected]
            if not removable:
                removable = [i for i in keep if i not in {0, len(timeline) - 1}
                             and timeline[i].get('channel') != 'gap']
            if not removable:
                break
            keep.remove(removable[len(removable) // 2])
        packet['timeline'] = [timeline[i] for i in keep]
        packet['prompt_omissions'] = {
            'omitted_timeline_units': len(timeline) - len(keep),
            'meaning': 'Saved Watch evidence was reduced for this prompt; use read_watch_history for the omitted intervals.',
        }
    # A single unusually long transcript can still dominate the prompt after
    # timeline selection. Keep its beginning and ending sentence boundaries.
    rendered = json.dumps(packet, ensure_ascii=False, separators=(',', ':'))
    if len(rendered) > limit and packet.get('timeline'):
        for row in packet['timeline']:
            text = str(row.get('text') or '')
            if len(text) > 650:
                row['text'] = text[:320].rstrip() + ' … [middle omitted] … ' + text[-280:].lstrip()
        packet['prompt_omissions'] = {
            **packet.get('prompt_omissions', {}),
            'long_units_clipped': True,
            'meaning': 'Saved Watch evidence was reduced for this prompt; use read_watch_history for the omitted intervals.',
        }
    # Recheck after adding the omission marker and clipping long units.  Keep
    # the first and last source units as anchors if another small reduction is
    # needed to satisfy the hard character ceiling.
    while len(json.dumps(packet, ensure_ascii=False, separators=(',', ':'))) > limit and len(packet.get('timeline') or []) > 8:
        current = packet['timeline']
        middle = len(current) // 2
        packet['timeline'].pop(middle)
        packet['prompt_omissions'] = {
            **packet.get('prompt_omissions', {}),
            'omitted_timeline_units': int(packet.get('prompt_omissions', {}).get('omitted_timeline_units') or 0) + 1,
            'meaning': 'Saved Watch evidence was reduced for this prompt; use read_watch_history for the omitted intervals.',
        }
    return packet


def review_answer(llm, question, system, draft):
    """A second reasoning pass, not an independent witness or factual verdict."""
    from llm import is_stand_in
    if not draft or is_stand_in(draft) or draft.startswith(('SYSTEM ERROR','ERROR:')):
        return draft
    instruction = ('Check the draft against the timestamped source record above. '
        'Correct any statement that contradicts a source. In particular, compare the draft\'s '
        'final state with the LAST visual observation; never carry an earlier object or person '
        'into a later empty scene. Do not turn disagreement into confirmation, a plan into its '
        'completion, narration into visible proof, or an unobserved transition into a known cause. '
        'If the final recorded dialogue is a question and the source contains no later answer, '
        'the question remains unanswered; do not attach an earlier answer to it. '
        'Check the subject AND recipient of every action against the exact source wording. A different role label must not be silently treated as the protagonist. Keep distinct actors separate. Preserve the main turning points relevant to the question. For a short visual sequence, account for every distinct recorded state in time order. '
        'If conflicting readings cannot resolve a detail, say it is uncertain. '
        'Answer every part of the original question, including whether an outcome is established. Use at most four short sentences unless more detail was requested. Return only the corrected answer, or the draft unchanged if supported. No critique or preamble.')
    answer = str(llm.query('Original question: '+question+'\nDraft to check: '+draft,
        system=system+'\n'+instruction,temp=0,max_tokens=450,allow_type_fallback=False) or '').strip()
    if not answer or is_stand_in(answer) or answer.startswith(('SYSTEM ERROR','ERROR:')):
        return draft
    # The checker is an internal verifier.  Small local models sometimes
    # expose its own critique as a trailing “Note:” paragraph; that is not
    # part of Astra's answer and makes spoken replies sound like a grading
    # trace.  Keep the corrected answer before that marker.
    answer = re.split(r'\n\s*(?:\*{0,2}\s*)?(?:\(?note\b|critique\b|draft\s+check\b)',
                      answer, maxsplit=1, flags=re.I)[0].rstrip(' *')
    if not answer:
        return draft
    return answer
