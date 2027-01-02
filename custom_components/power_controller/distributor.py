"""Real-time Power Distributor, Lending Engine, Feed-Forward EV & PI Heat Pump Governor."""
from __future__ import annotations

from dataclasses import dataclass
from .const import (
    LEND_MARGIN_FRACTION,
    LEND_MARGIN_KW,
    DeviceAllocation,
    DeviceType,
    DistStatus,
    PhasePair,
    it_phase_amps_to_power_kw,
    phase_pair_conductors,
    power_kw_to_it_phase_amps,
)
from .overload import STATE_ACCEPTING, STATE_LIMITING


PI_OFFSET_HYSTERESIS_C = 0.75
PHASES = ("L1", "L2", "L3")
# 2.30.3: a heater / switch that draws at least this share of its nominal power is running
RUNNING_ON_OFF = 0.15             # below it an on/off device counts as idle (the same limit as for lending)
RUNNING_STEPLESS = 0.05
PHASE_TOLERANCE_A = 0.1           # rounding of the measured current and of the limit


@dataclass
class _PIZoneState:
    integral: float = 0.0
    last_out: float | None = None     # setpoint currently held (hysteresis)


def lendable_kw(grant_kw: float, live_kw: float, modulating: bool) -> float:
    """How much of a heater's grant may be lent to other devices right now.

    * on/off heater: all of it while its own thermostat has switched it off (live < 15 %),
      otherwise nothing – it can only run at full power.
    * stepless heater: the unused part (grant − live) minus a safety margin, so a heat pump
      using 0.6 of 1.5 kW lends ~0.7 kW and keeps room to modulate up a little.
    The lender always keeps its grant; when it needs more the next 10-s cycle shrinks the loan.
    """
    grant_kw, live_kw = max(0.0, float(grant_kw)), max(0.0, float(live_kw))
    if not modulating:
        return grant_kw if live_kw < 0.15 * grant_kw else 0.0
    margin = max(LEND_MARGIN_KW, LEND_MARGIN_FRACTION * grant_kw)
    free = grant_kw - live_kw - margin
    return round(free, 3) if free > 0.05 else 0.0


