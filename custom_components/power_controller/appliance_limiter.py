"""The limiters may pause a running program and let it go on again (2.31.0), in the order of the distribution priority.

A mixin for the coordinator, without Home Assistant imports. It only works for a machine the user has set to Committed and
that can be paused and resumed from Home Assistant. Starting a program is still up to the user.

The distributor decides: a program that runs is given to it as an on/off device. When the power does not reach down to its
priority the program is paused, and it goes on when there is room for it again. ``ApplianceModel.hold`` is the limiter's pause:

  pausing -> paused -> resuming -> (no hold)         lost: the machine did not pause; not tried again for a while

A program that the user paused is never resumed, and one that the user resumed is not paused again (``ApplianceModel.leave``).

Without a power sensor the machine's real power is hidden in the load of the house. ``_limiter_trial`` then asks what would happen if
the machine used its nominal power, so that it still goes before a device with a higher priority, and the grid meter tells
afterwards whether the pause gave anything."""
from __future__ import annotations

import copy
from datetime import datetime, timedelta
import logging
from typing import Any

from .appliance_control import PLATFORM_LT, Control
from .appliance_model import ApplianceModel, norm
from .const import DeviceType, DistStatus, phase_pair_conductors
from .overload import STATE_ACCEPTING

_LOGGER = logging.getLogger(__name__)

PAUSE_AFTER_S = 60          # no room for this long before a pause (at once when a limit is being broken)
PAUSE_MIN_S = 300           # a pause lasts at least this long
RUN_MIN_S = 600             # and the program then runs this long, unless a limit is being broken
CONFIRM_S = 90              # the machine must show the pause / that it runs within this time
LATE_S = 300                # a pause that shows up later than that, up to this, is still ours
LOST_S = 900                # the machine did not pause: wait this long before the next try
RETRY_S = 120               # between two tries to resume
CHECK_S = 20                # no power sensor: look at the grid meter this long after the machine has paused
KEEP_S = 60                 # devices with a higher priority keep running this long while the machine is being paused
USELESS_S = 1800            # the pause gave nothing: wait this long before the next try
STUCK_S = 300               # cannot be resumed for this long: tell the user
DOOR_S = 600                # the door was opened while it was paused, and nobody has started it again
MIN_SHARE = 0.2             # of the nominal power: pausing a machine that draws less gives nothing
MIN_KW = 0.1
RATE_FLOOR = 0.5            # the hour is charged with at least this share of what the machine draws
RATE_MARGIN = 1.15          # room for a little more than it needs before it goes on
LAST_MIN = 55               # no pause for the hour's energy in its last minutes, unless it is being broken, and no end of one
# phases where a washer draws little (used without a power sensor)
LOW_PHASES = ("rinse", "rinsing", "spin", "spinning", "weightsensing", "delaywash", "cooling", "wrinkleprevent", "finish", "finished")
WHY = {"fuse": "no room on the main fuse", "hour": "no room in this hour's energy"}
NO_PAUSE = "Home Assistant has no pause button for this machine, so the limiter cannot pause it."


