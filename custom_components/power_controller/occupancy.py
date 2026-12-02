"""Occupancy model: when is somebody home and awake, and when is it a home-office day?

The planner uses this instead of a fixed comfort schedule (unless a device has its own
``schedule`` helper, which still wins). Out-of-town (Away/Arriving mode + arrival time)
is handled by the planner on top of this.

States per point in time:
* ``sleep``        – at home, asleep (between sleep and wake time)
* ``home_awake``   – at home and awake (mornings, evenings, free days)
* ``away_work``    – out at work/school on a normal workday (between leave and return)
* ``home_office``  – home-office day, during the normal work hours (leave → return)

Day type comes from the workday mask (Norwegian holidays + workday sensor). A home-office
day is either a specific date (one-off, e.g. "tomorrow") or a recurring weekday. Home office
only changes something on workdays – on free days you are home anyway.

Each heating device chooses in which states it needs comfort temperature, e.g.
living room = home_awake + home_office, office = home_office, bedroom = sleep.
"""
from __future__ import annotations

import math

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta
from collections.abc import Callable

from .const import PLANNING_HORIZON_HOURS

STATE_SLEEP = "sleep"
STATE_HOME = "home_awake"
STATE_AWAY_WORK = "away_work"
STATE_HOME_OFFICE = "home_office"
ALL_STATES = (STATE_SLEEP, STATE_HOME, STATE_AWAY_WORK, STATE_HOME_OFFICE)
COMFORT_STATES = (STATE_HOME, STATE_HOME_OFFICE, STATE_SLEEP)   # selectable per device
DEFAULT_COMFORT_DURING = [STATE_HOME, STATE_HOME_OFFICE]
OCCUPIED_STATES = (STATE_HOME, STATE_HOME_OFFICE)                # people active in the house

# Values of the "Occupancy" select (the *current* situation, set by the user or an automation)
# 2.15.0: three live states. Home office is plan input only (the house schedule / home-office days):
# right now, being at home in the office is the same as Home and awake.
OCC_SELECT_OPTIONS = (STATE_HOME, STATE_SLEEP, STATE_AWAY_WORK)
OVERRIDE_HOURS = 2   # plans are solved at xx:59 -> index 0 = ending hour, index 1 = the next hour


def effective_state(selected: str | None, scheduled: str) -> str:
    """Combine the occupancy selector (now) with the time schedule.

    * no selection          -> the schedule
    * away_work selected but the schedule already expects us home -> keep the schedule's
      comfort (we may arrive any minute, so the house is kept warm)
    * otherwise             -> the selector wins for the current hour(s)
    """
    if not selected:
        return scheduled
    if selected == STATE_AWAY_WORK and scheduled in (STATE_HOME, STATE_HOME_OFFICE):
        return scheduled
    return selected


def apply_selector(hour_states: list[set[str]], selected: str | None, hours: int = OVERRIDE_HOURS) -> list[set[str]]:
    """Return a copy where the first ``hours`` entries follow the selector (see effective_state).

    2.14.0: the selector describes *now*. It stops at the next scheduled change: when the schedule
    says the house wakes up in the next hour, that hour is planned awake even if the selector
    still says Sleeping (otherwise the pre-heating for the morning is lost in the last plan
    before wake-up)."""
    out = [set(s) for s in hour_states]
    if not selected:
        return out
    for i in range(min(hours, len(out))):
        if i > 0 and hour_states[i] != hour_states[0]:
            break                                   # a scheduled change: the schedule decides
        out[i] = {effective_state(selected, OccupancyProfile.dominant_state(out[i]))}
    return out


# ---------------------------------------------------------------- room types (2.14.0)
ROOM_LIVING = "living_room"     # comfort reached when the comfort period starts
ROOM_BEDROOM = "bedroom"        # lowered temperature while its sleeper sleeps; own sleep selector
ROOM_TYPES = (ROOM_LIVING, ROOM_BEDROOM)

ROOM_FOLLOW = "follow_house"
ROOM_SLEEPING = "sleeping"
ROOM_AWAKE = "awake"
ROOM_STATES = (ROOM_FOLLOW, ROOM_SLEEPING, ROOM_AWAKE)
ROOM_STATE_MAX_H = 12           # a bedroom's own state falls back to "follow the house" after this


