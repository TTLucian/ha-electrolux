"""Tests for vacuum.py - ElectroluxVacuum entity."""

from __future__ import annotations

from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.vacuum.const import VacuumActivity, VacuumEntityFeature
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from custom_components.electrolux_custom.const import VACUUM
from custom_components.electrolux_custom.vacuum import ElectroluxVacuum


def _make_coordinator(battery_min=1, battery_max=6):
    coordinator = MagicMock()
    coordinator.hass = MagicMock()
    coordinator.config_entry = MagicMock()
    appliance_data = MagicMock()
    appliance_data.capabilities = {
        "CleaningCommand": {
            "access": "readwrite",
            "type": "string",
            "values": {
                "play": {},
                "stop": {},
                "pause": {},
                "home": {},
            },
        },
        "powerMode": {
            "access": "readwrite",
            "type": "int",
            "min": 1,
            "max": 3,
        },
        "batteryStatus": {
            "access": "read",
            "type": "int",
            "min": battery_min,
            "max": battery_max,
        },
    }
    appliance = MagicMock()
    appliance.data = appliance_data
    appliances = MagicMock()
    appliances.appliances = {"RVC_PNC": appliance}
    appliances.get_appliance.return_value = appliance
    coordinator.data = {"appliances": appliances}
    return coordinator


def _make_purei9_vacuum(battery_min=1, battery_max=6, battery_status=5, robot_status=10) -> ElectroluxVacuum:
    coordinator = _make_coordinator(battery_min=battery_min, battery_max=battery_max)
    vacuum = ElectroluxVacuum(
        coordinator=coordinator,
        name="Test Vacuum",
        config_entry=coordinator.config_entry,
        pnc_id="RVC_PNC",
        entity_type=VACUUM,
        entity_name="vacuum",
        entity_attr="vacuum",
        entity_source=None,
        capability={},
        unit=None,
        device_class=None,
        entity_category=None,
        icon="mdi:robot-vacuum",
        catalog_entry=None,
        appliance_type="PUREi9",
    )
    vacuum.hass = coordinator.hass
    vacuum.appliance_status = {
        "properties": {
            "reported": {
                "robotStatus": robot_status,
                "powerMode": 2,
                "batteryStatus": battery_status,
            }
        }
    }
    vacuum.reported_state = vacuum.appliance_status["properties"]["reported"]
    return vacuum


def _make_purei9_gen1_vacuum(battery_status=5, robot_status=10, eco_mode=True) -> ElectroluxVacuum:
    """Create a gen 1 Pure i9 vacuum (ecoMode boolean, no powerMode in state)."""
    coordinator = _make_coordinator()
    vacuum = ElectroluxVacuum(
        coordinator=coordinator,
        name="Test Vacuum Gen1",
        config_entry=coordinator.config_entry,
        pnc_id="RVC_PNC_GEN1",
        entity_type=VACUUM,
        entity_name="vacuum",
        entity_attr="vacuum",
        entity_source=None,
        capability={},
        unit=None,
        device_class=None,
        entity_category=None,
        icon="mdi:robot-vacuum",
        catalog_entry=None,
        appliance_type="PUREi9",
    )
    vacuum.hass = coordinator.hass
    vacuum.appliance_status = {
        "properties": {
            "reported": {
                "robotStatus": robot_status,
                "ecoMode": eco_mode,
                "batteryStatus": battery_status,
            }
        }
    }
    vacuum.reported_state = vacuum.appliance_status["properties"]["reported"]
    return vacuum


def _make_modern_vacuum(
    battery_status=50, state="idle", in_charger=False, appliance_type="Gordias"
) -> ElectroluxVacuum:
    coordinator = _make_coordinator(battery_min=0, battery_max=100)
    vacuum = ElectroluxVacuum(
        coordinator=coordinator,
        name="Test Vacuum Modern",
        config_entry=coordinator.config_entry,
        pnc_id="RVC_MODERN_PNC",
        entity_type=VACUUM,
        entity_name="vacuum",
        entity_attr="vacuum",
        entity_source=None,
        capability={},
        unit=None,
        device_class=None,
        entity_category=None,
        icon="mdi:robot-vacuum",
        catalog_entry=None,
        appliance_type=appliance_type,
    )
    vacuum.hass = coordinator.hass
    vacuum.appliance_status = {
        "properties": {
            "reported": {
                "state": state,
                "vacuumMode": "energySaving",
                "batteryStatus": battery_status,
                "inCharger": in_charger,
            }
        }
    }
    vacuum.reported_state = vacuum.appliance_status["properties"]["reported"]
    return vacuum


