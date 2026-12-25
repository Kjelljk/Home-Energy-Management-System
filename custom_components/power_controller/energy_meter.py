"""Hourly energy accounting (pure Python, unit-tested).

Why this module exists (2.11.0): "Energy this hour" used the delta of the total import meter.
HAN/AMS meters often publish the cumulative register only once per hour, a few seconds AFTER
the hour change, and the controller closed the hour at :00:05 – after it had already reset the
counter. Result: "this hour" contained the previous hour, finished hours were booked as ~0 kWh,
and Month to date / top-3 / Norgespris never counted.

New design:
* :class:`HourEnergyTracker` integrates the grid power (kW) every control cycle – the same
  method as a kW→kWh utility meter that resets every hour. If such an hourly sensor is
  configured it is used directly (and trusted only once it has actually reset this hour).
* The hour is closed in the SAME step that detects the new hour, with the value of the hour that
  just ended, so nothing is lost between "close" and "reset".
* :func:`rebuild_month` re-creates the month (energy, cost, daily peaks, top-3, Norgespris) from
  the recorder's hourly statistics of the total meter – at start-up and every hour – so the
  numbers are right after a restart and a missed hour cannot stay wrong.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable

from .meter_watch import hour_key


@dataclass
class ClosedHour:
    hour_start: datetime
    kwh: float
    source: str          # "hour_sensor" | "integrated"
    full: bool = True    # observed for the whole hour (False after a start-up mid-hour)


@dataclass
class HourEnergyTracker:
    hour_start: datetime | None = None
    integral_kwh: float = 0.0            # ∫ grid power dt since hour_start
    last_ts: datetime | None = None
    last_kw: float = 0.0
    sensor_kwh: float | None = None      # last trusted value of the hourly sensor this hour
    sensor_seen_reset: bool = False
    started_mid_hour: bool = False
    # cumulative energy samples for the rolling 60-minute average
    _samples: list[tuple[datetime, float]] = field(default_factory=list)
    _cum_kwh: float = 0.0

    @staticmethod
    def _floor(ts: datetime) -> datetime:
        return ts.replace(minute=0, second=0, microsecond=0)

    def update(self, now: datetime, grid_kw: float | None, hour_sensor_kwh: float | None = None,
               hour_sensor_updated: datetime | None = None) -> ClosedHour | None:
        """Advance the tracker. Returns the closed hour when ``now`` is in a new clock hour."""
        kw = max(0.0, float(grid_kw)) if grid_kw is not None else self.last_kw
        start = self._floor(now)
        # rolling 60-minute average (cumulative energy, never reset)
        if self.last_ts is not None:
            self._cum_kwh += (self.last_kw + kw) / 2.0 * max(0.0, (now - self.last_ts).total_seconds()) / 3600.0
        closed: ClosedHour | None = None
        if self.hour_start is None:
            # first call (start-up): estimate what was used so far this hour from the current power
            self.hour_start = start
            self.integral_kwh = kw * (now - start).total_seconds() / 3600.0
            self.started_mid_hour = (now - start).total_seconds() > 60
        elif start > self.hour_start:
            # integrate up to the hour boundary at the previous power, then close the hour
            if self.last_ts is not None:
                self.integral_kwh += self.last_kw * max(0.0, (start - self.last_ts).total_seconds()) / 3600.0
            ended = self.hour_start
            if self.sensor_kwh is not None and self.sensor_seen_reset:
                # sensor value from the last read + integral of the few seconds after it
                kwh, src = max(self.sensor_kwh, 0.0), "hour_sensor"
                if self.last_ts is not None:
                    kwh += self.last_kw * max(0.0, (start - self.last_ts).total_seconds()) / 3600.0
            else:
                kwh, src = self.integral_kwh, "integrated"
            closed = ClosedHour(ended, round(kwh, 4), src, full=src == "hour_sensor" or not self.started_mid_hour)
            self.started_mid_hour = False
            self.hour_start = start
            self.integral_kwh = kw * (now - start).total_seconds() / 3600.0
            self.sensor_kwh = None
            self.sensor_seen_reset = False
            self.last_ts = now
            self.last_kw = kw
        if self.last_ts is not None and closed is None:
            self.integral_kwh += (self.last_kw + kw) / 2.0 * max(0.0, (now - self.last_ts).total_seconds()) / 3600.0
        # hourly utility-meter sensor: trust it only after it has reset in this hour
        if hour_sensor_kwh is not None:
            fresh = hour_sensor_updated is None or hour_sensor_updated >= self.hour_start
            if fresh and (self.sensor_seen_reset or hour_sensor_kwh <= self.integral_kwh + 0.3):
                self.sensor_seen_reset = True
                self.sensor_kwh = float(hour_sensor_kwh)
        self._samples.append((now, self._cum_kwh))
        cutoff = now - timedelta(minutes=65)
        while len(self._samples) > 2 and self._samples[1][0] < cutoff:
            self._samples.pop(0)
        self.last_ts = now
        self.last_kw = kw
        return closed

    @property
    def energy_this_hour_kwh(self) -> float:
        if self.sensor_kwh is not None and self.sensor_seen_reset:
            return max(0.0, self.sensor_kwh)
        return max(0.0, self.integral_kwh)

    @property
    def source(self) -> str:
        return "hour_sensor" if (self.sensor_kwh is not None and self.sensor_seen_reset) else "integrated"

    def avg_60min_kw(self, now: datetime) -> float:
        """Average power over the last 60 minutes (or since start-up if shorter)."""
        if len(self._samples) < 2:
            return self.last_kw
        target = now - timedelta(minutes=60)
        base_ts, base_e = self._samples[0]
        for ts, e in self._samples:
            if ts <= target:
                base_ts, base_e = ts, e
            else:
                break
        hours = max(1.0 / 60.0, (now - base_ts).total_seconds() / 3600.0)
        return round((self._cum_kwh - base_e) / hours, 3)

    # ------------------------------------------------------------------ persistence
    def to_dict(self) -> dict:
        return {"hour_start": self.hour_start.isoformat() if self.hour_start else None,
                "integral_kwh": self.integral_kwh, "last_ts": self.last_ts.isoformat() if self.last_ts else None,
                "last_kw": self.last_kw, "started_mid_hour": self.started_mid_hour}

    def restore(self, data: dict | None, now: datetime) -> None:
        """Continue the same hour after a restart: add the gap at the last known power."""
        if not data or not data.get("hour_start"):
            return
        try:
            hs = datetime.fromisoformat(data["hour_start"])
            last = datetime.fromisoformat(data["last_ts"]) if data.get("last_ts") else hs
        except (TypeError, ValueError):
            return
        if hs != self._floor(now):
            return
        self.hour_start = hs
        self.last_kw = float(data.get("last_kw", 0.0))
        self.integral_kwh = float(data.get("integral_kwh", 0.0)) + self.last_kw * max(0.0, (now - last).total_seconds()) / 3600.0
        self.last_ts = now
        # a short restart is bridged at the last power; a long outage makes the hour an estimate
        self.started_mid_hour = (now - last).total_seconds() > 300 or bool(data.get("started_mid_hour"))


def max_hour_kwh_for_fuse(main_fuse_a: float, voltage: float = 230.0, margin: float = 1.10) -> float:
    """Most energy one hour can physically take through the main fuse (3-phase IT/TN:
    sqrt(3) x U x I), with a margin for short overloads. 32 A at 230 V -> about 14 kWh."""
    return round(math.sqrt(3) * voltage * max(1.0, float(main_fuse_a)) / 1000.0 * margin, 3)


ZERO_HOUR_KWH = 0.02   # a whole hour with less than this: the meter did not report (no house uses ~0)
MAX_CATCHUP_GAP_H = 12  # a plausible hour after a gap up to this long is a catch-up (spread)


OPERATOR_DIFF_KWH = 0.2      # meter vs. grid operator: a difference above this (and 10 %) is reported
OPERATOR_DIFF_REL = 0.10
DECISION_TOL_KWH = 0.2       # 2.27.0: the user's answer holds while the hour's value stays about the same


def clean_hours(hours: list[tuple[datetime, float]], month_start: datetime, current_hour: datetime,
                max_hour_kwh: float | None = None,
                trusted: dict[datetime, float] | None = None,
                operator: dict[datetime, float] | None = None,
                suspect_above: float | None = None, outage: set[str] | None = None,
                own_uncertain: set[str] | None = None,
                decisions: dict[str, dict] | None = None) -> tuple[list[tuple[datetime, float, bool]], dict]:
    """Plausibility check of hourly statistics before they are used for the capacity charge.

    Returns ([(hour_start, kWh, count_peak)], report).

    * A **trusted** value (Power Controller's own integrated hour) replaces an implausible
      statistics value, and fills missing hours.
    * **Catch-up after a gap** (2.23.0): when the meter was offline, its statistics have no hours (or
      hours without change) and the first hour after the gap holds the whole gap's energy. That hour
      is spread evenly over the gap – also when it looks plausible (before 2.23.0 only above the main
      fuse limit, so a 2-hour outage at normal use became a false daily peak). Spread hours count as
      estimated values. Gap hours with a trusted value keep it. Only after real data and for gaps up
      to MAX_CATCHUP_GAP_H – a meter added mid-month starts with a real hour; longer gaps are spread
      only when the hour is implausible (above the fuse limit), as before.
    * If it is still implausible (no gap to spread over), the energy is kept for the month total
      and cost, but the hour is excluded from daily peaks / top-3 / capacity step.
    * **Grid operator** (2.23.0): the operator's own hourly values (e.g. the Elvia integration's
      statistics) are what the bill is made from. Every hour up to the last one the operator has
      published uses the operator's value as it is; the meter (cleaned as above) only fills the
      hours after that. Hours where the meter differed are listed in ``operator_diffs``.
    * **High value after an outage** (2.27.0): an hour above ``suspect_above`` (capacity step minus
      buffer) that follows a meter outage is unlikely. Its energy counts, but it stays out of the
      daily peaks until the user has confirmed it (``decisions``, see :func:`check_hour`). An outage is
      a missing / empty hour just before it, a spread catch-up, or an hour marked by the meter watch:
      ``outage`` for the meter's own values, ``own_uncertain`` for Power Controller's measured hours
      (both as :func:`meter_watch.hour_key`). The grid operator's values are never questioned.
    """
    trusted = dict(trusted or {})
    op = {ts: max(0.0, float(k)) for ts, k in (operator or {}).items() if month_start <= ts < current_hour}
    op_until = max(op) if op else None
    meter_raw = {ts: max(0.0, float(k)) for ts, k in hours if month_start <= ts < current_hour}
    stats = {ts: k for ts, k in meter_raw.items() if op_until is None or ts > op_until}
    for ts, k in trusted.items():
        if month_start <= ts < current_hour and ts not in stats and (op_until is None or ts > op_until):
            stats[ts] = max(0.0, float(k))
    report = {"replaced_by_measured": [], "spread_hours": 0, "spread_from": [], "excluded_from_peaks": [],
              "operator_hours": len(op), "operator_until": op_until.isoformat() if op_until else None,
              "operator_diffs": []}
    out: list[tuple[datetime, float, bool]] = [(ts, k, True) for ts, k in sorted(op.items())]
    for ts, k in sorted(op.items()):
        m = meter_raw.get(ts, trusted.get(ts))
        if m is None or abs(m - k) > max(OPERATOR_DIFF_KWH, OPERATOR_DIFF_REL * k):
            report["operator_diffs"].append({"hour": ts.isoformat(), "meter_kwh": None if m is None else round(m, 3),
                                             "operator_kwh": round(k, 3)})
    limit = max_hour_kwh if max_hour_kwh else float("inf")
    raw_utc = {hour_key(ts): k for ts, k in meter_raw.items()}
    after_outage = {hour_key(ts) for ts in meter_raw
                    if hour_key(ts) in (outage or ())
                    or (ts - month_start >= timedelta(hours=1)
                        and raw_utc.get(hour_key(ts - timedelta(hours=1)), 0.0) < ZERO_HOUR_KWH)}
    from_own: set[str] = {hour_key(ts) for ts in stats if ts not in meter_raw}
    prev = op_until if op_until is not None else month_start - timedelta(hours=1)   # last hour with energy
    zeros: list[datetime] = []                              # hours without change since then
    for ts in sorted(stats):
        kwh = stats[ts]
        if kwh < ZERO_HOUR_KWH and ts not in trusted:
            zeros.append(ts)                                # decided when the next hour comes
            continue
        if kwh > limit and ts in trusted and trusted[ts] <= limit:
            report["replaced_by_measured"].append(ts.isoformat())
            kwh = trusted[ts]
            from_own.add(hour_key(ts))
        span = int(round((ts - prev).total_seconds() / 3600.0)) - 1
        gap = [prev + timedelta(hours=g) for g in range(1, span + 1)
               if (prev + timedelta(hours=g)) not in stats or (prev + timedelta(hours=g)) in zeros]
        after_data = prev >= month_start
        if gap and ts not in trusted and (kwh > limit or (after_data and len(gap) <= MAX_CATCHUP_GAP_H)):
            share = kwh / (len(gap) + 1)
            for g in gap:
                out.append((g, share, share <= limit))
            report["spread_hours"] += len(gap)
            report["spread_from"].append(ts.isoformat())
            after_outage |= {hour_key(x) for x in (*gap, ts)}
            kwh = share
        else:
            out.extend((z, 0.0, True) for z in zeros)
        zeros = []
        if kwh > limit:
            report["excluded_from_peaks"].append(ts.isoformat())
            out.append((ts, kwh, False))
        else:
            out.append((ts, kwh, True))
        prev = ts
    out.extend((z, 0.0, True) for z in zeros)               # the meter is silent right now
    out.sort(key=lambda r: r[0])
    report["hour_checks"] = []
    if suspect_above is not None:
        for i, (ts, kwh, count_peak) in enumerate(out):
            if not count_peak or (op_until is not None and ts <= op_until):
                continue
            hk = hour_key(ts)
            after = hk in (own_uncertain or ()) if hk in from_own else hk in after_outage
            chk = check_hour(ts, kwh, after, suspect_above, decisions)
            if chk is None:
                continue
            own = trusted.get(ts)
            if own is not None and hk not in from_own and hk not in (own_uncertain or ()):
                chk["own_kwh"] = round(own, 3)               # what Power Controller measured itself
            report["hour_checks"].append(chk)
            out[i] = (ts, kwh, chk["decision"] == "confirmed")
    report["corrected_hours"] = (len(report["replaced_by_measured"]) + len(report["spread_from"])
                                 + len(report["excluded_from_peaks"]))
    return out, report


def check_hour(ts: datetime, kwh: float, after_outage: bool, suspect_above: float,
               decisions: dict[str, dict] | None = None) -> dict | None:
    """2.27.0: does this hour need the user's confirmation, or has it been answered?

    Returns None for an ordinary hour, else {hour, kwh, decision} with ``decision`` None (waiting),
    ``confirmed`` (counts in the daily peaks) or ``rejected`` (does not). An answer is for the value the
    user saw: when the hour later gets another value, it is asked again. A rejected hour stays out
    also when a higher step is in use later."""
    key = ts.isoformat()
    ans = (decisions or {}).get(key)
    if ans:
        seen = float(ans.get("kwh") or 0.0)
        if (ans.get("decision") == "confirmed" and kwh <= seen + DECISION_TOL_KWH) or (
                ans.get("decision") == "rejected" and abs(kwh - seen) <= DECISION_TOL_KWH):
            return {"hour": key, "kwh": round(kwh, 3), "decision": ans["decision"]}
    if after_outage and kwh > suspect_above + 1e-6:
        return {"hour": key, "kwh": round(kwh, 3), "decision": None}
    return None


def rebuild_month(engine, hours: list[tuple[datetime, float]], price_for_hour: Callable[[datetime, float], float],
                  now: datetime, max_hour_kwh: float | None = None,
                  trusted: dict[datetime, float] | None = None,
                  operator: dict[datetime, float] | None = None, **checks) -> dict:
    """Re-create the month on ``engine`` from finished hours [(hour_start, kWh)] of this month.

    ``price_for_hour(ts, month_kwh_before)`` returns the all-in price incl. VAT for that hour.
    The selected capacity step and a step the user accepted this month are kept; a higher step
    the plausible peaks point to (see :func:`clean_hours`) is only *pending*. Returns a summary.
    ``checks``: suspect_above / outage / own_uncertain / decisions for :func:`clean_hours`.
    """
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    current_hour = now.replace(minute=0, second=0, microsecond=0)
    rows, report = clean_hours(hours, month_start, current_hour, max_hour_kwh, trusted, operator, **checks)
    approved = float(getattr(engine, "approved_tariff_kw", 0.0))
    engine.reset_monthly_counters()
    for ts, kwh, count_peak in rows:
        price = price_for_hour(ts, engine.monthly_energy_kwh)
        engine.record_hourly_consumption(ts, kwh, price, count_peak=count_peak)
    if hasattr(engine, "apply_peak_overrides"):            # 2.23.0: the user's corrections win
        engine.apply_peak_overrides(month_start.strftime("%Y-%m"))
    if hasattr(engine, "_apply_active_step"):
        engine.approved_tariff_kw = approved
        engine._apply_active_step()
        engine._pending_seen_kw = engine.pending_tariff_kw
    expected = int((current_hour - month_start).total_seconds() // 3600)
    return {"hours": len(rows), "expected_hours": expected, "missing_hours": max(0, expected - len(rows)),
            "kwh": round(engine.monthly_energy_kwh, 3), "max_hour_kwh": max_hour_kwh, **report}
