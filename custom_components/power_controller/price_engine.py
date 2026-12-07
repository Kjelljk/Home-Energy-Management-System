"""Energy price engine (Loop 1).

Builds a 72-hour all-in price series that works for all three Norwegian household
price regimes:

* ``norgespris``      – fixed state price up to a monthly volume cap, spot above the cap
* ``spot_support``    – Nord Pool spot with *strømstøtte* (state electricity support) (90 % above a threshold, up to cap)
* ``spot``            – plain Nord Pool spot (no support scheme)

On top of the energy price comes the supplier mark-up, the grid operator's
time-of-use *energiledd* (e.g. weekday day vs. night/weekend/holiday),
*forbruksavgift* + Enova fee, and VAT.  All component inputs are **excluding VAT**.

The engine also tracks the *kapasitetsledd* (mean of the three highest hourly
energies on three distinct days) and exposes a *cost-neutral hourly energy
allowance* used by the planner and the real-time limiter.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import lru_cache
import calendar
import statistics

from . import spot_forecast
from .price_lists import PriceList, PriceListSchedule
from .const import PLANNING_HORIZON_HOURS, TARIFF_BUFFER_KWH, PriceModel
from .grid_tariff import GridTariffSchedule, TariffVersion


# ---------------------------------------------------------------------------
# Norwegian public holidays (pure python, no external dependency)
# ---------------------------------------------------------------------------
def _easter_sunday(year: int) -> date:
    """Anonymous Gregorian algorithm (Meeus/Jones/Butcher)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


@lru_cache(maxsize=16)
def norwegian_public_holidays(year: int) -> frozenset[date]:
    """Return the Norwegian public holidays  for ``year``."""
    easter = _easter_sunday(year)
    fixed = {
        date(year, 1, 1),    # New Year's Day
        date(year, 5, 1),    # Labour Day
        date(year, 5, 17),   # Constitution Day
        date(year, 12, 25),  # Christmas Day
        date(year, 12, 26),  # Boxing Day
    }
    moving = {
        easter - timedelta(days=3),   # Maundy Thursday
        easter - timedelta(days=2),   # Good Friday
        easter,                       # Easter Sunday
        easter + timedelta(days=1),   # Easter Monday
        easter + timedelta(days=39),  # Ascension Day
        easter + timedelta(days=49),  # Whit Sunday
        easter + timedelta(days=50),  # Whit Monday
    }
    return frozenset(fixed | moving)


def is_norwegian_workday(day: date) -> bool:
    """Mon–Fri and not a Norwegian public holiday."""
    return day.weekday() < 5 and day not in norwegian_public_holidays(day.year)


def build_workday_mask(
    start_time: datetime,
    horizon: int = PLANNING_HORIZON_HOURS,
    today_override: bool | None = None,
) -> list[bool]:
    """Per-hour workday flags for the horizon.

    ``today_override`` (e.g. from ``binary_sensor.workday_sensor``) wins for the current
    calendar day; all other days use the built-in Norwegian holiday calendar.
    """
    mask: list[bool] = []
    today = start_time.date()
    for idx in range(horizon):
        d = (start_time + timedelta(hours=idx)).date()
        if d == today and today_override is not None:
            mask.append(bool(today_override))
        else:
            mask.append(is_norwegian_workday(d))
    return mask


# ---------------------------------------------------------------------------
# Price series
# ---------------------------------------------------------------------------
@dataclass
class PriceSeries72h:
    """72-hour hourly price breakdown (NOK/kWh). Component lists are excl. VAT except totals."""

    timestamps: list[datetime]
    raw_spot_72h: list[float]
    spot_after_support_72h: list[float]
    grid_price_72h: list[float]
    fee_and_vat_72h: list[float]
    total_price_72h: list[float]
    spot_is_forecast_72h: list[bool]
    price_model: str = PriceModel.NORGESPRIS.value
    grid_period_72h: list[str] = field(default_factory=list)
    # 15-minute resolution (Nord Pool quarter prices), 288 entries from start_time
    total_price_15m: list[float] = field(default_factory=list)
    raw_spot_15m: list[float] = field(default_factory=list)
    energy_15m: list[float] = field(default_factory=list)      # energy part incl. mark-up, ex VAT


