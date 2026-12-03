"""Tests for migration from the legacy Electrolux custom domain."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from homeassistant.helpers.device_registry import DeviceEntryType

from custom_components.electrolux_custom.const import DOMAIN, LEGACY_DOMAIN
from custom_components.electrolux_custom.registry_migration import async_migrate_legacy_registry


def _entry(entry_id: str, api_key: str | None = None):
    entry = MagicMock()
    entry.entry_id = entry_id
    entry.data = {"api_key": api_key} if api_key else {}
    return entry


def test_migrates_only_matching_legacy_registry_records() -> None:
    """Exact legacy device/entity records are re-owned by the new domain."""
    hass = MagicMock()
    entry = _entry("new-entry", "same-api-key")
    legacy_entry = _entry("legacy-entry", "same-api-key")
    legacy_entry.data.update(
        {
            "access_token": "legacy-access-token",
            "refresh_token": "legacy-refresh-token",
        }
    )
    official_entry = _entry("official-entry")
    hass.config_entries.async_entries.return_value = [official_entry, legacy_entry]

    appliance = SimpleNamespace(
        pnc_id="appliance-id",
        entities=[SimpleNamespace(entity_domain="number", unique_id="custom-entity-id")],
    )
    appliances = SimpleNamespace(appliances={"appliance-id": appliance})
    coordinator = MagicMock()
    coordinator.data = {"appliances": appliances}

    appliance_device = SimpleNamespace(
        id="legacy-appliance-device",
        identifiers={(LEGACY_DOMAIN, "appliance-id")},
    )
    cloud_device = SimpleNamespace(
        id="legacy-cloud-device",
        identifiers={(LEGACY_DOMAIN, "legacy-entry")},
    )
    new_appliance_device = SimpleNamespace(id="new-appliance-device")
    new_cloud_device = SimpleNamespace(id="new-cloud-device")
    device_registry = MagicMock()

    def get_device(identifier, config_entry_id):
        if config_entry_id == "legacy-entry" and identifier == (LEGACY_DOMAIN, "appliance-id"):
            return appliance_device
        if config_entry_id == "legacy-entry" and identifier == (LEGACY_DOMAIN, "legacy-entry"):
            return cloud_device
        return None

    device_registry.async_get_device_by_identifier.side_effect = get_device
    device_registry.async_update_device.side_effect = [new_appliance_device, new_cloud_device]

    regular_record = SimpleNamespace(config_entry_id="legacy-entry", device_id="legacy-appliance-device")
    cloud_record = SimpleNamespace(config_entry_id="legacy-entry", device_id="legacy-cloud-device")
    entity_registry = MagicMock()
    entity_ids = {
        ("number", LEGACY_DOMAIN, "custom-entity-id"): "number.preserved",
        ("binary_sensor", LEGACY_DOMAIN, "legacy-entry_cloud_api"): "binary_sensor.cloud",
        ("binary_sensor", LEGACY_DOMAIN, "legacy-entry_sse_stream"): "binary_sensor.stream",
    }
    entity_registry.async_get_entity_id.side_effect = lambda domain, platform, unique_id: entity_ids.get(
        (domain, platform, unique_id)
    )
    entity_registry.async_get.side_effect = lambda entity_id: {
        "number.preserved": regular_record,
        "binary_sensor.cloud": cloud_record,
        "binary_sensor.stream": cloud_record,
    }.get(entity_id)

    with (
        patch("custom_components.electrolux_custom.registry_migration.dr.async_get", return_value=device_registry),
        patch("custom_components.electrolux_custom.registry_migration.er.async_get", return_value=entity_registry),
    ):
        assert async_migrate_legacy_registry(hass, entry, coordinator) == 3

    assert device_registry.async_update_device.call_count == 2
    assert entity_registry.async_update_entity_platform.call_count == 3
    entity_registry.async_update_entity_platform.assert_any_call(
        "number.preserved",
        DOMAIN,
        new_config_entry_id="new-entry",
        new_unique_id="custom-entity-id",
        new_device_id="new-appliance-device",
    )
    entity_registry.async_update_entity_platform.assert_any_call(
        "binary_sensor.cloud",
        DOMAIN,
        new_config_entry_id="new-entry",
        new_unique_id="new-entry_cloud_api",
        new_device_id="new-cloud-device",
    )


def test_rerun_removes_exact_stale_duplicate_cloud_device() -> None:
    """An already-migrated cloud device does not leave an empty legacy duplicate."""
    hass = MagicMock()
    entry = _entry("new-entry", "same-api-key")
    legacy_entry = _entry("legacy-entry", "same-api-key")
    legacy_entry.data.update(
        {
            "access_token": "legacy-access-token",
            "refresh_token": "legacy-refresh-token",
        }
    )
    hass.config_entries.async_entries.return_value = [legacy_entry]

    coordinator = MagicMock()
    coordinator.data = {"appliances": SimpleNamespace(appliances={})}

    old_cloud_device = SimpleNamespace(
        id="legacy-cloud-device",
        identifiers={(LEGACY_DOMAIN, "legacy-entry")},
    )
    new_cloud_device = SimpleNamespace(
        id="new-cloud-device",
        identifiers={(DOMAIN, "new-entry")},
    )
    device_registry = MagicMock()

    def get_device(identifier, config_entry_id):
        if config_entry_id == "legacy-entry" and identifier == (LEGACY_DOMAIN, "legacy-entry"):
            return old_cloud_device
        if config_entry_id == "new-entry" and identifier == (DOMAIN, "new-entry"):
            return new_cloud_device
        return None

    device_registry.async_get_device_by_identifier.side_effect = get_device

    entity_registry = MagicMock()
    entity_registry.async_get_entity_id.side_effect = lambda domain, platform, unique_id: {
        ("binary_sensor", LEGACY_DOMAIN, "legacy-entry_cloud_api"): "binary_sensor.old_cloud_api",
        ("binary_sensor", LEGACY_DOMAIN, "legacy-entry_sse_stream"): "binary_sensor.old_cloud_stream",
        ("binary_sensor", DOMAIN, "new-entry_cloud_api"): "binary_sensor.cloud_api",
        ("binary_sensor", DOMAIN, "new-entry_sse_stream"): "binary_sensor.cloud_stream",
    }.get((domain, platform, unique_id))
    entity_registry.async_get.side_effect = lambda entity_id: None

    with (
        patch("custom_components.electrolux_custom.registry_migration.dr.async_get", return_value=device_registry),
        patch("custom_components.electrolux_custom.registry_migration.er.async_get", return_value=entity_registry),
        patch(
            "custom_components.electrolux_custom.registry_migration.er.async_entries_for_device",
            return_value=[],
        ),
    ):
        assert async_migrate_legacy_registry(hass, entry, coordinator) == 0

    device_registry.async_remove_device.assert_called_once_with("legacy-cloud-device")


def test_rerun_removes_same_domain_legacy_identifier_duplicate() -> None:
    """Remove an entity-free same-domain cloud device under the legacy entry ID."""
    hass = MagicMock()
    entry = _entry("new-entry", "same-api-key")
    legacy_entry = _entry("legacy-entry", "same-api-key")
    legacy_entry.data.update(
        {
            "access_token": "legacy-access-token",
            "refresh_token": "legacy-refresh-token",
        }
    )
    hass.config_entries.async_entries.return_value = [legacy_entry]

    coordinator = MagicMock()
    coordinator.data = {"appliances": SimpleNamespace(appliances={})}

    stale_device = SimpleNamespace(
        id="same-domain-stale-device",
        identifiers={(DOMAIN, "legacy-entry")},
    )
    active_device = SimpleNamespace(
        id="same-domain-active-device",
        identifiers={(DOMAIN, "new-entry")},
    )
    device_registry = MagicMock()

    def get_device(identifier, config_entry_id):
        if config_entry_id == "new-entry" and identifier == (DOMAIN, "new-entry"):
            return active_device
        if config_entry_id == "new-entry" and identifier == (DOMAIN, "legacy-entry"):
            return stale_device
        return None

    device_registry.async_get_device_by_identifier.side_effect = get_device
    entity_registry = MagicMock()

    with (
        patch("custom_components.electrolux_custom.registry_migration.dr.async_get", return_value=device_registry),
        patch("custom_components.electrolux_custom.registry_migration.er.async_get", return_value=entity_registry),
        patch(
            "custom_components.electrolux_custom.registry_migration.er.async_entries_for_device",
            return_value=[],
        ),
    ):
        assert async_migrate_legacy_registry(hass, entry, coordinator) == 0

    device_registry.async_remove_device.assert_called_once_with("same-domain-stale-device")


def test_removes_orphaned_same_domain_cloud_device_after_legacy_entry_removed() -> None:
    """Clean an empty same-domain cloud duplicate after the legacy entry is gone."""
    hass = MagicMock()
    entry = _entry("new-entry", "same-api-key")
    hass.config_entries.async_entries.return_value = []

    coordinator = MagicMock()
    coordinator.data = {"appliances": SimpleNamespace(appliances={})}

    stale_device = SimpleNamespace(
        id="same-domain-stale-device",
        identifiers={(DOMAIN, "legacy-entry")},
        entry_type=DeviceEntryType.SERVICE,
        model="Developer Cloud API",
    )
    active_device = SimpleNamespace(
        id="same-domain-active-device",
        identifiers={(DOMAIN, "new-entry")},
        entry_type=DeviceEntryType.SERVICE,
        model="Developer Cloud API",
    )
    device_registry = MagicMock()
    device_registry.async_get_device_by_identifier.return_value = active_device

    entity_registry = MagicMock()

    with (
        patch("custom_components.electrolux_custom.registry_migration.dr.async_get", return_value=device_registry),
        patch("custom_components.electrolux_custom.registry_migration.er.async_get", return_value=entity_registry),
        patch(
            "custom_components.electrolux_custom.registry_migration.dr.async_entries_for_config_entry",
            return_value=[stale_device, active_device],
        ),
        patch(
            "custom_components.electrolux_custom.registry_migration.er.async_entries_for_device",
            return_value=[],
        ),
    ):
        assert async_migrate_legacy_registry(hass, entry, coordinator) == 0

    device_registry.async_remove_device.assert_called_once_with("same-domain-stale-device")


def test_does_not_migrate_unrelated_official_entry() -> None:
    """An Electrolux-domain entry without custom developer credentials is ignored."""
    hass = MagicMock()
    entry = _entry("new-entry", "custom-api-key")
    hass.config_entries.async_entries.return_value = [_entry("official-entry", "custom-api-key")]
    coordinator = MagicMock()
    coordinator.data = {"appliances": SimpleNamespace(appliances={})}

    with (
        patch("custom_components.electrolux_custom.registry_migration.dr.async_get") as get_device_registry,
        patch("custom_components.electrolux_custom.registry_migration.er.async_get") as get_entity_registry,
        patch(
            "custom_components.electrolux_custom.registry_migration.dr.async_entries_for_config_entry",
            return_value=[],
        ),
    ):
        assert async_migrate_legacy_registry(hass, entry, coordinator) == 0

    device_registry = get_device_registry.return_value
    entity_registry = get_entity_registry.return_value
    device_registry.async_remove_device.assert_not_called()
    device_registry.async_update_device.assert_not_called()
    entity_registry.async_update_entity_platform.assert_not_called()
