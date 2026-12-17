from datetime import datetime, timezone

import numpy as np
import pytest
from astropy.io import fits

from services.night_watch import NightLog, SeriesMonitor, measure_frame, next_sunrise


def _frame(path, stars, sigma=1.6, hot=0, bayer=False):
    rng = np.random.default_rng(1)
    image = rng.normal(300, 12, (600, 600)).astype(np.float32)
    y, x = np.mgrid[-12:13, -12:13]
    for _ in range(stars):
        a, b = rng.integers(20, 580, 2)
        image[a - 12:a + 13, b - 12:b + 13] += rng.uniform(800, 8000) * np.exp(-(x * x + y * y) / (2 * sigma**2))
    image[rng.integers(0, 600, hot), rng.integers(0, 600, hot)] += 5000
    hdu = fits.PrimaryHDU(image)
    if bayer:
        hdu.header["BAYERPAT"] = "RGGB"
    hdu.writeto(path)
    return path


@pytest.mark.parametrize("bayer", [False, True])
@pytest.mark.parametrize("sigma", [1.6, 3.2])
def test_stars_and_fwhm_are_measured(tmp_path, sigma, bayer):
    stars, fwhm = measure_frame(_frame(tmp_path / "a.fits", 40, sigma, bayer=bayer))
    assert 30 <= stars <= 45
    assert fwhm == pytest.approx(2.3548 * sigma, rel=0.15)


def test_hot_pixels_are_not_stars(tmp_path):
    assert measure_frame(_frame(tmp_path / "a.fits", 0, hot=100)) == (0, None)


def test_unreadable_frame_is_not_measured(tmp_path):
    assert measure_frame(tmp_path / "missing.fits") is None


# Références : lever à Paris le 18/12/2026 vers 8 h 40 locales, le 22/06/2026 vers 5 h 47.
@pytest.mark.parametrize("after, expected", [
    (datetime(2026, 12, 17, 22, tzinfo=timezone.utc), datetime(2026, 12, 18, 7, 40, tzinfo=timezone.utc)),
    (datetime(2026, 6, 21, 10, tzinfo=timezone.utc), datetime(2026, 6, 22, 3, 47, tzinfo=timezone.utc)),
])
def test_sunrise_is_the_next_one(after, expected):
    assert abs((next_sunrise(48.85, 2.35, after) - expected).total_seconds()) < 180


def test_no_sunrise_in_polar_night():
    assert next_sunrise(78, 15, datetime(2026, 12, 17, 22, tzinfo=timezone.utc)) is None


def test_usual_values_are_reset_after_a_recenter():
    monitor = SeriesMonitor(NightLog(), "M1")
    for i in range(4):
        assert monitor.add(f"{i}.fits", (100, 3.0)) is None
    assert monitor.add("trail.fits", (90, 7.0)) == "wide_stars"
    monitor.recentered()
    assert monitor.add("5.fits", (20, 7.0)) is None


def test_frames_still_in_the_stacker_do_not_hide_rejections():
    monitor = SeriesMonitor(NightLog(), "M1")
    for i in range(4):
        monitor.add(f"{i}.fits", (100, 3.0))
    for i in range(3):
        monitor.reject(f"{i}.fits", "not_aligned")
    assert monitor.rejection_to_fix() == "not_aligned"  # la 4e est en attente
    monitor.confirm("3.fits")
    assert monitor.rejection_to_fix() is None
