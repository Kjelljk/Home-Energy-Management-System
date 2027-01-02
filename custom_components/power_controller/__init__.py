"""Integration entry point for Power Controller."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

try:
    import voluptuous as vol
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant, ServiceCall, callback
    from homeassistant.exceptions import ConfigEntryNotReady, ServiceValidationError
    from homeassistant.helpers import config_validation as cv
    HAS_HOMEASSISTANT = True
except ImportError:  # Allows standalone pytest execution of the pure-Python engines
    HAS_HOMEASSISTANT = False

if TYPE_CHECKING:
    from .coordinator import PowerControllerCoordinator

import logging

from .const import (
    DOMAIN,
    VERSION,
    ENTRY_TYPE_HUB,
    PLATFORMS,
    SERVICE_CAPACITY_STEP,
    SERVICE_RECALCULATE_PLAN,
    SERVICE_RESET_SHADOW,
    SERVICE_BOOKING_RELEASE,
    SERVICE_CLEAR_TIME,
    SERVICE_SET_HOME_OFFICE,
    SERVICE_APPLIANCE_BUTTON,
    SERVICE_APPLIANCE_COMMAND,
    SERVICE_APPLIANCE_START,
    SERVICE_EV_MANUAL,
    SERVICE_THERMAL_MODEL,
    SERVICE_TEST_NOTIFICATION,
    SERVICE_HOTWATER_MODEL,
    SERVICE_APPLIANCE_PROGRAM,
    SERVICE_SET_PRIORITIES,
)

_LOGGER = logging.getLogger(__name__)

FRONTEND_URL = "/power_controller_frontend"
PANEL_URL_PATH = "power-controller"
CARD_FILES = ("power-controller-object-card.js", "power-controller-house-card.js")
PANEL_FILE = "power-controller-panel.js"


async def _async_register_frontend(hass: HomeAssistant) -> None:
    """Serve the frontend from the integration folder and load it automatically.

    * The object card is injected on every dashboard via ``add_extra_js_url`` – no manual
      Lovelace resource needed.
    * The overview is an admin-only sidebar panel ("Power Controller").
    """
    if hass.data.get(f"{DOMAIN}_frontend"):
        return
    www = Path(__file__).parent / "www"
    if not www.is_dir():
        return
    try:
        from homeassistant.components.frontend import add_extra_js_url
        from homeassistant.components.http import StaticPathConfig

        await hass.http.async_register_static_paths([StaticPathConfig(FRONTEND_URL, str(www), False)])
        for name in CARD_FILES:
            add_extra_js_url(hass, f"{FRONTEND_URL}/{name}?v={VERSION}")
        hass.data[f"{DOMAIN}_frontend"] = True
    except Exception:  # noqa: BLE001 – older cores / no http in tests
        _LOGGER.warning("Power Controller frontend could not be registered", exc_info=True)


async def _async_register_panel(hass: HomeAssistant) -> None:
    if hass.data.get(f"{DOMAIN}_panel"):
        return
    try:
        from homeassistant.components import panel_custom

        await panel_custom.async_register_panel(
            hass,
            webcomponent_name="power-controller-panel",
            frontend_url_path=PANEL_URL_PATH,
            module_url=f"{FRONTEND_URL}/{PANEL_FILE}?v={VERSION}",
            sidebar_title="Power Controller",
            sidebar_icon="mdi:transmission-tower",
            require_admin=True,
            config={},
        )
        hass.data[f"{DOMAIN}_panel"] = True
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Power Controller panel could not be registered", exc_info=True)


def _async_remove_panel(hass: HomeAssistant) -> None:
    if not hass.data.pop(f"{DOMAIN}_panel", False):
        return
    try:
        from homeassistant.components.frontend import async_remove_panel

        async_remove_panel(hass, PANEL_URL_PATH)
    except Exception:  # noqa: BLE001
        pass


def _register_websocket(hass: HomeAssistant) -> None:
    if hass.data.get(f"{DOMAIN}_ws"):
        return
    from homeassistant.components import websocket_api

    from .coordinator import get_hub_coordinator

    @websocket_api.require_admin
    @websocket_api.websocket_command({vol.Required("type"): "power_controller/overview"})
    @callback
    def ws_overview(hass: HomeAssistant, connection, msg: dict) -> None:
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            connection.send_error(msg["id"], "not_loaded", "Power Controller hub is not loaded")
            return
        connection.send_result(msg["id"], coordinator.overview_payload())

    websocket_api.async_register_command(hass, ws_overview)

    # 2.25.1: the house card – read only, for every user (family dashboards); changes go through the
    # normal select / datetime services and their permissions
    @websocket_api.websocket_command({vol.Required("type"): "power_controller/house"})
    @callback
    def ws_house(hass: HomeAssistant, connection, msg: dict) -> None:
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            connection.send_error(msg["id"], "not_loaded", "Power Controller hub is not loaded")
            return
        connection.send_result(msg["id"], coordinator.house_payload())

    websocket_api.async_register_command(hass, ws_house)

    @websocket_api.websocket_command({
        vol.Required("type"): "power_controller/appliance_preview",
        vol.Required("device_id"): str,
        vol.Optional("program"): vol.Any(str, None),
        vol.Optional("when"): vol.In(["now", "cheapest", "start_at", "finish_at"]),
        vol.Optional("time"): vol.Any(str, None),
        vol.Optional("done_by"): vol.Any(str, None),
        vol.Optional("awake_only"): bool,
        vol.Optional("options"): dict,
    })
    @callback
    def ws_appliance_preview(hass: HomeAssistant, connection, msg: dict) -> None:
        """2.31.0: when a dishwasher / washer would run and what it costs. Sends nothing to the machine."""
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            connection.send_error(msg["id"], "not_loaded", "Power Controller hub is not loaded")
            return
        try:
            result = coordinator.appliance_preview(msg["device_id"], {k: v for k, v in msg.items() if k not in ("id", "type", "device_id")})
        except ValueError as err:
            connection.send_error(msg["id"], "invalid", str(err))
            return
        connection.send_result(msg["id"], result)

    websocket_api.async_register_command(hass, ws_appliance_preview)

    @websocket_api.require_admin
    @websocket_api.websocket_command({
        vol.Required("type"): "power_controller/tariff_period",
        vol.Required("version_id"): str,
        vol.Required("period_id"): str,
        vol.Optional("name"): str,
        vol.Optional("price"): vol.Coerce(float),
        vol.Optional("days"): [str],
        vol.Optional("start_hour"): vol.Coerce(int),
        vol.Optional("end_hour"): vol.Coerce(int),
        vol.Optional("months"): [vol.Coerce(int)],
    })
    @websocket_api.async_response
    async def ws_tariff_period(hass: HomeAssistant, connection, msg: dict) -> None:
        """Edit one grid-tariff period from the panel's Settings page (2.13.1)."""
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            connection.send_error(msg["id"], "not_loaded", "Power Controller hub is not loaded")
            return
        data = {k: msg[k] for k in ("name", "price", "days", "start_hour", "end_hour", "months") if k in msg}
        try:
            await coordinator.async_edit_tariff_period(msg["version_id"], msg["period_id"], data)
        except ValueError as err:
            connection.send_error(msg["id"], "invalid", str(err))
            return
        connection.send_result(msg["id"], coordinator.tariff_editor_payload())

    websocket_api.async_register_command(hass, ws_tariff_period)

    @websocket_api.require_admin
    @websocket_api.websocket_command({
        vol.Required("type"): "power_controller/tariff",
        vol.Required("action"): vol.In(["edit_version", "add_version", "delete_version",
                                        "add_period", "delete_period", "move_period"]),
        vol.Optional("version_id"): str,
        vol.Optional("period_id"): str,
        vol.Optional("delta"): vol.Coerce(int),
        vol.Optional("name"): str,
        vol.Optional("valid_from"): str,
        vol.Optional("default_price"): vol.Coerce(float),
        vol.Optional("energy_fee"): vol.Coerce(float),
        vol.Optional("prices_include_vat"): bool,
        vol.Optional("holidays_as"): vol.In(["sun", "none"]),
        vol.Optional("capacity_steps"): [{vol.Required("upper_kw"): vol.Coerce(float),
                                          vol.Required("monthly_nok"): vol.Coerce(float)}],
    })
    @websocket_api.async_response
    async def ws_tariff(hass: HomeAssistant, connection, msg: dict) -> None:
        """Price lists (profiles) and their periods from the panel's Settings page (2.14.0)."""
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            connection.send_error(msg["id"], "not_loaded", "Power Controller hub is not loaded")
            return
        data = {k: v for k, v in msg.items() if k not in ("type", "id", "action")}
        try:
            result = await coordinator.async_tariff_action(msg["action"], data)
        except ValueError as err:
            connection.send_error(msg["id"], "invalid", str(err))
            return
        connection.send_result(msg["id"], result)

    websocket_api.async_register_command(hass, ws_tariff)

    @websocket_api.require_admin
    @websocket_api.websocket_command({
        vol.Required("type"): "power_controller/schedule",
        vol.Required("action"): vol.In(["save", "delete", "assign", "house"]),
        vol.Optional("week"): {vol.In(["mon", "tue", "wed", "thu", "fri", "sat", "sun"]): str},
        vol.Optional("home_office_weekdays"): [vol.In(["mon", "tue", "wed", "thu", "fri", "sat", "sun"])],
        vol.Optional("name"): str,
        vol.Optional("days"): {vol.In(["mon", "tue", "wed", "thu", "fri", "sat", "sun"]): [[vol.Coerce(int)]]},
        vol.Optional("devices"): [str],
        vol.Optional("device_id"): str,
        vol.Optional("schedule_id"): vol.Any(None, str),
    })
    @websocket_api.async_response
    async def ws_schedule(hass: HomeAssistant, connection, msg: dict) -> None:
        """Own schedules from the panel's Schedules page (2.14.0)."""
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            connection.send_error(msg["id"], "not_loaded", "Power Controller hub is not loaded")
            return
        # the message's own "id" is the websocket message number: the schedule travels as schedule_id
        data = {k: v for k, v in msg.items() if k not in ("type", "action", "id", "schedule_id")}
        if msg["action"] == "assign":
            data["schedule_id"] = msg.get("schedule_id")
        else:
            data["id"] = msg.get("schedule_id")
        try:
            result = await coordinator.async_schedule_action(msg["action"], data)
        except ValueError as err:
            connection.send_error(msg["id"], "invalid", str(err))
            return
        connection.send_result(msg["id"], result)

    websocket_api.async_register_command(hass, ws_schedule)

    @websocket_api.require_admin
    @websocket_api.websocket_command({
        vol.Required("type"): "power_controller/notify",
        vol.Required("action"): vol.In(["add", "remove", "errors_only", "ack", "unack"]),
        vol.Optional("service"): str,
        vol.Optional("key"): str,
        vol.Optional("value"): bool,
        vol.Optional("errors_only"): bool,
    })
    @websocket_api.async_response
    async def ws_notify(hass: HomeAssistant, connection, msg: dict) -> None:
        """Notification receivers from the panel's Settings → Notifications (2.15.0)."""
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            connection.send_error(msg["id"], "not_loaded", "Power Controller hub is not loaded")
            return
        try:
            result = await coordinator.async_notify_action(
                msg["action"], {k: v for k, v in msg.items() if k not in ("type", "action", "id")})
        except ValueError as err:
            connection.send_error(msg["id"], "invalid", str(err))
            return
        connection.send_result(msg["id"], result)

    websocket_api.async_register_command(hass, ws_notify)

    @websocket_api.require_admin
    @websocket_api.websocket_command({
        vol.Required("type"): "power_controller/presence",
        vol.Required("action"): vol.In(["set_states", "auto", "source"]),
        vol.Optional("selector"): vol.In(["mode", "occupancy"]),
        vol.Optional("option"): str,
        vol.Optional("states"): [str],
        vol.Optional("value"): vol.Any(bool, vol.In(["manual", "input", "schedule"])),
    })
    @websocket_api.async_response
    async def ws_presence(hass: HomeAssistant, connection, msg: dict) -> None:
        """Presence input_text states per Mode / Occupancy option, and Auto change (2.15.2)."""
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            connection.send_error(msg["id"], "not_loaded", "Power Controller hub is not loaded")
            return
        try:
            result = await coordinator.async_presence_action(
                msg["action"], {k: v for k, v in msg.items() if k not in ("type", "action", "id")})
        except ValueError as err:
            connection.send_error(msg["id"], "invalid", str(err))
            return
        connection.send_result(msg["id"], result)

    websocket_api.async_register_command(hass, ws_presence)

    @websocket_api.require_admin
    @websocket_api.websocket_command({
        vol.Required("type"): "power_controller/price_list",
        vol.Required("action"): vol.In(["save", "add", "delete"]),
        vol.Optional("kind"): vol.In(["energy", "supplier"]),
        vol.Optional("list_id"): str,
        vol.Optional("valid_from"): str,
        vol.Optional("name"): str,
        vol.Optional("data"): dict,
    })
    @websocket_api.async_response
    async def ws_price_list(hass: HomeAssistant, connection, msg: dict) -> None:
        """Energy price lists (Norgespris / strømstøtte with a valid-from date, 2.16.0)."""
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            connection.send_error(msg["id"], "not_loaded", "Power Controller hub is not loaded")
            return
        try:
            result = await coordinator.async_price_list_action(
                msg["action"], {k: v for k, v in msg.items() if k not in ("type", "action", "id")})
        except ValueError as err:
            connection.send_error(msg["id"], "invalid", str(err))
            return
        connection.send_result(msg["id"], result)

    websocket_api.async_register_command(hass, ws_price_list)

    @websocket_api.require_admin
    @websocket_api.websocket_command({
        vol.Required("type"): "power_controller/step_advice",
        vol.Required("action"): vol.In(["check", "accept"]),
        vol.Optional("step_kw"): vol.Coerce(float),
    })
    @websocket_api.async_response
    async def ws_step_advice(hass: HomeAssistant, connection, msg: dict) -> None:
        """Is the next capacity step worth it? Check now / accept it for this month (2.19.0)."""
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            connection.send_error(msg["id"], "not_loaded", "Power Controller hub is not loaded")
            return
        try:
            result = await coordinator.async_step_advice_action(msg["action"], msg.get("step_kw"))
        except ValueError as err:
            connection.send_error(msg["id"], "invalid", str(err))
            return
        connection.send_result(msg["id"], result)

    websocket_api.async_register_command(hass, ws_step_advice)

    @websocket_api.require_admin
    @websocket_api.websocket_command({
        vol.Required("type"): "power_controller/doors",
        vol.Required("doors"): [dict],
        vol.Optional("eco_hold_off"): [str],
        vol.Optional("outer"): {str: [str]},          # 2.25.0: zone_id -> its outdoor windows / doors
    })
    @websocket_api.async_response
    async def ws_doors(hass: HomeAssistant, connection, msg: dict) -> None:
        """2.23.0: the doors between thermal zones (each: a door sensor and the two zones it joins)."""
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            connection.send_error(msg["id"], "not_loaded", "Power Controller hub is not loaded")
            return
        try:
            if msg.get("outer") is not None:
                await coordinator.async_set_outer_openings(msg["outer"])
            result = await coordinator.async_set_inner_doors(msg["doors"], msg.get("eco_hold_off"))
        except ValueError as err:
            connection.send_error(msg["id"], "invalid", str(err))
            return
        connection.send_result(msg["id"], {"doors": result, "eco_hold_off": sorted(coordinator.eco_hold_off)})

    websocket_api.async_register_command(hass, ws_doors)

    @websocket_api.require_admin
    @websocket_api.websocket_command({
        vol.Required("type"): "power_controller/panel_ui",
        vol.Optional("head_mode"): bool, vol.Optional("head_occupancy"): bool,
        vol.Optional("ov_mode"): bool, vol.Optional("ov_occupancy"): bool,
        vol.Optional("head_priority"): bool, vol.Optional("ov_priority"): bool,
    })
    @callback
    def ws_panel_ui(hass: HomeAssistant, connection, msg: dict) -> None:
        """2.25.4: Mode / Occupancy in the panel header and as buttons on the Overview."""
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            connection.send_error(msg["id"], "not_loaded", "Power Controller hub is not loaded")
            return
        values = {k: v for k, v in msg.items() if k not in ("id", "type")}
        connection.send_result(msg["id"], coordinator.set_panel_ui(values))

    websocket_api.async_register_command(hass, ws_panel_ui)

    @websocket_api.require_admin
    @websocket_api.websocket_command({
        vol.Required("type"): "power_controller/priority_choices",
        vol.Required("off"): [str],
    })
    @websocket_api.async_response
    async def ws_priority_choices(hass: HomeAssistant, connection, msg: dict) -> None:
        """2.29.2: which priority profiles can be chosen."""
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            connection.send_error(msg["id"], "not_loaded", "Power Controller hub is not loaded")
            return
        connection.send_result(msg["id"], {"off": await coordinator.async_set_priority_off(msg["off"])})

    websocket_api.async_register_command(hass, ws_priority_choices)

    @websocket_api.websocket_command({
        vol.Required("type"): "power_controller/peaks",
        vol.Required("action"): vol.In(["list", "set", "clear", "hour_ok", "hour_wrong", "hour_reset"]),
        vol.Optional("hour"): str,
        vol.Optional("day"): str,
        vol.Optional("kwh"): vol.Coerce(float),
    })
    @websocket_api.async_response
    async def ws_peaks(hass: HomeAssistant, connection, msg: dict) -> None:
        """2.23.0: correct a finished day's peak this month (top-3), or go back to the measured value."""
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            connection.send_error(msg["id"], "not_loaded", "Power Controller hub is not loaded")
            return
        try:
            if msg["action"].startswith("hour_"):              # 2.27.0: a high hour after a meter outage
                result = await coordinator.async_hour_check(msg["action"], [msg.get("hour") or ""])
            else:
                result = await coordinator.async_peak_override(msg["action"], msg.get("day"), msg.get("kwh"))
        except ValueError as err:
            connection.send_error(msg["id"], "invalid", str(err))
            return
        connection.send_result(msg["id"], result)

    websocket_api.async_register_command(hass, ws_peaks)

    @websocket_api.websocket_command({
        vol.Required("type"): "power_controller/report",
        vol.Optional("period", default="day"): vol.In(["day", "week", "month", "year"]),
    })
    @callback
    def ws_report(hass: HomeAssistant, connection, msg: dict) -> None:
        """Consumption report and benchmark for the panel's Reports page (2.20.0). Read-only."""
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            connection.send_error(msg["id"], "not_loaded", "Power Controller hub is not loaded")
            return
        connection.send_result(msg["id"], coordinator.report_payload(msg["period"]))

    websocket_api.async_register_command(hass, ws_report)

    @websocket_api.require_admin
    @websocket_api.websocket_command({vol.Required("type"): "power_controller/decision_log"})
    @websocket_api.async_response
    async def ws_decision_log(hass: HomeAssistant, connection, msg: dict) -> None:
        """2.24.0: the decision log's days on disk (panel download card)."""
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            connection.send_error(msg["id"], "not_loaded", "Power Controller hub is not loaded")
            return
        files = await hass.async_add_executor_job(coordinator.decision_log.files)
        connection.send_result(msg["id"], {"days": coordinator.decision_log.days, "files": files})

    websocket_api.async_register_command(hass, ws_decision_log)
    try:
        hass.http.register_view(DecisionLogView())
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Power Controller decision log download could not be registered", exc_info=True)
    hass.data[f"{DOMAIN}_ws"] = True