def next_tier_above(value_kw: float, uppers: list[float], threshold_in_next: bool = True) -> float:
    """Upper bound of the capacity step that ``value_kw`` falls into (from the tariff's steps).
    With ``threshold_in_next`` (usual in Norway) exactly 5.0 kW lands in the 5–10 kW step."""
    for upper in sorted(uppers):
        if (value_kw < upper) if threshold_in_next else (value_kw <= upper):
            return upper
    return max(uppers) * 2 if uppers else value_kw


class EnergyPriceEngine:
    """Calculates 72h electricity cost series and tracks monthly kapasitetsledd peaks."""

    def __init__(
        self,
        price_model: PriceModel | str = PriceModel.NORGESPRIS,
        norgespris_nok: float = 0.40,
        norgespris_volume_kwh: float = 5000.0,
        support_threshold_nok: float = 0.77,
        support_rate: float = 0.90,
        support_volume_kwh: float = 5000.0,
        supplier_markup_nok: float = 0.0,
        vat_percent: float = 25.0,
        baseload_24h_kw: float = 0.4,
        baseload_daytime_kw: float = 0.6,
        grid_tariff: GridTariffSchedule | None = None,
    ) -> None:
        # Energy price regime (Norgespris / spot + strømstøtte / spot). Values excl. VAT.
        self.price_model = PriceModel(price_model)
        # 2.16.0: Norgespris / strømstøtte values come from price lists with a valid-from date;
        # the attributes below read and write the list in effect today (number entities)
        self.price_lists = PriceListSchedule([PriceList(
            "base", "Prices", "2000-01-01", norgespris_nok=norgespris_nok, norgespris_volume_kwh=norgespris_volume_kwh,
            support_threshold_nok=support_threshold_nok, support_rate=support_rate,
            support_volume_kwh=support_volume_kwh)])
        # 2.17.2: the supplier agreement (mark-up per kWh, fixed monthly fee) has its own lists –
        # it changes on other dates than Norgespris / strømstøtte
        self.supplier_lists = PriceListSchedule([PriceList(
            "supplier", "Supplier agreement", "2000-01-01", supplier_markup_nok=supplier_markup_nok)])
        self.vat_percent = vat_percent
        self.baseload_24h_kw = baseload_24h_kw
        self.baseload_daytime_kw = baseload_daytime_kw
        # Grid tariff (energiledd periods, fees, capacity steps) – fully user editable
        self.grid_tariff: GridTariffSchedule = grid_tariff or GridTariffSchedule.from_list(None)

        self.selected_tariff_kw: float = 5.0
        self.active_tariff_kw: float = 5.0
        # 2.23.2: margin below the step, kWh per hour (setting *Capacity Step Buffer*)
        self.buffer_kwh: float = TARIFF_BUFFER_KWH
        # 2.14.0: a higher step is never taken automatically. The step the month's peaks point to
        # is *pending* until the user accepts it (measurement errors can fake a high peak).
        self.approved_tariff_kw: float = 0.0
        self._pending_seen_kw: float = 0.0
        self.daily_peaks: dict[str, float] = {}       # in use: measured, or the user's correction
        # 2.23.0: the user's corrections of a day's peak (e.g. the grid operator's value after a meter
        # outage), ISO date -> kWh. They win over the measurement and survive the statistics rebuild.
        self.peak_overrides: dict[str, float] = {}
        self.measured_peaks: dict[str, float] = {}    # what the meter said (shown next to a correction)
        self.monthly_energy_kwh: float = 0.0
        self.monthly_cost_nok: float = 0.0
        # Hourly spot history keyed by ISO date -> 24 hourly prices (NOK/kWh ex. VAT)
        self.spot_history: dict[str, list[float]] = {}
        # 2.19.0 forecast inputs and accuracy (see spot_forecast.py)
        self.outdoor_history: dict[str, float] = {}           # ISO date -> daily mean outdoor °C
        self.outdoor_forecast_72h: list[float] | None = None  # set by the coordinator
        self.external_forecast: dict[int, float] = {}         # hour key -> NOK/kWh (optional entity)
        self.spot_forecasts: dict[str, list[float]] = {}      # ISO date -> latest 24 h forecast for it
        self.forecast_errors: dict[str, float] = {}           # ISO date -> mean absolute error

    # ------------------------------------------------------------------
    # Energy price lists (2.16.0)
    # ------------------------------------------------------------------
    def price_list(self, day: date | None = None) -> PriceList:
        return self.price_lists.version_for(day or date.today())

    def supplier_list(self, day: date | None = None) -> PriceList:
        return self.supplier_lists.version_for(day or date.today())

    def _pl_get(name, supplier=False):  # noqa: N805 – property factory
        pick = (lambda self: self.supplier_list()) if supplier else (lambda self: self.price_list())
        return property(lambda self: getattr(pick(self), name),
                        lambda self, v: setattr(pick(self), name, float(v)))

    norgespris_nok = _pl_get("norgespris_nok")
    norgespris_volume_kwh = _pl_get("norgespris_volume_kwh")
    support_threshold_nok = _pl_get("support_threshold_nok")
    support_rate = _pl_get("support_rate")
    support_volume_kwh = _pl_get("support_volume_kwh")
    supplier_markup_nok = _pl_get("supplier_markup_nok", True)
    supplier_monthly_fee_nok = _pl_get("supplier_monthly_fee_nok", True)
    del _pl_get

    def supplier_fee_month_nok(self, day: date | None = None, incl_vat: bool = True) -> float:
        """The supplier's fixed monthly fee for the month of ``day`` (2.17.2). Not part of any
        hourly price – it does not change with consumption."""
        fee = float(self.supplier_list(day).supplier_monthly_fee_nok)
        return round(fee * (1 + self.vat_percent / 100.0) if incl_vat else fee, 2)

    # ------------------------------------------------------------------
    # Kapasitetsledd
    # ------------------------------------------------------------------
    def tariff_version(self, day: date | None = None) -> TariffVersion:
        return self.grid_tariff.version_for(day or date.today())

    def capacity_uppers(self, day: date | None = None) -> list[float]:
        return self.tariff_version(day).step_uppers()

    def capacity_charge_nok(self, day: date | None = None, incl_vat: bool = True) -> float:
        """Monthly kapasitetsledd for the current top-3 average (what the month costs so far)."""
        ex = self.tariff_version(day).monthly_capacity_ex_vat(self.monthly_max_kw, self.vat_percent)
        return round(ex * (1 + self.vat_percent / 100.0) if incl_vat else ex, 2)

    def set_selected_tariff_kw(self, tariff_kw: float) -> None:
        """Set the user-selected target step; the active step never drops below what the
        month's peaks have already locked in."""
        self.selected_tariff_kw = float(tariff_kw)
        self._apply_active_step()

    def _apply_active_step(self) -> None:
        self.active_tariff_kw = max(self.selected_tariff_kw, self.approved_tariff_kw)

    @property
    def pending_tariff_kw(self) -> float:
        """The higher step the month's top-3 points to, waiting for the user's approval (0 = none)."""
        locked = self.locked_tier_kw()
        return locked if locked > self.active_tariff_kw else 0.0

    def next_step_kw(self, day: date | None = None) -> float | None:
        """The capacity step above the one in use (None at the top)."""
        ups = [u for u in self.capacity_uppers(day) if u > self.active_tariff_kw + 1e-6]
        return min(ups) if ups else None

    def step_fee_nok(self, step_kw: float, day: date | None = None) -> float:
        """Monthly capacity charge incl. VAT for staying inside the step with upper bound ``step_kw``."""
        version = self.tariff_version(day)
        probe = step_kw - 0.01 if version.threshold_in_next_step else step_kw
        return round(version.monthly_capacity_ex_vat(max(0.0, probe), self.vat_percent) * (1 + self.vat_percent / 100.0), 2)

    def accept_step(self, step_kw: float) -> bool:
        """2.19.0: the user accepts a higher step for the rest of the month (step advice)."""
        if step_kw <= self.active_tariff_kw + 1e-6:
            return False
        self.approved_tariff_kw = max(self.approved_tariff_kw, float(step_kw))
        self._apply_active_step()
        return True

    def accept_pending_step(self) -> bool:
        """The user confirmed the higher step (e.g. checked in the grid operator's app). It applies
        for the rest of the month. Returns False when nothing was pending."""
        pending = self.pending_tariff_kw
        if pending <= 0:
            return False
        self.approved_tariff_kw = pending
        self._apply_active_step()
        return True

    @property
    def monthly_max_kw(self) -> float:
        """Average of the 3 highest daily peaks (3 distinct days). With fewer than three days
        recorded, the average of the available days is shown."""
        if not self.daily_peaks:
            return 0.0
        top = sorted(self.daily_peaks.values(), reverse=True)[:3]
        return sum(top) / len(top)

    def locked_tier_kw(self) -> float:
        """The step that is already unavoidable this month (requires 3 distinct days).

        Note: the selected tariff's number is the *upper bound* of the step the user wants
        to stay in (e.g. ``5 kW`` = stay inside 2–5 kW)."""
        if len(self.daily_peaks) < 3:
            return 0.0
        mean3 = self.monthly_max_kw
        version = self.tariff_version()
        inside = mean3 < self.selected_tariff_kw if version.threshold_in_next_step else mean3 <= self.selected_tariff_kw
        if inside:
            return 0.0
        return next_tier_above(mean3, version.step_uppers(), version.threshold_in_next_step)

    def norgespris_status(self, now: datetime, energy_this_hour_kwh: float = 0.0) -> dict:
        """Remaining Norgespris volume this month and when it is expected to run out
        (linear projection from the average daily use so far this month)."""
        import calendar

        volume = float(self.price_list(now.date()).norgespris_volume_kwh)
        used = max(0.0, float(self.monthly_energy_kwh) + max(0.0, float(energy_this_hour_kwh)))
        remaining = max(0.0, volume - used)
        days_in_month = calendar.monthrange(now.year, now.month)[1]
        elapsed_days = max(1.0 / 24.0, (now.day - 1) + (now.hour + now.minute / 60.0) / 24.0)
        per_day = used / elapsed_days
        projected = used + per_day * max(0.0, days_in_month - elapsed_days)
        reach = None
        if per_day > 0 and remaining > 0:
            days_left = remaining / per_day
            if elapsed_days + days_left < days_in_month:
                reach = (now + timedelta(days=days_left)).date().isoformat()
        elif remaining <= 0:
            reach = now.date().isoformat()
        return {
            "active": self.price_model == PriceModel.NORGESPRIS,
            "volume_kwh": round(volume, 1),
            "used_kwh": round(used, 1),
            "remaining_kwh": round(remaining, 1),
            "used_pct": round(100.0 * used / volume, 1) if volume > 0 else 0.0,
            "avg_per_day_kwh": round(per_day, 1),
            "projected_month_kwh": round(projected, 0),
            "projected_reach_date": reach,
        }

    def reset_monthly_counters(self) -> None:
        self.daily_peaks.clear()
        self.measured_peaks.clear()
        self.monthly_energy_kwh = 0.0
        self.monthly_cost_nok = 0.0
        self.approved_tariff_kw = 0.0
        self._pending_seen_kw = 0.0
        self.active_tariff_kw = self.selected_tariff_kw

    def record_hourly_consumption(
        self,
        hour_ts: datetime,
        energy_kwh: float,
        total_price_nok_per_kwh: float = 0.0,
        count_peak: bool = True,
    ) -> bool:
        """Record a completed hour. Returns True if a (higher) step became pending.

        The active step is NOT raised here – see ``accept_pending_step``.

        ``count_peak=False`` books energy and cost but keeps the hour out of the daily peaks
        (used for implausible hours from the statistics, e.g. several hours lumped together)."""
        energy_kwh = max(0.0, float(energy_kwh))
        self.monthly_energy_kwh += energy_kwh
        self.monthly_cost_nok += energy_kwh * max(0.0, float(total_price_nok_per_kwh))
        if not count_peak:
            return False

        day_key = hour_ts.strftime("%Y-%m-%d")
        if energy_kwh > self.measured_peaks.get(day_key, 0.0):
            self.measured_peaks[day_key] = energy_kwh
        if day_key in self.peak_overrides:
            self.daily_peaks[day_key] = self.peak_overrides[day_key]
        elif energy_kwh > self.daily_peaks.get(day_key, 0.0):
            self.daily_peaks[day_key] = energy_kwh

        before = self._pending_seen_kw
        self._pending_seen_kw = self.pending_tariff_kw
        return self._pending_seen_kw > before

    def apply_peak_overrides(self, month: str) -> None:
        """Put the user's corrections into the daily peaks (``month`` = "YYYY-MM"); corrections of
        other months are dropped – the month's top-3 starts again every month."""
        self.peak_overrides = {k: v for k, v in self.peak_overrides.items() if k.startswith(month)}
        for k, v in self.peak_overrides.items():
            self.daily_peaks[k] = float(v)

    def set_peak_override(self, day: str, kwh: float | None, month: str) -> None:
        """Correct a day's peak (kWh in its highest hour); ``None`` goes back to the measured value."""
        if kwh is None:
            self.peak_overrides.pop(day, None)
            if day in self.measured_peaks:
                self.daily_peaks[day] = self.measured_peaks[day]
            else:
                self.daily_peaks.pop(day, None)
        else:
            self.peak_overrides[day] = round(max(0.0, float(kwh)), 3)
        self.apply_peak_overrides(month)
        self._apply_active_step()
        self._pending_seen_kw = self.pending_tariff_kw

    def peaks_table(self) -> dict:
        """Every day of the month with its peak in use, the measured one and a correction; top-3 marked."""
        days = sorted(set(self.daily_peaks) | set(self.measured_peaks))
        top = sorted(self.daily_peaks.items(), key=lambda kv: -kv[1])[:3]
        top_days = {k for k, _ in top}
        return {"days": [{"day": k, "kwh": round(self.daily_peaks.get(k, 0.0), 3),
                          "measured_kwh": round(self.measured_peaks[k], 3) if k in self.measured_peaks else None,
                          "override_kwh": self.peak_overrides.get(k), "top3": k in top_days} for k in days],
                "top3_mean_kw": round(self.monthly_max_kw, 3)}

    @staticmethod
    def safe_day_cap_kwh(fixed: list[float], days_left: int, target: float) -> float:
        """2.23.2: the highest hour every remaining day may reach while the month's top-3 average
        stays at or below ``target`` (step minus buffer), with the peaks in ``fixed`` already set.
        The remaining days (at most three of them can be in the top-3) all at the same level.
        0.0 when the fixed peaks alone already exceed it."""
        n = max(0, min(3, int(days_left)))
        top = sorted(fixed, reverse=True)
        if n == 0:
            return 0.0

        def ok(c: float) -> bool:
            t = sorted(top + [c] * n, reverse=True)[:3]
            return sum(t) / 3.0 <= target + 1e-9

        if not ok(0.0):
            return 0.0
        lo, hi = 0.0, max(target * 3.0, 1.0)
        for _ in range(50):
            mid = (lo + hi) / 2.0
            lo, hi = (mid, hi) if ok(mid) else (lo, mid)
        return lo

    def _month_caps(self, day: date, base: float, target: float) -> tuple[float, float]:
        """(cap for ``day``, cap for each later day of the month).

        Rules (no speculation – never above the step minus buffer for a day not yet spent):
        1. Every day may reach the level that keeps the month's top-3 average at or below the step
           minus buffer, given the peaks already set (2.23.2 – an earlier high day, e.g. after a
           failed pause, lowers it; was: the step minus buffer always).
        2. Today's peak so far is already 'paid' – later hours today may reach it.
        3. A level at or below the 3rd-highest peak of the finished days never enters the top-3.
        """
        day_key = day.strftime("%Y-%m-%d")
        month = day_key[:7]
        today_peak = self.daily_peaks.get(day_key, 0.0)
        finished = [v for k, v in self.daily_peaks.items() if k != day_key and k.startswith(month)]
        third = sorted(finished, reverse=True)[2] if len(finished) >= 3 else 0.0
        left = calendar.monthrange(day.year, day.month)[1] - day.day + 1
        c_day = min(base, self.safe_day_cap_kwh(finished, left, target))
        day_cap = max(0.2, c_day, today_peak, third)
        c_later = min(base, self.safe_day_cap_kwh(finished + [day_cap], left - 1, target))
        later_cap = max(0.2, c_later, third)
        return round(day_cap, 3), round(later_cap, 3)

    def hourly_energy_allowance_kwh(self, day: date, buffer_kwh: float | None = None) -> float:
        """Max kWh an hour on ``day`` may use without the capacity charge going up (see _month_caps).
        While a higher step is pending (not yet accepted) only the step in use minus buffer applies:
        the peaks that point to it may be measurement errors, so the house stays inside the step."""
        base = max(0.2, self.active_tariff_kw - (self.buffer_kwh if buffer_kwh is None else buffer_kwh))
        if self.pending_tariff_kw > 0:
            return round(base, 3)
        return self._month_caps(day, base, base)[0]

    def hourly_cap_series_72h(self, start_time: datetime, horizon: int = PLANNING_HORIZON_HOURS,
                              step_kw: float | None = None) -> list[float]:
        """Per-hour kWh allowance for the planner: today's cap, then the cap of the later days.

        2.15.0: the step in use (incl. an accepted higher step) only lasts until the month ends –
        hours in the next month use the *selected* step, as the counters reset at midnight.
        2.23.2: the later days of the month get the level that keeps the top-3 average inside the
        step (was: the step minus buffer, which a high earlier day could push over the step)."""
        caps: list[float] = []
        today = start_time.date()
        base = max(0.2, (step_kw or self.active_tariff_kw) - self.buffer_kwh)
        next_month = max(0.2, self.selected_tariff_kw - self.buffer_kwh)
        if self.pending_tariff_kw > 0 and step_kw is None:
            today_cap = later_cap = base
        else:
            today_cap, later_cap = self._month_caps(today, base, base)
        for idx in range(horizon):
            d = (start_time + timedelta(hours=idx)).date()
            if (d.year, d.month) != (today.year, today.month):
                caps.append(next_month)
            else:
                caps.append(today_cap if d == today else later_cap)
        return caps

    # ------------------------------------------------------------------
    # Spot prices
    # ------------------------------------------------------------------
    @staticmethod
    def average_quarter_hourly_prices(prices: list[float]) -> list[float]:
        """Average 15-minute Nord Pool prices (96/day) into hourly prices."""
        if not prices:
            return []
        if len(prices) < 4:
            return [float(statistics.mean(prices))]
        return [float(statistics.mean(prices[i : i + 4])) for i in range(0, len(prices), 4) if prices[i : i + 4]]

    def update_spot_history(self, day_start: datetime | date, hourly_prices_24h: list[float]) -> None:
        """Cache a full day of hourly prices (keeps HISTORY_DAYS). When the day was forecast
        before, the forecast's error is recorded (2.19.0)."""
        if len(hourly_prices_24h) < 24:
            return
        d = day_start.date() if isinstance(day_start, datetime) else day_start
        key = d.isoformat()
        actual = [float(x) for x in hourly_prices_24h[:24]]
        if key not in self.spot_history and key in self.spot_forecasts:
            err = spot_forecast.forecast_error(self.spot_forecasts.pop(key), actual)
            if err is not None:
                self.forecast_errors[key] = err
                for old in sorted(self.forecast_errors)[:-spot_forecast.HISTORY_DAYS]:
                    self.forecast_errors.pop(old, None)
        self.spot_history[key] = actual
        for old in sorted(self.spot_history)[:-spot_forecast.HISTORY_DAYS]:
            self.spot_history.pop(old, None)

    def record_outdoor_mean(self, day: date, mean_c: float) -> None:
        self.outdoor_history[day.isoformat()] = round(float(mean_c), 2)
        for old in sorted(self.outdoor_history)[:-spot_forecast.HISTORY_DAYS]:
            self.outdoor_history.pop(old, None)

    def forecast_accuracy(self, days: int = 14) -> dict:
        """Mean absolute error of the day-ahead forecast over the last ``days`` days."""
        errs = [self.forecast_errors[k] for k in sorted(self.forecast_errors)[-days:]]
        return {"days": len(errs), "mae_nok": round(sum(errs) / len(errs), 4) if errs else None,
                "per_day": {k: self.forecast_errors[k] for k in sorted(self.forecast_errors)[-days:]}}

    def _history_price(self, ts: datetime) -> float | None:
        """Price at the same hour on the same weekday one (or two) week(s) earlier."""
        for weeks in (1, 2):
            arr = self.spot_history.get((ts.date() - timedelta(days=7 * weeks)).isoformat())
            if arr and len(arr) == 24:
                return arr[ts.hour]
        return None

    def forecast_missing_spot_prices(
        self,
        start_time: datetime,
        known_hourly_spots: list[float],
        horizon: int = PLANNING_HORIZON_HOURS,
    ) -> tuple[list[float], list[bool]]:
        """Extend known prices to the horizon with the local forecast model (2.19.0, see
        spot_forecast.py). Returns (prices, is_forecast flags). Whole days that are forecast are
        remembered so the forecast can be checked when Nord Pool's prices arrive."""
        prices, flags = spot_forecast.forecast(
            start_time, known_hourly_spots, horizon, self.spot_history,
            lambda d: not is_norwegian_workday(d), self.outdoor_history, self.outdoor_forecast_72h,
            self.external_forecast)
        by_day: dict[date, list[tuple[int, float, bool]]] = {}
        for idx, (p, f) in enumerate(zip(prices, flags)):
            ts = start_time + timedelta(hours=idx)
            by_day.setdefault(ts.date(), []).append((ts.hour, p, f))
        for d, rows in by_day.items():
            if len(rows) == 24 and all(f for _, _, f in rows) and d.isoformat() not in self.spot_history:
                self.spot_forecasts[d.isoformat()] = [p for _, p, _ in sorted(rows)]
        for old in sorted(self.spot_forecasts)[:-5]:
            self.spot_forecasts.pop(old, None)
        return prices, flags

    # ------------------------------------------------------------------
    # Baseload & price series
    # ------------------------------------------------------------------
    def build_baseload_series_72h(
        self,
        start_time: datetime,
        workday_mask_72h: list[bool],
        is_away: bool = False,
        horizon: int = PLANNING_HORIZON_HOURS,
        away_mask_72h: list[bool] | None = None,
        occupied_mask_72h: list[bool] | None = None,
    ) -> list[float]:
        """Uncontrolled house baseload (kW) per hour.

        ``occupied_mask_72h`` (from the occupancy profile) decides when the daytime baseload
        applies; without it a fixed default (07–09 & 15–23 on workdays, 07–23 otherwise) is used."""
        loads: list[float] = []
        for idx in range(horizon):
            ts = start_time + timedelta(hours=idx)
            kw = self.baseload_24h_kw
            away = away_mask_72h[idx] if away_mask_72h and idx < len(away_mask_72h) else is_away
            if not away:
                workday = workday_mask_72h[idx] if idx < len(workday_mask_72h) else ts.weekday() < 5
                hr = ts.hour
                if occupied_mask_72h is not None and idx < len(occupied_mask_72h):
                    occupied = occupied_mask_72h[idx]
                else:
                    occupied = ((7 <= hr < 9) or (15 <= hr < 23)) if workday else (7 <= hr < 23)
                if occupied:
                    kw += self.baseload_daytime_kw
            loads.append(round(kw, 3))
        return loads

    def grid_price_at(self, ts: datetime, is_workday: bool) -> tuple[float, float, str]:
        """(energiledd ex. VAT, energy fee ex. VAT, period name) for the hour starting at ``ts``.
        A non-working Mon–Fri (public holiday / workday sensor off) counts as a holiday."""
        version = self.grid_tariff.version_for(ts.date())
        is_holiday = ts.weekday() < 5 and not is_workday
        price, name = version.energy_price(ts, is_holiday, self.vat_percent)
        return price, version.energy_fee_ex_vat(self.vat_percent), name

    def energy_price_after_support(self, raw_spot: float, kwh_used_this_month: float, day: date | None = None) -> float:
        """Energy price (ex. VAT, excl. mark-up) after Norgespris / strømstøtte, with the price list
        valid on ``day`` (today when not given)."""
        return self.energy_price_for_model(self.price_model, raw_spot, kwh_used_this_month, day)

    def energy_price_for_model(self, model: PriceModel | str, raw_spot: float, kwh_used_this_month: float,
                               day: date | None = None) -> float:
        """Energy price (ex. VAT, excl. mark-up) under ``model``, whatever model is chosen – the
        Price page shows the other models next to the one in use (2.22.2)."""
        pl = self.price_list(day)
        if model == PriceModel.NORGESPRIS and kwh_used_this_month < pl.norgespris_volume_kwh:
            return pl.norgespris_nok
        if model == PriceModel.SPOT_SUPPORT and kwh_used_this_month < pl.support_volume_kwh:
            return raw_spot - pl.support_rate * max(0.0, raw_spot - pl.support_threshold_nok)
        return raw_spot

    def build_72h_price_series(
        self,
        start_time: datetime,
        spot_prices_72h: list[float],
        workday_mask_72h: list[bool],
        monthly_kwh_used: float,
        expected_load_kwh_72h: list[float] | None = None,
        spot_quarters: list[float] | None = None,
    ) -> PriceSeries72h:
        """All-in price per hour: (energy + mark-up + grid + fees) × (1 + VAT).

        ``spot_quarters`` (known 15-minute spot prices from the current hour on) adds the
        288-entry 15-minute series used by the planner. Unknown quarters use the hourly
        (possibly forecast) price. Grid tariff and fees are per hour."""
        horizon = PLANNING_HORIZON_HOURS
        spots, forecast_flags = self.forecast_missing_spot_prices(start_time, spot_prices_72h, horizon)
        loads = (
            expected_load_kwh_72h
            if expected_load_kwh_72h and len(expected_load_kwh_72h) >= horizon
            else [self.baseload_24h_kw + 0.5] * horizon
        )
        vat_mult = self.vat_percent / 100.0
        running_kwh = float(monthly_kwh_used)

        timestamps, after_support, grid_prices, fees_and_vat, totals, periods = [], [], [], [], [], []
        q_tot: list[float] = []
        q_spots: list[float] = []
        q_en: list[float] = []
        for idx in range(horizon):
            ts = start_time + timedelta(hours=idx)
            if idx > 0 and ts.month != timestamps[-1].month:
                running_kwh = 0.0
            timestamps.append(ts)

            energy = self.energy_price_after_support(float(spots[idx]), running_kwh, ts.date())
            running_kwh += max(0.0, float(loads[idx]))
            workday = workday_mask_72h[idx] if idx < len(workday_mask_72h) else is_norwegian_workday(ts.date())
            grid, fee, period_name = self.grid_price_at(ts, workday)
            periods.append(period_name)

            markup = self.supplier_list(ts.date()).supplier_markup_nok
            basis = energy + markup + grid + fee
            fee_vat = fee + basis * vat_mult
            total = energy + markup + grid + fee_vat

            for q in range(4):
                qi = idx * 4 + q
                sq = float(spot_quarters[qi]) if spot_quarters and qi < len(spot_quarters) and spot_quarters[qi] is not None \
                    else float(spots[idx])
                q_spots.append(round(sq, 5))
                e_q = self.energy_price_after_support(sq, running_kwh - max(0.0, float(loads[idx])) + 0.25 * q * max(0.0, float(loads[idx])),
                                                     ts.date())
                b_q = e_q + markup + grid + fee
                q_tot.append(round(e_q + markup + grid + fee + b_q * vat_mult, 5))
                q_en.append(round(e_q + markup, 5))

            after_support.append(round(energy, 5))
            grid_prices.append(round(grid, 5))
            fees_and_vat.append(round(fee_vat, 5))
            totals.append(round(total, 5))

        return PriceSeries72h(
            timestamps=timestamps,
            raw_spot_72h=[round(x, 5) for x in spots],
            spot_after_support_72h=after_support,
            grid_price_72h=grid_prices,
            fee_and_vat_72h=fees_and_vat,
            total_price_72h=totals,
            spot_is_forecast_72h=forecast_flags,
            price_model=self.price_model.value,
            grid_period_72h=periods,
            total_price_15m=q_tot,
            raw_spot_15m=q_spots,
            energy_15m=q_en,
        )