class TestElectroluxVacuumPurei9:
    def test_fan_speed_list_uses_human_readable_labels(self):
        vacuum = _make_purei9_vacuum()

        assert vacuum.fan_speed_list == ["Quiet", "Smart", "Power"]

    def test_fan_speed_list_respects_device_capability_range(self):
        """fan_speed_list only includes modes within the device's capability range."""
        vacuum = _make_purei9_vacuum()
        # Simulate a device that only supports powerMode 1-2 (e.g. ECO + Standard)
        vacuum.get_appliance.data.get_capability = lambda key: (
            {"access": "readwrite", "type": "int", "min": 1, "max": 2}
            if key == "powerMode"
            else vacuum.get_appliance.data.capabilities.get(key)
        )

        assert vacuum.fan_speed_list == ["Quiet", "Smart"]

    def test_battery_level_scales_purei9_levels_to_percentage(self):
        vacuum = _make_purei9_vacuum()

        assert vacuum.battery_level == 80

    def test_battery_level_preserves_true_percentage_ranges(self):
        vacuum = _make_purei9_vacuum(battery_min=1, battery_max=100, battery_status=80)

        assert vacuum.battery_level == 80

    @pytest.mark.asyncio
    async def test_async_set_fan_speed_sends_numeric_power_mode(self):
        vacuum = _make_purei9_vacuum()

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_set_fan_speed("3")

        mock_execute.assert_awaited_once()
        call = mock_execute.await_args
        assert call is not None
        _, _, command, attr, _, _ = call.args
        assert attr == "powerMode"
        assert command == {"powerMode": 3}

    def test_activity_returns_cleaning_for_robot_status_1(self):
        """PUREi9 status 1 = cleaning."""
        vacuum = _make_purei9_vacuum(robot_status=1)
        assert vacuum.activity == VacuumActivity.CLEANING

    def test_activity_returns_paused_for_robot_status_2(self):
        """PUREi9 status 2 = paused cleaning."""
        vacuum = _make_purei9_vacuum(robot_status=2)
        assert vacuum.activity == VacuumActivity.PAUSED

    def test_activity_returns_error_for_robot_status_11(self):
        """PUREi9 status 11 = error."""
        vacuum = _make_purei9_vacuum(robot_status=11)
        assert vacuum.activity == VacuumActivity.ERROR

    @pytest.mark.parametrize(
        ("robot_status", "expected"),
        [
            (5, VacuumActivity.RETURNING),  # returning to the dock
            (6, VacuumActivity.PAUSED),  # paused returning
            (7, VacuumActivity.RETURNING),  # returning for pitstop
            (8, VacuumActivity.PAUSED),  # paused returning for pitstop
            (12, VacuumActivity.DOCKED),  # pitstop
            (13, VacuumActivity.IDLE),  # manual steering
            (14, VacuumActivity.IDLE),  # firmware upgrade
        ],
    )
    def test_activity_for_return_and_service_statuses(self, robot_status, expected):
        """PUREi9 status 5-8 are the return-to-dock states, 13/14 manual steering / firmware upgrade."""
        vacuum = _make_purei9_vacuum(robot_status=robot_status)
        assert vacuum.activity == expected

    def test_activity_returns_docked_for_robot_status_9(self):
        """PUREi9 status 9 = docked."""
        vacuum = _make_purei9_vacuum(robot_status=9)
        assert vacuum.activity == VacuumActivity.DOCKED

    def test_activity_returns_none_for_invalid_robot_status(self) -> None:
        """Invalid robotStatus value returns None."""
        vacuum = _make_purei9_vacuum()
        status: dict[str, Any] = cast(dict, vacuum.appliance_status)
        if "properties" in status and "reported" in status["properties"]:
            status["properties"]["reported"]["robotStatus"] = "invalid"
            vacuum.reported_state = status["properties"]["reported"]
            assert vacuum.activity is None

    def test_activity_returns_none_when_robot_status_missing(self) -> None:
        """Missing robotStatus returns None."""
        vacuum = _make_purei9_vacuum()
        status: dict[str, Any] = cast(dict, vacuum.appliance_status)
        if "properties" in status and "reported" in status["properties"]:
            del status["properties"]["reported"]["robotStatus"]
            vacuum.reported_state = status["properties"]["reported"]
            assert vacuum.activity is None

    @pytest.mark.asyncio
    async def test_async_start_sends_play_command(self):
        """PUREi9 start sends CleaningCommand=play."""
        vacuum = _make_purei9_vacuum()

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_start()

        call = mock_execute.await_args
        assert call is not None
        _, _, command, attr, _, _ = call.args
        assert attr == "CleaningCommand"
        assert command == {"CleaningCommand": "play"}

    @pytest.mark.asyncio
    async def test_async_stop_sends_stop_command(self):
        """PUREi9 stop sends CleaningCommand=stop."""
        vacuum = _make_purei9_vacuum()

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_stop()

        call = mock_execute.await_args
        assert call is not None
        _, _, command, attr, _, _ = call.args
        assert attr == "CleaningCommand"
        assert command == {"CleaningCommand": "stop"}

    @pytest.mark.asyncio
    async def test_async_pause_sends_pause_command(self):
        """PUREi9 pause sends CleaningCommand=pause."""
        vacuum = _make_purei9_vacuum()

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_pause()

        call = mock_execute.await_args
        assert call is not None
        _, _, command, attr, _, _ = call.args
        assert attr == "CleaningCommand"
        assert command == {"CleaningCommand": "pause"}

    @pytest.mark.asyncio
    async def test_async_return_to_base_sends_home_command(self):
        """PUREi9 return to base sends CleaningCommand=home."""
        vacuum = _make_purei9_vacuum()

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_return_to_base()

        call = mock_execute.await_args
        assert call is not None
        _, _, command, attr, _, _ = call.args
        assert attr == "CleaningCommand"
        assert command == {"CleaningCommand": "home"}

    def test_battery_level_returns_none_for_invalid_battery_status(self) -> None:
        """Invalid batteryStatus value returns None."""
        vacuum = _make_purei9_vacuum()
        status: dict[str, Any] = cast(dict, vacuum.appliance_status)
        if "properties" in status and "reported" in status["properties"]:
            status["properties"]["reported"]["batteryStatus"] = "invalid"
            vacuum.reported_state = status["properties"]["reported"]
            assert vacuum.battery_level is None

    def test_battery_level_returns_none_when_battery_missing(self) -> None:
        """Missing batteryStatus returns None."""
        vacuum = _make_purei9_vacuum()
        status: dict[str, Any] = cast(dict, vacuum.appliance_status)
        if "properties" in status and "reported" in status["properties"]:
            del status["properties"]["reported"]["batteryStatus"]
            vacuum.reported_state = status["properties"]["reported"]
            assert vacuum.battery_level is None

    def test_fan_speed_returns_mapped_label(self):
        """fan_speed property returns human-readable label for current powerMode."""
        vacuum = _make_purei9_vacuum()
        # powerMode is 2 in the test fixture, which maps to "Smart"
        assert vacuum.fan_speed == "Smart"

    def test_supported_features_includes_all_expected_features(self):
        """Vacuum supports start, stop, pause, return_home, fan_speed."""
        vacuum = _make_purei9_vacuum()
        features = vacuum.supported_features
        assert features & VacuumEntityFeature.START
        assert features & VacuumEntityFeature.STOP
        assert features & VacuumEntityFeature.PAUSE
        assert features & VacuumEntityFeature.RETURN_HOME
        assert features & VacuumEntityFeature.FAN_SPEED


