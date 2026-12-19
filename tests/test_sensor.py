"""Tests for the Electrolux sensor platform."""

import logging
from typing import Any, ClassVar
from unittest.mock import MagicMock, patch

import pytest
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import Platform, UnitOfTemperature, UnitOfTime, UnitOfVolume

from custom_components.electrolux_custom.const import SENSOR
from custom_components.electrolux_custom.sensor import ElectroluxSensor


@pytest.fixture
def mock_coordinator():
    """Create a mock coordinator."""
    coordinator = MagicMock()
    coordinator.data = {"appliances": MagicMock()}
    coordinator.hass = MagicMock()
    coordinator.config_entry = MagicMock()
    coordinator._consecutive_auth_failures = 0
    coordinator._auth_failure_threshold = 3
    coordinator._last_time_to_end = {}
    coordinator._last_time_to_end_seen = {}
    coordinator._deferred_tasks = set()
    coordinator._deferred_tasks_by_appliance = {}
    return coordinator


@pytest.fixture
def basic_sensor_entity(mock_coordinator) -> ElectroluxSensor:
    """Create a basic sensor entity for testing."""
    capability = {"access": "read", "type": "number"}
    entity = ElectroluxSensor(
        coordinator=mock_coordinator,
        name="Test Sensor",
        config_entry=mock_coordinator.config_entry,
        pnc_id="TEST_PNC",
        entity_type=Platform.SENSOR,
        entity_name="testAttribute",
        entity_attr="testAttribute",
        entity_source=None,
        capability=capability,
        unit=None,
        device_class=None,
        entity_category=None,
        icon="mdi:test",
    )
    entity.hass = mock_coordinator.hass
    entity.appliance_status = {
        "applianceId": "test_appliance",
        "properties": {
            "reported": {"testAttribute": 25.0},
            "desired": {},
            "metadata": {},
        },
    }
    entity.reported_state = {"testAttribute": 25.0}
    return entity


class TestElectroluxSensor:
    def test_entity_domain(self, basic_sensor_entity: ElectroluxSensor):
        """Test sensor entity domain."""
        assert basic_sensor_entity.entity_domain == SENSOR

    def test_name_with_friendly_name(self, basic_sensor_entity: ElectroluxSensor):
        """Test sensor name falls back to provided name without runtime localization."""
        basic_sensor_entity.entity_name = "connectivityState"
        assert basic_sensor_entity.name == "Test Sensor"

    def test_name_fallback_to_catalog(self, mock_coordinator):
        """Test sensor name no longer uses catalog friendly_name directly."""
        catalog = MagicMock()
        catalog.friendly_name = "Custom Sensor"
        capability = {"access": "read", "type": "number"}
        entity = ElectroluxSensor(
            coordinator=mock_coordinator,
            name="Test Sensor",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=Platform.SENSOR,
            entity_name="testAttribute",
            entity_attr="testAttribute",
            entity_source=None,
            capability=capability,
            unit=None,
            device_class=None,
            entity_category=None,
            icon="mdi:test",
            catalog_entry=catalog,
        )
        entity.hass = mock_coordinator.hass
        assert entity.name == "Test Sensor"

    def test_name_fallback_to_internal(self, basic_sensor_entity: ElectroluxSensor):
        """Test sensor name falls back to internal name."""
        basic_sensor_entity.entity_name = "unknownSensor"
        assert basic_sensor_entity.name == "Test Sensor"

    def test_native_value_basic(self, basic_sensor_entity: ElectroluxSensor):
        """Test basic native value extraction."""
        assert basic_sensor_entity.native_value == 25.0

    @pytest.mark.parametrize(("reported", "expected"), [(-1, None), (-5, None), (0, 0), (3600, 3600)])
    def test_start_time_hides_the_not_set_sentinel(self, basic_sensor_entity: ElectroluxSensor, reported, expected):
        """startTime -1 means no delayed start is set and must not be shown."""
        basic_sensor_entity.entity_attr = "startTime"
        basic_sensor_entity.reported_state = {"startTime": reported}
        assert basic_sensor_entity.native_value == expected

    def test_native_value_none_when_no_data(self, basic_sensor_entity: ElectroluxSensor):
        """Test native value returns None when no data available."""
        basic_sensor_entity.reported_state = {}
        assert basic_sensor_entity.native_value is None

    def test_native_value_with_default(self, basic_sensor_entity: ElectroluxSensor):
        """Test native value uses default when no data available."""
        basic_sensor_entity.reported_state = {}
        basic_sensor_entity.capability = {
            "access": "read",
            "type": "number",
            "default": 100.0,
        }
        assert basic_sensor_entity.native_value == 100.0

    def test_suggested_display_precision_temperature(self, basic_sensor_entity: ElectroluxSensor):
        """Test display precision for temperature sensors."""
        basic_sensor_entity.unit = UnitOfTemperature.CELSIUS
        assert basic_sensor_entity.suggested_display_precision == 2

    def test_suggested_display_precision_time(self, basic_sensor_entity: ElectroluxSensor):
        """Test display precision for time sensors."""
        basic_sensor_entity.unit = UnitOfTime.SECONDS
        assert basic_sensor_entity.suggested_display_precision == 0

    def test_suggested_display_precision_none(self, basic_sensor_entity: ElectroluxSensor):
        """Test display precision returns None for unknown units."""
        basic_sensor_entity.unit = "unknown"
        assert basic_sensor_entity.suggested_display_precision is None


class TestDishwasherScoreSensor:
    """Dishwasher scores remain numeric while displaying their documented scale."""

    @pytest.fixture
    def score_entity(self, mock_coordinator) -> ElectroluxSensor:
        """Create a score sensor using the dishwasher catalog metadata."""
        from custom_components.electrolux_custom.catalogs.catalog_dw import CATALOG_DW

        mock_coordinator.config_entry.data = {"api_key": "test-api-key"}
        catalog_entry = CATALOG_DW["userSelections/waterScore"]
        entity = ElectroluxSensor(
            coordinator=mock_coordinator,
            name="Water score",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=Platform.SENSOR,
            entity_name="userSelections/waterScore",
            entity_attr="waterScore",
            entity_source="userSelections",
            capability=catalog_entry.capability_info,
            unit=catalog_entry.unit,
            device_class=None,
            entity_category=None,
            icon="mdi:water-percent",
            catalog_entry=catalog_entry,
        )
        entity.hass = mock_coordinator.hass
        entity.appliance_status = {
            "applianceId": "test_appliance",
            "properties": {"reported": {"userSelections": {"waterScore": 2}}},
        }
        entity.reported_state = entity.appliance_status["properties"]["reported"]
        return entity

    @pytest.mark.parametrize("score", [0, 2, 7])
    def test_score_state_stays_numeric(self, score_entity, score):
        """The API score is not converted into a formatted string or enum."""
        score_entity.reported_state["userSelections"]["waterScore"] = score

        assert score_entity.native_value == score
        assert isinstance(score_entity.native_value, int)

    def test_score_exposes_scale_without_measurement_metadata(self, score_entity):
        """The frontend receives the scale, but no ENERGY/WATER/state class."""
        assert score_entity.native_unit_of_measurement == "/ 7"
        assert score_entity.suggested_unit_of_measurement == "/ 7"
        assert score_entity.device_class is None
        assert score_entity.state_class is None

    def test_score_unique_id_is_unchanged_shape(self, score_entity):
        """Presentation metadata does not alter the stable unique ID."""
        import hashlib

        expected_hash = hashlib.sha256(b"test-api-key").hexdigest()[:16]
        assert score_entity.unique_id == f"{expected_hash}-waterscore-userSelections-TEST_PNC"


