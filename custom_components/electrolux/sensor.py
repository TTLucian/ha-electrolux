"""Switch platform for Electrolux."""

import logging
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature, UnitOfTime, UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .cleaning_session import create_last_cleaning_sensors
from .const import SENSOR, TIME_INVALID_SENTINEL
from .entity import ElectroluxEntity
from .rvc_message import create_robot_message_sensor
from .util import get_capability, sanitize_nul_string, time_seconds_to_minutes

_LOGGER: logging.Logger = logging.getLogger(__package__)
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Configure sensor platform."""
    coordinator = entry.runtime_data
    if appliances := coordinator.data.get("appliances", None):
        for appliance_id, appliance in appliances.appliances.items():
            entities = [entity for entity in appliance.entities if entity.entity_type == SENSOR]
            # Filter out fPPN_ prefixed sensor entities when a matching non-fPPN entity
            # exists anywhere in the appliance (any platform).  fPPN keys are firmware
            # push-notification IDs, not live sensor data; the real entity (which may be
            # a binary_sensor, not a sensor) already covers the same attribute.
            all_entity_attrs = {e.entity_attr for e in appliance.entities}
            filtered: list[Any] = []
            for entity in entities:
                entity_attr_lower = entity.entity_attr.lower()
                if entity_attr_lower.startswith("fppn"):
                    base_attr = entity_attr_lower.replace("fppn_", "").replace("fppn", "").strip("_")
                    base_attrs_to_try = {base_attr}
                    for prefix_len in (2, 3, 4):
                        if len(base_attr) > prefix_len:
                            base_attrs_to_try.add(base_attr[prefix_len:])
                    has_matching_base = any(
                        other_attr.lower().replace("fppn_", "").replace("fppn", "").strip("_") in base_attrs_to_try
                        for other_attr in all_entity_attrs
                        if not other_attr.lower().startswith("fppn")
                    )
                    if has_matching_base:
                        _LOGGER.debug(
                            "Skipping duplicate fPPN sensor %s for appliance %s (base entity exists)",
                            entity.entity_attr,
                            appliance_id,
                        )
                        continue
                filtered.append(entity)
            if appliance.appliance_type == "PUREi9":
                filtered.extend(create_last_cleaning_sensors(coordinator, entry, appliance))
                filtered.append(create_robot_message_sensor(coordinator, entry, appliance))
            _LOGGER.debug(
                "Electrolux add %d SENSOR entities to registry for appliance %s",
                len(filtered),
                appliance_id,
            )
            async_add_entities(filtered)


class ElectroluxSensor(ElectroluxEntity, SensorEntity):
    @property
    def entity_domain(self) -> str:
        """Entity domain for the entry. Used for consistent entity_id."""
        return SENSOR

    @property
    def suggested_display_precision(self) -> int | None:
        """Get the display precision."""
        if self.unit == UnitOfTemperature.CELSIUS:
            return 2
        if self.unit == UnitOfTemperature.FAHRENHEIT:
            return 2
        if self.unit == UnitOfVolume.LITERS:
            return 0
        if self.unit == UnitOfTime.SECONDS:
            return 0
        return None

    @property
    def native_value(self) -> datetime | str | int | float | None:
        """Return the state of the sensor."""
        # When offline, return None to show "unknown" (avoid showing stale data)
        if self.entity_attr != "connectivityState" and not self.is_connected():
            return None

        value = self.extract_value()

        # Strip NUL (\x00) padding some appliances report in string fields
        # (e.g. SO oTA3 firmware versions) before any further processing.
        if isinstance(value, str):
            value = sanitize_nul_string(value)

        # RVC: PUREi9 reports batteryStatus as a step (1-6), not a percentage.
        # Scale it to 0-100 % the same way the vacuum entity's battery_level does.
        if self.entity_attr == "batteryStatus":
            return self._battery_percentage(value)

        # RVC: wear counters (m² since the part was replaced) as remaining life in %
        lifetime = getattr(self.catalog_entry, "lifetime_sqm", None) if self.catalog_entry else None
        if isinstance(lifetime, (int, float)) and not isinstance(lifetime, bool) and lifetime > 0:
            return self._remaining_life(value, float(lifetime))

        # Translated enum states (RVC robotStatus / dustbinStatus)
        if (states := self._translated_states) is not None:
            if value is None or isinstance(value, bool):
                return None
            return states.get(str(value).lower())

        # RVC (#130): reduce the persistent-map zone list to a count
        if self.json_path == "mapData/mapMatch/zones":
            return len(value) if isinstance(value, list) and value else None

        # RVC (#130): summarise cleaning-session zone statuses as "<finished>/<total> finished"
        if self.json_path == "cleaningSession/zoneStatus":
            if not isinstance(value, list) or not value:
                return None
            finished = sum(1 for zone in value if isinstance(zone, dict) and zone.get("status") == "finished")
            return f"{finished}/{len(value)} finished"

        # Special handling for load weight sensors: filter out error/sentinel codes.
        # 65535 (0xFFFF) = "not measured", 65408-65532 = error/status codes.
        # The nominal load weights use the same sentinel when no program is
        # selected (a TD dryer reports dryingNominalLoadWeight 65535 while idle).
        if self.entity_attr in (
            "fcOptisenseLoadWeight",
            "measuredLoadWeight",
            "dryingNominalLoadWeight",
            "washingNominalLoadWeight",
        ):
            if value is not None and isinstance(value, (int, float)):
                if value >= 65408:
                    _LOGGER.debug(
                        "Load weight sensor %s has error/status code: %s (hiding value)",
                        self.entity_attr,
                        value,
                    )
                    return None
            elif isinstance(value, str) and value in [
                "NOT_AVAILABLE",
                "OVERLOAD",
            ]:
                return None

        # autoLocalTimeOffset reports the int32 minimum (-2147483648) when the
        # appliance has no automatic local time offset: hide it instead of
        # showing a -68 year offset.
        if self.entity_attr.split("/")[-1] == "autoLocalTimeOffset" and value == -2147483648:
            return None

        # Special handling for timeToEnd sensors: return seconds for countdown display
        if self.entity_attr == "timeToEnd" or self.entity_attr.endswith("TimeToEnd"):
            if value is None or not isinstance(value, (int, float)):
                return None
            if value == TIME_INVALID_SENTINEL or value <= 0:
                return None

            # Get and normalize appliance state immediately to handle spaced variations (e.g., "End Of Cycle")
            appliance_state = self.reported_state.get("applianceState")
            if isinstance(appliance_state, str):
                if appliance_state.lower().replace(" ", "") == "endofcycle":
                    appliance_state = "END_OF_CYCLE"
                else:
                    appliance_state = appliance_state.upper()

            # Primary active states where countdown is always valid
            if appliance_state in ["RUNNING", "PAUSED", "DELAYED_START"]:
                # Return raw seconds for DURATION display (shows as "Xh Ym")
                return int(value)

            # READY_TO_START: valid if delayed start is configured (timeToEnd > 0 already checked)
            if appliance_state == "READY_TO_START":
                return int(value)

            # END_OF_CYCLE: only show countdown if there's still active work (anti-crease, cooling, etc.)
            if appliance_state == "END_OF_CYCLE":
                cycle_phase = self.reported_state.get("cyclePhase")
                # Active phases that continue after main cycle: ANTICREASE, COOL, SPIN
                # Do NOT show for: UNAVAILABLE, CYCLE_PHASE_HIDDEN, or None (truly finished)
                if cycle_phase in ["ANTICREASE", "COOL", "SPIN"]:
                    return int(value)

            # All other states (IDLE, OFF, STOPPED, ALARM) - don't show countdown
            return None

        # startTime: -1 means "not set" (a washer reports it when no delayed start is chosen).
        if self.entity_attr == "startTime":
            if value is None or not isinstance(value, (int, float)):
                return None
            if value == TIME_INVALID_SENTINEL or value < 0:
                return None
            return value

        # Special handling for runningTime: elapsed time sensor (counts up from start)
        if self.entity_attr == "runningTime":
            if value is None or not isinstance(value, (int, float)):
                return None
            if value == TIME_INVALID_SENTINEL:  # Invalid/not set
                return None

            # Check if appliance is in a state where elapsed time is relevant
            # Only show elapsed time when RUNNING or PAUSED
            appliance_state = self.reported_state.get("applianceState")
            if isinstance(appliance_state, str):
                appliance_state = appliance_state.upper().replace(" ", "_")

            if appliance_state not in ["RUNNING", "PAUSED"]:
                # Appliance is stopped/idle/off - don't show elapsed time
                return None

            # Allow 0 (just started) and return seconds for duration display
            return value if value >= 0 else None

        # Special handling for sensors that should get live data instead of constants
        if self.entity_key in [
            "watertankempty",  # waterTankEmpty - live steam tank status
            "display_food_probe_temperature_c",
        ]:
            if self.entity_key == "watertankempty":
                live_value = self.reported_state.get("waterTankEmpty")
                if live_value is not None:
                    if get_capability(self.capability, "type") == "boolean":
                        value = live_value != "STEAM_TANK_FULL"
                    else:
                        value = str(live_value)
            elif self.entity_key == "display_food_probe_temperature_c":
                live_value = self.reported_state.get("targetFoodProbeTemperatureC")
                if live_value is not None:
                    value = live_value
        elif get_capability(self.capability, "access") == "constant":
            default_value = get_capability(self.capability, "default")
            if default_value is not None and not isinstance(default_value, dict):
                value = default_value

        # Use default value if no value is available from API
        if value is None:
            default_value = get_capability(self.capability, "default")
            if default_value is not None and not isinstance(default_value, dict):
                value = default_value

        if self.entity_attr == "alerts":
            if isinstance(value, list):
                value = len(value)
            else:
                value = 0
        elif value is not None and self.unit == UnitOfTime.MINUTES:
            if isinstance(value, (int, float)):
                if value == TIME_INVALID_SENTINEL or value == 0:
                    return None
                converted = time_seconds_to_minutes(value)
                if converted is None:
                    _LOGGER.error("Unexpected None from time_seconds_to_minutes for %s", value)
                    return None
                value = float(converted)
            else:
                _LOGGER.warning("Unexpected non-numeric value for time unit: %s", value)

        if self.catalog_entry and self.catalog_entry.value_mapping:
            mapping = self.catalog_entry.value_mapping
            _LOGGER.debug("Mapping %s: %s to %s", self.json_path, value, mapping)
            if value in mapping:
                value = mapping.get(value, value)
            elif not isinstance(value, bool) and str(value) in mapping:
                # PUREi9 reports robotStatus as an int while the catalog keys are strings
                value = mapping[str(value)]

        if isinstance(value, str):
            # Normalization fix for issue #55: Convert spaced variations like "End Of Cycle"
            # into unified snake_case format ("End_Of_Cycle") before processing spaces/titles.
            if value.lower().replace(" ", "") == "endofcycle":
                value = "END_OF_CYCLE"

            # applianceType and capabilityHash are identifiers: title-casing turns "WM"
            # into "Wm" and mangles the hex digits of a hash.
            if self.entity_source != "applianceInfo":
                if "_" in value:
                    value = value.replace("_", " ")
                value = value.title()

        if value is None:
            return None

        # Ensure return type is str | int | float | None
        if not isinstance(value, (str, int, float)):
            value = str(value)

        return value

    def _battery_percentage(self, value: Any) -> int | None:
        """Convert a ranged batteryStatus value to a 0-100 percentage."""
        if value is None or isinstance(value, bool):
            return None
        try:
            battery_value = float(value)
        except TypeError, ValueError:
            return None

        try:
            battery_min = float(self.capability["min"])
            battery_max = float(self.capability["max"])
        except KeyError, TypeError, ValueError:
            return round(battery_value)

        # Already a percentage (e.g. 700 series), or a value outside the declared
        # step range: report it unchanged rather than clamping it to 100 %.
        if battery_max <= battery_min or (battery_max == 100 and battery_min in (0, 1)) or battery_value > battery_max:
            return round(battery_value)

        battery_value = max(battery_min, battery_value)
        percentage = (battery_value - battery_min) / (battery_max - battery_min) * 100
        return round(max(0.0, min(100.0, percentage)))

    @staticmethod
    def _remaining_life(value: Any, lifetime: float) -> int | None:
        """Return the remaining life in % for a wear counter in m² (rounded, as wellbeing does)."""
        if value is None or isinstance(value, bool):
            return None
        try:
            used = float(value)
        except TypeError, ValueError:
            return None
        if used < 0:
            return None
        return max(0, round(100 - used / lifetime * 100))

    @property
    def _translated_states(self) -> dict[str, str] | None:
        states = getattr(self.catalog_entry, "translated_states", None) if self.catalog_entry else None
        return states if isinstance(states, dict) and states else None

    @property
    def options(self) -> list[str] | None:
        """Return the state keys of a translated enum sensor."""
        if (states := self._translated_states) is not None:
            return list(dict.fromkeys(states.values()))
        return None

    @property
    def state_class(self) -> SensorStateClass | None:
        """Return the state class of the sensor."""
        return self._state_class

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return unit of measurement."""
        return self.unit

    @property
    def suggested_unit_of_measurement(self) -> str | None:
        """Return suggested unit of measurement.

        Catalog entries can override via ``suggested_unit``.  For duration sensors
        that report in seconds, suggest minutes so that e.g. 8820 s displays as
        147 min by default (users can still change in the HA UI).
        """
        if self.catalog_entry and self.catalog_entry.suggested_unit:
            return self.catalog_entry.suggested_unit
        if self.device_class == SensorDeviceClass.DURATION and self.unit == UnitOfTime.SECONDS:
            return UnitOfTime.MINUTES
        return self.unit

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the state attributes of the sensor."""
        # RVC (#130): expose per-zone status detail
        if self.json_path == "cleaningSession/zoneStatus":
            value = self.extract_value()
            if isinstance(value, list):
                return {zone["id"]: zone.get("status") for zone in value if isinstance(zone, dict) and "id" in zone}
            return {}
        if self.entity_attr == "alerts":
            # Attribute values are mixed: OFF/severity-status strings per
            # capability alert type, plus the structured active_alerts list.
            alert_types: dict[str, Any] = {key: "OFF" for key in self.capability.get("values", {})}
            active_alerts: list[dict[str, Any]] = []
            if current_alerts := self.extract_value():
                if isinstance(current_alerts, list):
                    for alert in current_alerts:
                        if isinstance(alert, dict):
                            name = alert.get("code", "Unknown")
                            severity = alert.get("severity", "Alert")
                            status = alert.get("acknowledgeStatus", "")
                            alert_types[name] = f"{severity}-{status}"
                            active_alerts.append(
                                {
                                    "code": name,
                                    "severity": severity,
                                    "acknowledge_status": status,
                                    "appliance_code": alert.get("applianceCode"),
                                }
                            )
            alert_types["active_alerts"] = active_alerts
            return alert_types
        return {}