try:
    from homeassistant.components.http import HomeAssistantView as _View
except ImportError:  # pragma: no cover – tests without the http component
    _View = object


class DecisionLogView(_View):
    """2.24.0: download the decision log (admins only) as one gzip'ed JSONL file."""

    url = "/api/power_controller/decision_log"
    name = "api:power_controller:decision_log"
    requires_auth = True

    async def get(self, request):
        from aiohttp import web
        from homeassistant.util import dt as dt_util

        from .coordinator import get_hub_coordinator

        try:
            from homeassistant.helpers.http import KEY_HASS
            hass = request.app[KEY_HASS]
        except (ImportError, KeyError):
            hass = request.app["hass"]
        user = request.get("hass_user")
        if user is None or not user.is_admin:
            return web.Response(status=401, text="Admins only")
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            return web.Response(status=404, text="Power Controller hub is not loaded")
        try:
            days = max(1, min(60, int(request.query.get("days", "3"))))
        except ValueError:
            days = 3
        log = coordinator.decision_log
        today = dt_util.now().date()
        lines = log.take_lines()
        await hass.async_add_executor_job(log.write, lines, today)
        data = await hass.async_add_executor_job(log.export_gz, days, today)
        return web.Response(body=data, content_type="application/gzip", headers={
            "Content-Disposition": f'attachment; filename="power_controller_log_{today.isoformat()}_{days}d.jsonl.gz"'})


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up the hub, or a child device/zone entry once the hub is running."""
    from .coordinator import PowerControllerCoordinator, get_hub_coordinator

    hass.data.setdefault(DOMAIN, {})

    if entry.data.get("entry_type", ENTRY_TYPE_HUB) == ENTRY_TYPE_HUB:
        coordinator = PowerControllerCoordinator(hass, entry)
        await coordinator.async_initialize()
        hass.data[DOMAIN][entry.entry_id] = coordinator
        _remove_old_time_entities(hass, entry)
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        _register_services(hass)
        _register_websocket(hass)
        await _async_register_frontend(hass)
        await _async_register_panel(hass)
        entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
        return True

    coordinator = get_hub_coordinator(hass)
    if coordinator is None:
        # HA retries automatically with back-off until the hub entry is loaded
        raise ConfigEntryNotReady("Power Controller hub is not loaded yet")
    coordinator.register_subentry(entry)
    hass.data[DOMAIN].setdefault("_children", set()).add(entry.entry_id)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    hass.async_create_task(coordinator.async_run_planner())
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    return True


OLD_TIME_KEYS = ("workday_wake", "workday_leave", "workday_back", "workday_sleep", "free_day_wake", "free_day_sleep")


def _remove_old_time_entities(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """2.15.0: the wake / leave / return / bedtime entities are replaced by the house schedule
    (Schedules page). Their old times were converted into it; the entities are removed."""
    from homeassistant.helpers import entity_registry as er

    reg = er.async_get(hass)
    for key in OLD_TIME_KEYS:
        ent_id = reg.async_get_entity_id("time", DOMAIN, f"{entry.entry_id}_{key}")
        if ent_id:
            reg.async_remove(ent_id)


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Options changed. Apply them WITHOUT reloading the integration (2.11.0): devices and zones
    are re-read and replanned, hub sensors are re-subscribed. Only a missing hub falls back to a
    reload. (Saving the grid tariff still reloads the hub on purpose: it rebuilds the per-period
    price entities.)"""
    from .coordinator import get_hub_coordinator

    coordinator = get_hub_coordinator(hass)
    if coordinator is None:
        await hass.config_entries.async_reload(entry.entry_id)
        return
    if entry.data.get("entry_type", ENTRY_TYPE_HUB) == ENTRY_TYPE_HUB:
        await coordinator.async_hub_reconfigured()
    else:
        await coordinator.async_subentry_reconfigured(entry)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    from .coordinator import get_hub_coordinator

    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not unload_ok:
        return False
    if entry.data.get("entry_type", ENTRY_TYPE_HUB) == ENTRY_TYPE_HUB:
        coordinator: Any = hass.data[DOMAIN].pop(entry.entry_id, None)
        if coordinator:
            await coordinator.async_shutdown()
        _async_remove_panel(hass)
        # children must be reloaded once the hub is back
        for child_id in list(hass.data[DOMAIN].get("_children", set())):
            hass.async_create_task(hass.config_entries.async_reload(child_id))
    else:
        hass.data[DOMAIN].get("_children", set()).discard(entry.entry_id)
        coordinator = get_hub_coordinator(hass)
        if coordinator:
            coordinator.unregister_subentry(entry.entry_id)
            hass.async_create_task(coordinator.async_run_planner())
    return True


