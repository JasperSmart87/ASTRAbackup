"""48 kHz -> 16 kHz conversion: the 1 kHz tone survives, nothing folds back above -60 dB.

WHY this is tested at all: her mic path used np.interp, which is a linear interpolator with no
low-pass; everything above 8 kHz folds into the speech band. resample_poly(1, 3) with scipy's
DEFAULT window is better but still lets a 9 kHz tone through at only about -31 dB (it lands at
7 kHz) and a 10 kHz one at -57 dB. Discord audio carries real energy up to 20 kHz (Opus fullband),
so the segmenter uses its own FIR; these tests pin the numbers so a "simplification" back to the
default is caught.
"""
import numpy as np
import pytest
from scipy import signal

from astra_voice.segment import resample_48k_to_16k

FS = 48000


def tone(f, dur=2.0, amp=0.5):
    t = np.arange(int(FS * dur)) / FS
    return amp * np.sin(2 * np.pi * f * t)


def to_i16(x):
    return np.clip(np.rint(x * 32768.0), -32768, 32767).astype(np.int16)


def rms_db(x):
    x = np.asarray(x, dtype=np.float64)
    return 10 * np.log10(np.mean(x ** 2) + 1e-30)


def residual_db(f_in, resampler):
    """Level of the output relative to the input tone, trimming the filter's edge transients."""
    x = tone(f_in)
    y = resampler(x)
    y = np.asarray(y, dtype=np.float64) / (32768.0 if y.dtype == np.int16 else 1.0)
    y = y[800:-800]
    return rms_db(y) - rms_db(x[2400:-2400])


def ours(x):
    return resample_48k_to_16k(to_i16(x))


def test_length_and_dtype():
    y = resample_48k_to_16k(to_i16(tone(1000, 1.0)))
    assert y.dtype == np.int16 and len(y) == 16000
    assert len(resample_48k_to_16k(np.zeros(0, dtype=np.int16))) == 0


def test_a_1khz_tone_survives_with_unit_gain_and_zero_delay():
    x = tone(1000, 2.0, amp=0.5)
    y = resample_48k_to_16k(to_i16(x)).astype(np.float64) / 32768.0
    n = np.arange(len(y))
    ref = 0.5 * np.sin(2 * np.pi * 1000 * n / 16000)
    core = slice(800, -800)
    assert np.max(np.abs(y[core] - ref[core])) < 2e-3          # same samples, no shift, no gain change
    gain_db = 20 * np.log10(np.sqrt(2) * np.std(y[core]) / 0.5)
    assert abs(gain_db) < 0.05


@pytest.mark.parametrize("f", [100, 300, 1000, 3000, 5000, 7000])
def test_passband_is_flat_to_within_0_15_db(f):
    assert abs(residual_db(f, ours)) < 0.15


def test_the_band_edge_at_7_5_khz_is_within_1_db():
    assert abs(residual_db(7500, ours)) < 1.0


@pytest.mark.parametrize("f", [9000, 10000, 12000, 15000, 20000, 23000])
def test_nothing_above_8_khz_folds_back_louder_than_minus_80_db(f):
    # measured: below -90 dB for all of these; the done-test asks for -60
    r = residual_db(f, ours)
    assert r < -80.0, "%d Hz leaks %.1f dB" % (f, r)


def test_scipy_default_filter_does_not_meet_the_bar():
    # the reason segment.py carries its own FIR. If scipy's default ever gets good enough this test
    # will say so and the custom filter can go.
    default = lambda x: signal.resample_poly(x, 1, 3)
    assert residual_db(9000, default) > -60.0
    assert residual_db(10000, default) > -60.0


def test_full_scale_square_wave_clips_instead_of_wrapping():
    x = np.sign(tone(500, 1.0, amp=1.0)) * 0.999
    y = resample_48k_to_16k(to_i16(x))
    assert y.dtype == np.int16
    # Gibbs overshoot above full scale must saturate, never wrap to the opposite sign
    top = y[(np.arange(len(y)) % 32) == 16]
    assert np.all(top[800:-800] > 20000)


def test_speech_energy_is_preserved():
    from astra_voice.rig.render import _speech48
    x = _speech48("s02", "a")
    y = resample_48k_to_16k(to_i16(x)).astype(np.float64) / 32768.0
    assert abs(rms_db(y) - rms_db(x)) < 0.5
