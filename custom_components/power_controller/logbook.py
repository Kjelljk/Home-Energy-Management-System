"""Signs Power Controller's commands in Home Assistant's logbook (2.29.0).

Every command carries a context whose first event is ``power_controller_command``. When the device
reports the change back at once, the logbook shows it as triggered by Power Controller."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.core import Event, HomeAssistant, callback

from .const import DOMAIN, EVENT_COMMAND


@callback
def async_describe_events(hass: HomeAssistant,
                          async_describe_event: Callable[[str, str, Callable[[Event], dict[str, Any]]], None]) -> None:
    @callback
    def describe(event: Event) -> dict[str, Any]:
        return {"name": "Power Controller", "message": event.data.get("message") or "sent a command",
                "entity_id": event.data.get("entity_id")}

    async_describe_event(DOMAIN, EVENT_COMMAND, describe)
