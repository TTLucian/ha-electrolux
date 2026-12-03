"""Cleanup helpers for orphaned Electrolux Custom registry devices."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType

from .const import DOMAIN

_CLOUD_DEVICE_MODEL = "Developer Cloud API"


def async_cleanup_orphaned_cloud_service_devices(
    hass: HomeAssistant,
    entry: ConfigEntry,
) -> int:
    """Remove entity-free duplicate Electrolux Cloud service devices."""
    try:
        device_registry = dr.async_get(hass)
        entity_registry = er.async_get(hass)
    except RuntimeError:
        return 0

    active_device = device_registry.async_get_device_by_identifier(
        (DOMAIN, entry.entry_id),
        entry.entry_id,
    )
    if active_device is None:
        return 0

    removed = 0
    for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id):
        if device.id == active_device.id:
            continue
        if device.entry_type != DeviceEntryType.SERVICE:
            continue
        if getattr(device, "model", None) != _CLOUD_DEVICE_MODEL:
            continue
        if not any(identifier[0] == DOMAIN for identifier in device.identifiers):
            continue
        if er.async_entries_for_device(entity_registry, device.id):
            continue

        device_registry.async_remove_device(device.id)
        removed += 1

    return removed
