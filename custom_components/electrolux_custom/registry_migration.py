"""Migrate registry ownership from the legacy Electrolux custom domain."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType

from .const import CONF_ACCESS_TOKEN, CONF_API_KEY, CONF_REFRESH_TOKEN, DOMAIN, LEGACY_DOMAIN

if TYPE_CHECKING:
    from .coordinator import ElectroluxCoordinator

_LOGGER = logging.getLogger(__package__)

_DIAGNOSTIC_SUFFIXES = ("cloud_api", "sse_stream")


def _remove_empty_duplicate_service_devices(
    registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
    entry: ConfigEntry,
) -> int:
    """Remove entity-free duplicate service devices owned by this config entry."""
    active_device = registry.async_get_device_by_identifier((DOMAIN, entry.entry_id), entry.entry_id)
    removed = 0

    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        if active_device is not None and device.id == active_device.id:
            continue
        if device.entry_type != DeviceEntryType.SERVICE:
            continue
        if getattr(device, "model", None) != "Developer Cloud API":
            continue
        if er.async_entries_for_device(entity_registry, device.id):
            continue

        registry.async_remove_device(device.id)
        removed += 1

    return removed


def _legacy_config_entry(hass: HomeAssistant, entry: ConfigEntry) -> ConfigEntry | None:
    """Find the old custom entry for the same Electrolux developer account."""
    api_key = entry.data.get(CONF_API_KEY)
    if not api_key:
        return None

    for legacy_entry in hass.config_entries.async_entries(LEGACY_DOMAIN):
        legacy_api_key = legacy_entry.data.get(CONF_API_KEY)
        has_custom_credentials = all(
            key in legacy_entry.data for key in (CONF_API_KEY, CONF_ACCESS_TOKEN, CONF_REFRESH_TOKEN)
        )
        if has_custom_credentials and legacy_api_key == api_key:
            return legacy_entry
    return None


def _migrate_device(
    registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
    legacy_entry: ConfigEntry,
    entry: ConfigEntry,
    legacy_identifier: str,
    new_identifier: str | None = None,
) -> str | None:
    """Move one legacy custom device to the new integration domain."""
    target_identifier = new_identifier or legacy_identifier
    new_device = registry.async_get_device_by_identifier((DOMAIN, target_identifier), entry.entry_id)
    legacy_device_identifier = (LEGACY_DOMAIN, legacy_identifier)
    old_device = registry.async_get_device_by_identifier(legacy_device_identifier, legacy_entry.entry_id)
    same_domain_old_device = registry.async_get_device_by_identifier(
        (DOMAIN, legacy_identifier),
        entry.entry_id,
    )

    if new_device is not None:
        if old_device is not None and old_device.id != new_device.id:
            if not er.async_entries_for_device(entity_registry, old_device.id):
                registry.async_remove_device(old_device.id)
                _LOGGER.info("Removed stale legacy duplicate device %s", legacy_identifier)
        if same_domain_old_device is not None and same_domain_old_device.id != new_device.id:
            if not er.async_entries_for_device(entity_registry, same_domain_old_device.id):
                registry.async_remove_device(same_domain_old_device.id)
                _LOGGER.info("Removed stale same-domain duplicate device %s", legacy_identifier)
        return new_device.id

    if old_device is None:
        return None

    identifiers = set(old_device.identifiers)
    identifiers.discard(legacy_device_identifier)
    identifiers.add((DOMAIN, target_identifier))
    migrated = registry.async_update_device(
        old_device.id,
        new_config_entry_id=entry.entry_id,
        new_identifiers=identifiers,
    )
    if migrated is None:
        _LOGGER.warning("Could not migrate legacy device %s", legacy_identifier)
        return None
    return migrated.id


def _migrate_entity(
    registry: er.EntityRegistry,
    legacy_entry: ConfigEntry,
    entry: ConfigEntry,
    domain: str,
    legacy_unique_id: str,
    new_unique_id: str,
    device_id: str | None,
) -> bool:
    """Move one exact legacy custom registry entry to the new platform."""
    if registry.async_get_entity_id(domain, DOMAIN, new_unique_id) is not None:
        return False

    entity_id = registry.async_get_entity_id(domain, LEGACY_DOMAIN, legacy_unique_id)
    if entity_id is None:
        return False

    old_entry = registry.async_get(entity_id)
    if old_entry is None or old_entry.config_entry_id != legacy_entry.entry_id:
        return False

    try:
        registry.async_update_entity_platform(
            entity_id,
            DOMAIN,
            new_config_entry_id=entry.entry_id,
            new_unique_id=new_unique_id,
            new_device_id=device_id if device_id is not None else old_entry.device_id,
        )
    except KeyError, ValueError:
        _LOGGER.debug("Could not migrate legacy entity %s", entity_id, exc_info=True)
        return False
    return True


def async_migrate_legacy_registry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    coordinator: ElectroluxCoordinator,
) -> int:
    """Migrate exact registry records owned by the legacy custom integration.

    The Home Assistant config-entry API cannot change an entry's domain. The user
    must therefore create an ``electrolux_custom`` entry with the same developer
    API key. This helper preserves existing device/entity IDs by moving only exact
    registry matches associated with the old custom entry. Official Electrolux
    entries are ignored because they do not use the custom developer credentials
    or the same custom unique-ID format.
    """
    try:
        entity_registry = er.async_get(hass)
        device_registry = dr.async_get(hass)
    except RuntimeError:
        return 0

    removed_duplicates = _remove_empty_duplicate_service_devices(
        device_registry,
        entity_registry,
        entry,
    )

    legacy_entry = _legacy_config_entry(hass, entry)
    if legacy_entry is None:
        if removed_duplicates:
            _LOGGER.info("Removed %d duplicate cloud service devices", removed_duplicates)
        return 0

    migrated = 0

    appliances: Any = coordinator.data.get("appliances") if coordinator.data else None
    appliance_items = getattr(appliances, "appliances", {}).values()
    for appliance in appliance_items:
        pnc_id = appliance.pnc_id
        device_id = _migrate_device(device_registry, entity_registry, legacy_entry, entry, pnc_id)
        for entity in appliance.entities:
            if _migrate_entity(
                entity_registry,
                legacy_entry,
                entry,
                entity.entity_domain,
                entity.unique_id,
                entity.unique_id,
                device_id,
            ):
                migrated += 1

    diagnostic_device_id = _migrate_device(
        device_registry,
        entity_registry,
        legacy_entry,
        entry,
        legacy_entry.entry_id,
        entry.entry_id,
    )
    for suffix in _DIAGNOSTIC_SUFFIXES:
        if _migrate_entity(
            entity_registry,
            legacy_entry,
            entry,
            "binary_sensor",
            f"{legacy_entry.entry_id}_{suffix}",
            f"{entry.entry_id}_{suffix}",
            diagnostic_device_id,
        ):
            migrated += 1

    if removed_duplicates:
        _LOGGER.info("Removed %d duplicate cloud service devices", removed_duplicates)
    if migrated:
        _LOGGER.info(
            "Migrated %d registry entries from %s to %s",
            migrated,
            LEGACY_DOMAIN,
            DOMAIN,
        )
    return migrated