class TestElectroluxVacuumPurei9Gen1:
    """Test gen 1 Pure i9 (original) that uses boolean ecoMode.

    Gen 1 devices report ecoMode (boolean) in state but NOT powerMode (int).
    The API still reports a powerMode capability (min=1, max=3) for both gens,
    so detection is based on the reported state, not capabilities.
    """

    def test_is_purei9_gen1_true_when_eco_mode_present(self):
        vacuum = _make_purei9_gen1_vacuum(eco_mode=True)
        assert vacuum._is_purei9_gen1 is True

    def test_is_purei9_gen1_true_when_eco_mode_false(self):
        """ecoMode=False is still a valid gen 1 state (Power mode)."""
        vacuum = _make_purei9_gen1_vacuum(eco_mode=False)
        assert vacuum._is_purei9_gen1 is True

    def test_is_purei9_gen1_false_when_power_mode_present(self):
        """Gen 2 devices have powerMode in state — not gen 1."""
        vacuum = _make_purei9_vacuum()
        assert vacuum._is_purei9_gen1 is False

    def test_is_purei9_gen1_false_for_modern(self):
        vacuum = _make_modern_vacuum()
        assert vacuum._is_purei9_gen1 is False

    def test_fan_speed_list_returns_two_modes(self):
        """Gen 1 only has Eco and Power (no Standard)."""
        vacuum = _make_purei9_gen1_vacuum()
        assert vacuum.fan_speed_list == ["Eco", "Power"]

    def test_fan_speed_returns_eco_when_eco_mode_true(self):
        vacuum = _make_purei9_gen1_vacuum(eco_mode=True)
        assert vacuum.fan_speed == "Eco"

    def test_fan_speed_returns_power_when_eco_mode_false(self):
        vacuum = _make_purei9_gen1_vacuum(eco_mode=False)
        assert vacuum.fan_speed == "Power"

    def test_fan_speed_returns_none_when_eco_mode_missing(self) -> None:
        vacuum = _make_purei9_gen1_vacuum()
        status: dict[str, Any] = cast(dict, vacuum.appliance_status)
        if "properties" in status and "reported" in status["properties"]:
            del status["properties"]["reported"]["ecoMode"]
            vacuum.reported_state = status["properties"]["reported"]
        assert vacuum.fan_speed is None

    @pytest.mark.asyncio
    async def test_set_fan_speed_eco_sends_power_mode_1(self):
        """Setting Eco sends powerMode=1 (API rejects direct ecoMode writes)."""
        vacuum = _make_purei9_gen1_vacuum(eco_mode=False)

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_set_fan_speed("Eco")

        call = mock_execute.await_args
        assert call is not None
        _, _, command, attr, _, _ = call.args
        assert attr == "powerMode"
        assert command == {"powerMode": 1}

    @pytest.mark.asyncio
    async def test_set_fan_speed_power_sends_power_mode_3(self):
        """Setting Power sends powerMode=3."""
        vacuum = _make_purei9_gen1_vacuum(eco_mode=True)

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_set_fan_speed("Power")

        call = mock_execute.await_args
        assert call is not None
        _, _, command, attr, _, _ = call.args
        assert attr == "powerMode"
        assert command == {"powerMode": 3}

    @pytest.mark.asyncio
    async def test_set_fan_speed_eco_updates_eco_mode_optimistically(self):
        """After setting Eco, ecoMode is optimistically set to True."""
        vacuum = _make_purei9_gen1_vacuum(eco_mode=False)
        vacuum._apply_optimistic_update = MagicMock()

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ):
            await vacuum.async_set_fan_speed("Eco")

        # Should optimistically update ecoMode (not powerMode)
        calls = vacuum._apply_optimistic_update.call_args_list
        assert any(c.args[0] == "ecoMode" and c.args[1] is True for c in calls)

    @pytest.mark.asyncio
    async def test_set_fan_speed_power_updates_eco_mode_optimistically(self):
        """After setting Power, ecoMode is optimistically set to False."""
        vacuum = _make_purei9_gen1_vacuum(eco_mode=True)
        vacuum._apply_optimistic_update = MagicMock()

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ):
            await vacuum.async_set_fan_speed("Power")

        calls = vacuum._apply_optimistic_update.call_args_list
        assert any(c.args[0] == "ecoMode" and c.args[1] is False for c in calls)

    @pytest.mark.asyncio
    async def test_set_fan_speed_invalid_label_does_not_send(self):
        """Invalid fan speed label is rejected without sending a command."""
        vacuum = _make_purei9_gen1_vacuum()

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_set_fan_speed("Standard")

        mock_execute.assert_not_awaited()

    def test_battery_level_scales_gen1_levels(self):
        """Gen 1 battery (1-6) is scaled to percentage."""
        vacuum = _make_purei9_gen1_vacuum(battery_status=5)
        assert vacuum.battery_level == 80

    def test_activity_returns_docked_for_gen1(self):
        """Gen 1 robot status 10 = sleeping/docked."""
        vacuum = _make_purei9_gen1_vacuum(robot_status=10)
        assert vacuum.activity == VacuumActivity.DOCKED


class TestElectroluxVacuumModern:
    """Test modern appliance types (Cybele, Gordias, 700series)."""

    def test_fan_speed_list_returns_modern_values(self):
        vacuum = _make_modern_vacuum()
        assert vacuum.fan_speed_list == ["energySaving", "max"]

    def test_activity_returns_cleaning_for_in_progress_state(self):
        vacuum = _make_modern_vacuum(state="inProgress")
        assert vacuum.activity == VacuumActivity.CLEANING

    def test_activity_returns_cleaning_for_mopping_state(self):
        vacuum = _make_modern_vacuum(state="mopping")
        assert vacuum.activity == VacuumActivity.CLEANING

    def test_activity_returns_cleaning_for_pit_stop_state(self):
        vacuum = _make_modern_vacuum(state="pitStop")
        assert vacuum.activity == VacuumActivity.CLEANING

    def test_activity_returns_docked_for_station_action(self):
        vacuum = _make_modern_vacuum(state="stationAction")
        assert vacuum.activity == VacuumActivity.DOCKED

    def test_activity_returns_returning_for_going_home(self):
        vacuum = _make_modern_vacuum(state="goingHome")
        assert vacuum.activity == VacuumActivity.RETURNING

    def test_activity_returns_paused_for_paused_state(self):
        vacuum = _make_modern_vacuum(state="paused")
        assert vacuum.activity == VacuumActivity.PAUSED

    def test_activity_returns_idle_when_not_in_charger(self):
        vacuum = _make_modern_vacuum(state="idle", in_charger=False)
        assert vacuum.activity == VacuumActivity.IDLE

    def test_activity_returns_docked_when_idle_and_in_charger(self):
        vacuum = _make_modern_vacuum(state="idle", in_charger=True)
        assert vacuum.activity == VacuumActivity.DOCKED

    def test_activity_returns_docked_when_sleeping_and_in_charger(self):
        vacuum = _make_modern_vacuum(state="sleeping", in_charger=True)
        assert vacuum.activity == VacuumActivity.DOCKED

    def test_activity_returns_idle_when_sleeping_not_in_charger(self):
        vacuum = _make_modern_vacuum(state="sleeping", in_charger=False)
        assert vacuum.activity == VacuumActivity.IDLE

    def test_activity_returns_none_for_unknown_state(self):
        vacuum = _make_modern_vacuum(state="unknown_state")
        assert vacuum.activity is None

    def test_activity_returns_none_when_state_missing(self) -> None:
        vacuum = _make_modern_vacuum()
        status: dict[str, Any] = cast(dict, vacuum.appliance_status)
        if "properties" in status and "reported" in status["properties"]:
            del status["properties"]["reported"]["state"]
            vacuum.reported_state = status["properties"]["reported"]
            assert vacuum.activity is None

    @pytest.mark.asyncio
    async def test_async_start_sends_start_global_clean_when_not_paused(self):
        """Modern start sends cleaningCommand=startGlobalClean when not paused."""
        vacuum = _make_modern_vacuum(state="idle")

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_start()

        call = mock_execute.await_args
        assert call is not None
        _, _, command, attr, _, _ = call.args
        assert attr == "cleaningCommand"
        assert command == {"cleaningCommand": "startGlobalClean"}

    @pytest.mark.asyncio
    async def test_async_start_sends_resume_clean_when_paused(self):
        """Modern start sends cleaningCommand=resumeClean when paused."""
        vacuum = _make_modern_vacuum(state="paused")

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_start()

        call = mock_execute.await_args
        assert call is not None
        _, _, command, attr, _, _ = call.args
        assert attr == "cleaningCommand"
        assert command == {"cleaningCommand": "resumeClean"}

    @pytest.mark.asyncio
    async def test_async_stop_sends_stop_clean_command(self):
        """Modern stop sends cleaningCommand=stopClean."""
        vacuum = _make_modern_vacuum()

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_stop()

        call = mock_execute.await_args
        assert call is not None
        _, _, command, attr, _, _ = call.args
        assert attr == "cleaningCommand"
        assert command == {"cleaningCommand": "stopClean"}

    @pytest.mark.asyncio
    async def test_async_pause_sends_pause_clean_command(self):
        """Modern pause sends cleaningCommand=pauseClean."""
        vacuum = _make_modern_vacuum()

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_pause()

        call = mock_execute.await_args
        assert call is not None
        _, _, command, attr, _, _ = call.args
        assert attr == "cleaningCommand"
        assert command == {"cleaningCommand": "pauseClean"}

    @pytest.mark.asyncio
    async def test_async_return_to_base_sends_go_to_charger_command(self):
        """Modern return to base sends cleaningCommand=startGoToCharger."""
        vacuum = _make_modern_vacuum()

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_return_to_base()

        call = mock_execute.await_args
        assert call is not None
        _, _, command, attr, _, _ = call.args
        assert attr == "cleaningCommand"
        assert command == {"cleaningCommand": "startGoToCharger"}

    @pytest.mark.asyncio
    async def test_async_set_fan_speed_sends_vacuum_mode_string(self):
        """Modern set fan speed sends vacuumMode as string."""
        vacuum = _make_modern_vacuum()

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_set_fan_speed("max")

        call = mock_execute.await_args
        assert call is not None
        _, _, command, attr, _, _ = call.args
        assert attr == "vacuumMode"
        assert command == {"vacuumMode": "max"}

    def test_fan_speed_returns_current_vacuum_mode(self):
        """fan_speed property returns current vacuumMode."""
        vacuum = _make_modern_vacuum()
        assert vacuum.fan_speed == "energySaving"

    def test_battery_level_returns_direct_percentage(self):
        """Modern battery (0-100 range) returns value directly."""
        vacuum = _make_modern_vacuum(battery_status=75)
        assert vacuum.battery_level == 75

    def test_entity_domain_returns_vacuum(self):
        """Entity domain is VACUUM."""
        vacuum = _make_modern_vacuum()
        assert vacuum.entity_domain == "vacuum"