class PowerDistributor:
    """Distributes power by priority, lends idle capacity, and regulates EV & heat pumps."""

    def __init__(
        self,
        ev_ramp_up_step_a: float = 2.0,
        ev_safety_margin_a: float = 1.0,
        pi_kp: float = 1.2,
        pi_ki: float = 0.002,
    ) -> None:
        self.ev_ramp_up_step_a = float(ev_ramp_up_step_a)
        self.ev_safety_margin_a = float(ev_safety_margin_a)      # kept free on each phase before something starts
        self.pi_kp = float(pi_kp)
        self.pi_ki = float(pi_ki)
        self._pi_states: dict[str, _PIZoneState] = {}
        # 2.30.3: the controlled devices' current while the phase was OK: (all of them, the on/off ones)
        self._calm_phase_a: dict[str, tuple[float, float]] = {}
        self._oa_state: dict[str, str] = {}
        self._own_overload: set[str] = set()          # tolerated phases where the controlled devices made (part of) it
        # diagnostics for the dashboards
        self.pi_diag: dict[str, dict] = {}
        self.last_edges: list[dict] = []        # lending: {"from", "to", "kw"} ("from": None = free headroom)
        self.last_summary: dict = {}
        self.last_ev_limit: str | None = None   # 2.24.0: "phase" / "allowance" / "grant" – what set the last EV current

    def distribute(
        self,
        devices: list[dict],
        tariff_limit_now_kw: float,
        phase_limits_a: dict[str, float],
        grid_phase_currents_a: dict[str, float],
        uncontrolled_kw: float = 0.0,
        oa_state: dict[str, str] | None = None,
        rated_a: dict[str, float] | None = None,
    ) -> dict[str, DeviceAllocation]:
        """Allocate instantaneous power budget across committed devices with unused-power lending.

        2.26.0: ``uncontrolled_kw`` is what the rest of the house draws now (devices that are not
        controlled and the baseload). It comes out of the hour budget first: a washing machine and a
        dishwasher leave less for the heaters, which then wait instead of running on top of them. The
        EV grant is not reduced by it here – compute_ev_feedforward_amps already takes the measured
        house load off the EV's current.

        2.30.3: a heater or switch that is RUNNING needs room on the phases for what it draws, no more: the
        margin (``ev_safety_margin_a``) is only kept before something starts. ``oa_state`` (ok / accepting /
        limiting per phase, see overload.py) and ``rated_a``: while an overload is tolerated the running devices
        (an EV charger too) keep their place, and nothing starts there. Not when the controlled devices have
        made the overload themselves since the phase was last OK (a lender that needs its power back): that is
        corrected at once, lowest priority first, as before."""
        allocations: dict[str, DeviceAllocation] = {}
        committed: list[dict] = []

        for dev in devices:
            eid = dev["entry_id"]
            if not dev.get("committed", False):
                allocations[eid] = DeviceAllocation(
                    entry_id=eid,
                    allowed_kw=0.0,
                    allowed_amps=0.0,
                    status=DistStatus.UNCOMMITTED,
                )
            else:
                committed.append(dev)

        # Sort by priority_now (and a car preheating now, 2.28.0) first, then distribution priority ascending
        ordered = sorted(
            committed,
            key=lambda d: (0 if d.get("priority_now") or d.get("preheat") else 1, int(d.get("dist_priority", 5))),
        )

        # Estimate uncontrolled non-committed house load on each phase
        committed_phase_a = {"L1": 0.0, "L2": 0.0, "L3": 0.0}
        on_off_phase_a = {"L1": 0.0, "L2": 0.0, "L3": 0.0}
        committed_live_kw = 0.0
        for dev in ordered:
            live_kw = max(0.0, float(dev.get("live_power_kw", 0.0)))
            committed_live_kw += live_kw
            p1, p2 = phase_pair_conductors(dev.get("phase_pair", PhasePair.L1_L2))
            a = power_kw_to_it_phase_amps(live_kw)
            committed_phase_a[p1] += a
            committed_phase_a[p2] += a
            if not self._modulating(dev, DeviceType(dev["device_type"])):
                on_off_phase_a[p1] += a
                on_off_phase_a[p2] += a

        uncontrolled_phase_a = {
            ph: max(0.0, float(grid_phase_currents_a.get(ph, 0.0)) - committed_phase_a[ph])
            for ph in PHASES
        }
        margin_a = self.ev_safety_margin_a
        self._oa_state = oa_state = dict(oa_state or {})
        self._own_overload = set()
        tolerated = {ph for ph in PHASES if oa_state.get(ph) == STATE_ACCEPTING}
        limits = {ph: float(phase_limits_a.get(ph, 63.0)) for ph in PHASES}
        for ph in PHASES:
            now_a = (committed_phase_a[ph], on_off_phase_a[ph])
            if ph not in tolerated:
                self._calm_phase_a[ph] = now_a
                continue
            own, own_on_off = (a - b for a, b in zip(now_a, self._calm_phase_a.get(ph, now_a)))
            rated = float((rated_a or {}).get(ph, 0.0))
            if own > margin_a and limits[ph] - own <= rated:      # no overload without what they have added
                limits[ph] = rated
            elif own_on_off > margin_a:                           # one of them has come on in the meantime
                limits[ph] = max(rated, limits[ph] - own_on_off)
            else:                                                 # a heat pump that rises a little is tolerated too
                continue
            self._own_overload.add(ph)
        # powers are turned into current at 230 V: when they add up to a little more than the phase really
        # carries, the devices need that much less (not further down: without a current sensor it reads 0)
        scale = {ph: max(0.9, min(1.0, float(grid_phase_currents_a.get(ph, 0.0)) / committed_phase_a[ph]))
                 if committed_phase_a[ph] > 0.0 else 1.0 for ph in PHASES}
        avail_phase_a = {ph: max(0.0, limits[ph] - uncontrolled_phase_a[ph]) for ph in PHASES}
        avail_tariff_kw = max(0.0, float(tariff_limit_now_kw))

        budget_in = avail_tariff_kw
        uncontrolled_kw = max(0.0, float(uncontrolled_kw))
        taken_kw = min(avail_tariff_kw, uncontrolled_kw)      # the part of the budget the house uses itself
        avail_tariff_kw -= taken_kw
        lenders: list[list] = []   # [entry_id, remaining_kw] in priority order
        edges: list[dict] = []
        # Pass 1: reservations for devices the plan wants running now (or Priority Now)
        lent_pool_kw = 0.0
        lent_pool_a = {"L1": 0.0, "L2": 0.0, "L3": 0.0}
        unused_a = {"L1": 0.0, "L2": 0.0, "L3": 0.0}      # kept for a stepless heater to rise; a running device may use it
        waiting: list[dict] = []
        running = {dev["entry_id"]: a for dev in ordered if (a := self._running_a(dev, scale)) is not None}

        def fits(eid: str, pool: dict[str, float], extra: dict[str, float] | None = None) -> bool:
            """A running device: is there room for what it draws?"""
            return eid in running and all(a <= pool[ph] + (extra[ph] if extra else 0.0) + PHASE_TOLERANCE_A
                                          for ph, a in running[eid].items())

        # while an overload is tolerated: the running devices on that phase get their place first
        kept: set[str] = set()
        for dev in ordered:
            eid = dev["entry_id"]
            pair = phase_pair_conductors(dev.get("phase_pair", PhasePair.L1_L2))
            held = self.tolerates(pair) if DeviceType(dev["device_type"]) == DeviceType.EV_CHARGER \
                else tolerated.intersection(pair) and all(oa_state.get(ph) != STATE_LIMITING for ph in pair)
            if self._wants_power(dev) and held and fits(eid, avail_phase_a):
                kept.add(eid)
                for ph, a in running[eid].items():
                    avail_phase_a[ph] -= a

        for dev in ordered:
            eid = dev["entry_id"]
            dtype = DeviceType(dev["device_type"])
            p_nom = float(dev.get("nominal_power_kw", 1.0))
            planned_kw = float(dev.get("planned_kw", 0.0))
            live_kw = max(0.0, float(dev.get("live_power_kw", 0.0)))
            p1, p2 = phase_pair_conductors(dev.get("phase_pair", PhasePair.L1_L2))

            if not self._wants_power(dev):
                waiting.append(dev)
                continue

            min_kw = self._min_kw(dev, dtype, p_nom)
            modulating = self._modulating(dev, dtype)
            want_kw = p_nom if (not modulating or dev.get("priority_now")) else max(min_kw, min(p_nom, planned_kw))
            phase_headroom_kw = it_phase_amps_to_power_kw(max(0.0, min(avail_phase_a[p1], avail_phase_a[p2]) - margin_a))
            if eid not in running and tolerated.intersection((p1, p2)):
                phase_headroom_kw = 0.0               # nothing starts on a phase with an overload
            elif eid in kept and dtype == DeviceType.EV_CHARGER:
                phase_headroom_kw = p_nom             # compute_ev_feedforward_amps holds its current
            elif eid in kept or (dtype != DeviceType.EV_CHARGER and fits(eid, avail_phase_a)):
                phase_headroom_kw = max(phase_headroom_kw, live_kw if modulating else p_nom, min_kw)
            by_rate = self._by_rate(dev, dtype)
            budget_kw = avail_tariff_kw + (taken_kw if dtype == DeviceType.EV_CHARGER else 0.0)
            # on/off heater: the budget must hold its planned energy rate, the phases its full power
            tariff_need = min(want_kw, planned_kw) if by_rate else want_kw
            max_grant_kw = min(want_kw, phase_headroom_kw) if budget_kw >= tariff_need - 1e-6 \
                else min(want_kw, budget_kw, phase_headroom_kw)

            if max_grant_kw >= min_kw:
                grant_kw = max_grant_kw if modulating else p_nom
                grant_a = power_kw_to_it_phase_amps(grant_kw)
                # 2.15.0: an on/off heater gets full power while its own thermostat has it on (the
                # phases must carry it), but over the hour it only uses its PLANNED energy – the
                # thermostat cycles. The hour's energy budget is charged with that, not with p_nom.
                avail_tariff_kw = max(0.0, avail_tariff_kw - (min(grant_kw, planned_kw) if by_rate else grant_kw))
                self._take(avail_phase_a, dev, grant_a, running.get(eid), kept)

                # Lending: the unused part of the reservation (on/off: all of it while idle;
                # stepless: grant − live − margin). EV chargers do not lend (they ramp), and a paused
                # program that is about to go on (2.31.0) needs its place the moment it does.
                lend = 0.0 if dtype in (DeviceType.EV_CHARGER, DeviceType.APPLIANCE) \
                    else lendable_kw(grant_kw, live_kw, modulating)
                if by_rate:
                    lend = min(lend, min(grant_kw, planned_kw))   # never lend more than it took from the budget
                if lend > 0.0:
                    lend_a = power_kw_to_it_phase_amps(lend)
                    lenders.append([eid, lend, lend])
                    lent_pool_kw += lend
                    if eid not in kept:
                        lent_pool_a[p1] += lend_a
                        lent_pool_a[p2] += lend_a
                if modulating and dtype != DeviceType.EV_CHARGER and eid not in kept:
                    rest_a = max(0.0, grant_a - power_kw_to_it_phase_amps(live_kw + lend))
                    unused_a[p1] += rest_a
                    unused_a[p2] += rest_a
                # "Redistributing" = the whole reservation is idle; partial lenders stay "Prioritized"
                status = DistStatus.REDISTRIBUTING if lend >= 0.85 * grant_kw else DistStatus.PRIORITIZED
                allocations[eid] = DeviceAllocation(
                    entry_id=eid,
                    allowed_kw=round(grant_kw, 3),
                    allowed_amps=round(grant_a, 2),
                    status=status,
                    is_lent_capacity=status == DistStatus.REDISTRIBUTING,
                )
            else:
                # planned but no room right now -> first in line for lent capacity
                waiting.insert(0, {**dev, "_was_planned": True})

        # Pass 2: lend free headroom + idle reservations ONLY to loads that need it:
        # planned-but-blocked loads first, then loads flagged with an explicit opportunistic need
        # (e.g. EV behind its deadline). Unplanned heaters do NOT get power just because
        # there is room – that would undo the cost optimisation.
        free_after_pass1 = avail_tariff_kw
        total_kw = avail_tariff_kw + lent_pool_kw
        total_a = {ph: avail_phase_a[ph] + lent_pool_a[ph] for ph in ("L1", "L2", "L3")}
        waiting.sort(key=lambda d: (0 if d.get("_was_planned") else 1,
                                    0 if d.get("priority_now") or d.get("preheat") else 1, int(d.get("dist_priority", 5))))
        for dev in waiting:
            eid = dev["entry_id"]
            dtype = DeviceType(dev["device_type"])
            p_nom = float(dev.get("nominal_power_kw", 1.0))
            p1, p2 = phase_pair_conductors(dev.get("phase_pair", PhasePair.L1_L2))
            min_kw = self._min_kw(dev, dtype, p_nom)
            eligible = dev.get("_was_planned") or bool(dev.get("opportunistic_need", False))
            room_kw = total_kw + (taken_kw if dtype == DeviceType.EV_CHARGER else 0.0)
            phase_kw = it_phase_amps_to_power_kw(max(0.0, min(total_a[p1], total_a[p2]) - margin_a))
            if dtype == DeviceType.APPLIANCE and eid not in running:
                # 2.31.0: a paused program does not go on with what an idle heater lends out: that is taken back soon
                room_kw = min(room_kw, free_after_pass1)
                phase_kw = it_phase_amps_to_power_kw(max(0.0, min(total_a[ph] - lent_pool_a[ph] for ph in (p1, p2)) - margin_a))
            if eid not in running and tolerated.intersection((p1, p2)):
                phase_kw = 0.0
            elif eid in kept and dtype == DeviceType.EV_CHARGER:
                phase_kw = p_nom
            elif eid in kept or (dtype != DeviceType.EV_CHARGER and fits(eid, total_a, unused_a)):
                phase_kw = max(phase_kw, float(dev.get("live_power_kw", 0.0)) if self._modulating(dev, dtype) else p_nom, min_kw)
            headroom_kw = min(p_nom, room_kw, phase_kw)
            if eligible and headroom_kw >= min_kw:
                grant_kw = headroom_kw if self._modulating(dev, dtype) else p_nom
                grant_a = power_kw_to_it_phase_amps(grant_kw)
                # attribute the grant: free headroom first, then idle reservations (lending)
                need = grant_kw
                take = min(need, max(0.0, free_after_pass1))
                if take > 1e-3:
                    edges.append({"from": None, "to": eid, "kw": round(take, 3)})
                    free_after_pass1 -= take
                    need -= take
                for lender in lenders:
                    if need <= 1e-3:
                        break
                    take = min(need, lender[1])
                    if take > 1e-3:
                        edges.append({"from": lender[0], "to": eid, "kw": round(take, 3)})
                        lender[1] -= take
                        need -= take
                total_kw = max(0.0, total_kw - grant_kw)
                self._take(total_a, dev, grant_a, running.get(eid), kept)
                allocations[eid] = DeviceAllocation(
                    entry_id=eid,
                    allowed_kw=round(grant_kw, 3),
                    allowed_amps=round(grant_a, 2),
                    status=DistStatus.PRIORITIZED,
                    is_lent_capacity=True,
                )
            else:
                allocations[eid] = DeviceAllocation(
                    entry_id=eid,
                    allowed_kw=0.0,
                    allowed_amps=0.0,
                    status=DistStatus.HOLD,
                    reason="blocked" if dev.get("_was_planned") else "not planned",
                )

        # 2.24.0: a charging EV below its optimal current gets the room nobody else uses, up to the
        # optimal current (a low current loses a large share to battery heating). Never above the
        # hour budget or the phases.
        for dev in ordered:
            eid = dev["entry_id"]
            al = allocations.get(eid)
            opt_kw = float(dev.get("opt_min_kw", 0.0) or 0.0)
            if (al is None or DeviceType(dev["device_type"]) != DeviceType.EV_CHARGER
                    or al.allowed_kw <= 0.0 or al.allowed_kw >= opt_kw - 1e-3):
                continue
            p1, p2 = phase_pair_conductors(dev.get("phase_pair", PhasePair.L1_L2))
            extra = min(opt_kw - al.allowed_kw, max(0.0, total_kw + taken_kw),
                        it_phase_amps_to_power_kw(max(0.0, min(total_a[p1], total_a[p2]) - margin_a)),
                        float(dev.get("nominal_power_kw", opt_kw)) - al.allowed_kw)
            if extra > 0.05:
                ea = power_kw_to_it_phase_amps(extra)
                total_kw = max(0.0, total_kw - extra)
                total_a[p1] -= ea
                total_a[p2] -= ea
                al.allowed_kw = round(al.allowed_kw + extra, 3)
                al.allowed_amps = round(power_kw_to_it_phase_amps(al.allowed_kw), 2)

        # actual amount lent per lender (only what borrowers really took)
        for lender in lenders:
            taken = round(lender[2] - lender[1], 3)
            if lender[0] in allocations:
                allocations[lender[0]].lent_kw = max(0.0, taken)
        self.last_edges = edges
        self.last_summary = {
            "budget_kw": round(budget_in, 3),
            "uncontrolled_kw": round(uncontrolled_kw, 3),
            "reserved_kw": round(sum(a.allowed_kw for a in allocations.values()), 3),
            "lent_kw": round(sum(e["kw"] for e in edges if e["from"]), 3),
            "unused_kw": round(max(0.0, total_kw), 3),
            "uncontrolled_phase_a": {k: round(v, 2) for k, v in uncontrolled_phase_a.items()},
            "committed_live_kw": round(committed_live_kw, 3),
        }
        return allocations

    @staticmethod
    def _wants_power(dev: dict) -> bool:
        return bool(dev.get("priority_now", False)) or float(dev.get("planned_kw", 0.0)) > 0.05

    def tolerates(self, phases: tuple[str, str]) -> bool:
        """An overload that other loads made is tolerated on (one of) these phases now: an EV charger there
        keeps its current. Not when the other phase is being brought down."""
        return (any(self._oa_state.get(ph) == STATE_ACCEPTING for ph in phases)
                and not any(self._oa_state.get(ph) == STATE_LIMITING or ph in self._own_overload for ph in phases))

    def over(self, phases: tuple[str, str]) -> bool:
        """One of these phases is being brought down now (2.31.0): what has to go there goes at once."""
        return any(self._oa_state.get(ph) == STATE_LIMITING or ph in self._own_overload for ph in phases)

    def _running_a(self, dev: dict, scale: dict[str, float]) -> dict[str, float] | None:
        """The current per phase of a device that is running, else None."""
        dtype = DeviceType(dev["device_type"])
        live_kw = max(0.0, float(dev.get("live_power_kw", 0.0)))
        share = RUNNING_STEPLESS if self._modulating(dev, dtype) else RUNNING_ON_OFF
        if live_kw <= 0.0 or live_kw < share * float(dev.get("nominal_power_kw", 1.0)):
            return None
        return {ph: power_kw_to_it_phase_amps(live_kw) * scale[ph]
                for ph in phase_pair_conductors(dev.get("phase_pair", PhasePair.L1_L2))}

    def _take(self, pool: dict[str, float], dev: dict, grant_a: float, running_a: dict[str, float] | None,
              kept: set[str]) -> None:
        """Take a granted device's current out of the phases: a running on/off device needs what it draws, others
        what they were granted. A kept one has its place already."""
        if dev["entry_id"] in kept:
            return
        modulating = self._modulating(dev, DeviceType(dev["device_type"]))
        for ph in phase_pair_conductors(dev.get("phase_pair", PhasePair.L1_L2)):
            pool[ph] -= grant_a if modulating or running_a is None else running_a[ph]

    @staticmethod
    def _modulating(dev: dict, dtype: DeviceType) -> bool:
        """EV chargers and stepless heaters can run at part load; on/off devices cannot."""
        return dtype == DeviceType.EV_CHARGER or (
            dtype == DeviceType.CLIMATE_HEATING and dev.get("heater_kind") == "stepless")

    def _by_rate(self, dev: dict, dtype: DeviceType) -> bool:
        """An on/off heater and a household program (2.31.0) use full power only part of the hour: the hour's energy
        is charged with their planned rate."""
        return (dtype in (DeviceType.CLIMATE_HEATING, DeviceType.APPLIANCE) and not self._modulating(dev, dtype)
                and not dev.get("priority_now"))

    @staticmethod
    def _min_kw(dev: dict, dtype: DeviceType, p_nom: float) -> float:
        if dtype == DeviceType.EV_CHARGER:
            return it_phase_amps_to_power_kw(float(dev.get("min_current_a", 6.0)))
        if dtype == DeviceType.CLIMATE_HEATING and dev.get("heater_kind") == "stepless":
            return 0.25 * p_nom          # a modulating heat pump can run at part load
        return p_nom

    def compute_ev_feedforward_amps(
        self,
        prev_target_a: int,
        ev_live_power_kw: float,
        ev_phase_pair: PhasePair | str,
        grid_phase_currents_a: dict[str, float],
        phase_limits_a: dict[str, float],
        tariff_limit_now_kw: float,
        house_non_ev_kw: float,
        min_ev_a: int = 6,
        max_ev_a: int = 32,
        ramp: bool = True,
        resume_margin_a: int = 0,
        hold_a: int = 0,
    ) -> int:
        """Direct feed-forward EV current calculation with instant drop and slewed upward ramp.

        ``hold_a`` (2.30.3): the phases do not take the current below this – the present current while an
        overload is tolerated. The hour budget and the grant still do."""
        ev_amps_now = power_kw_to_it_phase_amps(ev_live_power_kw)
        p1, p2 = phase_pair_conductors(ev_phase_pair)

        house_p1 = max(0.0, float(grid_phase_currents_a.get(p1, 0.0)) - ev_amps_now)
        house_p2 = max(0.0, float(grid_phase_currents_a.get(p2, 0.0)) - ev_amps_now)

        safe_a_p1 = float(phase_limits_a.get(p1, 32.0)) - house_p1 - self.ev_safety_margin_a
        safe_a_p2 = float(phase_limits_a.get(p2, 32.0)) - house_p2 - self.ev_safety_margin_a
        phase_safe_a = max(min(safe_a_p1, safe_a_p2), float(hold_a))

        tariff_rem_kw = max(0.0, float(tariff_limit_now_kw) - max(0.0, float(house_non_ev_kw)))
        tariff_safe_a = power_kw_to_it_phase_amps(tariff_rem_kw)

        raw_target_a = min(float(max_ev_a), phase_safe_a, tariff_safe_a)
        self.last_ev_limit = ("phase" if phase_safe_a <= min(float(max_ev_a), tariff_safe_a)
                              else "allowance" if tariff_safe_a < float(max_ev_a) else "grant")
        if raw_target_a < float(min_ev_a):
            return 0
        # 2.24.0: from a pause, only resume when there is some margin above the minimum (never more
        # than the grant itself) – otherwise the next small load pauses it again
        if prev_target_a < min_ev_a and resume_margin_a > 0 \
                and raw_target_a < min(float(max_ev_a), float(min_ev_a + resume_margin_a)):
            return 0

        target_int = int(raw_target_a)
        if target_int < prev_target_a or not ramp:
            # Immediate drop on overload / appliance startup (or no ramp: command patience
            # already limits how often the current changes)
            return target_int
        if prev_target_a < min_ev_a:
            # (re)start: begin at the minimum current at least – never 0 + step (e.g. 2 A),
            # which is below what the charger/car accepts
            return max(min_ev_a, min(target_int, min_ev_a + int(round(self.ev_ramp_up_step_a))))
        # Asymmetric upward slew rate
        max_step = max(1, int(round(self.ev_ramp_up_step_a)))
        return min(target_int, int(prev_target_a) + max_step)

    def compute_heatpump_governor_setpoint(
        self,
        zone_id: str,
        target_temp: float,
        external_room_temp: float,
        dt_seconds: float,
    ) -> float:
        """Clamped PI setpoint offset controller quantized to 0.5 C steps."""
        state = self._pi_states.setdefault(zone_id, _PIZoneState())
        error = float(target_temp) - float(external_room_temp)

        p_term = self.pi_kp * error
        candidate_i = state.integral + self.pi_ki * error * max(0.0, float(dt_seconds))
        raw_offset = p_term + candidate_i

        # Anti-windup clamping within [-2.0 C, +4.0 C]
        clamped_offset = max(-2.0, min(4.0, raw_offset))
        if -2.0 < raw_offset < 4.0:
            state.integral = candidate_i

        # Hysteresis on the offset: the offset is held in 0.5 °C steps and only moves when the
        # PI output has drifted ≥ 0.75 °C away from the held value. Without this the 0.5 °C
        # rounding flips back and forth every 10 s around a step boundary. Changes of the
        # target itself pass straight through.
        held = state.last_out
        if held is None or abs(clamped_offset - held) >= PI_OFFSET_HYSTERESIS_C:
            held = round(clamped_offset * 2.0) / 2.0
            state.last_out = held
        cmd_temp = float(target_temp) + held
        out = round(cmd_temp * 2.0) / 2.0
        self.pi_diag[zone_id] = {
            "room_temp": round(float(external_room_temp), 2), "target_temp": round(float(target_temp), 2),
            "error": round(error, 3), "p_term": round(p_term, 3), "i_term": round(state.integral, 3),
            "offset_raw": round(raw_offset, 3), "offset": round(clamped_offset, 3), "offset_held": held,
            "saturated": not (-2.0 < raw_offset < 4.0), "setpoint_out": out,
            "kp": self.pi_kp, "ki": self.pi_ki,
        }
        return out