def _resolve_device_ids(coordinator: PowerControllerCoordinator, items: list[str]) -> list[str]:
    """Accept config entry IDs, slugs ('vvb') or entity IDs ('sensor.pc_vvb_plan')."""
    from homeassistant.util import slugify

    by_slug = {slugify(e.title): eid for eid, e in coordinator.device_entries.items()}
    out: list[str] = []
    for raw in items:
        key = str(raw)
        if key in coordinator.device_entries:
            out.append(key)
            continue
        if "." in key:
            key = key.split(".", 1)[1]
        if key.startswith("pc_"):
            key = key[3:]
        for suffix in ("_plan", "_committed", "_power", "_dist_status"):
            if key.endswith(suffix):
                key = key[: -len(suffix)]
        if key in by_slug:
            out.append(by_slug[key])
        else:
            raise ServiceValidationError(f"Unknown Power Controller device: {raw}")
    return out


def _register_services(hass: HomeAssistant) -> None:
    from .coordinator import get_hub_coordinator

    if hass.services.has_service(DOMAIN, SERVICE_SET_PRIORITIES):
        return

    async def handle_set_priorities(call: ServiceCall) -> None:
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            raise ServiceValidationError("Power Controller hub is not loaded")
        raw = call.data.get("ordered_entry_ids") or call.data.get("order") or []
        ordered = _resolve_device_ids(coordinator, raw)
        target = call.data.get("target", "both")
        for idx, eid in enumerate(ordered, start=1):
            if target in ("plan", "both"):
                coordinator.plan_priority[eid] = idx
            if target in ("distribution", "both"):
                coordinator.dist_priority[eid] = idx
        await coordinator.async_settings_changed(reprice=False)

    async def handle_recalculate_plan(_call: ServiceCall) -> None:
        coordinator = get_hub_coordinator(hass)
        if coordinator is not None:
            await coordinator.async_run_price_update()
            await coordinator.async_run_planner()

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_PRIORITIES,
        handle_set_priorities,
        schema=vol.Schema(
            vol.All(
                {
                    vol.Optional("ordered_entry_ids"): vol.All(cv.ensure_list, [cv.string]),
                    vol.Optional("order"): vol.All(cv.ensure_list, [cv.string]),
                    vol.Optional("target", default="both"): vol.In(["plan", "distribution", "both"]),
                },
                cv.has_at_least_one_key("ordered_entry_ids", "order"),
            )
        ),
    )
    hass.services.async_register(DOMAIN, SERVICE_RECALCULATE_PLAN, handle_recalculate_plan)

    async def handle_capacity_step(call: ServiceCall) -> None:
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            raise ServiceValidationError("Power Controller hub is not loaded")
        if not await coordinator.async_capacity_step(call.data["action"]) and call.data["action"] == "accept":
            raise ServiceValidationError("No higher capacity step is waiting for approval")

    hass.services.async_register(
        DOMAIN, SERVICE_CAPACITY_STEP, handle_capacity_step,
        schema=vol.Schema({vol.Required("action"): vol.In(["accept", "keep"])}),
    )

    async def handle_reset_shadow(_call: ServiceCall) -> None:
        coordinator = get_hub_coordinator(hass)
        if coordinator is not None:
            await coordinator.async_reset_shadow()

    hass.services.async_register(DOMAIN, SERVICE_RESET_SHADOW, handle_reset_shadow)

    async def handle_clear_time(call: ServiceCall) -> None:
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            raise ServiceValidationError("Power Controller hub is not loaded")
        await coordinator.async_clear_time(call.data["which"])

    hass.services.async_register(
        DOMAIN, SERVICE_CLEAR_TIME, handle_clear_time,
        schema=vol.Schema({vol.Required("which"): vol.In(["arrival", "departure", "both"])}),
    )

    async def handle_booking_release(_call: ServiceCall) -> None:
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            raise ServiceValidationError("Power Controller hub is not loaded")
        if not await coordinator.async_booking_release():
            raise ServiceValidationError("No booking calendar is set on the Power Controller hub")

    hass.services.async_register(DOMAIN, SERVICE_BOOKING_RELEASE, handle_booking_release)

    async def handle_appliance_program(call: ServiceCall) -> None:
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            raise ServiceValidationError("Power Controller hub is not loaded")
        try:
            await coordinator.async_appliance_program(call.data["device_id"], call.data["action"],
                                                      call.data.get("program"), call.data.get("kwh"),
                                                      call.data.get("duration_h"), call.data.get("name"))
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err

    hass.services.async_register(
        DOMAIN, SERVICE_APPLIANCE_PROGRAM, handle_appliance_program,
        schema=vol.Schema({
            vol.Required("device_id"): cv.string,
            vol.Required("action"): vol.In(["set", "name", "delete", "reset"]),
            vol.Optional("program"): cv.string,
            vol.Optional("name"): vol.Any(cv.string, None),
            vol.Optional("kwh"): vol.All(vol.Coerce(float), vol.Range(min=0, max=50)),
            vol.Optional("duration_h"): vol.All(vol.Coerce(float), vol.Range(min=0.05, max=24)),
        }),
    )

    def appliance_handler(run):
        """2.31.0: the actions that start and stop a household appliance. The user gets the reason when it is refused."""
        async def handle(call: ServiceCall) -> None:
            coordinator = get_hub_coordinator(hass)
            if coordinator is None:
                raise ServiceValidationError("Power Controller hub is not loaded")
            try:
                await run(coordinator, coordinator.appliance_id(call.data["device_id"]), dict(call.data))
            except ValueError as err:
                raise ServiceValidationError(str(err)) from err
        return handle

    clock = vol.All(cv.string, vol.Match(r"^([01]?\d|2[0-3]):[0-5]\d(:\d\d)?$"))
    choices = {
        vol.Optional("program"): cv.string,
        vol.Optional("when"): vol.In(["now", "cheapest", "start_at", "finish_at"]),
        vol.Optional("time"): clock,
        vol.Optional("done_by"): clock,
        vol.Optional("awake_only"): cv.boolean,
        vol.Optional("options"): dict,
    }
    hass.services.async_register(
        DOMAIN, SERVICE_APPLIANCE_START, appliance_handler(lambda c, eid, d: c.async_appliance_start(eid, d)),
        schema=vol.Schema({vol.Required("device_id"): cv.string, vol.Optional("button"): cv.string, **choices}),
    )
    hass.services.async_register(
        DOMAIN, SERVICE_APPLIANCE_COMMAND, appliance_handler(lambda c, eid, d: c.async_appliance_command(eid, d["action"])),
        schema=vol.Schema({vol.Required("device_id"): cv.string, vol.Required("action"): vol.In(["stop", "pause", "resume"])}),
    )
    hass.services.async_register(
        DOMAIN, SERVICE_APPLIANCE_BUTTON,
        appliance_handler(lambda c, eid, d: c.async_appliance_button(eid, d["action"], d["name"], d)),
        schema=vol.Schema({vol.Required("device_id"): cv.string, vol.Required("action"): vol.In(["save", "delete"]),
                           vol.Required("name"): cv.string, **choices}),
    )

    async def handle_ev_manual(call: ServiceCall) -> None:
        """2.23.0: manual start / stop / pause / resume / current for an uncommitted EV charger."""
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            raise ServiceValidationError("Power Controller hub is not loaded")
        try:
            await coordinator.async_ev_manual(call.data["device_id"], call.data["action"], call.data.get("current_a"))
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err

    hass.services.async_register(
        DOMAIN, SERVICE_EV_MANUAL, handle_ev_manual,
        schema=vol.Schema({
            vol.Required("device_id"): cv.string,
            vol.Required("action"): vol.In(["start", "stop", "pause", "resume", "set_current"]),
            vol.Optional("current_a"): vol.All(vol.Coerce(float), vol.Range(min=0, max=80)),
        }),
    )

    async def handle_hotwater_model(call: ServiceCall) -> None:
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            raise ServiceValidationError("Power Controller hub is not loaded")
        try:
            await coordinator.async_hotwater_model(call.data["device_id"], call.data["action"],
                                                   call.data.get("loss_w_per_c"), call.data.get("daily_kwh"),
                                                   call.data.get("freeze"))
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err

    hass.services.async_register(
        DOMAIN, SERVICE_HOTWATER_MODEL, handle_hotwater_model,
        schema=vol.Schema({
            vol.Required("device_id"): cv.string,
            vol.Required("action"): vol.In(["reset", "set", "freeze", "unfreeze"]),
            vol.Optional("loss_w_per_c"): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=50)),
            vol.Optional("daily_kwh"): vol.All(vol.Coerce(float), vol.Range(min=0, max=100)),
            vol.Optional("freeze"): cv.boolean,
        }),
    )

    async def handle_test_notification(_call: ServiceCall) -> None:
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            raise ServiceValidationError("Power Controller hub is not loaded")
        try:
            await coordinator.async_test_notification()
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err

    hass.services.async_register(DOMAIN, SERVICE_TEST_NOTIFICATION, handle_test_notification)

    async def handle_thermal_model(call: ServiceCall) -> None:
        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            raise ServiceValidationError("Power Controller hub is not loaded")
        try:
            await coordinator.async_thermal_model(
                call.data["zone_id"], call.data["action"],
                call.data.get("heat_capacity_kwh_per_c"), call.data.get("heat_loss_w_per_c"), call.data.get("freeze"))
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err

    hass.services.async_register(
        DOMAIN,
        SERVICE_THERMAL_MODEL,
        handle_thermal_model,
        schema=vol.Schema({
            vol.Required("zone_id"): cv.string,
            vol.Required("action"): vol.In(["reset", "set", "freeze", "unfreeze"]),
            vol.Optional("heat_capacity_kwh_per_c"): vol.All(vol.Coerce(float), vol.Range(min=0.05, max=100)),
            vol.Optional("heat_loss_w_per_c"): vol.All(vol.Coerce(float), vol.Range(min=0.5, max=2000)),
            vol.Optional("freeze"): cv.boolean,
        }),
    )

    async def handle_set_home_office(call: ServiceCall) -> None:
        from datetime import timedelta
        from homeassistant.util import dt as dt_util

        coordinator = get_hub_coordinator(hass)
        if coordinator is None:
            raise ServiceValidationError("Power Controller hub is not loaded")
        start = call.data.get("date") or (dt_util.now().date() + timedelta(days=1))
        for i in range(int(call.data.get("days", 1))):
            coordinator.occupancy.set_home_office(start + timedelta(days=i), call.data.get("enabled", True))
        await coordinator.async_settings_changed()

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_HOME_OFFICE,
        handle_set_home_office,
        schema=vol.Schema({
            vol.Optional("date"): cv.date,
            vol.Optional("days", default=1): vol.All(vol.Coerce(int), vol.Range(min=1, max=31)),
            vol.Optional("enabled", default=True): cv.boolean,
        }),
    )
