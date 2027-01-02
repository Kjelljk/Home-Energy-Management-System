"""Household appliances that can be started from the card (2.31.0): which entities of a device do what, and when a
program should run. No Home Assistant imports here – appliance_actions.py reads the states and sends the commands.

Two integrations are known: Home Assistant's own *Home Connect* and *LocalThings* (Samsung). Entities are found by the
integration's translation key, which does not change when the user renames an entity."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from .appliance_model import norm

PLATFORM_HC = "home_connect"
PLATFORM_LT = "localthings"
CONTROL_PLATFORMS = (PLATFORM_HC, PLATFORM_LT)

DISHWASHER, WASHER, DRYER, WASHER_DRYER = "dishwasher", "washer", "dryer", "washer_dryer"

WHEN_NOW, WHEN_CHEAPEST, WHEN_START, WHEN_FINISH = "now", "cheapest", "start_at", "finish_at"
WHENS = (WHEN_NOW, WHEN_CHEAPEST, WHEN_START, WHEN_FINISH)

# how the machine takes a later start
DELAY_START_S = "start_s"          # Home Connect dishwasher: seconds until it starts
DELAY_FINISH_S = "finish_s"        # Home Connect washer / dryer: seconds until it is done
DELAY_FINISH_CLOCK = "finish_clock"   # LocalThings: the clock time it is done
MAX_DELAY_H = 24.0
MIN_DELAY_S = 60                   # a start sooner than this is "now"
QUARTER = timedelta(minutes=15)

# (entity domain, translation key) -> role
_HC_ROLES = {
    ("sensor", "operation_state"): "operation_state", ("select", "selected_program"): "selected_program",
    ("select", "active_program"): "active_program", ("sensor", "program_finish_time"): "finish_at",
    ("sensor", "program_progress"): "progress", ("sensor", "door"): "door",
    ("number", "start_in_relative"): "start_in", ("number", "finish_in_relative"): "finish_in",
    ("binary_sensor", "remote_start"): "remote_start", ("switch", "power"): "power",
    ("button", "stop_program"): "stop", ("button", "pause_program"): "pause", ("button", "resume_program"): "resume",
    ("select", "washer_temperature"): "temperature", ("select", "spin_speed"): "spin",
    ("select", "drying_target"): "dry_level",
}
_LT_ROLES = {
    ("sensor", "machine_state"): "operation_state", ("sensor", "progress"): "phase",
    ("sensor", "progress_percentage"): "progress", ("sensor", "finish_time"): "finish_at",
    ("sensor", "completion_minutes"): "remaining", ("sensor", "energy_kwh"): "energy_total",
    ("select", "wash_temperature"): "temperature", ("select", "spin_speed"): "spin", ("select", "rinse_cycles"): "rinses",
    ("select", "dryer_dry_level"): "dry_level", ("select", "washer_dry_level"): "dry_level",
    ("time", "delay_finish_at"): "finish_by", ("number", "delay_end_hours"): "delay", ("number", "delay_start_hours"): "delay",
    ("button", "start"): "start", ("button", "pause"): "pause", ("button", "stop"): "stop",
    ("binary_sensor", "remote_control"): "remote_start", ("binary_sensor", "power_switch"): "power_state",
}
# the same when an entity has no translation key: the end of its entity id
_LT_SUFFIX = {"delay_finish_at": "finish_by", "finish_time": "estimated_finish", "completion_minutes": "completion_time",
              "progress_percentage": "progress_percent", "energy_kwh": "energy", "remote_control": "smart_control",
              "power_switch": "power", "delay_end_hours": "delay_start"}
_HC_SUFFIX = {"program_finish_time": "remaining_program_time"}

# on / off choices that belong to a program: key -> (name, Home Connect's field when the program is started)
_HC_TOGGLES = {
    "vario_speed_plus": ("Vario speed +", "dishcare_dishwasher_option_vario_speed_plus"),
    "brilliance_dry": ("Brilliance dry", "dishcare_dishwasher_option_brilliance_dry"),
    "intensiv_zone": ("Intensive zone", "dishcare_dishwasher_option_intensiv_zone"),
    "half_load": ("Half load", "dishcare_dishwasher_option_half_load"),
    "extra_dry": ("Extra dry", "dishcare_dishwasher_option_extra_dry"),
    "hygiene_plus": ("Hygiene +", "dishcare_dishwasher_option_hygiene_plus"),
    "eco_dry": ("Eco dry", "dishcare_dishwasher_option_eco_dry"),
    "zeolite_dry": ("Zeolite dry", "dishcare_dishwasher_option_zeolite_dry"),
    "silence_on_demand": ("Silence on demand", None),          # only while it runs
    "prewash": ("Prewash", "laundry_care_washer_option_prewash"),
    "intensive_plus": ("Intensive +", "laundry_care_washer_option_intensive_plus"),
    "less_ironing": ("Less ironing", "laundry_care_washer_option_less_ironing"),
    "mini_load": ("Mini load", "laundry_care_washer_option_mini_load"),
    "rinse_hold": ("Rinse hold", "laundry_care_washer_option_rinse_hold"),
    "soaking": ("Soaking", "laundry_care_washer_option_soak"),
    "water_plus": ("Water +", "laundry_care_washer_option_water_plus"),
    "silent_mode": ("Silent mode", "laundry_care_common_option_silent_mode"),
}
_LT_TOGGLES = {"pre_wash": ("Pre-wash", None), "intensive": ("Intensive", None), "bubble_soak": ("Bubble soak", None)}
HC_DIAL_FIELDS = {"temperature": "laundry_care_washer_option_temperature", "spin": "laundry_care_washer_option_spin_speed",
                  "dry_level": "laundry_care_dryer_option_drying_target"}

# what the machine needs: (domain, key) -> name. "present" / "confirmed" / "on" = now
_HC_NOTICES = {
    ("sensor", "salt_nearly_empty"): "Salt", ("sensor", "salt_lack"): "Salt",
    ("sensor", "rinse_aid_nearly_empty"): "Rinse aid", ("sensor", "rinse_aid_lack"): "Rinse aid",
    ("sensor", "machine_care_reminder"): "Machine care",
    ("sensor", "machine_care_and_filter_cleaning_reminder"): "Filter",
    ("sensor", "smart_filter_cleaning_reminder"): "Filter",
}
_LT_NOTICES = {("binary_sensor", "detergent_low"): "Detergent", ("binary_sensor", "softener_low"): "Softener"}


@dataclass(frozen=True)
class Ent:
    """One entity of the device, as the entity registry knows it."""

    entity_id: str
    platform: str
    key: str = ""                          # translation key
    options: tuple[str, ...] = ()          # a select's options (also known while it is unavailable)

    @property
    def domain(self) -> str:
        return self.entity_id.split(".", 1)[0]


@dataclass
class Control:
    """What can be done with one machine."""

    platform: str
    kind: str
    roles: dict[str, str] = field(default_factory=dict)
    toggles: list[tuple[str, str, str | None]] = field(default_factory=list)      # (entity, name, Home Connect field)
    notices: list[tuple[str, str]] = field(default_factory=list)                  # (entity, name)
    programs: tuple[str, ...] = ()
    program_key: str = ""                  # the program select's translation key (for the program names)
    keys: dict[str, str] = field(default_factory=dict)     # entity -> translation key

    @property
    def delay(self) -> str | None:
        if self.platform == PLATFORM_HC:
            return DELAY_START_S if self.kind == DISHWASHER else DELAY_FINISH_S
        return DELAY_FINISH_CLOCK if "finish_by" in self.roles else None


def _kind(platform: str, key: str, programs: tuple[str, ...]) -> str | None:
    """Only machines that wash or dry: an oven or a hob must not be started from a card."""
    if platform == PLATFORM_HC:
        for start, kind in (("dishcare_dishwasher", DISHWASHER), ("laundry_care_washer_dryer", WASHER_DRYER),
                            ("laundry_care_washer", WASHER), ("laundry_care_dryer", DRYER)):
            if any(p.startswith(start) for p in programs):
                return kind
        return None
    return next((k for s, k in (("washer_cycle", WASHER), ("dryer_cycle", DRYER), ("cycle", WASHER)) if key.startswith(s)), None)


def detect(entities: list[Ent]) -> Control | None:
    """The roles of a device's entities, or None when the machine is not one Power Controller can start."""
    for platform in CONTROL_PLATFORMS:
        own = [e for e in entities if e.platform == platform]
        if not own:
            continue
        hc = platform == PLATFORM_HC
        table, suffix = (_HC_ROLES, _HC_SUFFIX) if hc else (_LT_ROLES, _LT_SUFFIX)
        toggles, notices = (_HC_TOGGLES, _HC_NOTICES) if hc else (_LT_TOGGLES, _LT_NOTICES)
        roles: dict[str, str] = {}
        for e in own:
            role = table.get((e.domain, e.key))
            if role:
                roles.setdefault(role, e.entity_id)
        for (domain, key), role in table.items():
            if role in roles:
                continue
            ends = {f"_{key}", f"_{suffix.get(key, key)}"}
            hit = next((e for e in own if e.domain == domain and not e.key and any(e.entity_id.endswith(x) for x in ends)), None)
            if hit:
                roles[role] = hit.entity_id
        prog = next((e for e in own if e.domain == "select" and (
            e.entity_id == roles.get("selected_program") if hc
            else e.key.startswith(("washer_cycle", "dryer_cycle")) or e.key == "cycle")), None)
        if prog is None:
            continue
        roles["selected_program"] = prog.entity_id
        kind = _kind(platform, prog.key, prog.options)
        if kind is None:
            continue
        return Control(
            platform=platform, kind=kind, roles=roles, programs=prog.options, program_key=prog.key, keys={e.entity_id: e.key for e in own},
            toggles=[(e.entity_id, *toggles[e.key]) for e in own if e.domain == "switch" and e.key in toggles],
            notices=[(e.entity_id, notices[(e.domain, e.key)]) for e in own if (e.domain, e.key) in notices])
    return None


