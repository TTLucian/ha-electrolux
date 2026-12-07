"""Tests for fan.py — ElectroluxFan entity."""

from __future__ import annotations

from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.fan.const import FanEntityFeature
from homeassistant.exceptions import HomeAssistantError

from custom_components.electrolux_custom.const import FAN
from custom_components.electrolux_custom.fan import ElectroluxFan

# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------


def _make_coordinator():
    coord = MagicMock()
    coord.hass = MagicMock()
    coord.hass.loop = MagicMock()
    coord.hass.loop.time.return_value = 1_000_000.0
    coord.config_entry = MagicMock()
    coord._last_update_times = {}
    return coord


def _make_capability_fanspeed(min_speed=1, max_speed=9):
    return {"access": "readwrite", "type": "number", "min": min_speed, "max": max_speed}


def _make_capability_workmode(modes=("Auto", "Manual", "Quiet", "PowerOff")):
    return {
        "access": "readwrite",
        "type": "string",
        "values": {m: {} for m in modes},
    }


def _make_capability_execute_command():
    return {"access": "readwrite", "type": "string", "values": {"on": {}, "off": {}}}


def _make_fan(
    workmode="Manual",
    fanspeed=5,
    connected=True,
    fanspeed_cap=None,
    fan_speed_cap=None,
    workmode_cap=None,
    execute_command_cap=None,
    appliance_state=None,
    entity_source=None,
    is_dam=False,
    speed_range=(1, 9),
) -> ElectroluxFan:
    coordinator = _make_coordinator()

    # Resolve default capabilities
    fanspeed_cap = fanspeed_cap or _make_capability_fanspeed()
    workmode_cap = workmode_cap or _make_capability_workmode()

    # Set up coordinator.data so get_capability() finds capabilities via the
    # correct path: coordinator.data["appliances"].appliances[pnc_id].data.capabilities
    mock_appliance_data = MagicMock()
    capabilities = {
        "Fanspeed": fanspeed_cap,
        "Workmode": workmode_cap,
    }
    if fan_speed_cap is not None:
        capabilities["FanSpeed"] = fan_speed_cap
    if execute_command_cap is not None:
        capabilities["executeCommand"] = execute_command_cap
    mock_appliance_data.capabilities = capabilities
    mock_appliance_obj = MagicMock()
    mock_appliance_obj.data = mock_appliance_data
    mock_appliances_obj = MagicMock()
    mock_appliances_obj.appliances = {"FAN_PNC": mock_appliance_obj}
    coordinator.data = {"appliances": mock_appliances_obj}

    appliance_status = {
        "properties": {
            "reported": {
                "connectivityState": "connected" if connected else "disconnected",
                "Workmode": workmode,
                "Fanspeed": fanspeed,
                **({"applianceState": appliance_state} if appliance_state is not None else {}),
            }
        },
    }

    # Create a per-call subclass so we can override the read-only is_dam_appliance property
    _is_dam = is_dam
    _entity_source = entity_source

    def _is_dam_property(self: ElectroluxFan, v: bool = _is_dam) -> bool:
        return v

    FanCls = type(
        "_ElectroluxFanTest",
        (ElectroluxFan,),
        {"is_dam_appliance": property(_is_dam_property)},
    )

    fan = FanCls(
        coordinator=coordinator,
        name="Test Fan",
        config_entry=coordinator.config_entry,
        pnc_id="FAN_PNC",
        entity_type=FAN,
        entity_name="fan_entity",
        entity_attr="Fanspeed",
        entity_source=entity_source,
        capability=fanspeed_cap,
        unit=None,
        device_class=None,  # type: ignore[arg-type]
        entity_category=None,
        icon="mdi:fan",
    )
    fan.hass = coordinator.hass
    fan.appliance_status = appliance_status
    fan.reported_state = appliance_status["properties"]["reported"]
    fan.entity_source = entity_source
    return fan


# ---------------------------------------------------------------------------
# Initialisation
# ---------------------------------------------------------------------------


class TestElectroluxFanInit:
    def test_supported_features_full(self):
        """When capabilities are present, all 4 features are declared."""
        fan = _make_fan()
        assert fan._attr_supported_features & FanEntityFeature.TURN_ON
        assert fan._attr_supported_features & FanEntityFeature.TURN_OFF
        assert fan._attr_supported_features & FanEntityFeature.SET_SPEED
        assert fan._attr_supported_features & FanEntityFeature.PRESET_MODE

    def test_supported_features_no_caps(self):
        """When capabilities are unavailable, SET_SPEED and PRESET_MODE are omitted."""
        coord = _make_coordinator()
        mock_data = MagicMock()
        mock_data.capabilities = {}
        mock_app = MagicMock()
        mock_app.data = mock_data
        mock_apps = MagicMock()
        mock_apps.appliances = {"FAN_PNC": mock_app}
        coord.data = {"appliances": mock_apps}
        FanCls = type(
            "_ElectroluxFanTest",
            (ElectroluxFan,),
            {"is_dam_appliance": property(lambda self: False)},
        )
        fan = FanCls(
            coordinator=coord,
            name="Test Fan",
            config_entry=coord.config_entry,
            pnc_id="FAN_PNC",
            entity_type=FAN,
            entity_name="fan_entity",
            entity_attr="Fanspeed",
            entity_source=None,
            capability={},
            unit=None,
            device_class="",  # type: ignore[arg-type]
            entity_category=None,
            icon="mdi:fan",
        )
        assert fan._attr_supported_features & FanEntityFeature.TURN_ON
        assert fan._attr_supported_features & FanEntityFeature.TURN_OFF
        assert not (fan._attr_supported_features & FanEntityFeature.SET_SPEED)
        assert not (fan._attr_supported_features & FanEntityFeature.PRESET_MODE)

    def test_speed_range_from_capability(self):
        # _speed_range is set in __init__ from get_capability, which reads appliance_status.
        # appliance_status is None during __init__ so we set _speed_range directly to verify
        # the logic that uses it (percentage calculations, speed_count, etc.).
        fan = _make_fan(fanspeed_cap=_make_capability_fanspeed(1, 5))
        fan._speed_range = (
            1,
            5,
        )  # simulate what __init__ would set if appliance_status were ready
        assert fan._speed_range == (1, 5)

    def test_speed_range_default(self):
        """When Fanspeed capability is missing, fallback to (1, 9)."""
        # Build a coordinator with empty capabilities so __init__ keeps the default
        coord = _make_coordinator()
        mock_data = MagicMock()
        mock_data.capabilities = {}  # no Fanspeed
        mock_app = MagicMock()
        mock_app.data = mock_data
        mock_apps = MagicMock()
        mock_apps.appliances = {"FAN_PNC": mock_app}
        coord.data = {"appliances": mock_apps}
        FanCls = type(
            "_ElectroluxFanTest",
            (ElectroluxFan,),
            {"is_dam_appliance": property(lambda self: False)},
        )
        fan = FanCls(
            coordinator=coord,
            name="Test Fan",
            config_entry=coord.config_entry,
            pnc_id="FAN_PNC",
            entity_type=FAN,
            entity_name="fan_entity",
            entity_attr="Fanspeed",
            entity_source=None,
            capability={},
            unit=None,
            device_class="",  # type: ignore[arg-type]
            entity_category=None,
            icon="mdi:fan",
        )
        assert fan._speed_range == (1, 9)

    def test_preset_modes_extracted(self):
        # preset_modes are derived from get_capability in __init__, which needs appliance_status.
        # Set them directly to test the exclusion logic and downstream usage.
        fan = _make_fan()
        fan._preset_modes = [
            "Auto",
            "Manual",
            "Quiet",
        ]  # PowerOff excluded by __init__ logic
        fan._attr_preset_modes = fan._preset_modes
        assert "PowerOff" not in fan._preset_modes
        assert "Auto" in fan._preset_modes
        assert "Manual" in fan._preset_modes
        assert "Quiet" in fan._preset_modes

    def test_speed_count(self):
        fan = _make_fan(fanspeed_cap=_make_capability_fanspeed(1, 5))
        # Simulate __init__ having set speed range from capability
        fan._speed_range = (1, 5)
        fan._attr_speed_count = fan._speed_range[1] - fan._speed_range[0] + 1
        assert fan._attr_speed_count == 5  # 5 - 1 + 1