def room_effective_state(house_state: str, room_state: str | None) -> str:
    """The occupancy state that counts for a bedroom right now."""
    if room_state == ROOM_SLEEPING:
        return STATE_SLEEP
    if room_state == ROOM_AWAKE and house_state == STATE_SLEEP:
        return STATE_HOME
    return house_state


def apply_room_state(hour_states: list[set[str]], room_state: str | None,
                     hours: int = OVERRIDE_HOURS) -> list[set[str]]:
    """Bedroom: its own Sleeping / Awake decides the current hour(s), like the house selector –
    but it does NOT stop at a scheduled change (someone sleeping longer than the house)."""
    out = [set(s) for s in hour_states]
    if room_state not in (ROOM_SLEEPING, ROOM_AWAKE):
        return out
    for i in range(min(hours, len(out))):
        out[i] = {room_effective_state(OccupancyProfile.dominant_state(out[i]), room_state)}
    return out


def room_comfort_mask(hour_states: list[set[str]], comfort_during: list[str] | None, room_type: str | None) -> list[bool]:
    """Comfort per hour for a room. A bedroom is never at comfort while sleeping (lowered
    temperature), whatever the comfort states say."""
    wanted = set(comfort_during or DEFAULT_COMFORT_DURING)
    if room_type == ROOM_BEDROOM:
        wanted.discard(STATE_SLEEP)
        return [STATE_SLEEP not in states and bool(states & wanted) for states in hour_states]
    return [bool(states & wanted) for states in hour_states]


def comfort_lead_minutes(model_status: str | None) -> int:
    """Living rooms: start the comfort requirement this much earlier while the zone's thermal
    model is not yet reliable, so a model that underestimates the heat-up time still gives a
    warm room at the start of the comfort period."""
    return {"learning": 60, "settling": 30, "unreliable": 60}.get(model_status or "", 0)


# ---------------------------------------------------------------- learned warm-up margin (2.15.0)
WARMUP_STEP_MIN = 15         # earlier start per 0.5 °C the room was short when comfort began
WARMUP_MAX_MIN = 120
WARMUP_EASE_MIN = 5          # a little later again after a start where the room was warm in time


def update_warmup_margin(margin_min: int, shortfall_c: float) -> int:
    """Per zone: how much earlier the warm-up must start than the thermal model thinks. Learned at
    each comfort start from how far below the comfort temperature the room was (owner: cold
    mornings – the model started 30 min before wake-up, far too late after a deep night setback)."""
    m = int(margin_min or 0)
    if shortfall_c > 0.3:
        return min(WARMUP_MAX_MIN, m + WARMUP_STEP_MIN * min(2, math.ceil(shortfall_c / 0.5)))
    if shortfall_c <= 0.1:
        return max(0, m - WARMUP_EASE_MIN)
    return m


WEEKDAY_KEYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
SAMPLES_PER_HOUR = (0, 15, 30, 45)   # an hour needs comfort if ANY quarter needs it


def parse_hhmm(value: str | time) -> int:
    """'06:30' / '6:30:00' / time(6, 30) -> minutes after midnight."""
    if isinstance(value, time):
        return value.hour * 60 + value.minute
    parts = [int(p) for p in str(value).strip().split(":")[:2]]
    hours, minutes = parts[0], (parts[1] if len(parts) > 1 else 0)
    if not (0 <= hours <= 23 and 0 <= minutes <= 59):
        raise ValueError(f"invalid time {value!r}")
    return hours * 60 + minutes


def fmt_hhmm(minutes: int) -> str:
    minutes %= 24 * 60
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


@dataclass
class DayTimes:
    """Clock times for one day type. ``leave``/``back`` are ignored on free days."""

    wake: str = "06:30"
    leave: str = "07:45"
    back: str = "16:30"
    sleep: str = "23:00"   # may be after midnight, e.g. "00:30"

    def awake_interval(self) -> tuple[int, int]:
        """(start, end) in minutes from this day's midnight; end may exceed 24 h."""
        wake, sleep = parse_hhmm(self.wake), parse_hhmm(self.sleep)
        if sleep <= wake:
            sleep += 24 * 60
        return wake, sleep

    def work_interval(self) -> tuple[int, int]:
        leave, back = parse_hhmm(self.leave), parse_hhmm(self.back)
        if back <= leave:
            back = leave  # invalid/empty -> no work period
        return leave, back


