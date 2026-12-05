"""Stable people, consented reference samples, and encounter history.

Uses the existing people book. Nothing here gives a person tool privileges.
Recognition and introduction are evidence with different strengths.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import time
import uuid
import wave
import copy

import people
import dialogue_context

MEDIA_ROOT = Path(__file__).parent / 'person_media'


def _commit(data):
    target = Path(people.STATE_PATH)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=target.parent, suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _find(data, identity):
    identity = str(identity or '').strip()
    matches = [(name, entry) for name, entry in data.items() if isinstance(entry, dict)
               and not entry.get('same_as') and
               (identity == entry.get('person_id') or identity.casefold() == name.casefold()
                or identity.casefold() in [str(a).casefold() for a in entry.get('aliases', [])])]
    if len(matches) != 1:
        raise ValueError('Person is unknown or ambiguous; confirm which individual.')
    return matches[0]


def _stamp(entry):
    entry.setdefault('person_id', str(uuid.uuid4()))
    return entry['person_id']


def migrate():
    """Assign IDs to existing primary people, without inventing meetings or consent."""
    with people._LOCK:
        data = people._load()
        for name, entry in data.items():
            if isinstance(entry, dict) and not entry.get('same_as'):
                _stamp(entry)
                ref = entry.get('face_reference') or {}
                if ref.get('consent') == 'explicit user confirmation':
                    entry.setdefault('biometric_consent', {}).setdefault('face', True)
        _commit(data)


def list_profiles():
    with people._LOCK:
        records = [_view(name, entry) for name, entry in people._load().items()
                if isinstance(entry, dict) and not entry.get('same_as')
                and entry.get('kind', 'person') not in ('self', 'system', 'agent')]
        return [entry for entry in records if not dialogue_context.is_discord()
                or entry.get('facts') or entry.get('encounters')]


def _view(name, entry):
    if not dialogue_context.is_discord():
        return copy.deepcopy(dict(entry, canonical_name=name))
    # Account/person routing remains stable. Full names, alias links, media,
    # household observations and global summaries have no room visibility.
    record = {key: copy.deepcopy(entry[key]) for key in ('person_id', 'kind') if key in entry}
    record['canonical_name'] = name
    record['facts'] = []
    for index, fact in enumerate(entry.get('facts', [])):
        if not dialogue_context.visible(fact):
            continue
        row = copy.deepcopy(fact)
        row['index'] = index  # correction tools address the unchanged raw list
        if 'annotations' in row:
            row['annotations'] = [a for a in row['annotations'] if dialogue_context.visible(a)]
        record['facts'].append(row)
    record['encounters'] = [copy.deepcopy(row) for row in entry.get('encounters', [])
                            if dialogue_context.visible(row)]
    return record


def profile(identity):
    with people._LOCK:
        name, entry = _find(people._load(), identity)
        return _view(name, entry)


def introduce(name, full_name=''):
    name = ' '.join(str(name or '').split())
    if not name or len(name) > 60 or any(ord(c) < 32 for c in name):
        raise ValueError('Use a name of 1 to 60 characters.')
    with people._LOCK:
        data = people._load()
        if any(name.casefold() == key.casefold() for key in data):
            raise ValueError('That name already exists. Select the returning person or use a distinct name.')
        entry = people._ensure(data, name)
        _stamp(entry)
        entry['full_name'] = str(full_name or name)[:120]
        entry['biometric_consent'] = {'face': False, 'voice': False}
        _commit(data)
        return dict(entry, canonical_name=name)


def list_agents():
    """Agent administration uses a separate projection, without human references."""
    if dialogue_context.is_discord():
        return []
    with people._LOCK:
        data = people._load()
        records = []
        for name, entry in data.items():
            if not isinstance(entry, dict) or entry.get('same_as') or entry.get('kind') != 'agent':
                continue
            aliases = entry.get('aliases', [])
            records.append({'canonical_name': name, 'person_id': entry.get('person_id', ''), 'kind': 'agent',
                'aliases': [a[:60] for a in aliases[:8] if isinstance(a, str)] if isinstance(aliases, list) else [],
                'representation': people._token_context(name, entry, time.time(), data)})
        return records


def introduce_agent(name, aliases=None):
    return people.register_agent(name, aliases)


def agent_representation(identity):
    if dialogue_context.is_discord():
        raise ValueError('Agent representations are available locally only.')
    with people._LOCK:
        data = people._load()
        name, entry = people._agent(data, identity)
        return people._token_context(name, entry, time.time(), data)


def set_agent_representation(identity, phrases):
    # The identity, overlap check and durable replacement share people._LOCK.
    with people._LOCK:
        people.set_token(identity, phrases)
        return agent_representation(identity)


def _human_reference(entry):
    if entry.get('kind', 'person') in ('agent', 'system', 'self', 'discord'):
        raise ValueError('Biometric enrollment is for person profiles, not agent representations.')


def unlink(identity, alias):
    """Separate future identity routing. Past conversation attribution is retained."""
    with people._LOCK:
        data = people._load()
        name, entry = _find(data, identity)
        alias = str(alias or '')
        linked = data.get(alias)
        if not isinstance(linked, dict) or linked.get('same_as') != name:
            raise ValueError('That name is not linked to this profile.')
        linked.pop('same_as')
        _stamp(linked)
        entry['aliases'] = [a for a in entry.get('aliases', []) if a != alias]
        _commit(data)
        return {'unlinked': alias, 'from': name, 'person_id': linked['person_id']}


def delete_profile(identity, confirmation):
    """Delete the active profile and recognition media, not historical conversations."""
    with people._LOCK:
        data = people._load()
        name, entry = _find(data, identity)
        if confirmation != entry.get('person_id') or not confirmation:
            raise ValueError('Confirm the exact person ID before deleting the profile.')
        if entry.get('kind') in ('self', 'system', 'agent'):
            raise ValueError('This is not a person profile.')
        names = {name} | {n for n, e in data.items() if isinstance(e, dict) and e.get('same_as') == name}
        paths = []
        for linked_name in names:
            for modality in ('face', 'voice'):
                for sample in data[linked_name].get(modality + '_samples', []):
                    path = (MEDIA_ROOT / sample['path']).resolve()
                    path.relative_to(MEDIA_ROOT.resolve())
                    paths.append(path)
        # Verify every path before deleting any file. Older named references
        # are only removed when their recorded path is inside known_faces.
        reference = entry.get('face_reference') or {}
        if reference.get('path'):
            path = (Path(people.BASE) / reference['path']).resolve()
            path.relative_to((Path(people.BASE) / 'known_faces').resolve())
            paths.append(path)
        import voices
        with voices._LOCK:
            # WAK-44: both voice stores (the old Resemblyzer one and ECAPA), each read before either is changed
            stores = ([(w, voices._load(w)) for w in ('resemblyzer', 'ecapa')] if hasattr(voices, 'store_for')
                      else [(None, voices._load())])
            for which, voice_data in stores:
                for linked_name in names:
                    voice_data.pop(linked_name, None)
                if which is None:
                    voices._save(voice_data)
                else:
                    voices._save(voice_data, which)
        for path in paths:
            path.unlink(missing_ok=True)
        try:   # build80: a portrait kept after a yes is their media too; it goes with the profile (the consent record stays)
            import portrait_consent as _portrait_consent
            _portrait_consent.on_profile_deleted(name, entry)
        except Exception:  # noqa: BLE001
            pass
        for linked_name in names:
            data.pop(linked_name)
        _commit(data)
        _invalidate_faces()
        return {'deleted': name, 'person_id': confirmation,
                'scope': 'Active profile, linked names and recognition media removed. Historical conversations, shared artifacts and backups remain.'}


def consent(identity, modality, allowed, source='person registration UI'):
    _mods = ('face', 'voice') + (('voice_texture',) if os.environ.get('ASTRA_VOICE_TEXTURE', '0') == '1' else ())   # fix176
    if modality not in _mods or not isinstance(allowed, bool):
        raise ValueError('Consent must name face or voice and be true or false.')
    with people._LOCK:
        data = people._load()
        name, entry = _find(data, identity)
        _human_reference(entry)
        _stamp(entry)
        entry.setdefault('biometric_consent', {})[modality] = allowed
        entry.setdefault('consent_history', []).append(
            {'modality': modality, 'allowed': allowed, 'at': time.time(), 'source': str(source or 'person registration UI')[:300]})
        if not allowed:
            # Raw captured media is removed together with its derived representation.
            for sample in entry.pop(modality + '_samples', []):
                _delete_media(sample.get('path', ''))
            if modality == 'voice_texture':   # fix176: withdrawn consent removes her raw texture clips of them
                import voice_texture
                voice_texture.delete_clips(name)
            if modality == 'voice':
                import voices
                if hasattr(voices, 'forget'):
                    voices.forget(name)   # WAK-44: withdrawn consent removes the print from both stores (ECAPA and the old one)
                else:
                    with voices._LOCK:
                        voice_data = voices._load()
                        voice_data.pop(name, None)
                        voices._save(voice_data)
        _commit(data)
        _invalidate_faces()
        return dict(entry, canonical_name=name)


def permitted(identity, modality):
    try:
        entry = profile(identity)
        _human_reference(entry)
        return entry.get('biometric_consent', {}).get(modality) is True
    except ValueError:
        return False


def _delete_media(relative):
    if not relative:
        return
    path = (MEDIA_ROOT / relative).resolve()
    path.relative_to(MEDIA_ROOT.resolve())
    if path.is_file():
        path.unlink()


def _invalidate_faces():
    import sys
    module = sys.modules.get('astra_faces')
    if module is not None:
        module._loaded = False
        module._known_names.clear()
        module._known_encodings.clear()


def _save_sample(entry, modality, raw, extension):
    person_id = _stamp(entry)
    directory = MEDIA_ROOT / person_id
    directory.mkdir(parents=True, exist_ok=True)
    filename = uuid.uuid4().hex + extension
    path = directory / filename
    path.write_bytes(raw)
    sample = {'path': str(path.relative_to(MEDIA_ROOT)), 'sha256': hashlib.sha256(raw).hexdigest(),
              'at': time.time(), 'modality': modality}
    entry.setdefault(modality + '_samples', []).append(sample)
    return sample


def enroll_face(identity, image_bytes):
    if len(image_bytes) > 8_000_000:
        raise ValueError('Photo is too large (8 MB maximum).')
    from PIL import Image
    import numpy as np
    import astra_faces
    with people._LOCK:
        data = people._load()
        name, entry = _find(data, identity)
        _human_reference(entry)
        if entry.get('biometric_consent', {}).get('face') is not True:
            raise ValueError('Ask permission to retain a face reference first.')
        try:
            with Image.open(io.BytesIO(image_bytes)) as source:
                image = source.convert('RGB')
        except (OSError, Image.DecompressionBombError) as error:
            raise ValueError('Use a valid JPEG or PNG photo.') from error
        image.thumbnail((1280, 1280))
        backend = astra_faces._lib()
        if backend is None:
            raise ValueError('Face recognition is unavailable.')
        rgb = np.asarray(image)
        boxes = backend.face_locations(rgb)
        if len(boxes) != 1 or len(backend.face_encodings(rgb, boxes)) != 1:
            raise ValueError('Use a clear photo containing exactly one face.')
        buf = io.BytesIO(); image.save(buf, format='JPEG', quality=92)
        sample = _save_sample(entry, 'face', buf.getvalue(), '.jpeg')
        try:
            _commit(data)
        except Exception:
            _delete_media(sample['path'])
            raise
        _invalidate_faces()
        return sample


def enroll_voice(identity, wav_bytes):
    if len(wav_bytes) > 12_000_000:
        raise ValueError('Voice sample is too large.')
    import voices
    import numpy as np
    with people._LOCK:
        data = people._load()
        name, entry = _find(data, identity)
        _human_reference(entry)
        if entry.get('biometric_consent', {}).get('voice') is not True:
            raise ValueError('Ask permission to retain a voice reference first.')
        try:
            with wave.open(io.BytesIO(wav_bytes), 'rb') as wav:
                seconds = wav.getnframes() / wav.getframerate()
                if not 2 <= seconds <= 30 or wav.getsampwidth() != 2 or wav.getnchannels() not in (1, 2):
                    raise ValueError('Use 2 to 30 seconds of 16-bit PCM WAV speech, with one speaker.')
                expected = wav.getnframes() * wav.getnchannels() * wav.getsampwidth()
                if len(wav.readframes(wav.getnframes())) != expected:
                    raise ValueError('The WAV recording is incomplete.')
        except (wave.Error, EOFError, ZeroDivisionError) as error:
            raise ValueError('Use a valid 16-bit PCM WAV recording.') from error
        sample = _save_sample(entry, 'voice', wav_bytes, '.wav')
        try:
            audio = voices.wav_from_file(str(MEDIA_ROOT / sample['path']))
            if audio is None or float(np.sqrt(np.mean(audio ** 2))) < 0.002:
                raise ValueError('The sample is silent or too quiet.')
            embedding = voices.embed(audio)
            if embedding is None or not np.isfinite(embedding).all():
                raise ValueError('Could not encode this voice sample.')
            # Persist the reference first. Its presence is auditable if a later centroid write fails.
            _commit(data)
            count = voices.enroll(name, embedding)
            if not count:
                raise ValueError('The voice representation could not be saved.')
        except Exception:
            entry['voice_samples'].remove(sample)
            _commit(data)
            _delete_media(sample['path'])
            raise
        return dict(sample, enrolled_samples=count)


def face_references():
    result = []
    for entry in list_profiles():
        if entry.get('biometric_consent', {}).get('face') is True:
            for sample in entry.get('face_samples', []):
                path = (MEDIA_ROOT / sample['path']).resolve()
                path.relative_to(MEDIA_ROOT.resolve())
                result.append((entry['canonical_name'], path))
    return result


LAST_ENCOUNTER = None   # the encounter most recently recorded in this process: {'id','identity','at','summary'}


@__import__('response_timing').measured('person.encounter')
def encounter(identity, text='', evidence='introduced themselves'):
    """Record an encounter. Each carries its own id (2026-09-16) so that the turn answering a message can name
    that message's encounter exactly, instead of guessing from recency or resemblance."""
    global LAST_ENCOUNTER
    import uuid
    with people._LOCK:
        data = people._load()
        name, entry = _find(data, identity)
        _stamp(entry)
        row = {'id': uuid.uuid4().hex, 'at': time.time(), 'evidence': str(evidence)[:100], 'summary': str(text)[:1000]}
        row.update(dialogue_context.metadata())
        entry.setdefault('encounters', []).append(row)
        _commit(data)
        LAST_ENCOUNTER = dict({'id': row['id'], 'identity': name, 'at': row['at'], 'summary': row['summary']},
                              **dialogue_context.metadata())
        return entry['person_id']


