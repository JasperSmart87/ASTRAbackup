import base64
import io
import pytest
from PIL import Image
from vision_frames import images


def encoded(colour, size=(1200, 600)):
    data = io.BytesIO()
    Image.new('RGB', size, colour).save(data, format='PNG')
    return base64.b64encode(data.getvalue()).decode()


def test_frame_order_and_pixel_bounds():
    result = images({'images':[encoded('red'),encoded('blue')],
                     'max_edge':768, 'context_edge':320})
    assert [frame.size for frame in result] == [(320,160),(768,384)]
    assert result[0].getpixel((0,0)) == (255,0,0)
    assert result[1].getpixel((0,0)) == (0,0,255)


def test_legacy_input_keeps_original_budget():
    assert images(encoded('white'))[0].size == (384,192)


@pytest.mark.parametrize('frames',[[],['x']*4])
def test_reject_unbounded_or_empty_sequence(frames):
    with pytest.raises(ValueError):
        images({'images':frames})


def test_maximum_resolution_is_bounded():
    assert max(images({'images':[encoded('red')], 'max_edge':99999})[0].size) == 896


def test_detail_crop_does_not_reduce_current_full_frame():
    result = images({'images':[encoded('red'), encoded('blue'), encoded('green')],
                     'max_edge':768, 'context_edge':384, 'detail_index':2})
    assert [frame.size for frame in result] == [(384,192),(768,384),(768,384)]


@pytest.mark.parametrize('index', [0, 1, -1, 3, True, '2'])
def test_detail_crop_requires_a_current_frame_before_it(index):
    with pytest.raises(ValueError, match='detail crop'):
        images({'images':[encoded('red')]*3, 'detail_index':index})