class TestTimeToEndSensor:
    @pytest.fixture
    def time_to_end_entity(self, mock_coordinator) -> ElectroluxSensor:
        """Create a timeToEnd sensor entity."""
        capability = {"access": "read", "type": "number"}
        entity = ElectroluxSensor(
            coordinator=mock_coordinator,
            name="Time to End",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=Platform.SENSOR,
            entity_name="timeToEnd",
            entity_attr="timeToEnd",
            entity_source=None,
            capability=capability,
            unit=None,
            device_class=SensorDeviceClass.TIMESTAMP,
            entity_category=None,
            icon="mdi:timer",
        )
        entity.hass = mock_coordinator.hass
        entity.appliance_status = {
            "applianceId": "test_appliance",
            "properties": {
                "reported": {"timeToEnd": 3600, "applianceState": "RUNNING"},
                "desired": {},
                "metadata": {},
            },
        }
        entity.reported_state = {"timeToEnd": 3600, "applianceState": "RUNNING"}
        return entity

    def test_time_to_end_shows_countdown_when_running(self, time_to_end_entity: ElectroluxSensor):
        """Test timeToEnd returns seconds for countdown display when appliance is running."""
        result = time_to_end_entity.native_value
        assert isinstance(result, int)
        # Should return the raw seconds value for DURATION display
        assert result == 3600

    def test_time_to_end_shows_countdown_when_paused(self, time_to_end_entity: ElectroluxSensor):
        """Test timeToEnd returns seconds when appliance is paused."""
        time_to_end_entity.reported_state["applianceState"] = "PAUSED"
        result = time_to_end_entity.native_value
        assert isinstance(result, int)
        assert result == 3600

    def test_time_to_end_shows_countdown_when_delayed_start(self, time_to_end_entity: ElectroluxSensor):
        """Test timeToEnd returns seconds when appliance has delayed start."""
        time_to_end_entity.reported_state["applianceState"] = "DELAYED_START"
        result = time_to_end_entity.native_value
        assert isinstance(result, int)
        assert result == 3600

    def test_time_to_end_shows_countdown_when_ready_to_start(self, time_to_end_entity: ElectroluxSensor):
        """Test timeToEnd returns seconds when appliance is ready with delayed start."""
        time_to_end_entity.reported_state["applianceState"] = "READY_TO_START"
        result = time_to_end_entity.native_value
        assert isinstance(result, int)
        assert result == 3600

    def test_time_to_end_shows_countdown_during_end_of_cycle_anticrease(self, time_to_end_entity: ElectroluxSensor):
        """Test timeToEnd returns seconds during END_OF_CYCLE with active ANTICREASE phase."""
        time_to_end_entity.reported_state["applianceState"] = "END_OF_CYCLE"
        time_to_end_entity.reported_state["cyclePhase"] = "ANTICREASE"
        time_to_end_entity.reported_state["timeToEnd"] = 600  # 10 minutes of anti-crease
        result = time_to_end_entity.native_value
        assert isinstance(result, int)
        assert result == 600

    def test_time_to_end_shows_countdown_during_end_of_cycle_cool(self, time_to_end_entity: ElectroluxSensor):
        """Test timeToEnd returns seconds during END_OF_CYCLE with active COOL phase."""
        time_to_end_entity.reported_state["applianceState"] = "END_OF_CYCLE"
        time_to_end_entity.reported_state["cyclePhase"] = "COOL"
        time_to_end_entity.reported_state["timeToEnd"] = 300
        result = time_to_end_entity.native_value
        assert isinstance(result, int)
        assert result == 300

    def test_time_to_end_none_during_end_of_cycle_without_active_phase(self, time_to_end_entity: ElectroluxSensor):
        """Test timeToEnd returns None during END_OF_CYCLE when no active phase."""
        time_to_end_entity.reported_state["applianceState"] = "END_OF_CYCLE"
        time_to_end_entity.reported_state["cyclePhase"] = "UNAVAILABLE"
        assert time_to_end_entity.native_value is None

    def test_time_to_end_none_when_stopped(self, time_to_end_entity: ElectroluxSensor):
        """Test timeToEnd returns None when appliance is stopped."""
        time_to_end_entity.reported_state["applianceState"] = "STOPPED"
        assert time_to_end_entity.native_value is None

    def test_time_to_end_none_when_idle(self, time_to_end_entity: ElectroluxSensor):
        """Test timeToEnd returns None when appliance is idle."""
        time_to_end_entity.reported_state["applianceState"] = "IDLE"
        assert time_to_end_entity.native_value is None

    def test_time_to_end_none_when_off(self, time_to_end_entity: ElectroluxSensor):
        """Test timeToEnd returns None when appliance is off."""
        time_to_end_entity.reported_state["applianceState"] = "POWEROFF"
        assert time_to_end_entity.native_value is None

    def test_time_to_end_none_when_value_is_negative_one(self, time_to_end_entity: ElectroluxSensor):
        """Test timeToEnd returns None when value is -1 (not set)."""
        time_to_end_entity.reported_state["timeToEnd"] = -1
        assert time_to_end_entity.native_value is None

    def test_time_to_end_none_when_value_is_zero(self, time_to_end_entity: ElectroluxSensor):
        """Test timeToEnd returns None when value is 0."""
        time_to_end_entity.reported_state["timeToEnd"] = 0
        assert time_to_end_entity.native_value is None

    def test_time_to_end_none_when_value_is_none(self, time_to_end_entity: ElectroluxSensor):
        """Test timeToEnd returns None when value is None."""
        time_to_end_entity.reported_state["timeToEnd"] = None
        assert time_to_end_entity.native_value is None


