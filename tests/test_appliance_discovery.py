"""Tests for runtime appliance discovery."""

import asyncio
import importlib
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.electrolux_custom.const import NEW_APPLIANCE_SIGNAL
from custom_components.electrolux_custom.coordinator import ElectroluxCoordinator
from custom_components.electrolux_custom.discovery import async_setup_appliance_entities
from custom_components.electrolux_custom.models import Appliances


def _make_coordinator() -> ElectroluxCoordinator:
    """Build the discovery-specific coordinator state."""
    with patch(
        "homeassistant.helpers.update_coordinator.DataUpdateCoordinator.__init__",
        return_value=None,
    ):
        coordinator = ElectroluxCoordinator.__new__(ElectroluxCoordinator)
    coordinator.hass = MagicMock()
    coordinator.api = MagicMock()
    coordinator.config_entry = MagicMock(entry_id="entry_1")
    coordinator.data = {"appliances": Appliances({})}
    coordinator._appliance_discovery_lock = asyncio.Lock()
    return coordinator


class TestDiscoveryPlatformHelper:
    def test_adds_existing_appliances_as_one_batch(self):
        first = MagicMock(pnc_id="APP1")
        second = MagicMock(pnc_id="APP2")
        coordinator = _make_coordinator()
        coordinator.data["appliances"] = Appliances({"APP1": first, "APP2": second})
        entry = MagicMock(runtime_data=coordinator, entry_id="entry_1")
        add_entities = MagicMock()
        build = MagicMock(side_effect=lambda appliance: [appliance.pnc_id])
        unsubscribe = MagicMock()

        with patch(
            "custom_components.electrolux_custom.discovery.async_dispatcher_connect",
            return_value=unsubscribe,
        ) as connect:
            async_setup_appliance_entities(coordinator.hass, entry, add_entities, build)

        add_entities.assert_called_once_with(["APP1", "APP2"])
        connect.assert_called_once()
        entry.async_on_unload.assert_called_once_with(unsubscribe)

    def test_dynamic_callback_adds_only_new_appliance_once(self):
        existing = MagicMock(pnc_id="APP1")
        coordinator = _make_coordinator()
        coordinator.data["appliances"] = Appliances({"APP1": existing})
        entry = MagicMock(runtime_data=coordinator, entry_id="entry_1")
        add_entities = MagicMock()
        callback = None

        def capture_connect(_hass, _signal, target):
            nonlocal callback
            callback = target
            return MagicMock()

        with patch(
            "custom_components.electrolux_custom.discovery.async_dispatcher_connect",
            side_effect=capture_connect,
        ):
            async_setup_appliance_entities(
                coordinator.hass,
                entry,
                add_entities,
                lambda appliance: [appliance.pnc_id],
            )

        add_entities.reset_mock()
        discovered = MagicMock(pnc_id="APP2")
        assert callback is not None
        callback(discovered)
        callback(discovered)

        add_entities.assert_called_once_with(["APP2"])

    def test_connects_before_any_appliance_exists(self):
        coordinator = _make_coordinator()
        entry = MagicMock(runtime_data=coordinator, entry_id="entry_1")

        with patch("custom_components.electrolux_custom.discovery.async_dispatcher_connect") as connect:
            async_setup_appliance_entities(
                coordinator.hass,
                entry,
                MagicMock(),
                lambda appliance: [appliance],
            )

        connect.assert_called_once()
        assert connect.call_args.args[1] == f"{NEW_APPLIANCE_SIGNAL}_entry_1"