class TestElectroluxVacuumAsyncSetupEntry:
    """Test async_setup_entry platform setup."""

    @pytest.fixture(autouse=True)
    def mock_platform(self):
        with patch("custom_components.electrolux_custom.vacuum.async_get_current_platform") as mock:
            yield mock

    @pytest.mark.asyncio
    async def test_async_setup_entry_creates_entities_for_rvc_types(self):
        """async_setup_entry creates vacuum entities for RVC appliance types."""
        from custom_components.electrolux_custom.vacuum import async_setup_entry

        hass = MagicMock()
        entry = MagicMock()
        async_add_entities = MagicMock()

        # Setup coordinator with RVC appliance
        coordinator = MagicMock()
        coordinator.data = {}
        appliance = MagicMock()
        appliance.appliance_type = "Gordias"
        appliance.name = "My Robot"
        appliance.pnc_id = "RVC_PNC_123"
        appliances = MagicMock()
        appliances.appliances = {"app1": appliance}
        coordinator.data["appliances"] = appliances
        entry.runtime_data = coordinator

        with patch("custom_components.electrolux_custom.vacuum.ElectroluxVacuum") as mock_vacuum_class:
            await async_setup_entry(hass, entry, async_add_entities)

        mock_vacuum_class.assert_called_once()
        async_add_entities.assert_called_once()
        entities = async_add_entities.call_args[0][0]
        assert len(entities) == 1

    @pytest.mark.asyncio
    async def test_async_setup_entry_skips_non_rvc_appliances(self):
        """async_setup_entry skips appliances that are not RVC types."""
        from custom_components.electrolux_custom.vacuum import async_setup_entry

        hass = MagicMock()
        entry = MagicMock()
        async_add_entities = MagicMock()

        # Setup coordinator with non-RVC appliance
        coordinator = MagicMock()
        coordinator.data = {}
        appliance = MagicMock()
        appliance.appliance_type = "WM"  # Washing machine, not RVC
        appliances = MagicMock()
        appliances.appliances = {"app1": appliance}
        coordinator.data["appliances"] = appliances
        entry.runtime_data = coordinator

        await async_setup_entry(hass, entry, async_add_entities)

        async_add_entities.assert_called_once()
        entities = async_add_entities.call_args[0][0]
        assert len(entities) == 0

    @pytest.mark.asyncio
    async def test_async_setup_entry_handles_missing_appliances(self):
        """async_setup_entry handles case where appliances is None."""
        from custom_components.electrolux_custom.vacuum import async_setup_entry

        hass = MagicMock()
        entry = MagicMock()
        async_add_entities = MagicMock()

        # Setup coordinator with no appliances
        coordinator = MagicMock()
        coordinator.data = {}
        entry.runtime_data = coordinator

        await async_setup_entry(hass, entry, async_add_entities)

        async_add_entities.assert_not_called()

    @pytest.mark.asyncio
    async def test_async_setup_entry_creates_multiple_rvc_entities(self):
        """async_setup_entry creates entities for multiple RVC appliances."""
        from custom_components.electrolux_custom.vacuum import async_setup_entry

        hass = MagicMock()
        entry = MagicMock()
        async_add_entities = MagicMock()

        # Setup coordinator with multiple RVC appliances
        coordinator = MagicMock()
        coordinator.data = {}
        appliance1 = MagicMock()
        appliance1.appliance_type = "Gordias"
        appliance1.name = "Robot 1"
        appliance1.pnc_id = "RVC_PNC_1"
        appliance2 = MagicMock()
        appliance2.appliance_type = "Cybele"
        appliance2.name = "Robot 2"
        appliance2.pnc_id = "RVC_PNC_2"
        appliances = MagicMock()
        appliances.appliances = {"app1": appliance1, "app2": appliance2}
        coordinator.data["appliances"] = appliances
        entry.runtime_data = coordinator

        with patch("custom_components.electrolux_custom.vacuum.ElectroluxVacuum") as mock_vacuum_class:
            await async_setup_entry(hass, entry, async_add_entities)

        assert mock_vacuum_class.call_count == 2
        async_add_entities.assert_called_once()
        entities = async_add_entities.call_args[0][0]
        assert len(entities) == 2


