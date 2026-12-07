"""Test number platform for Electrolux."""

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.number import NumberDeviceClass, NumberMode
from homeassistant.const import EntityCategory, UnitOfTemperature, UnitOfTime
from homeassistant.exceptions import HomeAssistantError

from custom_components.electrolux_custom.const import NUMBER
from custom_components.electrolux_custom.number import ElectroluxNumber

# Real dishwasher capabilities (verbatim excerpt of samples/DW-911473025_00.json).
# Program constraint dicts key their entries *namespaced* —
# "userSelections/glassCareOption" — which is what the #232 programUID gate has
# to match; see tests/test_program_level_key.py.
DW_CAPS = json.loads((Path(__file__).parent / "fixtures" / "dw_user_selections.json").read_text())["capabilities"]


class TestElectroluxNumber:
    """Test the Electrolux Number entity."""

    @pytest.fixture
    def mock_coordinator(self):
        """Create a mock coordinator."""
        coordinator = MagicMock()
        coordinator.hass = MagicMock()
        coordinator.hass.loop = MagicMock()
        coordinator.hass.loop.time.return_value = 1000000.0
        coordinator.config_entry = MagicMock()
        coordinator._last_update_times = {}
        return coordinator

    @pytest.fixture
    def mock_capability(self):
        """Create a mock capability."""
        return {
            "access": "readwrite",
            "type": "number",
            "min": 0,
            "max": 100,
            "step": 1,
            "default": 50,
        }

    @pytest.fixture
    def number_entity(self, mock_coordinator, mock_capability):
        """Create a test number entity."""
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Test Number",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="test_number",
            entity_attr="testAttr",
            entity_source=None,
            capability=mock_capability,
            unit=None,
            device_class=None,
            entity_category=None,
            icon="mdi:test",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        entity.appliance_status = {"properties": {"reported": {"testAttr": 75, "remoteControl": "ENABLED"}}}
        entity.reported_state = {"testAttr": 75, "remoteControl": "ENABLED"}
        return entity

    def test_entity_domain(self, number_entity):
        """Test entity domain property."""
        assert number_entity.entity_domain == "number"

    def test_mode_box_for_many_steps(self, mock_coordinator):
        """Test that entities with >100 steps use BOX mode (e.g., time inputs with 1-min steps)."""
        # Create entity with many steps: 1440 steps (0-1439, step=1)
        capability = {
            "access": "readwrite",
            "type": "number",
            "min": 0,
            "max": 1439,
            "step": 1,
        }
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Target Duration",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="target_duration",
            entity_attr="targetDuration",
            entity_source=None,
            capability=capability,
            unit=UnitOfTime.MINUTES,
            device_class=NumberDeviceClass.DURATION,
            entity_category=EntityCategory.CONFIG,
            icon="mdi:timelapse",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        entity._get_program_constraint = lambda key: None
        entity._is_locked_by_program = lambda: False
        assert entity.mode == NumberMode.BOX

    def test_mode_slider_for_few_steps(self, mock_coordinator):
        """Test that entities with ≤100 steps use SLIDER mode (e.g., temperature, small time ranges)."""
        # Create entity with few steps: 41 steps (30-230, step=5)
        capability = {
            "access": "readwrite",
            "type": "temperature",
            "min": 30,
            "max": 230,
            "step": 5,
        }
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Target Temperature",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="target_temperature",
            entity_attr="targetTemperatureC",
            entity_source=None,
            capability=capability,
            unit=UnitOfTemperature.CELSIUS,
            device_class=NumberDeviceClass.TEMPERATURE,
            entity_category=None,
            icon="mdi:thermometer",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        entity._get_program_constraint = lambda key: None
        entity._is_locked_by_program = lambda: False
        assert entity.mode == NumberMode.SLIDER

    def test_mode_box_with_default_fallback_constraints(self, mock_coordinator):
        """Test mode with fallback constraints (0-100, step=1 → 101 steps → BOX)."""
        # Create entity without constraints - will use fallback values
        # DEFAULT_NUMBER_MIN=0, DEFAULT_NUMBER_MAX=100, DEFAULT_NUMBER_STEP=1
        # This gives 101 steps, which is > threshold of 100, so BOX mode
        capability = {"access": "readwrite", "type": "number"}
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Test Number",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="test_number",
            entity_attr="testAttr",
            entity_source=None,
            capability=capability,
            unit=None,
            device_class=None,
            entity_category=EntityCategory.CONFIG,
            icon="mdi:test",
        )
        entity.hass = mock_coordinator.hass
        entity._get_program_constraint = lambda key: None
        entity._is_locked_by_program = lambda: False
        # Fallback constraints: 0-100, step=1 → 101 steps → BOX
        assert entity.mode == NumberMode.BOX

    def test_device_class_temperature(self, mock_coordinator):
        """Test temperature device class mapping."""
        capability = {"access": "readwrite", "type": "temperature"}
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Temperature",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="temperature",
            entity_attr="targetTemperatureC",
            entity_source=None,
            capability=capability,
            unit=None,
            device_class=None,
            entity_category=EntityCategory.CONFIG,
            icon="mdi:thermometer",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        assert entity.device_class == NumberDeviceClass.TEMPERATURE

    def test_native_value_basic(self, number_entity):
        """Test basic native value retrieval."""
        assert number_entity.native_value == 75

    def test_native_value_time_conversion_target_duration(self, mock_coordinator):
        """Test time conversion for targetDuration (seconds to minutes)."""
        capability = {
            "access": "readwrite",
            "type": "number",
            "min": 0,
            "max": 86400,  # 24 hours in seconds
            "step": 60,
            "default": 3600,
        }
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Target Duration",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="target_duration",
            entity_attr="targetDuration",
            entity_source=None,
            capability=capability,
            unit=UnitOfTime.SECONDS,  # Updated to SECONDS
            device_class=None,
            entity_category=EntityCategory.CONFIG,
            icon="mdi:timelapse",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        entity.appliance_status = {"properties": {"reported": {"targetDuration": 3600}}}  # 3600 seconds
        entity.reported_state = {"targetDuration": 3600}
        assert entity.native_value == 60  # 60 minutes

    def test_native_value_time_conversion_start_time(self, mock_coordinator):
        """Test time conversion for startTime (seconds to minutes)."""
        capability = {
            "access": "readwrite",
            "type": "number",
            "min": 0,
            "max": 86400,  # 24 hours in seconds
            "step": 60,
            "default": 0,
        }
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Start Time",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="start_time",
            entity_attr="startTime",
            entity_source=None,
            capability=capability,
            unit=UnitOfTime.SECONDS,  # Updated to SECONDS
            device_class=None,
            entity_category=EntityCategory.CONFIG,
            icon="mdi:clock-start",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        entity.appliance_status = {"properties": {"reported": {"startTime": 1800}}}  # 1800 seconds
        entity.reported_state = {"startTime": 1800}
        assert entity.native_value == 30  # 30 minutes

    @pytest.mark.parametrize("attr", ["startTime", "stopTime"])
    def test_native_value_start_time_invalid(self, mock_coordinator, mock_capability, attr):
        """Test startTime/stopTime return None for invalid time (-1)."""
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Start Time",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="start_time",
            entity_attr=attr,
            entity_source=None,
            capability=mock_capability,
            unit=UnitOfTime.SECONDS,  # Updated to SECONDS
            device_class=None,
            entity_category=EntityCategory.CONFIG,
            icon="mdi:clock-start",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        entity.appliance_status = {"properties": {"reported": {attr: -1}}}
        entity.reported_state = {attr: -1}
        assert entity.native_value is None

    def test_native_value_food_probe_not_inserted(self, mock_coordinator):
        """Test food probe temperature returns 0 when not inserted."""
        capability = {"access": "readwrite", "type": "temperature"}
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Food Probe Temp",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="food_probe_temp",
            entity_attr="targetFoodProbeTemperatureC",
            entity_source=None,
            capability=capability,
            unit=UnitOfTemperature.CELSIUS,
            device_class="temperature",
            entity_category=None,  # Food probe is not a CONFIG entity
            icon="mdi:thermometer-probe",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        entity.appliance_status = {"properties": {"reported": {"foodProbeInsertionState": "NOT_INSERTED"}}}
        entity.reported_state = {"foodProbeInsertionState": "NOT_INSERTED"}
        assert entity.native_value == 0.0

    def test_native_max_value_program_specific(self, number_entity):
        """Test max value from program-specific constraints."""
        number_entity._get_program_constraint = MagicMock(return_value=80)
        number_entity._is_locked_by_program = MagicMock(return_value=False)
        assert number_entity.native_max_value == 80

    def test_native_max_value_capability_fallback(self, number_entity):
        """Test max value from capability fallback."""
        number_entity._get_program_constraint = MagicMock(return_value=None)
        assert number_entity.native_max_value == 100

    def test_native_max_value_time_conversion(self, mock_coordinator):
        """Test max value time conversion for time entities."""
        capability = {
            "access": "readwrite",
            "type": "number",
            "max": 7200,
        }  # 7200 seconds
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Time Entity",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="time_entity",
            entity_attr="testTime",
            entity_source=None,
            capability=capability,
            unit=UnitOfTime.SECONDS,  # Updated to SECONDS
            device_class=None,
            entity_category=EntityCategory.CONFIG,
            icon="mdi:clock",
        )
        entity._get_program_constraint = MagicMock(return_value=None)
        assert entity.native_max_value == 120  # 7200 seconds = 120 minutes

    def test_native_max_value_temperature_fallback_celsius(self, mock_coordinator):
        """Test targetTemperatureC gets proper fallback max (230°C)."""
        capability = {"access": "readwrite", "type": "temperature"}
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Target Temperature C",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="target_temperature_c",
            entity_attr="targetTemperatureC",
            entity_source=None,
            capability=capability,
            unit=UnitOfTemperature.CELSIUS,
            device_class=NumberDeviceClass.TEMPERATURE,
            entity_category=None,
            icon="mdi:thermometer",
        )
        entity._get_program_constraint = MagicMock(return_value=None)
        entity._is_locked_by_program = MagicMock(return_value=False)
        assert entity.native_max_value == 230.0

    def test_native_max_value_temperature_fallback_fahrenheit(self, mock_coordinator):
        """Test targetTemperatureF gets proper fallback max (446°F)."""
        capability = {"access": "readwrite", "type": "temperature"}
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Target Temperature F",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="target_temperature_f",
            entity_attr="targetTemperatureF",
            entity_source=None,
            capability=capability,
            unit=UnitOfTemperature.FAHRENHEIT,
            device_class=NumberDeviceClass.TEMPERATURE,
            entity_category=None,
            icon="mdi:thermometer",
        )
        entity._get_program_constraint = MagicMock(return_value=None)
        entity._is_locked_by_program = MagicMock(return_value=False)
        assert entity.native_max_value == 446.0

    def test_native_max_value_food_probe_fallback_celsius(self, mock_coordinator):
        """Test targetFoodProbeTemperatureC gets proper fallback max (99°C)."""
        capability = {"access": "readwrite", "type": "temperature"}
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Food Probe Temperature C",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="target_food_probe_temperature_c",
            entity_attr="targetFoodProbeTemperatureC",
            entity_source=None,
            capability=capability,
            unit=UnitOfTemperature.CELSIUS,
            device_class=NumberDeviceClass.TEMPERATURE,
            entity_category=None,
            icon="mdi:thermometer-probe",
        )
        entity._get_program_constraint = MagicMock(return_value=None)
        entity._is_locked_by_program = MagicMock(return_value=False)
        assert entity.native_max_value == 99.0

    def test_native_max_value_food_probe_fallback_fahrenheit(self, mock_coordinator):
        """Test targetFoodProbeTemperatureF gets proper fallback max (210°F)."""
        capability = {"access": "readwrite", "type": "temperature"}
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Food Probe Temperature F",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="target_food_probe_temperature_f",
            entity_attr="targetFoodProbeTemperatureF",
            entity_source=None,
            capability=capability,
            unit=UnitOfTemperature.FAHRENHEIT,
            device_class=NumberDeviceClass.TEMPERATURE,
            entity_category=None,
            icon="mdi:thermometer-probe",
        )
        entity._get_program_constraint = MagicMock(return_value=None)
        entity._is_locked_by_program = MagicMock(return_value=False)
        assert entity.native_max_value == 210.0

    def test_native_min_value_program_specific(self, number_entity):
        """Test min value from program-specific constraints."""
        number_entity._get_program_constraint = MagicMock(return_value=20)
        assert number_entity.native_min_value == 20

    def test_native_min_value_capability_fallback(self, number_entity):
        """Test min value from capability fallback."""
        number_entity._get_program_constraint = MagicMock(return_value=None)
        number_entity.capability = {"min": 10}
        assert number_entity.native_min_value == 10

    def test_native_step_program_specific(self, number_entity):
        """Test step value from program-specific constraints."""
        number_entity._get_program_constraint = MagicMock(side_effect=lambda key: 5 if key == "step" else None)
        assert number_entity.native_step == 5

    def test_native_step_time_conversion(self, mock_coordinator):
        """Test step value time conversion for time entities."""
        capability = {
            "access": "readwrite",
            "type": "number",
            "step": 300,
        }  # 300 seconds
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Time Entity",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="time_entity",
            entity_attr="testTime",
            entity_source=None,
            capability=capability,
            unit=UnitOfTime.SECONDS,  # Updated to SECONDS
            device_class=None,
            entity_category=EntityCategory.CONFIG,
            icon="mdi:clock",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        entity._get_program_constraint = MagicMock(return_value=None)
        assert entity.native_step == 5  # 300 seconds = 5 minutes

    @pytest.mark.asyncio
    async def test_async_set_native_value_basic(self, mock_coordinator, mock_capability):
        """Test basic value setting."""
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Test Number",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="test_number",
            entity_attr="targetDuration",  # Use a supported entity
            entity_source=None,
            capability=mock_capability,
            unit=None,
            device_class=None,
            entity_category=EntityCategory.CONFIG,
            icon="mdi:test",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        entity.api = MagicMock()
        entity.api.execute_appliance_command = AsyncMock()  # Make it async
        entity._rate_limit_command = AsyncMock()
        entity.appliance_status = {"properties": {"reported": {"remoteControl": "ENABLED"}}}

        # Mock async_write_ha_state to avoid hass requirement
        write_mock = MagicMock()
        object.__setattr__(entity, "async_write_ha_state", write_mock)

        # Check that the method returns True
        assert entity._is_supported_by_program()

        with (
            patch.object(entity, "_is_supported_by_program", return_value=True),
            patch("custom_components.electrolux_custom.number.format_command_for_appliance") as mock_format,
            patch.object(entity, "coordinator") as mock_coord,
        ):
            mock_coord.async_request_refresh = AsyncMock()
            mock_coord._last_update_times = {}
            mock_format.return_value = 42
            await entity.async_set_native_value(42.0)

            mock_format.assert_called_once_with(entity.capability, "targetDuration", 42.0)
            entity.api.execute_appliance_command.assert_called_once()

    @pytest.mark.asyncio
    async def test_async_set_native_value_food_probe_not_inserted(self, mock_coordinator):
        """Test setting food probe temperature when not inserted raises error."""
        capability = {"access": "readwrite", "type": "temperature"}
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Food Probe Temp",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="food_probe_temp",
            entity_attr="targetFoodProbeTemperatureC",
            entity_source=None,
            capability=capability,
            unit=UnitOfTemperature.CELSIUS,
            device_class="temperature",
            entity_category=None,
            icon="mdi:thermometer-probe",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        entity.reported_state = {"foodProbeInsertionState": "NOT_INSERTED"}

        with pytest.raises(HomeAssistantError, match="Food probe must be inserted"):
            await entity.async_set_native_value(50.0)

    @pytest.mark.asyncio
    async def test_async_set_native_value_not_supported_by_program(self, number_entity):
        """Test setting value when not supported by program raises error."""
        number_entity._is_supported_by_program = MagicMock(return_value=False)
        number_entity.entity_attr = "someControl"  # Not targetFoodProbeTemperatureC

        with pytest.raises(HomeAssistantError, match="not supported by program"):
            await number_entity.async_set_native_value(50.0)

    @pytest.mark.asyncio
    async def test_async_set_native_value_target_temperature_not_supported_by_program(self, mock_coordinator):
        """Test setting target temperature when not supported by program shows notification and doesn't proceed."""
        capability = {"access": "readwrite", "type": "temperature"}
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Target Temperature",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="target_temperature",
            entity_attr="targetTemperatureC",
            entity_source=None,
            capability=capability,
            unit=UnitOfTemperature.CELSIUS,
            device_class="temperature",
            entity_category=None,
            icon="mdi:thermometer",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        entity.reported_state = {"program": "unsupported_program"}
        entity._is_supported_by_program = MagicMock(return_value=False)

        with pytest.raises(HomeAssistantError, match="not supported by program"):
            await entity.async_set_native_value(180.0)

    @pytest.mark.asyncio
    async def test_async_set_native_value_food_probe_temperature_not_supported_by_program(
        self, mock_coordinator, caplog
    ):
        """Test setting food probe temperature when not supported by program raises error."""
        capability = {"access": "readwrite", "type": "temperature"}
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Food Probe Temperature",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="food_probe_temperature",
            entity_attr="targetFoodProbeTemperatureC",
            entity_source=None,
            capability=capability,
            unit=UnitOfTemperature.CELSIUS,
            device_class="temperature",
            entity_category=None,
            icon="mdi:thermometer-probe",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        entity.appliance_status = {
            "properties": {
                "reported": {
                    "program": "unsupported_program",
                    "foodProbeInsertionState": "INSERTED",
                    "remoteControl": "ENABLED",
                }
            }
        }
        entity._is_supported_by_program = MagicMock(return_value=False)
        entity.api = MagicMock()
        entity.api.execute_appliance_command = AsyncMock(return_value={"result": "success"})
        entity._rate_limit_command = AsyncMock()

        # Mock _get_converted_constraint to return 30.0 for min
        with (
            patch.object(entity, "_get_converted_constraint", return_value=30.0),
            # Mock async_write_ha_state to avoid entity setup issues
            patch.object(entity, "async_write_ha_state"),
            pytest.raises(
                HomeAssistantError,
                match="not supported by program",
            ),
        ):
            await entity.async_set_native_value(70.0)
        capability = {"access": "readwrite", "type": "number", "max": 7200, "step": 60}
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Target Duration",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="target_duration",
            entity_attr="targetDuration",
            entity_source=None,
            capability=capability,
            unit=UnitOfTime.SECONDS,  # Updated to SECONDS
            device_class=None,
            entity_category=EntityCategory.CONFIG,
            icon="mdi:timelapse",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        entity.api = MagicMock()
        entity.api.execute_appliance_command = AsyncMock()  # Make it async
        entity._rate_limit_command = AsyncMock()
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.appliance_status = {"properties": {"reported": {"remoteControl": "ENABLED"}}}

        # Mock async_write_ha_state to avoid hass requirement
        write_mock = MagicMock()
        object.__setattr__(entity, "async_write_ha_state", write_mock)

        with patch("custom_components.electrolux_custom.number.format_command_for_appliance") as mock_format:
            mock_format.return_value = 1800  # 30 minutes in seconds
            await entity.async_set_native_value(30.0)  # 30 minutes

            # Verify the value was converted to seconds before formatting
            mock_format.assert_called_once()
            args = mock_format.call_args[0]
            assert args[2] == 1800  # Should be converted to seconds

    def test_available_property_step_zero(self, number_entity):
        """Test that entity remains available even when step is 0 (Entity Availability Rules)."""
        number_entity._get_program_constraint = MagicMock(return_value=0)
        assert number_entity.available

    def test_available_property_supported_by_program(self, number_entity):
        """Test availability based on program support."""
        number_entity._is_supported_by_program = MagicMock(return_value=True)
        assert number_entity.available

    def test_available_property_always_available_regardless_of_program_support(self, number_entity):
        """Test that entities are always available regardless of program support (Entity Availability Rules)."""
        number_entity._is_supported_by_program = MagicMock(return_value=False)
        assert number_entity.available  # Should remain available

    def test_available_property_target_temperature_supported_by_program(self, mock_coordinator):
        """Test that target temperature is available when supported by program."""
        capability = {"access": "readwrite", "type": "temperature"}
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Target Temperature",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="target_temperature",
            entity_attr="targetTemperatureC",
            entity_source=None,
            capability=capability,
            unit=UnitOfTemperature.CELSIUS,
            device_class="temperature",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:thermometer",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        entity.appliance_status = {"properties": {"reported": {"remoteControl": "ENABLED"}}}
        entity._is_supported_by_program = MagicMock(return_value=True)
        assert entity.available

    def test_available_property_target_temperature_not_supported_by_program(self, mock_coordinator):
        """Test that target temperature is always available (shows 0 when not supported by program)."""
        capability = {"access": "readwrite", "type": "temperature"}
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Target Temperature",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="target_temperature",
            entity_attr="targetTemperatureC",
            entity_source=None,
            capability=capability,
            unit=UnitOfTemperature.CELSIUS,
            device_class="temperature",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:thermometer",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        entity.appliance_status = {"properties": {"reported": {"remoteControl": "ENABLED"}}}
        entity._is_supported_by_program = MagicMock(return_value=False)
        # targetTemperatureC is now always available regardless of program support
        assert entity.available

    def test_available_property_food_probe_temperature_supported_by_program(self, mock_coordinator):
        """Test that food probe temperature is available when supported by program."""
        capability = {"access": "readwrite", "type": "temperature"}
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Food Probe Temperature",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="food_probe_temperature",
            entity_attr="targetFoodProbeTemperatureC",
            entity_source=None,
            capability=capability,
            unit=UnitOfTemperature.CELSIUS,
            device_class="temperature",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:thermometer-probe",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        entity.appliance_status = {"properties": {"reported": {"remoteControl": "ENABLED"}}}
        entity._is_supported_by_program = MagicMock(return_value=True)
        assert entity.available

    def test_available_property_food_probe_temperature_not_supported_by_program(self, mock_coordinator):
        """Test that food probe temperature is always available (shows 0 when not supported by program)."""
        capability = {"access": "readwrite", "type": "temperature"}
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Food Probe Temperature",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="food_probe_temperature",
            entity_attr="targetFoodProbeTemperatureC",
            entity_source=None,
            capability=capability,
            unit=UnitOfTemperature.CELSIUS,
            device_class="temperature",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:thermometer-probe",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        entity.appliance_status = {"properties": {"reported": {"remoteControl": "ENABLED"}}}
        # targetFoodProbeTemperatureC is now always available regardless of program support
        assert entity.available