class TestRunningTimeSensor:
    @pytest.fixture
    def running_time_entity(self, mock_coordinator) -> ElectroluxSensor:
        """Create a runningTime sensor entity."""
        capability = {"access": "read", "type": "number"}
        entity = ElectroluxSensor(
            coordinator=mock_coordinator,
            name="Running Time",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=Platform.SENSOR,
            entity_name="runningTime",
            entity_attr="runningTime",
            entity_source=None,
            capability=capability,
            unit=UnitOfTime.SECONDS,
            device_class=SensorDeviceClass.DURATION,
            entity_category=None,
            icon="mdi:timer",
        )
        entity.hass = mock_coordinator.hass
        entity.appliance_status = {
            "applianceId": "test_appliance",
            "properties": {
                "reported": {"runningTime": 1800, "applianceState": "RUNNING"},
                "desired": {},
                "metadata": {},
            },
        }
        entity.reported_state = {"runningTime": 1800, "applianceState": "RUNNING"}
        return entity

    def test_running_time_shows_elapsed_when_running(self, running_time_entity: ElectroluxSensor):
        """Test runningTime shows elapsed seconds when appliance is running."""
        result = running_time_entity.native_value
        assert result == 1800

    def test_running_time_shows_elapsed_when_paused(self, running_time_entity: ElectroluxSensor):
        """Test runningTime shows elapsed seconds when appliance is paused."""
        running_time_entity.reported_state["applianceState"] = "PAUSED"
        result = running_time_entity.native_value
        assert result == 1800

    def test_running_time_none_when_stopped(self, running_time_entity: ElectroluxSensor):
        """Test runningTime returns None when appliance is stopped."""
        running_time_entity.reported_state["applianceState"] = "STOPPED"
        assert running_time_entity.native_value is None

    def test_running_time_none_when_idle(self, running_time_entity: ElectroluxSensor):
        """Test runningTime returns None when appliance is idle."""
        running_time_entity.reported_state["applianceState"] = "IDLE"
        assert running_time_entity.native_value is None

    def test_running_time_none_when_off(self, running_time_entity: ElectroluxSensor):
        """Test runningTime returns None when appliance is off."""
        running_time_entity.reported_state["applianceState"] = "POWEROFF"
        assert running_time_entity.native_value is None

    def test_running_time_zero_when_just_started(self, running_time_entity: ElectroluxSensor):
        """Test runningTime shows 0 when appliance just started."""
        running_time_entity.reported_state["runningTime"] = 0
        # 0 is valid for just-started appliance
        assert running_time_entity.native_value == 0

    def test_running_time_none_when_value_is_negative_one(self, running_time_entity: ElectroluxSensor):
        """Test runningTime returns None when value is -1 (not set)."""
        running_time_entity.reported_state["runningTime"] = -1
        assert running_time_entity.native_value is None

    def test_running_time_none_when_value_is_none(self, running_time_entity: ElectroluxSensor):
        """Test runningTime returns None when value is None."""
        running_time_entity.reported_state["runningTime"] = None
        assert running_time_entity.native_value is None


class TestAlertsSensor:
    @pytest.fixture
    def alerts_entity(self, mock_coordinator) -> ElectroluxSensor:
        """Create an alerts sensor entity."""
        capability = {
            "access": "read",
            "type": "array",
            "values": {
                "ERROR_CODE_1": "Error code 1 description",
                "ERROR_CODE_2": "Error code 2 description",
                "WARNING_CODE_1": "Warning code 1 description",
            },
        }
        entity = ElectroluxSensor(
            coordinator=mock_coordinator,
            name="Alerts",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=Platform.SENSOR,
            entity_name="alerts",
            entity_attr="alerts",
            entity_source=None,
            capability=capability,
            unit=None,
            device_class=None,
            entity_category=None,
            icon="mdi:alert",
        )
        entity.hass = mock_coordinator.hass
        entity.config_entry = mock_coordinator.config_entry
        entity.appliance_status = {
            "applianceId": "test_appliance",
            "properties": {
                "reported": {"alerts": []},
                "desired": {},
                "metadata": {},
            },
        }
        entity.reported_state = {"alerts": []}
        return entity

    def test_alerts_returns_count_when_list(self, alerts_entity: ElectroluxSensor):
        """Test alerts sensor returns count of alerts."""
        alerts_entity.reported_state["alerts"] = [
            {
                "code": "ERROR_CODE_1",
                "severity": "ERROR",
                "acknowledgeStatus": "UNACKNOWLEDGED",
            },
            {
                "code": "WARNING_CODE_1",
                "severity": "WARNING",
                "acknowledgeStatus": "ACKNOWLEDGED",
            },
        ]
        assert alerts_entity.native_value == 2

    def test_alerts_returns_zero_when_empty_list(self, alerts_entity: ElectroluxSensor):
        """Test alerts sensor returns 0 when no alerts."""
        assert alerts_entity.native_value == 0

    def test_alerts_returns_zero_when_not_list(self, alerts_entity: ElectroluxSensor):
        """Test alerts sensor returns 0 when value is not a list."""
        alerts_entity.reported_state["alerts"] = "invalid"
        assert alerts_entity.native_value == 0

    def test_alerts_extra_state_attributes_empty(self, alerts_entity: ElectroluxSensor):
        """Test alerts extra attributes shows all OFF when no alerts."""
        attributes = alerts_entity.extra_state_attributes
        assert attributes == {
            "ERROR_CODE_1": "OFF",
            "ERROR_CODE_2": "OFF",
            "WARNING_CODE_1": "OFF",
            "active_alerts": [],
        }

    def test_alerts_extra_state_attributes_with_alerts(self, alerts_entity: ElectroluxSensor):
        """Test alerts extra attributes shows alert details."""
        alerts_entity.reported_state["alerts"] = [
            {
                "code": "ERROR_CODE_1",
                "severity": "CRITICAL",
                "acknowledgeStatus": "UNACKNOWLEDGED",
            },
        ]
        attributes = alerts_entity.extra_state_attributes
        assert attributes == {
            "ERROR_CODE_1": "CRITICAL-UNACKNOWLEDGED",
            "ERROR_CODE_2": "OFF",
            "WARNING_CODE_1": "OFF",
            "active_alerts": [
                {
                    "code": "ERROR_CODE_1",
                    "severity": "CRITICAL",
                    "acknowledge_status": "UNACKNOWLEDGED",
                    "appliance_code": None,
                }
            ],
        }

    def test_alerts_extra_state_attributes_multiple_alerts(self, alerts_entity: ElectroluxSensor):
        """Test alerts extra attributes with multiple active alerts."""
        alerts_entity.reported_state["alerts"] = [
            {
                "code": "ERROR_CODE_1",
                "severity": "ERROR",
                "acknowledgeStatus": "UNACKNOWLEDGED",
            },
            {
                "code": "WARNING_CODE_1",
                "severity": "WARNING",
                "acknowledgeStatus": "ACKNOWLEDGED",
            },
        ]
        attributes = alerts_entity.extra_state_attributes
        assert attributes == {
            "ERROR_CODE_1": "ERROR-UNACKNOWLEDGED",
            "ERROR_CODE_2": "OFF",
            "WARNING_CODE_1": "WARNING-ACKNOWLEDGED",
            "active_alerts": [
                {
                    "code": "ERROR_CODE_1",
                    "severity": "ERROR",
                    "acknowledge_status": "UNACKNOWLEDGED",
                    "appliance_code": None,
                },
                {
                    "code": "WARNING_CODE_1",
                    "severity": "WARNING",
                    "acknowledge_status": "ACKNOWLEDGED",
                    "appliance_code": None,
                },
            ],
        }


