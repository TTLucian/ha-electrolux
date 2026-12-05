"""Helpers for appliances discovered after platform setup."""

from collections.abc import Callable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import NEW_APPLIANCE_SIGNAL
from .models import Appliance


def new_appliance_signal(entry_id: str) -> str:
    """Return the discovery signal scoped to one config entry."""
    return f"{NEW_APPLIANCE_SIGNAL}_{entry_id}"


def async_setup_appliance_entities(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
    build_entities: Callable[[Appliance], list[Any]],
    *,
    add_empty_initial: bool = False,
    additional_initial_entities: list[Any] | None = None,
) -> None:
    """Add existing appliance entities and subscribe to future discoveries."""
    added_appliance_ids: set[str] = set()

    def _build_appliance(appliance: Appliance) -> list[Any]:
        appliance_id = appliance.pnc_id
        if appliance_id in added_appliance_ids:
            return []

        entities = build_entities(appliance)
        added_appliance_ids.add(appliance_id)
        return entities

    @callback
    def _add_appliance(appliance: Appliance) -> None:
        entities = _build_appliance(appliance)
        if entities:
            async_add_entities(entities)

    coordinator = entry.runtime_data
    initial_entities = list(additional_initial_entities or [])
    appliances_found = False
    if coordinator.data and (appliances := coordinator.data.get("appliances")):
        appliances_found = True
        for appliance in appliances.appliances.values():
            initial_entities.extend(_build_appliance(appliance))
    if initial_entities or (appliances_found and add_empty_initial):
        async_add_entities(initial_entities)

    entry.async_on_unload(
        async_dispatcher_connect(
            hass,
            new_appliance_signal(entry.entry_id),
            _add_appliance,
        )
    )