class TestGetCapabilityConstraint:
    """Tests for _get_capability_constraint helper function."""

    def _fn(self):
        from custom_components.electrolux_custom.number import _get_capability_constraint

        return _get_capability_constraint

    def test_standard_key_present(self):
        """Standard key (min/max/step) is returned directly."""
        fn = self._fn()
        assert fn({"min": 10, "max": 100, "step": 5}, "min") == 10.0
        assert fn({"max": 200}, "max") == 200.0

    def test_standard_key_missing_falls_through(self):
        """Missing standard key tries range/ranges formats."""
        fn = self._fn()
        # No key anywhere → returns None
        assert fn({}, "min") is None

    def test_invalid_key_returns_none(self):
        """Unknown key not in capability dict and not in min/max/step index → None."""
        fn = self._fn()
        # Key not in capability at all, and not a valid constraint key
        assert fn({}, "default") is None
        assert fn({}, "description") is None

    def test_dam_single_range_format_min(self):
        """DAM single-range: range: [min, max, step] → min."""
        fn = self._fn()
        cap = {"range": [10.0, 200.0, 5.0]}
        assert fn(cap, "min") == 10.0

    def test_dam_single_range_format_max(self):
        """DAM single-range: range: [min, max, step] → max."""
        fn = self._fn()
        cap = {"range": [10.0, 200.0, 5.0]}
        assert fn(cap, "max") == 200.0

    def test_dam_single_range_format_step(self):
        """DAM single-range: range: [min, max, step] → step."""
        fn = self._fn()
        cap = {"range": [10.0, 200.0, 5.0]}
        assert fn(cap, "step") == 5.0

    def test_dam_multi_range_format_min(self):
        """DAM multi-range: ranges → smallest min."""
        fn = self._fn()
        cap = {"ranges": [[10.0, 100.0, 5.0], [20.0, 200.0, 10.0]]}
        assert fn(cap, "min") == 10.0

    def test_dam_multi_range_format_max(self):
        """DAM multi-range: ranges → largest max."""
        fn = self._fn()
        cap = {"ranges": [[10.0, 100.0, 5.0], [20.0, 200.0, 10.0]]}
        assert fn(cap, "max") == 200.0

    def test_dam_multi_range_format_step(self):
        """DAM multi-range: ranges → smallest non-zero step."""
        fn = self._fn()
        cap = {"ranges": [[10.0, 100.0, 5.0], [20.0, 200.0, 10.0]]}
        assert fn(cap, "step") == 5.0

    def test_dam_multi_range_zero_step_skipped(self):
        """DAM multi-range: step=0 ranges are skipped."""
        fn = self._fn()
        cap = {"ranges": [[0.0, 60.0, 0.0], [60.0, 120.0, 5.0]]}
        assert fn(cap, "step") == 5.0

    def test_dam_multi_range_no_valid_step_returns_none(self):
        """DAM multi-range: all step=0 → returns None for step."""
        fn = self._fn()
        cap = {"ranges": [[0.0, 60.0, 0.0]]}
        assert fn(cap, "step") is None