class TestElectroluxVacuumEdgeCases:
    """Test edge cases and error handling."""

    def test_battery_status_range_handles_exception_in_appliance_access(self):
        """_battery_status_range returns default range when appliance access fails."""
        vacuum = _make_purei9_vacuum()

        # Mock the coordinator data to raise an exception when accessing appliance
        with patch.object(vacuum.coordinator, "data", side_effect=RuntimeError("Access error")):
            # Should return the default PUREi9 range despite the exception
            result = vacuum._battery_status_range()
            assert result == (1, 6)

    def test_battery_status_range_handles_missing_capabilities(self):
        """_battery_status_range handles missing battery capability gracefully."""
        vacuum = _make_purei9_vacuum()

        # Mock coordinator to have appliance without batteryStatus capability
        vacuum.coordinator.data["appliances"].appliances["RVC_PNC"].data.capabilities = {"other": {}}

        result = vacuum._battery_status_range()
        # Should return default PUREi9 range
        assert result == (1, 6)

    def test_battery_status_range_handles_invalid_battery_capability(self):
        """_battery_status_range handles non-dict battery capability."""
        vacuum = _make_purei9_vacuum()

        # Mock get_appliance with invalid batteryStatus capability (not a dict)
        vacuum.coordinator.data["appliances"].appliances["RVC_PNC"].data.capabilities = {"batteryStatus": "invalid"}

        result = vacuum._battery_status_range()
        # Should return default PUREi9 range
        assert result == (1, 6)

    @pytest.mark.asyncio
    async def test_send_command_applies_optimistic_update_on_success(self):
        """_send_command applies optimistic update after successful command."""
        vacuum = _make_purei9_vacuum()
        vacuum._apply_optimistic_update = MagicMock()

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ):
            await vacuum._send_command("powerMode", 3)

        vacuum._apply_optimistic_update.assert_called_once_with("powerMode", 3)

    @pytest.mark.asyncio
    async def test_send_command_raises_exception_on_command_failure(self):
        """_send_command re-raises exception when command fails."""
        vacuum = _make_purei9_vacuum()

        with (
            patch(
                "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
                new=AsyncMock(side_effect=RuntimeError("Command failed")),
            ),
            pytest.raises(RuntimeError, match="Command failed"),
        ):
            await vacuum._send_command("powerMode", 3)

    def test_battery_level_handles_float_conversion_error(self) -> None:
        """battery_level handles ValueError when converting to float."""
        vacuum = _make_purei9_vacuum()
        status: dict[str, Any] = cast(dict, vacuum.appliance_status)
        if "properties" in status and "reported" in status["properties"]:
            status["properties"]["reported"]["batteryStatus"] = "not_a_number"
            vacuum.reported_state = status["properties"]["reported"]

        assert vacuum.battery_level is None

    def test_battery_level_clamps_to_valid_range(self):
        """battery_level clamps battery value to min/max range."""
        vacuum = _make_purei9_vacuum(battery_min=2, battery_max=8, battery_status=1)
        # Battery 1 is below min of 2, should be clamped
        # Expected: (2 - 2) / (8 - 2) * 100 = 0
        assert vacuum.battery_level == 0

    def test_battery_level_high_value_clamp(self):
        """battery_level clamps high battery values."""
        vacuum = _make_purei9_vacuum(battery_min=2, battery_max=8, battery_status=10)
        # Battery 10 is above max of 8, should be clamped to max
        # Expected: (8 - 2) / (8 - 2) * 100 = 100
        assert vacuum.battery_level == 100

    def test_activity_handles_non_integer_robot_status(self) -> None:
        """activity handles when robotStatus cannot be converted to int."""
        vacuum = _make_purei9_vacuum()
        status: dict[str, Any] = cast(dict, vacuum.appliance_status)
        if "properties" in status and "reported" in status["properties"]:
            status["properties"]["reported"]["robotStatus"] = 10.5
            vacuum.reported_state = status["properties"]["reported"]

        # Should handle float and convert to int
        assert vacuum.activity == VacuumActivity.DOCKED

    def test_fan_speed_returns_none_when_attribute_missing(self) -> None:
        """fan_speed returns None when powerMode/vacuumMode is missing."""
        vacuum = _make_purei9_vacuum()
        status: dict[str, Any] = cast(dict, vacuum.appliance_status)
        if "properties" in status and "reported" in status["properties"]:
            del status["properties"]["reported"]["powerMode"]
            vacuum.reported_state = status["properties"]["reported"]

        assert vacuum.fan_speed is None


class TestElectroluxVacuumZoneCleaning:
    """Test async_clean_zones service method."""

    @pytest.mark.asyncio
    async def test_clean_zones_sends_custom_play_command(self):
        """async_clean_zones sends correct CustomPlay payload."""
        vacuum = _make_purei9_vacuum()
        vacuum.get_appliance.data.get_capability = MagicMock(return_value={"access": "readwrite"})

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_clean_zones(
                persistent_map_id="afb13c1b-b557-4a11-84a6-5bfaef90304e",
                zones=[
                    {
                        "zone_id": "9082f714-bdba-4f3a-892f-46b2ff2e07de",
                        "power_mode": 1,
                    },
                    {
                        "zone_id": "5cda7995-d3db-4f5d-bd53-b51099e0674c",
                        "power_mode": 2,
                    },
                ],
            )

        mock_execute.assert_awaited_once()
        call = mock_execute.await_args
        assert call is not None
        command = call.args[2]
        assert command == {
            "CustomPlay": {
                "persistentMapId": "afb13c1b-b557-4a11-84a6-5bfaef90304e",
                "zones": [
                    {
                        "zoneId": "9082f714-bdba-4f3a-892f-46b2ff2e07de",
                        "powerMode": 1,
                    },
                    {
                        "zoneId": "5cda7995-d3db-4f5d-bd53-b51099e0674c",
                        "powerMode": 2,
                    },
                ],
            }
        }

    @pytest.mark.asyncio
    async def test_clean_zones_accepts_flattened_custom_play_capability(self):
        """The real API reports CustomPlay as flattened keys; the service must accept that."""
        vacuum = _make_purei9_vacuum()
        capabilities: dict[str, Any] = {
            "CustomPlay/persistentMapId": {"access": "readwrite", "type": "custom"},
            "CustomPlay/zones": {"access": "readwrite", "type": "custom"},
        }
        vacuum.get_appliance.data.get_capability = lambda key: capabilities.get(key)

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_clean_zones(
                persistent_map_id="map-1",
                zones=[{"zone_id": "zone-1", "power_mode": 2}],
            )

        mock_execute.assert_awaited_once()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("power_mode", [2, "Smart", "Standard"])
    async def test_clean_zones_gen1_refuses_level_2(self, power_mode):
        """Gen 1 has only Eco (1) and Power (3): level 2 is refused before anything is sent."""
        from homeassistant.exceptions import ServiceValidationError

        vacuum = _make_purei9_gen1_vacuum()
        vacuum.get_appliance.data.get_capability = MagicMock(return_value={"access": "readwrite"})

        with (
            patch(
                "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
                new=AsyncMock(),
            ) as mock_execute,
            pytest.raises(ServiceValidationError, match="only has Eco"),
        ):
            await vacuum.async_clean_zones(
                persistent_map_id="map-1",
                zones=[{"zone_id": "zone-1", "power_mode": 1}, {"zone_id": "zone-2", "power_mode": power_mode}],
            )
        mock_execute.assert_not_awaited()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("power_mode", "expected"), [(1, 1), ("Eco", 1), (3, 3), ("Power", 3)])
    async def test_clean_zones_gen1_sends_eco_and_power(self, power_mode, expected):
        vacuum = _make_purei9_gen1_vacuum()
        vacuum.get_appliance.data.get_capability = MagicMock(return_value={"access": "readwrite"})

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_clean_zones(
                persistent_map_id="map-1",
                zones=[{"zone_id": "zone-1", "power_mode": power_mode}],
            )
        call = mock_execute.await_args
        assert call is not None
        assert call.args[2]["CustomPlay"]["zones"] == [{"zoneId": "zone-1", "powerMode": expected}]

    @pytest.mark.asyncio
    async def test_clean_zones_raises_when_capability_absent(self):
        """async_clean_zones raises HomeAssistantError when CustomPlay not supported."""
        from homeassistant.exceptions import HomeAssistantError

        vacuum = _make_purei9_vacuum()
        vacuum.get_appliance.data.get_capability = MagicMock(return_value=None)

        with pytest.raises(HomeAssistantError, match="not supported on this device"):
            await vacuum.async_clean_zones(
                persistent_map_id="afb13c1b-b557-4a11-84a6-5bfaef90304e",
                zones=[{"zone_id": "9082f714-bdba-4f3a-892f-46b2ff2e07de", "power_mode": 1}],
            )

    @pytest.mark.asyncio
    async def test_clean_zones_reraises_execute_exception(self):
        """async_clean_zones propagates errors from execute_command_with_error_handling."""
        vacuum = _make_purei9_vacuum()
        vacuum.get_appliance.data.get_capability = MagicMock(return_value={"access": "readwrite"})

        with (
            patch(
                "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
                new=AsyncMock(side_effect=Exception("appliance rejected")),
            ),
            pytest.raises(Exception, match="appliance rejected"),
        ):
            await vacuum.async_clean_zones(
                persistent_map_id="afb13c1b-b557-4a11-84a6-5bfaef90304e",
                zones=[
                    {
                        "zone_id": "9082f714-bdba-4f3a-892f-46b2ff2e07de",
                        "power_mode": 1,
                    }
                ],
            )