class TestValueMapping:
    @pytest.fixture
    def mapped_sensor_entity(self, mock_coordinator) -> ElectroluxSensor:
        """Create a sensor entity with value mapping."""
        catalog = MagicMock()
        catalog.friendly_name = "Appliance State"
        catalog.value_mapping = {
            1: "RUNNING",
            2: "PAUSED",
            3: "STOPPED",
        }
        capability = {"access": "read", "type": "number"}
        entity = ElectroluxSensor(
            coordinator=mock_coordinator,
            name="Mapped Sensor",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=Platform.SENSOR,
            entity_name="testAttribute",
            entity_attr="testAttribute",
            entity_source=None,
            capability=capability,
            unit=None,
            device_class=None,
            entity_category=None,
            icon="mdi:test",
            catalog_entry=catalog,
        )
        entity.hass = mock_coordinator.hass
        entity.appliance_status = {
            "applianceId": "test_appliance",
            "properties": {
                "reported": {"testAttribute": 1},
                "desired": {},
                "metadata": {},
            },
        }
        entity.reported_state = {"testAttribute": 1}
        return entity

    def test_value_mapping_converts_integer_to_string(self, mapped_sensor_entity: ElectroluxSensor):
        """Test value mapping converts integer to mapped string."""
        # String values are always title-cased in sensor
        assert mapped_sensor_entity.native_value == "Running"

    def test_value_mapping_returns_original_if_not_in_map(self, mapped_sensor_entity: ElectroluxSensor):
        """Test value mapping returns original value if not in mapping."""
        mapped_sensor_entity.reported_state["testAttribute"] = 99
        assert mapped_sensor_entity.native_value == 99

    def test_string_formatting_replaces_underscores(self, basic_sensor_entity: ElectroluxSensor):
        """Test string values have underscores replaced with spaces."""
        basic_sensor_entity.reported_state["testAttribute"] = "STEAM_TANK_FULL"
        assert basic_sensor_entity.native_value == "Steam Tank Full"

    def test_string_formatting_title_case(self, basic_sensor_entity: ElectroluxSensor):
        """Test string values are title-cased."""
        basic_sensor_entity.reported_state["testAttribute"] = "running"
        assert basic_sensor_entity.native_value == "Running"


class TestHobBoostLevel:
    """A hob zone reports Boost as the integer 253 (capability name POWER_LEVEL_P)."""

    @pytest.fixture
    def zone_sensor(self, mock_coordinator) -> ElectroluxSensor:
        from custom_components.electrolux_custom.catalogs.catalog_hb import CATALOG_HB

        entity = ElectroluxSensor(
            coordinator=mock_coordinator,
            name="Hob zone 2 heating qualitative level",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=Platform.SENSOR,
            entity_name="heatingQualitativeLevel",
            entity_attr="heatingQualitativeLevel",
            entity_source="hobZone2",
            capability={
                "access": "read",
                "type": "number",
                "min": 0,
                "max": 9,
                "step": 1,
                "values": {"POWER_LEVEL_P": {}},
            },
            unit=None,
            device_class=None,
            entity_category=None,
            icon=None,
            catalog_entry=CATALOG_HB["hobZone2/heatingQualitativeLevel"],
        )
        entity.hass = mock_coordinator.hass
        entity.reported_state = {"hobZone2": {"heatingQualitativeLevel": 253}}
        return entity

    def test_boost_is_shown_by_its_capability_name(self, zone_sensor: ElectroluxSensor):
        assert zone_sensor.native_value == "Power Level P"

    @pytest.mark.parametrize("level", [0, 1, 7, 9])
    def test_normal_levels_stay_numeric(self, zone_sensor: ElectroluxSensor, level: int):
        zone_sensor.reported_state["hobZone2"]["heatingQualitativeLevel"] = level
        assert zone_sensor.native_value == level


class TestTimeUnitConversion:
    @pytest.fixture
    def time_sensor_entity(self, mock_coordinator) -> ElectroluxSensor:
        """Create a time sensor entity."""
        capability = {"access": "read", "type": "number"}
        entity = ElectroluxSensor(
            coordinator=mock_coordinator,
            name="Time Sensor",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=Platform.SENSOR,
            entity_name="testAttribute",
            entity_attr="testAttribute",
            entity_source=None,
            capability=capability,
            unit=UnitOfTime.MINUTES,
            device_class=None,
            entity_category=None,
            icon="mdi:timer",
        )
        entity.hass = mock_coordinator.hass
        entity.appliance_status = {
            "applianceId": "test_appliance",
            "properties": {
                "reported": {"testAttribute": 180},  # 180 seconds = 3 minutes
                "desired": {},
                "metadata": {},
            },
        }
        entity.reported_state = {"testAttribute": 180}
        return entity

    def test_time_conversion_seconds_to_minutes(self, time_sensor_entity: ElectroluxSensor):
        """Test time values are converted from seconds to minutes."""
        assert time_sensor_entity.native_value == 3.0

    def test_time_conversion_returns_none_for_zero(self, time_sensor_entity: ElectroluxSensor):
        """Test time values return None when 0."""
        time_sensor_entity.reported_state["testAttribute"] = 0
        assert time_sensor_entity.native_value is None

    def test_time_conversion_returns_none_for_negative_one(self, time_sensor_entity: ElectroluxSensor):
        """Test time values return None when -1 (unset)."""
        time_sensor_entity.reported_state["testAttribute"] = -1
        assert time_sensor_entity.native_value is None

    def test_time_conversion_handles_float_values(self, time_sensor_entity: ElectroluxSensor):
        """Test time conversion handles float values."""
        time_sensor_entity.reported_state["testAttribute"] = 120.0  # 2.0 minutes exactly
        result = time_sensor_entity.native_value
        assert isinstance(result, float)
        assert result == 2.0


class TestConstantAccessSensors:
    def test_constant_access_uses_default_value(self, basic_sensor_entity: ElectroluxSensor):
        """Test sensors with constant access use default value."""
        basic_sensor_entity.capability = {
            "access": "constant",
            "type": "string",
            "default": "CONSTANT_VALUE",
        }
        basic_sensor_entity.reported_state = {}
        # String values are title-cased with underscores replaced
        assert basic_sensor_entity.native_value == "Constant Value"

    def test_constant_access_overridden_by_live_data_for_special_keys(self, basic_sensor_entity: ElectroluxSensor):
        """Test special sensors use live data even with constant access."""
        # Test the live waterTankEmpty sensor (not the fppn notification ID)
        basic_sensor_entity.entity_key = "watertankempty"
        basic_sensor_entity.entity_attr = "waterTankEmpty"
        basic_sensor_entity.reported_state = {"waterTankEmpty": "STEAM_TANK_EMPTY"}
        basic_sensor_entity.capability = {
            "access": "read",
            "type": "string",
            "values": {"STEAM_TANK_EMPTY": {}, "STEAM_TANK_FULL": {}},
        }
        # Value gets title-cased: "STEAM_TANK_EMPTY" -> "Steam Tank Empty"
        assert basic_sensor_entity.native_value == "Steam Tank Empty"


