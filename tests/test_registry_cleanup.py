"""Tests for Electrolux Custom orphaned service-device cleanup."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from homeassistant.helpers.device_registry import DeviceEntryType

from custom_components.electrolux_custom.const import DOMAIN
from custom_components.electrolux_custom.registry_cleanup import (
    async_cleanup_orphaned_cloud_service_devices,
)


def _entry(entry_id: str = "new-entry"):
    entry = MagicMock()
    entry.entry_id = entry_id
    return entry


def test_removes_only_entity_free_cloud_duplicate() -> None:
    hass = MagicMock()
    entry = _entry()

    active = SimpleNamespace(
        id="active-device",
        identifiers={(DOMAIN, "new-entry")},
        entry_type=DeviceEntryType.SERVICE,
        model="Developer Cloud API",
    )
    duplicate = SimpleNamespace(
        id="duplicate-device",
        identifiers={(DOMAIN, "legacy-entry")},
        entry_type=DeviceEntryType.SERVICE,
        model="Developer Cloud API",
    )
    populated = SimpleNamespace(
        id="populated-device",
        identifiers={(DOMAIN, "populated-entry")},
        entry_type=DeviceEntryType.SERVICE,
        model="Developer Cloud API",
    )
    official = SimpleNamespace(
        id="official-device",
        identifiers={("electrolux", "official-entry")},
        entry_type=DeviceEntryType.SERVICE,
        model="Official Model",
    )

    device_registry = MagicMock()
    device_registry.async_get_device_by_identifier.return_value = active
    entity_registry = MagicMock()

    def entities_for_device(_entity_registry, device_id):
        return [SimpleNamespace()] if device_id == "populated-device" else []

    with (
        patch(
            "custom_components.electrolux_custom.registry_cleanup.dr.async_get",
            return_value=device_registry,
        ),
        patch(
            "custom_components.electrolux_custom.registry_cleanup.er.async_get",
            return_value=entity_registry,
        ),
        patch(
            "custom_components.electrolux_custom.registry_cleanup.dr.async_entries_for_config_entry",
            return_value=[active, duplicate, populated, official],
        ),
        patch(
            "custom_components.electrolux_custom.registry_cleanup.er.async_entries_for_device",
            side_effect=lambda entity_registry, device_id: entities_for_device(
                entity_registry,
                device_id,
            ),
        ),
    ):
        assert async_cleanup_orphaned_cloud_service_devices(hass, entry) == 1

    device_registry.async_remove_device.assert_called_once_with("duplicate-device")