class ApplianceLimiter:
    """Needs from the coordinator what ApplianceActions needs, and: committed, dist_priority, distributor, allocations."""

    # ------------------------------------------------------------------ can it be paused?
    def appliance_can_pause(self, eid: str) -> bool:
        """It has a pause, and a way back: Home Connect makes the resume button when the machine is paused."""
        ctl = self.appliance_control(eid) if eid in self.device_entries else None
        return ctl is not None and "pause" in ctl.roles and (ctl.platform != PLATFORM_LT or "start" in ctl.roles)

    def _limiter_why_not(self, eid: str, ctl: Control, model: ApplianceModel, s_: dict, now: datetime) -> str | None:
        """Why the program cannot be paused now; None when it can."""
        if s_["state_class"] != "running" or s_["paused"]:
            return "No program is running."
        if model.leave:
            return "You resumed this program, so it is not paused again."
        if s_["offline"] or (why := self._appl_blocked(ctl)) is not None:
            return why if not s_["offline"] else "No contact with the machine."
        if s_["attention"]:
            return "The machine needs you."
        if eid in self._appl_busy:
            return "A command is being sent."
        if self.safe_mode_active:
            return "There is no contact with the grid meter."
        if not self._appl_button(ctl, "pause") or (ctl.platform == PLATFORM_LT and not self._appl_button(ctl, "resume")):
            return "The machine does not offer a pause now."
        if s_["remaining_h"] is not None and s_["remaining_h"] < 0.1:
            return "It is almost done."
        kw, source = self.device_power(eid)
        low = kw < max(MIN_KW, MIN_SHARE * self.device_nominal_kw(self.device_cfg(eid))) if source == "measured" \
            else norm(s_["phase"]) in LOW_PHASES
        return "It uses little power." if low else None

    # ------------------------------------------------------------------ for the distributor
    def _limiter_rate(self, model: ApplianceModel, s_: dict, kw: float, now: datetime) -> float:
        """What a program that draws ``kw`` needs from the hour: a wash heats for some minutes and then draws little. Only when
        its runs have been measured, otherwise the whole power."""
        st = model.stats(s_["program"])
        if not (st.runs and st.profile) or st.kwh_guess:
            return kw
        rest_h = max(1 / 60, 1.0 - (now.minute * 60 + now.second) / 3600)
        rest = model.expected_load(now, now, 1, rest_h, "running", s_["program"], None, s_["remaining_h"], s_["progress"])[0]
        return min(kw, max(RATE_FLOOR * kw, rest))

    def _limiter_input(self, eid: str, now: datetime) -> dict[str, Any]:
        """The machine as the distributor shall see it. Not committed = a load of the house that nothing can be done about."""
        self._appl_rate.pop(eid, None)
        out: dict[str, Any] = {"committed": False, "priority_now": False}
        model, ctl = self.appliances.get(eid), self.appliance_control(eid)
        if not self.committed.get(eid) or model is None or ctl is None or not self.appliance_can_pause(eid):
            return out
        s_, hold, live = self.appliance_status(eid, now), model.hold, self.get_device_live_power_kw(eid)
        if s_["offline"]:
            return out
        if hold and hold["state"] in ("paused", "resuming"):
            kw = float(hold["kw"])
            rate = min(kw, RATE_MARGIN * self._limiter_rate(model, s_, kw, now))
        elif (hold and hold["state"] == "pausing") or (not hold and self._limiter_why_not(eid, ctl, model, s_, now) is None):
            kw = max(live, MIN_KW)
            rate = self._limiter_rate(model, s_, kw, now)
        else:
            return out
        self._appl_rate[eid] = rate
        return {"committed": True, "priority_now": False, "nominal_power_kw": kw, "planned_kw": rate}

    def _limiter_trial(self, inputs: list[dict], allocations: dict, now: datetime, budget_kw: float, phase_limits: dict[str, float],
                       oa_state: dict[str, str], rated_a: dict[str, float]) -> dict:
        """Machines without a power sensor: would a device with a higher priority get more if the program were paused? Then the
        program goes first, and a device that runs keeps running meanwhile. One that waits does not start until the grid
        meter shows the room."""
        live = {x["entry_id"]: x["live_power_kw"] for x in inputs if x["committed"]}
        house = self._appl_house_kw = max(0.0, self.grid_power_kw - sum(live.values()))
        self._appl_est.clear()
        trial, young = {}, True
        for x in sorted(inputs, key=lambda x: -x["dist_priority"]):              # the lowest priority first
            eid = x["entry_id"]
            if x["device_type"] != DeviceType.APPLIANCE or not x["committed"] or self.device_power(eid)[1] == "measured":
                continue
            hold = self.appliances[eid].hold
            if hold and hold["state"] == "paused" and "before" in hold and "gain" not in hold:
                self._limiter_gain(eid, hold, self._appl_house_kw + live[eid], now)
            if hold and (hold["state"] == "resuming" or "est" not in hold or "gain" in hold):
                continue
            if any(oa_state.get(ph) == STATE_ACCEPTING for ph in phase_pair_conductors(x["phase_pair"])):
                continue                                                          # an overload that is tolerated
            est = hold["est"] if hold else min(self.device_nominal_kw(self.device_cfg(eid)), live[eid] + house)
            self._appl_est[eid], house = round(est, 3), max(0.0, house - max(0.0, est - live[eid]))
            young = young and (not hold or self._limiter_age(hold["sent"], now) <= KEEP_S)
            trial[eid] = est
        if not trial:
            return allocations
        hidden = sum(max(0.0, est - live[e]) for e, est in trial.items())
        what_if = copy.deepcopy(self.distributor).distribute(
            [{**x, "live_power_kw": trial[e], "nominal_power_kw": trial[e], "planned_kw": trial[e]} if (e := x["entry_id"]) in trial else x
             for x in inputs], budget_kw, phase_limits, self.phase_currents, uncontrolled_kw=max(0.0, self.uncontrolled_kw - hidden),
            oa_state=oa_state, rated_a=rated_a)
        blocked = [e for e in trial if what_if[e].reason == "blocked"]
        gets_more = [x for x in inputs if x["committed"] and x["entry_id"] not in trial
                     and what_if[x["entry_id"]].allowed_kw > allocations[x["entry_id"]].allowed_kw + 0.1]
        if not blocked or not gets_more:
            return allocations
        out = {**allocations, **{e: what_if[e] for e in blocked}}
        for x in gets_more:
            if young and allocations[x["entry_id"]].reason == "blocked" and x["live_power_kw"] >= 0.15 * x["nominal_power_kw"]:
                out[x["entry_id"]] = what_if[x["entry_id"]]
        return out

    def _limiter_gain(self, eid: str, hold: dict, house_kw: float, now: datetime) -> None:
        """The grid meter tells what the machine drew."""
        if self._limiter_age(hold.get("paused_at"), now) < CHECK_S:
            return
        nominal = self.device_nominal_kw(self.device_cfg(eid))
        gain = hold["gain"] = round(hold["before"] - house_kw, 3)
        if gain < max(MIN_KW, MIN_SHARE * nominal):
            hold["useless"] = True
        else:
            hold["kw"] = round(min(nominal, gain), 3)
        self.schedule_save()

    def _limiter_excess_kw(self) -> float:
        """What the programs draw now above what they are expected to need from the rest of the hour."""
        return sum(max(0.0, self.get_device_live_power_kw(e) - r) for e, r in self._appl_rate.items() if e in self.device_entries)

    def _limiter_reserve(self, eid: str, load: list[float], start: datetime, now: datetime) -> list[float]:
        """The next plan makes room for a paused program to go on, so that it is not left standing behind the heaters."""
        model = self.appliances.get(eid)
        if model is None or not model.hold or model.hold["state"] == "lost" or not load:
            return load
        kw = float(model.hold["kw"])
        need = min(kw, RATE_MARGIN * self._limiter_rate(model, self.appliance_status(eid, now), kw, max(now, start, key=lambda t: t.timestamp())))
        i = max(0, int((now - start).total_seconds() // 900))
        return [max(v, need) if i <= k < i + 4 else v for k, v in enumerate(load)]

    # ------------------------------------------------------------------ every cycle
    def _limiter_follow(self, eid: str, ctl: Control, model: ApplianceModel, s_: dict, now: datetime) -> None:
        """Did the machine do what it was told, and has the user taken over?"""
        if s_["offline"] or s_["attention"]:
            return
        name = self.device_entries[eid].title
        if s_["state_class"] != "running":                    # done or stopped
            if model.hold or model.leave or model.resumed_at:
                model.hold = model.leave = model.resumed_at = None
                self.schedule_save()
            return
        hold = model.hold
        if not hold:
            return
        age, busy, state = self._limiter_age(hold["sent"], now), eid in self._appl_busy, hold["state"]
        if state in ("pausing", "lost"):
            if s_["paused"] and (state == "pausing" or age < LATE_S) and not hold.get("useless"):
                hold.update(state="paused", error=None, paused_at=now.isoformat())
            elif state == "pausing" and age >= CONFIRM_S and not busy:
                hold["state"] = "lost"
                _LOGGER.warning("Appliance %s did not pause: %s", name, hold.get("error") or "no answer")
            elif state == "lost" and age >= (USELESS_S if hold.get("useless") else LOST_S):
                model.hold = None
            else:
                return
        elif state == "paused":
            door = self._appl_state(ctl, "door")
            if not s_["paused"]:
                model.hold, model.leave = None, "user"
                _LOGGER.info("Appliance %s was resumed by someone else: this program is not paused again", name)
            elif door is not None and door.state == "open":   # someone is at the machine: it must not start by itself
                model.hold, model.leave = None, "door"
                self._appl_door[eid] = now
            elif not self.committed.get(eid):
                self._limiter_resume(eid, ctl, model, now, "released from control")
                return
            else:
                return
        elif not s_["paused"]:
            model.resumed_at = now.isoformat()
            model.hold = {"state": "lost", "sent": now.isoformat(), "useless": True} if hold.get("useless") else None
        elif age >= CONFIRM_S and not busy:
            self._limiter_failed(model, now, hold.get("error") or "The machine did not answer.")
        else:
            return
        self.schedule_save()

    @staticmethod
    def _limiter_age(iso: str | None, now: datetime) -> float:
        return (now - datetime.fromisoformat(iso)).total_seconds() if iso else float("inf")

    @staticmethod
    def _limiter_failed(model: ApplianceModel, now: datetime, why: str) -> None:
        hold = model.hold
        hold.update(state="paused", error=why, error_at=hold.get("error_at") or now.isoformat(),
                    next=(now + timedelta(seconds=RETRY_S)).isoformat())

    def _actuate_appliance(self, now: datetime, eid: str) -> None:
        """Pause or resume the program as the distributor decided."""
        model, ctl, alloc = self.appliances.get(eid), self.appliance_control(eid), self.allocations.get(eid)
        if model is None or ctl is None or alloc is None or eid not in self._appl_rate:
            self._appl_short.pop(eid, None)
            return
        hold = model.hold
        if hold:
            self._appl_short.pop(eid, None)
            if hold["state"] == "paused" and hold.get("useless"):
                self._limiter_resume(eid, ctl, model, now, "the pause did not free any power")
            elif (hold["state"] == "paused" and alloc.allowed_kw > 0.0 and self._limiter_age(hold["since"], now) >= PAUSE_MIN_S
                  and not (hold["why"] == "hour" and now.minute >= LAST_MIN)):
                self._limiter_resume(eid, ctl, model, now, "there is room again")
            return
        if alloc.status != DistStatus.HOLD or alloc.reason != "blocked":
            self._appl_short.pop(eid, None)
            return
        short_s = (now - self._appl_short.setdefault(eid, now)).total_seconds()
        d = self.device_cfg(eid)
        over = self.distributor.over(phase_pair_conductors(self.device_phase_pair(d)))
        if not over and not self.warning_active and (
                short_s < PAUSE_AFTER_S or self._limiter_age(model.resumed_at, now) < RUN_MIN_S or now.minute >= LAST_MIN):
            return
        live, source = self.device_power(eid)
        kw = live if source == "measured" else self.device_nominal_kw(d)
        why = "fuse" if over else "hour"
        model.hold = {"state": "pausing", "since": now.isoformat(), "sent": now.isoformat(), "kw": round(kw, 3), "why": why, "error": None}
        if source != "measured":
            model.hold.update(est=self._appl_est.get(eid, kw), before=self._appl_house_kw + live)
        self._limiter_send(eid, ctl, "pause", f"pauses the program – {WHY[why]}")

    def _limiter_resume(self, eid: str, ctl: Control, model: ApplianceModel, now: datetime, text: str) -> None:
        hold = model.hold
        if eid in self._appl_busy or (hold.get("next") and now < datetime.fromisoformat(hold["next"])):
            return
        why = self._appl_blocked(ctl)
        if why is None and self._appl_button(ctl, "resume") is None:
            why = "Home Assistant has no resume button for it now."
        if why is not None:
            self._limiter_failed(model, now, why)
            self.schedule_save()
            return
        hold.update(state="resuming", sent=now.isoformat(), error=None)
        self._limiter_send(eid, ctl, "resume", f"resumes the program – {text}")

    def _limiter_send(self, eid: str, ctl: Control, action: str, text: str) -> None:
        """In the background: a machine behind a cloud may take seconds, and the control loop must not wait for it."""
        _LOGGER.info("Appliance %s: %s", self.device_entries[eid].title, text)
        self._appl_busy.add(eid)
        self.hass.async_create_task(self._async_persist_state())     # at once: also a power cut must not leave it paused
        self.hass.async_create_task(self._async_limiter_send(eid, ctl, action, text))

    async def _async_limiter_send(self, eid: str, ctl: Control, action: str, text: str) -> None:
        try:
            ent = self._appl_button(ctl, action)
            if ent is None:
                raise ValueError(f"Home Assistant has no {action} button for it now.")
            await self._appl_call(ctl, "button", "press", {"entity_id": ent}, text, f"the {action}")
        except Exception as err:  # noqa: BLE001 – it may have got through anyway: _limiter_follow looks at the machine
            model = self.appliances.get(eid)
            if model is not None and model.hold:
                model.hold["error"] = str(err)
            _LOGGER.warning("Appliance %s: the %s failed: %s", eid, action, err)
        finally:
            self._appl_busy.discard(eid)

    # ------------------------------------------------------------------ what the user sees
    def appliance_held(self, eid: str) -> dict[str, Any] | None:
        """The limiter's pause, when there is one."""
        model = self.appliances.get(eid)
        hold = model.hold if model else None
        if not hold or hold["state"] == "lost":
            return None
        return {"state": hold["state"], "since": hold["since"], "why": WHY[hold["why"]], "error": hold.get("error")}

    def _limiter_view(self, eid: str, ctl: Control, model: ApplianceModel, s_: dict) -> dict[str, Any]:
        """For the machine's card."""
        can, on, held = self.appliance_can_pause(eid), bool(self.committed.get(eid)), self.appliance_held(eid)
        now = self._local_now()
        not_now = self._limiter_why_not(eid, ctl, model, s_, now) if can and on and not held and s_["state_class"] == "running" \
            and not s_["paused"] else None
        return {"can": can, "on": on and can, "missing": None if can else NO_PAUSE, "held": held, "leave": model.leave, "not_now": not_now,
                "priority": self.dist_priority.get(eid, 5)}

    def _limiter_status(self, eid: str, s_: dict) -> tuple[str, str]:
        """(status, reason) of a committed machine on the Distribution page."""
        held = self.appliance_held(eid)
        if held:
            return "paused", f"paused {self._limiter_clock(held['since'])}: {held['why']}"
        if s_["state_class"] != "running" or s_["paused"]:
            return "waiting", "no program is running" if s_["state_class"] != "running" else "paused by you"
        ctl, model = self.appliance_control(eid), self.appliances.get(eid)
        why = self._limiter_why_not(eid, ctl, model, s_, self._local_now()) if ctl and model else None
        return "running", "the program runs and can be paused" if why is None else f"cannot be paused now: {why[0].lower()}{why[1:].rstrip('.')}"

    def _limiter_clock(self, iso: str) -> str:
        return f"{datetime.fromisoformat(iso).astimezone(self._local_now().tzinfo):%H:%M}"

    def _limiter_conditions(self, now: datetime) -> dict[str, dict]:
        """Wet laundry must not be forgotten: a program that Power Controller paused and cannot resume."""
        c: dict[str, dict] = {}
        for eid, model in self.appliances.items():
            if eid not in self.device_entries:
                continue
            name, hold = self.device_entries[eid].title, model.hold
            if hold and hold.get("error_at") and self._limiter_age(hold["error_at"], now) >= STUCK_S:
                c[f"appliance_stuck:{eid}"] = {"message": (
                    f"{name}: Power Controller paused the program at {self._limiter_clock(hold['since'])} and cannot resume it. "
                    f"{hold.get('error') or 'The machine did not answer.'} Resume it on the machine.")}
            elif model.leave == "door" and (at := self._appl_door.get(eid)) and (now - at).total_seconds() >= DOOR_S \
                    and self.appliance_status(eid, now).get("paused"):
                c[f"appliance_stuck:{eid}"] = {"message": (
                    f"{name}: the program is still paused. The door was opened during the pause, so Power Controller does not "
                    "start it again. Resume it on its card or on the machine.")}
        return c

    def _limiter_learn_rest(self, eid: str, model: ApplianceModel, s_: dict) -> None:
        """The time left stands still during a pause, whoever paused it; the machine's own finish time often does not."""
        if s_.get("offline"):
            return
        if s_.get("paused"):
            if model.pause_rest_h is None:
                model.pause_rest_h = self._appl_rest.get(eid, s_["remaining_h"])
        else:
            model.pause_rest_h = None
            if s_["state_class"] == "running" and s_["remaining_h"] is not None:
                self._appl_rest[eid] = s_["remaining_h"]
            else:
                self._appl_rest.pop(eid, None)
