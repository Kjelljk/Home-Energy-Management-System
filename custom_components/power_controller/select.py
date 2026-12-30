"""Select platform for Power Controller Mode, Tariff tier, and Priority Profile."""
from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from .const import (
    CONF_DEVICE_TYPE,
    CONF_ROOM_TYPE,
    DOMAIN,
    DeviceType,
    ENTRY_TYPE_DEVICE,
    ENTRY_TYPE_HUB,
    GridMode,
    OCCUPANCY_LABELS,
    PRICE_MODEL_LABELS,
    PriceModel,
    PriorityProfile,
    SHADOW_MODEL_LABELS,
)
from .coordinator import PowerControllerCoordinator, get_hub_coordinator
from .occupancy import ROOM_BEDROOM, ROOM_FOLLOW, ROOM_STATES

ROOM_STATE_LABELS = {ROOM_FOLLOW: "Follow the house", "sleeping": "Sleeping", "awake": "Awake"}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    if entry.data.get("entry_type", ENTRY_TYPE_HUB) == ENTRY_TYPE_DEVICE:
        cfg = {**entry.data, **entry.options}
        hub = get_hub_coordinator(hass)
        if hub is not None and cfg.get(CONF_DEVICE_TYPE) == DeviceType.CLIMATE_HEATING.value \
                and cfg.get(CONF_ROOM_TYPE) == ROOM_BEDROOM:
            async_add_entities([BedroomStateSelect(hub, entry)])
        return
    if entry.data.get("entry_type", ENTRY_TYPE_HUB) != ENTRY_TYPE_HUB:
        return
    coordinator: PowerControllerCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            HubModeSelect(coordinator),
            HubTariffSelect(coordinator),
            HubPriorityProfileSelect(coordinator),
            HubPriceModelSelect(coordinator),
            HubShadowModelSelect(coordinator),
            HubOccupancySelect(coordinator),
        ]
    )


class _HubBaseSelect(CoordinatorEntity[PowerControllerCoordinator], SelectEntity):
    def __init__(self, coordinator: PowerControllerCoordinator, key: str, name: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.hub_entry.entry_id}_{key}"
        self._attr_name = f"Power Controller {name}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.hub_entry.entry_id)},
            name="Power Controller",
        )


class HubModeSelect(_HubBaseSelect):
    """House operating mode selector (Home, Away, Arriving)."""

    _attr_options = [m.value for m in GridMode]

    def __init__(self, coordinator: PowerControllerCoordinator) -> None:
        super().__init__(coordinator, "mode", "Mode")

    @property
    def current_option(self) -> str:
        return self.coordinator.mode.value

    async def async_select_option(self, option: str) -> None:
        self.coordinator.booking_manual_change()       # 2.25.0: until the next booking boundary
        self.coordinator.mode = GridMode(option)
        if self.coordinator.mode == GridMode.HOME:
            self.coordinator.arrival_time = None
        await self.coordinator.async_settings_changed(immediate=True)


def _kw_label(kw: float) -> str:
    return f"{kw:g} kW"


class HubTariffSelect(_HubBaseSelect):
    """Target kapasitetsledd step (upper bound), options taken from the active grid tariff."""

    def __init__(self, coordinator: PowerControllerCoordinator) -> None:
        super().__init__(coordinator, "tariff", "Tariff")

    @property
    def options(self) -> list[str]:
        uppers = self.coordinator.price_engine.capacity_uppers()
        sel = self.coordinator.price_engine.selected_tariff_kw
        opts = [_kw_label(u) for u in uppers]
        if _kw_label(sel) not in opts:
            opts.append(_kw_label(sel))
        return opts

    @property
    def current_option(self) -> str:
        """The DESIRED step chosen by the user. It is never changed by Power Controller; the step
        actually in use (max of this and a higher step the user accepted this month) is an attribute;
        a higher step the top-3 points to is ``pending_kw`` until accepted."""
        return _kw_label(self.coordinator.price_engine.selected_tariff_kw)

    @property
    def extra_state_attributes(self) -> dict:
        pe = self.coordinator.price_engine
        version = pe.tariff_version()
        return {
            "selected_kw": pe.selected_tariff_kw,
            "active_kw": pe.active_tariff_kw,
            "accepted_kw": pe.approved_tariff_kw,
            "pending_kw": pe.pending_tariff_kw,
            "top3_kw": round(pe.monthly_max_kw, 3),
            "tariff_version": version.name,
            "capacity_charge_this_month_nok": pe.capacity_charge_nok(),
        }

    async def async_select_option(self, option: str) -> None:
        kw = float(option.replace("kW", "").strip())
        self.coordinator.price_engine.set_selected_tariff_kw(kw)
        await self.coordinator.async_settings_changed()