# House schedule (2.15.0): per weekday 48 half-hour cells, one code each.
HOUSE_CODES = {"S": STATE_SLEEP, "H": STATE_HOME, "A": STATE_AWAY_WORK}
HOUSE_CELLS = 48
HOLIDAY_PATTERN = "sun"     # public holidays (and other days off on a weekday) follow Sunday's pattern


def valid_house_day(cells) -> str | None:
    s = "".join(str(cells or "")).upper()
    return s if len(s) == HOUSE_CELLS and set(s) <= set(HOUSE_CODES) else None


@dataclass
class OccupancyProfile:
    workday: DayTimes = field(default_factory=DayTimes)
    free_day: DayTimes = field(default_factory=lambda: DayTimes(wake="08:00", leave="00:00", back="00:00", sleep="23:30"))
    home_office_weekdays: list[str] = field(default_factory=list)   # recurring, e.g. ["wed"]
    home_office_dates: dict[str, bool] = field(default_factory=dict)  # one-off: True = home office, False = cancel recurring
    # 2.15.0: the house schedule replaces the clock times above (kept only to convert old settings)
    house_week: dict[str, str] = field(default_factory=dict)

    # ------------------------------------------------------------------ house schedule (2.15.0)
    def pattern_key(self, day: date, workday: Callable[[date], bool]) -> str:
        """Which weekday pattern a date uses: its own, or Sunday's for a public holiday / day off
        on a weekday (the workday calendar says it is not a workday)."""
        wd = day.weekday()
        return HOLIDAY_PATTERN if wd < 5 and not workday(day) else WEEKDAY_KEYS[wd]

    def ensure_house_week(self) -> bool:
        """Convert the old clock times into a house schedule once. True if it was created."""
        if all(valid_house_day(self.house_week.get(k)) for k in WEEKDAY_KEYS):
            return False
        ref = date(2026, 1, 5)                    # a Monday; Mon–Fri workdays, Sat/Sun days off
        is_wd = lambda d: d.weekday() < 5        # noqa: E731
        saved, self.house_week = self.house_week, {}
        week = {}
        for i, k in enumerate(WEEKDAY_KEYS):
            day = ref + timedelta(days=i)
            cells = []
            for c in range(HOUSE_CELLS):
                ts = datetime(day.year, day.month, day.day) + timedelta(minutes=30 * c + 15)
                st = self._legacy_state_at(ts, is_wd, home_office=False)
                cells.append({STATE_SLEEP: "S", STATE_AWAY_WORK: "A"}.get(st, "H"))
            week[k] = "".join(cells)
        week.update({k: v for k, v in saved.items() if valid_house_day(v)})
        self.house_week = week
        return True

    def set_house_week(self, week: dict) -> list[str]:
        errors = []
        new = dict(self.house_week)
        for k, v in (week or {}).items():
            if k not in WEEKDAY_KEYS or valid_house_day(v) is None:
                errors.append("invalid_house_day")
                continue
            new[k] = valid_house_day(v)
        if not errors:
            self.house_week = new
        return sorted(set(errors))

    # ------------------------------------------------------------------ home office
    def is_home_office(self, day: date, is_workday: bool) -> bool:
        """Home office on ``day``. With the house schedule (2.15.0) every weekday can be a home-office
        day; ``is_workday`` False on Mon–Fri means a public holiday / day off – then only a one-off
        date counts."""
        override = self.home_office_dates.get(day.isoformat())
        if self.house_week:
            if override is not None:
                return bool(override)
            holiday = day.weekday() < 5 and not is_workday
            return not holiday and WEEKDAY_KEYS[day.weekday()] in self.home_office_weekdays
        if not is_workday:
            return False
        if override is not None:
            return bool(override)
        return WEEKDAY_KEYS[day.weekday()] in self.home_office_weekdays

    def set_home_office(self, day: date, enabled: bool) -> None:
        """One-off override. Setting a date back to its recurring default removes the override."""
        recurring = WEEKDAY_KEYS[day.weekday()] in self.home_office_weekdays
        if self.house_week:
            # 2.15.0: always kept as a date choice – the default may differ on a public holiday
            self.home_office_dates[day.isoformat()] = bool(enabled)
            return
        if enabled == recurring:
            self.home_office_dates.pop(day.isoformat(), None)
        else:
            self.home_office_dates[day.isoformat()] = bool(enabled)

    def prune(self, today: date) -> None:
        """Forget one-off overrides older than yesterday."""
        limit = (today - timedelta(days=1)).isoformat()
        for key in [k for k in self.home_office_dates if k < limit]:
            self.home_office_dates.pop(key, None)

    def upcoming_home_office(self, today: date, workday: Callable[[date], bool], days: int = 14) -> list[str]:
        return [
            (today + timedelta(days=i)).isoformat()
            for i in range(days)
            if self.is_home_office(today + timedelta(days=i), workday(today + timedelta(days=i)))
        ]

    # ------------------------------------------------------------------ states
    def _times(self, is_workday: bool) -> DayTimes:
        return self.workday if is_workday else self.free_day

    def state_at(self, ts: datetime, workday: Callable[[date], bool]) -> str:
        """Occupancy state at ``ts`` (local time). ``workday(date)`` gives the day type.

        2.15.0: from the house schedule – the date's weekday pattern (Sunday's on a public holiday),
        half-hour cells; *Away* on a home-office day means home office."""
        if self.house_week:
            day = ts.date()
            cells = self.house_week.get(self.pattern_key(day, workday)) or "H" * HOUSE_CELLS
            st = HOUSE_CODES.get(cells[min(HOUSE_CELLS - 1, (ts.hour * 60 + ts.minute) // 30)], STATE_HOME)
            if st == STATE_AWAY_WORK and self.is_home_office(day, workday(day)):
                return STATE_HOME_OFFICE
            return st
        return self._legacy_state_at(ts, workday)

    def _legacy_state_at(self, ts: datetime, workday: Callable[[date], bool], home_office: bool = True) -> str:
        """The clock-time model before 2.15.0 (used to convert old settings)."""
        minute = ts.hour * 60 + ts.minute
        today = ts.date()
        yesterday = today - timedelta(days=1)

        t_today = self._times(workday(today))
        w0, s0 = t_today.awake_interval()
        t_yday = self._times(workday(yesterday))
        _, s_y = t_yday.awake_interval()
        awake = (w0 <= minute < s0) or (minute + 24 * 60 < s_y)
        if not awake:
            return STATE_SLEEP

        is_wd = workday(today)
        if is_wd and w0 <= minute < s0:
            leave, back = t_today.work_interval()
            if leave <= minute < back:
                return STATE_HOME_OFFICE if home_office and self.is_home_office(today, True) else STATE_AWAY_WORK
        return STATE_HOME

    def hour_states(self, start: datetime, workday: Callable[[date], bool],
                    horizon: int = PLANNING_HORIZON_HOURS) -> list[set[str]]:
        """Set of states occurring in each hour (sampled every 15 min)."""
        out: list[set[str]] = []
        for t in range(horizon):
            base = (start + timedelta(hours=t)).replace(minute=0, second=0, microsecond=0)
            out.append({self.state_at(base + timedelta(minutes=m), workday) for m in SAMPLES_PER_HOUR})
        return out

    @staticmethod
    def comfort_mask(hour_states: list[set[str]], comfort_during: list[str] | None) -> list[bool]:
        wanted = set(comfort_during or DEFAULT_COMFORT_DURING)
        return [bool(states & wanted) for states in hour_states]

    @staticmethod
    def occupied_mask(hour_states: list[set[str]]) -> list[bool]:
        return [bool(states & set(OCCUPIED_STATES)) for states in hour_states]

    @staticmethod
    def dominant_state(states: set[str]) -> str:
        for st in (STATE_HOME_OFFICE, STATE_HOME, STATE_AWAY_WORK, STATE_SLEEP):
            if st in states:
                return st
        return STATE_SLEEP

    # ------------------------------------------------------------------ persistence
    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict | None) -> OccupancyProfile:
        if not data:
            return cls()
        return cls(
            workday=DayTimes(**data.get("workday", {})),
            free_day=DayTimes(**data.get("free_day", {})) if data.get("free_day") else cls().free_day,
            home_office_weekdays=[d for d in data.get("home_office_weekdays", []) if d in WEEKDAY_KEYS],
            home_office_dates={str(k): bool(v) for k, v in data.get("home_office_dates", {}).items()},
            house_week={k: v for k, v in (data.get("house_week") or {}).items() if k in WEEKDAY_KEYS and valid_house_day(v)},
        )