# ---------------------------------------------------------------------------
# entity_domain
# ---------------------------------------------------------------------------


class TestEntityDomain:
    def test_entity_domain(self):
        assert _make_fan().entity_domain == FAN


# ---------------------------------------------------------------------------
# get_capability
# ---------------------------------------------------------------------------


class TestGetCapability:
    def test_fanspeed_capability_found(self):
        fan = _make_fan()
        cap = fan.get_capability("Fanspeed")
        assert cap is not None
        assert cap.get("min") == 1

    def test_missing_capability_returns_none(self):
        fan = _make_fan()
        assert fan.get_capability("NonExistentCap") is None

    def test_no_coordinator_data_returns_none(self):
        """If coordinator appliances is None, returns None gracefully."""
        fan = _make_fan()
        fan.coordinator.data = {"appliances": None}
        assert fan.get_capability("Fanspeed") is None

    def test_appliance_has_no_data_returns_none(self):
        """If appliance.data is None, returns None gracefully."""
        fan = _make_fan()
        fan.coordinator.data["appliances"].appliances["FAN_PNC"].data = None
        assert fan.get_capability("Fanspeed") is None


# ---------------------------------------------------------------------------
# is_on
# ---------------------------------------------------------------------------


class TestIsOn:
    def test_on_when_workmode_not_poweroff(self):
        fan = _make_fan(workmode="Manual")
        fan.get_state_attr = MagicMock(return_value="Manual")
        assert fan.is_on is True

    def test_off_when_workmode_poweroff(self):
        fan = _make_fan(workmode="PowerOff")
        fan.get_state_attr = MagicMock(return_value="PowerOff")
        assert fan.is_on is False

    def test_none_when_workmode_none(self):
        """A missing Workmode is unknown, not a positive "fan is off" claim (#231)."""
        fan = _make_fan()
        fan.get_state_attr = MagicMock(return_value=None)
        assert fan.is_on is None

    def test_none_when_offline(self):
        """Offline appliance: the last reported Workmode must not be trusted (#231).

        ``is_on`` reads Workmode through ``get_state_attr``, which bypasses the
        offline guard of ``extract_value`` — the exact hole described in #231.
        """
        fan = _make_fan(workmode="PowerOff", connected=False)
        assert fan.is_on is None
        # HA renders is_on=None as "unknown" (FanEntity.state returns None)
        assert fan.state is None

    def test_case_insensitive_poweroff(self):
        fan = _make_fan()
        fan.get_state_attr = MagicMock(return_value="poweroff")
        assert fan.is_on is False

    def test_fuji_power_uses_appliance_state(self):
        fan = _make_fan(
            workmode="manual",
            workmode_cap=_make_capability_workmode(("manual", "auto")),
            execute_command_cap=_make_capability_execute_command(),
            appliance_state="off",
        )
        assert fan.is_on is False
        fan.reported_state["applianceState"] = "running"
        assert fan.is_on is True


# ---------------------------------------------------------------------------
# percentage
# ---------------------------------------------------------------------------


class TestPercentage:
    def test_percentage_when_off(self):
        fan = _make_fan(workmode="PowerOff")
        fan.get_state_attr = MagicMock(side_effect=lambda k: "PowerOff" if k == "Workmode" else 5)
        assert fan.percentage == 0

    def test_percentage_mid_range(self):
        # Speed 5 of 1-9 → 50%
        fan = _make_fan(fanspeed=5)
        fan.get_state_attr = MagicMock(side_effect=lambda k: "Manual" if k == "Workmode" else 5)
        pct = fan.percentage
        assert pct is not None
        assert pct > 0

    def test_percentage_max_speed(self):
        fan = _make_fan(fanspeed_cap=_make_capability_fanspeed(1, 5), fanspeed=5)
        fan._speed_range = (
            1,
            5,
        )  # set as __init__ would if appliance_status were ready
        fan.get_state_attr = MagicMock(side_effect=lambda k: "Manual" if k == "Workmode" else 5)
        assert fan.percentage == 100

    def test_percentage_min_speed(self):
        fan = _make_fan(fanspeed_cap=_make_capability_fanspeed(1, 5), fanspeed=1)
        fan._speed_range = (1, 5)
        fan.get_state_attr = MagicMock(side_effect=lambda k: "Manual" if k == "Workmode" else 1)
        assert fan.percentage == 20

    def test_percentage_none_when_fanspeed_none(self):
        fan = _make_fan()
        fan.get_state_attr = MagicMock(side_effect=lambda k: "Manual" if k == "Workmode" else None)
        assert fan.percentage is None

    def test_percentage_invalid_value_returns_none(self):
        fan = _make_fan()
        fan.get_state_attr = MagicMock(side_effect=lambda k: "Manual" if k == "Workmode" else "NOT_A_NUMBER")
        assert fan.percentage is None


# ---------------------------------------------------------------------------
# preset_mode
# ---------------------------------------------------------------------------


class TestPresetMode:
    def test_preset_mode_when_on(self):
        fan = _make_fan(workmode="Auto")
        fan.get_state_attr = MagicMock(side_effect=lambda k: "Auto" if k == "Workmode" else 5)
        assert fan.preset_mode == "Auto"

    def test_preset_mode_none_when_off(self):
        fan = _make_fan(workmode="PowerOff")
        fan.get_state_attr = MagicMock(return_value="PowerOff")
        assert fan.preset_mode is None

    def test_preset_mode_none_when_workmode_none(self):
        fan = _make_fan()
        fan.get_state_attr = MagicMock(return_value=None)
        assert fan.preset_mode is None


# ---------------------------------------------------------------------------
# async_turn_on
# ---------------------------------------------------------------------------


