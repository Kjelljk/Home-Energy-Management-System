"""Notifications (pure Python decision logic, unit-tested).

Sends errors and early warnings to one ``notify.*`` service chosen in the hub settings
(e.g. ``notify.mobile_app_pixel``), with actionable buttons in the Home Assistant app.

Rules
* every event has a stable key (e.g. ``ev_unmet:<entry_id>``); the same key is sent at most
  once per ``repeat_minutes`` (default 60)
* quiet hours (default 23:00–07:00): only ERRORS are sent; warnings wait until the quiet
  period ends if the condition still holds
* "Ignore today" snoozes the key until midnight
* when a condition clears, the key is re-armed (the next occurrence is sent at once)
* 2.27.0: "Acknowledge" stops the message until the condition has cleared once and comes back.
  Decisions (accept / keep, correct / wrong) have their own buttons instead
* 2.23.0: when a condition in RECOVERY_TEXT clears after its message was sent, a "back to normal"
  message follows – to the same receivers, with the same tag (it replaces the alarm on the phone)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

LEVEL_ERROR = "error"
LEVEL_WARNING = "warning"

ACTION_PREFIX = "PC_"
ACTION_IGNORE = "PC_IGNORE_TODAY"
ACTION_PRIORITY_NOW = "PC_PRIORITY_NOW"
ACTION_OPEN = "PC_OPEN_PANEL"
ACTION_ACCEPT_STEP = "PC_ACCEPT_STEP"
ACTION_ACK = "PC_ACK"                          # 2.27.0: quiet until the fault has been gone once
ACTION_HOUR_OK = "PC_HOUR_OK"                  # 2.27.0: a high hour after a meter outage is correct …
ACTION_HOUR_WRONG = "PC_HOUR_WRONG"            # … or wrong
ACTION_ACCEPT_ADVICE = "PC_ACCEPT_ADVICE"      # 2.19.0: accept an advised higher step

# event kinds (key prefix) -> (level, title)
EVENTS: dict[str, tuple[str, str]] = {
    "safe_mode": (LEVEL_ERROR, "Grid sensor stale – safe mode"),
    "ocpp_rejected": (LEVEL_ERROR, "EV charger did not accept the command"),
    "ev_start_failed": (LEVEL_ERROR, "EV charger did not start charging"),
    "plan_fallback": (LEVEL_ERROR, "Planner failed – fallback plan in use"),
    "setpoint_ignored": (LEVEL_ERROR, "Device does not follow its setpoint"),
    "climate_restored": (LEVEL_WARNING, "Heater set back to its normal mode / fan"),
    "prices_missing": (LEVEL_ERROR, "Tomorrow's prices are missing"),
    "hw_safe_mode": (LEVEL_ERROR, "Water heater in safe mode – heating without temperature"),
    "hw_sensor_dead": (LEVEL_WARNING, "Water heater sensor not reporting"),
    "device_dead": (LEVEL_WARNING, "Device not reporting"),
    "relay_conflict": (LEVEL_WARNING, "Relay switched by something else"),
    "hour_over": (LEVEL_WARNING, "This hour will exceed the capacity step"),
    "step_pending": (LEVEL_WARNING, "Higher capacity step – your approval is needed"),
    "step_advice": (LEVEL_WARNING, "A higher capacity step would pay off"),
    "ev_unmet": (LEVEL_WARNING, "EV will not reach its target in time"),
    "phase_limiting": (LEVEL_WARNING, "Phase overload – power is being limited"),
    "norgespris_volume": (LEVEL_WARNING, "Norgespris volume runs out this month"),
    "ev_pause_failed": (LEVEL_ERROR, "EV charger did not pause – Charge Control switched off"),
    "operator_diff": (LEVEL_WARNING, "Meter corrected from the grid operator's values"),
    "hour_check": (LEVEL_WARNING, "Unlikely hourly value after a meter outage – please check"),
    "pipe_frost": (LEVEL_ERROR, "Water pipe near freezing – heating cable held off"),
    "mode_changed": (LEVEL_WARNING, "Mode changed automatically"),                     # 2.29.0
    "room_unmet": (LEVEL_WARNING, "A room will not be warm in time"),
    "room_behind": (LEVEL_WARNING, "A room does not reach its temperature"),
    "water_unmet": (LEVEL_WARNING, "Hot water below its minimum temperature"),
    "no_response": (LEVEL_ERROR, "Heater does not respond – no power"),
    "tank_stops": (LEVEL_WARNING, "Water heater stops below its target"),               # 2.30.1
    "appliance_stuck": (LEVEL_ERROR, "A paused program does not go on"),                 # 2.31.0
}

# 2.23.0: kinds that get a "back to normal" message when they clear -> (title, message)
RECOVERY_TEXT: dict[str, tuple[str, str]] = {
    "safe_mode": ("Safe mode ended – back to normal",
                  "The grid power sensor reports again. Power Controller is back to normal control with the full budget."),
    "hw_safe_mode": ("Water heater back to normal",
                     "The tank temperature is reported again. The water heater is back to normal control."),
    "hw_sensor_dead": ("Water heater sensor back",
                       "The water heater's sensor reports again."),
    "device_dead": ("Device reporting again", "The device reports again."),
    "plan_fallback": ("Planner back to normal", "The optimiser works again; the normal plan is in use."),
    "phase_limiting": ("Phase overload over", "No phase is overloaded any more; power is no longer limited."),
    "room_behind": ("Room temperature reached", "The room is close to its target temperature again."),
    "water_unmet": ("Hot water back", "The water is above its minimum temperature again."),
    "no_response": ("Heater works again", "The heater draws power again, or does not need to heat."),
    "appliance_stuck": ("Program not paused any more", "The program runs again, or it is over."),
    "pipe_frost": ("Water pipe heated again", "The pipe heating cable is on again, or the pipe is above its critical temperature."),
}


# Category per event kind -> (icon, colour) for the Home Assistant companion app (Android
# ``notification_icon`` / ``color``) and the panel's message log (2.14.0).
CAT_ALARM = "alarm"            # something is unsafe or not controlled right now
CAT_ERROR = "error"            # a device/integration does not work as expected
CAT_IRREGULAR = "irregular"    # unusual situation that needs a look (sensors, measurements)
CAT_PREWARNING = "prewarning"  # early warning about something coming
CAT_DECISION = "decision"      # your decision is needed
CAT_INFO = "info"
CAT_RESOLVED = "resolved"      # 2.23.0: a problem is over
CATEGORY_STYLE: dict[str, tuple[str, str]] = {
    CAT_ALARM: ("mdi:alarm-light", "#db4437"),
    CAT_ERROR: ("mdi:alert-circle", "#db4437"),
    CAT_IRREGULAR: ("mdi:alert-rhombus", "#ff9800"),
    CAT_PREWARNING: ("mdi:clock-alert-outline", "#ffa600"),
    CAT_DECISION: ("mdi:account-question", "#039be5"),
    CAT_INFO: ("mdi:information-outline", "#039be5"),
    CAT_RESOLVED: ("mdi:check-circle", "#43a047"),
}
EVENT_STYLE: dict[str, tuple[str, str]] = {      # kind -> (category, icon override or "")
    "safe_mode": (CAT_ALARM, "mdi:transmission-tower-off"),
    "hw_safe_mode": (CAT_ALARM, "mdi:water-boiler-alert"),
    "phase_limiting": (CAT_ALARM, "mdi:flash-alert"),
    "ocpp_rejected": (CAT_ERROR, "mdi:ev-station"),
    "ev_start_failed": (CAT_ERROR, "mdi:ev-plug-type2"),
    "plan_fallback": (CAT_ERROR, "mdi:chart-timeline-variant"),
    "setpoint_ignored": (CAT_ERROR, "mdi:thermostat"),
    "climate_restored": (CAT_IRREGULAR, "mdi:fan-alert"),
    "prices_missing": (CAT_IRREGULAR, "mdi:currency-usd-off"),
    "hw_sensor_dead": (CAT_IRREGULAR, "mdi:thermometer-off"),
    "device_dead": (CAT_IRREGULAR, "mdi:lan-disconnect"),
    "relay_conflict": (CAT_IRREGULAR, "mdi:electric-switch"),
    "hour_over": (CAT_PREWARNING, "mdi:gauge-full"),
    "ev_unmet": (CAT_PREWARNING, "mdi:car-clock"),
    "norgespris_volume": (CAT_PREWARNING, "mdi:cash-clock"),
    "step_pending": (CAT_DECISION, "mdi:stairs-up"),
    "step_advice": (CAT_DECISION, "mdi:stairs-up"),
    "hour_check": (CAT_DECISION, "mdi:meter-electric-outline"),
    "ev_pause_failed": (CAT_ALARM, "mdi:ev-station"),
    "operator_diff": (CAT_IRREGULAR, "mdi:meter-electric-outline"),
    "pipe_frost": (CAT_ALARM, "mdi:snowflake-alert"),
    "mode_changed": (CAT_INFO, "mdi:home-clock"),
    "room_unmet": (CAT_PREWARNING, "mdi:thermometer-alert"),
    "room_behind": (CAT_IRREGULAR, "mdi:thermometer-low"),
    "water_unmet": (CAT_IRREGULAR, "mdi:water-thermometer"),
    "no_response": (CAT_ERROR, "mdi:radiator-off"),
    "tank_stops": (CAT_IRREGULAR, "mdi:water-thermometer"),
    "appliance_stuck": (CAT_ERROR, "mdi:washing-machine-alert"),
}


# Large icon in the expanded notification (Android companion app ``icon_url``; the mdi
# ``notification_icon`` is only the small status-bar icon). Served from the integration's www/img.
ICON_URL = "/power_controller_frontend/img/notify_{category}.png"


def event_style(kind: str, level: str = LEVEL_WARNING) -> dict[str, str]:
    """{category, icon, color} for an event kind (unknown kinds: by level)."""
    cat, icon = EVENT_STYLE.get(kind, (CAT_ERROR if level == LEVEL_ERROR else CAT_PREWARNING, ""))
    base_icon, color = CATEGORY_STYLE[cat]
    return {"category": cat, "icon": icon or base_icon, "color": color}


# After a restart a dead sensor needs time to be seen as dead again (a silent thermometer: 3 h). An
# acknowledgement from before the restart is kept that long although the condition is not true yet.
ACK_RESTART_HOLD = timedelta(hours=4)
# kind -> the more serious kind that takes over from it (then it has not recovered)
SUPERSEDED_BY: dict[str, str] = {"hw_sensor_dead": "hw_safe_mode"}


def can_ack(key: str) -> bool:
    """Everything but decisions (which have their own buttons) can be acknowledged."""
    return event_style(key.split(":", 1)[0])["category"] != CAT_DECISION


# minimum minutes between two messages for the same key (default: settings.repeat_minutes)
EVENT_REPEAT_MIN: dict[str, float] = {"operator_diff": 7 * 24 * 60, "norgespris_volume": 24 * 60, "step_pending": 24 * 60, "step_advice": 24 * 60, "hour_check": 24 * 60, "prices_missing": 180,
                                      "mode_changed": 24 * 60, "room_unmet": 12 * 60, "room_behind": 6 * 60, "water_unmet": 6 * 60,
                                      "no_response": 6 * 60, "tank_stops": 7 * 24 * 60}


def parse_hhmm(value: str | None, default: time) -> time:
    try:
        h, m = (int(x) for x in str(value).strip().split(":")[:2])
        return time(h, m)
    except (TypeError, ValueError, AttributeError):
        return default


def in_quiet(now: datetime, start: time, end: time) -> bool:
    t = now.time()
    if start == end:
        return False
    return (start <= t or t < end) if start > end else (start <= t < end)


@dataclass
class NotifySettings:
    service: str | None = None             # legacy single service (before 2.15.0)
    # 2.15.0: any number of receivers, chosen on the panel: [{"service": "notify.x", "errors_only": bool}]
    receivers: list = field(default_factory=list)
    quiet_start: time = time(23, 0)
    quiet_end: time = time(7, 0)
    repeat_minutes: float = 60.0


@dataclass
class Notifier:
    settings: NotifySettings = field(default_factory=NotifySettings)
    last_sent: dict[str, datetime] = field(default_factory=dict)
    snoozed_until: dict[str, datetime] = field(default_factory=dict)
    active: set[str] = field(default_factory=set)
    acked: dict[str, datetime] = field(default_factory=dict)          # 2.27.0: key -> acknowledged at
    current: dict[str, dict] = field(default_factory=dict)            # what is wrong right now (for the panel)
    _ack_absent: dict[str, datetime] = field(default_factory=dict)    # restored ack, condition not seen yet
    log: list[dict] = field(default_factory=list)          # last messages (for the panel)

    def should_send(self, key: str, now: datetime) -> bool:
        kind = key.split(":", 1)[0]
        level = EVENTS.get(kind, (LEVEL_WARNING, ""))[0]
        if key in self.acked:
            return False
        until = self.snoozed_until.get(key)
        if until and now < until:
            return False
        if level != LEVEL_ERROR and in_quiet(now, self.settings.quiet_start, self.settings.quiet_end):
            return False
        last = self.last_sent.get(key)
        repeat = EVENT_REPEAT_MIN.get(kind, self.settings.repeat_minutes)
        return last is None or (now - last) >= timedelta(minutes=repeat)

    def evaluate(self, conditions: dict[str, dict], now: datetime) -> list[dict]:
        """``conditions``: {key: {"message": str, "actions": [...], "data": {...}}} for every
        condition that is TRUE right now. Returns the messages to send."""
        out = []
        for key in list(self.active):
            if key not in conditions:              # cleared -> re-arm
                self.active.discard(key)
                self.acked.pop(key, None)
                sent = self.last_sent.pop(key, None)
                kind, _, rest = key.partition(":")
                worse = SUPERSEDED_BY.get(kind)
                rec = None if worse and f"{worse}:{rest}" in conditions else self._recovery(key, sent, now)
                if rec:
                    self.log = (self.log + [rec])[-30:]
                    out.append(rec)
        for key in list(self.acked):               # acknowledged before a restart
            if key in conditions:
                self._ack_absent.pop(key, None)
            elif now - self._ack_absent.setdefault(key, now) >= ACK_RESTART_HOLD:
                self.acked.pop(key)
                self._ack_absent.pop(key)
                self.last_sent.pop(key, None)
        self.current = {}
        for key, cond in conditions.items():
            self.active.add(key)
            level, title = EVENTS.get(key.split(":", 1)[0], (LEVEL_WARNING, "Power Controller"))
            self.current[key] = {"level": level, "title": title, "message": cond.get("message", "")}
            if not self.should_send(key, now):
                continue
            kind = key.split(":", 1)[0]
            level, title = EVENTS.get(kind, (LEVEL_WARNING, "Power Controller"))
            actions = list(cond.get("actions", []))
            if can_ack(key):
                actions.append({"action": f"{ACTION_ACK}|{key}", "title": "Acknowledge"})
            if not any(str(a.get("action", "")).startswith(ACTION_IGNORE) for a in actions):
                actions.append({"action": f"{ACTION_IGNORE}|{key}", "title": "Ignore today"})
            msg = {"key": key, "level": level, "title": f"Power Controller: {title}",
                   "message": cond.get("message", ""), "actions": actions[:3],
                   "ts": now.isoformat(), **event_style(kind, level)}
            self.last_sent[key] = now
            self.log = (self.log + [msg])[-30:]
            out.append(msg)
        return out

    def _recovery(self, key: str, sent: datetime | None, now: datetime) -> dict | None:
        """The "back to normal" message for a cleared condition – only when its alarm was sent and
        not ignored today. Delivered like the alarm (an error also in quiet hours; a warning not)."""
        kind, _, rest = key.partition(":")
        text = RECOVERY_TEXT.get(kind)
        if text is None or sent is None:
            return None
        until = self.snoozed_until.get(key)
        if until and now < until:
            return None
        level = EVENTS.get(kind, (LEVEL_WARNING, ""))[0]
        if level != LEVEL_ERROR and in_quiet(now, self.settings.quiet_start, self.settings.quiet_end):
            return None
        base_icon, color = CATEGORY_STYLE[CAT_RESOLVED]
        return {"key": key, "level": level, "resolved": True, "title": f"Power Controller: {text[0]}",
                "message": text[1], "actions": [], "ts": now.isoformat(),
                "category": CAT_RESOLVED, "icon": base_icon, "color": color}

    def snooze_today(self, key: str, now: datetime) -> None:
        midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        self.snoozed_until[key] = midnight
        # prune old snoozes
        self.snoozed_until = {k: v for k, v in self.snoozed_until.items() if v > now}

    def acknowledge(self, key: str, now: datetime) -> bool:
        """No more messages for this fault until it has been gone once. False when the fault is over
        (e.g. an old message on the phone) – the next one must be sent – or is a decision."""
        if not can_ack(key) or (key not in self.active and key not in self.last_sent):
            return False
        self.acked[key] = now
        return True

    def unacknowledge(self, key: str) -> None:
        self.acked.pop(key, None)
        self._ack_absent.pop(key, None)

    def open_list(self) -> list[dict]:
        """What is wrong right now, with the acknowledgement (for the panel)."""
        return [{"key": k, **m, **event_style(k.split(":", 1)[0], m["level"]), "can_ack": can_ack(k),
                 "acked_at": self.acked[k].isoformat() if k in self.acked else None}
                for k, m in self.current.items()]

    def receivers(self) -> list[dict]:
        recs = [r for r in (self.settings.receivers or []) if str(r.get("service") or "").strip()]
        if not recs and (self.settings.service or "").strip():
            recs = [{"service": self.settings.service.strip(), "errors_only": False}]
        return recs

    def service_calls(self, msg: dict, everyone: bool = False) -> list[tuple[str, str, dict]]:
        """One (domain, service, data) per receiver. Receivers set to *errors only* get errors
        only – unless ``everyone`` (test message)."""
        out = []
        for r in self.receivers():
            if r.get("errors_only") and msg["level"] != LEVEL_ERROR and not everyone:
                continue
            call = self._call_for(str(r["service"]).strip(), msg)
            if call:
                out.append(call)
        return out

    def service_call(self, msg: dict) -> tuple[str, str, dict] | None:
        """The first receiver's call (kept for compatibility)."""
        calls = self.service_calls(msg, everyone=True)
        return calls[0] if calls else None

    def _call_for(self, svc: str, msg: dict) -> tuple[str, str, dict] | None:
        if not svc:
            return None
        domain, _, name = svc.partition(".")
        if domain != "notify" or not name:
            domain, name = "notify", svc
        data = {"title": msg["title"], "message": msg["message"],
                "data": {"tag": f"power_controller_{msg['key'].replace(':', '_')}",
                         "group": "power_controller", "actions": msg["actions"],
                         "clickAction": "/power-controller", "url": "/power-controller"}}
        if msg.get("icon"):
            data["data"].update(notification_icon=msg["icon"], color=msg.get("color", ""))
        if msg.get("category") in CATEGORY_STYLE:
            data["data"]["icon_url"] = ICON_URL.format(category=msg["category"])
        if msg["level"] == LEVEL_ERROR and not msg.get("resolved"):
            data["data"].update(ttl=0, priority="high", importance="high")
        return domain, name, data

    def to_dict(self) -> dict:
        return {"last_sent": {k: v.isoformat() for k, v in self.last_sent.items()},
                "snoozed_until": {k: v.isoformat() for k, v in self.snoozed_until.items()},
                "acked": {k: v.isoformat() for k, v in self.acked.items()},
                "log": self.log[-30:]}

    def restore(self, data: dict | None) -> None:
        if not data:
            return
        for attr in ("last_sent", "snoozed_until", "acked"):
            vals = {}
            for k, v in (data.get(attr) or {}).items():
                try:
                    vals[k] = datetime.fromisoformat(v)
                except (TypeError, ValueError):
                    pass
            setattr(self, attr, vals)
        self.log = list(data.get("log") or [])[-30:]
