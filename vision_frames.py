"""Bounded multi-frame inputs shared by local and API vision routes."""
import base64
import io
from PIL import Image


def images(payload):
    if isinstance(payload, str):
        frames, edge, context_edge = [payload], 384, 384
        detail_index = None
    else:
        frames = payload.get('images', [])
        edge = max(224, min(896, int(payload.get('max_edge', 640))))
        context_edge = max(224, min(edge, int(payload.get('context_edge', 320))))
        detail_index = payload.get('detail_index')
    if not frames or len(frames) > 3:
        raise ValueError('Vision needs one to three frames.')
    if detail_index is not None and (type(detail_index) is not int or
                                     detail_index != len(frames)-1 or detail_index < 1):
        raise ValueError('The detail crop must follow its full current frame.')
    current_index = len(frames)-1 if detail_index is None else detail_index-1
    result = []
    for i, frame in enumerate(frames):
        image = Image.open(io.BytesIO(base64.b64decode(frame))).convert('RGB')
        bound = edge if i >= current_index else context_edge
        image.thumbnail((bound, bound))
        result.append(image)
    return result