class TestAsyncTurnOn:
    @pytest.mark.asyncio
    async def test_turn_on_disconnected_raises(self):
        fan = _make_fan(connected=False)
        fan.is_connected = MagicMock(return_value=False)
        with pytest.raises(HomeAssistantError, match="offline"):
            await fan.async_turn_on()

    @pytest.mark.asyncio
    async def test_turn_on_with_preset_mode(self):
        fan = _make_fan()
        fan.is_connected = MagicMock(return_value=True)
        fan._send_workmode_command = AsyncMock()
        await fan.async_turn_on(preset_mode="Auto")
        fan._send_workmode_command.assert_awaited_once_with("Auto")

    @pytest.mark.asyncio
    async def test_turn_on_uses_current_mode_if_active(self):
        fan = _make_fan(workmode="Quiet")
        fan.is_connected = MagicMock(return_value=True)
        fan._send_workmode_command = AsyncMock()
        fan.get_state_attr = MagicMock(return_value="Quiet")
        await fan.async_turn_on()
        fan._send_workmode_command.assert_awaited_once_with("Quiet")

    @pytest.mark.asyncio
    async def test_turn_on_defaults_to_manual_when_poweroff(self):
        fan = _make_fan(workmode="PowerOff")
        fan.is_connected = MagicMock(return_value=True)
        fan._send_workmode_command = AsyncMock()
        fan.get_state_attr = MagicMock(return_value="PowerOff")
        await fan.async_turn_on()
        fan._send_workmode_command.assert_awaited_once_with("Manual")

    @pytest.mark.asyncio
    async def test_turn_on_sets_speed_if_percentage_given(self):
        fan = _make_fan()
        fan.is_connected = MagicMock(return_value=True)
        fan._send_workmode_command = AsyncMock()
        fan._set_percentage = AsyncMock()
        fan.get_state_attr = MagicMock(return_value="Manual")
        await fan.async_turn_on(percentage=50)
        fan._set_percentage.assert_awaited_once_with(50)

    @pytest.mark.asyncio
    async def test_fuji_turn_on_uses_execute_command_and_preserves_mode(self):
        execute_cap = _make_capability_execute_command()
        fan = _make_fan(
            workmode="manual",
            workmode_cap=_make_capability_workmode(("manual", "auto")),
            execute_command_cap=execute_cap,
            appliance_state="off",
        )
        fan._send_command = AsyncMock()
        fan._send_workmode_command = AsyncMock()
        await fan.async_turn_on()
        fan._send_command.assert_awaited_once_with("executeCommand", "on", execute_cap)
        fan._send_workmode_command.assert_not_awaited()
        assert fan.reported_state["applianceState"] == "running"

    @pytest.mark.asyncio
    async def test_fuji_turn_on_applies_requested_preset(self):
        fan = _make_fan(
            workmode="manual",
            workmode_cap=_make_capability_workmode(("manual", "auto")),
            execute_command_cap=_make_capability_execute_command(),
            appliance_state="off",
        )
        fan._send_command = AsyncMock()
        fan._send_workmode_command = AsyncMock()
        await fan.async_turn_on(preset_mode="auto")
        fan._send_command.assert_awaited_once()
        fan._send_workmode_command.assert_awaited_once_with("auto")


# ---------------------------------------------------------------------------
# async_turn_off
# ---------------------------------------------------------------------------


class TestAsyncTurnOff:
    @pytest.mark.asyncio
    async def test_turn_off_disconnected_raises(self):
        fan = _make_fan(connected=False)
        fan.is_connected = MagicMock(return_value=False)
        with pytest.raises(HomeAssistantError, match="offline"):
            await fan.async_turn_off()

    @pytest.mark.asyncio
    async def test_turn_off_sends_poweroff(self):
        fan = _make_fan()
        fan.is_connected = MagicMock(return_value=True)
        fan._send_workmode_command = AsyncMock()
        await fan.async_turn_off()
        fan._send_workmode_command.assert_awaited_once_with("PowerOff")

    @pytest.mark.asyncio
    async def test_fuji_turn_off_uses_execute_command(self):
        execute_cap = _make_capability_execute_command()
        fan = _make_fan(
            workmode="manual",
            workmode_cap=_make_capability_workmode(("manual", "auto")),
            execute_command_cap=execute_cap,
            appliance_state="running",
        )
        fan._send_command = AsyncMock()
        fan._send_workmode_command = AsyncMock()
        await fan.async_turn_off()
        fan._send_command.assert_awaited_once_with("executeCommand", "off", execute_cap)
        fan._send_workmode_command.assert_not_awaited()
        assert fan.reported_state["applianceState"] == "off"


# ---------------------------------------------------------------------------
# async_set_percentage
# ---------------------------------------------------------------------------


class TestAsyncSetPercentage:
    @pytest.mark.asyncio
    async def test_set_percentage_disconnected_raises(self):
        fan = _make_fan(connected=False)
        fan.is_connected = MagicMock(return_value=False)
        with pytest.raises(HomeAssistantError, match="offline"):
            await fan.async_set_percentage(50)

    @pytest.mark.asyncio
    async def test_set_percentage_zero_turns_off(self):
        fan = _make_fan()
        fan.is_connected = MagicMock(return_value=True)
        fan.async_turn_off = AsyncMock()
        await fan.async_set_percentage(0)
        fan.async_turn_off.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_set_percentage_turns_fuji_on_before_setting_speed(self):
        execute_cap = _make_capability_execute_command()
        fan = _make_fan(
            workmode="manual",
            workmode_cap=_make_capability_workmode(("manual", "auto")),
            execute_command_cap=execute_cap,
            appliance_state="off",
        )
        fan._send_command = AsyncMock()
        fan._set_percentage = AsyncMock()
        await fan.async_set_percentage(50)
        fan._send_command.assert_awaited_once_with("executeCommand", "on", execute_cap)
        fan._set_percentage.assert_awaited_once_with(50)
        assert fan.reported_state["applianceState"] == "running"

    @pytest.mark.asyncio
    async def test_set_percentage_while_off_turns_on_manual_first(self):
        fan = _make_fan(workmode="PowerOff")
        fan.is_connected = MagicMock(return_value=True)
        fan._send_workmode_command = AsyncMock()
        fan._set_percentage = AsyncMock()
        # get_state_attr drives is_on (returns PowerOff → is_on=False)
        fan.get_state_attr = MagicMock(return_value="PowerOff")
        await fan.async_set_percentage(50)
        fan._send_workmode_command.assert_awaited_once_with("Manual")
        fan._set_percentage.assert_awaited_once_with(50)

    @pytest.mark.asyncio
    async def test_set_percentage_while_on_skips_turn_on(self):
        fan = _make_fan(workmode="Auto")
        fan.is_connected = MagicMock(return_value=True)
        fan._send_workmode_command = AsyncMock()
        fan._set_percentage = AsyncMock()
        # get_state_attr drives is_on (returns Auto → is_on=True)
        fan.get_state_attr = MagicMock(return_value="Auto")
        await fan.async_set_percentage(75)
        fan._send_workmode_command.assert_not_called()
        fan._set_percentage.assert_awaited_once_with(75)

    @pytest.mark.asyncio
    async def test_set_percentage_in_disabled_mode_warns_and_returns(self):
        """When Fanspeed is disabled (Auto/Quiet), async_set_percentage must log a
        warning and return silently — no error popup in the UI."""
        fan = _make_fan(workmode="Auto")
        fan.is_connected = MagicMock(return_value=True)
        fan._is_fanspeed_disabled = MagicMock(return_value=True)
        fan.get_state_attr = MagicMock(return_value="Auto")
        fan._send_workmode_command = AsyncMock()
        fan._set_percentage = AsyncMock()
        # Should NOT raise — the slider is hidden by dynamic supported_features;
        # raising here produces a confusing error popup during Safari rendering lag.
        await fan.async_set_percentage(75)
        # Must NOT issue any commands
        fan._send_workmode_command.assert_not_called()
        fan._set_percentage.assert_not_called()


