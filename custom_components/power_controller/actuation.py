"""Command patience and EV session rules (pure Python, unit-tested).

Power Controller should not chatter: a new setpoint or charging current is only sent when the
change is meaningful and some minutes have passed since the previous command. Two exceptions:

* **Urgent relief** – when the hour allowance is about to be exceeded or a phase is beyond
  overload acceptance, a *reduction* is sent immediately (no minimum interval, no minimum step).
* **Never urgent increases** – more power is always sent patiently.

EV minimum state of charge: the deadline is fixed when the car is plugged in (or when the
minimum is switched on while it is already plugged in) and does not move while it stays
connected, so the planner cannot keep postponing it.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

EV_MIN_SOC_WINDOW_H = 24.0


@dataclass
class ControlSettings:
    """Common command-patience settings (persisted, editable as number entities)."""

    min_interval_s: float = 300.0       # minimum time between two commands to the same device
    regulated_min_interval_s: float = 1800.0   # heaters regulated by an external room sensor (heat pumps)
    ev_min_delta_a: float = 2.0         # minimum change of EV charging current
    temp_min_delta_c: float = 0.5       # minimum change of a climate setpoint
    ev_delay_penalty_nok: float = 0.02  # NOK per kWh per hour of delay (EV without deadline)
    climate_reset_hour: float = 3.0     # 2.18.0: every night heaters get their normal mode / fan again
    climate_shortfall_c: float = 0.5    # 2.18.0: this far below target in another mode / fan -> set back
    window_eco_hold_min: float = 5.0    # 2.23.0: outdoor window/door open this long -> heaters held at eco (0 = off)
    tariff_buffer_kwh: float = 0.15     # 2.23.2: margin below the capacity step, kWh per hour
    ev_pause_penalty_nok: float = 3.0   # 2.23.3: a pause between EV charging blocks must save this much
    ev_min_block_h: float = 1.0         # 2.23.3: EV charging blocks shorter than this are merged
    ev_opt_min_a: float = 16.0          # 2.24.0: optimal EV charging current, from ...
    ev_opt_max_a: float = 25.0          # ... to (amps)
    ev_loss_warm_pct: float = 8.0       # 2.24.0: charging loss at the optimal current, +15 °C outdoors
    ev_preheat_mild_kw: float = 2.5     # 2.28.0: cabin preheating at +15 °C outdoors ...
    ev_preheat_cold_kw: float = 4.0     # ... and at −10 °C
    ev_loss_cold_pct: float = 20.0      # ... and at −10 °C (a cold battery is heated while charging)
    comfort_tolerance_c: float = 0.5    # 2.24.0: at most this far below comfort when a comfort period starts
    arrival_warm_c: float = 15.0        # 2.29.0: extra heating time before an arrival: at this outdoor temperature ...
    arrival_warm_h: float = 0.0         # ... the target is reached this many hours before it
    arrival_cold_c: float = -10.0       # the second point of the straight line
    arrival_cold_h: float = 6.0
    log_days: float = 14.0              # 2.24.0: decision log kept this many days (0 = off)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict | None) -> ControlSettings:
        base = cls()
        for key, val in (data or {}).items():
            if hasattr(base, key) and val is not None:
                setattr(base, key, float(val))
        return base


def should_send_command(
    prev: float | None,
    target: float,
    last_ts: datetime | None,
    now: datetime,
    min_delta: float,
    min_interval_s: float,
    urgent: bool = False,
    lower_is_relief: bool = True,
) -> bool:
    """Decide whether a new command (setpoint or current) should be sent now."""
    if prev is None:
        return True                       # nothing commanded yet (start-up)
    diff = float(target) - float(prev)
    if abs(diff) < 1e-9:
        return False
    relief = diff < 0 if lower_is_relief else diff > 0
    if urgent and relief:
        return True                       # protect the tariff step / main fuse at once
    stop_or_start = (float(target) == 0.0) != (float(prev) == 0.0)
    if abs(diff) < float(min_delta) - 1e-9 and not stop_or_start:
        return False                      # too small to be worth a command
    if last_ts is None:
        return True
    return (now - last_ts).total_seconds() >= float(min_interval_s)


def ev_min_soc_deadline(session_start: datetime | None, min_since: datetime | None,
                        window_h: float = EV_MIN_SOC_WINDOW_H) -> datetime | None:
    """Fixed deadline for the minimum state of charge: 24 h after plug-in, or after the
    minimum was switched on during the session (whichever is later)."""
    starts = [t for t in (session_start, min_since) if t is not None]
    if not starts:
        return None
    return max(starts) + timedelta(hours=window_h)


def parse_transaction_id(state: str | None) -> int | None:
    """OCPP transaction id from a sensor state; None when there is no active transaction."""
    if state is None:
        return None
    s = str(state).strip()
    if s.lower() in ("", "unknown", "unavailable", "none", "null", "0"):
        return None
    try:
        tid = int(float(s))
    except (TypeError, ValueError):
        return None
    return tid if tid > 0 else None


TX_PROFILE_ID = 1   # one profile id for every charging command: each new one replaces the last


def ocpp_charge_rate_data(limit_a: int, conn_id: int, transaction_id: int | None = None) -> dict:
    """Service data for ``ocpp.set_charge_rate``: a TxDefaultProfile on the charger's connector.

    2.23.0 (owner's decision, see docs/ocpp): a TxProfile at 0 A made the Wallbox Pulsar Plus end the
    OCPP transaction (StopTransaction – transaction id 0, the session energy restarts, and later
    TxProfiles were rejected because no transaction existed). A TxDefaultProfile is not tied to a
    transaction: 0 A puts the charger in SuspendedEVSE with the session kept open, and a higher limit
    resumes the same session. It can also be sent before a session exists.

    The same ``chargingProfileId`` every time, so a new limit replaces the previous profile – also a
    TxProfile with that id left from an older version – instead of stacking up. Limits are in amps,
    whole numbers (0, or the charger's minimum and up). ``transaction_id`` is ignored (kept so older
    callers work). Never ``limit_amps`` / ChargePointMaxProfile: that is the charger's *Maximum
    Current* setting, not an operational setting."""
    profile = {
        "chargingProfileId": TX_PROFILE_ID,
        "stackLevel": 0,
        "chargingProfilePurpose": "TxDefaultProfile",
        "chargingProfileKind": "Absolute",
        "chargingSchedule": {
            "chargingRateUnit": "A",
            "chargingSchedulePeriod": [{"startPeriod": 0, "limit": max(0, int(limit_a))}],
        },
    }
    return {"custom_profile": json.dumps(profile), "conn_id": int(conn_id or 1)}


def ev_pause_ignored(commanded_a: int | None, power_kw: float | None, current_a: float | None,
                     status_charging: bool | None, threshold_kw: float = 1.0, threshold_a: float = 2.0) -> bool:
    """2.23.0: 0 A was sent, but the car still charges. The measured power decides (above
    ``threshold_kw``); without a power sensor the measured charging current (above ``threshold_a``);
    without either the connector status (Charging)."""
    if commanded_a != 0:
        return False
    if power_kw is not None:
        return power_kw > threshold_kw
    if current_a is not None:
        return current_a > threshold_a
    return bool(status_charging)


def climate_valid_temp(temp: float, min_t, max_t, step) -> float:
    """A setpoint the climate entity accepts: within its min_temp..max_temp and on its
    target_temp_step (0.5 °C when not reported). Home Assistant rejects values outside the range."""
    t = float(temp)
    try:
        st = float(step) if step else 0.5
    except (TypeError, ValueError):
        st = 0.5
    if st > 0:
        t = round(round(t / st) * st, 2)
    for bound, fn in ((min_t, max), (max_t, min)):
        try:
            if bound is not None:
                t = fn(t, float(bound))
        except (TypeError, ValueError):
            pass
    return t
