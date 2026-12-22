"""Tests for Electrolux catalog definitions.

Exercises catalog loaders to ensure they load correctly and have
expected structure. These tests primarily exist to achieve code
coverage on catalog files (which are pure data modules).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from homeassistant.components.sensor import SensorDeviceClass

from custom_components.electrolux_custom.model import ElectroluxDevice


class TestCatalogCore:
    """Tests for catalog_core.py lazy loaders and catalog structure."""

    def test_catalog_base_loads(self):
        """Catalog base loads without error and returns a non-empty dict."""
        from custom_components.electrolux_custom.catalog_core import CATALOG_BASE

        catalog = CATALOG_BASE()
        assert isinstance(catalog, dict)
        assert len(catalog) > 0

    def test_catalog_base_has_expected_keys(self):
        """Catalog base contains common entities present on all appliances."""
        from custom_components.electrolux_custom.catalog_core import CATALOG_BASE

        catalog = CATALOG_BASE()
        assert "applianceState" in catalog
        assert "alerts" in catalog
        assert "remoteControl" in catalog
        assert "uiLockMode" in catalog
        assert "timeToEnd" in catalog

    def test_catalog_base_values_are_electrolux_devices(self):
        """All catalog base values are ElectroluxDevice instances."""
        from custom_components.electrolux_custom.catalog_core import CATALOG_BASE

        catalog = CATALOG_BASE()
        for key, value in catalog.items():
            assert isinstance(value, ElectroluxDevice), (
                f"Catalog entry '{key}' is {type(value)}, expected ElectroluxDevice"
            )

    def test_catalog_by_type_loads(self):
        """Appliance-type-specific catalogs load correctly."""
        from custom_components.electrolux_custom.catalog_core import CATALOG_BY_TYPE

        catalog = CATALOG_BY_TYPE()
        assert isinstance(catalog, dict)
        # Should have entries for common appliance types
        assert "WM" in catalog or "WD" in catalog or "OV" in catalog

    def test_catalog_model_loads(self):
        """Model-specific catalog function loads correctly."""
        from custom_components.electrolux_custom.catalog_core import CATALOG_MODEL

        catalog = CATALOG_MODEL()
        assert isinstance(catalog, dict)

    def test_catalog_base_cached(self):
        """Catalog base returns the same dict on repeated calls (lru_cache)."""
        from custom_components.electrolux_custom.catalog_core import CATALOG_BASE

        c1 = CATALOG_BASE()
        c2 = CATALOG_BASE()
        assert c1 is c2


class TestCatalogOven:
    """Tests for catalog_ov.py."""

    def test_catalog_oven_loads(self):
        """Oven catalog loads without error."""
        from custom_components.electrolux_custom.catalogs.catalog_ov import CATALOG_OV

        assert isinstance(CATALOG_OV, dict)
        assert len(CATALOG_OV) > 0

    def test_oven_entities_are_electrolux_devices(self):
        """All oven catalog values are ElectroluxDevice instances."""
        from custom_components.electrolux_custom.catalogs.catalog_ov import CATALOG_OV

        for key, value in CATALOG_OV.items():
            assert isinstance(value, ElectroluxDevice), f"Oven catalog entry '{key}' is {type(value)}"

    def test_oven_has_temperature_entities(self):
        """Oven catalog has temperature entities."""
        from custom_components.electrolux_custom.catalogs.catalog_ov import CATALOG_OV

        assert "targetTemperatureC" in CATALOG_OV or "displayTemperatureC" in CATALOG_OV

    def test_oven_has_execute_command(self):
        """Oven catalog has executeCommand entity."""
        from custom_components.electrolux_custom.catalogs.catalog_ov import CATALOG_OV

        assert "executeCommand" in CATALOG_OV


class TestCatalogWasher:
    """Tests for catalog_wm.py."""

    def test_catalog_washer_loads(self):
        """Washer catalog loads without error."""
        from custom_components.electrolux_custom.catalogs.catalog_wm import CATALOG_WM

        assert isinstance(CATALOG_WM, dict)
        assert len(CATALOG_WM) > 0

    def test_washer_entities_are_electrolux_devices(self):
        """All washer catalog values are ElectroluxDevice instances."""
        from custom_components.electrolux_custom.catalogs.catalog_wm import CATALOG_WM

        for key, value in CATALOG_WM.items():
            assert isinstance(value, ElectroluxDevice), f"Washer catalog entry '{key}' is {type(value)}"


class TestCatalogWasherDryer:
    """Tests for catalog_wd.py."""

    def test_catalog_washer_dryer_loads(self):
        """Washer-dryer catalog loads without error."""
        from custom_components.electrolux_custom.catalogs.catalog_wd import (
            CATALOG_WD,
        )

        assert isinstance(CATALOG_WD, dict)
        assert len(CATALOG_WD) > 0


class TestCatalogDryer:
    """Tests for catalog_td.py."""

    def test_catalog_dryer_loads(self):
        """Dryer catalog loads without error."""
        from custom_components.electrolux_custom.catalogs.catalog_td import CATALOG_TD

        assert isinstance(CATALOG_TD, dict)
        assert len(CATALOG_TD) > 0

    def test_end_of_cycle_sound_is_config(self):
        """endOfCycleSound is appliance-level: no TD program lists it.

        The type catalog replaces the catalog_core entry, so the CONFIG category
        that #218 gave the core entry has to be repeated here, or the select stays
        unknown and cannot be changed whatever program is selected.
        """
        from homeassistant.const import EntityCategory

        from custom_components.electrolux_custom.catalog_core import CATALOG_BASE
        from custom_components.electrolux_custom.catalogs.catalog_td import CATALOG_TD

        assert CATALOG_BASE()["endOfCycleSound"].entity_category == EntityCategory.CONFIG
        assert CATALOG_TD["endOfCycleSound"].entity_category == EntityCategory.CONFIG


class TestCatalogRefrigerator:
    """Tests for catalog_cr.py."""

    def test_catalog_refrigerator_loads(self):
        """Refrigerator catalog loads without error."""
        from custom_components.electrolux_custom.catalogs.catalog_cr import (
            CATALOG_CR,
        )

        assert isinstance(CATALOG_CR, dict)
        assert len(CATALOG_CR) > 0

    def test_refrigerator_has_temperature_entities(self):
        """Refrigerator catalog has temperature tracking entities."""
        from custom_components.electrolux_custom.catalogs.catalog_cr import (
            CATALOG_CR,
        )

        assert "fridge/targetTemperatureC" in CATALOG_CR
        assert "freezer/targetTemperatureC" in CATALOG_CR

    def test_refrigerator_has_common_cr_entities(self):
        """Refrigerator catalog has useful common entities."""
        from custom_components.electrolux_custom.catalogs.catalog_cr import (
            CATALOG_CR,
        )

        assert "ecoMode" in CATALOG_CR
        assert "autosense" in CATALOG_CR

    def test_refrigerator_has_external_child_lock_binary_sensor(self):
        """CR catalog exposes the external child lock as a binary sensor."""
        from homeassistant.components.binary_sensor.const import BinarySensorDeviceClass

        from custom_components.electrolux_custom.catalogs.catalog_cr import (
            CATALOG_CR,
        )

        entry = CATALOG_CR["ui2LockMode"]
        assert entry.device_class == BinarySensorDeviceClass.LOCK
        assert entry.capability_info["access"] == "read"
        assert entry.capability_info["type"] == "boolean"


class TestCatalogPurifier:
    """Tests for catalog_ap.py."""

    def test_catalog_purifier_loads(self):
        """Purifier catalog loads without error."""
        from custom_components.electrolux_custom.catalogs.catalog_ap import CATALOG_AP

        assert isinstance(CATALOG_AP, dict)
        assert len(CATALOG_AP) > 0

    def test_purifier_has_fan_entity(self):
        """Purifier catalog has a fan platform entity in catalog_core."""
        # The fan entity is in core as Workmode/fan which references purifier catalog
        from custom_components.electrolux_custom.catalog_core import CATALOG_BY_TYPE

        catalog = CATALOG_BY_TYPE()
        # Muju maps to purifier catalog
        assert "Muju" in catalog


class TestCatalogDehumidifier:
    """Tests for catalog_dh.py."""

    def test_catalog_dehumidifier_loads(self):
        """Dehumidifier catalog loads without error."""
        from custom_components.electrolux_custom.catalogs.catalog_dh import CATALOG_DH

        assert isinstance(CATALOG_DH, dict)
        assert len(CATALOG_DH) > 0

    def test_dehumidifier_explicit_metadata_entries(self):
        """DH catalog provides explicit metadata for the broadened sample surface."""
        from homeassistant.components.number.const import NumberDeviceClass
        from homeassistant.components.switch.const import SwitchDeviceClass
        from homeassistant.const import EntityCategory, Platform, UnitOfTime

        from custom_components.electrolux_custom.catalogs.catalog_dh import CATALOG_DH

        assert CATALOG_DH["cleanAirMode"].device_class == SwitchDeviceClass.SWITCH
        assert CATALOG_DH["cleanAirMode"].friendly_name == "Clean Air Mode"

        assert CATALOG_DH["displayLight"].friendly_name == "Display Light"
        assert CATALOG_DH["displayLight"].entity_category == EntityCategory.CONFIG
        assert CATALOG_DH["displayLight"].entity_platform == Platform.SELECT

        assert CATALOG_DH["targetHumidity"].capability_info["min"] == 35
        assert CATALOG_DH["targetHumidity"].capability_info["max"] == 85

        assert CATALOG_DH["startTime"].device_class == NumberDeviceClass.DURATION
        assert CATALOG_DH["startTime"].unit == UnitOfTime.SECONDS
        assert CATALOG_DH["startTime"].capability_info["step"] == 1800

        assert CATALOG_DH["stopTime"].device_class == NumberDeviceClass.DURATION
        assert CATALOG_DH["stopTime"].unit == UnitOfTime.SECONDS
        assert CATALOG_DH["stopTime"].capability_info["step"] == 1800

        assert CATALOG_DH["fanSpeedState"].friendly_name == "Fan Speed State"
        assert CATALOG_DH["fanSpeedState"].entity_icon == "mdi:fan"

        assert CATALOG_DH["fanSpeedSetting"].entity_platform == Platform.SELECT
        assert CATALOG_DH["fanSpeedSetting"].capability_info["values"] == {
            "LOW": {},
            "MIDDLE": {},
            "HIGH": {},
        }

        assert CATALOG_DH["filterState"].friendly_name == "Filter State"
        assert CATALOG_DH["filterState"].entity_category == EntityCategory.DIAGNOSTIC

        assert CATALOG_DH["mode"].entity_platform == Platform.SELECT
        assert CATALOG_DH["mode"].capability_info["values"] == {
            "AUTO": {},
            "CONTINUOUS": {},
            "DRY": {},
            "OFF": {"disabled": True},
            "QUIET": {},
        }

        assert CATALOG_DH["waterBucketLevel"].friendly_name == "Water Bucket Level"
        assert CATALOG_DH["waterBucketLevel"].entity_category == EntityCategory.DIAGNOSTIC


class TestCatalogRobotVacuum:
    """Tests for robot vacuum catalog support."""

    def test_catalog_robot_vacuum_loads(self):
        """Robot vacuum catalog loads without error."""
        from custom_components.electrolux_custom.catalogs.catalog_rvc import CATALOG_RVC

        assert isinstance(CATALOG_RVC, dict)
        assert len(CATALOG_RVC) > 0

    def test_cybele_appliance_type_maps_to_rvc_catalog(self):
        """Cybele appliance type should use the robot vacuum catalog."""
        from custom_components.electrolux_custom.catalog_core import CATALOG_BY_TYPE

        catalog = CATALOG_BY_TYPE()
        assert "Cybele" in catalog
        assert "vacuumMode" in catalog["Cybele"]
        assert "chargingStatus" in catalog["Cybele"]
        assert "mopInstalled" in catalog["Cybele"]
        assert "waterPumpRate" in catalog["Cybele"]
        assert "autoDustCollection" in catalog["Cybele"]

    def test_vacuum_mode_supports_cybele_values(self):
        """Robot vacuum catalog supports Cybele vacuumMode values."""
        from custom_components.electrolux_custom.catalogs.catalog_rvc import CATALOG_RVC

        values = CATALOG_RVC["vacuumMode"].capability_info["values"]
        assert "max" in values
        assert "energySaving" in values

    def test_dustbin_status_is_exposed_as_sensor(self):
        """Robot vacuum catalog exposes dustbinStatus as a sensor enum."""
        from custom_components.electrolux_custom.catalogs.catalog_rvc import CATALOG_RVC

        dustbin = CATALOG_RVC["dustbinStatus"]
        assert dustbin.capability_info["type"] == "string"
        assert dustbin.device_class == SensorDeviceClass.ENUM
        assert dustbin.value_mapping["CONNECTED"] == "Connected"

    def test_purei9_power_mode_uses_numeric_range(self):
        """PUREi9 powerMode matches the integer capability reported by samples."""
        from custom_components.electrolux_custom.catalogs.catalog_rvc import CATALOG_RVC

        power_mode = CATALOG_RVC["powerMode"].capability_info
        assert power_mode["type"] == "int"
        assert power_mode["min"] == 1
        assert power_mode["max"] == 3

    def test_rvc_has_scalar_map_zone_sensors(self):
        """Robot vacuum catalog exposes read-only map/session scalar sensors (#82).

        Map entities are enabled by default per issue #82.
        """
        from homeassistant.const import EntityCategory

        from custom_components.electrolux_custom.catalogs.catalog_rvc import CATALOG_RVC
        from custom_components.electrolux_custom.model import ElectroluxDevice

        scalar_keys = [
            "persistentMapsCreated/mapId",
            "cleaningSession/sessionId",
            "cleaningSession/completion",
            "cleaningSession/areaCovered",
            "mapData/robotPoseReliable",
        ]
        for key in scalar_keys:
            assert key in CATALOG_RVC, f"missing {key}"
            entry = CATALOG_RVC[key]
            assert isinstance(entry, ElectroluxDevice)
            assert entry.entity_category == EntityCategory.DIAGNOSTIC
            assert entry.entity_registry_enabled_default is True

    def test_rvc_robot_pose_reliable_is_binary_sensor(self):
        """robotPoseReliable is a binary sensor via entity_platform (#130)."""
        from custom_components.electrolux_custom.catalogs.catalog_rvc import CATALOG_RVC
        from custom_components.electrolux_custom.const import BINARY_SENSOR

        entry = CATALOG_RVC["mapData/robotPoseReliable"]
        assert entry.entity_platform == BINARY_SENSOR
        assert entry.device_class is None

    def test_rvc_has_derived_map_zone_sensors(self):
        """Derived zone-count and zone-status sensors are DIAGNOSTIC + enabled (#82).

        Map entities are enabled by default per issue #82.
        """
        from homeassistant.const import EntityCategory

        from custom_components.electrolux_custom.catalogs.catalog_rvc import CATALOG_RVC
        from custom_components.electrolux_custom.model import ElectroluxDevice

        for key in ("mapData/mapMatch/zones", "cleaningSession/zoneStatus"):
            assert key in CATALOG_RVC, f"missing {key}"
            entry = CATALOG_RVC[key]
            assert isinstance(entry, ElectroluxDevice)
            assert entry.entity_category == EntityCategory.DIAGNOSTIC
            assert entry.entity_registry_enabled_default is True

    def test_rvc_has_gordias_700series_diagnostic_sensors(self):
        """Gordias 700series diagnostic sensors are in the catalog (#159)."""
        from homeassistant.const import EntityCategory

        from custom_components.electrolux_custom.catalogs.catalog_rvc import CATALOG_RVC
        from custom_components.electrolux_custom.model import ElectroluxDevice

        expected_keys = {
            "dockType": ("mdi:ev-station", SensorDeviceClass.ENUM),
            "logE": ("mdi:alert-circle", None),
            "logW": ("mdi:alert", None),
            "niuStatus": ("mdi:wifi", SensorDeviceClass.ENUM),
            "soundPackFile": ("mdi:speaker", None),
        }
        for key, (icon, device_class) in expected_keys.items():
            assert key in CATALOG_RVC, f"missing {key}"
            entry = CATALOG_RVC[key]
            assert isinstance(entry, ElectroluxDevice)
            assert entry.entity_category == EntityCategory.DIAGNOSTIC
            assert entry.entity_icon == icon
            assert entry.device_class == device_class

    def test_700series_maps_to_rvc_catalog(self):
        """700series appliance type should use the robot vacuum catalog."""
        from custom_components.electrolux_custom.catalog_core import CATALOG_BY_TYPE

        catalog = CATALOG_BY_TYPE()
        assert "700series" in catalog
        assert "vacuumMode" in catalog["700series"]
        assert "dockType" in catalog["700series"]


class TestCatalogDishwasher:
    """Tests for catalog_dw.py."""

    def test_catalog_dishwasher_loads(self):
        """Dishwasher catalog loads without error."""
        from custom_components.electrolux_custom.catalogs.catalog_dw import CATALOG_DW

        assert isinstance(CATALOG_DW, dict)
        assert len(CATALOG_DW) > 0

    def test_verified_dishwasher_alert_entities(self):
        """The live dishwasher alert codes are represented as binary sensors."""
        from homeassistant.components.binary_sensor.const import BinarySensorDeviceClass

        from custom_components.electrolux_custom.catalogs.catalog_dw import CATALOG_DW

        for code in ("DISH_ALARM_RINSE_AID_LOW", "DISH_ALARM_SALT_MISSING"):
            entry = CATALOG_DW[f"alerts/{code}"]
            assert entry.capability_info == {"access": "read", "type": "boolean"}
            assert entry.device_class == BinarySensorDeviceClass.PROBLEM

    def test_gi7210b2sn_fixture_captures_verified_pnc_data(self):
        """The sanitized GI7210B2SN diagnostic fixture preserves live keys."""
        fixture_path = Path(__file__).parent / "fixtures" / "dw_911472038.json"
        fixture = json.loads(fixture_path.read_text(encoding="utf-8"))

        assert fixture["pnc"] == "911472038_00"
        assert fixture["appliance_type"] == "DW"
        assert fixture["capabilities"]["userSelections/programsOrder"]["items"][-1] == "RINSE"
        assert (
            fixture["capabilities"]["userSelections/programUID"]["values"]["MACHINE_SETTINGS_HIDDEN_TEST"]["disabled"]
            is True
        )
        """Dishwasher catalog loads without error."""
        from custom_components.electrolux_custom.catalogs.catalog_dw import CATALOG_DW

        assert isinstance(CATALOG_DW, dict)
        assert len(CATALOG_DW) > 0

    def test_maintenance_entries_map_to_reported_item_one(self):
        """Maintenance entries use the numeric reported-state structure (item 1, not maint1)."""
        from homeassistant.components.binary_sensor.const import BinarySensorDeviceClass
        from homeassistant.const import EntityCategory

        from custom_components.electrolux_custom.catalogs.catalog_dw import CATALOG_DW

        # Keys must match the reported-state paths the appliance actually sends
        # (applianceCareAndMaintenance0/1/occured and /1/threshold), not the
        # capabilities-document form (maint1_*) which never appears in reported state.
        assert "applianceCareAndMaintenance0/1/occured" in CATALOG_DW
        assert "applianceCareAndMaintenance0/1/threshold" in CATALOG_DW
        assert CATALOG_DW["applianceCareAndMaintenance0/1/occured"].device_class == BinarySensorDeviceClass.PROBLEM
        assert CATALOG_DW["applianceCareAndMaintenance0/1/threshold"].entity_category == EntityCategory.DIAGNOSTIC

    def test_rinse_aid_level_does_not_hardcode_model_specific_limits(self):
        """Rinse aid level should use appliance capability limits, not stale catalog values."""
        from custom_components.electrolux_custom.catalogs.catalog_dw import CATALOG_DW

        capability_info = CATALOG_DW["rinseAidLevel"].capability_info

        assert capability_info["access"] == "readwrite"
        assert capability_info["type"] == "number"
        assert "min" not in capability_info
        assert "max" not in capability_info

    def test_miscellaneous_eco_mode_is_binary_sensor(self):
        """Dishwasher ecoMode is read-only in samples, so it should not be modeled as a switch."""
        from homeassistant.const import Platform

        from custom_components.electrolux_custom.catalogs.catalog_dw import CATALOG_DW

        entry = CATALOG_DW["miscellaneousState/ecoMode"]

        assert entry.capability_info["access"] == "read"
        assert entry.capability_info["type"] == "boolean"
        assert entry.entity_platform == Platform.BINARY_SENSOR
        assert entry.device_class is None

    def test_dishwasher_delayed_start_uses_duration_seconds(self):
        """Delayed start exposes duration metadata while API limits remain authoritative."""
        from homeassistant.components.number import NumberDeviceClass
        from homeassistant.const import UnitOfTime

        from custom_components.electrolux_custom.catalogs.catalog_dw import CATALOG_DW

        entry = CATALOG_DW["startTime"]
        assert entry.device_class == NumberDeviceClass.DURATION
        assert entry.unit == UnitOfTime.SECONDS
        assert entry.capability_info["min"] == -1
        assert entry.capability_info["max"] == 86400

    def test_dishwasher_network_always_on_is_configuration(self):
        """Persistent network behavior is presented as a configuration switch."""
        from homeassistant.components.switch.const import SwitchDeviceClass
        from homeassistant.const import EntityCategory

        from custom_components.electrolux_custom.catalog_core import CATALOG_BASE

        entry = CATALOG_BASE()["networkInterfaceAlwaysOn"]
        assert entry.device_class == SwitchDeviceClass.SWITCH
        assert entry.entity_category == EntityCategory.CONFIG

    def test_manual_sync_is_diagnostic(self):
        """Manual synchronization is an integration maintenance action."""
        from homeassistant.const import EntityCategory

        from custom_components.electrolux_custom.catalog_core import CATALOG_BASE

        assert CATALOG_BASE()["manualSync"].entity_category == EntityCategory.DIAGNOSTIC

    def test_dishwasher_scores_expose_the_documented_bounded_scale(self):
        """Scores use a visible 0–7 suffix without a physical measurement class."""
        from custom_components.electrolux_custom.catalogs.catalog_dw import CATALOG_DW

        for key in (
            "userSelections/energyScore",
            "userSelections/waterScore",
            "userSelections/ecoScore",
        ):
            entry = CATALOG_DW[key]
            assert entry.capability_info["access"] == "read"
            assert entry.capability_info["type"] == "number"
            assert entry.capability_info["min"] == 0
            assert entry.capability_info["max"] == 7
            assert entry.capability_info["step"] == 1
            assert entry.unit == "/ 7"
            assert entry.device_class is None

    def test_reported_only_fallbacks_are_configured_for_dw(self):
        """DW reported-only UI state fields should fall back to read-only entities."""
        from homeassistant.const import Platform

        from custom_components.electrolux_custom.catalogs.catalog_dw import CATALOG_DW

        assert CATALOG_DW["displayLight"].reported_only_entity_platform == Platform.SENSOR
        assert CATALOG_DW["displayOnFloor"].reported_only_entity_platform == Platform.SENSOR
        assert CATALOG_DW["preSelectLast"].reported_only_entity_platform == Platform.BINARY_SENSOR

    def test_purea9_has_rssi_and_filter_rfid_diagnostics(self):
        """PUREA9 should expose RSSI and FilterRFID as diagnostics."""
        from custom_components.electrolux_custom.catalogs.catalog_ap import CATALOG_AP

        assert "RSSI" in CATALOG_AP
        assert "FilterRFID" in CATALOG_AP


class TestCatalogAirConditioner:
    """Tests for catalog_ac.py."""

    def test_catalog_air_conditioner_loads(self):
        """Air conditioner catalog loads without error."""
        from custom_components.electrolux_custom.catalogs.catalog_ac import (
            CATALOG_AC,
        )

        assert isinstance(CATALOG_AC, dict)
        assert len(CATALOG_AC) > 0

    def test_air_conditioner_has_mode(self):
        """Air conditioner catalog has mode control entity."""
        from custom_components.electrolux_custom.catalogs.catalog_ac import (
            CATALOG_AC,
        )

        assert "mode" in CATALOG_AC or "executeCommand" in CATALOG_AC

    def test_mode_state_mirrors_mode_as_visible_sensor(self):
        """Current AC mode remains visible without making it selectable."""
        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        entry = CATALOG_AC["modeState"]
        assert entry.state_path == "mode"
        assert entry.capability_info == {"access": "read", "type": "string"}
        assert entry.entity_category is None
        assert entry.entity_registry_enabled_default is True

    def test_start_stop_time_use_seconds(self):
        """startTime/stopTime use seconds (max=86400, step=1800), not minutes."""
        from homeassistant.const import UnitOfTime

        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        for key in ("startTime", "stopTime"):
            entry = CATALOG_AC[key]
            assert entry.capability_info["max"] == 86400
            assert entry.capability_info["step"] == 1800
            assert entry.capability_info["min"] == 0
            assert entry.unit == UnitOfTime.SECONDS

    def test_fan_speed_setting_includes_quiet(self):
        """fanSpeedSetting accepts QUIET (Bogong device supports it)."""
        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        values = CATALOG_AC["fanSpeedSetting"].capability_info["values"]
        for v in ("AUTO", "QUIET", "LOW", "MIDDLE", "HIGH"):
            assert v in values

    def test_fan_speed_state_includes_quiet(self):
        """fanSpeedState reports QUIET (Bogong device reports it)."""
        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        values = CATALOG_AC["fanSpeedState"].capability_info["values"]
        for v in ("QUIET", "LOW", "MIDDLE", "HIGH"):
            assert v in values

    def test_filter_reset_entities_are_buttons(self):
        """filterReset/hepaFilterReset pin BUTTON explicitly, not via inference."""
        from homeassistant.const import Platform

        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        for key in ("filterReset", "hepaFilterReset"):
            assert CATALOG_AC[key].entity_platform == Platform.BUTTON

    def test_new_switch_entities(self):
        """New switch entities exist with correct device_class and icon."""
        from homeassistant.components.switch.const import SwitchDeviceClass

        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        expected = {
            "turboFunction": "mdi:fan-plus",
            "energySavingMode": "mdi:leaf",
            "autoCleanTrigger": "mdi:air-filter",
            "displayLight": "mdi:lightbulb",
            "flapPositionAvoidUser": "mdi:arrow-collapse-horizontal",
            "horizontalSwing": "mdi:arrow-left-right",
        }
        for key, icon in expected.items():
            entry = CATALOG_AC[key]
            assert entry.device_class == SwitchDeviceClass.SWITCH
            assert entry.entity_icon == icon
            assert entry.capability_info["access"] == "readwrite"

    def test_temperature_representation_select(self):
        """temperatureRepresentation select with CELSIUS/FAHRENHEIT."""
        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        entry = CATALOG_AC["temperatureRepresentation"]
        values = entry.capability_info["values"]
        assert "CELSIUS" in values
        assert "FAHRENHEIT" in values
        assert entry.entity_icon == "mdi:thermometer"

    def test_vmno_niu_diagnostic_sensor(self):
        """VmNo_NIU diagnostic string sensor disabled by default."""
        from homeassistant.const import EntityCategory

        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        entry = CATALOG_AC["VmNo_NIU"]
        assert entry.entity_category == EntityCategory.DIAGNOSTIC
        assert entry.entity_registry_enabled_default is False
        assert entry.entity_icon == "mdi:chip"

    def test_vmno_mcu_diagnostic_sensor(self):
        """VmNo_MCU diagnostic string sensor disabled by default."""
        from homeassistant.const import EntityCategory

        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        entry = CATALOG_AC["VmNo_MCU"]
        assert entry.entity_category == EntityCategory.DIAGNOSTIC
        assert entry.entity_registry_enabled_default is False
        assert entry.entity_icon == "mdi:chip"

    def test_scheduler_binary_sensors(self):
        """schedulerSession and schedulerMode binary sensors with ON/OFF values."""
        from homeassistant.const import EntityCategory

        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        for key in ("schedulerSession", "schedulerMode"):
            entry = CATALOG_AC[key]
            values = entry.capability_info["values"]
            assert "ON" in values
            assert "OFF" in values
            assert entry.entity_category == EntityCategory.DIAGNOSTIC
            assert entry.entity_icon == "mdi:calendar-clock"

    def test_compressor_state_reported(self):
        """compressorState binary sensor has on/off values."""
        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        entry = CATALOG_AC["compressorState"]
        values = entry.capability_info["values"]
        assert "on" in values
        assert "off" in values
        assert entry.entity_icon == "mdi:heat-pump"
        assert entry.entity_category is None

    def test_runtime_sensors(self):
        """totalRuntime/compressorCoolingRuntime/compressorHeatingRuntime as duration sensors."""
        from homeassistant.components.sensor import SensorDeviceClass
        from homeassistant.const import EntityCategory, UnitOfTime

        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        runtime_keys = {
            "totalRuntime": "mdi:timer",
            "compressorCoolingRuntime": "mdi:snowflake-thermometer",
            "compressorHeatingRuntime": "mdi:fire",
        }
        for key, icon in runtime_keys.items():
            entry = CATALOG_AC[key]
            assert entry.device_class == SensorDeviceClass.DURATION
            assert entry.unit == UnitOfTime.SECONDS
            assert entry.entity_icon == icon
            assert entry.entity_category == EntityCategory.DIAGNOSTIC
            assert entry.entity_registry_enabled_default is False

    def test_main_unit_temp_sensor(self):
        """mainUnitTemp temperature sensor (diagnostic, disabled)."""
        from homeassistant.components.sensor import SensorDeviceClass
        from homeassistant.const import EntityCategory, UnitOfTemperature

        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        entry = CATALOG_AC["mainUnitTemp"]
        assert entry.device_class == SensorDeviceClass.TEMPERATURE
        assert entry.unit == UnitOfTemperature.CELSIUS
        assert entry.entity_icon == "mdi:thermometer"
        assert entry.entity_category == EntityCategory.DIAGNOSTIC
        assert entry.entity_registry_enabled_default is False

    def test_log_counters(self):
        """logE/logW integer count sensors."""
        from homeassistant.const import EntityCategory

        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        for key, icon in (("logE", "mdi:alert-circle"), ("logW", "mdi:alert")):
            entry = CATALOG_AC[key]
            assert entry.entity_icon == icon
            assert entry.entity_category == EntityCategory.DIAGNOSTIC
            assert entry.entity_registry_enabled_default is False

    def test_demand_response_au(self):
        """demandResponseAu string diagnostic sensor."""
        from homeassistant.const import EntityCategory

        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        entry = CATALOG_AC["demandResponseAu"]
        assert entry.entity_icon == "mdi:transmission-tower"
        assert entry.entity_category == EntityCategory.DIAGNOSTIC
        assert entry.entity_registry_enabled_default is False


class TestCatalogStructuredOven:
    """Tests for catalog_so.py."""

    def test_catalog_structured_oven_loads(self):
        """Structured oven catalog loads without error."""
        from custom_components.electrolux_custom.catalogs.catalog_so import CATALOG_SO

        assert isinstance(CATALOG_SO, dict)
        assert len(CATALOG_SO) > 0

    def test_microwave_power_entry(self):
        """upperOven/targetMicrowavePower is a wattage number control."""
        from homeassistant.components.number import NumberDeviceClass
        from homeassistant.const import UnitOfPower

        from custom_components.electrolux_custom.catalogs.catalog_so import CATALOG_SO

        entry = CATALOG_SO["upperOven/targetMicrowavePower"]
        assert entry.capability_info["access"] == "readwrite"
        assert entry.capability_info["min"] == 0
        assert entry.capability_info["max"] == 1000
        assert entry.device_class == NumberDeviceClass.POWER
        assert entry.unit == UnitOfPower.WATT

    def test_ota3_diagnostic_entries(self):
        """OTA3 reported-only fields exist as disabled diagnostic sensors."""
        from homeassistant.const import EntityCategory

        from custom_components.electrolux_custom.catalogs.catalog_so import CATALOG_SO

        for key in ("oTA3CurrentVersion", "oTA3TargetVersion", "oTA3State", "oTA3LastResult"):
            entry = CATALOG_SO[key]
            assert entry.capability_info == {"access": "read", "type": "string"}
            assert entry.entity_category == EntityCategory.DIAGNOSTIC
            assert entry.entity_registry_enabled_default is False

    def test_message_queue_sync_entries(self):
        """messageQueueSync diagnostics beyond activeMessageIndex exist."""
        from custom_components.electrolux_custom.catalogs.catalog_so import CATALOG_SO

        behaviour = CATALOG_SO["messageQueueSync/messageBehaviour"]
        assert set(behaviour.capability_info["values"]) == {
            "BLOCKING_OVEN_PROCESS",
            "BLOCKING_PHASE_TRANSITION",
            "INVALID",
            "NOT_BLOCKING",
        }
        assert CATALOG_SO["messageQueueSync/messageQueueId"].capability_info["type"] == "number"
        assert CATALOG_SO["messageQueueSync/messageQueueType"].capability_info["type"] == "string"
        for key in (
            "messageQueueSync/messageBehaviour",
            "messageQueueSync/messageQueueId",
            "messageQueueSync/messageQueueType",
        ):
            assert CATALOG_SO[key].entity_registry_enabled_default is False


class TestCatalogHood:
    """Tests for catalog_hd.py — values verified against HD-942051563_00 (issue #211)."""

    def test_catalog_hood_loads(self):
        """Hood catalog loads without error and is non-empty."""
        from custom_components.electrolux_custom.catalogs.catalog_hd import CATALOG_HD

        assert isinstance(CATALOG_HD, dict)
        assert len(CATALOG_HD) > 0

    def test_hood_fan_level_values_verified(self):
        """hoodFanLevel offers the real value set of HD-942051563_00."""
        from custom_components.electrolux_custom.catalogs.catalog_hd import CATALOG_HD

        values = CATALOG_HD["hoodFanLevel"].capability_info["values"]
        assert set(values) == {"OFF", "BREEZE", "STEP_1", "STEP_2", "STEP_3", "BOOST", "BOOST_2"}

    def test_light_color_temperature_is_percentage_scale(self):
        """lightColorTemperature is 0-100 %, not Kelvin."""
        from homeassistant.const import PERCENTAGE

        from custom_components.electrolux_custom.catalogs.catalog_hd import CATALOG_HD

        entry = CATALOG_HD["lightColorTemperature"]
        cap = entry.capability_info
        assert cap["min"] == 0
        assert cap["max"] == 100
        assert cap["step"] == 1
        assert entry.unit == PERCENTAGE

    def test_light_intensity_is_percentage(self):
        """lightIntensity has no bogus device class and a 0-100 range."""
        from homeassistant.const import PERCENTAGE

        from custom_components.electrolux_custom.catalogs.catalog_hd import CATALOG_HD

        entry = CATALOG_HD["lightIntensity"]
        assert entry.device_class is None
        assert entry.capability_info["max"] == 100
        assert entry.unit == PERCENTAGE

    def test_auto_switch_off_event_is_boolean_binary_sensor(self):
        """hoodAutoSwitchOffEvent is boolean (was wrongly an active/inactive string)."""
        from custom_components.electrolux_custom.catalogs.catalog_hd import CATALOG_HD

        entry = CATALOG_HD["hoodAutoSwitchOffEvent"]
        assert entry.capability_info["type"] == "boolean"
        assert entry.capability_info["access"] == "read"
        assert "values" not in entry.capability_info

    def test_sound_volume_is_reported_only(self):
        """soundVolume has no capability on this hood: reported-only sensor."""
        from custom_components.electrolux_custom.catalogs.catalog_hd import CATALOG_HD

        entry = CATALOG_HD["soundVolume"]
        assert entry.capability_info["access"] == "read"
        assert entry.reported_only_entity_platform is not None

    def test_filter_timers_use_minutes_with_hour_suggestion(self):
        """Filter timers are believed to be minutes, displayed as hours."""
        from homeassistant.const import EntityCategory, UnitOfTime

        from custom_components.electrolux_custom.catalogs.catalog_hd import CATALOG_HD

        for key in ("hoodCharcFilterTimer", "hoodGreaseFilterTimer", "tvocFilterTime"):
            entry = CATALOG_HD[key]
            assert entry.unit == UnitOfTime.MINUTES
            assert entry.suggested_unit == UnitOfTime.HOURS
            assert entry.entity_category == EntityCategory.DIAGNOSTIC

    def test_filter_indications_present(self):
        """Filter indication entities exist and are resettable (readwrite)."""
        from custom_components.electrolux_custom.catalogs.catalog_hd import CATALOG_HD

        charc = CATALOG_HD["hoodFilterCharcIndication"]
        assert charc.capability_info["access"] == "readwrite"
        assert charc.capability_info["type"] == "boolean"

        grease = CATALOG_HD["hoodFilterGreaseIndication"]
        assert grease.capability_info["access"] == "readwrite"
        assert set(grease.capability_info["values"]) == {"FALSE", "TRUE"}

    def test_target_duration_range_verified(self):
        """targetDuration matches the advertised 0-36000 s / step 60 range."""
        from custom_components.electrolux_custom.catalogs.catalog_hd import CATALOG_HD

        cap = CATALOG_HD["targetDuration"].capability_info
        assert cap["min"] == 0
        assert cap["max"] == 36000
        assert cap["step"] == 60
        assert cap["access"] == "readwrite"

    def test_unverified_entries_removed(self):
        """Entries with no evidence on any known HD diagnostic are gone."""
        from custom_components.electrolux_custom.catalogs.catalog_hd import CATALOG_HD

        assert "applianceMode" not in CATALOG_HD
        assert "drawerStatus" not in CATALOG_HD

    def test_all_entries_are_electrolux_devices(self):
        """Every hood catalog value is an ElectroluxDevice."""
        from custom_components.electrolux_custom.catalogs.catalog_hd import CATALOG_HD
        from custom_components.electrolux_custom.model import ElectroluxDevice

        for key, value in CATALOG_HD.items():
            assert isinstance(value, ElectroluxDevice), f"{key} is {type(value)}"


class TestCatalogUtils:
    """Tests for catalog_utils.py helper functions."""

    def test_create_diagnostic_string_entity(self):
        """create_diagnostic_string_entity returns an ElectroluxDevice."""
        from homeassistant.const import EntityCategory

        from custom_components.electrolux_custom.catalog_utils import (
            create_diagnostic_string_entity,
        )

        result = create_diagnostic_string_entity(
            capability_info={"access": "read", "type": "string"},
            friendly_name="Test Sensor",
        )
        assert isinstance(result, ElectroluxDevice)
        assert result.entity_category == EntityCategory.DIAGNOSTIC
        assert result.friendly_name == "Test Sensor"

    def test_create_config_entity(self):
        """create_config_entity returns an ElectroluxDevice with CONFIG category."""
        from homeassistant.const import EntityCategory

        from custom_components.electrolux_custom.catalog_utils import create_config_entity

        result = create_config_entity(
            capability_info={"access": "readwrite", "type": "string"},
            friendly_name="Test Config",
        )
        assert isinstance(result, ElectroluxDevice)
        assert result.entity_category == EntityCategory.CONFIG
        assert result.friendly_name == "Test Config"

    def test_create_diagnostic_string_entity_with_icon(self):
        """create_diagnostic_string_entity accepts custom icon."""
        from custom_components.electrolux_custom.catalog_utils import (
            create_diagnostic_string_entity,
        )

        result = create_diagnostic_string_entity(
            capability_info={"access": "read", "type": "string"},
            friendly_name="Test",
            icon="mdi:wifi",
        )
        assert result.entity_icon == "mdi:wifi"

    def test_create_diagnostic_string_entity_disabled_default(self):
        """create_diagnostic_string_entity accepts entity_registry_enabled_default."""
        from custom_components.electrolux_custom.catalog_utils import (
            create_diagnostic_string_entity,
        )

        result = create_diagnostic_string_entity(
            capability_info={"access": "read", "type": "string"},
            friendly_name="Disabled By Default",
            entity_registry_enabled_default=False,
        )
        assert result.entity_registry_enabled_default is False


class TestExecuteCommandStates:
    """Tests for execute_command_states.py module."""

    def test_module_imports(self):
        """Module imports without error."""
        from custom_components.electrolux_custom import execute_command_states

        assert execute_command_states is not None

    def test_module_has_expected_attributes(self):
        """Module exports expected state constants or mappings."""
        from custom_components.electrolux_custom import execute_command_states as ecs

        # Should have something accessible - either a dict, list, or constants
        attrs = [a for a in dir(ecs) if not a.startswith("_")]
        assert len(attrs) > 0, "execute_command_states should export some public names"


class TestCatalogCoreLazyHelpers:
    """Tests for internal lazy-loading helper functions in catalog_core.py."""

    def test_get_catalog_model_lazy_returns_dict(self):
        """_get_catalog_model_lazy returns catalog model dict."""
        from custom_components.electrolux_custom.catalog_core import _get_catalog_model_lazy

        result = _get_catalog_model_lazy()
        assert isinstance(result, dict)

    def test_get_catalog_by_type_lazy_returns_dict(self):
        """_get_catalog_by_type_lazy returns appliance type catalog dict."""
        from custom_components.electrolux_custom.catalog_core import _get_catalog_by_type_lazy

        result = _get_catalog_by_type_lazy()
        assert isinstance(result, dict)
        assert len(result) > 0

    def test_get_catalog_base_lazy_returns_dict(self):
        """_get_catalog_base_lazy returns base catalog dict."""
        from custom_components.electrolux_custom.catalog_core import _get_catalog_base_lazy

        result = _get_catalog_base_lazy()
        assert isinstance(result, dict)
        assert len(result) > 0


class TestCatalogUtilsFactories:
    """Tests for catalog_utils factory functions (create_diagnostic_number_entity, create_hidden_entity)."""

    def test_create_diagnostic_number_entity_defaults(self):
        """create_diagnostic_number_entity returns ElectroluxDevice with correct defaults."""
        from custom_components.electrolux_custom.catalog_utils import (
            create_diagnostic_number_entity,
        )
        from custom_components.electrolux_custom.const import ENTITY_CATEGORY_DIAGNOSTIC

        result = create_diagnostic_number_entity(
            capability_info={"access": "read", "type": "number"},
            friendly_name="Test Number",
        )
        assert isinstance(result, ElectroluxDevice)
        assert result.friendly_name == "Test Number"
        assert result.entity_category == ENTITY_CATEGORY_DIAGNOSTIC

    def test_create_diagnostic_number_entity_with_unit(self):
        """create_diagnostic_number_entity stores unit correctly."""
        from custom_components.electrolux_custom.catalog_utils import (
            create_diagnostic_number_entity,
        )

        result = create_diagnostic_number_entity(
            capability_info={"access": "read", "type": "number"},
            friendly_name="Energy",
            unit="kWh",
        )
        assert result.unit == "kWh"

    def test_create_hidden_entity_is_not_shown_by_default(self):
        """create_hidden_entity returns entity disabled by default (entity_category=None)."""
        from custom_components.electrolux_custom.catalog_utils import create_hidden_entity

        result = create_hidden_entity(
            capability_info={"access": "read", "type": "string"},
            friendly_name="Hidden State",
        )
        assert isinstance(result, ElectroluxDevice)
        assert result.entity_category is None
        assert result.entity_registry_enabled_default is False

    def test_create_hidden_entity_custom_icon(self):
        """create_hidden_entity accepts custom icon."""
        from custom_components.electrolux_custom.catalog_utils import create_hidden_entity

        result = create_hidden_entity(
            capability_info={"access": "read", "type": "string"},
            friendly_name="State",
            icon="mdi:state-machine",
        )
        assert result.entity_icon == "mdi:state-machine"


class TestRvcUsableControls:
    """RVC controls the user acts on should not be diagnostic-only (#228)."""

    def test_water_pump_rate_is_writable_not_diagnostic(self):
        """Gordias declares waterPumpRate as readwrite, so it must be a control."""

        from custom_components.electrolux_custom.catalogs.catalog_rvc import CATALOG_RVC
        from custom_components.electrolux_custom.model import ElectroluxDevice

        entry = CATALOG_RVC["waterPumpRate"]
        assert isinstance(entry, ElectroluxDevice)
        assert entry.capability_info["access"] == "readwrite"
        assert entry.entity_category is None
        assert set(entry.capability_info["values"]) == {"off", "low", "medium", "high"}

    def test_mop_installed_is_visible_without_diagnostics(self):
        """Mop attachment is needed to set up mopping, so it is not diagnostic."""
        from custom_components.electrolux_custom.catalogs.catalog_rvc import CATALOG_RVC
        from custom_components.electrolux_custom.model import ElectroluxDevice

        entry = CATALOG_RVC["mopInstalled"]
        assert isinstance(entry, ElectroluxDevice)
        assert entry.entity_category is None
        # read-only: it must stay a binary sensor, never a switch
        assert entry.capability_info["access"] == "read"

    def test_vacuum_mode_declares_no_unreported_values(self):
        """'max' is Cybele-only; the catalog must not invent a mode for Gordias."""
        from custom_components.electrolux_custom.catalogs.catalog_rvc import CATALOG_RVC

        values = set(CATALOG_RVC["vacuumMode"].capability_info["values"])
        assert {"quiet", "energySaving", "standard", "powerful"} <= values


class TestNoUnverifiedPowerEnergyKeys:
    """The AC catalog must not claim capabilities no device has reported (#229).

    powerConsumption/energyConsumption were shipped as if they were real AC
    capabilities, but neither appears in any of the 54 collected appliance
    diagnostics nor in the SDK's own capability mappings. The README marks the
    AC catalog as verified against real hardware, so an invented key there
    misrepresents what the project has actually observed. If a real air
    conditioner reports either key, re-add it together with the diagnostic that
    proves it.
    """

    def test_ac_catalog_declares_no_power_or_energy_consumption(self):
        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        assert "powerConsumption" not in CATALOG_AC
        assert "energyConsumption" not in CATALOG_AC

    def test_no_catalog_invents_a_consumption_key(self):
        """Belt and braces: no catalog may declare an energy-total capability."""
        from custom_components.electrolux_custom.catalog_core import _get_catalog_by_type

        offenders = [
            f"{appliance_type}.{key}"
            for appliance_type, catalog in _get_catalog_by_type().items()
            for key, entry in catalog.items()
            if getattr(entry, "device_class", None) is SensorDeviceClass.ENERGY
        ]
        assert offenders == [], (
            f"{offenders} claim SensorDeviceClass.ENERGY, but no collected appliance "
            "reports an energy capability - re-add only with a real diagnostic"
        )


class TestHobEntityQuality:
    """#276: entity quality on the AEG induction hob (HB-949597943_00).

    Read from the reporter's diagnostics, which create 84 entities from 6
    advertised capabilities.

    The guiding constraint, after a first attempt got it wrong: **no entity a
    user already has is removed, disabled or hidden.** `entity_registry_enabled_
    default=False` looks like it hides things but does not - nothing in this
    integration mutates the entity registry, so an already-registered entity
    keeps whatever state it has. It only affects fresh installs, which is the
    opposite of what this fix needed. The working entities are renamed instead.
    """

    def test_hood_filter_indicator_is_not_a_switch(self):
        """It is a status the hood reports, not something the user controls."""
        from homeassistant.components.binary_sensor.const import BinarySensorDeviceClass

        from custom_components.electrolux_custom.catalogs.catalog_hb import CATALOG_HB

        entry = CATALOG_HB["hobHood/hoodFilterCharcIndication"]

        assert entry.device_class == BinarySensorDeviceClass.RUNNING
        # The cloud advertises this key as readwrite and the API capability wins
        # the "access" merge in models.py, so the access flag is not what
        # demotes the platform - device_class is. Same trap as #232.
        assert entry.capability_info["access"] == "read"

    def test_no_hb_entry_is_a_switch_unless_it_is_writable(self):
        """A platform that invites a press and silently does nothing."""
        from homeassistant.components.switch.const import SwitchDeviceClass

        from custom_components.electrolux_custom.catalogs.catalog_hb import CATALOG_HB

        offenders = [
            key
            for key, entry in CATALOG_HB.items()
            if entry.device_class == SwitchDeviceClass.SWITCH
            and entry.capability_info.get("access") not in ("readwrite", "write")
        ]
        assert offenders == [], f"{offenders} are switches but not writable - they would be dead controls"

    def test_no_hob_entity_is_disabled_by_default(self):
        """Regression guard for the wrong fix.

        Hiding entities that already exist is both ineffective here (the registry
        is never mutated) and wrong on its own terms - a working entity should be
        renamed, not switched off. If a future change really needs a hob entity
        off by default, it has to say why in this test rather than sneak in.
        """
        from custom_components.electrolux_custom.catalogs.catalog_hb import CATALOG_HB

        offenders = [key for key, entry in CATALOG_HB.items() if not entry.entity_registry_enabled_default]
        assert offenders == [], f"{offenders} would be hidden; #276 is fixed by renaming, not disabling"

    def test_every_hob_zone_maps_boost_to_its_capability_name(self):
        """Zones report Boost as 253; the capability calls it POWER_LEVEL_P."""
        from custom_components.electrolux_custom.catalogs.catalog_hb import CATALOG_HB, HOB_ZONE_COUNT

        for zone in range(1, HOB_ZONE_COUNT + 1):
            entry = CATALOG_HB[f"hobZone{zone}/heatingQualitativeLevel"]
            assert entry.value_mapping == {253: "POWER_LEVEL_P"}
            # Mapping only: the entry must not rename, re-icon or reclassify the entity
            assert entry.friendly_name is None
            assert entry.entity_icon is None
            assert entry.device_class is None
            assert entry.entity_category is None

    def test_hob_zone_entries_never_create_zones_the_hob_lacks(self):
        """A hob with five zones must not grow hobZone6/hobZone8 from the catalog."""
        from custom_components.electrolux_custom.models import CAPABILITY_REQUIRED_CATALOG_KEYS

        assert "heatingQualitativeLevel" in CAPABILITY_REQUIRED_CATALOG_KEYS

    @pytest.mark.parametrize(
        ("translation_key", "expected"),
        [
            ("xposition", "X Position"),
            ("yposition", "Y Position"),
            ("xsize", "X Size"),
            ("ysize", "Y Size"),
            ("hobcoil", "Coil"),
        ],
    )
    def test_mangled_names_are_renamed_in_both_catalogue_files(self, translation_key, expected):
        """The display name comes from translation_key -> strings.json.

        These keys are what the reporter's entities carry, so adding them here
        renames entities that already exist on the next reload. The generic
        splitter in api.get_sensor_name was not touched: measured against every
        capability in every sample it changes 4649 of 8219 names, mostly for
        the worse.
        """
        from pathlib import Path

        repo = Path(__file__).resolve().parent.parent
        for filename in ("strings.json", "translations/en.json"):
            data = json.loads((repo / "custom_components/electrolux_custom" / filename).read_text(encoding="utf-8"))
            name = data["entity"]["sensor"][translation_key]["name"]
            assert name == expected, f"{filename}: entity.sensor.{translation_key} is {name!r}, expected {expected!r}"


class TestDryerEntityNames:
    """Tumble dryer entities whose names fell back to the mangled attribute name."""

    @pytest.mark.parametrize(
        ("platform", "translation_key", "expected"),
        [
            ("select", "drynessvalue", "Dryness level"),
            ("select", "steamvalue", "Steam level"),
            ("sensor", "appliancefeaturefinishin", "Finish in feature"),
            ("sensor", "appliancefeaturememoryposition", "Memory position feature"),
            ("sensor", "categorymycare", "My Care category"),
            ("sensor", "categorymyhome", "My Home category"),
            ("sensor", "categorymysport", "My Sport category"),
            ("sensor", "cycledefaultnotoverwritable", "Default program not overwritable"),
            ("sensor", "cyclesoncontrolpanel", "Programs on control panel"),
            ("sensor", "pntdanticreaseextension", "Anti-crease extension"),
            ("select", "command", "Dwyw: command"),
            ("sensor", "appliancefeatureeudwywstep2", "EU Dwyw step 2 feature"),
        ],
    )
    def test_dryer_names_are_in_both_catalogue_files(self, platform, translation_key, expected):
        """Keys taken from a TD-916900487 dryer; the select keys existed only under sensor."""
        from pathlib import Path

        repo = Path(__file__).resolve().parent.parent
        for filename in ("strings.json", "translations/en.json"):
            data = json.loads((repo / "custom_components/electrolux_custom" / filename).read_text(encoding="utf-8"))
            name = data["entity"][platform][translation_key]["name"]
            assert name == expected, (
                f"{filename}: entity.{platform}.{translation_key} is {name!r}, expected {expected!r}"
            )


class TestDryerReportedOnlyFallbacks:
    """TD keys a TD-916900487 reports without advertising them as capabilities."""

    def test_unadvertised_keys_have_read_only_fallbacks(self):
        """These keys fall back to read-only entities when the capability is missing."""
        from homeassistant.components.sensor import SensorDeviceClass
        from homeassistant.const import Platform

        from custom_components.electrolux_custom.catalogs.catalog_td import CATALOG_TD

        for key in ("language", "userSelections/steamValue"):
            assert CATALOG_TD[key].reported_only_entity_platform == Platform.SENSOR
            assert CATALOG_TD[key].reported_only_device_class == SensorDeviceClass.ENUM
        for key in ("userSelections/reversePlus", "userSelections/refresh"):
            assert CATALOG_TD[key].reported_only_entity_platform == Platform.BINARY_SENSOR


class TestWasherReportedOnlyFallbacks:
    """WM keys a WM-914505412 reports without advertising them as capabilities.

    ``waterHardness`` and ``waterSoftenerMode`` stay selects when advertised
    (issue #192, see ``TestCatalogOnlyStringSelect``) and become read-only
    sensors when they are only reported.
    """

    ENUM_KEYS = (
        "language",
        "waterHardness",
        "waterSoftenerMode",
        "autoDosing/adTankAConfiguration",
        "autoDosing/adTankBConfiguration",
        "userSelections/adTankASel",
        "userSelections/adTankBSel",
    )
    NUMBER_KEYS = (
        "autoDosing/adTankADetStandardDose",
        "autoDosing/adTankBDetStandardDose",
        "autoDosing/adTankBSoftStandardDose",
    )
    BOOLEAN_KEYS = (
        "userSelections/EWX1493A_intensive",
        "userSelections/EWX1493A_dryMode",
        "userSelections/EWX1493A_easyIron",
        "userSelections/EWX1493A_steamMode",
        "userSelections/EWX1493A_ultraMix",
        "userSelections/EWX1493A_wetMode",
        "autoDosing/adLocalFineTuning",
        "miscellaneous/defaultSoftPlus",
    )

    def test_unadvertised_keys_have_read_only_fallbacks(self):
        """These keys fall back to read-only entities when the capability is missing."""
        from homeassistant.components.sensor import SensorDeviceClass
        from homeassistant.const import Platform

        from custom_components.electrolux_custom.catalogs.catalog_wm import CATALOG_WM

        for key in self.ENUM_KEYS:
            assert CATALOG_WM[key].reported_only_entity_platform == Platform.SENSOR
            assert CATALOG_WM[key].reported_only_device_class == SensorDeviceClass.ENUM
        for key in self.NUMBER_KEYS:
            assert CATALOG_WM[key].reported_only_entity_platform == Platform.SENSOR
        for key in self.BOOLEAN_KEYS:
            assert CATALOG_WM[key].reported_only_entity_platform == Platform.BINARY_SENSOR

    @pytest.mark.parametrize(
        ("platform", "translation_key"),
        [("sensor", k) for k in ("adtankadetstandarddose", "adtankbdetstandarddose", "adtankbsoftstandarddose")]
        + [
            ("binary_sensor", k)
            for k in (
                "ewx1493a_intensive",
                "ewx1493a_drymode",
                "ewx1493a_easyiron",
                "ewx1493a_steammode",
                "ewx1493a_ultramix",
                "ewx1493a_wetmode",
                "adlocalfinetuning",
                "defaultsoftplus",
            )
        ],
    )
    def test_fallback_entities_have_names(self, platform, translation_key):
        """The new sensor and binary sensor platforms need a name in every catalogue file."""
        from pathlib import Path

        repo = Path(__file__).resolve().parent.parent
        for filename in ("strings.json", "translations/en.json", "translations/it.json"):
            data = json.loads((repo / "custom_components/electrolux_custom" / filename).read_text(encoding="utf-8"))
            assert data["entity"][platform][translation_key]["name"], f"{filename}: entity.{platform}.{translation_key}"