class TestSensorMissingCoverage:
    """Tests targeting the remaining missed lines in sensor.py."""

    # ── suggested_display_precision ──────────────────────────────────────────

    def test_precision_fahrenheit_returns_2(self, basic_sensor_entity):
        """Line 77 — Fahrenheit precision is 2."""
        basic_sensor_entity.unit = UnitOfTemperature.FAHRENHEIT
        assert basic_sensor_entity.suggested_display_precision == 2

    def test_precision_liters_returns_0(self, basic_sensor_entity):
        """Line 79 — Liters precision is 0."""
        basic_sensor_entity.unit = UnitOfVolume.LITERS
        assert basic_sensor_entity.suggested_display_precision == 0

    # ── native_value: offline path ────────────────────────────────────────────

    def test_native_value_none_when_offline_non_connectivity_sensor(self, basic_sensor_entity):
        """Line 89 — return None when disconnected for non-connectivityState entity."""
        with patch.object(basic_sensor_entity, "is_connected", return_value=False):
            assert basic_sensor_entity.native_value is None

    # ── fcOptisenseLoadWeight ─────────────────────────────────────────────────

    def test_load_weight_filters_error_code_in_range(self, basic_sensor_entity):
        """Lines 108-117 — numeric values 65408-65532 are filtered (return None)."""
        basic_sensor_entity.entity_attr = "fcOptisenseLoadWeight"
        basic_sensor_entity.reported_state = {"fcOptisenseLoadWeight": 65408}
        assert basic_sensor_entity.native_value is None

    def test_load_weight_filters_string_not_available(self, basic_sensor_entity):
        """Lines 119-123 — string error codes NOT_AVAILABLE and OVERLOAD return None."""
        basic_sensor_entity.entity_attr = "fcOptisenseLoadWeight"
        basic_sensor_entity.reported_state = {"fcOptisenseLoadWeight": "NOT_AVAILABLE"}
        assert basic_sensor_entity.native_value is None

    def test_load_weight_filters_string_overload(self, basic_sensor_entity):
        """Lines 119-123 — string OVERLOAD also filtered."""
        basic_sensor_entity.entity_attr = "fcOptisenseLoadWeight"
        basic_sensor_entity.reported_state = {"fcOptisenseLoadWeight": "OVERLOAD"}
        assert basic_sensor_entity.native_value is None

    def test_load_weight_filters_65535_sentinel(self, basic_sensor_entity):
        """65535 (0xFFFF) is 'not measured' sentinel — return None."""
        basic_sensor_entity.entity_attr = "fcOptisenseLoadWeight"
        basic_sensor_entity.reported_state = {"fcOptisenseLoadWeight": 65535}
        assert basic_sensor_entity.native_value is None

    def test_measured_load_weight_filters_65535_sentinel(self, basic_sensor_entity):
        """measuredLoadWeight 65535 = not measured — return None (issue #42)."""
        basic_sensor_entity.entity_attr = "measuredLoadWeight"
        basic_sensor_entity.reported_state = {"measuredLoadWeight": 65535}
        assert basic_sensor_entity.native_value is None

    def test_measured_load_weight_passes_valid_value(self, basic_sensor_entity):
        """measuredLoadWeight valid reading passes through."""
        basic_sensor_entity.entity_attr = "measuredLoadWeight"
        basic_sensor_entity.reported_state = {"measuredLoadWeight": 3200}
        assert basic_sensor_entity.native_value == 3200

    @pytest.mark.parametrize("attr", ["dryingNominalLoadWeight", "washingNominalLoadWeight"])
    def test_nominal_load_weight_filters_65535_sentinel(self, basic_sensor_entity, attr):
        """Nominal load weight 65535 = no program selected — return None."""
        basic_sensor_entity.entity_attr = attr
        basic_sensor_entity.reported_state = {attr: 65535}
        assert basic_sensor_entity.native_value is None

    @pytest.mark.parametrize("attr", ["dryingNominalLoadWeight", "washingNominalLoadWeight"])
    def test_nominal_load_weight_passes_valid_value(self, basic_sensor_entity, attr):
        """Nominal load weight valid reading passes through."""
        basic_sensor_entity.entity_attr = attr
        basic_sensor_entity.reported_state = {attr: 9000}
        assert basic_sensor_entity.native_value == 9000

    @pytest.mark.parametrize("attr", ["autoLocalTimeOffset", "networkInterface/autoLocalTimeOffset"])
    def test_auto_local_time_offset_filters_int32_min_sentinel(self, basic_sensor_entity, attr):
        """autoLocalTimeOffset -2**31 = no offset configured — return None."""
        basic_sensor_entity.entity_attr = attr
        basic_sensor_entity.reported_state = {attr: -2147483648}
        assert basic_sensor_entity.native_value is None

    def test_auto_local_time_offset_passes_valid_value(self, basic_sensor_entity):
        """A real offset (seconds) passes through."""
        basic_sensor_entity.entity_attr = "autoLocalTimeOffset"
        basic_sensor_entity.reported_state = {"autoLocalTimeOffset": 3600}
        assert basic_sensor_entity.native_value == 3600

    # ── applianceInfo identifiers ─────────────────────────────────────────────

    @pytest.mark.parametrize(
        ("attr", "value"),
        [("applianceType", "WM"), ("capabilityHash", "af065a28237cabc515a66f10bd3c66add69177b6")],
    )
    def test_appliance_info_identifiers_keep_their_case(self, basic_sensor_entity, attr, value):
        """applianceType and capabilityHash are shown as reported, not title-cased."""
        basic_sensor_entity.entity_attr = attr
        basic_sensor_entity.entity_source = "applianceInfo"
        basic_sensor_entity.reported_state = {"applianceInfo": {attr: value}}
        assert basic_sensor_entity.native_value == value

    # ── watertankempty boolean type ───────────────────────────────────────────

    def test_watertankempty_boolean_capability_type_not_full(self, basic_sensor_entity):
        """Line 186 — boolean capability converts live_value to bool (not STEAM_TANK_FULL → True)."""
        basic_sensor_entity.entity_key = "watertankempty"
        basic_sensor_entity.entity_attr = "waterTankEmpty"
        basic_sensor_entity.reported_state = {"waterTankEmpty": "STEAM_TANK_EMPTY"}
        basic_sensor_entity.capability = {"access": "read", "type": "boolean"}
        result = basic_sensor_entity.native_value
        assert result is True  # "STEAM_TANK_EMPTY" != "STEAM_TANK_FULL"

    def test_watertankempty_boolean_capability_type_when_full(self, basic_sensor_entity):
        """Line 186 — boolean capability: STEAM_TANK_FULL → False."""
        basic_sensor_entity.entity_key = "watertankempty"
        basic_sensor_entity.entity_attr = "waterTankEmpty"
        basic_sensor_entity.reported_state = {"waterTankEmpty": "STEAM_TANK_FULL"}
        basic_sensor_entity.capability = {"access": "read", "type": "boolean"}
        result = basic_sensor_entity.native_value
        assert result is False  # "STEAM_TANK_FULL" == "STEAM_TANK_FULL"

    def test_watertankempty_does_not_log_warning(self, basic_sensor_entity, caplog):
        """Reading the water tank sensor must not emit a WARNING on every update."""
        basic_sensor_entity.entity_key = "watertankempty"
        basic_sensor_entity.entity_attr = "waterTankEmpty"
        basic_sensor_entity.reported_state = {"waterTankEmpty": "STEAM_TANK_FULL"}
        basic_sensor_entity.capability = {"access": "read", "type": "boolean"}
        with caplog.at_level(logging.WARNING, logger="custom_components.electrolux_custom"):
            _ = basic_sensor_entity.native_value
        assert not [r for r in caplog.records if r.levelno >= logging.WARNING]

    # ── display_food_probe_temperature_c ──────────────────────────────────────

    def test_food_probe_temp_entity_uses_live_value(self, basic_sensor_entity):
        """Lines 190-194 — display_food_probe_temperature_c reads targetFoodProbeTemperatureC."""
        basic_sensor_entity.entity_key = "display_food_probe_temperature_c"
        basic_sensor_entity.entity_attr = "displayFoodProbeTempC"
        basic_sensor_entity.reported_state = {
            "displayFoodProbeTempC": None,
            "targetFoodProbeTemperatureC": 65.0,
        }
        basic_sensor_entity.capability = {"access": "read", "type": "number"}
        assert basic_sensor_entity.native_value == 65.0

    # ── UnitOfTime.MINUTES error paths ────────────────────────────────────────

    def test_minutes_unit_returns_none_when_converter_returns_none(self, mock_coordinator):
        """Lines 227-230 — when time_seconds_to_minutes returns None, error is logged and None returned."""
        entity = ElectroluxSensor(
            coordinator=mock_coordinator,
            name="Time Sensor",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=Platform.SENSOR,
            entity_name="testAttribute",
            entity_attr="testAttribute",
            entity_source=None,
            capability={"access": "read"},
            unit=UnitOfTime.MINUTES,
            device_class=None,
            entity_category=None,
            icon="mdi:timer",
        )
        entity.hass = mock_coordinator.hass
        entity.reported_state = {"testAttribute": 300}  # valid value (not 0 or sentinel)
        with patch(
            "custom_components.electrolux_custom.sensor.time_seconds_to_minutes",
            return_value=None,
        ):
            result = entity.native_value
        assert result is None

    def test_minutes_unit_logs_warning_for_non_numeric_value(self, mock_coordinator):
        """Line 233 — non-numeric value with MINUTES unit logs warning and falls through."""
        entity = ElectroluxSensor(
            coordinator=mock_coordinator,
            name="Time Sensor",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=Platform.SENSOR,
            entity_name="testAttribute",
            entity_attr="testAttribute",
            entity_source=None,
            capability={"access": "read"},
            unit=UnitOfTime.MINUTES,
            device_class=None,
            entity_category=None,
            icon="mdi:timer",
        )
        entity.hass = mock_coordinator.hass
        entity.reported_state = {"testAttribute": "not_a_number"}
        # Should not raise — logs a warning and returns title-cased string
        result = entity.native_value
        assert result == "Not A Number"

    # ── non-str/int/float type coercion ───────────────────────────────────────

    def test_non_primitive_value_converted_to_str(self, basic_sensor_entity):
        """Line 253 — value that is not str/int/float is coerced with str()."""
        # Put a list into reported state; no branch converts list to primitives
        basic_sensor_entity.reported_state = {"testAttribute": [10, 20, 30]}
        result = basic_sensor_entity.native_value
        assert isinstance(result, str)  # str([10, 20, 30]) = "[10, 20, 30]"

    # ── unit of measurement properties ───────────────────────────────────────

    def test_native_unit_of_measurement(self, basic_sensor_entity):
        """Line 260 — native_unit_of_measurement returns self.unit."""
        basic_sensor_entity.unit = UnitOfTemperature.CELSIUS
        assert basic_sensor_entity.native_unit_of_measurement == UnitOfTemperature.CELSIUS

    def test_suggested_unit_of_measurement(self, basic_sensor_entity):
        """Line 265 — suggested_unit_of_measurement returns self.unit."""
        basic_sensor_entity.unit = UnitOfTemperature.CELSIUS
        assert basic_sensor_entity.suggested_unit_of_measurement == UnitOfTemperature.CELSIUS

    # ── extra_state_attributes non-alerts ─────────────────────────────────────

    def test_extra_state_attributes_empty_for_non_alerts_sensor(self, basic_sensor_entity):
        """Line 291 — extra_state_attributes returns {} for non-alerts sensors."""
        assert basic_sensor_entity.extra_state_attributes == {}