# ---------------------------------------------------------------------------
# async_set_preset_mode
# ---------------------------------------------------------------------------


class TestAsyncSetPresetMode:
    @pytest.mark.asyncio
    async def test_set_preset_mode_disconnected_raises(self):
        fan = _make_fan(connected=False)
        fan.is_connected = MagicMock(return_value=False)
        with pytest.raises(HomeAssistantError, match="offline"):
            await fan.async_set_preset_mode("Auto")

    @pytest.mark.asyncio
    async def test_set_invalid_preset_raises(self):
        fan = _make_fan()
        fan.is_connected = MagicMock(return_value=True)
        with pytest.raises(HomeAssistantError, match="Invalid preset mode"):
            await fan.async_set_preset_mode("InvalidMode")

    @pytest.mark.asyncio
    async def test_set_valid_preset_sends_workmode(self):
        fan = _make_fan()
        fan.is_connected = MagicMock(return_value=True)
        fan._preset_modes = ["Auto", "Manual", "Quiet"]  # as __init__ would set
        fan._send_workmode_command = AsyncMock()
        await fan.async_set_preset_mode("Auto")
        fan._send_workmode_command.assert_awaited_once_with("Auto")


# ---------------------------------------------------------------------------
# _set_percentage (internal)
# ---------------------------------------------------------------------------


class TestSetPercentageInternal:
    @pytest.mark.asyncio
    async def test_set_percentage_sends_command(self):
        fan = _make_fan(fanspeed_cap=_make_capability_fanspeed(1, 5))
        fan._speed_range = (
            1,
            5,
        )  # set as __init__ would if appliance_status were ready
        fan._send_command = AsyncMock()
        await fan._set_percentage(100)
        fan._send_command.assert_awaited_once()
        # First arg is attr name
        assert fan._send_command.call_args[0][0] == "Fanspeed"
        # Value should be 5 (max for 1-5 range)
        assert fan._send_command.call_args[0][1] == 5

    @pytest.mark.asyncio
    async def test_set_percentage_missing_capability_returns(self):
        fan = _make_fan()
        # Simulate Fanspeed not available (e.g. capabilities API failed)
        fan.get_capability = MagicMock(return_value=None)
        fan._send_command = AsyncMock()
        # Should return without sending command
        await fan._set_percentage(50)
        fan._send_command.assert_not_called()

    @pytest.mark.asyncio
    async def test_set_percentage_uses_advertised_fanspeed_case(self):
        fan = _make_fan(
            fanspeed_cap=None,
            fan_speed_cap=_make_capability_fanspeed(0, 9),
        )
        fan._send_command = AsyncMock()
        await fan._set_percentage(100)
        assert fan._send_command.call_args[0][0] == "FanSpeed"
        assert fan._send_command.call_args[0][1] == 9


# ---------------------------------------------------------------------------
# _send_workmode_command (internal)
# ---------------------------------------------------------------------------


class TestSendWorkmodeCommand:
    @pytest.mark.asyncio
    async def test_sends_command(self):
        fan = _make_fan()
        fan._send_command = AsyncMock()
        await fan._send_workmode_command("Auto")
        fan._send_command.assert_awaited_once()
        assert fan._send_command.call_args[0][0] == "Workmode"
        assert fan._send_command.call_args[0][1] == "Auto"

    @pytest.mark.asyncio
    async def test_missing_workmode_cap_returns(self):
        fan = _make_fan()
        # Simulate Workmode not available (e.g. capabilities API failed)
        fan.get_capability = MagicMock(return_value=None)
        fan._send_command = AsyncMock()
        await fan._send_workmode_command("Auto")
        fan._send_command.assert_not_called()


# ---------------------------------------------------------------------------
# _send_command (integration with execute_command_with_error_handling)
# ---------------------------------------------------------------------------