class TestNumberAsyncSetNativeValueAdvanced:
    """Additional tests for async_set_native_value covering DAM and locked paths."""

    @pytest.fixture
    def mock_coordinator(self):
        """Create a mock coordinator."""
        coordinator = MagicMock()
        coordinator.hass = MagicMock()
        coordinator.hass.loop = MagicMock()
        coordinator.hass.loop.time.return_value = 1000000.0
        coordinator.config_entry = MagicMock()
        coordinator._last_update_times = {}
        return coordinator

    def _make_entity(
        self,
        coordinator,
        entity_attr="testAttr",
        entity_source=None,
        pnc_id="TEST_PNC",
        entity_category=None,
        capability=None,
    ):
        if capability is None:
            capability = {
                "access": "readwrite",
                "type": "number",
                "min": 0,
                "max": 100,
                "step": 1,
            }
        entity = ElectroluxNumber(
            coordinator=coordinator,
            name="Test Number",
            config_entry=coordinator.config_entry,
            pnc_id=pnc_id,
            entity_type=NUMBER,
            entity_name="test_number",
            entity_attr=entity_attr,
            entity_source=entity_source,
            capability=capability,
            unit=None,
            device_class=None,
            entity_category=entity_category,
            icon="mdi:test",
        )
        entity.hass = coordinator.hass
        entity.api = MagicMock()
        entity.api.execute_appliance_command = AsyncMock(return_value={"result": "ok"})
        entity._rate_limit_command = AsyncMock()
        entity.appliance_status = {"properties": {"reported": {"remoteControl": "ENABLED"}}}
        write_mock = MagicMock()
        object.__setattr__(entity, "async_write_ha_state", write_mock)
        return entity

    def _make_fuji_humidity_entity(
        self,
        coordinator,
        *,
        pnc="950011653",
        firmware="VM235_A_05.11.00_FUJI",
        capability=None,
    ):
        if capability is None:
            capability = {
                "access": "readwrite",
                "type": "Number",
                "min": 40,
                "max": 60,
                "step": 10,
            }
        entity = self._make_entity(
            coordinator,
            entity_attr="HumidityTarget",
            pnc_id=f"Fuji-{pnc}",
            capability=capability,
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.reported_state = {
            "HumidityTarget": 50,
            "Workmode": "Manual",
            "connectivityState": "connected",
            "remoteControl": "ENABLED",
            "applianceData": {"pnc": pnc},
            "VmNo_NIU": firmware,
        }
        appliance = MagicMock()
        appliance.appliance_type = "Fuji"
        appliance.model = f"Fuji-{pnc}"
        appliance.data.capabilities = {"HumidityTarget": capability}
        coordinator.data = {
            "appliances": MagicMock(get_appliance=MagicMock(return_value=appliance)),
        }
        return entity

    @pytest.mark.asyncio
    async def test_fuji_humidity_target_exact_signature_is_blocked_before_transport(self, mock_coordinator):
        """The verified Fuji API rejection becomes a local translated error."""
        entity = self._make_fuji_humidity_entity(mock_coordinator)

        assert entity.native_value == 50
        assert entity.available is True
        with pytest.raises(HomeAssistantError, match="Developer API rejected"):
            await entity.async_set_native_value(60.0)

        entity.api.execute_appliance_command.assert_not_awaited()  # type: ignore[union-attr]
        assert entity.native_value == 50

    @pytest.mark.asyncio
    async def test_fuji_humidity_auto_mode_keeps_mode_disabled_error(self, mock_coordinator):
        """Dynamic mode locking takes precedence over the exact model guard."""
        entity = self._make_fuji_humidity_entity(mock_coordinator)
        entity._is_disabled_by_trigger = MagicMock(return_value=True)

        with pytest.raises(HomeAssistantError, match="current mode"):
            await entity.async_set_native_value(60.0)

        entity.api.execute_appliance_command.assert_not_awaited()  # type: ignore[union-attr]

    @pytest.mark.parametrize(
        ("pnc", "firmware", "capability"),
        [
            ("950011654", "VM235_A_05.11.00_FUJI", None),
            ("950011653", "VM235_A_05.12.00_FUJI", None),
            ("950011653", None, None),
            (
                "950011653",
                "VM235_A_05.11.00_FUJI",
                {"access": "read", "type": "number", "min": 40, "max": 60, "step": 10},
            ),
            (
                "950011653",
                "VM235_A_05.11.00_FUJI",
                {"access": "readwrite", "type": "string", "min": 40, "max": 60, "step": 10},
            ),
            (
                "950011653",
                "VM235_A_05.11.00_FUJI",
                {"access": "readwrite", "type": "number", "min": 40, "max": 65, "step": 10},
            ),
        ],
    )
    def test_fuji_humidity_guard_remains_exact(
        self,
        mock_coordinator,
        pnc,
        firmware,
        capability,
    ):
        """Similar PNCs, firmware and capability shapes retain existing writes."""
        entity = self._make_fuji_humidity_entity(
            mock_coordinator,
            pnc=pnc,
            firmware=firmware,
            capability=capability,
        )

        assert entity._fuji_humidity_target_blocked_signature() is None

    @pytest.mark.asyncio
    async def test_fuji_newer_firmware_humidity_write_keeps_existing_path(self, mock_coordinator):
        """A newer Fuji firmware is not blocked without matching evidence."""
        entity = self._make_fuji_humidity_entity(
            mock_coordinator,
            firmware="VM235_A_05.12.00_FUJI",
        )

        await entity.async_set_native_value(60.0)

        entity.api.execute_appliance_command.assert_awaited_once_with(  # type: ignore[union-attr]
            "Fuji-950011653",
            {"HumidityTarget": 60},
        )

    @pytest.mark.asyncio
    async def test_set_native_value_non_dam_with_entity_source(self, mock_coordinator):
        """Non-DAM entity with entity_source wraps command under source key."""
        entity = self._make_entity(
            mock_coordinator,
            entity_source="oven",
            entity_attr="targetTemperatureC",
            capability={
                "access": "readwrite",
                "type": "number",
                "min": 0,
                "max": 300,
                "step": 1,
            },
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)

        with patch(
            "custom_components.electrolux_custom.number.format_command_for_appliance",
            return_value=180.0,
        ):
            await entity.async_set_native_value(180.0)

        call_args = entity.api.execute_appliance_command.call_args[0]  # type: ignore[union-attr]
        assert call_args[1] == {"oven": {"targetTemperatureC": 180.0}}

    @pytest.mark.asyncio
    async def test_set_native_value_logs_live_capability_and_trigger_context(self, mock_coordinator, caplog):
        """A rejected number write can be diagnosed from the live capability and mode."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="HumidityTarget",
            capability={"access": "readwrite", "type": "number", "min": 40, "max": 60, "step": 10},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.reported_state = {"Workmode": "Manual"}

        appliance = MagicMock()
        appliance.data.capabilities = {
            "HumidityTarget": {
                "access": "readwrite",
                "type": "number",
                "min": 40,
                "max": 60,
                "step": 10,
            },
            "Workmode": {
                "triggers": [
                    {
                        "condition": {"operand_1": "value", "operand_2": "AUTO", "operator": "eq"},
                        "action": {"HumidityTarget": {"disabled": True}},
                    }
                ]
            },
        }
        mock_coordinator.data = {
            "appliances": MagicMock(get_appliance=MagicMock(return_value=appliance)),
        }

        with (
            caplog.at_level("DEBUG", logger="custom_components.electrolux_custom"),
            patch(
                "custom_components.electrolux_custom.number.format_command_for_appliance",
                return_value=50,
            ),
        ):
            await entity.async_set_native_value(50.0)

        context = next(record.message for record in caplog.records if "number write context" in record.message)
        assert "reported_value': 'Manual'" in context
        assert "HumidityTarget" in context
        assert "'min': 40" in context
        assert "AUTO" in context
        assert "50" in context

    @pytest.mark.asyncio
    async def test_set_native_value_dam_target_duration(self, mock_coordinator):
        """DAM appliance with targetDuration nests the command under appliance type."""
        from unittest.mock import PropertyMock

        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetDuration",
            pnc_id="1:TEST_PNC",  # DAM appliance
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)

        mock_appliance = MagicMock()
        mock_appliance.appliance_type = "oven"

        with (
            patch.object(
                type(entity),
                "get_appliance",
                new_callable=PropertyMock,
                return_value=mock_appliance,
            ),
            patch(
                "custom_components.electrolux_custom.number.format_command_for_appliance",
                return_value=3600,
            ),
        ):
            await entity.async_set_native_value(60.0)  # 60 minutes

        call_args = entity.api.execute_appliance_command.call_args[0]  # type: ignore[union-attr]
        assert call_args[1] == {"oven": {"targetDuration": 3600}}

    @pytest.mark.asyncio
    async def test_set_native_value_dam_with_other_entity_source(self, mock_coordinator):
        """DAM appliance with non-standard entity_source builds nested command."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="cavityLight",
            entity_source="oven",
            pnc_id="1:TEST_PNC",  # DAM appliance
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)

        with patch(
            "custom_components.electrolux_custom.number.format_command_for_appliance",
            return_value=1,
        ):
            await entity.async_set_native_value(1.0)

        call_args = entity.api.execute_appliance_command.call_args[0]  # type: ignore[union-attr]
        assert call_args[1] == {"oven": {"cavityLight": 1}}

    @pytest.mark.asyncio
    async def test_set_native_value_dam_no_entity_source(self, mock_coordinator):
        """DAM appliance with no entity_source uses a flat inner command."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="testAttr",
            entity_source=None,
            pnc_id="1:TEST_PNC",  # DAM appliance
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)

        with patch(
            "custom_components.electrolux_custom.number.format_command_for_appliance",
            return_value=50,
        ):
            await entity.async_set_native_value(50.0)

        call_args = entity.api.execute_appliance_command.call_args[0]  # type: ignore[union-attr]
        assert call_args[1] == {"testAttr": 50}

    @pytest.mark.asyncio
    async def test_set_native_value_legacy_user_selections_missing_program_uid(self, mock_coordinator):
        """Legacy number writes keep the existing fail-closed programUID behavior."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="antiCreaseValue",
            entity_source="userSelections",
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.appliance_status = {
            "properties": {
                "reported": {
                    "remoteControl": "ENABLED",
                    "userSelections": {},
                }
            }
        }

        with (
            patch(
                "custom_components.electrolux_custom.number.format_command_for_appliance",
                return_value=30,
            ),
            pytest.raises(HomeAssistantError, match="state is incomplete"),
        ):
            await entity.async_set_native_value(30.0)

    @pytest.mark.asyncio
    async def test_set_native_value_dam_user_selections_missing_program_uid(self, mock_coordinator):
        """DAM appliance with userSelections source but no programUID raises error."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="antiCreaseValue",
            entity_source="userSelections",
            pnc_id="1:TEST_PNC",
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.appliance_status = {
            "properties": {
                "reported": {
                    "remoteControl": "ENABLED",
                    # userSelections has no programUID
                    "userSelections": {},
                }
            }
        }

        with (
            patch(
                "custom_components.electrolux_custom.number.format_command_for_appliance",
                return_value=30,
            ),
            pytest.raises(HomeAssistantError, match="state is incomplete"),
        ):
            await entity.async_set_native_value(30.0)

    @pytest.mark.asyncio
    async def test_set_native_value_food_probe_locked_by_program(self, mock_coordinator):
        """Food probe entity locked but INSERTED and supported → food_probe_locked error."""
        capability = {
            "access": "readwrite",
            "type": "temperature",
            "min": 40,
            "max": 40,
        }
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetFoodProbeTemperatureC",
            capability=capability,
        )
        entity.reported_state = {
            "foodProbeInsertionState": "INSERTED",
            "program": "BEEF",
        }
        entity._is_locked_by_program = MagicMock(return_value=True)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity._get_current_program_name = MagicMock(return_value="BEEF")
        entity._get_locked_value = MagicMock(return_value=40.0)

        with pytest.raises(HomeAssistantError, match="locked"):
            await entity.async_set_native_value(50.0)

    @pytest.mark.asyncio
    async def test_set_native_value_control_locked_by_program(self, mock_coordinator):
        """Non-food-probe entity locked + supported → control_locked error."""
        entity = self._make_entity(mock_coordinator, entity_attr="targetTemperatureC")
        entity.reported_state = {"program": "DEFROST"}
        entity._is_locked_by_program = MagicMock(return_value=True)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity._get_current_program_name = MagicMock(return_value="DEFROST")
        entity._get_locked_value = MagicMock(return_value=40.0)

        with pytest.raises(HomeAssistantError, match="locked"):
            await entity.async_set_native_value(100.0)

    @pytest.mark.asyncio
    async def test_set_native_value_authentication_error_handled(self, mock_coordinator):
        """AuthenticationError from API triggers coordinator.handle_authentication_error."""
        from custom_components.electrolux_custom.util import AuthenticationError

        entity = self._make_entity(mock_coordinator)
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)

        mock_coordinator.handle_authentication_error = AsyncMock()

        with (
            patch(
                "custom_components.electrolux_custom.number.execute_command_with_error_handling",
                side_effect=AuthenticationError("token expired"),
            ),
            patch(
                "custom_components.electrolux_custom.number.format_command_for_appliance",
                return_value=50,
            ),
            patch.object(entity, "coordinator", mock_coordinator),
        ):
            await entity.async_set_native_value(50.0)  # Should NOT raise

        mock_coordinator.handle_authentication_error.assert_called_once()

    @pytest.mark.asyncio
    async def test_set_native_value_generic_exception_re_raised(self, mock_coordinator):
        """Generic exception from API is re-raised."""
        entity = self._make_entity(mock_coordinator)
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)

        with (
            patch(
                "custom_components.electrolux_custom.number.execute_command_with_error_handling",
                side_effect=HomeAssistantError("command validation failed"),
            ),
            patch(
                "custom_components.electrolux_custom.number.format_command_for_appliance",
                return_value=50,
            ),
            pytest.raises(HomeAssistantError),
        ):
            await entity.async_set_native_value(50.0)


class TestNumberMissingCoverage:
    """Tests targeting the remaining missed lines in number.py."""

    @pytest.fixture
    def mock_coordinator(self):
        coordinator = MagicMock()
        coordinator.hass = MagicMock()
        coordinator.hass.loop = MagicMock()
        coordinator.hass.loop.time.return_value = 1000000.0
        coordinator.config_entry = MagicMock()
        coordinator._last_update_times = {}
        return coordinator

    def _make_entity(
        self,
        coordinator,
        entity_attr="testAttr",
        entity_source=None,
        pnc_id="TEST_PNC",
        entity_category=None,
        capability=None,
        unit=None,
    ):
        from custom_components.electrolux_custom.const import NUMBER
        from custom_components.electrolux_custom.number import ElectroluxNumber

        if capability is None:
            capability = {
                "access": "readwrite",
                "type": "number",
                "min": 0,
                "max": 100,
                "step": 1,
            }
        entity = ElectroluxNumber(
            coordinator=coordinator,
            name="Test Number",
            config_entry=coordinator.config_entry,
            pnc_id=pnc_id,
            entity_type=NUMBER,
            entity_name="test_number",
            entity_attr=entity_attr,
            entity_source=entity_source,
            capability=capability,
            unit=unit,
            device_class=None,
            entity_category=entity_category,
            icon="mdi:test",
        )
        entity.hass = coordinator.hass
        entity.api = MagicMock()
        entity.api.execute_appliance_command = AsyncMock(return_value={"result": "ok"})
        entity._rate_limit_command = AsyncMock()
        entity.appliance_status = {"properties": {"reported": {"remoteControl": "ENABLED"}}}
        write_mock = MagicMock()
        object.__setattr__(entity, "async_write_ha_state", write_mock)
        return entity

    # ------------------------------------------------------------------ #
    # Line 152: device_class — catalog entry with NumberDeviceClass instance
    # ------------------------------------------------------------------ #

    def test_device_class_catalog_entry_number_device_class(self, mock_coordinator):
        """When catalog_entry.device_class is a NumberDeviceClass instance, it's returned (line 152)."""
        from custom_components.electrolux_custom.number import (
            NumberDeviceClass,
        )

        entity = self._make_entity(mock_coordinator)
        mock_catalog = MagicMock()
        mock_catalog.device_class = NumberDeviceClass.TEMPERATURE
        entity._catalog_entry = mock_catalog
        assert entity.device_class == NumberDeviceClass.TEMPERATURE

    # ------------------------------------------------------------------ #
    # Lines 180-186: device_class — base _device_class is NumberDeviceClass / "temperature"
    # ------------------------------------------------------------------ #

    def test_device_class_base_device_class_is_number_device_class(self, mock_coordinator):
        """When _device_class is a NumberDeviceClass (no catalog), it's returned (lines 180-182)."""
        from homeassistant.components.number import NumberDeviceClass as NDC

        entity = self._make_entity(mock_coordinator)
        entity._catalog_entry = None
        entity._device_class = NDC.HUMIDITY  # a NumberDeviceClass instance
        assert entity.device_class == NDC.HUMIDITY

    def test_device_class_base_device_class_string_temperature(self, mock_coordinator):
        """When _device_class is the string 'temperature' (no catalog), returns TEMPERATURE (line 184)."""
        from homeassistant.components.number import NumberDeviceClass as NDC

        entity = self._make_entity(mock_coordinator)
        entity._catalog_entry = None
        entity._device_class = "temperature"
        assert entity.device_class == NDC.TEMPERATURE

    # ------------------------------------------------------------------ #
    # Line 192: device_class — capability type "temperature" (no catalog, no _device_class match)
    # ------------------------------------------------------------------ #

    def test_device_class_capability_type_temperature(self, mock_coordinator):
        """When capability.type == 'temperature' (fallback), returns TEMPERATURE (line 192)."""
        from homeassistant.components.number import NumberDeviceClass as NDC

        entity = self._make_entity(
            mock_coordinator,
            capability={"type": "temperature", "min": 0, "max": 300},
        )
        entity._catalog_entry = None
        entity._device_class = None  # won't match NDC or "temperature"
        assert entity.device_class == NDC.TEMPERATURE

    # ------------------------------------------------------------------ #
    # Line 195: device_class returns None when nothing matches
    # ------------------------------------------------------------------ #

    def test_device_class_returns_none_when_no_match(self, mock_coordinator):
        """When no conditions match, device_class returns None (line 195 — technically already covered by existing tests but for completeness)."""
        entity = self._make_entity(
            mock_coordinator,
            capability={"type": "boolean"},
        )
        entity._catalog_entry = None
        entity._device_class = None
        assert entity.device_class is None

    # ------------------------------------------------------------------ #
    # Lines 203, 210, 217: native_value — program default, then oven default, then targetFoodProbeTemperatureC
    # ------------------------------------------------------------------ #

    def test_native_value_uses_program_default_for_temp_control(self, mock_coordinator):
        """When value is None for targetTemperatureC, uses _get_program_constraint(default) (line 203/207)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetTemperatureC",
            capability={"type": "temperature", "min": 30, "max": 230},
        )
        entity._get_locked_value = MagicMock(return_value=0.0)
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._get_program_constraint = MagicMock(return_value=180.0)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.reported_state = {"connectivityState": "connected"}

        with patch.object(type(entity), "extract_value", return_value=None):
            result = entity.native_value

        assert result == 180.0

    def test_native_value_uses_capability_default_for_temp_when_no_program_default(self, mock_coordinator):
        """When targetTemperatureC has None program default, falls back to capability.get('default') (line 210)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetTemperatureC",
            capability={"type": "temperature", "min": 30, "max": 230, "default": 100.0},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._get_program_constraint = MagicMock(return_value=None)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.reported_state = {"connectivityState": "connected"}

        with patch.object(type(entity), "extract_value", return_value=None):
            result = entity.native_value

        assert result == 100.0

    def test_native_value_food_probe_temp_uses_program_default(self, mock_coordinator):
        """For targetFoodProbeTemperatureC, program default is used when value is None (line 217)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetFoodProbeTemperatureC",
            capability={"type": "temperature", "min": 40, "max": 99},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._get_program_constraint = MagicMock(return_value=60.0)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.reported_state = {"connectivityState": "connected"}

        with patch.object(type(entity), "extract_value", return_value=None):
            result = entity.native_value

        assert result == 60.0

    # ------------------------------------------------------------------ #
    # Lines 227-246: native_value — capability default, TIME_INVALID_OR_NOT_SET, targetDuration fallback
    # ------------------------------------------------------------------ #

    def test_native_value_uses_capability_default_when_value_is_none(self, mock_coordinator):
        """When value is None (non-temp control), falls back to capability.get('default') (lines 227-228)."""

        entity = self._make_entity(
            mock_coordinator,
            entity_attr="someAttr",
            capability={"type": "number", "min": 0, "max": 100, "default": 50},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.reported_state = {"connectivityState": "connected"}

        with patch.object(type(entity), "extract_value", return_value=None):
            result = entity.native_value

        assert result == 50

    def test_native_value_time_invalid_or_not_set_uses_min(self, mock_coordinator):
        """When capability default is TIME_INVALID_OR_NOT_SET, falls back to min (lines 229-230)."""
        from custom_components.electrolux_custom.const import TIME_INVALID_OR_NOT_SET

        entity = self._make_entity(
            mock_coordinator,
            entity_attr="someAttr",
            capability={
                "type": "number",
                "min": 10,
                "max": 100,
                "default": TIME_INVALID_OR_NOT_SET,
            },
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.reported_state = {"connectivityState": "connected"}

        with patch.object(type(entity), "extract_value", return_value=None):
            result = entity.native_value

        assert result == 10

    def test_native_value_target_duration_defaults_to_zero(self, mock_coordinator):
        """When targetDuration has no capability default, value falls back to 0 (lines 231-232)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetDuration",
            capability={"type": "number", "min": 0, "max": 86400},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.reported_state = {"connectivityState": "connected"}

        with patch.object(type(entity), "extract_value", return_value=None):
            result = entity.native_value

        assert result == 0

    def test_native_value_non_numeric_returns_none(self, mock_coordinator):
        """Non-numeric value triggers warning and returns None (lines 248-252)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="testAttr",
            capability={"type": "number", "min": 0, "max": 100},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.reported_state = {"connectivityState": "connected"}

        with patch.object(type(entity), "extract_value", return_value="bad_value"):
            result = entity.native_value

        assert result is None

    # ------------------------------------------------------------------ #
    # Lines 252-258: native_value — temperature unit rounds value
    # ------------------------------------------------------------------ #

    def test_native_value_temperature_unit_rounds_to_2_decimals(self, mock_coordinator):
        """When unit is a UnitOfTemperature, value is rounded to 2 places (line 258)."""
        from homeassistant.const import UnitOfTemperature

        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetTemperatureC",
            capability={"type": "temperature", "min": 30, "max": 230},
            unit=UnitOfTemperature.CELSIUS,
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.reported_state = {"connectivityState": "connected"}

        with patch.object(type(entity), "extract_value", return_value=180.123456):
            result = entity.native_value

        assert result == round(180.123456, 2)

    # ------------------------------------------------------------------ #
    # Line 278, 280: native_value — clamp to min/max
    # ------------------------------------------------------------------ #

    def test_native_value_clamped_to_min(self, mock_coordinator):
        """Value below min is clamped to min (line 278)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="testAttr",
            capability={"type": "number", "min": 10, "max": 100, "step": 1},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.reported_state = {"connectivityState": "connected"}

        with patch.object(type(entity), "extract_value", return_value=3):
            result = entity.native_value

        assert result == 10.0

    def test_native_value_clamped_to_max(self, mock_coordinator):
        """Value above max is clamped to max (line 280)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="testAttr",
            capability={"type": "number", "min": 10, "max": 100, "step": 1},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.reported_state = {"connectivityState": "connected"}

        with patch.object(type(entity), "extract_value", return_value=200):
            result = entity.native_value

        assert result == 100.0

    # ------------------------------------------------------------------ #
    # Line 321: _is_locked_by_program — food probe lock (line 321)
    # ------------------------------------------------------------------ #

    def test_is_locked_by_program_food_probe_not_inserted(self, mock_coordinator):
        """Food probe entity locked when not inserted (line 321)."""
        from custom_components.electrolux_custom.const import FOOD_PROBE_STATE_NOT_INSERTED

        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetFoodProbeTemperatureC",
            capability={"type": "temperature", "min": 40, "max": 99},
        )
        entity.reported_state = {"foodProbeInsertionState": FOOD_PROBE_STATE_NOT_INSERTED}
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity._get_program_constraint = MagicMock(return_value=None)
        assert entity._is_locked_by_program() is True

    # ------------------------------------------------------------------ #
    # Line 345: _is_locked_by_program — zero step
    # ------------------------------------------------------------------ #

    def test_is_locked_by_program_zero_step(self, mock_coordinator):
        """Entity locked when program step == 0 (line 345)."""
        entity = self._make_entity(mock_coordinator, entity_attr="targetTemperatureC")
        entity._get_program_constraint = MagicMock(side_effect=lambda k: {"min": 40.0, "max": 60.0, "step": 0.0}.get(k))
        entity._is_supported_by_program = MagicMock(return_value=True)
        assert entity._is_locked_by_program() is True

    # ------------------------------------------------------------------ #
    # Line 370: _get_locked_value — capability default fallback
    # ------------------------------------------------------------------ #

    def test_get_locked_value_uses_capability_default(self, mock_coordinator):
        """_get_locked_value uses capability.default when no program constraints (line 370)."""
        entity = self._make_entity(
            mock_coordinator,
            capability={"type": "number", "min": 5, "max": 100, "default": 42.0},
        )
        entity._get_program_constraint = MagicMock(return_value=None)
        assert entity._get_locked_value() == 42.0

    # ------------------------------------------------------------------ #
    # Lines 388-390: _get_locked_value — global capability min fallback
    # ------------------------------------------------------------------ #

    def test_get_locked_value_uses_capability_min(self, mock_coordinator):
        """_get_locked_value uses capability.min when no default or program constraint (lines 388-390)."""
        entity = self._make_entity(
            mock_coordinator,
            capability={"type": "number", "min": 20, "max": 100},
        )
        entity._get_program_constraint = MagicMock(return_value=None)
        assert entity._get_locked_value() == 20.0

    # ------------------------------------------------------------------ #
    # Line 419: _get_converted_constraint — catalog entry non-numeric warns + returns
    # ------------------------------------------------------------------ #

    def test_get_converted_constraint_catalog_non_numeric_warns_and_falls_through(self, mock_coordinator):
        """When catalog val is non-numeric, warns and falls through to capability (line 419)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="testAttr",
            capability={"type": "number", "max": 50},
        )
        mock_catalog = MagicMock()
        mock_catalog.capability_info = {"max": "not-a-number"}
        entity._catalog_entry = mock_catalog
        entity._is_locked_by_program = MagicMock(return_value=False)

        # Should fall through to capability max = 50
        result = entity._get_converted_constraint("max")
        assert result == 50.0

    # ------------------------------------------------------------------ #
    # Lines 429-444: _get_converted_constraint — catalog converts seconds to minutes for time entities
    # ------------------------------------------------------------------ #

    def test_get_converted_constraint_catalog_time_entity_converts_to_minutes(self, mock_coordinator):
        """Time entity: catalog value (seconds) is converted to minutes for UI (lines 429-444)."""
        from homeassistant.const import UnitOfTime

        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetDuration",
            unit=UnitOfTime.SECONDS,
        )
        mock_catalog = MagicMock()
        mock_catalog.capability_info = {"max": 3600}  # 3600 seconds = 60 minutes
        entity._catalog_entry = mock_catalog
        entity._is_locked_by_program = MagicMock(return_value=False)

        result = entity._get_converted_constraint("max")
        assert result == 60.0

    # ------------------------------------------------------------------ #
    # Lines 502, 504-506: _get_converted_constraint — targetTemperatureF, targetFoodProbeTemperatureF max fallbacks
    # ------------------------------------------------------------------ #

    def test_get_converted_constraint_target_temp_f_fallback(self, mock_coordinator):
        """targetTemperatureF falls back to TEMP_OVEN_MAX_F when no val (line 485)."""
        from custom_components.electrolux_custom.const import TEMP_OVEN_MAX_F

        # Capability has no max so _get_capability_constraint returns None → triggers fallback
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetTemperatureF",
            capability={"type": "temperature"},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._catalog_entry = None
        entity._get_program_constraint = MagicMock(return_value=None)

        result = entity._get_converted_constraint("max")
        assert result == float(TEMP_OVEN_MAX_F)

    def test_get_converted_constraint_food_probe_temp_c_fallback(self, mock_coordinator):
        """targetFoodProbeTemperatureC falls back to TEMP_PROBE_MAX_C (line 487)."""
        from custom_components.electrolux_custom.const import TEMP_PROBE_MAX_C

        # Capability has no max so _get_capability_constraint returns None → triggers fallback
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetFoodProbeTemperatureC",
            capability={"type": "temperature"},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._catalog_entry = None
        entity._get_program_constraint = MagicMock(return_value=None)

        result = entity._get_converted_constraint("max")
        assert result == float(TEMP_PROBE_MAX_C)

    def test_get_converted_constraint_food_probe_temp_f_fallback(self, mock_coordinator):
        """targetFoodProbeTemperatureF falls back to TEMP_PROBE_MAX_F (line 489)."""
        from custom_components.electrolux_custom.const import TEMP_PROBE_MAX_F

        # Capability has no max so _get_capability_constraint returns None → triggers fallback
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetFoodProbeTemperatureF",
            capability={"type": "temperature"},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._catalog_entry = None
        entity._get_program_constraint = MagicMock(return_value=None)

        result = entity._get_converted_constraint("max")
        assert result == float(TEMP_PROBE_MAX_F)

    # ------------------------------------------------------------------ #
    # Line 559: _get_converted_constraint step — temp control uses TEMP_OVEN_STEP
    # ------------------------------------------------------------------ #

    def test_get_converted_constraint_step_for_temp_control_uses_oven_step(self, mock_coordinator):
        """Step for targetTemperatureC/F uses TEMP_OVEN_STEP (line 559)."""
        from custom_components.electrolux_custom.const import TEMP_OVEN_STEP

        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetTemperatureC",
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._catalog_entry = None
        entity._get_program_constraint = MagicMock(return_value=0)  # step=0 triggers fallback

        result = entity._get_converted_constraint("step")
        assert result == TEMP_OVEN_STEP

    # ------------------------------------------------------------------ #
    # Line 566: _get_converted_constraint step — unknown attr returns DEFAULT_NUMBER_STEP
    # ------------------------------------------------------------------ #

    def test_get_converted_constraint_step_default_fallback(self, mock_coordinator):
        """Step for unknown attr with no val returns DEFAULT_NUMBER_STEP (line 566)."""
        from custom_components.electrolux_custom.const import DEFAULT_NUMBER_STEP

        entity = self._make_entity(
            mock_coordinator,
            entity_attr="unknownAttr",
            capability={"type": "number"},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._catalog_entry = None
        entity._get_program_constraint = MagicMock(return_value=0)  # step=0 triggers fallback

        result = entity._get_converted_constraint("step")
        assert result == DEFAULT_NUMBER_STEP

    # ------------------------------------------------------------------ #
    # Lines 593-600: async_set_native_value — value below min and above max errors
    # ------------------------------------------------------------------ #

    @pytest.mark.asyncio
    async def test_set_value_below_min_raises_error(self, mock_coordinator):
        """Setting value below native_min_value raises HomeAssistantError (lines 593-596)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetTemperatureC",
            capability={"type": "temperature", "min": 30, "max": 230, "step": 1},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.reported_state = {"connectivityState": "connected"}

        with pytest.raises(HomeAssistantError, match="below minimum"):
            await entity.async_set_native_value(10.0)  # below min=30

    @pytest.mark.asyncio
    async def test_set_value_above_max_raises_error(self, mock_coordinator):
        """Setting value above native_max_value raises HomeAssistantError (lines 597-600)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetTemperatureC",
            capability={"type": "temperature", "min": 30, "max": 230, "step": 1},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.reported_state = {"connectivityState": "connected"}

        with pytest.raises(HomeAssistantError, match="above maximum"):
            await entity.async_set_native_value(300.0)  # above max=230

    # ------------------------------------------------------------------ #
    # Lines 661-683: async_set_native_value — latamUserSelections path
    # ------------------------------------------------------------------ #

    @pytest.mark.asyncio
    async def test_set_value_latam_user_selections_path(self, mock_coordinator):
        """DAM entity with latamUserSelections entity_source sends full block (lines 661-683)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="spinSpeed",
            entity_source="latamUserSelections",
            pnc_id="1:TEST_PNC",
            capability={"type": "number", "min": 0, "max": 1600, "step": 200},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.reported_state = {"connectivityState": "connected"}
        entity.appliance_status = {
            "properties": {
                "reported": {
                    "remoteControl": "ENABLED",
                    "latamUserSelections": {"spinSpeed": 800, "programUID": "COTTON"},
                }
            }
        }

        with patch(
            "custom_components.electrolux_custom.number.format_command_for_appliance",
            return_value=1200,
        ):
            await entity.async_set_native_value(1200.0)

        call_args = entity.api.execute_appliance_command.call_args[0]  # type: ignore[union-attr]
        assert call_args[1] == {
            "latamUserSelections": {
                "spinSpeed": 1200,
                "programUID": "COTTON",
            }
        }

    @pytest.mark.asyncio
    async def test_set_value_latam_user_selections_empty_returns_early(self, mock_coordinator):
        """When latamUserSelections is empty, method returns without command (line 675)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="spinSpeed",
            entity_source="latamUserSelections",
            pnc_id="1:TEST_PNC",
            capability={"type": "number", "min": 0, "max": 1600, "step": 200},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.reported_state = {"connectivityState": "connected"}
        entity.appliance_status = {
            "properties": {
                "reported": {
                    "remoteControl": "ENABLED",
                    # No latamUserSelections key
                }
            }
        }

        with patch(
            "custom_components.electrolux_custom.number.format_command_for_appliance",
            return_value=1200,
        ):
            await entity.async_set_native_value(1200.0)

        # api.execute_appliance_command should NOT have been called
        entity.api.execute_appliance_command.assert_not_called()  # type: ignore[union-attr]

    # ------------------------------------------------------------------ #
    # Line 706: DAM entity userSelections with valid programUID
    # ------------------------------------------------------------------ #

    @pytest.mark.asyncio
    async def test_set_value_dam_user_selections_with_valid_program_uid(self, mock_coordinator):
        """DAM + userSelections with valid programUID sends full userSelections command (line 706)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="antiCreaseValue",
            entity_source="userSelections",
            pnc_id="1:TEST_PNC",
            capability={"type": "number", "min": 0, "max": 100, "step": 10},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.reported_state = {"connectivityState": "connected"}
        entity.appliance_status = {
            "properties": {
                "reported": {
                    "remoteControl": "ENABLED",
                    "userSelections": {"programUID": "COTTON", "antiCreaseValue": 30},
                }
            }
        }

        with patch(
            "custom_components.electrolux_custom.number.format_command_for_appliance",
            return_value=60,
        ):
            await entity.async_set_native_value(60.0)

        call_args = entity.api.execute_appliance_command.call_args[0]  # type: ignore[union-attr]
        assert call_args[1] == {
            "userSelections": {
                "programUID": "COTTON",
                "antiCreaseValue": 60,
            }
        }

    # ------------------------------------------------------------------ #
    # Line 780: available delegates to super
    # ------------------------------------------------------------------ #

    def test_available_delegates_to_super(self, mock_coordinator):
        """available property delegates to super().available (line 780)."""
        from unittest.mock import PropertyMock

        from custom_components.electrolux_custom.entity import ElectroluxEntity

        entity = self._make_entity(mock_coordinator)
        with patch.object(
            ElectroluxEntity,
            "available",
            new_callable=PropertyMock,
            return_value=True,
        ):
            assert entity.available is True

    # ------------------------------------------------------------------ #
    # Line 152: mode → SLIDER when native_min/max/step has None or step==0
    # ------------------------------------------------------------------ #

    def test_mode_slider_when_step_is_zero(self, mock_coordinator):
        """When native_step returns 0, mode is SLIDER (line 152)."""
        from unittest.mock import PropertyMock

        from homeassistant.components.number import NumberMode

        entity = self._make_entity(mock_coordinator)
        with patch.object(type(entity), "native_step", new_callable=PropertyMock, return_value=0):
            assert entity.mode == NumberMode.SLIDER

    def test_mode_slider_when_max_is_none(self, mock_coordinator):
        """When native_max_value returns None, mode is SLIDER (line 152)."""
        from unittest.mock import PropertyMock

        from homeassistant.components.number import NumberMode

        entity = self._make_entity(mock_coordinator)
        with patch.object(
            type(entity),
            "native_max_value",
            new_callable=PropertyMock,
            return_value=None,
        ):
            assert entity.mode == NumberMode.SLIDER

    # ------------------------------------------------------------------ #
    # Lines 185-186: mode → BOX when num_steps > NUMBER_MODE_SLIDER_MAX_STEPS
    # ------------------------------------------------------------------ #

    def test_mode_box_when_many_steps(self, mock_coordinator):
        """When num_steps > slider max, mode is BOX (lines 185-186)."""
        from unittest.mock import PropertyMock

        from homeassistant.components.number import NumberMode

        entity = self._make_entity(mock_coordinator)
        # 0-1439 min with step 1 = 1440 steps → BOX
        with (
            patch.object(
                type(entity),
                "native_min_value",
                new_callable=PropertyMock,
                return_value=0,
            ),
            patch.object(
                type(entity),
                "native_max_value",
                new_callable=PropertyMock,
                return_value=1439,
            ),
            patch.object(type(entity), "native_step", new_callable=PropertyMock, return_value=1),
        ):
            assert entity.mode == NumberMode.BOX

    # ------------------------------------------------------------------ #
    # Line 210: device_class — capability_type "temperature" with _device_class=None string
    # ------------------------------------------------------------------ #

    def test_device_class_returns_none_when_no_catalog_no_device_class_no_temp(self, mock_coordinator):
        """Device class is None when capability type isn't temperature (line 202+217)."""

        entity = self._make_entity(
            mock_coordinator,
            capability={"type": "number", "min": 0, "max": 100, "step": 1},
        )
        entity._catalog_entry = None
        entity._device_class = None
        # capability type is "number" not "temperature", so returns None (line 217)
        assert entity.device_class is None

    # ------------------------------------------------------------------ #
    # Line 248: native_value → None when value stays None (no defaults)
    # ------------------------------------------------------------------ #

    def test_native_value_returns_none_when_no_defaults(self, mock_coordinator):
        """native_value returns None for non-temp, non-duration entity with no defaults (line 248)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="someOtherAttr",
            capability={"type": "number"},  # no min/max/default
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.reported_state = {"connectivityState": "connected"}

        with patch.object(type(entity), "extract_value", return_value=None):
            result = entity.native_value

        assert result is None

    # ------------------------------------------------------------------ #
    # Line 321: food probe NOT_INSERTED (with is_connected=True)
    # ------------------------------------------------------------------ #

    def test_is_locked_food_probe_not_inserted_connected(self, mock_coordinator):
        """food probe locked when NOT_INSERTED and connected (line 321)."""
        from custom_components.electrolux_custom.const import FOOD_PROBE_STATE_NOT_INSERTED

        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetFoodProbeTemperatureC",
        )
        # Use the setter which updates both appliance_status and _reported_state_cache
        entity.reported_state = {
            "connectivityState": "connected",
            "foodProbeInsertionState": FOOD_PROBE_STATE_NOT_INSERTED,
        }
        entity._get_program_constraint = MagicMock(return_value=None)
        entity._is_supported_by_program = MagicMock(return_value=True)
        assert entity._is_locked_by_program() is True

    # ------------------------------------------------------------------ #
    # Line 370: _get_locked_value — global capability default (numeric)
    # ------------------------------------------------------------------ #

    def test_get_locked_value_global_capability_default_numeric(self, mock_coordinator):
        """_get_locked_value returns capability default when no program values (line 370)."""
        entity = self._make_entity(
            mock_coordinator,
            capability={"type": "number", "min": 0, "max": 100, "default": 42.0},
        )
        # program constraint returns None for all keys
        entity._get_program_constraint = MagicMock(return_value=None)
        result = entity._get_locked_value()
        assert result == 42.0

    # ------------------------------------------------------------------ #
    # Lines 388-390: native_unit_of_measurement SECONDS → MINUTES
    # ------------------------------------------------------------------ #

    def test_native_unit_of_measurement_seconds_to_minutes_conversion(self, mock_coordinator):
        """SECONDS unit is converted to MINUTES for UI display (lines 388-390)."""
        entity = self._make_entity(
            mock_coordinator,
            unit=UnitOfTime.SECONDS,
        )
        assert entity.native_unit_of_measurement == UnitOfTime.MINUTES

    # ------------------------------------------------------------------ #
    # Line 419: _get_converted_constraint — locked + SECONDS path
    # ------------------------------------------------------------------ #

    def test_get_converted_constraint_locked_time_entity_converts_to_minutes(self, mock_coordinator):
        """Locked time entity converts locked_value from seconds to minutes (line 419)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetDuration",
            unit=UnitOfTime.SECONDS,
        )
        entity._is_locked_by_program = MagicMock(return_value=True)
        entity._get_locked_value = MagicMock(return_value=60.0)  # 60 seconds

        result = entity._get_converted_constraint("max")
        assert result == 1.0  # 60 seconds → 1 minute

    # ------------------------------------------------------------------ #
    # Line 444: catalog non-numeric falls through, catalog time entity seconds→minutes
    # ------------------------------------------------------------------ #

    def test_get_converted_constraint_catalog_numeric_seconds_to_minutes(self, mock_coordinator):
        """Catalog numeric value for time entity is converted from seconds to minutes (line 444)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetDuration",
            unit=UnitOfTime.SECONDS,
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        mock_catalog = MagicMock()
        mock_catalog.capability_info = {"max": 3600}  # 3600 seconds = 60 minutes
        entity._catalog_entry = mock_catalog

        result = entity._get_converted_constraint("max")
        assert result == 60.0

    # ------------------------------------------------------------------ #
    # Lines 504-506: _get_converted_constraint step with val from time conversion
    # ------------------------------------------------------------------ #

    def test_get_converted_constraint_step_time_entity_converts_to_minutes(self, mock_coordinator):
        """Step for time entity with val is converted from seconds to minutes (lines 504-506)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetDuration",
            unit=UnitOfTime.SECONDS,
            capability={"type": "number", "step": 60},  # 60 seconds step = 1 minute
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._catalog_entry = None
        entity._get_program_constraint = MagicMock(return_value=60)  # 60s step

        result = entity._get_converted_constraint("step")
        assert result == 1.0  # 60 seconds → 1 minute

    # ------------------------------------------------------------------ #
    # Lines 611-618: async_set_native_value range errors
    # ------------------------------------------------------------------ #

    @pytest.mark.asyncio
    async def test_set_native_value_below_min_raises(self, mock_coordinator):
        """Value below min raises HomeAssistantError with 'below minimum' (lines 611-618)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetTemperatureC",
            capability={"type": "temperature", "min": 30, "max": 230, "step": 5},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.reported_state = {"connectivityState": "connected"}

        with pytest.raises(HomeAssistantError, match="below minimum"):
            await entity.async_set_native_value(5.0)

    @pytest.mark.asyncio
    async def test_set_native_value_above_max_raises(self, mock_coordinator):
        """Value above max raises HomeAssistantError with 'above maximum' (lines 611-618)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetTemperatureC",
            capability={"type": "temperature", "min": 30, "max": 230, "step": 5},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity.reported_state = {"connectivityState": "connected"}

        with pytest.raises(HomeAssistantError, match="above maximum"):
            await entity.async_set_native_value(999.0)

    # ------------------------------------------------------------------ #
    # Line 798: available delegates to ElectroluxEntity.available
    # ------------------------------------------------------------------ #

    def test_available_property_returns_super_result_false(self, mock_coordinator):
        """available delegates to super and can return False too (line 798)."""
        from unittest.mock import PropertyMock

        from custom_components.electrolux_custom.entity import ElectroluxEntity

        entity = self._make_entity(mock_coordinator)
        with patch.object(
            ElectroluxEntity,
            "available",
            new_callable=PropertyMock,
            return_value=False,
        ):
            assert entity.available is False

    # ------------------------------------------------------------------ #
    # TARGETED FIXES — for lines that appeared covered but weren't in
    # the full-suite coverage run
    # ------------------------------------------------------------------ #

    # Line 185-186: catalog device_class is NumberDeviceClass (not "temperature" string)
    def test_device_class_catalog_non_temperature_number_device_class(self, mock_coordinator):
        """Catalog device_class = HUMIDITY hits isinstance branch (lines 185-186)."""
        from homeassistant.components.number import NumberDeviceClass

        entity = self._make_entity(mock_coordinator)
        mock_catalog = MagicMock()
        mock_catalog.device_class = NumberDeviceClass.HUMIDITY  # NOT "temperature"
        entity._catalog_entry = mock_catalog
        assert entity.device_class == NumberDeviceClass.HUMIDITY

    # Line 210: native_value returns None when offline (entity_attr != "connectivityState")
    def test_native_value_returns_none_when_offline(self, mock_coordinator):
        """native_value returns None when offline and attr != connectivityState (line 210)."""
        entity = self._make_entity(mock_coordinator, entity_attr="targetTemperatureC")
        # Set disconnected state
        entity.reported_state = {"connectivityState": "disconnected"}
        result = entity.native_value
        assert result is None

    # Line 217: locked_value time conversion in native_value
    def test_native_value_locked_seconds_to_minutes(self, mock_coordinator):
        """Locked time entity: locked_value converted seconds->minutes in native_value (line 217)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetDuration",
            unit=UnitOfTime.SECONDS,
            capability={"type": "number", "min": 0, "max": 86400, "default": 3600},
        )
        entity.reported_state = {"connectivityState": "connected"}
        # Make entity locked (min=max = step=0)
        entity._get_program_constraint = MagicMock(side_effect=lambda k: {"min": 60.0, "max": 60.0, "step": 1.0}.get(k))
        entity._is_supported_by_program = MagicMock(return_value=True)
        # 60 seconds locked value → 1 minute displayed
        result = entity.native_value
        assert result == 1.0

    # Line 321: _is_locked_by_program return False for time entities
    def test_is_locked_returns_false_for_target_duration(self, mock_coordinator):
        """targetDuration is never locked by program (line 321 = return False for time entities)."""
        entity = self._make_entity(mock_coordinator, entity_attr="targetDuration")
        entity._get_program_constraint = MagicMock(return_value=None)
        entity._is_supported_by_program = MagicMock(return_value=False)  # even if unsupported
        assert entity._is_locked_by_program() is False

    def test_is_locked_returns_false_for_program(self, mock_coordinator):
        """program entity is never locked (line 321 = return False for program attr)."""
        entity = self._make_entity(mock_coordinator, entity_attr="program")
        entity._get_program_constraint = MagicMock(return_value=None)
        entity._is_supported_by_program = MagicMock(return_value=False)
        assert entity._is_locked_by_program() is False

    # Line 370: _get_locked_value uses program min fallback
    def test_get_locked_value_uses_program_min_when_no_default(self, mock_coordinator):
        """_get_locked_value returns program_min when program_default is None (line 370)."""
        entity = self._make_entity(mock_coordinator)
        entity._get_program_constraint = MagicMock(side_effect=lambda k: {"default": None, "min": 55.0}.get(k))
        # program_default = None, program_min = 55.0 → returns 55.0
        assert entity._get_locked_value() == 55.0

    # Line 390: native_unit_of_measurement returns MINUTES for SECONDS unit
    def test_native_unit_measurement_seconds_unit_returns_minutes(self, mock_coordinator):
        """SECONDS unit returns MINUTES from native_unit_of_measurement (line 390)."""
        entity = self._make_entity(mock_coordinator, unit=UnitOfTime.SECONDS)
        assert entity.native_unit_of_measurement == UnitOfTime.MINUTES

    # Line 444: catalog numeric val for NON-time entity returns float(cat_val)
    def test_get_converted_constraint_catalog_non_time_returns_float(self, mock_coordinator):
        """Catalog constraint for non-time entity returns float(cat_val) directly (line 444)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetTemperatureC",
            capability={"type": "temperature"},
            unit=UnitOfTemperature.CELSIUS,  # NOT SECONDS → hit line 444
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        mock_catalog = MagicMock()
        mock_catalog.capability_info = {"max": 230}
        entity._catalog_entry = mock_catalog

        result = entity._get_converted_constraint("max")
        assert result == 230.0

    # Lines 504-506: step where val=None from program+capability fallback
    def test_get_converted_constraint_step_no_program_no_capability(self, mock_coordinator):
        """Step with no catalog, no program, no capability constraint uses DEFAULT_NUMBER_STEP (lines 504-506)."""
        from custom_components.electrolux_custom.const import DEFAULT_NUMBER_STEP

        entity = self._make_entity(
            mock_coordinator,
            entity_attr="someAttr",
            capability={"type": "number"},  # no step defined
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._catalog_entry = None
        entity._get_program_constraint = MagicMock(return_value=None)  # no program step

        result = entity._get_converted_constraint("step")
        # No val → hits lines 504-506: get from capability (None), returns float(None or DEFAULT_NUMBER_STEP)
        assert result == DEFAULT_NUMBER_STEP

    # Lines 611-618: appliance offline in async_set_native_value
    @pytest.mark.asyncio
    async def test_set_native_value_raises_when_appliance_offline(self, mock_coordinator):
        """Raises HomeAssistantError when appliance offline after range check (lines 611-618)."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetTemperatureC",
            capability={"type": "temperature", "min": 30, "max": 230, "step": 5},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        # NOT connected — offline
        entity.reported_state = {"connectivityState": "disconnected"}

        with pytest.raises(HomeAssistantError, match="offline"):
            await entity.async_set_native_value(100.0)

    # Issue #59: targetTemperatureF derives from targetTemperatureC when both
    # are catalogued (e.g. Bogong AC where the device populates only Celsius).
    def test_native_value_target_temp_f_derives_from_c(self, mock_coordinator):
        """``_f`` reads convert from the live ``_c`` value rather than the
        catalog default. Without this the slider was stuck at 16°F (#59).
        """
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetTemperatureF",
            capability={
                "type": "temperature",
                "min": 60,
                "max": 86,
                "step": 1,
                "default": 16,
            },
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_disabled_by_trigger = MagicMock(return_value=False)
        setattr(entity.get_appliance, "appliance_type", "AC")
        entity.reported_state = {
            "connectivityState": "Connected",
            "applianceState": "running",
            "targetTemperatureC": 22,
        }

        # 22 °C → 71.6 °F
        assert entity.native_value == 71.6

    def test_native_value_target_temp_f_no_c_falls_through(self, mock_coordinator):
        """When ``targetTemperatureC`` is absent from reported state (e.g.
        an oven that catalogs only F), ``_f`` reads its own field as
        before.
        """
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetTemperatureF",
            capability={
                "type": "temperature",
                "min": 60,
                "max": 86,
                "step": 1,
            },
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_disabled_by_trigger = MagicMock(return_value=False)
        entity.reported_state = {
            "connectivityState": "Connected",
            "applianceState": "running",
            "targetTemperatureF": 72,
        }

        assert entity.native_value == 72

    @pytest.mark.asyncio
    async def test_set_native_value_target_temp_f_redirects_to_c(self, mock_coordinator) -> None:
        """Writing ``_f`` redirects to ``_c`` (F→C conversion) when the
        device's reported state contains a live ``targetTemperatureC``.
        Mirrors the read-derive contract — the device only honours ``_c``.
        Optimistic update on ``targetTemperatureC`` keeps the slider stable
        until SSE confirms.
        """
        from custom_components.electrolux_custom import number as number_module

        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetTemperatureF",
            capability={
                "type": "temperature",
                "min": 60,
                "max": 86,
                "step": 1,
            },
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_disabled_by_trigger = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity._apply_optimistic_update = MagicMock()
        setattr(entity.get_appliance, "appliance_type", "AC")
        # Live C value in reported state is the production signal that
        # triggers the redirect (mirrors the read-derive guard).
        entity.reported_state = {
            "connectivityState": "Connected",
            "applianceState": "running",
            "targetTemperatureC": 22,
        }

        sent: list = []

        async def fake_execute(client, pnc_id, command, attr, logger, capability):
            sent.append((attr, command))

        with patch.object(
            number_module,
            "execute_command_with_error_handling",
            side_effect=fake_execute,
        ):
            await entity.async_set_native_value(75.0)

        assert len(sent) == 1
        attr, command = sent[0]
        assert attr == "targetTemperatureC"
        # 75 °F → 23.89 °C (rounded to 2 dp)
        assert command == {"targetTemperatureC": 23.89}
        # Optimistic update on the canonical field so the read-derive
        # picks up the new value before SSE confirms.
        entity._apply_optimistic_update.assert_called_once_with("targetTemperatureC", 23.89)

    @pytest.mark.asyncio
    async def test_set_native_value_target_temp_f_no_c_falls_through(self, mock_coordinator) -> None:
        """When ``targetTemperatureC`` is absent from reported state, the
        ``_f`` write does NOT redirect — the device populates F natively
        (e.g. F-locale oven) and should be written directly."""
        from custom_components.electrolux_custom import number as number_module

        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetTemperatureF",
            capability={
                "type": "temperature",
                "min": 60,
                "max": 86,
                "step": 1,
            },
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_disabled_by_trigger = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        setattr(entity.get_appliance, "appliance_type", "AC")
        # No targetTemperatureC in reported state → F entity is canonical.
        entity.reported_state = {
            "connectivityState": "Connected",
            "applianceState": "running",
            "targetTemperatureF": 70,
        }

        sent: list = []

        async def fake_execute(client, pnc_id, command, attr, logger, capability):
            sent.append((attr, command))

        with patch.object(
            number_module,
            "execute_command_with_error_handling",
            side_effect=fake_execute,
        ):
            await entity.async_set_native_value(75.0)

        # Non-redirect path: F write goes through unchanged.
        assert len(sent) == 1
        attr, _ = sent[0]
        assert attr == "targetTemperatureF"

    @pytest.mark.asyncio
    async def test_set_native_value_ca_mirrored_f_routes_to_c_only_capability(
        self,
        mock_coordinator,
    ) -> None:
        """Reported F mirrors do not make an unadvertised CA F capability writable."""
        from custom_components.electrolux_custom import number as number_module

        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetTemperatureF",
            capability={
                "access": "readwrite",
                "type": "temperature",
                "min": 60,
                "max": 86,
                "step": 1,
            },
        )
        setattr(entity.get_appliance, "appliance_type", "CA")
        entity.get_appliance.data.capabilities = {
            "targetTemperatureC": {
                "access": "readwrite",
                "type": "temperature",
                "min": 16,
                "max": 30,
                "step": 1,
            }
        }
        entity.get_appliance.data.get_capability.side_effect = entity.get_appliance.data.capabilities.get
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_disabled_by_trigger = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        entity._apply_optimistic_update = MagicMock()
        entity.reported_state = {
            "connectivityState": "connected",
            "applianceState": "running",
            "targetTemperatureC": 24,
            "targetTemperatureF": 75.2,
        }

        sent: list = []

        async def fake_execute(client, pnc_id, command, attr, logger, capability):
            sent.append((attr, command))

        with patch.object(
            number_module,
            "execute_command_with_error_handling",
            side_effect=fake_execute,
        ):
            await entity.async_set_native_value(77)

        assert sent == [("targetTemperatureC", {"targetTemperatureC": 25})]
        entity._apply_optimistic_update.assert_called_once_with("targetTemperatureC", 25.0)

    # Issue #72: number entity unavailable when current state disables it
    def test_available_false_when_disabled_by_trigger(self, mock_coordinator):
        """A trigger marking this attribute ``disabled: true`` means the API
        rejects writes (HTTP 406 ``Capability disabled``); the entity must
        be unavailable so HA UI greys out the control. Applies to every
        number entity, not just AC temperature.
        """
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetTemperatureC",
            capability={"type": "temperature", "min": 16, "max": 30, "step": 1},
        )
        entity._is_disabled_by_trigger = MagicMock(return_value=True)

        assert entity.available is False

    def test_available_true_when_not_disabled_by_trigger(self, mock_coordinator):
        """No trigger-based disabled flag → fall through to base availability."""
        from unittest.mock import PropertyMock

        from custom_components.electrolux_custom.entity import ElectroluxEntity

        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetTemperatureC",
            capability={"type": "temperature", "min": 16, "max": 30, "step": 1},
        )
        entity._is_disabled_by_trigger = MagicMock(return_value=False)

        with patch.object(ElectroluxEntity, "available", new_callable=PropertyMock, return_value=True):
            assert entity.available is True

    def test_available_false_for_any_attr_when_disabled_by_trigger(self, mock_coordinator):
        """The trigger-disabled rule applies uniformly: a non-temperature
        attribute (e.g. ``targetDuration``) marked ``disabled: true`` by a
        trigger must also become unavailable. The Electrolux API rejection
        contract does not depend on the attr name."""
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetDuration",
            capability={"type": "time", "min": 0, "max": 86400, "step": 60},
        )
        entity._is_disabled_by_trigger = MagicMock(return_value=True)

        assert entity.available is False

    # Bug 4 / PR #63: AC target temperature off-state guard
    @pytest.mark.parametrize("appliance_type", ["AC", "CA", "Azul", "Bogong", "Panther", "Telica"])
    @pytest.mark.asyncio
    async def test_set_native_value_target_temp_raises_when_appliance_off(
        self,
        mock_coordinator,
        appliance_type,
    ):
        """targetTemperatureC slider while applianceState=off must raise.

        Mirrors the climate-entity off-state guard. The Electrolux API returns
        HTTP 500 when a temperature command is sent to an off device; refuse
        before the API call so the cache stays clean and the user sees a
        coherent message.
        """
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetTemperatureC",
            capability={"type": "temperature", "min": 16, "max": 30, "step": 1},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        setattr(entity.get_appliance, "appliance_type", appliance_type)
        entity.reported_state = {
            "connectivityState": "Connected",
            "applianceState": "off",
        }

        with pytest.raises(HomeAssistantError, match="appliance is off"):
            await entity.async_set_native_value(24.0)

    @pytest.mark.parametrize("appliance_type", ["AC", "CA", "Azul", "Bogong", "Panther", "Telica"])
    @pytest.mark.asyncio
    async def test_set_native_value_target_temp_raises_when_mode_off_optimistic(
        self,
        mock_coordinator,
        appliance_type,
    ):
        """Off-state guard must trip on the optimistic ``mode=OFF`` write too.

        ``async_set_hvac_mode(HVACMode.OFF)`` writes ``mode=OFF`` to the local
        cache immediately, but the ``applianceState=Off`` SSE event arrives a
        few seconds later. During that window the guard must already refuse
        temperature commands; otherwise rapid UI gestures (off → drag temp)
        slip through and hit the API with HTTP 500.
        """
        entity = self._make_entity(
            mock_coordinator,
            entity_attr="targetTemperatureC",
            capability={"type": "temperature", "min": 16, "max": 30, "step": 1},
        )
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        setattr(entity.get_appliance, "appliance_type", appliance_type)
        entity.reported_state = {
            "connectivityState": "Connected",
            "applianceState": "running",  # SSE not yet arrived
            "mode": "OFF",  # but optimistic update already wrote mode
        }

        with pytest.raises(HomeAssistantError, match="appliance is off"):
            await entity.async_set_native_value(24.0)

    # Line 798: available delegates to ElectroluxEntity.available (True)
    def test_available_delegates_to_entity_super_true(self, mock_coordinator):
        """available delegates to super().available (line 798) — returns True case."""
        from unittest.mock import PropertyMock

        from custom_components.electrolux_custom.entity import ElectroluxEntity

        entity = self._make_entity(mock_coordinator)
        with patch.object(
            ElectroluxEntity,
            "available",
            new_callable=PropertyMock,
            return_value=True,
        ):
            assert entity.available is True

    # L217: native_value when locked AND unit=SECONDS → time conversion
    def test_native_value_locked_unit_seconds_converts_to_minutes(self, mock_coordinator):
        """L217: locked entity with UnitOfTime.SECONDS returns converted minutes."""
        from custom_components.electrolux_custom.number import ElectroluxNumber

        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Target Duration",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="targetDuration",
            entity_attr="targetDuration",
            entity_source=None,
            capability={"type": "number", "access": "readwrite", "min": 0, "max": 1800},
            unit=UnitOfTime.SECONDS,
            device_class=None,
            entity_category=None,
            icon="mdi:timer",
        )
        entity.hass = mock_coordinator.hass
        entity.reported_state = {
            "connectivityState": "connected",
            "targetDuration": 3600,
        }
        entity.appliance_status = {"properties": {"reported": entity.reported_state}}
        # Force lock by making _is_locked_by_program return True and _get_locked_value return 3600
        entity._is_locked_by_program = MagicMock(return_value=True)
        entity._get_locked_value = MagicMock(return_value=3600)

        result = entity.native_value
        # 3600 seconds → 60 minutes
        assert result == 60

    # L390: native_unit_of_measurement with non-SECONDS unit
    def test_native_unit_non_seconds_returns_unit_directly(self, mock_coordinator):
        """L390: when unit != SECONDS, returns self.unit directly."""
        from custom_components.electrolux_custom.number import ElectroluxNumber

        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Target Temp",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="targetTemp",
            entity_attr="targetTemperatureC",
            entity_source=None,
            capability={
                "type": "temperature",
                "access": "readwrite",
                "min": 30,
                "max": 230,
            },
            unit=UnitOfTemperature.CELSIUS,
            device_class=None,
            entity_category=None,
            icon="mdi:thermometer",
        )
        entity.hass = mock_coordinator.hass
        assert entity.native_unit_of_measurement == UnitOfTemperature.CELSIUS

    # L504-506: _get_converted_constraint("step") fallback to capability step
    def test_get_converted_constraint_step_from_capability(self, mock_coordinator):
        """L504-506: step with val=None falls back to _get_capability_constraint."""
        from custom_components.electrolux_custom.number import ElectroluxNumber

        cap_with_range = {
            "type": "number",
            "access": "readwrite",
            "range": [0.0, 100.0, 2.5],  # DAM multi-range format: step is 2.5
        }
        entity = ElectroluxNumber(
            coordinator=mock_coordinator,
            name="Test Step",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=NUMBER,
            entity_name="stepAttr",
            entity_attr="stepAttr",
            entity_source=None,
            capability=cap_with_range,
            unit=None,
            device_class=None,
            entity_category=None,
            icon="mdi:tune",
        )
        entity.hass = mock_coordinator.hass
        entity._is_locked_by_program = MagicMock(return_value=False)

        # Calling native_step exercises _get_converted_constraint("step")
        # With no catalog step override, val is None so capability fallback (L504-506) is hit
        step = entity.native_step
        assert step == 2.5

    # L807: entity_registry_enabled_default always returns True
    def test_entity_registry_enabled_default_is_true(self, mock_coordinator):
        """L807: entity_registry_enabled_default returns True."""
        entity = self._make_entity(mock_coordinator)
        assert entity.entity_registry_enabled_default is True


# ---------------------------------------------------------------------------
# #232 — programUID gating for userSelections writes
# ---------------------------------------------------------------------------


class TestUserSelectionsProgramUidGate:
    """Only program-scoped keys are bundled with programUID (#232).

    ``DW_CAPS`` is a verbatim excerpt of samples/DW-911473025_00.json where the
    program constraint dicts name their entries "userSelections/<option>" and
    autoDoorOpener is listed by no program.  See tests/test_program_level_key.py.
    """

    @staticmethod
    def _coordinator_with(caps):
        coordinator = MagicMock()
        coordinator.hass = MagicMock()
        coordinator.hass.loop = MagicMock()
        coordinator.hass.loop.time.return_value = 1_000_000.0
        coordinator.config_entry = MagicMock()
        coordinator._last_update_times = {}
        mock_appliance = MagicMock()
        mock_appliance.data = MagicMock()
        mock_appliance.data.capabilities = caps
        mock_appliances = MagicMock()
        mock_appliances.get_appliance.return_value = mock_appliance
        coordinator.data = {"appliances": mock_appliances}
        return coordinator

    @staticmethod
    def _entity(coordinator, entity_attr, pnc_id="TEST_PNC"):
        # The api double is kept in a local so the assertions below read
        # ``call_args`` off a real AsyncMock. Going through ``entity.api``
        # would resolve the declared ElectroluxApiClient type, where
        # execute_appliance_command is a method with no ``call_args``.
        api = MagicMock()
        api.execute_appliance_command = AsyncMock(return_value=True)
        entity = ElectroluxNumber(
            coordinator=coordinator,
            name="Test Number",
            config_entry=coordinator.config_entry,
            pnc_id=pnc_id,
            entity_type=NUMBER,
            entity_name="test_number",
            entity_attr=entity_attr,
            entity_source="userSelections",
            capability={"access": "readwrite", "type": "number", "min": 0, "max": 100, "step": 10},
            unit=None,
            device_class=None,
            entity_category=None,
            icon="mdi:test",
        )
        entity.api = api
        entity.is_remote_control_enabled = MagicMock(return_value=True)
        entity._is_locked_by_program = MagicMock(return_value=False)
        entity._is_supported_by_program = MagicMock(return_value=True)
        return entity, api

    @pytest.mark.asyncio
    async def test_appliance_level_key_omits_program_uid(self):
        """An appliance-level key is written without programUID (#232).

        Appliance-level keys are not listed by any program's constraint dict and
        are silently rejected by the cloud when bundled into a program-targeted
        payload. The legacy branch is held to the same rule as the DAM one:
        omit programUID for these keys.
        """
        coordinator = self._coordinator_with(DW_CAPS)
        entity, api = self._entity(coordinator, "autoDoorOpener")
        entity.reported_state = {"connectivityState": "connected"}
        entity.appliance_status = {"properties": {"reported": {"userSelections": {"programUID": "ECO"}}}}

        with patch(
            "custom_components.electrolux_custom.number.format_command_for_appliance",
            return_value=20,
        ):
            await entity.async_set_native_value(20.0)

        _, command = api.execute_appliance_command.call_args[0]
        assert command == {"userSelections": {"autoDoorOpener": 20}}


class TestTemperatureUnitRouting:
    """Capability-driven C/F temperature reads and writes."""

    @staticmethod
    def _capability_at(capabilities: dict, path: str) -> dict | None:
        if path in capabilities:
            direct_value = capabilities[path]
            return direct_value if isinstance(direct_value, dict) else None
        value: object = capabilities
        for part in path.split("/"):
            if not isinstance(value, dict):
                return None
            value = value.get(part)
        return value if isinstance(value, dict) else None

    @classmethod
    def _coordinator(
        cls,
        capabilities: dict,
        *,
        appliance_type: str = "OV",
        model: str = "TEST_MODEL",
    ):
        coordinator = MagicMock()
        coordinator.hass = MagicMock()
        coordinator.hass.loop = MagicMock()
        coordinator.hass.loop.time.return_value = 1_000_000.0
        coordinator.config_entry = MagicMock()
        coordinator._last_update_times = {}
        appliance = MagicMock()
        appliance.model = model
        appliance.appliance_type = appliance_type
        appliance.data.capabilities = capabilities
        appliance.data.get_capability.side_effect = lambda path: cls._capability_at(capabilities, path)
        appliances = MagicMock()
        appliances.get_appliance.return_value = appliance
        coordinator.data = {"appliances": appliances}
        return coordinator

    @staticmethod
    def _entity(
        coordinator,
        entity_attr: str,
        reported: dict,
        *,
        pnc_id: str = "TEST_PNC",
        entity_source: str | None = None,
        unit: UnitOfTemperature = UnitOfTemperature.CELSIUS,
    ) -> tuple[ElectroluxNumber, AsyncMock]:
        appliance = coordinator.data["appliances"].get_appliance("TEST_PNC")
        path = f"{entity_source}/{entity_attr}" if entity_source else entity_attr
        live_capability = appliance.data.get_capability(path)
        capability = (
            live_capability if isinstance(live_capability, dict) else {"access": "readwrite", "type": "temperature"}
        )
        entity = ElectroluxNumber(
            coordinator=coordinator,
            name="Temperature",
            config_entry=coordinator.config_entry,
            pnc_id=pnc_id,
            entity_type=NUMBER,
            entity_name="temperature",
            entity_attr=entity_attr,
            entity_source=entity_source,
            capability=capability,
            unit=unit,
            device_class=NumberDeviceClass.TEMPERATURE,
            entity_category=None,
            icon="mdi:thermometer",
        )
        entity.api = MagicMock()
        entity.api.execute_appliance_command = AsyncMock(return_value={"result": "ok"})
        entity._rate_limit_command = AsyncMock()
        entity._is_disabled_by_trigger = MagicMock(return_value=False)
        entity.appliance_status = {"properties": {"reported": reported}}
        entity.reported_state = reported
        return entity, entity.api.execute_appliance_command

    @pytest.mark.asyncio
    async def test_c_only_oven_mirrors_f_but_routes_f_commands_to_c(self):
        """A reported F mirror must not be treated as a writable capability."""
        capabilities = {
            "targetTemperatureC": {
                "access": "readwrite",
                "type": "temperature",
                "min": 30,
                "max": 230,
                "step": 5,
                "default": 150,
            },
            "targetFoodProbeTemperatureC": {
                "access": "readwrite",
                "type": "temperature",
                "min": 30,
                "max": 99,
                "step": 1,
                "default": 60,
            },
            "program": {
                "values": {
                    "TRUE_FAN": {
                        "targetTemperatureC": {
                            "access": "readwrite",
                            "min": 30,
                            "max": 230,
                            "step": 5,
                            "default": 150,
                        },
                        "targetFoodProbeTemperatureC": {
                            "access": "readwrite",
                            "min": 30,
                            "max": 99,
                            "step": 1,
                            "default": 60,
                        },
                    }
                }
            },
        }
        reported = {
            "connectivityState": "connected",
            "temperatureRepresentation": "CELSIUS",
            "program": "TRUE_FAN",
            "targetTemperatureC": 150,
            "targetTemperatureF": 302,
            "targetFoodProbeTemperatureC": 79,
            "targetFoodProbeTemperatureF": 174.2,
            "foodProbeInsertionState": "NOT_INSERTED",
        }
        coordinator = self._coordinator(capabilities, model="OV-944188772")
        entity, execute = self._entity(
            coordinator,
            "targetTemperatureF",
            reported,
            unit=UnitOfTemperature.FAHRENHEIT,
        )

        assert entity.native_value == 302.0
        assert entity.native_min_value == 86.0
        assert entity.native_max_value == 446.0
        assert entity.native_step == 9.0

        await entity.async_set_native_value(311)

        _, command = execute.call_args[0]
        assert command == {"targetTemperatureC": 155}
        assert entity.reported_state["targetTemperatureC"] == 155
        coordinator.async_set_updated_data.assert_called_once_with(coordinator.data)
        coordinator._schedule_state_refresh.assert_called_once_with("TEST_PNC")

        probe, _ = self._entity(
            coordinator,
            "targetFoodProbeTemperatureF",
            reported,
            unit=UnitOfTemperature.FAHRENHEIT,
        )
        assert probe.native_value == 140.0
        assert probe.native_min_value == 140.0
        assert probe.native_max_value == 140.0
        assert probe.native_step == 1.8

    def test_missing_reported_c_value_uses_converted_live_default(self):
        """A synthetic F control falls back to the canonical C capability default."""
        capabilities = {
            "targetTemperatureC": {
                "access": "readwrite",
                "type": "temperature",
                "default": 150,
                "min": 30,
                "max": 230,
                "step": 5,
            }
        }
        coordinator = self._coordinator(capabilities)
        entity, _ = self._entity(
            coordinator,
            "targetTemperatureF",
            {"connectivityState": "connected"},
            unit=UnitOfTemperature.FAHRENHEIT,
        )

        assert entity.native_value == 302.0

    @pytest.mark.asyncio
    async def test_f_only_oven_exposes_and_routes_c_companion(self):
        """The inverse route supports F-only appliance capabilities."""
        capabilities = {
            "targetTemperatureF": {
                "access": "readwrite",
                "type": "temperature",
                "min": 86,
                "max": 446,
                "step": 9,
                "default": 302,
            },
        }
        reported = {
            "connectivityState": "connected",
            "temperatureRepresentation": "FAHRENHEIT",
            "targetTemperatureC": 150,
            "targetTemperatureF": 302,
        }
        coordinator = self._coordinator(capabilities)
        entity, execute = self._entity(
            coordinator,
            "targetTemperatureC",
            reported,
        )

        assert entity.native_value == 150.0
        assert entity.native_min_value == 30.0
        assert entity.native_max_value == 230.0
        assert entity.native_step == 5.0

        await entity.async_set_native_value(155)

        _, command = execute.call_args[0]
        assert command == {"targetTemperatureF": 311}

    @pytest.mark.asyncio
    async def test_f_companion_keeps_misaligned_c_api_step_alignment(self):
        """C APIs with converted fractional minima retain whole-degree steps."""
        capabilities = {
            "targetTemperatureC": {
                "access": "readwrite",
                "type": "temperature",
                "min": 15.56,
                "max": 32.22,
                "step": 1,
            }
        }
        reported = {
            "connectivityState": "connected",
            "temperatureRepresentation": "CELSIUS",
            "targetTemperatureC": 24,
            "targetTemperatureF": 75.2,
        }
        coordinator = self._coordinator(capabilities, appliance_type="OV")
        entity, execute = self._entity(
            coordinator,
            "targetTemperatureF",
            reported,
            unit=UnitOfTemperature.FAHRENHEIT,
        )

        await entity.async_set_native_value(75)

        _, command = execute.call_args[0]
        assert command == {"targetTemperatureC": 24}

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("representation", "entity_attr", "value", "command"),
        [
            ("CELSIUS", "targetTemperatureF", 311, {"targetTemperatureC": 155}),
            ("FAHRENHEIT", "targetTemperatureC", 155, {"targetTemperatureF": 311}),
            ("FAHRENHEIT", "targetTemperatureF", 311, {"targetTemperatureF": 311}),
        ],
    )
    async def test_representation_selects_route_when_both_units_are_advertised(
        self,
        representation: str,
        entity_attr: str,
        value: int,
        command: dict,
    ):
        """temperatureRepresentation resolves otherwise ambiguous dual capabilities."""
        capabilities = {
            "targetTemperatureC": {
                "access": "readwrite",
                "type": "temperature",
                "min": 30,
                "max": 230,
                "step": 5,
            },
            "targetTemperatureF": {
                "access": "readwrite",
                "type": "temperature",
                "min": 86,
                "max": 446,
                "step": 9,
            },
        }
        reported = {
            "connectivityState": "connected",
            "temperatureRepresentation": representation,
            "targetTemperatureC": 150,
            "targetTemperatureF": 302,
        }
        coordinator = self._coordinator(capabilities)
        unit = UnitOfTemperature.FAHRENHEIT if entity_attr.endswith("F") else UnitOfTemperature.CELSIUS
        entity, execute = self._entity(
            coordinator,
            entity_attr,
            reported,
            unit=unit,
        )

        await entity.async_set_native_value(value)

        _, sent_command = execute.call_args[0]
        assert sent_command == command

    @pytest.mark.asyncio
    async def test_nested_oven_route_uses_compartment_scope_and_program_constraints(self):
        """Structured ovens keep the command nested under their compartment."""
        capabilities = {
            "upperOven": {
                "targetTemperatureC": {
                    "access": "readwrite",
                    "type": "temperature",
                    "min": 80,
                    "max": 230,
                    "step": 5,
                },
                "targetFoodProbeTemperatureC": {
                    "access": "readwrite",
                    "type": "temperature",
                    "min": 30,
                    "max": 99,
                    "step": 1,
                },
                "program": {
                    "access": "readwrite",
                    "type": "string",
                    "values": {
                        "STEAMIFY": {
                            "upperOven/targetTemperatureC": {
                                "access": "readwrite",
                                "min": 80,
                                "max": 230,
                                "step": 5,
                            },
                            "upperOven/targetFoodProbeTemperatureC": {
                                "access": "readwrite",
                                "default": 60,
                                "min": 30,
                                "max": 99,
                                "step": 1,
                            },
                        }
                    },
                },
            }
        }
        reported = {
            "connectivityState": "connected",
            "temperatureRepresentation": "CELSIUS",
            "applianceState": "OFF",
            "upperOven": {
                "program": "STEAMIFY",
                "targetTemperatureC": 180,
                "targetTemperatureF": 356,
                "targetFoodProbeTemperatureC": 60,
                "targetFoodProbeTemperatureF": 140,
                "foodProbeInsertionState": "NOT_INSERTED",
            },
        }
        coordinator = self._coordinator(capabilities, appliance_type="SO")
        entity, execute = self._entity(
            coordinator,
            "targetTemperatureF",
            reported,
            entity_source="upperOven",
            unit=UnitOfTemperature.FAHRENHEIT,
        )

        await entity.async_set_native_value(392)

        _, command = execute.call_args[0]
        assert command == {"upperOven": {"targetTemperatureC": 200}}
        assert entity.reported_state["upperOven"]["targetTemperatureC"] == 200

        probe, _ = self._entity(
            coordinator,
            "targetFoodProbeTemperatureF",
            reported,
            entity_source="upperOven",
            unit=UnitOfTemperature.FAHRENHEIT,
        )
        assert probe.native_value == 140.0
        assert probe.native_min_value == 140.0
        assert probe.native_max_value == 140.0

    @pytest.mark.asyncio
    async def test_air_conditioner_uses_original_number_command_path(self):
        """Air conditioners are outside cooking C/F companion routing."""
        capabilities = {
            "targetTemperatureC": {
                "access": "readwrite",
                "type": "temperature",
                "min": 16,
                "max": 30,
                "step": 1,
            }
        }
        reported = {
            "connectivityState": "connected",
            "temperatureRepresentation": "CELSIUS",
            "applianceState": "running",
            "targetTemperatureC": 23,
            "targetTemperatureF": 73.4,
        }
        coordinator = self._coordinator(capabilities, appliance_type="AC")
        entity, execute = self._entity(
            coordinator,
            "targetTemperatureC",
            reported,
        )

        assert entity._temperature_command_route() is None

        await entity.async_set_native_value(24)

        _, command = execute.call_args[0]
        assert command == {"targetTemperatureC": 24}
        coordinator.async_set_updated_data.assert_not_called()
        coordinator._schedule_state_refresh.assert_not_called()

    @pytest.mark.asyncio
    async def test_ac_f_control_stays_direct_when_f_capability_is_live(self):
        """A genuinely F-writable AC keeps its direct F number control."""
        capabilities = {
            "targetTemperatureC": {
                "access": "readwrite",
                "type": "temperature",
                "min": 16,
                "max": 30,
                "step": 1,
            },
            "targetTemperatureF": {
                "access": "readwrite",
                "type": "temperature",
                "min": 60,
                "max": 86,
                "step": 1,
            },
        }
        reported = {
            "connectivityState": "connected",
            "applianceState": "running",
            "targetTemperatureC": 23,
            "targetTemperatureF": 73.4,
        }
        coordinator = self._coordinator(capabilities, appliance_type="AC")
        entity, execute = self._entity(
            coordinator,
            "targetTemperatureF",
            reported,
            unit=UnitOfTemperature.FAHRENHEIT,
        )

        assert entity._temperature_command_route() is None
        assert entity._legacy_ac_celsius_command_capability() is None

        await entity.async_set_native_value(75)

        _, command = execute.call_args[0]
        assert command == {"targetTemperatureF": 75}

    def test_ac_f_control_unavailable_when_c_only_canonical_capability_disabled(self):
        """Issue #72 follows the C route when the F AC field is only a mirror."""
        capabilities = {
            "targetTemperatureC": {
                "access": "readwrite",
                "type": "temperature",
                "disabled": True,
                "min": 16,
                "max": 30,
                "step": 1,
            }
        }
        reported = {
            "connectivityState": "connected",
            "applianceState": "running",
            "targetTemperatureC": 24,
            "targetTemperatureF": 75.2,
        }
        coordinator = self._coordinator(capabilities, appliance_type="CA")
        entity, _ = self._entity(
            coordinator,
            "targetTemperatureF",
            reported,
            unit=UnitOfTemperature.FAHRENHEIT,
        )
        entity._is_disabled_by_trigger = MagicMock(return_value=False)

        assert entity.available is False

    @pytest.mark.asyncio
    async def test_refrigerator_temperature_uses_original_number_path(self):
        """Fridge compartment controls are outside C/F companion routing."""
        capabilities = {
            "freezer": {
                "targetTemperatureC": {
                    "access": "readwrite",
                    "type": "temperature",
                    "min": -23,
                    "max": -13,
                    "step": 1,
                }
            }
        }
        reported = {
            "connectivityState": "connected",
            "freezer": {
                "targetTemperatureC": -18,
            },
        }
        coordinator = self._coordinator(capabilities, appliance_type="CR")
        entity, execute = self._entity(
            coordinator,
            "targetTemperatureC",
            reported,
            entity_source="freezer",
        )

        assert entity._temperature_command_route() is None
        assert entity.native_value == -18.0
        assert entity.native_min_value == -23.0
        assert entity.native_max_value == -13.0

        await entity.async_set_native_value(-17)

        _, command = execute.call_args[0]
        assert command == {"freezer": {"targetTemperatureC": -17}}
        coordinator.async_set_updated_data.assert_not_called()
        coordinator._schedule_state_refresh.assert_not_called()

    @pytest.mark.asyncio
    async def test_reported_temperature_without_live_capability_is_not_writable(self):
        """Known capability inventories outrank reported mirror values."""
        reported = {
            "connectivityState": "connected",
            "targetTemperatureC": 150,
            "targetTemperatureF": 302,
        }
        coordinator = self._coordinator({})
        entity, execute = self._entity(
            coordinator,
            "targetTemperatureF",
            reported,
            unit=UnitOfTemperature.FAHRENHEIT,
        )

        with pytest.raises(HomeAssistantError, match="no advertised writable capability"):
            await entity.async_set_native_value(311)

        execute.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_temperature_authentication_error_requests_reauthentication(self):
        """Temperature routing preserves the generic command auth recovery."""
        from custom_components.electrolux_custom.util import AuthenticationError

        capabilities = {
            "targetTemperatureC": {
                "access": "readwrite",
                "type": "temperature",
                "min": 30,
                "max": 230,
                "step": 5,
            }
        }
        coordinator = self._coordinator(capabilities)
        coordinator.handle_authentication_error = AsyncMock()
        entity, execute = self._entity(
            coordinator,
            "targetTemperatureC",
            {
                "connectivityState": "connected",
                "targetTemperatureC": 150,
            },
        )
        execute.side_effect = AuthenticationError("expired")

        await entity.async_set_native_value(155)

        coordinator.handle_authentication_error.assert_awaited_once()
        assert entity.reported_state["targetTemperatureC"] == 150


class TestUserSelectionsProgramUidGateContinued:
    """Additional program-level userSelections write regressions."""

    _coordinator_with = staticmethod(TestUserSelectionsProgramUidGate._coordinator_with)
    _entity = staticmethod(TestUserSelectionsProgramUidGate._entity)

    @pytest.mark.asyncio
    async def test_appliance_level_key_warns_that_the_cloud_may_ignore_it(self, caplog):
        """The no-op is announced rather than silently swallowed."""
        coordinator = self._coordinator_with(DW_CAPS)
        entity, _api = self._entity(coordinator, "autoDoorOpener")
        entity.reported_state = {"connectivityState": "connected"}
        entity.appliance_status = {"properties": {"reported": {"userSelections": {"programUID": "ECO"}}}}

        with (
            caplog.at_level("WARNING"),
            patch(
                "custom_components.electrolux_custom.number.format_command_for_appliance",
                return_value=20,
            ),
        ):
            await entity.async_set_native_value(20.0)

        assert any("no program lists" in record.message for record in caplog.records)

    @pytest.mark.asyncio
    async def test_program_level_key_keeps_program_uid(self):
        """A real program option must keep programUID (#30 must not regress)."""
        coordinator = self._coordinator_with(DW_CAPS)
        entity, api = self._entity(coordinator, "xtraDryOption")
        entity.reported_state = {"connectivityState": "connected"}
        entity.appliance_status = {"properties": {"reported": {"userSelections": {"programUID": "ECO"}}}}

        with patch(
            "custom_components.electrolux_custom.number.format_command_for_appliance",
            return_value=20,
        ):
            await entity.async_set_native_value(20.0)

        _, command = api.execute_appliance_command.call_args[0]
        assert command == {"userSelections": {"programUID": "ECO", "xtraDryOption": 20}}

    @pytest.mark.asyncio
    async def test_dam_appliance_level_key_does_not_require_program_uid(self):
        """An appliance-level DAM write omits programUID (fixes #232).

        Appliance-level keys are not listed by any program's constraint dict and
        are silently rejected by the cloud when bundled into a program-targeted
        payload. The DAM branch is therefore held to the same rule as the
        legacy one: omit programUID for these keys.
        """
        coordinator = self._coordinator_with(DW_CAPS)
        entity, api = self._entity(coordinator, "autoDoorOpener", pnc_id="1:TEST_PNC")
        entity.reported_state = {"connectivityState": "connected"}
        entity.appliance_status = {"properties": {"reported": {"userSelections": {"programUID": "ECO"}}}}

        with patch(
            "custom_components.electrolux_custom.number.format_command_for_appliance",
            return_value=20,
        ):
            await entity.async_set_native_value(20.0)

        _, command = api.execute_appliance_command.call_args[0]
        assert command == {"userSelections": {"autoDoorOpener": 20}}

    @pytest.mark.asyncio
    async def test_dam_appliance_level_key_omits_program_uid_when_present(self):
        coordinator = self._coordinator_with(DW_CAPS)
        entity, api = self._entity(coordinator, "autoDoorOpener", pnc_id="1:TEST_PNC")
        entity.reported_state = {"connectivityState": "connected"}
        entity.appliance_status = {"properties": {"reported": {"userSelections": {"programUID": "ECO"}}}}

        with patch(
            "custom_components.electrolux_custom.number.format_command_for_appliance",
            return_value=20,
        ):
            await entity.async_set_native_value(20.0)

        _, command = api.execute_appliance_command.call_args[0]
        assert command == {"userSelections": {"autoDoorOpener": 20}}
