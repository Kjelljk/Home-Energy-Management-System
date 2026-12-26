"""What the car itself tells: home or away, its own charge timer, cabin preheating and the outdoor
temperature it measures (pure Python, unit-tested, 2.28.0).

* **Charge timer:** with the car's timer on, it only accepts charging between its start and stop time.
  Preheating is accepted at any time.
* **Preheating:** a calendar event starts when the car must be WARM; the preheating runs the
  PREHEAT_MIN minutes before it. It draws power for the cabin, not for the battery, so it comes on top
  of the charging need and is planned as a fixed load.
* Power Controller only reads the car – it never changes the timer or starts the climate.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import math
import re

from .const import EV_LOSS_COLD_T_C, EV_LOSS_WARM_T_C

PREHEAT_MIN = 30.0             # a preheating lasts this long
PREHEAT_CONFIRM_S = 600.0      # a planned one is offered power this long before the car has confirmed it (cloud delay)
PREHEAT_MAX_S = 3600.0         # "running" for longer than this is an old value from the car
PREHEAT_REQUESTS = ("timer", "now_from_remote")      # climate requests that mean preheating (not driving)
CAR_TEMP_MAX_AGE_S = 3 * 3600.0
CAR_TEMP_BLEND_H = 6.0         # the car's reading counts now and fades into the forecast over this time
LEARN_MIN_S = 600.0
LEARN_KEEP = 20
OFFER_MARGIN_KW = 0.25


def parse_hhmm(value: object) -> int | None:
    """Minutes after midnight from a time entity ("22:00:00", also with a date in front)."""
    m = re.search(r"(?:^|[T ])(\d{1,2}):(\d{2})(?::\d{2}|$)", str(value or "").strip())
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    return h * 60 + mi if h < 24 and mi < 60 else None


def in_window(minute: int, window: tuple[int, int] | None) -> bool:
    """Is this minute of the day inside (start, stop)? The window may cross midnight; None or
    start = stop: no limit."""
    if window is None or window[0] == window[1]:
        return True
    a, b = window
    return a <= minute < b if a < b else (minute >= a or minute < b)


def window_mask(start: datetime, n: int, window: tuple[int, int] | None, localize=lambda x: x) -> list[bool]:
    """Per 15 minutes from ``start``: does the car accept charging in the whole quarter?"""
    out = []
    for i in range(n):
        t = localize(start + timedelta(minutes=15 * i))
        m = t.hour * 60 + t.minute
        out.append(in_window(m, window) and in_window((m + 14) % 1440, window))
    return out


def window_text(window: tuple[int, int] | None) -> str:
    return "–".join(f"{m // 60:02d}:{m % 60:02d}" for m in window) if window else ""


def blend_outdoor(forecast: list[float], car_c: float | None) -> list[float]:
    """Hourly outdoor temperature for the car: its own reading now, the forecast after CAR_TEMP_BLEND_H."""
    if car_c is None or not forecast:
        return list(forecast)
    off = float(car_c) - float(forecast[0])
    return [round(float(t) + off * max(0.0, 1.0 - h / CAR_TEMP_BLEND_H), 2) for h, t in enumerate(forecast)]


def ready_times(events: list[dict], parse_dt) -> list[datetime]:
    """Calendar events -> the times the car must be warm (their start). All-day events have no time."""
    out = set()
    for ev in events or []:
        raw = ev.get("start")
        if not isinstance(raw, datetime) and len(str(raw or "").strip()) <= 10:
            continue
        ts = raw if isinstance(raw, datetime) else parse_dt(str(raw))
        if ts is not None and ts.tzinfo is not None:
            out.add(ts)
    return sorted(out)


def preheat_intervals(ready: list[datetime], running_until: datetime | None, now: datetime) -> list[tuple[datetime, datetime]]:
    """Preheating from now on: the running one, and PREHEAT_MIN before each ready time. Overlaps merge."""
    raw = [(r - timedelta(minutes=PREHEAT_MIN), r) for r in ready if r > now]
    if running_until is not None and running_until > now:
        raw.append((now, running_until))
    out: list[tuple[datetime, datetime]] = []
    for a, b in sorted(raw):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(b, out[-1][1]))
        else:
            out.append((a, b))
    return out


def preheat_profile(intervals: list[tuple[datetime, datetime]], start: datetime, n: int, kw_at) -> list[float]:
    """Mean kW per 15 minutes from ``start``; ``kw_at(hour index)`` is the power at that hour's temperature."""
    out = []
    for i in range(n):
        a = start + timedelta(minutes=15 * i)
        b = a + timedelta(minutes=15)
        s = sum(max(0.0, (min(b, y) - max(a, x)).total_seconds()) for x, y in intervals)
        out.append(round(kw_at(i // 4) * min(1.0, s / 900.0), 3) if s > 0 else 0.0)
    return out


def is_preheating(climate_on: bool | None, request: str | None) -> bool | None:
    """Climate running AND requested by a timer or remotely = preheating; otherwise the car is in normal
    use. None = the car does not tell (nothing configured, or unavailable)."""
    if climate_on is False:
        return False
    if request is not None and request.strip().lower().replace(" ", "_") not in PREHEAT_REQUESTS:
        return False
    return climate_on


def preheat_kw(temp_c: float, mild_kw: float, cold_kw: float, samples: list | None = None) -> float:
    """Expected power at this outdoor temperature: linear between the setting at +15 °C and the one at
    −10 °C, corrected by measured preheatings at similar temperatures (``samples``: [°C, kW])."""
    def curve(t: float) -> float:
        f = min(1.0, max(0.0, (EV_LOSS_WARM_T_C - t) / (EV_LOSS_WARM_T_C - EV_LOSS_COLD_T_C)))
        return max(0.1, mild_kw + (cold_kw - mild_kw) * f)
    if mild_kw <= 0 and cold_kw <= 0:
        return 0.0
    w_sum, r_sum = 0.5, 0.5
    for t, kw in samples or []:
        w = math.exp(-abs(float(t) - temp_c) / 8.0)
        w_sum += w
        r_sum += w * float(kw) / curve(float(t))
    return round(curve(temp_c) * min(3.0, max(0.3, r_sum / w_sum)), 2)