class HubPriorityProfileSelect(_HubBaseSelect):
    """Priority profile selector (Normal, Comfort, Hot Water, EV Boost, Economy)."""

    def __init__(self, coordinator: PowerControllerCoordinator) -> None:
        super().__init__(coordinator, "priority_profile", "Priority Profile")

    @property
    def options(self) -> list[str]:
        """Without the profiles turned off in the panel's settings (2.29.2)."""
        c = self.coordinator
        return [p.value for p in PriorityProfile if p.value not in c.priority_off or p == c.priority_profile]

    @property
    def current_option(self) -> str:
        return self.coordinator.priority_profile.value

    async def async_select_option(self, option: str) -> None:
        self.coordinator.priority_profile = PriorityProfile(option)
        await self.coordinator.async_settings_changed(reprice=False)


class HubPriceModelSelect(_HubBaseSelect):
    """Energy price regime: Norgespris, spot + strømstøtte, or plain spot."""

    _attr_options = [PRICE_MODEL_LABELS[m] for m in PriceModel]

    def __init__(self, coordinator: PowerControllerCoordinator) -> None:
        super().__init__(coordinator, "price_model", "Price Model")

    @property
    def current_option(self) -> str:
        return PRICE_MODEL_LABELS[self.coordinator.price_engine.price_model]

    async def async_select_option(self, option: str) -> None:
        model = next(m for m, label in PRICE_MODEL_LABELS.items() if label == option)
        self.coordinator.price_engine.price_model = PriceModel(model)
        await self.coordinator.async_settings_changed()


class HubShadowModelSelect(_HubBaseSelect):
    """Price model the shadow evaluation compares against (Off disables it).
    Changing it restarts the running month's comparison (history is kept)."""

    _attr_options = list(SHADOW_MODEL_LABELS.values())

    def __init__(self, coordinator: PowerControllerCoordinator) -> None:
        super().__init__(coordinator, "shadow_model", "Shadow Comparison Model")

    @property
    def current_option(self) -> str:
        return SHADOW_MODEL_LABELS.get(self.coordinator.shadow.shadow_model, "Off")

    async def async_select_option(self, option: str) -> None:
        model = next(k for k, v in SHADOW_MODEL_LABELS.items() if v == option)
        await self.coordinator.async_set_shadow_model(model)


class HubOccupancySelect(_HubBaseSelect):
    """The CURRENT situation (home and awake / sleeping / away at work / home office).

    Meant to be set by the user or by an automation (e.g. a presence/sleep function). It stays
    until changed. Mode (Home/Away/Arriving) is separate: Away ignores this selector.
    The planner uses it for the current hour(s); the time schedule is used for later hours.
    """

    _attr_icon = "mdi:account-clock"
    _attr_options = list(OCCUPANCY_LABELS.values())

    def __init__(self, coordinator: PowerControllerCoordinator) -> None:
        super().__init__(coordinator, "occupancy_select", "Occupancy")

    @property
    def current_option(self) -> str | None:
        return OCCUPANCY_LABELS.get(self.coordinator.occupancy_selected or "")

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "state_key": self.coordinator.occupancy_selected,
            "scheduled_now": self.coordinator.occupancy_scheduled_now(),
            "effective_now": self.coordinator.occupancy_state_now(),
            "ignored": self.coordinator.mode == GridMode.AWAY,
        }

    async def async_select_option(self, option: str) -> None:
        key = next((k for k, v in OCCUPANCY_LABELS.items() if v == option or k == option), None)
        if key is None:
            raise ValueError(option)
        self.coordinator.arrived_at = None             # 2.29.0: a choice made here ends the comfort after a late arrival
        await self.coordinator.async_set_occupancy(key)


class BedroomStateSelect(CoordinatorEntity[PowerControllerCoordinator], SelectEntity):
    """A bedroom's own sleep state (2.14.0): someone may go to bed before the house goes to
    Sleeping, or sleep longer than the house wakes up. *Follow the house* uses the house's
    occupancy. Since 2.25.0 a choice stays until it is changed (by hand or an automation); it no
    longer falls back to *Follow the house* by itself. Used for the current hour(s) of the plan
    and in real time."""

    _attr_icon = "mdi:bed-clock"
    _attr_options = [ROOM_STATE_LABELS[k] for k in ROOM_STATES]

    def __init__(self, coordinator: PowerControllerCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._eid = entry.entry_id
        self._attr_unique_id = f"{self._eid}_bedroom_state"
        self._attr_name = f"pc_{slugify(entry.title)}_bedroom_state"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._eid)},
            name=entry.title,
            via_device=(DOMAIN, coordinator.hub_entry.entry_id),
        )

    @property
    def current_option(self) -> str:
        return ROOM_STATE_LABELS[self.coordinator.bedroom_state(self._eid)]

    @property
    def extra_state_attributes(self) -> dict:
        return {"state_key": self.coordinator.bedroom_state(self._eid),
                "effective_now": self.coordinator.room_state_now(self._eid)}

    async def async_select_option(self, option: str) -> None:
        key = next((k for k, v in ROOM_STATE_LABELS.items() if v == option or k == option), None)
        if key is None:
            raise ValueError(option)
        await self.coordinator.async_set_bedroom_state(self._eid, key)