def next_question(identity):
    """One grounded invitation, not a sequence of profile demands."""
    entry = profile(identity)
    facts = entry.get('facts', [])
    likes = [f.get('text') for f in facts if f.get('category') == 'like' and not f.get('superseded_at')]
    if not likes:
        return 'What do you enjoy doing?'
    return 'Would you like to tell me more about ' + str(likes[-1]).rstrip('.?!')[:100] + '?'


def remember(identity, text, category='like'):
    if category not in ('like', 'dislike', 'habit', 'relation', 'event', 'story'):
        raise ValueError('Choose a supported fact category.')
    text = str(text or '').strip()[:300]
    if not text:
        raise ValueError('The fact cannot be empty.')
    with people._LOCK:
        data = people._load()
        name, entry = _find(data, identity)
        facts = entry.setdefault('facts', [])
        if any(f.get('text') == text and not f.get('superseded_at') and people._same_fact_scope(f) for f in facts):
            return False
        facts.append({'text': text, 'source': 'person confirmed', 'category': category,
                      'at': time.time(), **dialogue_context.metadata()})
        _commit(data)
        return True


def annotate_fact(identity, *, at, text_starts_with, classification, by, evidence=''):
    """Append a classification to one exact fact (matched by its time and the start of its text). The text, date and
    source stay as recorded; the annotation rides beside them and the retrieval view shows it (2026-09-17)."""
    classification = str(classification or '').strip()
    if not classification or not by:
        raise ValueError('an annotation needs a classification and an author')
    with people._LOCK:
        data = people._load()
        name, entry = _find(data, identity)
        hits = [f for f in entry.get('facts', []) if abs(float(f.get('at') or 0) - float(at)) < 0.001
                and str(f.get('text') or '').startswith(str(text_starts_with)) and dialogue_context.visible(f)]
        if len(hits) != 1:
            raise ValueError(f'expected exactly one fact to match, found {len(hits)}')
        hits[0].setdefault('annotations', []).append({'classification': classification[:300], 'by': str(by)[:80],
                                                      'evidence': str(evidence)[:300], 'at': time.time(),
                                                      **dialogue_context.metadata()})
        _commit(data)
        # A local annotation of a public fact does not publish its prose back
        # into that room when the fact is subsequently read.
        return next(f for f in _view(name, entry)['facts']
                    if f.get('at') == hits[0].get('at') and f.get('text') == hits[0].get('text'))


def correct_fact(identity, index, text):
    text = str(text or '').strip()
    if not text:
        raise ValueError('Enter the corrected memory.')
    with people._LOCK:
        data = people._load()
        name, entry = _find(data, identity)
        facts = entry.get('facts', [])
        if type(index) is not int or index < 0 or index >= len(facts):
            raise ValueError('That memory no longer exists.')
        old = facts[index]
        if not dialogue_context.visible(old):
            raise ValueError('That memory is not available in this conversation.')
        if old.get('superseded_at'):
            raise ValueError('This memory has already been corrected. Refresh the profile.')
        now = time.time()
        old['superseded_at'] = now
        facts.append({'text': text[:300], 'category': old.get('category', 'story'),
                      'source': 'person corrected', 'at': now, 'supersedes': index,
                      **dialogue_context.metadata()})
        _commit(data)
        return _view(name, entry)
