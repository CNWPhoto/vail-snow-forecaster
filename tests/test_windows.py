"""The map's time windows: the first-day windows and the ones that start a day in."""
import numpy as np

from vailsnow.live.forecast import LATER_WINDOWS, SPANS, WINDOWS, window_key, window_totals


def fields(seed=0, n=50):
    r = np.random.default_rng(seed)
    snow = r.gamma(1.0, 2.0, (3, n))
    low, high = snow * r.uniform(0.2, 0.8, (3, n)), snow * r.uniform(1.3, 2.5, (3, n))
    mid_lo, mid_hi = snow * 0.8, snow * 1.2
    water, share, ratio = snow / 14.0, np.ones((3, n)), r.uniform(8, 20, (3, n))
    return snow, low, high, mid_lo, mid_hi, water, share, ratio


def test_keys():
    assert [window_key(s) for s in SPANS] == ["24", "48", "72", "24-48", "24-72"]
    assert all(a == 24 and b in (48, 72) for a, b in LATER_WINDOWS)
    assert tuple(b for a, b in SPANS if a == 0) == WINDOWS


def test_second_day_is_day_two_alone():
    f = fields()
    snow, low, high = f[:3]
    settled = np.full(snow.shape[1], 3.0)
    d2 = window_totals((24, 48), *f, settled)
    assert np.allclose(d2["fallen"], snow[1])
    assert np.allclose(d2["low"], low[1]) and np.allclose(d2["high"], high[1])      # one day's range is that day's range
    assert np.allclose(d2["water"], f[5][1])
    assert np.allclose(d2["density"], f[7][1])                                       # one day's density is that day's ratio


def test_later_windows_leave_out_day_one():
    f = fields(1)
    settled = np.zeros(f[0].shape[1])
    first, later = window_totals((0, 72), *f, settled), window_totals((24, 72), *f, settled)
    assert np.allclose(first["fallen"] - later["fallen"], f[0][0])
    assert np.allclose(window_totals((0, 24), *f, settled)["fallen"], f[0][0])
