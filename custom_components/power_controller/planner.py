"""Loop 2 – 72h global planner (linear program, HiGHS via scipy.optimize.linprog).

Resolution: the planner works in *slots*. The slot length follows the price series it is
given: 288 prices = 15-minute slots (Nord Pool quarter prices), 72 prices = whole hours.
Hourly inputs (baseload, outdoor temperature, comfort targets, schedule masks, hour
allowance) are expanded to slots. The capacity charge is still enforced per clock hour
(sum of the four quarters ≤ hour allowance), because that is how the grid operator bills.

Variables are average power per slot [kW]; energy in a slot = power × slot length.
Temperatures are explicit state variables (sparse equality constraints), which keeps the
model small at 288 slots. Every "must" requirement has a penalised slack variable, so the
LP is always feasible.

Outputs per device (all per slot):
* ``plans[eid]``            – kW per slot (kWh per hour when the resolution is hourly)
* ``setpoints[eid]``        – climate setpoint trajectory (°C)
* ``predicted_temps[eid]``  – modelled zone / tank temperature at the end of each slot
* ``legionella_slots[eid]`` – slots reserved for the sanitation cycle
``legionella_hours`` keeps the hour indices for the dashboards.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
import math
import time

import numpy as np
from scipy.optimize import linprog
from scipy.sparse import coo_matrix

from . import arrival, floor_heat
from .const import (
    DeviceType,
    READ_ONLY_TYPES,
    GridMode,
    HOTWATER_AMBIENT_C,
    HOTWATER_LEGIONELLA_C,
    HOTWATER_LEGIONELLA_HOLD_MIN,
    HOTWATER_LEGIONELLA_HOURS,
    HOTWATER_LEGIONELLA_INTERVAL_DAYS,
    HOTWATER_LEGIONELLA_WINDOW_H,
    HOTWATER_PRIORITY_BAND_C,
    MAX_PREHEAT_C,
    FLOOR_MAX_PREHEAT_C,
    NOMINAL_VOLTAGE_IT,
    PLANNER_TIME_LIMIT_S,
    PLANNING_HORIZON_HOURS,
    PhasePair,
    PriorityProfile,
    TARIFF_BUFFER_KWH,
    PLAN_SLOT_MIN_LEFT_MIN,
    COMFORT_FIRM_BEDROOM_NOK,
    COMFORT_FIRM_NOK,
    EV_BATTERY_COOL_H,
    EV_HIGH_CURRENT_LOSS,
    EV_LOSS_COLD_T_C,
    EV_LOSS_MAX,
    EV_LOSS_WARM_T_C,
    phase_pair_conductors,
    power_kw_to_it_phase_amps,
)
from .heat_pump import heat_per_kw

AMPS_PER_KW = 1000.0 / NOMINAL_VOLTAGE_IT
EV_MIN_SOC_WEIGHT_RANK = 0          # minimum state of charge is as important as Priority now
EV_FREE_WAIT_H = 24.0               # no delay cost for the first 24 hours (EV without deadline)
# 2.26.0: a charge that needs more than one cheap night waits for the next one too: up to 48 h only a
# small part of the delay cost counts (sooner is still better), the full cost after that
EV_SOFT_WAIT_H = 48.0
EV_SOFT_WAIT_SHARE = 0.2
LOWER_TARGET_NOK = 0.05            # 2.30.1: per kWh, for a heater whose target is below another one's in the same room
WARMUP_LOOKAHEAD_H = 3.0           # 2.26.0: see _heating_setpoints
DEFAULT_EV_DELAY_PENALTY = 0.02     # NOK per kWh per hour of delay when the EV has no deadline


def priority_weight(rank: int) -> float:
    """NOK penalty per unit of unmet requirement (°C·h or kWh). Rank 0 = Priority Now."""
    return 5.0 * (2.0 ** max(0, 10 - int(rank)))


def ev_delay_cost(hours_ahead: float, penalty: float) -> float:
    """NOK per kWh for charging ``hours_ahead`` from now (EV without a deadline)."""
    soft = min(max(0.0, hours_ahead - EV_FREE_WAIT_H), EV_SOFT_WAIT_H - EV_FREE_WAIT_H)
    return penalty * (EV_SOFT_WAIT_SHARE * soft + max(0.0, hours_ahead - EV_SOFT_WAIT_H))


def ev_loss_shares(dev: dict, t_out: list[float], H: int, dt: float) -> list[float]:
    """2.24.0: share of the grid energy lost while charging at the optimal current, per slot.

    Linear between the "warm" setting (+15 °C outdoors) and the "cold" one (−10 °C). Right after
    plug-in the battery is still warm from driving: the warm value, moving to the outdoor-based
    value over EV_BATTERY_COOL_H. No loss settings -> no loss (as before 2.24.0)."""
    warm = max(0.0, float(dev.get("loss_warm") or 0.0))
    cold = max(0.0, float(dev.get("loss_cold") if dev.get("loss_cold") is not None else warm))
    if warm <= 0.0 and cold <= 0.0:
        return [0.0] * H
    ph = dev.get("plugged_h")
    own = dev.get("outdoor_temps_72h")          # 2.28.0: hourly, with the car's own reading
    if own:
        t_out = [float(own[min(len(own) - 1, int(t * dt))]) for t in range(H)]
    out = []
    for t in range(H):
        temp = float(t_out[t]) if t < len(t_out) else 5.0
        f = min(1.0, max(0.0, (EV_LOSS_WARM_T_C - temp) / (EV_LOSS_WARM_T_C - EV_LOSS_COLD_T_C)))
        share = warm + (cold - warm) * f
        if ph is not None:
            share = warm + (share - warm) * min(1.0, max(0.0, (float(ph) + t * dt) / EV_BATTERY_COOL_H))
        out.append(min(EV_LOSS_MAX, share))
    return out


def ev_allowed(dev: dict, H: int, spp: int) -> list[bool]:
    """2.28.0: slots in which the car accepts charging (``charge_mask_15m``, its own charge timer)."""
    mask = dev.get("charge_mask_15m")
    if not mask:
        return [True] * H
    k = max(1, 4 // spp)
    return [all(mask[t * k:(t + 1) * k]) if t * k < len(mask) else True for t in range(H)]


def ev_preheat_series(dev: dict, H: int, spp: int) -> list[float]:
    """2.28.0: cabin preheating (kW per slot, ``preheat_15m``) – a fixed load while the car is connected."""
    q = dev.get("preheat_15m")
    if not q or not dev.get("connected"):
        return [0.0] * H
    k = max(1, 4 // spp)
    p_nom = max(0.0, float(dev.get("nominal_power_kw", 1.0)))
    return [min(p_nom, sum(q[t * k:(t + 1) * k]) / k) for t in range(H)]


def slots_per_hour_for(n_prices: int) -> int:
    """288 prices -> 4 (15 min), 144 -> 2, otherwise hourly."""
    for spp in (4, 2):
        if n_prices >= spp * PLANNING_HORIZON_HOURS:
            return spp
    return 1


def aggregate_hourly(values: list | None, spp: int, how: str = "mean") -> list | None:
    """Slot series -> hourly series. ``mean`` of kW = kWh per hour; ``max``/``last`` for °C."""
    if values is None:
        return None
    if spp <= 1:
        return list(values)
    out = []
    for h in range(len(values) // spp):
        chunk = [v for v in values[h * spp:(h + 1) * spp] if v is not None]
        if not chunk:
            out.append(None)
        elif how == "max":
            out.append(round(max(chunk), 3))
        elif how == "last":
            out.append(chunk[-1])
        else:
            out.append(round(sum(chunk) / spp, 3))
    return out


@dataclass
class PlanResult:
    plans: dict[str, list[float | None]] = field(default_factory=dict)
    setpoints: dict[str, list[float]] = field(default_factory=dict)
    predicted_temps: dict[str, list[float]] = field(default_factory=dict)
    # 2.16.0: the device's target temperature per slot (comfort / eco / out-of-town), for the cards
    targets: dict[str, list[float]] = field(default_factory=dict)
    legionella_hours: dict[str, list[int]] = field(default_factory=dict)
    legionella_slots: dict[str, list[int]] = field(default_factory=dict)
    solver: str = ""
    solve_ms: float = 0.0
    unmet: dict[str, float] = field(default_factory=dict)
    # devices that are NOT committed: their expected consumption is forecast (flat profile,
    # never shifted) and counted against the hourly/phase capacity of the committed devices
    forecast_only: list[str] = field(default_factory=list)
    ev_preheat: dict[str, list[float]] = field(default_factory=dict)    # 2.28.0: part of the EV's plan (kW)
    uncontrolled_72h: list[float] = field(default_factory=list)   # per slot (kW)
    slots_per_hour: int = 1
    ev_min_unmet: dict[str, float] = field(default_factory=dict)
    # 2.25.0: pipe heating cables – on/off per quarter hour from the plan start
    pipe_quarters: dict[str, list[bool]] = field(default_factory=dict)
    # 2.29.0: heating devices – slot where the warm-up for the next arrival starts, and the slots at
    # which a room must have reached a higher target: [(slot, target °C)]
    warmup_start: dict[str, int] = field(default_factory=dict)
    comfort_starts: dict[str, list[tuple[int, float]]] = field(default_factory=dict)


class _Vars:
    """Tiny variable-index allocator."""

    def __init__(self) -> None:
        self.n = 0
        self.cost: list[float] = []
        self.lb: list[float] = []
        self.ub: list[float] = []

    def add(self, count: int, cost: float | list[float] = 0.0, ub: float | list[float] = np.inf,
            lb: float = 0.0) -> int:
        start = self.n
        self.n += count
        self.cost.extend(cost if isinstance(cost, list) else [cost] * count)
        self.ub.extend(ub if isinstance(ub, list) else [ub] * count)
        self.lb.extend([lb] * count)
        return start


class _Rows:
    """Sparse A x (<= or ==) b collector."""

    def __init__(self) -> None:
        self.r: list[int] = []
        self.c: list[int] = []
        self.v: list[float] = []
        self.b: list[float] = []

    def add(self, coeffs: dict[int, float], rhs: float) -> None:
        row = len(self.b)
        for col, val in coeffs.items():
            if val != 0.0:
                self.r.append(row)
                self.c.append(col)
                self.v.append(val)
        self.b.append(rhs)

    def matrix(self, n: int):
        return coo_matrix((self.v, (self.r, self.c)), shape=(len(self.b), n)).tocsr()


def thermal_coeffs(alpha: float, beta: float, dt: float) -> tuple[float, float, float]:
    """(decay, heat gain per kW, outdoor coefficient) for one slot of ``dt`` hours.

    Hourly model: T+ = (1-beta)·T + alpha·kWh + beta·Tout. The continuous equivalent is
    integrated exactly over the slot, so dt = 1 reproduces the hourly model.
    """
    beta = min(0.95, max(0.0, float(beta)))
    decay = (1.0 - beta) ** dt
    gain = alpha * (1.0 - decay) / beta if beta > 1e-6 else alpha * dt
    return decay, gain, 1.0 - decay


class EnergyPlanner:
    """Global 72-hour cost optimiser."""

    def __init__(self, time_limit_s: float = PLANNER_TIME_LIMIT_S) -> None:
        self.time_limit_s = time_limit_s
        self.last_result = PlanResult()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def optimize_72h(
        self,
        now: datetime,
        mode: GridMode | str,
        prices_72h: list[float],
        outdoor_temps_72h: list[float],
        baseload_72h: list[float],
        tariff_limit_kw: float,
        phase_limit_a: float,
        devices: list[dict],
        arrival_time: datetime | None = None,
        departure_time: datetime | None = None,
        hourly_cap_kwh_72h: list[float] | None = None,
        priority_profile: PriorityProfile | str = PriorityProfile.NORMAL,
        ev_delay_penalty: float = DEFAULT_EV_DELAY_PENALTY,
        elapsed_min: float = 0.0,
        ev_pause_penalty: float = 0.0,
        ev_min_block_h: float = 0.0,
        stays: list[tuple[datetime, datetime]] | None = None,
    ) -> dict[str, list[float | None]]:
        """Return {entry_id: plan per slot [kW]}. ``prices_72h`` may be hourly (72) or 15-minute
        (288). All other series are hourly. Details are kept in ``self.last_result``."""
        spp = slots_per_hour_for(len(prices_72h))
        dt = 1.0 / spp
        H = min(PLANNING_HORIZON_HOURS * spp, len(prices_72h))
        NH = max(1, H // spp)
        result = PlanResult(slots_per_hour=spp)

        t_out = self._expand(self._pad([float(x) for x in outdoor_temps_72h], NH, 5.0), spp)[:H]
        base_h = self._pad([float(x) for x in baseload_72h], NH, 0.5)
        away = self._away_mask(now, H, GridMode(mode), arrival_time, departure_time, dt, stays)

        committed: list[dict] = []
        uncontrolled = [0.0] * H
        known_heat: dict[str, list[float]] = {}      # 2.30.1: zone -> heat from floors that are not controlled
        for dev in devices:
            if DeviceType(dev["device_type"]) == DeviceType.PIPE_HEATING:
                # 2.25.0: frost protection is not shifted by the optimiser – a fixed load the others
                # plan around (committed: Power Controller switches it by this plan / its thermostat)
                prof, quarters = self.pipe_profile(dev, now, H, spp, prices_72h)
                result.plans[dev["entry_id"]] = prof
                result.pipe_quarters[dev["entry_id"]] = quarters
                if not dev.get("committed", False):
                    result.forecast_only.append(dev["entry_id"])
                uncontrolled = [u + p for u, p in zip(uncontrolled, prof)]
                continue
            if dev.get("committed", False) and DeviceType(dev["device_type"]) not in READ_ONLY_TYPES:
                committed.append(dev)
                pre = ev_preheat_series(dev, H, spp)
                if any(pre):
                    # 2.28.0: preheating happens at its time whatever the price – the rest plans around it
                    result.ev_preheat[dev["entry_id"]] = pre
                    uncontrolled = [u + p for u, p in zip(uncontrolled, pre)]
            else:
                prof = self.uncontrolled_profile(dev, now, H, t_out, away, dt)
                pre = ev_preheat_series(dev, H, spp)
                if any(pre):
                    result.ev_preheat[dev["entry_id"]] = pre
                    prof = [min(float(dev.get("nominal_power_kw", 1.0)), a + b) for a, b in zip(prof, pre)]
                if dev.get("floor_in_room"):
                    hpk = self.heat_series(dev, t_out, H)
                    known = known_heat.setdefault(str(dev.get("zone_id")), [0.0] * H)
                    known_heat[str(dev.get("zone_id"))] = [k + p * h for k, p, h in zip(known, prof, hpk)]
                result.plans[dev["entry_id"]] = prof
                result.forecast_only.append(dev["entry_id"])
                uncontrolled = [u + p for u, p in zip(uncontrolled, prof)]
        result.uncontrolled_72h = [round(u, 3) for u in uncontrolled]
        # baseload per slot (kW) incl. the uncommitted devices; hourly energy for the caps
        base_slot = [base_h[t // spp] + uncontrolled[t] for t in range(H)]

        if not committed:
            self.last_result = result
            return result.plans

        if hourly_cap_kwh_72h is None:
            hourly_cap_kwh_72h = [max(0.5, float(tariff_limit_kw) - TARIFF_BUFFER_KWH)] * NH

        ordered = self._apply_intra_tier_rotation(now, committed)
        ctx = dict(
            now=now,
            mode=GridMode(mode),
            prices=[float(p) for p in prices_72h[:H]],
            t_out=t_out,
            base=base_slot,
            caps=self._pad([float(x) for x in hourly_cap_kwh_72h], NH, 4.85),
            phase_limit_a=float(phase_limit_a),
            devices=ordered,
            away=away,
            spp=spp,
            profile=PriorityProfile(priority_profile),
            ev_delay_penalty=max(0.0, float(ev_delay_penalty)),
            # 2.23.2: the plan starts at the top of the hour; slots of this hour that are over cannot
            # take energy any more (a small EV need was planned into a past quarter and never charged)
            past=self.past_slots(elapsed_min, spp),
            # 2.23.3: fewer EV charging blocks (each start of a cold battery costs energy and wear)
            ev_blocks=(max(0.0, float(ev_pause_penalty)), max(0.0, float(ev_min_block_h))),
            known_heat=known_heat,
        )
        t0 = time.perf_counter()
        try:
            self._solve_lp(result, **ctx)
            result.solver = "lp"
        except Exception:  # noqa: BLE001 – never leave the house without a plan
            keep = {k: v for k, v in result.plans.items() if k in result.forecast_only or k in result.pipe_quarters}
            result = PlanResult(plans=keep, forecast_only=list(result.forecast_only),
                                uncontrolled_72h=list(result.uncontrolled_72h), slots_per_hour=spp,
                                pipe_quarters=dict(result.pipe_quarters), ev_preheat=dict(result.ev_preheat))
            self._solve_greedy_fallback(result, **ctx)
            result.solver = "fallback"
        result.solve_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        for eid, pre in result.ev_preheat.items():
            if eid not in result.forecast_only:
                result.plans[eid] = [round(a + b, 3) for a, b in zip(result.plans.get(eid) or [0.0] * H, pre)]
        for eid, slots in result.legionella_slots.items():
            result.legionella_hours[eid] = sorted({s // spp for s in slots})
        self.last_result = result
        return result.plans

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def past_slots(elapsed_min: float, spp: int) -> int:
        """Slots of the current hour that cannot take new energy, ``elapsed_min`` minutes into the
        hour: those that have ended, and the running one when less than PLAN_SLOT_MIN_LEFT_MIN is left
        (a start for a few minutes only wakes the car)."""
        n = int((max(0.0, float(elapsed_min)) + PLAN_SLOT_MIN_LEFT_MIN) // (60.0 / spp))
        return max(0, min(spp, n))

    @staticmethod
    def _pad(values: list[float], horizon: int, default: float) -> list[float]:
        if not values:
            return [default] * horizon
        return (values + [values[-1]] * horizon)[:horizon]

    @staticmethod
    def _expand(values: list, spp: int) -> list:
        return [v for v in values for _ in range(spp)] if spp > 1 else list(values)

    def _hourly_series(self, values: list | None, H: int, spp: int, default: float) -> list[float]:
        """Hourly device series (targets, masks) -> per slot, padded to the horizon."""
        if not values:
            return [default] * H
        return self._expand(self._pad(list(values), (H + spp - 1) // spp, default), spp)[:H]

    @staticmethod
    def pipe_profile(dev: dict, now: datetime, H: int, spp: int, prices: list[float]) -> tuple[list[float], list[bool]]:
        """2.25.0: a pipe heating cable – 15-minute blocks spread over the day from the hourly share
        ``pipe_fraction_72h`` (hours per day / 24). The windows count from midnight so a new plan
        keeps the same rhythm. Returns (kW per slot, on/off per quarter from ``now``)."""
        from .pipe_heating import plan_quarters
        p_nom = float(dev.get("nominal_power_kw", 0.2))
        frac_h = [float(x) for x in (dev.get("pipe_fraction_72h") or [])] or [0.0]
        nq = (H // spp) * 4 if spp <= 4 else H
        lead = max(0, int((now - now.replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds() // 900))
        frac_q = [frac_h[0]] * lead + [frac_h[min(len(frac_h) - 1, q // 4)] for q in range(nq)]
        pr = [float(p) for p in prices] or [0.0]
        price_q = [pr[0]] * lead + [pr[min(len(pr) - 1, (q * spp) // 4)] for q in range(nq)]
        quarters = plan_quarters(frac_q, price_q, int(dev.get("pipe_max_switch_hour", 0) or 0),
                                 int(dev.get("pipe_max_switch_day", 0) or 0))[lead:]
        qps = max(1, 4 // spp)                  # quarters per planning slot
        prof = [p_nom * sum(quarters[t * qps:(t + 1) * qps]) / qps for t in range(H)]
        return prof, quarters

    def uncontrolled_profile(self, dev: dict, now: datetime, H: int, t_out: list[float], away: list[bool],
                             dt: float = 1.0) -> list[float]:
        """Expected consumption (kW per slot) of a device Power Controller does NOT control.

        Never optimised or shifted – a flat, physically plausible estimate so the plan and the
        capacity limits reflect what the house will really use:
        * heating:   steady-state power to hold the device's own setpoint (outdoor forecast)
        * hot water: the daily energy quota spread evenly over the day
        * EV:        nominal power until the needed energy is delivered – ONLY when the car is
                     connected AND actually charging (plugging in alone does not start a session)
        * switch:    the daily runtime spread evenly
        """
        dtype = DeviceType(dev["device_type"])
        p_nom = max(0.0, float(dev.get("nominal_power_kw", 1.0)))
        spp = max(1, int(round(1.0 / dt)))
        out = [0.0] * H
        if dtype == DeviceType.CLIMATE_HEATING:
            alpha = max(1e-3, float(dev.get("alpha", 1.5)))
            hpk = self.heat_series(dev, t_out, H)
            beta = float(dev.get("beta", 0.05))
            hold = dev.get("hold_setpoint")
            tgt = self._hourly_series(dev.get("target_temps_72h"), H, spp, 20.0)
            t_ref = self._ref_series([dev], t_out, H)
            if dev.get("floor_in_room"):                   # 2.30.1: what it takes to hold the floor
                want = [float(dev.get("oot_temp", 10.0)) if away[t] else (float(hold) if hold is not None else tgt[t])
                        for t in range(H)]
                return self._floor_hold(dev, want, [float(dev.get("current_temp", 20.0))] * H, t_out, dt)[0]
            for t in range(H):
                sp = float(dev.get("oot_temp", 10.0)) if away[t] else (float(hold) if hold is not None else tgt[t])
                out[t] = min(p_nom, max(0.0, beta * (sp - t_ref[t]) / max(1e-3, alpha * hpk[t])))
        elif dtype == DeviceType.CLIMATE_HOTWATER:
            per_h = float(dev.get("daily_quota_hours", 3.0)) * p_nom / 24.0
            out = [per_h * (0.2 if away[t] else 1.0) for t in range(H)]
        elif dtype == DeviceType.EV_CHARGER:
            if dev.get("connected") and dev.get("charging"):
                need = max(0.0, float(dev.get("energy_needed_kwh", 0.0)))
                rate = max(0.0, float(dev.get("live_power_kw") or p_nom))
                ok = ev_allowed(dev, H, spp)
                for t in range(H):
                    if not ok[t]:
                        continue
                    if need <= 1e-3:
                        break
                    out[t] = min(rate, need / dt)
                    need -= out[t] * dt
        elif dtype == DeviceType.SWITCH:
            per_h = float(dev.get("runtime_hours", 0.0)) * p_nom / 24.0
            out = [0.0 if away[t] else per_h for t in range(H)]
        elif dtype == DeviceType.SIMPLE_APPLIANCE:
            # expected runs per day spread over the hours someone is home and awake, plus what is
            # left of a run in progress (2.14.0)
            occ = list(dev.get("occupied_mask_72h") or [True] * H)
            daily = max(0.0, float(dev.get("daily_kwh", 0.0)))
            hours = max(1, sum(1 for t in range(min(24, len(occ))) if occ[t])) if occ else 24
            for t in range(H):
                h = int(t * dt)
                if h < len(occ) and occ[h] and not away[t]:
                    out[t] = daily / hours
            rest = max(0.0, float(dev.get("running_rest_kwh", 0.0)))
            if rest > 0 and H:
                out[0] += rest / dt
        elif dtype == DeviceType.APPLIANCE:
            # waiting (delayed start) or running program: expected load per 15 min from the
            # program register, resampled to the plan resolution
            q = list(dev.get("fixed_load_15m") or [])
            per = max(1, int(round(4 * dt)))          # 15-min values per plan slot
            for t in range(H):
                chunk = q[t * per:(t + 1) * per]
                out[t] = sum(chunk) / per if chunk else 0.0
        return [round(v, 3) for v in out]

    @staticmethod
    def _apply_intra_tier_rotation(now: datetime, devices: list[dict]) -> list[dict]:
        """Sort by plan priority; rotate equal priorities daily (rullering)."""
        day_num = now.timetuple().tm_yday
        grouped: dict[int, list[dict]] = {}
        for dev in devices:
            grouped.setdefault(EnergyPlanner._rank(dev), []).append(dev)
        ordered: list[dict] = []
        for pri in sorted(grouped):
            tier = sorted(grouped[pri], key=lambda d: d["entry_id"])
            if len(tier) > 1:
                shift = day_num % len(tier)
                tier = tier[shift:] + tier[:shift]
            for pos, dev in enumerate(tier):
                dev = dict(dev)
                dev["_tie_factor"] = 1.0 + 0.02 * (len(tier) - 1 - pos)
                ordered.append(dev)
        return ordered

    @staticmethod
    def _rank(dev: dict) -> int:
        return 0 if dev.get("priority_now") else max(1, int(dev.get("plan_priority", 5)))

    @staticmethod
    def _profile_factor(profile: PriorityProfile, dtype: DeviceType) -> float:
        if profile == PriorityProfile.COMFORT and dtype in (DeviceType.CLIMATE_HEATING, DeviceType.CLIMATE_HOTWATER):
            return 10.0
        if profile == PriorityProfile.HOT_WATER and dtype == DeviceType.CLIMATE_HOTWATER:
            return 10.0
        if profile == PriorityProfile.EV_BOOST and dtype == DeviceType.EV_CHARGER:
            return 10.0
        if profile == PriorityProfile.ECONOMY:
            return 0.3
        return 1.0

    def _weight(self, dev: dict, profile: PriorityProfile) -> float:
        dtype = DeviceType(dev["device_type"])
        return priority_weight(self._rank(dev)) * self._profile_factor(profile, dtype) * dev.get("_tie_factor", 1.0)

    @staticmethod
    def effective_mode_at_hour(
        base_mode: GridMode,
        hour_ts: datetime,
        arrival_time: datetime | None,
        departure_time: datetime | None,
    ) -> GridMode:
        """Away/Arriving lasts until arrival; in Home, departure is used for *planning* only.

        2.26.0: both times count when they follow each other: a trip (Home, departure, later arrival)
        ends at the arrival, a stay (Away, arrival, later departure) ends at the departure. A second
        time that lies before the first one is an old one and is ignored."""
        if base_mode in (GridMode.AWAY, GridMode.ARRIVING):
            if arrival_time is None or hour_ts < arrival_time:
                return GridMode.AWAY
            if departure_time is not None and departure_time > arrival_time and hour_ts >= departure_time:
                return GridMode.AWAY
            return GridMode.HOME
        if departure_time is None or hour_ts < departure_time:
            return GridMode.HOME
        if arrival_time is not None and arrival_time > departure_time and hour_ts >= arrival_time:
            return GridMode.HOME
        return GridMode.AWAY

    def _away_mask(self, now, H, mode, arrival_time, departure_time, dt: float = 1.0,
                   stays: list[tuple[datetime, datetime]] | None = None) -> list[bool]:
        if stays is not None:
            # 2.25.0: booking calendar – Away outside every stay (all stays in the horizon, not
            # only the next arrival / departure)
            out = []
            for t in range(H):
                ts = now + timedelta(hours=t * dt)
                out.append(not any(a <= ts < b for a, b in stays))
            return out
        return [
            self.effective_mode_at_hour(mode, now + timedelta(hours=t * dt), arrival_time, departure_time) == GridMode.AWAY
            for t in range(H)
        ]

    @staticmethod
    def _deadline_index(now: datetime, finish_by: datetime | None, H: int, dt: float = 1.0) -> int:
        if finish_by is None:
            return H
        return max(1, min(H, int(math.ceil((finish_by - now).total_seconds() / 3600.0 / dt - 1e-9))))

    @staticmethod
    def _day_buckets(now: datetime, H: int, dt: float = 1.0) -> list[list[int]]:
        buckets: dict = {}
        for t in range(H):
            buckets.setdefault((now + timedelta(hours=t * dt)).date(), []).append(t)
        return list(buckets.values())

    @staticmethod
    def pick_legionella_window(prices: list[float], allowed: list[bool], hours: int = HOTWATER_LEGIONELLA_HOURS,
                               within: int = 24, spp: int = 1) -> list[int]:
        """Cheapest block of consecutive slots (``hours`` long) inside the next ``within`` hours."""
        n = hours * spp
        best: tuple[float, int] | None = None
        last_start = min(within * spp, len(prices)) - n
        for s in range(0, max(0, last_start) + 1):
            idx = list(range(s, s + n))
            if not all(allowed[i] for i in idx):
                continue
            cost = sum(prices[i] for i in idx)
            if best is None or cost < best[0] - 1e-9:
                best = (cost, s)
        return list(range(best[1], best[1] + n)) if best else []

    @staticmethod
    def legionella_hours(dev: dict, p_nom: float, volume: float) -> int:
        """2.29.0: length of the cycle: the time to heat the tank up plus the device's hold time."""
        hold = max(0.0, float(dev.get("legionella_hold_min", HOTWATER_LEGIONELLA_HOLD_MIN))) / 60.0
        temp0 = dev.get("current_temp")
        if temp0 is None:                    # no thermometer: the element must run for the whole time
            return max(HOTWATER_LEGIONELLA_HOURS, int(math.ceil(hold)))
        top = float(dev.get("legionella_temp", HOTWATER_LEGIONELLA_C)) + 2.0
        heat = max(0.0, top - float(temp0)) * 0.001163 * volume / max(0.1, p_nom)
        return max(1, min(16, int(math.ceil(heat + hold - 1e-6))))

    @staticmethod
    def needs_legionella(dev: dict, now: datetime, away_now: bool) -> bool:
        if DeviceType(dev["device_type"]) != DeviceType.CLIMATE_HOTWATER or away_now:
            return False
        last = dev.get("last_legionella_ts")
        return last is None or (now - last) >= timedelta(days=HOTWATER_LEGIONELLA_INTERVAL_DAYS)

    def _heating_targets(self, dev: dict, away: list[bool], t_out: list[float], H: int, spp: int
                         ) -> tuple[list[float], list[tuple[int, float]], int | None]:
        """2.29.0: (target per slot, [(slot, target)] where a higher target must be reached, slot of the
        next arrival). Away = out-of-town temperature; before an arrival the target of the arrival is
        wanted some hours earlier (arrival.py), and an arrival during sleeping hours keeps a living
        room at comfort for a few hours."""
        dt = 1.0 / spp
        oot = float(dev.get("oot_temp", 10.0))
        tgt = self._hourly_series(dev.get("target_temps_72h"), H, spp, 20.0)
        req = [oot if away[t] else float(tgt[t]) for t in range(H)]
        curve = dev.get("arrival_curve")
        arr = arrival.arrivals(away, dt, dev.get("away_elapsed_h"))
        comfort = dev.get("comfort_temp")
        if curve is not None and comfort is not None and dev.get("room_type") != "bedroom":
            for a, _h in arr:
                for t in range(a, min(H, a + int(arrival.NIGHT_COMFORT_H * spp))):
                    if not away[t]:
                        req[t] = max(req[t], float(comfort))
        starts = [(t, req[t]) for t in range(1, H) if req[t] > req[t - 1] + 0.5]
        if curve is not None:
            for a, h in arr:
                top = req[a]
                for t in range(max(0, a - arrival.lead_slots(curve, t_out, a, h, dt)), a):
                    req[t] = max(req[t], top)
        return req, starts, (arr[0][0] if arr else None)

    @staticmethod
    def heat_series(dev: dict, t_out: list[float], H: int) -> list[float]:
        """2.30.0: heat to the room per kW of electricity in each slot (share x COP at the outdoor temperature)."""
        return [heat_per_kw(dev.get("heating_coefficient", 1.0), dev.get("cop_curve"), t_out[t]) for t in range(H)]

    @staticmethod
    def _floor_hold(dev: dict, targets: list[float], room: list[float], t_out: list[float],
                    dt: float) -> tuple[list[float], list[float]]:
        """2.30.1: (power, floor temperature) of a floor heater that shares the room with other heaters."""
        return floor_heat.hold_floor(targets, EnergyPlanner._floor_start(dev, targets), room, t_out,
                                     float(dev.get("nominal_power_kw", 1.0)), *dev["floor_loss"], dt)

    @staticmethod
    def _floor_start(dev: dict, targets: list[float]) -> float:
        now = dev.get("floor_temp")
        return float(now if now is not None else targets[0])

    @staticmethod
    def _ref_series(devs: list[dict], t_out: list[float], H: int) -> list[float]:
        """The temperature a zone loses heat to: the room air for a floor sensor zone (2.22.0), else outdoors."""
        refs = [float(d["ref_temp_c"]) for d in devs if d.get("ref_temp_c") is not None]
        return [sum(refs) / len(refs)] * H if refs else list(t_out[:H])

    @staticmethod
    def _simulate(temp0: float, decay: float, gain: float, cout: float, heat_kw: list[float], t_out: list[float]) -> list[float]:
        temps, temp = [], float(temp0)
        for t in range(len(t_out)):
            temp = decay * temp + gain * float(heat_kw[t]) + cout * float(t_out[t])
            temps.append(temp)
        return temps

    # ------------------------------------------------------------------
    # LP model
    # ------------------------------------------------------------------
    def _solve_lp(self, result: PlanResult, now, mode, prices, t_out, base, caps, phase_limit_a, devices,
                  away, spp, profile, ev_delay_penalty, past: int = 0, ev_blocks=(0.0, 0.0), known_heat=None) -> None:
        H = len(prices)
        dt = 1.0 / spp
        NH = (H + spp - 1) // spp
        V = _Vars()
        R = _Rows()   # A_ub x <= b
        E = _Rows()   # A_eq x == b

        # --- power variables p[d, t] (kW, average over the slot)
        p_idx: dict[str, int] = {}
        for dev in devices:
            p_nom = max(0.05, float(dev.get("nominal_power_kw", 1.0)))
            costs = [prices[t] * dt + 1e-5 * t * dt for t in range(H)]
            if DeviceType(dev["device_type"]) == DeviceType.EV_CHARGER and dev.get("finish_by") is None:
                # no deadline: charge as cheaply as possible, but sooner is better
                # waiting is free within the first 24 h (cheapest hours tonight/tomorrow are
                # used as they are), nearly free up to 48 h, then it costs per kWh and hour
                costs = [c + ev_delay_cost(t * dt, ev_delay_penalty) * dt for t, c in enumerate(costs)]
            p_idx[dev["entry_id"]] = V.add(H, cost=costs, ub=p_nom)

        def ub_zero(eid: str, t: int) -> None:
            V.ub[p_idx[eid] + t] = 0.0

        # --- capacity charge: energy per CLOCK HOUR; phase currents per slot
        for h in range(NH):
            slots = range(h * spp, min(H, (h + 1) * spp))
            row = {p_idx[d["entry_id"]] + t: dt for d in devices for t in slots}
            base_kwh = sum(base[t] * dt for t in slots)
            R.add(row, max(0.0, caps[h] - base_kwh))
        base_amps = [b * AMPS_PER_KW * 2.0 / 3.0 for b in base]  # baseload spread over 3 pairs
        for t in range(H):
            for ph in ("L1", "L2", "L3"):
                coeffs = {p_idx[d["entry_id"]] + t: AMPS_PER_KW for d in devices
                          if ph in phase_pair_conductors(d.get("phase_pair", PhasePair.L1_L2))}
                if coeffs:
                    R.add(coeffs, max(0.0, phase_limit_a - base_amps[t]))

        # --- thermal zones (heaters sharing a room share ONE temperature state). 2.30.1: a floor heater whose
        # thermostat measures the floor gives its heat to the room but does not describe it: it holds its floor
        # at its own temperature, and the room's other heaters give the rest.
        zones: dict[str, list[dict]] = {}
        for dev in devices:
            if DeviceType(dev["device_type"]) == DeviceType.CLIMATE_HEATING:
                zones.setdefault(str(dev.get("zone_id") or dev["entry_id"]), []).append(dev)

        zone_meta: dict[str, dict] = {}
        floors: dict[str, dict] = {}
        for zid, all_devs in zones.items():
            zdevs = [d for d in all_devs if not d.get("floor_in_room")]
            room_req = None
            if zdevs:
                rows = [self._heating_targets(d, away, t_out, H, spp)[0] for d in zdevs]
                room_req = [max(r[t] for r in rows) for t in range(H)]
            for d in all_devs:
                if not d.get("floor_in_room"):
                    continue
                eid = d["entry_id"]
                tg, starts, _a = self._heating_targets(d, away, t_out, H, spp)
                room = room_req or [float(d.get("current_temp", 20.0))] * H
                hold, _temps = self._floor_hold(d, tg, room, t_out, dt)
                # the thermostat takes what the floor needs, no more; less only when capacity is short
                short = V.add(H, cost=max(self._weight(d, profile), 3.0 * max(prices)) * dt)
                for t in range(H):
                    V.ub[p_idx[eid] + t] = hold[t]
                    R.add({p_idx[eid] + t: -1.0, short + t: -1.0}, -hold[t])
                result.targets[eid] = [round(v, 2) for v in tg]
                result.comfort_starts[eid] = starts
                floors[eid] = dict(dev=d, targets=tg, room=room)
            if not zdevs:
                continue
            given = (known_heat or {}).get(zid) or [0.0] * H
            fdevs = [d for d in all_devs if d.get("floor_in_room")]
            ref = zdevs[0]
            # 2.22.0: a floor measured by its floor sensor loses heat to the room air, not outdoors
            t_ref = self._ref_series(zdevs, t_out, H)
            preheat = FLOOR_MAX_PREHEAT_C if any(d.get("floor") for d in zdevs) else MAX_PREHEAT_C
            alpha = float(ref.get("alpha", 1.5))
            beta = float(ref.get("beta", 0.05))
            decay, gain, cout = thermal_coeffs(alpha, beta, dt)
            hpk = {d["entry_id"]: self.heat_series(d, t_out, H) for d in all_devs}   # 2.30.0: COP per slot
            temp0 = float(ref.get("current_temp", 20.0))
            tgts = [self._heating_targets(d, away, t_out, H, spp) for d in zdevs]
            req = [max(tg[0][t] for tg in tgts) for t in range(H)]
            if len(zdevs) > 1:
                # 2.30.1: heaters with different targets: the one that wants the room warmest heats it first
                # (the others' own thermostats stop earlier)
                for d, tg in zip(zdevs, tgts):
                    for t in range(H):
                        if tg[0][t] < req[t] - 0.25:
                            V.cost[p_idx[d["entry_id"]] + t] += LOWER_TARGET_NOK * dt
            for d, (tg, starts, _a) in zip(zdevs, tgts):
                result.targets[d["entry_id"]] = [round(v, 2) for v in tg]
                result.comfort_starts[d["entry_id"]] = starts
            # requirement at the end of slot t covers the target of slot t and t+1 (pre-heating):
            # the comfort temperature is reached when the comfort period STARTS. Living rooms with
            # a young thermal model look further ahead (comfort_lead_min) as a safety margin.
            lead = int(math.ceil(max(float(d.get("comfort_lead_min", 0) or 0) for d in zdevs) / (60.0 / spp)))
            req_end = [max(req[t:min(H, t + 2 + lead)]) for t in range(H)]
            # Bedrooms are not heated above their target while someone sleeps there (2.14.5): no
            # cheap-price pre-heating and no warm-up into a comfort period that starts later – the
            # heating starts when the room is awake. Awake hours (the bedroom follows the house or
            # is set to Awake) may store cheap heat like any room (MAX_PREHEAT_C).
            # sleep_72h: per hour, True = sleeping.
            sleep = [False] * H
            for d in zdevs:
                if d.get("room_type") == "bedroom":
                    ser = self._hourly_series([1.0 if x else 0.0 for x in (d.get("sleep_72h") or [])], H, spp, 0.0)
                    sleep = [a or b > 0.5 for a, b in zip(sleep, ser)]
            req_end = [req[t] if sleep[t] and not away[t] else req_end[t] for t in range(H)]
            w = max(self._weight(d, profile) for d in zdevs)
            T = V.add(H, lb=-np.inf)
            # 2.24.0: comfort tolerance – within it a missed degree costs the priority weight,
            # below it a firm price (the warm-up is not put off for a dearer morning hour)
            tols = [float(d["comfort_tolerance_c"]) for d in zdevs if d.get("comfort_tolerance_c") is not None]
            tol = max(0.0, min(tols)) if tols else None
            s_lo = V.add(H, cost=w * dt, ub=tol if tol is not None else np.inf)
            s_firm = V.add(H, cost=(COMFORT_FIRM_BEDROOM_NOK if any(sleep) else COMFORT_FIRM_NOK) * dt) \
                if tol is not None else None
            s_hi = V.add(H, cost=20.0 * dt)
            s_sleep = V.add(H, cost=1000.0 * dt) if any(sleep) else s_hi
            # 2.15.1: the warmest the room may be without storing extra heat: it is kept at its
            # requirement and otherwise cools freely (from a comfort period into eco, say). Heat
            # beyond this is limited to MAX_PREHEAT_C above the requirement – so the plan never
            # tops up a slowly cooling room in eco hours (a setpoint at eco + 2 °C could never make
            # an on/off thermostat deliver that heat).
            ref = []
            prev = temp0
            for t in range(H):
                prev = max(req_end[t], decay * prev + cout * float(t_ref[t]))
                ref.append(prev)
            for t in range(H):
                eq = {T + t: 1.0}
                if t > 0:
                    eq[T + t - 1] = -decay
                for d in (*zdevs, *fdevs):
                    eq[p_idx[d["entry_id"]] + t] = -gain * hpk[d["entry_id"]][t]
                E.add(eq, cout * t_ref[t] + gain * given[t] + (decay * temp0 if t == 0 else 0.0))
                lo = {T + t: -1.0, s_lo + t: -1.0}
                if s_firm is not None:
                    lo[s_firm + t] = -1.0
                R.add(lo, -req_end[t])
                if sleep[t] and not away[t]:
                    # a firm limit: dearer than missing comfort, so the warm-up waits for the wake-up
                    R.add({T + t: 1.0, s_hi + t: -1.0, s_sleep + t: -1.0}, max(req[t], ref[t]))
                    R.add({s_hi + t: 1.0}, 0.0)
                else:
                    R.add({T + t: 1.0, s_hi + t: -1.0}, max(req_end[t] + preheat, ref[t]))
            zone_meta[zid] = dict(hpk=hpk, decay=decay, gain=gain, cout=cout, temp0=temp0, s_lo=s_lo, t_ref=t_ref,
                                  s_firm=s_firm, arrival=next((a for _r, _s, a in tgts), None), given=given, devs=zdevs,
                                  heaters=[*zdevs, *fdevs], req={d["entry_id"]: tg[0] for d, tg in zip(zdevs, tgts)})

        # --- device specific constraints
        ev_info: dict[str, dict] = {}
        hw_info: dict[str, dict] = {}
        for dev in devices:
            eid = dev["entry_id"]
            dtype = DeviceType(dev["device_type"])
            p_nom = max(0.05, float(dev.get("nominal_power_kw", 1.0)))
            w = self._weight(dev, profile)
            base_i = p_idx[eid]

            if dtype == DeviceType.EV_CHARGER:
                need = max(0.0, float(dev.get("energy_needed_kwh", 0.0)))
                if not dev.get("connected", False) or need <= 0.05:
                    for t in range(H):
                        ub_zero(eid, t)
                    continue
                dl = self._deadline_index(now, dev.get("finish_by"), H, dt)
                for t in range(dl, H):
                    ub_zero(eid, t)
                for t in range(min(past, H)):
                    ub_zero(eid, t)
                # 2.28.0: the car's own charge timer, and the charger's power left next to the preheating
                ok = ev_allowed(dev, H, spp)
                pre = result.ev_preheat.get(eid) or [0.0] * H
                for t in range(H):
                    V.ub[base_i + t] = min(V.ub[base_i + t], max(0.0, p_nom - pre[t])) if ok[t] else 0.0
                # 2.24.0: the need is battery energy; the grid delivers it with the charging loss
                loss = ev_loss_shares(dev, t_out, H, dt)
                s = V.add(1, cost=w)
                R.add({**{base_i + t: -dt * (1.0 - loss[t]) for t in range(dl)}, s: -1.0}, -need)
                info = dict(deadline=dl, need=need, slack=s, loss=loss, ok=ok, pre=pre)
                # 2.24.0: above the optimal current the losses grow again (soft limit)
                p_hi = float(dev.get("opt_max_kw") or 0.0)
                if 0.0 < p_hi < p_nom - 0.05:
                    e = V.add(H, cost=[EV_HIGH_CURRENT_LOSS * max(0.05, prices[t]) * dt for t in range(H)],
                              ub=p_nom - p_hi)
                    for t in range(dl):
                        R.add({base_i + t: 1.0, e + t: -1.0}, p_hi)
                # minimum state of charge before a fixed deadline (e.g. within 24 h of plugging in)
                min_need = min(need, max(0.0, float(dev.get("min_energy_kwh", 0.0))))
                if min_need > 0.05 and dev.get("min_deadline") is not None:
                    dl_min = min(dl, self._deadline_index(now, dev["min_deadline"], H, dt))
                    s_min = V.add(1, cost=priority_weight(EV_MIN_SOC_WEIGHT_RANK))
                    R.add({**{base_i + t: -dt * (1.0 - loss[t]) for t in range(dl_min)}, s_min: -1.0}, -min_need)
                    info.update(min_need=min_need, min_deadline=dl_min, min_slack=s_min)
                ev_info[eid] = info

            elif dtype == DeviceType.SWITCH:
                mask = self._hourly_series(dev.get("schedule_mask_72h"), H, spp, True)
                eligible = {t for t in range(H) if mask[t] and not away[t]}
                for t in range(H):
                    if t not in eligible:
                        ub_zero(eid, t)
                req_h = max(0.0, float(dev.get("runtime_hours", 0.0)))
                done_today = max(0.0, float(dev.get("runtime_done_today_h", 0.0)))
                for i, bucket in enumerate(self._day_buckets(now, H, dt)):
                    elig = [t for t in bucket if t in eligible]
                    need_h = min(len(elig) * dt, (req_h - done_today) if i == 0 else req_h)
                    if need_h <= 0 or not elig:
                        continue
                    s = V.add(1, cost=w)
                    R.add({**{base_i + t: -dt for t in elig}, s: -1.0}, -need_h * p_nom)

            elif dtype == DeviceType.CLIMATE_HOTWATER:
                hw_info[eid] = self._add_hotwater(dev, now, H, spp, prices, away, V, R, E, base_i, p_nom, w,
                                                hot=profile == PriorityProfile.HOT_WATER)

        # --- solve
        res = linprog(
            c=np.array(V.cost),
            A_ub=R.matrix(V.n),
            b_ub=np.array(R.b),
            A_eq=E.matrix(V.n) if E.b else None,
            b_eq=np.array(E.b) if E.b else None,
            bounds=list(zip(V.lb, V.ub)),
            method="highs",
            options={"time_limit": self.time_limit_s, "presolve": True},
        )
        if res.x is None or res.status not in (0, 1):
            raise RuntimeError(f"LP failed: {res.message}")
        x = res.x

        # --- extract and post-process
        raw = {
            d["entry_id"]: [max(0.0, min(float(d.get("nominal_power_kw", 1.0)), float(x[p_idx[d["entry_id"]] + t])))
                            for t in range(H)]
            for d in devices
        }
        def room_for(eid: str) -> list[float]:
            """Energy per clock hour left for ``eid``: allowance minus baseload and all other devices."""
            others_h = [0.0] * NH
            for o, plan in raw.items():
                if o != eid:
                    for t in range(H):
                        others_h[t // spp] += plan[t] * dt
            return [max(0.0, caps[h] - sum(base[t] * dt for t in range(h * spp, min(H, (h + 1) * spp))) - others_h[h])
                    for h in range(NH)]

        for dev in devices:  # relays first (whole slots), then EVs fill around them
            if DeviceType(dev["device_type"]) == DeviceType.SWITCH:
                # 2.24.0: whole slots only where the hour allowance has room for them
                raw[dev["entry_id"]] = self._postprocess_switch(raw[dev["entry_id"]], float(dev.get("nominal_power_kw", 1.0)),
                                                                prices, now, dt, room_for(dev["entry_id"]), spp)
        for dev in devices:
            eid = dev["entry_id"]
            if DeviceType(dev["device_type"]) == DeviceType.EV_CHARGER and eid in ev_info:
                room_h = room_for(eid)
                info = ev_info[eid]
                p_nom = float(dev.get("nominal_power_kw", 1.0))
                min_kw = float(dev.get("min_power_kw", 1.38))
                pref_kw = min(p_nom, max(min_kw, float(dev.get("opt_min_kw") or min_kw)))
                hi_kw = min(p_nom, max(pref_kw, float(dev.get("opt_max_kw") or p_nom)))
                raw[eid] = self._postprocess_ev(raw[eid], min_kw, p_nom, prices,
                                                info["deadline"], room_h, spp, first=past, ok=info["ok"])
                # 2.24.0: one even current through each hour (no on/off inside the hour), then the
                # optimal current range at the ends of a block, then fewer blocks
                for _ in range(2):
                    raw[eid] = self._ev_shape_hours(raw[eid], prices, spp, min_kw, ev_blocks[0], first=past, ok=info["ok"])
                    raw[eid] = self._merge_ev_blocks(raw[eid], prices, info["deadline"], room_h, spp, p_nom, min_kw,
                                                     ev_blocks[0], ev_blocks[1], first=past,
                                                     running=bool(dev.get("charging")), ok=info["ok"])
                raw[eid] = self._ev_shape_hours(raw[eid], prices, spp, min_kw, ev_blocks[0], first=past, ok=info["ok"])
                raw[eid] = self._ev_prefer_power(raw[eid], prices, room_h, spp, p_nom, pref_kw, hi_kw, first=past,
                                                 running=bool(dev.get("charging")))
                raw[eid] = [min(v, max(0.0, p_nom - p)) for v, p in zip(raw[eid], info["pre"])]
                loss = info.get("loss") or [0.0] * H
                delivered = sum(raw[eid][t] * (1.0 - loss[t]) for t in range(H)) * dt
                result.unmet[eid] = round(max(0.0, info["need"] - delivered), 3)
                if "min_need" in info:
                    early = sum(raw[eid][t] * (1.0 - loss[t]) for t in range(info["min_deadline"])) * dt
                    result.ev_min_unmet[eid] = round(max(0.0, info["min_need"] - early), 3)
        for eid, plan in raw.items():
            result.plans[eid] = [round(v, 3) for v in plan]

        for zid, meta in zone_meta.items():
            zdevs = meta["devs"]
            heat = [meta["given"][t] + sum(result.plans[d["entry_id"]][t] * meta["hpk"][d["entry_id"]][t]
                                           for d in meta["heaters"]) for t in range(H)]
            temps = self._simulate(meta["temp0"], meta["decay"], meta["gain"], meta["cout"], heat, meta["t_ref"])
            for d in zdevs:
                eid = d["entry_id"]
                result.predicted_temps[eid] = [round(v, 2) for v in temps]
                if meta["arrival"] is not None:
                    ws = arrival.warmup_start(temps, meta["temp0"], meta["arrival"])
                    # the room is warm enough already: the target rises for the arrival all the same
                    up = next((t for t in range(meta["arrival"]) if result.targets[eid][t]
                               > float(d.get("oot_temp", 10.0)) + 0.5), None)
                    first = [x for x in (ws, up) if x is not None]
                    if first:
                        result.warmup_start[eid] = min(first)
                result.setpoints[eid] = self._heating_setpoints(
                    result.plans[eid], meta["req"][eid], temps, float(d.get("nominal_power_kw", 1.0)), spp)
            for d in meta["heaters"]:
                if d["entry_id"] in floors:
                    floors[d["entry_id"]]["room"] = temps
            miss = sum(x[meta["s_lo"] + t] + (x[meta["s_firm"] + t] if meta.get("s_firm") is not None else 0.0)
                       for t in range(H))
            result.unmet[f"zone:{zid}"] = round(float(miss) * dt, 3)

        for eid, f in floors.items():                 # 2.30.1: its own setpoint, and the floor's temperature
            result.setpoints[eid] = [round(v * 2.0) / 2.0 for v in f["targets"]]
            result.predicted_temps[eid] = [round(v, 2) for v in floor_heat.floor_temps(
                result.plans[eid], self._floor_start(f["dev"], f["targets"]), f["room"], t_out,
                float(f["dev"].get("nominal_power_kw", 1.0)), *f["dev"]["floor_loss"], dt)]

        for eid, info in hw_info.items():
            dev = next(d for d in devices if d["entry_id"] == eid)
            result.legionella_slots[eid] = info["legionella"]
            result.setpoints[eid] = self._hotwater_setpoints(dev, result.plans[eid], info, H)
            if info.get("model"):
                m = info["model"]
                net = [result.plans[eid][t] - m["draw_kw"][t] for t in range(H)]
                temps = self._simulate(m["temp0"], m["decay"], m["gain"], m["cout"], net, [HOTWATER_AMBIENT_C] * H)
                result.predicted_temps[eid] = [round(v, 2) for v in temps]

    @staticmethod
    def _series(values: list[float] | None, t: int, default: float) -> float:
        if not values:
            return default
        return float(values[t] if t < len(values) else values[-1])

    def _add_hotwater(self, dev, now, H, spp, prices, away, V: _Vars, R: _Rows, E: _Rows, base_i, p_nom, w,
                      hot: bool = False) -> dict:
        dt = 1.0 / spp
        info: dict = {"legionella": [], "model": None}
        volume = max(30.0, float(dev.get("tank_volume_l", 200.0)))
        quota_h = max(0.0, float(dev.get("daily_quota_hours", 3.0)))
        daily_use = float(dev.get("daily_use_kwh", quota_h * p_nom * 0.85))

        if self.needs_legionella(dev, now, away[0]):
            hours = self.legionella_hours(dev, p_nom, volume)
            # 2.30.0: the cheapest hours of the first day after it is due. The plan is made again every hour,
            # so the time left must shrink, or the cycle could be put off again and again
            within = HOTWATER_LEGIONELLA_WINDOW_H
            if dev.get("last_legionella_ts") is not None:
                late = now - dev["last_legionella_ts"] - timedelta(days=HOTWATER_LEGIONELLA_INTERVAL_DAYS)
                within = max(hours, HOTWATER_LEGIONELLA_WINDOW_H - int(late.total_seconds() // 3600))
            win = self.pick_legionella_window(prices, [not a for a in away], hours=hours, within=within, spp=spp)
            info["legionella"] = win
            for t in win:  # p[t] >= p_nom - s  (rank 0 weight)
                s = V.add(1, cost=priority_weight(0) * dt)
                R.add({base_i + t: -1.0, s: -1.0}, -p_nom)

        temp0 = dev.get("current_temp")
        if temp0 is None:
            # No tank sensor: daily energy quota placed in the cheapest slots of each day.
            done_today = max(0.0, float(dev.get("energy_done_today_kwh", 0.0)))
            for i, bucket in enumerate(self._day_buckets(now, H, dt)):
                frac_away = sum(1 for t in bucket if away[t]) / max(1, len(bucket))
                need = quota_h * p_nom * (1.0 - 0.8 * frac_away)
                if i == 0:
                    need = max(0.0, need - done_today)
                need = min(need, len(bucket) * p_nom * dt)
                if need <= 0:
                    continue
                s = V.add(1, cost=w)
                R.add({**{base_i + t: -dt for t in bucket}, s: -1.0}, -need)
            return info

        # Tank model: 1 kWh raises the tank by 1/(1.163e-3*V) °C, standby loss to the room.
        alpha = 1.0 / (0.001163 * volume)
        # learned standby loss (hotwater_model) or the fixed 0.8 %/h default
        decay, gain, cout = thermal_coeffs(alpha, float(dev.get("tank_loss_fraction") or 0.008), dt)
        learned_draw = dev.get("draw_kw_72h")
        draw_kw = []
        for t in range(H):
            hr = (now + timedelta(hours=t * dt)).hour
            if learned_draw:
                h_idx = int(t * dt)
                draw = float(learned_draw[h_idx]) if h_idx < len(learned_draw) else float(learned_draw[-1])
            else:
                share = 0.4 / 3 if 6 <= hr < 9 else (0.6 / 5 if 17 <= hr < 22 else 0.0)
                draw = daily_use * share                                  # kWh per hour == kW
            draw_kw.append(0.0 if away[t] else draw)
        mins = self._hourly_series(dev.get("min_temps_72h"), H, spp, 50.0)
        T = V.add(H, lb=-np.inf)
        s_lo = V.add(H, cost=w * dt)
        top = float(dev.get("legionella_temp", HOTWATER_LEGIONELLA_C)) + 5.0
        # 2.21.0: the tank is a store. The floor is the minimum temperature (the water must never be
        # colder when it is drawn); the ceiling is the nominal temperature – the most the heater's own
        # thermostat gives when the switch is on. Between them the planner heats in cheap hours and
        # lets the draws use the stored heat through the dear ones. A legionella cycle may go above
        # nominal; afterwards the ceiling follows the tank cooling down from it (never infeasible).
        nominal = float(dev.get("nominal_temp", 65.0))
        if hot:                                       # 2.29.3: plenty of hot water, also in dear hours
            mins = [max(m, nominal - HOTWATER_PRIORITY_BAND_C) for m in mins]
        leg_slots = set(info["legionella"])
        passive = float(temp0)
        for t in range(H):
            eq = {T + t: 1.0, base_i + t: -gain}
            if t > 0:
                eq[T + t - 1] = -decay
            E.add(eq, -gain * draw_kw[t] + cout * HOTWATER_AMBIENT_C + (decay * float(temp0) if t == 0 else 0.0))
            req = float(dev.get("oot_temp", 15.0)) if away[t] else mins[t]
            R.add({T + t: -1.0, s_lo + t: -1.0}, -req)
            if t in leg_slots:
                passive = max(top, nominal, passive)
                ceiling = passive
            else:
                passive = decay * passive - gain * draw_kw[t] + cout * HOTWATER_AMBIENT_C
                ceiling = max(nominal, passive)
            R.add({T + t: 1.0}, ceiling)
        info["model"] = dict(decay=decay, gain=gain, cout=cout, temp0=float(temp0), draw_kw=draw_kw)
        return info

    # ------------------------------------------------------------------
    # Post processing
    # ------------------------------------------------------------------
    @staticmethod
    def _postprocess_ev(plan, min_kw, p_nom, prices, deadline, room_h=None, spp: int = 1, first: int = 0,
                        ok: list[bool] | None = None) -> list[float]:
        """Remove sub-minimum slots (OCPP cannot charge below ~6 A) without breaking the
        hourly capacity room (and only where the car accepts charging, ``ok``): top up slots that already charge, else open the cheapest slots
        at minimum power. ``room_h`` is the energy [kWh] left per clock hour for the EV."""
        plan = list(plan)
        H = len(plan)
        dt = 1.0 / spp
        NH = (H + spp - 1) // spp
        room = list(room_h) if room_h is not None else [p_nom] * NH
        # 2.24.0: an hour where the EV's LP share no longer fits (whole relay slots took room) gives
        # back its dearest part first; that energy is placed again below
        energy = 0.0
        if room_h is not None:
            used = [0.0] * NH
            for t in range(H):
                used[t // spp] += plan[t] * dt
            for h in range(NH):
                over = used[h] - room[h]
                for t in sorted(range(h * spp, min(H, (h + 1) * spp)), key=lambda t: -prices[t]):
                    if over <= 1e-6:
                        break
                    cut = min(plan[t], over / dt)
                    plan[t] -= cut
                    energy += cut * dt
                    over -= cut * dt
        small = [t for t in range(H) if 1e-3 < plan[t] < min_kw]
        if not small and energy <= 1e-6:
            return plan
        energy += sum(plan[t] for t in small) * dt
        for t in small:
            plan[t] = 0.0
        used = [0.0] * NH
        for t in range(H):
            used[t // spp] += plan[t] * dt

        def free_kw(t: int) -> float:
            return max(0.0, (room[t // spp] - used[t // spp]) / dt)

        for t in sorted((t for t in range(first, min(deadline, H)) if plan[t] >= min_kw), key=lambda t: prices[t]):
            add = max(0.0, min(energy / dt, p_nom - plan[t], free_kw(t)))
            plan[t] += add
            used[t // spp] += add * dt
            energy -= add * dt
            if energy <= 1e-6:
                return plan
        for t in sorted((t for t in range(first, min(deadline, H)) if plan[t] == 0.0 and (ok is None or ok[t])),
                        key=lambda t: prices[t]):
            if energy <= 1e-6:
                break
            if free_kw(t) < min_kw:
                continue
            plan[t] = min(p_nom, free_kw(t), max(min_kw, energy / dt))
            used[t // spp] += plan[t] * dt
            energy -= plan[t] * dt
        return plan

    @staticmethod
    def ev_blocks(plan: list[float], first: int = 0) -> list[tuple[int, int]]:
        """Charging blocks of an EV plan: (start, end) slot ranges, end exclusive."""
        out, start = [], None
        for t in range(first, len(plan) + 1):
            on = t < len(plan) and plan[t] > 1e-3
            if on and start is None:
                start = t
            elif not on and start is not None:
                out.append((start, t))
                start = None
        return out

    @staticmethod
    def _merge_ev_blocks(plan, prices, deadline, room_h, spp, p_nom, min_kw, penalty_nok, min_block_h,
                         first: int = 0, running: bool = False, ok: list[bool] | None = None) -> list[float]:
        """2.23.3: fewer charging blocks. Each start of a (cold) battery costs energy and wear.

        Repeatedly takes the block whose energy is cheapest to move into the other blocks (first
        filling their slots up to the charger's power, then widening them slot by slot towards the
        cheaper side) and moves it when
        1. the block is shorter than ``min_block_h`` – whatever it costs, or
        2. the extra cost is below ``penalty_nok`` (a pause has to save at least that much).
        The hour room (allowance minus baseload and the other devices), the charger's minimum power
        and the deadline are kept; a block that cannot be moved without breaking them stays.

        2.24.0: a charge that is running now and that the plan would pause counts as a block too:
        the next block is moved to go on from now when that costs less than ``penalty_nok``."""
        if penalty_nok <= 0 and min_block_h <= 0:
            return plan
        H = len(plan)
        dt = 1.0 / spp
        NH = (H + spp - 1) // spp
        room = list(room_h) if room_h is not None else [p_nom] * NH
        last = min(deadline, H)
        min_slots = int(math.ceil(min_block_h * spp - 1e-9))

        def relocate(cur: list[float], blk: tuple[int, int]):
            """(new plan, extra cost NOK) with ``blk`` moved into the other blocks, or None."""
            new = list(cur)
            energy = 0.0
            cost = 0.0
            for t in range(*blk):
                energy += new[t] * dt
                cost -= prices[t] * new[t] * dt
                new[t] = 0.0
            used = [0.0] * NH
            for t in range(H):
                used[t // spp] += new[t] * dt

            def free_kw(t: int) -> float:
                return max(0.0, min(p_nom - new[t], (room[t // spp] - used[t // spp]) / dt))

            def put(t: int, kw: float) -> None:
                nonlocal energy, cost
                new[t] += kw
                used[t // spp] += kw * dt
                energy -= kw * dt
                cost += prices[t] * kw * dt

            # 1. top up the slots of the other blocks, cheapest first
            for t in sorted((t for t in range(first, last) if new[t] > 1e-3), key=lambda t: prices[t]):
                if energy <= 1e-6:
                    break
                add = min(free_kw(t), energy / dt)
                if add > 1e-6:
                    put(t, add)
            # 2. widen the other blocks at their edges, the cheaper edge first
            while energy > 1e-6:
                edges = set()
                for a, b in EnergyPlanner.ev_blocks(new, first):
                    if a - 1 >= first:
                        edges.add(a - 1)
                    if b < last:
                        edges.add(b)
                edges = [t for t in edges if new[t] <= 1e-3 and free_kw(t) >= min_kw and (ok is None or ok[t])]
                if not edges:
                    return None
                t = min(edges, key=lambda t: (prices[t], t))
                put(t, min(free_kw(t), max(min_kw, energy / dt)))
            return new, cost

        plan = list(plan)
        ANCHOR = 2e-3
        if running and first < last and (ok is None or ok[first]) and plan[first] <= 1e-3 and any(v > 1e-3 for v in plan[first:last]):
            anchored = list(plan)
            anchored[first] = ANCHOR
            blocks = EnergyPlanner.ev_blocks(anchored, first)
            if len(blocks) >= 2:
                res = relocate(anchored, blocks[1])
                if res is not None and res[0][first] >= min_kw - 1e-6 and res[1] < penalty_nok:
                    plan = res[0]
        while True:
            blocks = EnergyPlanner.ev_blocks(plan, first)
            if len(blocks) <= 1:
                return plan
            best = None
            for blk in blocks:
                res = relocate(plan, blk)
                if res is None:
                    continue
                short = (blk[1] - blk[0]) < min_slots
                key = (0 if short else 1, res[1])
                if best is None or key < best[0]:
                    best = (key, res[0])
            if best is None:
                return plan
            (short_rank, extra), new = best
            if short_rank == 0 or extra < penalty_nok:
                plan = new
            else:
                return plan

    @staticmethod
    def _ev_shape_hours(plan, prices, spp, min_kw, penalty_nok: float = 0.0, first: int = 0,
                        ok: list[bool] | None = None) -> list[float]:
        """2.24.0: the EV's energy of each clock hour as ONE even current through the hour.

        The LP only sees the hour's energy (the allowance is per clock hour) and put it into one or
        two quarters at full power – on/off inside every hour when the room is small. Spread evenly
        the charge runs on at a lower current instead (that is better than stopping). An hour with too
        little energy for the minimum current over the whole hour gets a few quarters next to the
        neighbouring charging hour (or its cheapest quarters in one piece). An hour is only reshaped
        when that costs less than the pause penalty (15-minute prices can differ within the hour);
        penalty 0 = off."""
        H = len(plan)
        if spp <= 1 or H == 0 or penalty_nok <= 0:
            return plan
        dt = 1.0 / spp
        NH = (H + spp - 1) // spp
        plan = list(plan)
        slots = [[t for t in range(h * spp, min(H, (h + 1) * spp)) if t >= first and (ok is None or ok[t])]
                 for h in range(NH)]
        energy = [sum(plan[t] for t in sl) * dt for sl in slots]
        for h in range(NH):
            sl, e = slots[h], energy[h]
            if e <= 1e-6 or not sl:
                continue
            new = {t: 0.0 for t in sl}
            if e / (len(sl) * dt) >= min_kw - 1e-6:
                for t in sl:
                    new[t] = e / (len(sl) * dt)
            else:
                k = max(1, min(len(sl), int(e / (min_kw * dt) + 1e-9)))
                if h + 1 < NH and energy[h + 1] > 1e-6:
                    use = sl[-k:]
                elif h > 0 and energy[h - 1] > 1e-6:
                    use = sl[:k]
                else:
                    i = min(range(len(sl) - k + 1), key=lambda i: sum(prices[t] for t in sl[i:i + k]))
                    use = sl[i:i + k]
                for t in use:
                    new[t] = e / (k * dt)
            extra = sum(prices[t] * (new[t] - plan[t]) for t in sl) * dt
            if extra < penalty_nok:
                for t in sl:
                    plan[t] = new[t]
        return plan

    @staticmethod
    def _ev_prefer_power(plan, prices, room_h, spp, p_nom, pref_kw, hi_kw, first: int = 0,
                         running: bool = False) -> list[float]:
        """2.24.0: charge in the optimal current range. A block with slots below ``pref_kw`` gives
        up its weakest edge slot and its energy goes to the block's other slots (up to ``hi_kw``,
        then the charger's power), as long as the hour room allows. Blocks only get shorter – no
        new pause. Where the hour room is too small the lower power stays: charging on slowly is
        better than stopping. 2.24.1: a running charge keeps the slot that starts now – cutting it
        paused the car for a quarter every hour (each hourly plan cut its first slot again)."""
        H = len(plan)
        if pref_kw <= 0 or H == 0:
            return plan
        dt = 1.0 / spp
        NH = (H + spp - 1) // spp
        room = list(room_h) if room_h is not None else [p_nom] * NH
        plan = list(plan)
        for a, b in EnergyPlanner.ev_blocks(plan, first):
            while b - a > 1:
                lows = [t for t in (a, b - 1) if plan[t] < pref_kw - 1e-6
                        and not (running and t == first)]
                if not lows:
                    break
                edge = min(lows, key=lambda t: (plan[t], -prices[t]))
                new = list(plan)
                energy = new[edge] * dt
                new[edge] = 0.0
                used = [0.0] * NH
                for t in range(H):
                    used[t // spp] += new[t] * dt
                rest = [t for t in range(a, b) if t != edge]
                for cap in (hi_kw, p_nom):
                    for t in sorted(rest, key=lambda t: (new[t] >= pref_kw - 1e-6, prices[t])):
                        if energy <= 1e-6:
                            break
                        add = min(energy / dt, max(0.0, cap - new[t]), max(0.0, (room[t // spp] - used[t // spp]) / dt))
                        if add > 1e-6:
                            new[t] += add
                            used[t // spp] += add * dt
                            energy -= add * dt
                if energy > 1e-6:
                    break
                plan = new
                a, b = (a + 1, b) if edge == a else (a, b - 1)
        return plan

    @staticmethod
    def _postprocess_switch(plan, p_nom, prices, now, dt: float = 1.0, room_h=None, spp: int = 1) -> list[float]:
        """Relays run whole slots: per day keep ceil(energy / slot energy) slots, highest LP share first.

        2.24.0: with ``room_h`` (energy per clock hour left for this relay) a whole slot is only
        placed where the hour allowance has room for it – rounding up never plans above the allowance."""
        H = len(plan)
        out = [0.0] * H
        room = list(room_h) if room_h is not None else None
        for bucket in EnergyPlanner._day_buckets(now, H, dt):
            energy = sum(plan[t] for t in bucket) * dt
            n_slots = int(math.ceil(energy / (p_nom * dt) - 0.05)) if energy > 0.05 * p_nom * dt else 0
            for t in sorted(bucket, key=lambda t: (-round(plan[t], 3), prices[t])):
                if n_slots <= 0:
                    break
                if room is not None:
                    h = t // spp
                    if h >= len(room) or room[h] < p_nom * dt - 1e-6:
                        continue
                    room[h] -= p_nom * dt
                out[t] = p_nom
                n_slots -= 1
        return out

    @staticmethod
    def _heating_setpoints(plan, req, temps, p_nom: float | None = None, spp: int = 1) -> list[float]:
        """Planned heat -> setpoint = predicted temperature (warm-up / pre-heat), else slot target.

        2.15.1: not capped at target + MAX_PREHEAT_C any more – a warm-up from eco to comfort
        needs the comfort temperature as setpoint, or an on/off thermostat never switches on.
        The planner's upper temperature bound keeps the predicted temperature sensible.

        2.26.0: full power for a higher target within WARMUP_LOOKAHEAD_H that the plan does not expect
        to reach: the setpoint is that target. The predicted temperature could lie at or below the
        room's temperature now, and the heater's own thermostat then never switched on."""
        look = int(WARMUP_LOOKAHEAD_H * spp)

        def warmup_target(t: int) -> float | None:
            if not p_nom or not plan[t] or plan[t] < 0.95 * p_nom:
                return None
            top = req[t]
            for j in range(t + 1, min(len(plan), t + look + 1)):
                top = max(top, req[j])
                if not plan[j] or plan[j] < 0.95 * p_nom:
                    break
            return top if top > req[t] and top > max(temps[t:min(len(plan), t + look + 1)]) + 0.25 else None

        out = []
        for t, p in enumerate(plan):
            target = req[t]
            if p and p > 0.05:
                sp = max(target, temps[t])
            else:
                sp = target
            out.append(round(sp * 2.0) / 2.0)
        # Smooth: a pre-heat block (setpoint above the target) becomes ONE step at the block's
        # highest value instead of a staircase of 0.5 °C changes – fewer commands to the device.
        t = 0
        while t < len(out):
            if out[t] > round(req[t] * 2.0) / 2.0 + 0.01:
                j = t
                while j < len(out) and out[j] > round(req[j] * 2.0) / 2.0 + 0.01:
                    j += 1
                top = max(out[t:j])
                for k in range(t, j):
                    out[k] = top
                t = j
            else:
                t += 1
        for t in range(len(out)):
            top = warmup_target(t)
            if top is not None:
                out[t] = max(out[t], round(top * 2.0) / 2.0)
        return out

    @staticmethod
    def _hotwater_setpoints(dev, plan, info, H) -> list[float]:
        nominal = float(dev.get("nominal_temp", 65.0))
        minimum = float(dev.get("min_temp", 50.0))
        leg = set(info["legionella"])
        out = []
        for t in range(H):
            if t in leg:
                out.append(max(nominal, float(dev.get("legionella_temp", HOTWATER_LEGIONELLA_C)) + 2.0))
            elif plan[t] > 0.05:
                out.append(nominal)
            else:
                out.append(minimum)
        return out

    # ------------------------------------------------------------------
    # Fallback (no solver / solver error)
    # ------------------------------------------------------------------
    def _solve_greedy_fallback(self, result: PlanResult, now, mode, prices, t_out, base, caps, phase_limit_a,
                               devices, away, spp, profile, ev_delay_penalty, past: int = 0, ev_blocks=(0.0, 0.0),
                               known_heat=None) -> None:
        """Deterministic cheapest-slots heuristic covering every device type."""
        H = len(prices)
        dt = 1.0 / spp
        NH = (H + spp - 1) // spp
        rem_h = [max(0.0, caps[h] - sum(base[t] * dt for t in range(h * spp, min(H, (h + 1) * spp)))) for h in range(NH)]
        rem_a = {ph: [phase_limit_a] * H for ph in ("L1", "L2", "L3")}
        order = sorted(range(H), key=lambda t: prices[t])
        # 2.30.1: heat each room already gets – every heater used to be planned for the whole heat loss
        given = {z: list(v) for z, v in (known_heat or {}).items()}
        devices = sorted(devices, key=lambda d: 0 if d.get("floor_in_room") else 1)

        def place(dev, plan, slots, energy, min_kw=0.0):
            p_nom = float(dev.get("nominal_power_kw", 1.0))
            p1, p2 = phase_pair_conductors(dev.get("phase_pair", PhasePair.L1_L2))
            for t in slots:
                if energy <= 1e-3:
                    break
                phase_kw = min(rem_a[p1][t], rem_a[p2][t]) / AMPS_PER_KW
                alloc = min(p_nom - plan[t], rem_h[t // spp] / dt, phase_kw, energy / dt)
                if alloc < max(min_kw, 0.01):
                    continue
                plan[t] += alloc
                rem_h[t // spp] -= alloc * dt
                rem_a[p1][t] -= alloc * AMPS_PER_KW
                rem_a[p2][t] -= alloc * AMPS_PER_KW
                energy -= alloc * dt
            return energy

        for dev in devices:
            eid = dev["entry_id"]
            dtype = DeviceType(dev["device_type"])
            p_nom = float(dev.get("nominal_power_kw", 1.0))
            plan = [0.0] * H
            if dtype == DeviceType.EV_CHARGER and dev.get("connected"):
                dl = self._deadline_index(now, dev.get("finish_by"), H, dt)
                loss = ev_loss_shares(dev, t_out, H, dt)
                f = 1.0 - (sum(loss[:dl]) / max(1, dl))
                ok = ev_allowed(dev, H, spp)
                left = place(dev, plan, [t for t in order if past <= t < dl and ok[t] and not (result.ev_preheat.get(eid) or [0.0] * H)[t]], float(dev.get("energy_needed_kwh", 0.0)) / max(0.4, f),
                             float(dev.get("min_power_kw", 1.38)))
                result.unmet[eid] = round(left * f, 3)
            elif dtype == DeviceType.SWITCH:
                mask = self._hourly_series(dev.get("schedule_mask_72h"), H, spp, True)
                for bucket in self._day_buckets(now, H, dt):
                    elig = [t for t in order if t in bucket and mask[t] and not away[t]]
                    place(dev, plan, elig, float(dev.get("runtime_hours", 0.0)) * p_nom)
                plan = self._postprocess_switch(plan, p_nom, prices, now, dt)
            elif dtype == DeviceType.CLIMATE_HOTWATER:
                quota = float(dev.get("daily_quota_hours", 3.0)) * p_nom
                for bucket in self._day_buckets(now, H, dt):
                    place(dev, plan, [t for t in order if t in bucket], quota)
                result.legionella_slots[eid] = []
                result.setpoints[eid] = self._hotwater_setpoints(dev, plan, {"legionella": []}, H)
            elif dtype == DeviceType.CLIMATE_HEATING:
                alpha = float(dev.get("alpha", 1.5))
                hpk = self.heat_series(dev, t_out, H)
                beta = float(dev.get("beta", 0.05))
                t_ref = self._ref_series([dev], t_out, H)
                req, _starts, _arr = self._heating_targets(dev, away, t_out, H, spp)
                got = given.setdefault(str(dev.get("zone_id") or eid), [0.0] * H)
                hold = self._floor_hold(dev, req, [float(dev.get("current_temp", 20.0))] * H, t_out, dt)[0] \
                    if dev.get("floor_in_room") else None
                for t in range(H):
                    need = hold[t] if hold is not None else \
                        max(0.0, beta * (req[t] - t_ref[t]) / max(alpha, 1e-3) - got[t]) / max(hpk[t], 1e-3)
                    plan[t] = min(p_nom, need, rem_h[t // spp] / dt)
                    rem_h[t // spp] -= plan[t] * dt
                    got[t] += plan[t] * hpk[t]
                result.setpoints[eid] = [round(r * 2) / 2 for r in req]
                result.targets[eid] = [round(r, 2) for r in req]
            result.plans[eid] = [round(v, 3) for v in plan]