class TestElectroluxVacuum700series:
    """Test 700series appliance type support (#159)."""

    def test_700series_is_in_rvc_types(self):
        """700series appliance type is included in _RVC_TYPES."""
        from custom_components.electrolux_custom.vacuum import _RVC_TYPES

        assert "700series" in _RVC_TYPES

    def test_700series_is_not_purei9(self):
        """700series uses the modern API, not the legacy PUREi9 API."""
        from custom_components.electrolux_custom.vacuum import _PUREI9_TYPES

        assert "700series" not in _PUREI9_TYPES

    def test_700series_modern_vacuum_activity(self):
        """700series vacuum correctly reports activity via modern state mapping."""
        vacuum = _make_modern_vacuum(state="inProgress", appliance_type="700series")
        assert vacuum.activity == VacuumActivity.CLEANING

    @pytest.mark.asyncio
    async def test_async_setup_entry_creates_vacuum_for_700series(self):
        """async_setup_entry creates a vacuum entity for 700series appliance type."""
        from custom_components.electrolux_custom.vacuum import async_setup_entry

        hass = MagicMock()
        entry = MagicMock()
        async_add_entities = MagicMock()

        coordinator = MagicMock()
        coordinator.data = {}
        appliance = MagicMock()
        appliance.appliance_type = "700series"
        appliance.name = "Luxxie"
        appliance.pnc_id = "700_PNC"
        appliances = MagicMock()
        appliances.appliances = {"app1": appliance}
        coordinator.data["appliances"] = appliances
        entry.runtime_data = coordinator

        with (
            patch("custom_components.electrolux_custom.vacuum.ElectroluxVacuum") as mock_vacuum_class,
            patch("custom_components.electrolux_custom.vacuum.async_get_current_platform"),
        ):
            await async_setup_entry(hass, entry, async_add_entities)

        mock_vacuum_class.assert_called_once()
        async_add_entities.assert_called_once()


def _declare_vacuum_mode(vacuum: ElectroluxVacuum, values: list[str]) -> None:
    """Make the mocked appliance report `values` for its vacuumMode capability.

    The order is preserved deliberately: the appliance declares the options in
    the order it wants them offered.
    """
    vacuum.get_appliance.data.get_capability = lambda key: (
        {"access": "readwrite", "type": "string", "values": {value: {} for value in values}}
        if key == "vacuumMode"
        else None
    )


class TestModernFanSpeedList:
    """Modern RVC fan speeds must come from the appliance, not a guess (#228).

    Cybele reports energySaving/max, but Gordias (UltimateHome 700) declares
    quiet, energySaving, standard, powerful. The previous hardcoded list hid
    two real modes and offered "max", which the Gordias never reports.
    """

    def test_uses_values_declared_by_the_appliance(self):
        vacuum = _make_modern_vacuum(appliance_type="Gordias")
        _declare_vacuum_mode(vacuum, ["quiet", "energySaving", "standard", "powerful"])

        assert vacuum.fan_speed_list == ["quiet", "energySaving", "standard", "powerful"]

    def test_cybele_two_value_declaration_is_preserved(self):
        vacuum = _make_modern_vacuum(appliance_type="Cybele")
        _declare_vacuum_mode(vacuum, ["energySaving", "max"])

        assert vacuum.fan_speed_list == ["energySaving", "max"]

    def test_falls_back_to_default_when_capability_absent(self):
        vacuum = _make_modern_vacuum(appliance_type="Gordias")
        vacuum.get_appliance.data.get_capability = lambda key: None

        assert vacuum.fan_speed_list == ["energySaving", "max"]

    def test_falls_back_to_default_when_capability_declares_no_values(self):
        vacuum = _make_modern_vacuum(appliance_type="Gordias")
        vacuum.get_appliance.data.get_capability = lambda key: {"access": "readwrite", "type": "string"}

        assert vacuum.fan_speed_list == ["energySaving", "max"]

    def test_current_speed_can_be_absent_from_the_declared_list(self):
        """A reported speed the capability omits must not raise."""
        vacuum = _make_modern_vacuum(appliance_type="Gordias")
        vacuum.reported_state["vacuumMode"] = "powerful"
        _declare_vacuum_mode(vacuum, ["quiet", "energySaving"])

        assert vacuum.fan_speed == "powerful"

    def test_capability_attributes_track_the_declared_list(self):
        vacuum = _make_modern_vacuum(appliance_type="Gordias")
        _declare_vacuum_mode(vacuum, ["quiet", "powerful"])

        attributes = vacuum.capability_attributes
        # StateVacuumEntity.capability_attributes is typed `dict | None`.
        assert attributes is not None
        assert list(attributes.values()) == [["quiet", "powerful"]]


# ── Clean area (HA segments) ──────────────────────────────────────────────────

_GROUND_FLOOR_MAP: dict[str, Any] = {
    "id": "map-ground",
    "name": "Ground floor",
    "zones": [
        {"id": "zone-kitchen", "name": "Kitchen", "zoneType": "clean", "powerMode": 3},
        {"id": "zone-hall", "name": "Hall", "zoneType": "clean", "powerMode": None},
        {"id": "zone-rug", "name": "Rug", "zoneType": "avoid", "powerMode": None},
    ],
}
_BASEMENT_MAP: dict[str, Any] = {
    "id": "map-basement",
    "name": "Basement",
    "zones": [{"id": "zone-laundry", "name": "Laundry", "zoneType": "clean", "powerMode": 1}],
}
_GROUND_FLOOR_MEMORY_MAP: dict[str, Any] = {
    "id": "10",
    "name": "Ground floor",
    "currentMap": True,
    "rooms": [
        {"id": "11", "name": "Kitchen"},
        {"id": "12", "name": "Hall"},
    ],
}
_BASEMENT_MEMORY_MAP: dict[str, Any] = {
    "id": "20",
    "name": "Basement",
    "currentMap": False,
    "rooms": [{"id": "21", "name": "Laundry"}],
}