class TestRvcMapZoneSensors:
    """Read-only Pure i9 map/zone sensors (#130)."""

    def _sensor(self, mock_coordinator, entity_attr, entity_source, reported):
        entity = ElectroluxSensor(
            coordinator=mock_coordinator,
            name="Test",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SENSOR,
            entity_name=entity_attr,
            entity_attr=entity_attr,
            entity_source=entity_source,
            capability={"access": "read", "type": "string"},
            unit=None,
            device_class=None,
            entity_category=None,
            icon="mdi:map",
        )
        entity.hass = mock_coordinator.hass
        entity.appliance_status = {
            "applianceId": "test_appliance",
            "properties": {"reported": reported, "desired": {}, "metadata": {}},
        }
        entity.reported_state = reported
        return entity

    def test_persistent_map_id_extracts_nested_scalar(self, mock_coordinator):
        entity = self._sensor(
            mock_coordinator,
            entity_attr="mapId",
            entity_source="persistentMapsCreated",
            reported={"persistentMapsCreated": {"mapId": "abc-123"}},
        )
        assert entity.native_value == "Abc-123"

    def test_zone_count_returns_list_length(self, mock_coordinator):
        entity = self._sensor(
            mock_coordinator,
            entity_attr="zones",
            entity_source="mapData/mapMatch",
            reported={"mapData": {"mapMatch": {"zones": [{}, {}, {}, {}, {}]}}},
        )
        assert entity.native_value == 5

    def test_zone_count_empty_list_is_none(self, mock_coordinator):
        entity = self._sensor(
            mock_coordinator,
            entity_attr="zones",
            entity_source="mapData/mapMatch",
            reported={"mapData": {"mapMatch": {"zones": []}}},
        )
        assert entity.native_value is None

    def test_zone_count_missing_is_none(self, mock_coordinator):
        entity = self._sensor(
            mock_coordinator,
            entity_attr="zones",
            entity_source="mapData/mapMatch",
            reported={"mapData": {"mapMatch": {}}},
        )
        assert entity.native_value is None

    ZONE_STATUS: ClassVar[list[dict[str, Any]]] = [
        {"id": "z1", "status": "finished", "powerMode": 1},
        {"id": "z2", "status": "finished", "powerMode": 1},
        {"id": "z3", "status": "terminated", "powerMode": 1},
    ]

    def test_zone_status_summary(self, mock_coordinator):
        entity = self._sensor(
            mock_coordinator,
            entity_attr="zoneStatus",
            entity_source="cleaningSession",
            reported={"cleaningSession": {"zoneStatus": self.ZONE_STATUS}},
        )
        assert entity.native_value == "2/3 finished"

    def test_zone_status_empty_is_none(self, mock_coordinator):
        entity = self._sensor(
            mock_coordinator,
            entity_attr="zoneStatus",
            entity_source="cleaningSession",
            reported={"cleaningSession": {"zoneStatus": []}},
        )
        assert entity.native_value is None

    def test_zone_status_extra_attributes(self, mock_coordinator):
        entity = self._sensor(
            mock_coordinator,
            entity_attr="zoneStatus",
            entity_source="cleaningSession",
            reported={"cleaningSession": {"zoneStatus": self.ZONE_STATUS}},
        )
        assert entity.extra_state_attributes == {
            "z1": "finished",
            "z2": "finished",
            "z3": "terminated",
        }