def find_program(wanted: str | None, programs: tuple[str, ...], label: Callable[[str], str | None]) -> str | None:
    """A program by its key, by the key of another integration (``Dishcare…Super60``) or by its name on the card."""
    if not wanted:
        return None
    if wanted in programs:
        return wanted
    w = norm(wanted).replace("°c", "").replace("ºc", "")
    for p in programs:
        if w in (norm(p), norm(label(p)).replace("°c", "").replace("ºc", "")):
            return p
    return next((p for p in programs if len(w) > 3 and norm(p).endswith("program" + w)), None)


# ---------------------------------------------------------------------- when
def later(t: datetime, hours: float) -> datetime:
    """``t`` plus real hours, also across a change to or from summer time."""
    return (t.astimezone(timezone.utc) + timedelta(hours=hours)).astimezone(t.tzinfo)


def seconds_until(t: datetime, now: datetime) -> float:
    return (t.astimezone(timezone.utc) - now.astimezone(timezone.utc)).total_seconds()


def clock_time(hhmm: str | None) -> tuple[int, int]:
    try:
        h, m = (int(x) for x in str(hhmm or "").split(":")[:2])
    except ValueError:
        raise ValueError("Choose a time") from None
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError("Choose a time")
    return h, m


def next_clock(now: datetime, hhmm: str | None, not_before: datetime | None = None) -> datetime:
    """The next time the clock shows ``hhmm`` (after ``not_before``)."""
    h, m = clock_time(hhmm)
    t = now.replace(hour=h, minute=m, second=0, microsecond=0)
    for _ in range(3):
        if seconds_until(t, now) > 0 and (not_before is None or seconds_until(t, not_before) >= 0):
            break
        t += timedelta(days=1)
    return t