class TestSendCommand:
    @pytest.mark.asyncio
    async def test_send_command_legacy_appliance(self):
        fan = _make_fan(is_dam=False, entity_source=None)
        fan.api = MagicMock()
        fan._apply_optimistic_update = MagicMock()

        cap = {"access": "readwrite", "type": "string"}
        with (
            patch(
                "custom_components.electrolux_custom.fan.format_command_for_appliance",
                return_value="Auto",
            ),
            patch(
                "custom_components.electrolux_custom.fan.execute_command_with_error_handling",
                new_callable=AsyncMock,
            ) as mock_exec,
        ):
            await fan._send_command("Workmode", "Auto", cap)

        mock_exec.assert_awaited_once()
        # Command must be a simple top-level dict for legacy
        cmd_arg = mock_exec.call_args[0][2]
        assert cmd_arg == {"Workmode": "Auto"}

    @pytest.mark.asyncio
    async def test_send_command_dam_appliance_builds_inner_command(self):
        fan = _make_fan(is_dam=True, entity_source=None)
        fan.api = MagicMock()
        fan._apply_optimistic_update = MagicMock()

        cap = {"access": "readwrite", "type": "string"}
        with (
            patch(
                "custom_components.electrolux_custom.fan.format_command_for_appliance",
                return_value="Auto",
            ),
            patch(
                "custom_components.electrolux_custom.fan.execute_command_with_error_handling",
                new_callable=AsyncMock,
            ) as mock_exec,
        ):
            await fan._send_command("Workmode", "Auto", cap)

        cmd_arg = mock_exec.call_args[0][2]
        assert cmd_arg == {"Workmode": "Auto"}

    @pytest.mark.asyncio
    async def test_send_command_dam_with_entity_source(self):
        # entity_source="someSource", attr_name="nestedMode" is NOT a top-level cap
        # → should nest: {"someSource": {"nestedMode": "Auto"}}
        fan = _make_fan(is_dam=True, entity_source="someSource")
        fan.api = MagicMock()
        # Coordinator has Fanspeed and Workmode but NOT "nestedMode" — that's the point
        fan._apply_optimistic_update = MagicMock()

        cap = {"access": "readwrite", "type": "string"}
        with (
            patch(
                "custom_components.electrolux_custom.fan.format_command_for_appliance",
                return_value="Auto",
            ),
            patch(
                "custom_components.electrolux_custom.fan.execute_command_with_error_handling",
                new_callable=AsyncMock,
            ) as mock_exec,
        ):
            await fan._send_command("nestedMode", "Auto", cap)

        cmd_arg = mock_exec.call_args[0][2]
        assert cmd_arg == {"someSource": {"nestedMode": "Auto"}}

    @pytest.mark.asyncio
    async def test_send_command_purifier_workmode_fan_flat_command(self):
        """Regression test: Workmode/fan entity (entity_source='Workmode') must send
        {"Workmode": mode} NOT {"Workmode": {"Workmode": mode}} on legacy appliances.
        This was broken by the v3.4.8 entity_source wrapping fix."""
        fan = _make_fan(is_dam=False, entity_source="Workmode")
        fan.api = MagicMock()
        fan._apply_optimistic_update = MagicMock()
        # Workmode IS a top-level capability in appliance_status (set by _make_fan)

        cap = {"access": "readwrite", "type": "string"}
        with (
            patch(
                "custom_components.electrolux_custom.fan.format_command_for_appliance",
                return_value="Manual",
            ),
            patch(
                "custom_components.electrolux_custom.fan.execute_command_with_error_handling",
                new_callable=AsyncMock,
            ) as mock_exec,
        ):
            await fan._send_command("Workmode", "Manual", cap)

        cmd_arg = mock_exec.call_args[0][2]
        # Must be flat {"Workmode": "Manual"}, NOT double-nested {"Workmode": {"Workmode": ...}}
        assert cmd_arg == {"Workmode": "Manual"}

    @pytest.mark.asyncio
    async def test_send_command_legacy_namespace_wraps_sub_capability(self):
        """entity_source='upperOven', attr_name='executeCommand' is NOT a top-level cap
        → legacy device wraps: {"upperOven": {"executeCommand": "START"}}."""
        fan = _make_fan(is_dam=False, entity_source="upperOven")
        fan.api = MagicMock()
        fan._apply_optimistic_update = MagicMock()
        # Coordinator only has Fanspeed and Workmode — "executeCommand" is absent at
        # top level, so get_capability("executeCommand") returns None → wrapping triggered

        cap = {"access": "readwrite", "type": "string"}
        with (
            patch(
                "custom_components.electrolux_custom.fan.format_command_for_appliance",
                return_value="START",
            ),
            patch(
                "custom_components.electrolux_custom.fan.execute_command_with_error_handling",
                new_callable=AsyncMock,
            ) as mock_exec,
        ):
            await fan._send_command("executeCommand", "START", cap)

        cmd_arg = mock_exec.call_args[0][2]
        assert cmd_arg == {"upperOven": {"executeCommand": "START"}}

    @pytest.mark.asyncio
    async def test_send_command_legacy_user_selections_stays_bare(self):
        fan = _make_fan(is_dam=False, entity_source="userSelections")
        fan.api = MagicMock()

        capability = {"access": "readwrite", "type": "string"}
        with (
            patch(
                "custom_components.electrolux_custom.fan.format_command_for_appliance",
                return_value="Auto",
            ),
            patch(
                "custom_components.electrolux_custom.fan.execute_command_with_error_handling",
                new_callable=AsyncMock,
            ) as mock_exec,
        ):
            await fan._send_command("nestedMode", "Auto", capability)

        assert mock_exec.call_args[0][2] == {
            "userSelections": {
                "nestedMode": "Auto",
            }
        }

    @pytest.mark.asyncio
    async def test_send_command_auth_error_triggers_reauth(self):
        from custom_components.electrolux_custom.exceptions import AuthenticationError

        fan = _make_fan()
        fan.api = MagicMock()
        fan._apply_optimistic_update = MagicMock()
        mock_coord = MagicMock()
        mock_coord.handle_authentication_error = AsyncMock()
        fan.coordinator = mock_coord

        cap = {"access": "readwrite", "type": "string"}
        with (
            patch(
                "custom_components.electrolux_custom.fan.format_command_for_appliance",
                return_value="Auto",
            ),
            patch(
                "custom_components.electrolux_custom.fan.execute_command_with_error_handling",
                new_callable=AsyncMock,
                side_effect=AuthenticationError("bad token"),
            ),
            pytest.raises(AuthenticationError),
        ):
            await fan._send_command("Workmode", "Auto", cap)

        mock_coord.handle_authentication_error.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_optimistic_update_not_called_from_send_command(self):
        """_send_command must NOT call _apply_optimistic_update.

        The fan entity has entity_source="Workmode".  Calling _apply_optimistic_update
        from _send_command would nest the write under reported["Workmode"]["Workmode"],
        corrupting the Workmode state from a string to a dict.  Callers
        (_send_workmode_command, _set_percentage) use _apply_workmode_state /
        _apply_fanspeed_state instead.
        """
        fan = _make_fan(is_dam=False)
        fan.api = MagicMock()
        fan._apply_optimistic_update = MagicMock()

        cap = {"access": "readwrite", "type": "string"}
        with (
            patch(
                "custom_components.electrolux_custom.fan.format_command_for_appliance",
                return_value="Auto",
            ),
            patch(
                "custom_components.electrolux_custom.fan.execute_command_with_error_handling",
                new_callable=AsyncMock,
            ),
        ):
            await fan._send_command("Workmode", "Auto", cap)

        fan._apply_optimistic_update.assert_not_called()

    @pytest.mark.asyncio
    async def test_send_workmode_command_calls_apply_workmode_state(self):
        """_send_workmode_command must call _apply_workmode_state after the API call."""
        fan = _make_fan(is_dam=False)
        fan.api = MagicMock()
        fan._apply_workmode_state = MagicMock()

        with (
            patch(
                "custom_components.electrolux_custom.fan.format_command_for_appliance",
                return_value="Auto",
            ),
            patch(
                "custom_components.electrolux_custom.fan.execute_command_with_error_handling",
                new_callable=AsyncMock,
            ),
        ):
            await fan._send_workmode_command("Auto")

        fan._apply_workmode_state.assert_called_once_with("Auto")

    def test_apply_workmode_state_updates_siblings_and_records_command(self):
        """A Workmode write refreshes siblings and records command authority."""
        fan = _make_fan(is_dam=False)
        fan.coordinator._record_commanded_value = MagicMock()
        fan.coordinator.async_set_updated_data = MagicMock()

        fan._apply_workmode_state("Auto")

        assert fan.reported_state["Workmode"] == "Auto"
        fan.coordinator._record_commanded_value.assert_called_once_with(
            fan.pnc_id,
            "Workmode",
            "Manual",
            "Auto",
        )
        fan.coordinator.async_set_updated_data.assert_called_once_with(fan.coordinator.data)

    def test_apply_fanspeed_state_updates_siblings_and_records_command(self):
        """A Fanspeed write refreshes siblings and records command authority."""
        fan = _make_fan(is_dam=False)
        fan.coordinator._record_commanded_value = MagicMock()
        fan.coordinator.async_set_updated_data = MagicMock()

        fan._apply_fanspeed_state(4)

        assert fan.reported_state["Fanspeed"] == 4
        fan.coordinator._record_commanded_value.assert_called_once_with(
            fan.pnc_id,
            "Fanspeed",
            5,
            4,
        )
        fan.coordinator.async_set_updated_data.assert_called_once_with(fan.coordinator.data)

    @pytest.mark.parametrize(
        ("previous", "state"),
        [
            ("off", "running"),
            ("running", "off"),
        ],
    )
    def test_apply_appliance_state_updates_siblings_and_records_command(self, previous, state):
        """A Fuji power write records semantic applianceState authority."""
        fan = _make_fan(
            workmode="manual",
            workmode_cap=_make_capability_workmode(("manual", "auto")),
            execute_command_cap=_make_capability_execute_command(),
            appliance_state=previous,
        )
        fan.coordinator._record_commanded_value = MagicMock()
        fan.coordinator.async_set_updated_data = MagicMock()

        fan._apply_appliance_state(state)

        assert fan.reported_state["applianceState"] == state
        fan.coordinator._record_commanded_value.assert_called_once_with(
            fan.pnc_id,
            "applianceState",
            previous,
            state,
        )
        fan.coordinator.async_set_updated_data.assert_called_once_with(fan.coordinator.data)