class TestWMApplianceStateSensor:
    """applianceState is a plain sensor on WM — raw state exposed, not on/off."""

    def _make_entity(self, mock_coordinator) -> ElectroluxSensor:
        capability = {"access": "read", "type": "string"}
        entity = ElectroluxSensor(
            coordinator=mock_coordinator,
            name="Test WM",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=Platform.SENSOR,
            entity_name="applianceState",
            entity_attr="applianceState",
            entity_source=None,
            capability=capability,
            unit=None,
            device_class=None,
            entity_category=None,
            icon="mdi:washing-machine",
        )
        entity.hass = mock_coordinator.hass
        entity.appliance_status = {
            "applianceId": "test_appliance",
            "properties": {
                "reported": {"applianceState": "RUNNING"},
                "desired": {},
                "metadata": {},
            },
        }
        return entity

    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("RUNNING", "Running"),
            ("OFF", "Off"),
            ("PAUSED", "Paused"),
            ("END_OF_CYCLE", "End Of Cycle"),
            ("ALARM", "Alarm"),
        ],
    )
    def test_native_value_formats_state(self, mock_coordinator, raw, expected):
        entity = self._make_entity(mock_coordinator)
        entity.reported_state = {"applianceState": raw}
        assert entity.native_value == expected

    def test_missing_state_returns_none(self, mock_coordinator):
        entity = self._make_entity(mock_coordinator)
        entity.reported_state = {}
        assert entity.native_value is None


class TestNulPaddingSanitization:
    """NUL-padded string values are cleaned before display (SO oTA3 fields)."""

    def _make_entity(self, mock_coordinator, attr="oTA3CurrentVersion") -> ElectroluxSensor:
        capability = {"access": "read", "type": "string"}
        entity = ElectroluxSensor(
            coordinator=mock_coordinator,
            name="Test OTA",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=Platform.SENSOR,
            entity_name=attr,
            entity_attr=attr,
            entity_source=None,
            capability=capability,
            unit=None,
            device_class=None,
            entity_category=None,
            icon="mdi:cloud-download",
        )
        entity.hass = mock_coordinator.hass
        entity.appliance_status = {
            "applianceId": "test_appliance",
            "properties": {
                "reported": {attr: "S0005120103\x00"},
                "desired": {},
                "metadata": {},
            },
        }
        entity.reported_state = {attr: "S0005120103\x00"}
        return entity

    def test_trailing_nul_stripped(self, mock_coordinator):
        entity = self._make_entity(mock_coordinator)
        assert entity.native_value == "S0005120103"

    def test_all_nul_returns_none(self, mock_coordinator):
        entity = self._make_entity(mock_coordinator, attr="oTA3TargetVersion")
        entity.reported_state = {"oTA3TargetVersion": "\x00" * 12}
        assert entity.native_value is None

    def test_clean_string_untouched(self, mock_coordinator):
        entity = self._make_entity(mock_coordinator, attr="oTA3State")
        entity.reported_state = {"oTA3State": "IDLE"}
        assert entity.native_value == "Idle"


class TestRvcMaintenanceCounters:
    """PUREi9 wear counters: API keys are snake_case, remaining life is shown in %."""

    def test_catalog_points_at_the_reported_snake_case_keys(self):
        from custom_components.electrolux_custom.catalogs.catalog_rvc import CATALOG_RVC

        assert CATALOG_RVC["mainBrushSqM"].state_path == "main_brush_sqm"
        assert CATALOG_RVC["sideBrushSqM"].state_path == "side_brush_sqm"
        assert CATALOG_RVC["filterSqM"].state_path == "filter_sqm"
        assert CATALOG_RVC["mainBrushRemaining"].lifetime_sqm == 3000
        assert CATALOG_RVC["sideBrushRemaining"].lifetime_sqm == 1000
        assert CATALOG_RVC["filterRemaining"].lifetime_sqm == 1000

    def _sensor(self, mock_coordinator, catalog_key, reported) -> ElectroluxSensor:
        from custom_components.electrolux_custom.catalogs.catalog_rvc import CATALOG_RVC

        entry = CATALOG_RVC[catalog_key]
        entity = ElectroluxSensor(
            coordinator=mock_coordinator,
            name="Robot",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SENSOR,
            entity_name=catalog_key,
            entity_attr=catalog_key,
            entity_source=None,
            capability=dict(entry.capability_info),
            unit=entry.unit,
            device_class=None,
            entity_category=None,
            icon="mdi:brush",
            catalog_entry=entry,
        )
        entity.hass = mock_coordinator.hass
        entity.appliance_status = {
            "applianceId": "test_appliance",
            "properties": {"reported": reported, "desired": {}, "metadata": {}},
        }
        entity.reported_state = reported
        return entity

    def test_usage_counter_reads_the_snake_case_key(self, mock_coordinator):
        entity = self._sensor(mock_coordinator, "filterSqM", {"filter_sqm": 229.49999999999997})
        assert entity.native_value == pytest.approx(229.5)

    @pytest.mark.parametrize(
        ("catalog_key", "reported", "expected"),
        [
            # values seen in the Electrolux app for a PUREi9.2 at 229.5 m²
            ("sideBrushRemaining", {"side_brush_sqm": 229.49999999999997}, 77),
            ("mainBrushRemaining", {"main_brush_sqm": 229.49999999999997}, 92),
            ("filterRemaining", {"filter_sqm": 229.49999999999997}, 77),
            ("filterRemaining", {"filter_sqm": 0}, 100),
            ("filterRemaining", {"filter_sqm": 1500}, 0),
            ("mainBrushRemaining", {"main_brush_sqm": 2072.14}, 31),  # rounded, not floored
        ],
    )
    def test_remaining_life_in_percent(self, mock_coordinator, catalog_key, reported, expected):
        assert self._sensor(mock_coordinator, catalog_key, reported).native_value == expected

    @pytest.mark.parametrize("value", [None, True, "n/a", -1])
    def test_remaining_life_invalid_value_is_none(self, mock_coordinator, value):
        entity = self._sensor(mock_coordinator, "filterRemaining", {"filter_sqm": value})
        assert entity.native_value is None