def _make_area_vacuum(maps: list[dict[str, Any]] | None = None, flat_capability: bool = True) -> ElectroluxVacuum:
    """PUREi9 vacuum whose API reports CustomPlay the way the real API does (flattened keys)."""
    vacuum = _make_purei9_vacuum()
    capabilities: dict[str, Any] = {}
    if flat_capability:
        capabilities = {
            "CustomPlay/persistentMapId": {"access": "readwrite", "type": "custom"},
            "CustomPlay/zones": {"access": "readwrite", "type": "custom"},
        }
    vacuum.get_appliance.data.get_capability = lambda key: capabilities.get(key)
    vacuum.api.get_interactive_maps = AsyncMock(
        return_value=maps if maps is not None else [_GROUND_FLOOR_MAP, _BASEMENT_MAP]
    )
    return vacuum


def _make_memory_area_vacuum(
    appliance_type: str = "Gordias",
    maps: list[Any] | None = None,
    room_cleaning: bool = True,
) -> ElectroluxVacuum:
    """Modern vacuum with the memory-map command capabilities."""
    vacuum = _make_modern_vacuum(appliance_type=appliance_type)
    capabilities: dict[str, Any] = {}
    if room_cleaning:
        capabilities = {
            "mapCommand": {"access": "readwrite", "type": "custom"},
            "mapId": {"access": "readwrite", "type": "custom"},
            "type": {"access": "readwrite", "type": "custom"},
            "roomInfo": {"access": "readwrite", "type": "custom"},
            "roomInfo/roomId": {"access": "readwrite", "type": "custom"},
            "vacuumMode": {
                "access": "readwrite",
                "type": "string",
                "values": {
                    "quiet": {},
                    "energySaving": {},
                    "standard": {},
                    "powerful": {},
                },
            },
            "waterPumpRate": {
                "access": "readwrite",
                "type": "string",
                "values": {
                    "off": {},
                    "low": {},
                    "medium": {},
                    "high": {},
                },
            },
        }
    vacuum.get_appliance.data.get_capability = lambda key: capabilities.get(key)
    vacuum.reported_state["waterPumpRate"] = "medium"
    vacuum.reported_state["mopInstalled"] = True
    vacuum.api.get_memory_maps = AsyncMock(
        return_value=maps if maps is not None else [_GROUND_FLOOR_MEMORY_MAP, _BASEMENT_MEMORY_MAP]
    )
    return vacuum


class TestElectroluxVacuumMemoryMapCleanArea:
    @pytest.mark.parametrize("appliance_type", ["Gordias", "Cybele"])
    def test_clean_area_supported_when_room_capabilities_exist(self, appliance_type):
        vacuum = _make_memory_area_vacuum(appliance_type=appliance_type)

        assert vacuum.supported_features & VacuumEntityFeature.CLEAN_AREA

    def test_clean_area_not_supported_without_room_capabilities(self):
        vacuum = _make_memory_area_vacuum(room_cleaning=False)

        assert not vacuum.supported_features & VacuumEntityFeature.CLEAN_AREA

    @pytest.mark.parametrize(
        "capability",
        [
            {"access": "read", "type": "custom"},
            {"access": "readwrite", "type": "custom", "disabled": True},
            {"access": "readwrite", "type": "string"},
        ],
    )
    def test_clean_area_not_supported_for_unusable_command_capability(self, capability):
        vacuum = _make_memory_area_vacuum()
        original = vacuum.get_appliance.data.get_capability
        vacuum.get_appliance.data.get_capability = lambda key: capability if key == "mapCommand" else original(key)

        assert not vacuum.supported_features & VacuumEntityFeature.CLEAN_AREA

    def test_700series_does_not_advertise_room_cleaning_without_model_evidence(self):
        vacuum = _make_memory_area_vacuum(appliance_type="700series")

        assert not vacuum.supported_features & VacuumEntityFeature.CLEAN_AREA

    @pytest.mark.asyncio
    async def test_get_segments_lists_rooms_from_all_memory_maps(self):
        segments = await _make_memory_area_vacuum().async_get_segments()

        assert [(s.id, s.name, s.group) for s in segments] == [
            ("10:11", "Kitchen", "Ground floor"),
            ("10:12", "Hall", "Ground floor"),
            ("20:21", "Laundry", "Basement"),
        ]

    @pytest.mark.asyncio
    async def test_get_segments_skips_malformed_maps_and_rooms(self):
        vacuum = _make_memory_area_vacuum(
            maps=[
                {"id": "not-a-number", "currentMap": True, "rooms": [{"id": "11", "name": "Kitchen"}]},
                {
                    "id": "10",
                    "name": None,
                    "currentMap": False,
                    "rooms": [
                        {"id": "bad", "name": "Bad"},
                        {"id": 12.5, "name": "Partial"},
                        {"id": "12", "name": ""},
                        None,
                    ],
                },
                "junk",
            ]
        )

        segments = await vacuum.async_get_segments()

        assert [(s.id, s.name, s.group) for s in segments] == [("10:12", "12", None)]

    @pytest.mark.asyncio
    async def test_gordias_clean_segments_uses_current_map_and_reported_settings(self):
        vacuum = _make_memory_area_vacuum(appliance_type="Gordias")
        vacuum.reported_state["vacuumMode"] = "powerful"
        vacuum.reported_state["waterPumpRate"] = "medium"

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_clean_segments(["10:11", "20:21", "10:12"])

        call = mock_execute.await_args
        assert call is not None
        assert call.args[2] == {
            "mapCommand": "selectRoomsClean",
            "mapId": 10,
            "type": 1,
            "roomInfo": [
                {
                    "roomId": 11,
                    "sweepMode": 0,
                    "vacuumMode": "powerful",
                    "waterPumpRate": "medium",
                    "numberOfCleaningRepetitions": 1,
                },
                {
                    "roomId": 12,
                    "sweepMode": 0,
                    "vacuumMode": "powerful",
                    "waterPumpRate": "medium",
                    "numberOfCleaningRepetitions": 1,
                },
            ],
        }
        assert call.args[3] == "mapCommand"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("mop_installed", [False, None])
    async def test_gordias_without_confirmed_mop_sends_water_off(self, mop_installed):
        vacuum = _make_memory_area_vacuum(appliance_type="Gordias")
        if mop_installed is None:
            del vacuum.reported_state["mopInstalled"]
        else:
            vacuum.reported_state["mopInstalled"] = mop_installed

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_clean_segments(["10:11"])

        call = mock_execute.await_args
        assert call is not None
        assert call.args[2]["roomInfo"][0]["waterPumpRate"] == "off"

    @pytest.mark.asyncio
    async def test_cybele_clean_segments_uses_global_settings_payload(self):
        vacuum = _make_memory_area_vacuum(appliance_type="Cybele")

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_clean_segments(["10:11", "20:21"])

        call = mock_execute.await_args
        assert call is not None
        assert call.args[2] == {
            "mapCommand": "selectRoomsClean",
            "mapId": 10,
            "type": 0,
            "roomInfo": [{"roomId": 11}],
        }

    @pytest.mark.asyncio
    async def test_clean_segments_raises_when_current_map_is_missing(self):
        vacuum = _make_memory_area_vacuum(maps=[{"id": "10", "name": "Ground floor", "currentMap": False, "rooms": []}])

        with (
            patch(
                "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
                new=AsyncMock(),
            ) as mock_execute,
            pytest.raises(ServiceValidationError, match="No current vacuum map"),
        ):
            await vacuum.async_clean_segments(["10:11"])

        mock_execute.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_clean_segments_ignores_rooms_from_other_maps(self):
        vacuum = _make_memory_area_vacuum()

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_clean_segments(["20:21"])

        mock_execute.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_clean_segments_ignores_unknown_rooms_on_current_map(self):
        vacuum = _make_memory_area_vacuum()

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_clean_segments(["10:99"])

        mock_execute.assert_not_awaited()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("segment_id", ["11", ":11", "10:", "map:11"])
    async def test_clean_segments_rejects_malformed_memory_segment(self, segment_id):
        vacuum = _make_memory_area_vacuum()

        with pytest.raises(HomeAssistantError, match="Invalid vacuum area"):
            await vacuum.async_clean_segments([segment_id])

    @pytest.mark.asyncio
    async def test_clean_segments_requires_room_capability(self):
        vacuum = _make_memory_area_vacuum(room_cleaning=False)

        with pytest.raises(HomeAssistantError, match="not supported"):
            await vacuum.async_clean_segments(["10:11"])


