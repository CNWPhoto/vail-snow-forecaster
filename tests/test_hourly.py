"""The hour-by-hour file: it lays out what the forecast already decided and adds nothing of its own."""
import numpy as np
import pandas as pd

from vailsnow.live import hourly
from vailsnow.model.snowlevel import KELVIN
from vailsnow.model.zones import RIDGE_WIND_SHARE, ridge_direction
from vailsnow.resort import load_resort
from vailsnow.state import drivers

RUN = pd.Timestamp("2026-11-28 12:00")
ELEV = {"base": 2450.0, "mid": 3140.0, "ridge": 3460.0}


class FakeModel:
    """HRRR for 48 hours: 0 C at 3000 m, 6 K colder per km, a 20 m/s westerly aloft, and a degree warmer each hour."""

    def __init__(self, resort):
        pass

    def _load(self, run):
        return {}

    def _extract(self, d, run, lead):
        if lead > 48:
            return None
        return {"t_ref": KELVIN + lead, "t_per_km": -6.0, "spd600": 20.0, "dir600": 270.0, "gust_ridge": 4.0 if lead == 1 else 25.0,
                "wind_mid": 5.0, "wind_mid_from": 300.0, "gust_mid": 9.0}


def build(monkeypatch, shares, gfs):
    monkeypatch.setattr(drivers, "Model", FakeModel)
    monkeypatch.setattr(hourly, "_gfs_steps", lambda resort, run: gfs)
    return hourly.build(load_resort(), RUN, shares, [6.0, 2.0, 1.0], [10.0, 4.0, 3.0], ELEV)


def shares_with_a_burst():
    s = np.full((3, 24), 1.0 / 24.0)
    s[0] = 0.0
    s[0, 6:10] = 0.25                                # day 1: everything in four hours
    return s


def gfs(shift: float = 5.0):
    h = np.arange(24.0, 73.0, 3.0)
    return {"h": h, "u600": np.full(len(h), 0.0), "v600": np.full(len(h), 10.0),           # a 10 m/s southerly (blowing north)
            "t700": 260.0 + np.where(h > 48, shift, 0.0)}


def test_hourly_snow_adds_up_to_each_days_amount_and_says_which_days_are_timed(monkeypatch):
    out = build(monkeypatch, shares_with_a_burst(), gfs())
    assert len(out["snow_in"]) == len(out["snow_high_in"]) == 72
    assert sum(out["snow_in"][:24]) == 6.0 and out["snow_in"][6:10] == [1.5] * 4 and out["snow_in"][5] == 0
    assert abs(sum(out["snow_in"][24:48]) - 2.0) < 0.25 and abs(sum(out["snow_high_in"][48:]) - 3.0) < 0.25
    assert out["timed"] == [True, False, False]


def test_first_48_hours_come_from_the_short_range_model(monkeypatch):
    out = build(monkeypatch, shares_with_a_burst(), gfs())
    assert out["hrrr_hours"] == 48
    assert out["temp_f"]["mid"][0] == round((1 - 6.0 * 0.14) * 1.8 + 32)             # 140 m above the reference height
    assert out["temp_f"]["base"][0] > out["temp_f"]["mid"][0] > out["temp_f"]["ridge"][0]
    assert out["ridge"]["mph"][0] == round(RIDGE_WIND_SHARE * 20.0 * hourly.MPH)
    assert out["ridge"]["from_deg"][0] == round(ridge_direction(270.0))
    assert out["ridge"]["gust_mph"][0] == out["ridge"]["mph"][0]                     # a gust is never below the wind it rides on
    assert out["ridge"]["gust_mph"][1] == round(25.0 * hourly.MPH)
    assert out["mid"]["mph"][0] == round(5.0 * hourly.MPH) and out["mid"]["from_deg"][0] == 300


def test_day_three_is_yesterdays_hour_moved_by_the_change_aloft_with_no_gusts(monkeypatch):
    out = build(monkeypatch, shares_with_a_burst(), gfs(shift=5.0))
    i = 59                                                                           # hour 60: GFS is 5 K warmer than at hour 36
    assert out["temp_f"]["mid"][i] == round((36 + 5 - 6.0 * 0.14) * 1.8 + 32)
    assert out["ridge"]["mph"][i] == round(RIDGE_WIND_SHARE * 10.0 * hourly.MPH)
    assert out["ridge"]["from_deg"][i] == round(ridge_direction(180.0))
    assert out["ridge"]["gust_mph"][i] is None and out["mid"]["mph"][i] is None


def test_without_the_coarser_model_day_three_is_left_blank(monkeypatch):
    out = build(monkeypatch, shares_with_a_burst(), None)
    assert out["temp_f"]["mid"][47] is not None
    assert all(v is None for v in out["temp_f"]["mid"][48:]) and all(v is None for v in out["ridge"]["mph"][48:])
    assert len(out["snow_in"]) == 72                                                 # the snow is still laid out