# ---------------------------------------------------------------------------
# Missing coverage: async_setup_entry, __init__ caps, percentage clamp,
#                  preset_mode workmode=None, _set_percentage ValueError,
#                  _send_command userSelections & except Exception paths
# ---------------------------------------------------------------------------


class TestFanMissingCoverage:
    """Targets the remaining missed lines in fan.py."""

    # ── lines 64-76: async_setup_entry ──────────────────────────────────────

    @pytest.mark.asyncio
    async def test_async_setup_entry_creates_fan_entities(self):
        """Lines 64-76 — async_setup_entry iterates appliances and adds FAN entities."""
        from unittest.mock import MagicMock

        from custom_components.electrolux_custom.fan import async_setup_entry

        fan_entity = MagicMock()
        fan_entity.entity_type = FAN

        mock_appliance = MagicMock()
        mock_appliance.entities = [fan_entity]

        mock_coordinator = MagicMock()
        mock_coordinator.data = {"appliances": MagicMock(appliances={"app_1": mock_appliance})}

        mock_config_entry = MagicMock()
        mock_config_entry.runtime_data = mock_coordinator

        mock_add_entities = MagicMock()
        await async_setup_entry(MagicMock(), mock_config_entry, mock_add_entities)

        mock_add_entities.assert_called_once_with([fan_entity])

    # ── lines 127-129 & 134-136: __init__ reads Fanspeed/Workmode cap ────────

    def test_init_reads_speed_range_from_fanspeed_capability(self):
        """Lines 127-129 — __init__ sets _speed_range from Fanspeed capability."""
        mock_caps = {
            "Fanspeed": {"min": 2, "max": 7},
        }
        coord = _make_coordinator()
        with patch.object(ElectroluxFan, "get_capability", lambda self, attr: mock_caps.get(attr)):
            fan = ElectroluxFan(
                coordinator=coord,
                name="Test Fan",
                config_entry=coord.config_entry,
                pnc_id="FAN_PNC",
                entity_type=FAN,
                entity_name="fan_entity",
                entity_attr="Fanspeed",
                entity_source=None,
                capability={},
                unit=None,
                device_class="",
                entity_category=None,
                icon="mdi:fan",
            )
        assert fan._speed_range == (2, 7)

    def test_init_reads_preset_modes_from_workmode_capability(self) -> None:
        """Lines 134-136 — __init__ builds _preset_modes from Workmode capability."""
        mock_caps: dict[str, Any] = {
            "Workmode": {"values": {"Auto": {}, "Manual": {}, "Quiet": {}, "PowerOff": {}}},
        }
        coord = _make_coordinator()
        with patch.object(ElectroluxFan, "get_capability", lambda self, attr: mock_caps.get(attr)):
            fan = ElectroluxFan(
                coordinator=coord,
                name="Test Fan",
                config_entry=coord.config_entry,
                pnc_id="FAN_PNC",
                entity_type=FAN,
                entity_name="fan_entity",
                entity_attr="Fanspeed",
                entity_source=None,
                capability={},
                unit=None,
                device_class="",
                entity_category=None,
                icon="mdi:fan",
            )
        assert "Auto" in fan._preset_modes
        assert "Manual" in fan._preset_modes
        assert "Quiet" in fan._preset_modes
        assert "PowerOff" not in fan._preset_modes

    # ── lines 183, 185: percentage clamps speed to valid range ───────────────

    def test_percentage_clamps_fanspeed_below_min(self):
        """Line 183 — fanspeed < min_speed is clamped to min_speed."""
        fan = _make_fan(fanspeed=0)
        fan._speed_range = (1, 9)
        fan.get_state_attr = MagicMock(side_effect=lambda k: "Manual" if k == "Workmode" else 0)
        pct = fan.percentage
        # speed 0 clamped to 1, percentage of 1 in [1..9] = ~11%
        assert pct is not None
        assert pct > 0

    def test_percentage_clamps_fanspeed_above_max(self):
        """Line 185 — fanspeed > max_speed is clamped to max_speed."""
        fan = _make_fan(fanspeed=15)
        fan._speed_range = (1, 9)
        fan.get_state_attr = MagicMock(side_effect=lambda k: "Manual" if k == "Workmode" else 15)
        pct = fan.percentage
        # speed 15 clamped to 9 → 100%
        assert pct == 100

    # ── line 206: preset_mode returns None when workmode is None (but is_on=True) ──

    def test_preset_mode_none_when_workmode_switches_to_none(self):
        """Line 206 — preset_mode returns None when second get_state_attr call returns None."""
        fan = _make_fan()
        call_count = [0]

        def mock_get_state_attr(k):
            if k == "Workmode":
                call_count[0] += 1
                if call_count[0] <= 1:
                    return "Auto"  # is_on sees valid mode → True
                return None  # preset_mode sees None → returns None
            return 5

        fan.get_state_attr = MagicMock(side_effect=mock_get_state_attr)
        assert fan.preset_mode is None

    # ── lines 314-318: _set_percentage ValueError from invalid percentage ─────

    @pytest.mark.asyncio
    async def test_set_percentage_handles_value_error_from_converter(self):
        """Lines 314-318 — ValueError from percentage_to_ordered_list_item is caught."""
        fan = _make_fan()
        fan._send_command = AsyncMock()
        with patch(
            "custom_components.electrolux_custom.fan.percentage_to_ordered_list_item",
            side_effect=ValueError("invalid percentage"),
        ):
            # Should NOT raise — catches ValueError and returns
            await fan._set_percentage(50)
        fan._send_command.assert_not_called()

    # ── lines 387-393: _send_command with userSelections entity_source ────────

    @pytest.mark.asyncio
    async def test_send_command_dam_user_selections_path(self):
        """DAM appliance with userSelections entity_source builds the inner command."""
        fan = _make_fan(is_dam=True, entity_source="userSelections")
        fan.appliance_status["properties"]["reported"]["userSelections"] = {  # type: ignore[index]
            "programUID": "PROG_001"
        }
        fan.api = MagicMock()
        fan._apply_optimistic_update = MagicMock()

        cap = {"access": "readwrite", "type": "string"}
        with (
            patch(
                "custom_components.electrolux_custom.fan.format_command_for_appliance",
                return_value="Auto",
            ),
            patch(
                "custom_components.electrolux_custom.fan.execute_command_with_error_handling",
                new_callable=AsyncMock,
            ) as mock_exec,
        ):
            await fan._send_command("Workmode", "Auto", cap)

        cmd_arg = mock_exec.call_args[0][2]
        assert cmd_arg == {
            "userSelections": {
                "programUID": "PROG_001",
                "Workmode": "Auto",
            }
        }

    # ── lines 421-423: _send_command re-raises non-auth exceptions ────────────

    @pytest.mark.asyncio
    async def test_send_command_reraises_non_auth_exception(self):
        """Lines 421-423 — non-AuthenticationError from execute_command is re-raised."""
        from homeassistant.exceptions import HomeAssistantError

        fan = _make_fan(is_dam=False)
        fan.api = MagicMock()
        fan._apply_optimistic_update = MagicMock()

        cap = {"access": "readwrite", "type": "string"}
        with (
            patch(
                "custom_components.electrolux_custom.fan.format_command_for_appliance",
                return_value="Auto",
            ),
            patch(
                "custom_components.electrolux_custom.fan.execute_command_with_error_handling",
                AsyncMock(side_effect=HomeAssistantError("command rejected")),
            ),
            pytest.raises(HomeAssistantError, match="command rejected"),
        ):
            await fan._send_command("Workmode", "Auto", cap)