def run_cost(start: datetime, duration_h: float, kwh: float, profile: list[float] | None,
             price_at: Callable[[datetime], float | None]) -> float | None:
    """Cost of a run with its learned profile. None when a price is missing."""
    prof = profile or [1.0 / 32] * 32
    total = 0.0
    for i, share in enumerate(prof):
        p = price_at(later(start, duration_h * (i + 0.5) / len(prof)))
        if p is None:
            return None
        total += kwh * share * p
    return total


def cheapest_start(now: datetime, duration_h: float, kwh: float, profile: list[float] | None,
                   price_at: Callable[[datetime], float | None], latest_finish: datetime,
                   allowed: Callable[[datetime], bool]) -> datetime | None:
    """The cheapest start from now that is done in time and only runs in allowed hours; the earliest of equal ones."""
    starts, t = [now], now.replace(minute=now.minute // 15 * 15, second=0, microsecond=0)
    while True:
        t = later(t, 0.25)
        if seconds_until(latest_finish, t) < duration_h * 3600 or seconds_until(t, now) > MAX_DELAY_H * 3600:
            break
        starts.append(t)
    best, best_cost = None, None
    for s in starts:
        end = later(s, duration_h)
        if seconds_until(latest_finish, end) < 0:
            continue
        steps = max(1, int(duration_h * 4 + 0.999))
        if not all(allowed(later(s, duration_h * i / steps)) for i in range(steps)) or not allowed(later(end, -0.01)):
            continue
        c = run_cost(s, duration_h, kwh, profile, price_at)
        if c is not None and (best_cost is None or c < best_cost - 0.005):
            best, best_cost = s, c
    return best


def choose_start(when: str, now: datetime, duration_h: float, hhmm: str | None) -> datetime:
    """Start for *now*, *start at* and *done at* (the next time the clock shows it that is still possible)."""
    if when == WHEN_START:
        return next_clock(now, hhmm)
    if when == WHEN_FINISH:
        return later(next_clock(now, hhmm, not_before=later(now, duration_h)), -duration_h)
    return now