class TestValueMappingStringKeys:
    """Catalog mappings keyed by strings must also match int values (PUREi9 robotStatus)."""

    def _sensor(self, mock_coordinator, value) -> ElectroluxSensor:
        catalog = MagicMock()
        catalog.friendly_name = "Robot Status"
        catalog.value_mapping = {"1": "Cleaning", "9": "Docked", "10": "Sleeping"}
        entity = ElectroluxSensor(
            coordinator=mock_coordinator,
            name="Robot Status",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SENSOR,
            entity_name="robotStatus",
            entity_attr="robotStatus",
            entity_source=None,
            capability={"access": "read", "type": "string"},
            unit=None,
            device_class=SensorDeviceClass.ENUM,
            entity_category=None,
            icon="mdi:robot-vacuum",
            catalog_entry=catalog,
        )
        entity.hass = mock_coordinator.hass
        reported = {"robotStatus": value}
        entity.appliance_status = {
            "applianceId": "test_appliance",
            "properties": {"reported": reported, "desired": {}, "metadata": {}},
        }
        entity.reported_state = reported
        return entity

    @pytest.mark.parametrize(("value", "expected"), [(1, "Cleaning"), ("1", "Cleaning"), (10, "Sleeping")])
    def test_int_and_string_values_are_mapped(self, mock_coordinator, value, expected):
        assert self._sensor(mock_coordinator, value).native_value == expected

    def test_unmapped_value_is_unchanged(self, mock_coordinator):
        assert self._sensor(mock_coordinator, 99).native_value == 99

    def test_bool_is_not_mapped_through_str(self, mock_coordinator):
        sensor = self._sensor(mock_coordinator, True)
        sensor.catalog_entry.value_mapping = {"True": "Wrong"}  # type: ignore[reportOptionalMemberAccess]
        assert sensor.native_value is True


class TestBatteryStatusSensor:
    """batteryStatus is a 1-6 step on the PUREi9 and must be shown as a percentage."""

    def _sensor(self, mock_coordinator, value, capability) -> ElectroluxSensor:
        entity = ElectroluxSensor(
            coordinator=mock_coordinator,
            name="Battery",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SENSOR,
            entity_name="batteryStatus",
            entity_attr="batteryStatus",
            entity_source=None,
            capability=capability,
            unit="%",
            device_class=SensorDeviceClass.BATTERY,
            entity_category=None,
            icon="mdi:battery",
        )
        entity.hass = mock_coordinator.hass
        reported = {"batteryStatus": value}
        entity.appliance_status = {
            "applianceId": "test_appliance",
            "properties": {"reported": reported, "desired": {}, "metadata": {}},
        }
        entity.reported_state = reported
        return entity

    @pytest.mark.parametrize(
        ("value", "expected"),
        [(1, 0), (2, 20), (3, 40), (4, 60), (5, 80), (6, 100), ("5", 80)],
    )
    def test_purei9_step_is_scaled_to_percentage(self, mock_coordinator, value, expected):
        capability = {"access": "read", "type": "int", "min": 1, "max": 6}
        assert self._sensor(mock_coordinator, value, capability).native_value == expected

    @pytest.mark.parametrize("value", [0, 5, 57, 100])
    def test_percentage_range_is_unchanged(self, mock_coordinator, value):
        capability = {"access": "read", "type": "int", "min": 0, "max": 100}
        assert self._sensor(mock_coordinator, value, capability).native_value == value

    def test_value_above_step_range_is_unchanged(self, mock_coordinator):
        capability = {"access": "read", "type": "int", "min": 1, "max": 6}
        assert self._sensor(mock_coordinator, 57, capability).native_value == 57

    def test_missing_range_returns_raw_value(self, mock_coordinator):
        assert self._sensor(mock_coordinator, 5, {"access": "read", "type": "int"}).native_value == 5

    @pytest.mark.parametrize("value", [None, True, "not-a-number", [1]])
    def test_invalid_value_is_none(self, mock_coordinator, value):
        capability = {"access": "read", "type": "int", "min": 1, "max": 6}
        assert self._sensor(mock_coordinator, value, capability).native_value is None


class TestRvcTranslatedStates:
    """robotStatus / dustbinStatus report translatable state keys."""

    def _sensor(self, mock_coordinator, catalog_key, value) -> ElectroluxSensor:
        from custom_components.electrolux_custom.catalogs.catalog_rvc import CATALOG_RVC

        entry = CATALOG_RVC[catalog_key]
        entity = ElectroluxSensor(
            coordinator=mock_coordinator,
            name="Robot",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SENSOR,
            entity_name=catalog_key,
            entity_attr=catalog_key,
            entity_source=None,
            capability=dict(entry.capability_info),
            unit=None,
            device_class=SensorDeviceClass.ENUM,
            entity_category=None,
            icon="mdi:robot-vacuum",
            catalog_entry=entry,
        )
        entity.hass = mock_coordinator.hass
        reported = {catalog_key: value}
        entity.appliance_status = {
            "applianceId": "test_appliance",
            "properties": {"reported": reported, "desired": {}, "metadata": {}},
        }
        entity.reported_state = reported
        return entity

    @pytest.mark.parametrize(
        ("value", "expected"),
        [(1, "cleaning"), ("5", "returning"), (6, "paused_returning"), (10, "sleeping"), (14, "firmware_upgrade")],
    )
    def test_robot_status_state_keys(self, mock_coordinator, value, expected):
        assert self._sensor(mock_coordinator, "robotStatus", value).native_value == expected

    @pytest.mark.parametrize(
        ("value", "expected"),
        [("connected", "connected"), ("notConnected", "not_connected"), ("FULL", "full"), ("empty", "empty")],
    )
    def test_dustbin_state_keys_are_case_insensitive(self, mock_coordinator, value, expected):
        assert self._sensor(mock_coordinator, "dustbinStatus", value).native_value == expected

    @pytest.mark.parametrize("value", [None, True, 99, "unknownState"])
    def test_unknown_or_invalid_value_is_none(self, mock_coordinator, value):
        assert self._sensor(mock_coordinator, "robotStatus", value).native_value is None
        assert self._sensor(mock_coordinator, "dustbinStatus", value).native_value is None

    def test_options_are_the_state_keys(self, mock_coordinator):
        robot = self._sensor(mock_coordinator, "robotStatus", 10)
        assert robot.options is not None
        assert len(robot.options) == 14
        assert "sleeping" in robot.options
        dustbin = self._sensor(mock_coordinator, "dustbinStatus", "connected")
        assert dustbin.options == ["connected", "not_connected", "full", "empty"]

    def test_plain_sensor_has_no_options(self, basic_sensor_entity: ElectroluxSensor):
        assert basic_sensor_entity.options is None

    def test_every_state_key_is_translated(self):
        import json
        from pathlib import Path

        from custom_components.electrolux_custom.catalogs.catalog_rvc import CATALOG_RVC

        base = Path(__file__).parent.parent / "custom_components" / "electrolux_custom"
        for filename in ("strings.json", "translations/en.json", "translations/sv.json"):
            sensors = json.loads((base / filename).read_text(encoding="utf-8"))["entity"]["sensor"]
            for catalog_key, translation_key in (("robotStatus", "robotstatus"), ("dustbinStatus", "dustbinstatus")):
                states = CATALOG_RVC[catalog_key].translated_states
                assert states is not None
                assert set(states.values()) <= set(sensors[translation_key]["state"]), filename