class TestElectroluxVacuumCleanArea:
    def test_clean_area_supported_with_flattened_custom_play_capability(self):
        assert _make_area_vacuum().supported_features & VacuumEntityFeature.CLEAN_AREA

    def test_clean_area_not_supported_without_custom_play(self):
        vacuum = _make_area_vacuum(flat_capability=False)

        assert not vacuum.supported_features & VacuumEntityFeature.CLEAN_AREA

    def test_clean_area_not_supported_when_appliance_lookup_fails(self):
        vacuum = _make_area_vacuum()
        vacuum.coordinator.data = {}

        assert not vacuum.supported_features & VacuumEntityFeature.CLEAN_AREA

    @pytest.mark.asyncio
    async def test_get_segments_lists_clean_zones_of_all_maps(self):
        segments = await _make_area_vacuum().async_get_segments()

        assert [(s.id, s.name, s.group) for s in segments] == [
            ("map-ground:zone-kitchen", "Kitchen", "Ground floor"),
            ("map-ground:zone-hall", "Hall", "Ground floor"),
            ("map-basement:zone-laundry", "Laundry", "Basement"),
        ]

    @pytest.mark.asyncio
    async def test_get_segments_skips_maps_without_zones_or_id(self):
        maps: list[dict[str, Any]] = [
            {"id": "map-empty", "name": None, "zones": None},
            {"name": "No id", "zones": [{"id": "zone-x", "name": "X", "zoneType": "clean"}]},
            {"id": "map-1", "name": None, "zones": [{"id": "zone-y", "name": "", "zoneType": "clean"}, "junk"]},
        ]
        segments = await _make_area_vacuum(maps).async_get_segments()

        assert [(s.id, s.name, s.group) for s in segments] == [("map-1:zone-y", "zone-y", None)]

    @pytest.mark.asyncio
    async def test_clean_segments_sends_custom_play_with_zone_power_modes(self):
        vacuum = _make_area_vacuum()

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_clean_segments(["map-ground:zone-kitchen", "map-ground:zone-hall"])

        mock_execute.assert_awaited_once()
        call = mock_execute.await_args
        assert call is not None
        assert call.args[3] == "CustomPlay"
        # Kitchen keeps its own power mode, Hall falls back to the current powerMode (2)
        assert call.args[2] == {
            "CustomPlay": {
                "persistentMapId": "map-ground",
                "zones": [
                    {"zoneId": "zone-kitchen", "powerMode": 3},
                    {"zoneId": "zone-hall", "powerMode": 2},
                ],
            }
        }

    @pytest.mark.asyncio
    async def test_clean_segments_uses_default_power_mode_without_reported_power_mode(self):
        vacuum = _make_area_vacuum()
        del vacuum.reported_state["powerMode"]

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_clean_segments(["map-ground:zone-hall", "map-ground:zone-unknown"])

        call = mock_execute.await_args
        assert call is not None
        assert call.args[2]["CustomPlay"]["zones"] == [
            {"zoneId": "zone-hall", "powerMode": 2},
            {"zoneId": "zone-unknown", "powerMode": 2},
        ]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("eco_mode", "expected"), [(True, 1), (False, 3)])
    async def test_clean_segments_gen1_falls_back_to_eco_or_power(self, eco_mode, expected):
        """Gen 1 PUREi9 has no Standard (2): a zone without a power mode gets Eco or Power."""
        vacuum = _make_area_vacuum()
        del vacuum.reported_state["powerMode"]
        vacuum.reported_state["ecoMode"] = eco_mode

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_clean_segments(["map-ground:zone-kitchen", "map-ground:zone-hall"])

        call = mock_execute.await_args
        assert call is not None
        assert call.args[2]["CustomPlay"]["zones"] == [
            {"zoneId": "zone-kitchen", "powerMode": 3},  # the zone's own power mode is kept
            {"zoneId": "zone-hall", "powerMode": expected},
        ]

    @pytest.mark.asyncio
    async def test_clean_segments_rejects_zones_from_different_maps(self):
        from homeassistant.exceptions import HomeAssistantError

        vacuum = _make_area_vacuum()
        with pytest.raises(HomeAssistantError):
            await vacuum.async_clean_segments(["map-ground:zone-kitchen", "map-basement:zone-laundry"])

    @pytest.mark.asyncio
    @pytest.mark.parametrize("segment_id", ["zone-kitchen", ":zone-kitchen", "map-ground:"])
    async def test_clean_segments_rejects_malformed_segment_ids(self, segment_id):
        from homeassistant.exceptions import HomeAssistantError

        vacuum = _make_area_vacuum()
        with pytest.raises(HomeAssistantError):
            await vacuum.async_clean_segments([segment_id])

    @pytest.mark.asyncio
    async def test_clean_segments_without_segments_sends_nothing(self):
        vacuum = _make_area_vacuum()

        with patch(
            "custom_components.electrolux_custom.vacuum.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as mock_execute:
            await vacuum.async_clean_segments([])

        mock_execute.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_clean_segments_raises_when_not_supported(self):
        from homeassistant.exceptions import HomeAssistantError

        vacuum = _make_area_vacuum(flat_capability=False)
        with pytest.raises(HomeAssistantError):
            await vacuum.async_clean_segments(["map-ground:zone-kitchen"])