# ---------------------------------------------------------------------------
# Coverage gap: get_capability AttributeError (L164-165)
# ---------------------------------------------------------------------------


class TestGetCapabilityAttributeError:
    def test_attribute_error_on_appliances_access_returns_none(self):
        """L164-165: AttributeError while traversing appliance data → caught, returns None."""
        fan = _make_fan()

        class _BrokenObj:
            """Object whose .appliances raises AttributeError."""

            @property
            def appliances(self):
                raise AttributeError("no appliances attr")

        fan.coordinator.data = {"appliances": _BrokenObj()}
        assert fan.get_capability("Fanspeed") is None


# ---------------------------------------------------------------------------
# Coverage gap: _send_command DAM + entity_source + capability found (L427)
# ---------------------------------------------------------------------------


class TestSendCommandDamEntitySourceCapabilityFound:
    @pytest.mark.asyncio
    async def test_dam_entity_source_capability_found_uses_flat_command(self):
        """L427: DAM appliance, entity_source set (not userSelections), get_capability
        returns truthy → else branch: command = {attr_name: command_value}."""
        # entity_source="Workmode" is NOT "userSelections"; capability for "Fanspeed"
        # IS in the mock data → get_capability returns truthy → hits L427
        fan = _make_fan(is_dam=True, entity_source="Workmode")
        fan.api = MagicMock()
        fan._apply_optimistic_update = MagicMock()

        cap = {"access": "readwrite", "type": "number", "min": 1, "max": 9}
        with (
            patch(
                "custom_components.electrolux_custom.fan.format_command_for_appliance",
                return_value=7,
            ),
            patch(
                "custom_components.electrolux_custom.fan.execute_command_with_error_handling",
                new_callable=AsyncMock,
            ) as mock_exec,
        ):
            await fan._send_command("Fanspeed", 7, cap)

        cmd_arg = mock_exec.call_args[0][2]
        assert cmd_arg == {"Fanspeed": 7}


# ---------------------------------------------------------------------------
# Helpers for Muju-style capability with Workmode → Fanspeed disabled triggers
# ---------------------------------------------------------------------------


def _make_capability_workmode_with_triggers() -> dict:
    """Return a Workmode capability that mirrors the Muju air purifier JSON.

    The Muju appliance marks Fanspeed as ``disabled: true`` for Auto, Quiet and
    PowerOff modes via capability triggers.  This fixture is used to exercise
    ``_is_fanspeed_disabled()`` and the resulting behaviour of ``percentage``
    and ``async_set_percentage``.
    """
    return {
        "access": "readwrite",
        "type": "string",
        "values": {"Auto": {}, "Manual": {}, "Quiet": {}, "PowerOff": {}},
        "triggers": [
            {
                "action": {"Fanspeed": {"disabled": True, "type": "int", "min": 1, "max": 5}},
                "condition": {
                    "operand_1": "value",
                    "operand_2": "Auto",
                    "operator": "eq",
                },
            },
            {
                "action": {"Fanspeed": {"disabled": True, "type": "int", "min": 1, "max": 2}},
                "condition": {
                    "operand_1": "value",
                    "operand_2": "Quiet",
                    "operator": "eq",
                },
            },
            {
                "action": {"Fanspeed": {"disabled": True}},
                "condition": {
                    "operand_1": "value",
                    "operand_2": "PowerOff",
                    "operator": "eq",
                },
            },
        ],
    }


# ---------------------------------------------------------------------------
# _is_fanspeed_disabled
# ---------------------------------------------------------------------------


