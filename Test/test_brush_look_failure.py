"""brush._look must not return or cache a vision FAILURE string as an observation (2026-10-03). llm.vision returns 'VISION UNAVAILABLE: ...' in local-only mode, 'SYSTEM ERROR: ...' on a failed request:
those are not looks. Substitute vision client and temp canvas state; no model, no live store."""
from unittest.mock import Mock, patch

import pytest
from PIL import Image

from astra_tools import brush

FAILURES = ('VISION UNAVAILABLE: direct local vision did not return an image description.', 'SYSTEM ERROR: Visual Cortex failed to process image. timeout', 'ERROR: no model')


@pytest.mark.parametrize('failure', FAILURES)
def test_a_failure_string_is_not_returned_as_a_look_and_is_never_cached(failure):
    client = Mock()
    client.vision.return_value = failure
    noted = Mock()
    with patch.object(brush, 'VISION_CLIENT', client), patch('canvas_state.last_description', return_value=(None, None)), patch('canvas_state.note_description', noted):
        got = brush._look({}, Image.new('RGB', (64, 64), 'blue'))
    assert got.startswith('(') and 'no look was made' in got and not got.startswith(failure[:8])      # framed as a non-look that says why, never the bare failure string
    noted.assert_not_called()                                         # the sticky-cache failure: the next look at the same pixels would have returned the error as the answer


def test_strict_raises_instead_of_inventing_a_look():
    client = Mock()
    client.vision.return_value = FAILURES[0]
    with patch.object(brush, 'VISION_CLIENT', client), patch('canvas_state.last_description', return_value=(None, None)), patch('canvas_state.note_description'):
        with pytest.raises(ValueError, match='could not look'):
            brush._look({}, Image.new('RGB', (64, 64), 'blue'), strict=True)


def test_a_cached_failure_from_before_the_fix_is_not_reused_and_a_recovered_vision_is_called_and_cached():
    img = Image.new('RGB', (64, 64), 'blue')
    import brush_predictor
    sha = brush_predictor.pixels_sha256(img)
    client = Mock()
    client.vision.return_value = 'A blue square.'
    noted = Mock()
    with patch.object(brush, 'VISION_CLIENT', client), patch('canvas_state.last_description', return_value=(sha, FAILURES[0])), patch('canvas_state.note_description', noted):
        got = brush._look({}, img)
    assert got == 'A blue square.'
    client.vision.assert_called_once()
    noted.assert_called_once_with(sha, 'A blue square.')


def test_a_real_look_is_still_returned_and_cached_and_a_reuse_of_a_real_description_still_skips_the_call():
    img = Image.new('RGB', (64, 64), 'red')
    import brush_predictor
    sha = brush_predictor.pixels_sha256(img)
    client = Mock()
    client.vision.return_value = 'A red square.'
    with patch.object(brush, 'VISION_CLIENT', client), patch('canvas_state.last_description', return_value=(sha, 'A red square, as before.')):
        assert brush._look({}, img) == 'A red square, as before.'
    client.vision.assert_not_called()
