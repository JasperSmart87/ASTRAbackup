"""Exercise native capture ownership and cleanup without capturing a real window."""
import ctypes
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
import screen_eyes as se


@pytest.fixture
def native(monkeypatch):
    user = Mock()
    gdi = Mock()
    user.IsWindow.return_value = 1
    user.IsIconic.return_value = 0
    user.GetWindowDC.return_value = 0x100000001
    user.PrintWindow.return_value = 1
    gdi.CreateCompatibleDC.return_value = 0x100000002
    gdi.CreateCompatibleBitmap.return_value = 0x100000003
    gdi.SelectObject.return_value = 0x100000004
    def read_bits(dc, bmp, start, height, buffer, header, usage):
        assert gdi.SelectObject.call_count == 2
        ctypes.memset(buffer, 123, 32 * height * 4)
        return height
    gdi.GetDIBits.side_effect = read_bits
    monkeypatch.setattr(se.sys, 'platform', 'win32')
    monkeypatch.setattr(se.ctypes, 'windll', SimpleNamespace(user32=user, gdi32=gdi))
    monkeypatch.setattr(se, '_rect_of', lambda hwnd:(0,0,32,32))
    return user, gdi


def test_native_pixels_and_handle_cleanup(native):
    user, gdi = native
    rgb = se._grab_hwnd(99)
    assert rgb.shape == (32,32,3)
    assert (rgb == 123).all()
    user.PrintWindow.assert_called_once_with(99, 0x100000002, 2)
    assert user.GetWindowDC.restype == se.wintypes.HDC
    gdi.DeleteObject.assert_called_once_with(0x100000003)
    gdi.DeleteDC.assert_called_once_with(0x100000002)
    user.ReleaseDC.assert_called_once_with(99, 0x100000001)


def test_render_failure_releases_handles_without_reading_pixels(native):
    user, gdi = native
    user.PrintWindow.return_value = 0
    assert se._grab_hwnd(99) is None
    gdi.GetDIBits.assert_not_called()
    gdi.DeleteObject.assert_called_once()
    gdi.DeleteDC.assert_called_once()
    user.ReleaseDC.assert_called_once()


def test_minimized_window_is_reported_unavailable(native):
    user, gdi = native
    user.IsIconic.return_value = 1
    assert se._grab_hwnd(99) is None
    user.GetWindowDC.assert_not_called()
    gdi.CreateCompatibleDC.assert_not_called()