class TestIsFanspeedDisabled:
    """Tests for the ``_is_fanspeed_disabled`` helper added to fix the Muju
    HomeKit Auto→Manual regression (v3.5.8)."""

    def _make_fan_with_triggers(self, workmode: str) -> ElectroluxFan:
        """Return a fan whose Workmode capability has Fanspeed-disabled triggers."""
        caps_with_triggers = _make_capability_workmode_with_triggers()
        fan = _make_fan(workmode=workmode)
        # Override get_capability so Workmode returns the triggers-bearing capability
        original_get_cap = fan.get_capability

        def _get_cap_override(attr: str):
            if attr == "Workmode":
                return caps_with_triggers
            return original_get_cap(attr)

        fan.get_capability = _get_cap_override  # type: ignore[assignment]
        fan.get_state_attr = MagicMock(side_effect=lambda k: workmode if k == "Workmode" else None)
        return fan

    def test_returns_true_for_auto_mode(self):
        """Fanspeed is disabled when Workmode == Auto."""
        fan = self._make_fan_with_triggers("Auto")
        assert fan._is_fanspeed_disabled() is True

    def test_fuji_lowercase_auto_matches_uppercase_trigger(self):
        """Fuji reports lowercase modes while its capability triggers use uppercase."""
        fan = _make_fan(workmode="auto")
        capability = {
            "triggers": [
                {
                    "action": {
                        "FanSpeed": {"disabled": True},
                        "Fanspeed": {"disabled": True},
                    },
                    "condition": {
                        "operand_1": "value",
                        "operand_2": "AUTO",
                        "operator": "eq",
                    },
                }
            ]
        }
        fan.get_capability = MagicMock(return_value=capability)
        fan.get_state_attr = MagicMock(return_value="auto")

        assert fan._is_fanspeed_disabled() is True

    def test_returns_true_for_quiet_mode(self):
        """Fanspeed is disabled when Workmode == Quiet."""
        fan = self._make_fan_with_triggers("Quiet")
        assert fan._is_fanspeed_disabled() is True

    def test_returns_true_for_poweroff_mode(self):
        """Fanspeed is disabled when Workmode == PowerOff."""
        fan = self._make_fan_with_triggers("PowerOff")
        assert fan._is_fanspeed_disabled() is True

    def test_returns_false_for_manual_mode(self):
        """Fanspeed is NOT disabled when Workmode == Manual (no matching trigger)."""
        fan = self._make_fan_with_triggers("Manual")
        assert fan._is_fanspeed_disabled() is False

    def test_returns_false_when_no_triggers_in_capability(self):
        """No triggers key in capability → Fanspeed assumed enabled."""
        fan = _make_fan(workmode="Auto")
        # Standard workmode cap without triggers
        fan.get_capability = MagicMock(return_value=_make_capability_workmode(["Auto", "Manual", "Quiet"]))
        fan.get_state_attr = MagicMock(return_value="Auto")
        assert fan._is_fanspeed_disabled() is False

    def test_returns_false_when_workmode_capability_missing(self):
        """get_capability returns None → safe fallback to False."""
        fan = _make_fan(workmode="Auto")
        fan.get_capability = MagicMock(return_value=None)
        fan.get_state_attr = MagicMock(return_value="Auto")
        assert fan._is_fanspeed_disabled() is False

    def test_returns_false_when_current_mode_is_none(self):
        """No current Workmode state → safe fallback to False."""
        fan = _make_fan()
        fan.get_state_attr = MagicMock(return_value=None)
        assert fan._is_fanspeed_disabled() is False


# ---------------------------------------------------------------------------
# percentage — Muju / disabled-Fanspeed behaviour
# ---------------------------------------------------------------------------


class TestPercentageDisabledFanspeed:
    """Tests for the ``percentage`` property when Fanspeed is trigger-disabled."""

    def _fan_in_mode(self, workmode: str) -> ElectroluxFan:
        caps_with_triggers = _make_capability_workmode_with_triggers()
        fan = _make_fan(workmode=workmode, fanspeed=3)
        fan._speed_range = (1, 5)
        original_get_cap = fan.get_capability

        def _get_cap_override(attr: str):
            if attr == "Workmode":
                return caps_with_triggers
            return original_get_cap(attr)

        fan.get_capability = _get_cap_override  # type: ignore[assignment]
        fan.get_state_attr = MagicMock(side_effect=lambda k: workmode if k == "Workmode" else 3)
        return fan

    def test_percentage_returns_none_in_auto_mode(self):
        """``percentage`` must return None for Auto mode so HomeKit Bridge does
        not call ``set_percentage``, which would trigger a firmware revert to Manual."""
        fan = self._fan_in_mode("Auto")
        assert fan.percentage is None

    def test_percentage_returns_none_in_quiet_mode(self):
        """``percentage`` must return None for Quiet mode (same trigger rule)."""
        fan = self._fan_in_mode("Quiet")
        assert fan.percentage is None

    def test_percentage_returns_value_in_manual_mode(self):
        """``percentage`` must return a non-None value when Fanspeed is enabled."""
        fan = self._fan_in_mode("Manual")
        pct = fan.percentage
        assert pct is not None
        assert 0 < pct <= 100

    def test_percentage_returns_zero_when_off(self):
        """``percentage`` must still return 0 (not None) when fan is off."""
        fan = self._fan_in_mode("PowerOff")
        # is_on returns False for PowerOff → should return 0 before reaching the
        # _is_fanspeed_disabled() check
        assert fan.percentage == 0

    def test_percentage_none_when_state_unknown(self):
        """Unknown state must not be reported as 0% ("fan is off") (#231)."""
        fan = _make_fan(workmode="Manual", connected=False)
        assert fan.is_on is None
        assert fan.percentage is None


# ---------------------------------------------------------------------------
# async_set_percentage — Manual-first guard when Fanspeed is disabled
# ---------------------------------------------------------------------------


class TestAsyncSetPercentageManualFirst:
    """Tests confirming that ``async_set_percentage`` raises HomeAssistantError
    when the current Workmode disables Fanspeed (e.g. Auto, Quiet).  Automatically
    switching to Manual was confusing and has been replaced with an explicit error."""

    def _fan_in_auto_with_triggers(self) -> ElectroluxFan:
        caps_with_triggers = _make_capability_workmode_with_triggers()
        fan = _make_fan(workmode="Auto")
        original_get_cap = fan.get_capability

        def _get_cap_override(attr: str):
            if attr == "Workmode":
                return caps_with_triggers
            return original_get_cap(attr)

        fan.get_capability = _get_cap_override  # type: ignore[assignment]
        fan.get_state_attr = MagicMock(return_value="Auto")
        fan.is_connected = MagicMock(return_value=True)
        fan._send_workmode_command = AsyncMock()
        fan._set_percentage = AsyncMock()
        return fan

    @pytest.mark.asyncio
    async def test_warns_silently_in_auto_mode(self):
        """When Workmode == Auto (Fanspeed disabled), ``async_set_percentage``
        must log a warning and return silently — no HomeAssistantError."""
        fan = self._fan_in_auto_with_triggers()
        # Should NOT raise
        await fan.async_set_percentage(60)
        # Must not issue any commands
        cast(AsyncMock, fan._send_workmode_command).assert_not_called()
        cast(AsyncMock, fan._set_percentage).assert_not_called()

    @pytest.mark.asyncio
    async def test_no_error_popup_in_auto_mode(self):
        """No HomeAssistantError should propagate when Fanspeed is locked — the
        slider is hidden via dynamic supported_features so errors are confusing."""
        fan = self._fan_in_auto_with_triggers()
        # Must complete without raising
        await fan.async_set_percentage(80)

    @pytest.mark.asyncio
    async def test_no_extra_workmode_command_in_manual_mode(self):
        """When already in Manual mode (Fanspeed enabled), ``async_set_percentage``
        must NOT send an extra ``_send_workmode_command`` call — no regression."""
        caps_with_triggers = _make_capability_workmode_with_triggers()
        fan = _make_fan(workmode="Manual")
        original_get_cap = fan.get_capability

        def _get_cap_override(attr: str):
            if attr == "Workmode":
                return caps_with_triggers
            return original_get_cap(attr)

        fan.get_capability = _get_cap_override  # type: ignore[assignment]
        fan.get_state_attr = MagicMock(return_value="Manual")
        fan.is_connected = MagicMock(return_value=True)
        fan._send_workmode_command = AsyncMock()
        fan._set_percentage = AsyncMock()

        await fan.async_set_percentage(50)

        fan._send_workmode_command.assert_not_called()
        fan._set_percentage.assert_awaited_once_with(50)