class TestCoordinatorDiscovery:
    @pytest.mark.asyncio
    async def test_discovers_new_appliance_and_notifies_platforms(self):
        coordinator = _make_coordinator()
        appliance_json = {"applianceId": "APP2", "applianceData": {"applianceName": "New"}}
        appliance = MagicMock(pnc_id="APP2")

        async def setup_single(data):
            coordinator.data["appliances"].appliances["APP2"] = appliance

        coordinator._setup_single_appliance = AsyncMock(side_effect=setup_single)

        with patch("custom_components.electrolux_custom.coordinator.async_dispatcher_send") as dispatcher_send:
            added = await coordinator._discover_new_appliances([appliance_json])

        assert added == ["APP2"]
        coordinator._setup_single_appliance.assert_awaited_once_with(appliance_json)
        coordinator.api.add_appliance_listener.assert_called_once_with("APP2", coordinator.incoming_data)
        dispatcher_send.assert_called_once_with(
            coordinator.hass,
            f"{NEW_APPLIANCE_SIGNAL}_entry_1",
            appliance,
        )

    @pytest.mark.asyncio
    async def test_repeated_and_duplicate_discovery_is_idempotent(self):
        coordinator = _make_coordinator()
        appliance_json = {"applianceId": "APP2", "applianceData": {"applianceName": "New"}}

        async def setup_single(_data):
            coordinator.data["appliances"].appliances["APP2"] = MagicMock(pnc_id="APP2")

        coordinator._setup_single_appliance = AsyncMock(side_effect=setup_single)

        await asyncio.gather(
            coordinator._discover_new_appliances([appliance_json, appliance_json]),
            coordinator._discover_new_appliances([appliance_json]),
        )

        coordinator._setup_single_appliance.assert_awaited_once()
        coordinator.api.add_appliance_listener.assert_called_once()

    @pytest.mark.asyncio
    async def test_existing_appliances_are_not_recreated(self):
        coordinator = _make_coordinator()
        coordinator.data["appliances"].appliances["APP1"] = MagicMock(pnc_id="APP1")
        coordinator._setup_single_appliance = AsyncMock()

        added = await coordinator._discover_new_appliances([{"applianceId": "APP1"}])

        assert added == []
        coordinator._setup_single_appliance.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_incomplete_setup_is_not_published(self):
        coordinator = _make_coordinator()
        coordinator._setup_single_appliance = AsyncMock()

        with patch("custom_components.electrolux_custom.coordinator.async_dispatcher_send") as dispatcher_send:
            added = await coordinator._discover_new_appliances([{"applianceId": "APP2"}])

        assert added == []
        coordinator.api.add_appliance_listener.assert_not_called()
        dispatcher_send.assert_not_called()

    @pytest.mark.asyncio
    async def test_api_failure_keeps_existing_appliances_unchanged(self):
        coordinator = _make_coordinator()
        coordinator.data["appliances"].appliances["APP1"] = MagicMock(pnc_id="APP1")
        coordinator.api.get_appliances_list = AsyncMock(side_effect=RuntimeError("API down"))
        coordinator._setup_single_appliance = AsyncMock()

        added = await coordinator._discover_new_appliances()

        assert added == []
        assert "APP1" in coordinator.data["appliances"].appliances
        coordinator._setup_single_appliance.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "module_name",
    [
        "binary_sensor",
        "button",
        "climate",
        "fan",
        "humidifier",
        "image",
        "light",
        "number",
        "select",
        "sensor",
        "switch",
        "text",
        "vacuum",
    ],
)
async def test_every_platform_subscribes_to_new_appliances(module_name):
    module = importlib.import_module(f"custom_components.electrolux_custom.{module_name}")
    coordinator = _make_coordinator()
    coordinator.data = {}
    entry = MagicMock(runtime_data=coordinator, entry_id="entry_1")
    setup_helper = MagicMock()

    patches = [
        patch.object(module, "async_setup_appliance_entities", setup_helper),
    ]
    if module_name == "vacuum":
        patches.append(patch.object(module, "async_get_current_platform"))

    from contextlib import ExitStack

    with ExitStack() as stack:
        for item in patches:
            stack.enter_context(item)
        await module.async_setup_entry(coordinator.hass, entry, MagicMock())

    setup_helper.assert_called_once()
