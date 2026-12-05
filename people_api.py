"""Local operator UI for person profiles and explicit reference enrollment."""
from pathlib import Path
from urllib.parse import urlparse

from flask import Blueprint, jsonify, render_template, request, send_file

import person_memory as memory

blueprint = Blueprint('people_memory', __name__)


@blueprint.before_request
def local_operator_only():
    if request.remote_addr not in ('127.0.0.1', '::1', None):
        return jsonify(error='Person registration is available on this computer only.'), 403
    origin = request.headers.get('Origin')
    if origin and urlparse(origin).netloc != request.host:
        return jsonify(error='Use the person registration page on this Astra instance.'), 403
    if request.content_length and request.content_length > 16_000_000:
        return jsonify(error='Upload is too large.'), 413
    if request.is_json and not isinstance(request.get_json(), dict):
        raise ValueError('Send a JSON object.')


@blueprint.errorhandler(ValueError)
def invalid(error):
    return jsonify(error=str(error)), 400


@blueprint.errorhandler(OSError)
def storage_failure(error):
    return jsonify(error='The profile change could not finish because a local file was unavailable. ' + str(error)), 503


@blueprint.get('/people')
def page():
    return render_template('people.html')


@blueprint.get('/api/people')
def profiles():
    return jsonify(people=memory.list_profiles())


@blueprint.post('/api/people')
def introduce():
    data = request.get_json()
    return jsonify(memory.introduce(data.get('name', ''), data.get('full_name', ''))), 201


@blueprint.get('/api/agents')
def agents():
    return jsonify(agents=memory.list_agents())


@blueprint.post('/api/agents')
def introduce_agent():
    data = request.get_json()
    return jsonify(memory.introduce_agent(data.get('name', ''), data.get('aliases'))), 201


@blueprint.get('/api/agents/<identity>/representation')
def representation(identity):
    return jsonify(memory.agent_representation(identity))


@blueprint.post('/api/agents/<identity>/representation')
def representation_update(identity):
    data = request.get_json()
    if 'phrases' not in data or not isinstance(data['phrases'], list):
        raise ValueError('Send object phrases as a JSON array; an empty array clears the representation.')
    return jsonify(memory.set_agent_representation(identity, data['phrases']))


@blueprint.get('/api/people/<identity>')
def person(identity):
    return jsonify(memory.profile(identity))


@blueprint.post('/api/people/<identity>/unlink')
def unlink(identity):
    return jsonify(memory.unlink(identity, request.get_json().get('alias')))


@blueprint.post('/api/people/<identity>/delete')
def delete(identity):
    result = memory.delete_profile(identity, request.get_json().get('confirmation'))
    import memory_catalog
    memory_catalog.sync()
    return jsonify(result)


@blueprint.post('/api/people/<identity>/consent')
def consent(identity):
    data = request.get_json()
    return jsonify(memory.consent(identity, data.get('modality'), data.get('allowed')))


@blueprint.post('/api/people/<identity>/face')
def face(identity):
    upload = request.files.get('file')
    if not upload:
        raise ValueError('Choose a photo.')
    return jsonify(memory.enroll_face(identity, upload.read(8_000_001)))


@blueprint.post('/api/people/<identity>/voice')
def voice(identity):
    upload = request.files.get('file')
    if not upload:
        raise ValueError('Choose or record a WAV sample.')
    return jsonify(memory.enroll_voice(identity, upload.read(12_000_001)))


@blueprint.get('/api/people/<identity>/photo')
def photo(identity):
    entry = memory.profile(identity)
    if not memory.permitted(identity, 'face'):
        return jsonify(error='No permitted face reference.'), 404
    samples = entry.get('face_samples') or []
    if samples:
        path = (memory.MEDIA_ROOT / samples[-1]['path']).resolve()
        path.relative_to(memory.MEDIA_ROOT.resolve())
    else:
        ref = entry.get('face_reference') or {}
        if not ref.get('path'):
            return jsonify(error='No photo saved.'), 404
        root = Path(__file__).parent
        path = (root / ref['path']).resolve()
        path.relative_to((root / 'known_faces').resolve())
    if not path.is_file():
        return jsonify(error='Reference file is missing.'), 404
    response = send_file(path, mimetype='image/jpeg')
    response.headers['Cache-Control'] = 'no-store'
    return response


@blueprint.post('/api/people/<identity>/fact')
def fact(identity):
    data = request.get_json()
    memory.remember(identity, data.get('text', ''), data.get('category', 'like'))
    return jsonify(memory.profile(identity))


@blueprint.post('/api/people/<identity>/correct')
def correct(identity):
    data = request.get_json()
    index = data.get('index', -1)
    if isinstance(index, bool) or not isinstance(index, int):
        raise ValueError('Choose a memory by its integer index.')
    return jsonify(memory.correct_fact(identity, index, data.get('text', '')))
