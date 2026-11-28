"""Hour by hour: snow, temperature and wind for the Weather tab and the slider's timeline.

One file per forecast, `hourly.json`, 72 hours from the run. Entry i is the hour ending i + 1 hours
after the run. Nothing here feeds the forecast: it reads the same model runs and lays them out by the hour.

    snow         the day's likely amount (and its high end) shared out by the same hourly shares the
                 map's frames use, so the two always add up to the same totals. A day the model cannot
                 time is spread evenly and flagged in `timed`.
    hours 1-48   HRRR, the run the map is built from: temperature from its profile with height, the
                 free-air wind corrected to ridge level (half the speed, 35 degrees backed), and its
                 surface gust at the model's ridge cell and at a cell of mid-mountain height.
    hours 49-72  HRRR does not reach. Temperature is the same hour a day earlier, shifted by the change
                 GFS has at 700 mb. Wind is GFS's 600 mb wind every three hours, corrected the same
                 way. No gusts.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..fcst import archive, grib
from ..model.snowlevel import KELVIN, at_elevation
from ..model.zones import RIDGE_WIND_SHARE, ridge_direction
from ..resort import Resort

MPH = 2.23694
FT = 3.28084
HRRR_HOURS = 48
HOURS = 72


def _f(celsius: float) -> int:
    return int(round(celsius * 1.8 + 32))


def _gfs_steps(resort: Resort, run: pd.Timestamp) -> dict | None:
    """GFS free-air wind and 700 mb temperature at the gauge, three-hourly, as arrays over forecast hour."""
    try:
        archive.fetch_gfs_steps(run)
        g = archive.load("gfs_steps", run)
    except Exception:
        return None
    if g is None:
        return None
    site = next(s for s in resort.snotel if s.get("target"))
    r, c = grib.nearest(g["lat"], g["lon"], site["lat"], site["lon"])
    steps = sorted(int(k[5:]) for k in g if k.startswith("u600_") and f"v600_{k[5:]}" in g and f"t700_{k[5:]}" in g)
    if len(steps) < 2:
        return None
    return {"h": np.array(steps, dtype=float), **{k: np.array([float(g[f"{k}_{s:03d}"][r, c]) for s in steps]) for k in archive.GFS_STEP_FIELDS}}


def build(resort: Resort, run: pd.Timestamp, shares: np.ndarray, likely_in: list[float], high_in: list[float], elev_m: dict[str, float]) -> dict:
    """`shares` is (3, 24); `likely_in` and `high_in` are each day's snow in inches; `elev_m` has base, mid and ridge."""
    from ..state import drivers                      # the hourly reading of a HRRR run already lives there

    model = drivers.Model(resort)
    d = model._load(run)
    names = ("base", "mid", "ridge")
    temp = {k: [None] * HOURS for k in names}
    ridge = {k: [None] * HOURS for k in ("mph", "gust_mph", "from_deg")}
    mid = {k: [None] * HOURS for k in ("mph", "gust_mph", "from_deg")}
    profile: dict[int, tuple[float, float]] = {}

    def wind(i: int, spd600: float, dir600: float) -> None:
        ridge["mph"][i] = int(round(RIDGE_WIND_SHARE * spd600 * MPH))
        ridge["from_deg"][i] = int(round(ridge_direction(dir600))) % 360

    for lead in range(1, HRRR_HOURS + 1):
        m = model._extract(d, run, lead) if d is not None else None
        if m is None:
            continue
        i = lead - 1
        profile[lead] = (m["t_ref"], m["t_per_km"])
        for k in names:
            temp[k][i] = _f(float(at_elevation(m["t_ref"], m["t_per_km"], elev_m[k])) - KELVIN)
        wind(i, m["spd600"], m["dir600"])
        if np.isfinite(m.get("gust_ridge", np.nan)):
            ridge["gust_mph"][i] = max(int(round(m["gust_ridge"] * MPH)), ridge["mph"][i])
        if np.isfinite(m.get("wind_mid", np.nan)):
            mid["mph"][i], mid["from_deg"][i] = int(round(m["wind_mid"] * MPH)), int(round(m["wind_mid_from"])) % 360
            if np.isfinite(m.get("gust_mid", np.nan)):
                mid["gust_mph"][i] = max(int(round(m["gust_mid"] * MPH)), mid["mph"][i])

    g = _gfs_steps(resort, run)
    if g is not None:
        at = lambda k, h: float(np.interp(h, g["h"], g[k]))
        for lead in range(HRRR_HOURS + 1, HOURS + 1):
            if not g["h"][0] <= lead <= g["h"][-1]:
                continue
            i = lead - 1
            u, v = at("u600", lead), at("v600", lead)
            wind(i, float(np.hypot(u, v)), float(np.degrees(np.arctan2(-u, -v)) % 360.0))
            if lead - 24 in profile and g["h"][0] <= lead - 24:
                t_ref, t_km = profile[lead - 24]
                shift = at("t700", lead) - at("t700", lead - 24)
                for k in names:
                    temp[k][i] = _f(float(at_elevation(t_ref + shift, t_km, elev_m[k])) - KELVIN)

    snow, high = [], []
    for day in range(3):
        snow += [round(float(shares[day][h] * likely_in[day]), 2) for h in range(24)]
        high += [round(float(shares[day][h] * high_in[day]), 2) for h in range(24)]
    timed = [bool(not np.allclose(shares[day], 1.0 / 24.0)) for day in range(3)]
    return {"run": run.isoformat(), "hours": HOURS, "hrrr_hours": HRRR_HOURS if profile else 0,
            "elev_ft": {k: int(round(elev_m[k] * FT, -1)) for k in names},
            "snow_in": snow, "snow_high_in": high, "timed": timed, "temp_f": temp, "ridge": ridge, "mid": mid}
