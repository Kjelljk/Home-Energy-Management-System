"""Spot price forecast for the hours Nord Pool has not published yet (2.19.0, owner's item #22).

Local model – no outside service. Per forecast day:

* **Shape** – the average hourly profile of recent days of the same kind (workday vs. weekend /
  public holiday), each day normalised by its own mean. Falls back to all recent days.
* **Level** – starts at the mean of the latest known 24 hours and reverts towards the median
  daily level of the last two weeks (``LEVEL_REVERSION`` per day), adjusted by the usual
  difference between workdays and days off.
* **Temperature** – once two weeks of daily outdoor means are stored, a least-squares line of
  daily price level against outdoor temperature adds the effect of a colder / milder day ahead
  (only when colder means dearer, as in a Norwegian winter).
* **External forecast** – hours an optional forecast entity provides are used as they are.

The accuracy is tracked: a forecast made for a day is compared with Nord Pool's prices when they
arrive (mean absolute error per day).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
import statistics

HISTORY_DAYS = 35            # days of spot prices / outdoor means kept
SHAPE_DAYS = 28              # days used for the hourly profile
LEVEL_DAYS = 14              # days used for the reference level
LEVEL_REVERSION = 0.8        # share of the latest deviation from the reference left one day later
MIN_TEMP_DAYS = 14           # daily outdoor means needed before temperature is used
MIN_LEVEL = 0.02             # NOK/kWh – a multiplicative profile needs a positive level


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def day_shape(history: dict[str, list[float]], off_day: bool, is_off_day) -> list[float]:
    """Average normalised 24-hour profile (mean 1.0) of recent days of the same kind."""
    days = sorted(history)[-SHAPE_DAYS:]

    def profiles(selected: list[str]) -> list[list[float]]:
        out = []
        for k in selected:
            arr = history[k]
            m = _mean(arr)
            if len(arr) == 24 and m > MIN_LEVEL:
                out.append([v / m for v in arr])
        return out

    same = profiles([k for k in days if is_off_day(date.fromisoformat(k)) == off_day])
    rows = same if len(same) >= 3 else profiles(days)
    if not rows:
        return [1.0] * 24
    return [_mean([r[h] for r in rows]) for h in range(24)]


def off_day_factor(history: dict[str, list[float]], is_off_day) -> float:
    """Usual level of a day off relative to a workday (e.g. 0.9 = 10 % cheaper)."""
    days = sorted(history)[-SHAPE_DAYS:]
    work = [_mean(history[k]) for k in days if not is_off_day(date.fromisoformat(k))]
    off = [_mean(history[k]) for k in days if is_off_day(date.fromisoformat(k))]
    if len(work) < 3 or len(off) < 2:
        return 1.0
    w = statistics.median(work)
    return max(0.5, min(1.5, statistics.median(off) / w)) if w > MIN_LEVEL else 1.0


def temperature_slope(history: dict[str, list[float]], outdoor: dict[str, float]) -> float:
    """NOK/kWh per °C from recent days (negative: colder is dearer). 0 when not enough data."""
    pts = [(outdoor[k], _mean(v)) for k, v in history.items() if k in outdoor and len(v) == 24]
    pts = sorted(pts)[-HISTORY_DAYS:]
    if len(pts) < MIN_TEMP_DAYS:
        return 0.0
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    mx, my = _mean(xs), _mean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx < 4.0:                       # too little temperature variation to say anything
        return 0.0
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    return max(-0.2, min(0.0, slope))


def forecast(
    start: datetime,
    known: list[float],
    horizon: int,
    history: dict[str, list[float]],
    is_off_day,
    outdoor_history: dict[str, float] | None = None,
    outdoor_forecast: list[float] | None = None,
    external: dict[int, float] | None = None,
) -> tuple[list[float], list[bool]]:
    """Known prices extended to ``horizon`` hours. Returns (prices, is_forecast flags)."""
    result = [float(x) for x in known[:horizon]]
    flags = [False] * len(result)
    if len(result) >= horizon:
        return result, flags
    recent = [_mean(history[k]) for k in sorted(history)[-LEVEL_DAYS:] if len(history[k]) == 24]
    last24 = result[-24:] if result else []
    level0 = _mean(last24) if last24 else (recent[-1] if recent else 1.0)
    ref = statistics.median(recent) if recent else level0
    off_f = off_day_factor(history, is_off_day)
    slope = temperature_slope(history, outdoor_history or {})
    last_known_day = (start + timedelta(hours=max(0, len(result) - 1))).date()
    # outdoor temperature of the latest known day (from the forecast series where it overlaps)
    def day_temp(d: date) -> float | None:
        if outdoor_forecast:
            vals = [outdoor_forecast[i] for i in range(min(len(outdoor_forecast), horizon))
                    if (start + timedelta(hours=i)).date() == d and outdoor_forecast[i] is not None]
            if vals:
                return _mean(vals)
        return (outdoor_history or {}).get(d.isoformat())
    t_known = day_temp(last_known_day)
    shapes = {True: day_shape(history, True, is_off_day), False: day_shape(history, False, is_off_day)}
    known_off = is_off_day(last_known_day)
    for idx in range(len(result), horizon):
        ts = start + timedelta(hours=idx)
        ext = (external or {}).get(hour_key(ts))
        if ext is not None:
            result.append(round(float(ext), 5))
            flags.append(True)
            continue
        d = ts.date()
        k = max(1, (d - last_known_day).days)
        level = ref + (level0 - ref) * (LEVEL_REVERSION ** k)
        off = is_off_day(d)
        if off != known_off:            # the known level is a workday's and this is a day off, or v.v.
            level *= off_f if off else 1.0 / off_f
        t_day = day_temp(d)
        if slope and t_day is not None and t_known is not None:
            level += slope * (t_day - t_known)
        level = max(MIN_LEVEL, level)
        result.append(round(level * shapes[off][ts.hour], 5))
        flags.append(True)
    return result, flags


def forecast_error(forecast_24: list[float], actual_24: list[float]) -> float | None:
    """Mean absolute error (NOK/kWh) of a day's forecast against Nord Pool's prices."""
    pairs = [(f, a) for f, a in zip(forecast_24, actual_24) if f is not None and a is not None]
    return round(_mean([abs(f - a) for f, a in pairs]), 4) if len(pairs) >= 20 else None


def hour_key(ts: datetime) -> int:
    """Absolute hour number – the same for an hour given in local time or in UTC."""
    return int(ts.timestamp()) // 3600


def external_prices(attrs: dict) -> dict[int, float]:
    """Hourly prices from a forecast entity: a list under ``forecast`` / ``prices`` / ``data`` /
    ``raw_today`` + ``raw_tomorrow`` with a time key (start / time / datetime / start_time) and a
    value key (value / price / price_nok). NOK/kWh excl. VAT expected; øre (median 5–200) and
    NOK/MWh (median > 200) are converted."""
    rows = []
    for key in ("forecast", "prices", "data", "raw_today", "raw_tomorrow"):
        v = attrs.get(key)
        if isinstance(v, list):
            rows += [r for r in v if isinstance(r, dict)]
    out: dict[int, list[float]] = {}
    for r in rows:
        t = next((r[k] for k in ("start", "time", "datetime", "start_time", "hour") if r.get(k) is not None), None)
        val = next((r[k] for k in ("value", "price", "price_nok", "total") if r.get(k) is not None), None)
        if t is None or val is None:
            continue
        try:
            ts = t if isinstance(t, datetime) else datetime.fromisoformat(str(t).replace("Z", "+00:00"))
            out.setdefault(hour_key(ts), []).append(float(val))
        except (TypeError, ValueError):
            continue
    hourly = {k: _mean(v) for k, v in out.items()}
    if hourly:
        med = statistics.median(hourly.values())
        div = 1000.0 if med > 200 else 100.0 if med > 5 else 1.0
        hourly = {k: v / div for k, v in hourly.items()}
    return hourly
