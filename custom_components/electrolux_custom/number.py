"""Number platform for Electrolux."""

import logging
from typing import Any, cast

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    DEFAULT_NUMBER_MAX,
    DEFAULT_NUMBER_MIN,
    DEFAULT_NUMBER_STEP,
    DOMAIN,
    FOOD_PROBE_STATE_NOT_INSERTED,
    LEGACY_AC_TEMPERATURE_APPLIANCE_TYPES,
    NUMBER,
    NUMBER_MODE_SLIDER_MAX_STEPS,
    TEMP_OVEN_MAX_C,
    TEMP_OVEN_MAX_F,
    TEMP_OVEN_MIN_C,
    TEMP_OVEN_STEP,
    TEMP_PROBE_MAX_C,
    TEMP_PROBE_MAX_F,
    TEMPERATURE_UNIT_PAIR_APPLIANCE_TYPES,
    TEMPERATURE_UNIT_PAIRS,
    TIME_INVALID_OR_NOT_SET,
    TIME_INVALID_SENTINEL,
)
from .coordinator import ElectroluxCoordinator
from .discovery import async_setup_appliance_entities
from .entity import ElectroluxEntity
from .util import (
    AuthenticationError,
    ElectroluxApiClient,
    celsius_to_fahrenheit,
    execute_command_with_error_handling,
    fahrenheit_to_celsius,
    format_command_for_appliance,
    time_minutes_to_seconds,
    time_seconds_to_minutes,
)

_LOGGER: logging.Logger = logging.getLogger(__package__)
PARALLEL_UPDATES = 0

# AC target-temperature attributes that share the off-state HTTP 500 contract
# with the climate entity — set-value while applianceState=Off is rejected by
# the Electrolux cloud.
_AC_TEMPERATURE_ATTRS: frozenset[str] = frozenset({"targetTemperatureC", "targetTemperatureF"})


def _get_capability_constraint(capability: dict, key: str) -> float | None:
    """Extract min/max/step from a capability dict, supporting standard and DAM range formats.

    Standard format (legacy appliances): {"min": 16, "max": 32, "step": 1}
    DAM single-range format: {"range": [min, max, step]}
    DAM multi-range format: {"ranges": [[min, max, step], [min2, max2, step2], ...]}
      - "min": smallest min across all ranges
      - "max": largest max across all ranges
      - "step": smallest non-zero step across all ranges

    Args:
        capability: The capability dict from the API/catalog.
        key: One of "min", "max", or "step".

    Returns:
        The numeric constraint value, or None if not available.
    """
    # Standard format takes precedence (also used by catalog overrides)
    val = capability.get(key)
    if val is not None:
        return float(val)

    index = {"min": 0, "max": 1, "step": 2}.get(key)
    if index is None:
        return None

    # DAM single-range format: range: [min, max, step]
    range_arr = capability.get("range")
    if isinstance(range_arr, list) and len(range_arr) > index:
        raw = range_arr[index]
        if raw is not None:
            return float(raw)

    # DAM multi-range format: ranges: [[min, max, step], ...]
    ranges = capability.get("ranges")
    if isinstance(ranges, list) and ranges:
        valid = [r for r in ranges if isinstance(r, list) and len(r) > index]
        if valid:
            if key == "min":
                return float(min(r[0] for r in valid))
            elif key == "max":
                vals = [r[1] for r in valid if len(r) > 1]
                return float(max(vals)) if vals else None
            elif key == "step":
                steps = [r[2] for r in valid if len(r) > 2 and r[2] > 0]
                return float(min(steps)) if steps else None

    return None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Configure number platform."""

    def _build_entities(appliance: Any) -> list[Any]:
        entities = [entity for entity in appliance.entities if entity.entity_type == NUMBER]
        _LOGGER.debug(
            "Electrolux add %d NUMBER entities to registry for appliance %s",
            len(entities),
            appliance.pnc_id,
        )
        return entities

    async_setup_appliance_entities(hass, entry, async_add_entities, _build_entities, add_empty_initial=True)


class ElectroluxNumber(ElectroluxEntity, NumberEntity):
    """Electrolux number class.

    TIME ENTITY HANDLING:
    - The Electrolux API works exclusively in SECONDS for all time-based values
    - For user-friendliness, this integration displays and accepts time in MINUTES
    - Conversion happens automatically in two places:
      1. native_value: Converts API response (seconds) → UI display (minutes)
      2. async_set_native_value: Converts UI input (minutes) → API command (seconds)
    - All time entities are identified by their unit (UnitOfTime) rather than hardcoded names
    - This ensures consistent conversion for all current and future time-based entities
    """

    @property
    def entity_domain(self) -> str:
        """Entity domain for the entry. Used for consistent entity_id."""
        return NUMBER

    def _is_temperature_attr(self, attr: str) -> bool:
        """Return whether this cooking control participates in C/F routing."""
        if attr not in TEMPERATURE_UNIT_PAIRS:
            return False
        appliance_type = str(getattr(self.get_appliance, "appliance_type", "")).casefold()
        return appliance_type in TEMPERATURE_UNIT_PAIR_APPLIANCE_TYPES

    def _is_legacy_ac_fahrenheit_control(self) -> bool:
        """Return whether the pre-existing AC F-to-C compatibility applies."""
        appliance_type = str(getattr(self.get_appliance, "appliance_type", "")).casefold()
        return self.entity_attr == "targetTemperatureF" and appliance_type in LEGACY_AC_TEMPERATURE_APPLIANCE_TYPES

    def _legacy_ac_fahrenheit_follows_celsius(self) -> bool:
        """Return whether an AC F control mirrors a C-only or C-reported setpoint."""
        if not self._is_legacy_ac_fahrenheit_control():
            return False

        c_value = self.reported_state.get("targetTemperatureC")
        f_value = self.reported_state.get("targetTemperatureF")
        if not self._temperature_capabilities_known():
            return c_value is not None and f_value is None

        c_capability = self._live_temperature_capability("targetTemperatureC")
        f_capability = self._live_temperature_capability("targetTemperatureF")
        c_writable = isinstance(c_capability, dict) and c_capability.get("access") in {
            "readwrite",
            "write",
        }
        f_writable = isinstance(f_capability, dict) and f_capability.get("access") in {
            "readwrite",
            "write",
        }
        return c_writable and (not f_writable or f_value is None)

    def _legacy_ac_celsius_command_capability(self) -> dict[str, Any] | None:
        """Return the C capability used by a legacy AC F compatibility control."""
        if not self._legacy_ac_fahrenheit_follows_celsius():
            return None
        capability = self._live_temperature_capability("targetTemperatureC")
        if isinstance(capability, dict):
            return capability
        if not self._temperature_capabilities_known():
            fallback = dict(self.capability)
            for key in ("min", "max", "step", "default"):
                fallback.pop(key, None)
            return fallback
        return None

    def _is_ac_target_temperature_control(self) -> bool:
        """Return whether this is an AC target-temperature number control."""
        appliance_type = str(getattr(self.get_appliance, "appliance_type", "")).casefold()
        return self.entity_attr in _AC_TEMPERATURE_ATTRS and (
            appliance_type in LEGACY_AC_TEMPERATURE_APPLIANCE_TYPES or appliance_type == "dam_ac"
        )

    def _temperature_path(self, attr: str) -> str:
        """Return the root or compartment-scoped capability/state path."""
        return f"{self.entity_source}/{attr}" if self.entity_source else attr

    def _food_probe_insertion_state(self) -> Any:
        """Return the insertion state from this control's appliance scope."""
        state = self.get_state_attr(self._temperature_path("foodProbeInsertionState"))
        if state is not None:
            return state
        return self.reported_state.get("foodProbeInsertionState")

    def _live_temperature_capability(self, attr: str) -> dict[str, Any] | None:
        """Return one live advertised capability, never the catalog fallback."""
        try:
            appliance = self.get_appliance
            data = getattr(appliance, "data", None)
            if data is None:
                return None
            capabilities = getattr(data, "capabilities", None)
            if not isinstance(capabilities, dict):
                return None
            capability = data.get_capability(self._temperature_path(attr))
        except AttributeError, KeyError, TypeError:
            return None
        return capability if isinstance(capability, dict) else None

    def _canonical_temperature_attr(self) -> str | None:
        """Return the command/read unit the appliance actually uses."""
        if not self._is_temperature_attr(self.entity_attr):
            return None

        counterpart = TEMPERATURE_UNIT_PAIRS[self.entity_attr]
        own_capability = self._live_temperature_capability(self.entity_attr)
        counterpart_capability = self._live_temperature_capability(counterpart)
        capabilities_known = own_capability is not None or counterpart_capability is not None

        representation = self.reported_state.get("temperatureRepresentation")
        normalized = str(representation).casefold() if representation is not None else ""
        if "celsius" in normalized or normalized == "c":
            celsius_attr = self.entity_attr if self.entity_attr.endswith("C") else counterpart
            if self._live_temperature_capability(celsius_attr) is not None:
                return celsius_attr
        if "fahrenheit" in normalized or normalized == "f":
            fahrenheit_attr = self.entity_attr if self.entity_attr.endswith("F") else counterpart
            if self._live_temperature_capability(fahrenheit_attr) is not None:
                return fahrenheit_attr

        if capabilities_known:
            if own_capability is not None and counterpart_capability is None:
                return self.entity_attr
            if counterpart_capability is not None and own_capability is None:
                return counterpart

        own_value = self.get_state_attr(self._temperature_path(self.entity_attr))
        counterpart_value = self.get_state_attr(self._temperature_path(counterpart))
        if own_value is not None and counterpart_value is None:
            return self.entity_attr
        if counterpart_value is not None and own_value is None:
            return counterpart
        if own_capability is not None:
            return self.entity_attr
        if counterpart_capability is not None:
            return counterpart

        # Some partial/test payloads omit the top-level capability but still
        # expose unit-specific program constraints. Use that as the final
        # evidence signal without trusting a mirrored reported field.
        own_program = any(
            self._get_program_constraint_for_attr(self.entity_attr, key) is not None
            for key in ("min", "max", "step", "default")
        )
        counterpart_program = any(
            self._get_program_constraint_for_attr(counterpart, key) is not None
            for key in ("min", "max", "step", "default")
        )
        if own_program and not counterpart_program:
            return self.entity_attr
        if counterpart_program and not own_program:
            return counterpart
        return None

    def _temperature_command_route(self) -> tuple[str, dict[str, Any]] | None:
        """Return the advertised command attribute and capability for one unit pair."""
        if not self._is_temperature_attr(self.entity_attr):
            return None

        canonical_attr = self._canonical_temperature_attr()
        if canonical_attr is None:
            if not self._temperature_capabilities_known():
                if self.capability.get("access", "readwrite") in {"readwrite", "write"}:
                    return self.entity_attr, dict(self.capability)
            return None
        capability = self._live_temperature_capability(canonical_attr)
        if not isinstance(capability, dict):
            if self._temperature_capabilities_known():
                return None
            capability = dict(self.capability)
            if canonical_attr != self.entity_attr:
                for key in ("min", "max", "step", "default"):
                    capability.pop(key, None)
        if capability.get("access") not in {"readwrite", "write"}:
            if not self._temperature_capabilities_known() and "access" not in capability:
                return canonical_attr, capability
            return None
        return canonical_attr, capability

    @staticmethod
    def _convert_temperature_value(
        value: Any,
        source_attr: str,
        target_attr: str,
        *,
        step: bool = False,
    ) -> Any:
        """Convert a numeric temperature value or step between API unit attributes."""
        if source_attr == target_attr:
            return value
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return value
        if source_attr.endswith("C") and target_attr.endswith("F"):
            if step:
                return round(float(value) * 9 / 5, 2)
            return celsius_to_fahrenheit(float(value))
        if source_attr.endswith("F") and target_attr.endswith("C"):
            if step:
                return round(float(value) * 5 / 9, 2)
            return fahrenheit_to_celsius(float(value))
        return value

    def _temperature_command_capability(self, canonical_attr: str, capability: dict[str, Any]) -> dict[str, Any]:
        """Add live program constraints needed to format a converted command."""
        command_capability = dict(capability)
        for key in ("min", "max", "step", "default"):
            if command_capability.get(key) is None:
                value = self._get_program_constraint_for_attr(canonical_attr, key)
                if value is not None:
                    command_capability[key] = value
        return command_capability

    def _temperature_command_payload(self, attr: str, value: Any) -> dict[str, Any]:
        """Build one correctly scoped temperature command inner payload."""
        inner = {attr: value}
        if self.entity_source:
            return {self.entity_source: inner}
        return inner

    def _temperature_capabilities_known(self) -> bool:
        """Return whether the appliance capability inventory is currently usable."""
        try:
            return isinstance(getattr(self.get_appliance.data, "capabilities", None), dict)
        except AttributeError, KeyError, TypeError:
            return False

    def _get_program_constraint(self, key: str) -> int | float | str | bool | None:
        """Return a constraint in this control's displayed temperature unit."""
        if key in self._constraints_cache:
            return self._constraints_cache[key]

        counterpart = TEMPERATURE_UNIT_PAIRS.get(self.entity_attr)
        if counterpart is None:
            return super()._get_program_constraint(key)

        canonical_attr = self._canonical_temperature_attr()
        if canonical_attr is None:
            return super()._get_program_constraint(key)

        value = self._get_program_constraint_for_attr(canonical_attr, key)
        if value is None and canonical_attr == self.entity_attr:
            self._constraints_cache[key] = None
            return None
        converted = self._convert_temperature_value(
            value,
            canonical_attr,
            self.entity_attr,
            step=key == "step",
        )
        self._constraints_cache[key] = converted
        return converted

    @property
    def mode(self) -> NumberMode:
        """Return the mode for the number entity.

        BOX mode: Best for large ranges where typing is faster (e.g., 1-1440 minutes)
        SLIDER mode: Best for small ranges with visual feedback (e.g., 30-230°C in 5° steps)

        Decision is based on number of possible values:
        - Few values (≤50 steps): SLIDER provides good visual feedback
        - Many values (>50 steps): BOX allows direct input, faster than sliding
        """
        # Calculate the number of possible values based on min/max/step
        min_val = self.native_min_value
        max_val = self.native_max_value
        step_val = self.native_step

        # Safety checks
        if min_val is None or max_val is None or step_val is None or step_val == 0:
            # Default to slider if we can't determine range
            return NumberMode.SLIDER

        # Calculate number of steps: (max - min) / step + 1
        num_steps = ((max_val - min_val) / step_val) + 1

        # Use SLIDER for reasonable number of steps (≤NUMBER_MODE_SLIDER_MAX_STEPS provides good UX)
        # Examples with SLIDER:
        #   - antiCreaseValue: 4 steps (30/60/90/120) → intuitive selection
        #   - dryingTime: 31 steps (0-300 min, 10 min step) → manageable
        #   - oven temp: ~41 steps (30-230°C, 5° step) → natural for temperature
        #   - food probe: 70 steps (30-99°C, 1° step) → natural for temperature
        #   - stopTime: 25 steps (0-24 hours, 1 hour step) → easy to slide
        # Examples with BOX:
        #   - targetDuration: 1440 steps (0-1439 min, 1 min step) → typing is faster
        #   - startTime: 1440 steps (0-1439 min, 1 min step) → typing is faster
        if num_steps <= NUMBER_MODE_SLIDER_MAX_STEPS:
            return NumberMode.SLIDER

        # Use BOX for large ranges where typing is more efficient
        return NumberMode.BOX

    @property
    def device_class(self) -> NumberDeviceClass | None:
        """Return the device class for the number entity."""
        # For NUMBER entities, we should only return NumberDeviceClass values
        # The catalog might have SensorDeviceClass for temperature entities, but
        # since they're NUMBER entities, we need to map them appropriately
        if self._catalog_entry and hasattr(self._catalog_entry, "device_class"):
            catalog_device_class = self._catalog_entry.device_class
            # Map temperature sensor device classes to number device classes
            if catalog_device_class == "temperature":  # Handle string values
                return NumberDeviceClass.TEMPERATURE
            # Only return NumberDeviceClass values for NUMBER entities
            if isinstance(catalog_device_class, NumberDeviceClass):
                return catalog_device_class

        # For entities without proper catalog device_class, check the base device_class
        # but only return NumberDeviceClass values
        base_device_class = self._device_class
        if isinstance(base_device_class, NumberDeviceClass):
            return base_device_class
        # Handle string values for backward compatibility
        if base_device_class == "temperature":
            return NumberDeviceClass.TEMPERATURE

        # Check capability type for automatic device class mapping
        capability_type = self.capability.get("type")
        if capability_type == "temperature":
            return NumberDeviceClass.TEMPERATURE

        # Default to None if no valid NumberDeviceClass is found
        return None

    @property
    def native_value(self) -> float | None:
        """Return the value reported by the number."""
        # When offline, return None to show "unknown" (avoid showing stale data)
        if self.entity_attr != "connectivityState" and not self.is_connected():
            return None

        # If entity is locked, return the locked value
        if self._is_locked_by_program():
            locked_value = self._get_locked_value()
            # For time entities, convert locked value
            if self.unit == UnitOfTime.SECONDS:
                locked_value = time_seconds_to_minutes(locked_value) or 0
            return locked_value

        if self._legacy_ac_fahrenheit_follows_celsius():
            c_value = self.reported_state.get("targetTemperatureC")
            if c_value is not None:
                try:
                    derived = celsius_to_fahrenheit(float(c_value))
                except TypeError, ValueError:
                    derived = None
                if derived is not None:
                    return derived

        canonical_attr = self._canonical_temperature_attr()
        if canonical_attr is None:
            value = self.extract_value()
        else:
            canonical_value = self.get_state_attr(self._temperature_path(canonical_attr))
            if canonical_value is None:
                value = None
            else:
                value = self._convert_temperature_value(
                    canonical_value,
                    canonical_attr,
                    self.entity_attr,
                )

        # startTime/stopTime report -1 when no delayed start/finish is set: show "unknown"
        # instead of a 0 min slider that looks like an active setting.
        if self.entity_attr in ("startTime", "stopTime") and value == TIME_INVALID_SENTINEL:
            return None

        if value is None:
            # First try program-specific default for temperature controls
            if self.entity_attr in [
                "targetTemperatureC",
                "targetTemperatureF",
                "targetFoodProbeTemperatureC",
                "targetFoodProbeTemperatureF",
            ]:
                program_default = self._get_program_constraint("default")
                if program_default is not None:
                    value = program_default
                    _LOGGER.debug("Using program default for %s: %s", self.entity_attr, value)
                elif canonical_attr is not None:
                    canonical_capability = self._live_temperature_capability(canonical_attr)
                    canonical_default = (
                        canonical_capability.get("default") if isinstance(canonical_capability, dict) else None
                    )
                    if canonical_default is not None:
                        value = self._convert_temperature_value(
                            canonical_default,
                            canonical_attr,
                            self.entity_attr,
                        )
                elif self.entity_attr in ["targetTemperatureC", "targetTemperatureF"]:
                    value = self.capability.get("default", 0.0)
            # Fall back to base capability default
            if value is None:
                value = self.capability.get("default", None)
                if value == TIME_INVALID_OR_NOT_SET:
                    value = self.capability.get("min", None)
                if value is None and self.entity_attr == "targetDuration":
                    value = 0
        if value is None:
            return None

        # Ensure value is numeric before performing numeric operations
        if not isinstance(value, (int, float)):
            _LOGGER.warning(
                "Electrolux entity %s received non-numeric value: %s (type: %s)",
                self.entity_attr,
                value,
                type(value).__name__,
            )
            return None

        if isinstance(self.unit, UnitOfTemperature):
            value = round(value, 2)

        # Convert to native units (minutes for time entities)
        if self.unit == UnitOfTime.SECONDS:
            # Convert seconds from API to minutes for UI
            value = time_seconds_to_minutes(value) or 0

        # Clamp value to current program-specific min/max range
        min_val = self.native_min_value
        max_val = self.native_max_value
        if min_val is not None and value < min_val:
            value = min_val
        if max_val is not None and value > max_val:
            value = max_val

        return value

    @property
    def native_max_value(self) -> float:
        """Return max value: Catalog (Seconds) -> Program -> Appliance API, converted to minutes for UI."""
        return self._get_converted_constraint("max")

    @property
    def native_min_value(self) -> float:
        """Return min value: Catalog (Seconds) -> Program -> Appliance API, converted to minutes for UI."""
        return self._get_converted_constraint("min")

    @property
    def native_step(self) -> float:
        """Return step value: Catalog (Seconds) -> Program -> Safe Default, converted to minutes for UI."""
        return self._get_converted_constraint("step")

    def _is_locked_by_program(self) -> bool:
        """Check if this number entity is locked by the current program.

        A number entity is considered locked when:
        - Program has min=max (e.g., DEFROST with targetTemperatureC: min=40, max=40)
        - Program has step=0 (indicating no adjustment allowed)
        - Program doesn't include this entity in its capabilities (not supported)

        Configuration entities (EntityCategory.CONFIG) are NEVER locked - they're appliance
        settings that persist across programs and don't depend on cycle state.

        Returns:
            bool: True if entity should be locked (read-only), False if adjustable
        """
        # A reported C/F field without either live command capability is a
        # mirrored display value, not a writable control.
        if (
            self._is_temperature_attr(self.entity_attr)
            and self._temperature_capabilities_known()
            and self._temperature_command_route() is None
        ):
            return True

        # Configuration entities are never locked by program state
        # These are appliance settings (rinseAidLevel, waterHardness, etc.) that should
        # always be accessible regardless of what program is running or if appliance is OFF
        if self._entity_category == EntityCategory.CONFIG:
            return False

        # Program and global duration/time entities are never locked
        if self.entity_attr in ["program", "targetDuration", "startTime", "stopTime"]:
            return False

        # Food probe temperature locked when probe not inserted
        if self.entity_attr in {
            "targetFoodProbeTemperatureC",
            "targetFoodProbeTemperatureF",
        }:
            food_probe_state = self._food_probe_insertion_state()
            if food_probe_state == FOOD_PROBE_STATE_NOT_INSERTED:
                return True

        # Get program-specific constraints
        program_min = self._get_program_constraint("min")
        program_max = self._get_program_constraint("max")
        program_step = self._get_program_constraint("step")

        # Check if entity is not in program capabilities at all
        if not self._is_supported_by_program():
            return True

        # Check for locked range (min=max)
        if program_min is not None and program_max is not None:
            if program_min == program_max:
                return True

        # Check for zero step (no adjustment)
        return bool(program_step is not None and program_step == 0)

    def _get_locked_value(self) -> float:
        """Get the locked value for this entity when it's locked by the program.

        Priority order:
        1. Program-specific default value
        2. Program-specific min value (when min=max)
        3. Global capability default
        4. Global capability min
        5. 0.0 as last resort

        Returns:
            float: The value to lock the entity at
        """
        # Try program default first
        program_default = self._get_program_constraint("default")
        if program_default is not None and isinstance(program_default, (int, float)):
            return float(program_default)

        # Try program min (useful when min=max)
        program_min = self._get_program_constraint("min")
        if program_min is not None and isinstance(program_min, (int, float)):
            return float(program_min)

        # For a companion unit, use the advertised canonical capability.
        route = self._temperature_command_route()
        if route is not None:
            canonical_attr, capability = route
            canonical_default = capability.get("default")
            if isinstance(canonical_default, (int, float)):
                converted = self._convert_temperature_value(
                    canonical_default,
                    canonical_attr,
                    self.entity_attr,
                )
                if isinstance(converted, (int, float)):
                    return float(converted)
            canonical_min = _get_capability_constraint(capability, "min")
            if isinstance(canonical_min, (int, float)):
                converted = self._convert_temperature_value(
                    canonical_min,
                    canonical_attr,
                    self.entity_attr,
                )
                if isinstance(converted, (int, float)):
                    return float(converted)

        # Fall back to global capability default
        global_default = self.capability.get("default")
        if global_default is not None and isinstance(global_default, (int, float)):
            return float(global_default)

        # Fall back to global capability min (also handles DAM range format)
        global_min = _get_capability_constraint(self.capability, "min")
        if global_min is not None and isinstance(global_min, (int, float)):
            return float(global_min)

        # Last resort: 0.0
        return 0.0

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the unit of measurement, converting seconds to minutes for time entities."""
        if self.unit == UnitOfTime.SECONDS:
            return UnitOfTime.MINUTES  # Show 'min' instead of 's' for time entities
        return self.unit

    def _get_converted_constraint(self, key: str) -> float:
        """Get a constraint value (min/max/step) with proper time conversion.

        This method implements a hierarchical fallback system for constraint values:
        1. Check if entity is locked (min=max or step=0) -> return locked value for all constraints
        2. Catalog definitions (source of truth for entity-specific constraints)
        3. Program-specific API constraints (dynamic based on current program)
        4. Base capability constraints (fallback to entity definition)

        For time-based entities, values are converted from seconds (API) to minutes (UI).
        Special handling ensures temperature controls remain available but locked when
        not supported by the current program.

        Args:
            key: The constraint type ("min", "max", or "step")

        Returns:
            float: The converted constraint value suitable for UI display
        """
        # If entity is locked, return the locked value for both min and max
        # This makes min=max, which causes the UI to grey out the control (standard HA pattern)
        # While this prevents showing custom error messages, it provides clear visual feedback
        # that the control is read-only and prevents confusing "adjustable but blocked" UX
        # _is_disabled_by_trigger covers dynamic trigger-based locks (e.g. Fanspeed in Auto/Quiet
        # mode on air purifiers) — these follow the same greyed-out pattern as program locks.
        if (self._is_locked_by_program() or self._is_disabled_by_trigger()) and key != "step":
            locked_value = self._get_locked_value()
            # For time entities, convert locked value if needed
            if self.unit == UnitOfTime.SECONDS:
                locked_value = time_seconds_to_minutes(locked_value) or 0
            return float(locked_value)

        canonical_attr = self._canonical_temperature_attr()
        uses_companion_unit = (
            self._is_temperature_attr(self.entity_attr)
            and canonical_attr is not None
            and canonical_attr != self.entity_attr
        )

        # For non-locked or step constraint, fall through to normal logic
        # 1. Catalog is the Source of Truth (already in correct units - seconds)
        if (
            not uses_companion_unit
            and self._catalog_entry
            and (cat_val := self._catalog_entry.capability_info.get(key)) is not None
        ):
            # Ensure cat_val is numeric
            if not isinstance(cat_val, (int, float)):
                _LOGGER.warning(
                    "Electrolux entity %s has non-numeric catalog constraint %s: %s (type: %s)",
                    self.entity_attr,
                    key,
                    cat_val,
                    type(cat_val).__name__,
                )
                cat_val = None

            if cat_val is not None:
                # Convert seconds to minutes for UI display
                if self.unit == UnitOfTime.SECONDS:
                    converted_val = time_seconds_to_minutes(cat_val) or 0
                    return float(converted_val)
                return float(cat_val)

        # 2. Fallback to API/Program logic
        val = self._get_program_constraint(key)
        if val is None:
            if uses_companion_unit and canonical_attr is not None:
                canonical_capability = self._live_temperature_capability(canonical_attr)
                raw_canonical_val = (
                    _get_capability_constraint(canonical_capability, key) if canonical_capability is not None else None
                )
                val = self._convert_temperature_value(
                    raw_canonical_val,
                    canonical_attr,
                    self.entity_attr,
                    step=key == "step",
                )
            else:
                val = _get_capability_constraint(self.capability, key)

        # Ensure val is numeric or None before proceeding
        if val is not None and not isinstance(val, (int, float)):
            _LOGGER.warning(
                "Electrolux entity %s received non-numeric constraint %s: %s (type: %s)",
                self.entity_attr,
                key,
                val,
                type(val).__name__,
            )
            val = None

        # Final fallback to capability if program constraint was invalid (also handles DAM range)
        if val is None:
            if uses_companion_unit and canonical_attr is not None:
                canonical_capability = self._live_temperature_capability(canonical_attr)
                raw_canonical_val = (
                    _get_capability_constraint(canonical_capability, key) if canonical_capability is not None else None
                )
                val = self._convert_temperature_value(
                    raw_canonical_val,
                    canonical_attr,
                    self.entity_attr,
                    step=key == "step",
                )
            else:
                val = _get_capability_constraint(self.capability, key)

        # For
        # C and targetFoodProbeTemperatureC, use 0.0 as last resort if no API values
        if self.entity_attr in ["targetTemperatureC", "targetFoodProbeTemperatureC"] and val is None:
            val = 0.0

        # 3. Convert only if coming from API (seconds) and entity is time-based
        if self.unit == UnitOfTime.SECONDS and val is not None:
            converted_val = time_seconds_to_minutes(val) or 0
            return float(converted_val)

        # Defaults
        if key == "max":
            # Temperature entities need proper fallback max values
            if self.entity_attr == "targetTemperatureC":
                return float(val or TEMP_OVEN_MAX_C)
            elif self.entity_attr == "targetTemperatureF":
                return float(val or TEMP_OVEN_MAX_F)
            elif self.entity_attr == "targetFoodProbeTemperatureC":
                return float(val or TEMP_PROBE_MAX_C)
            elif self.entity_attr == "targetFoodProbeTemperatureF":
                return float(val or TEMP_PROBE_MAX_F)
            return float(val or DEFAULT_NUMBER_MAX)
        elif key == "min":
            if self.entity_attr == "targetTemperatureC":
                return float(val or TEMP_OVEN_MIN_C)
            return float(val or DEFAULT_NUMBER_MIN)
        elif key == "step":
            # Never return 0 for step to prevent schema validation errors
            # Entity locking is enforced by min=max, not step=0
            if val is not None and val != 0:
                return float(val)
            # Use oven-specific step for temperature controls
            if self.entity_attr in ["targetTemperatureC", "targetTemperatureF"]:
                return TEMP_OVEN_STEP
            return DEFAULT_NUMBER_STEP
        if val is None and self.capability:  # pragma: no cover
            val = _get_capability_constraint(self.capability, key)  # pragma: no cover
        return float(val or DEFAULT_NUMBER_STEP)  # pragma: no cover

    async def async_set_native_value(self, value: float) -> None:
        """Update the current value."""
        temperature_route = self._temperature_command_route()
        legacy_ac_c_capability = self._legacy_ac_celsius_command_capability()
        if legacy_ac_c_capability is not None and (
            legacy_ac_c_capability.get("disabled") or self._is_disabled_by_trigger("targetTemperatureC")
        ):
            raise HomeAssistantError(
                "'targetTemperatureC' cannot be adjusted in the current mode.",
                translation_domain=DOMAIN,
                translation_key="control_disabled_by_mode",
                translation_placeholders={"attr": "targetTemperatureC"},
            )
        if self._is_temperature_attr(self.entity_attr):
            if temperature_route is None:
                raise HomeAssistantError(
                    f"Temperature control '{self.entity_attr}' has no advertised writable capability.",
                    translation_domain=DOMAIN,
                    translation_key="command_not_supported_by_model",
                    translation_placeholders={
                        "attr": self.entity_attr,
                        "model": str(self.get_appliance.model),
                    },
                )
            canonical_attr, canonical_capability = temperature_route
            if canonical_capability.get("disabled") or self._is_disabled_by_trigger(canonical_attr):
                raise HomeAssistantError(
                    f"'{canonical_attr}' cannot be adjusted in the current mode.",
                    translation_domain=DOMAIN,
                    translation_key="control_disabled_by_mode",
                    translation_placeholders={"attr": canonical_attr},
                )

        # Check if the capability is dynamically disabled by the current appliance
        # state (e.g. Fanspeed is disabled when Workmode=Auto or Workmode=Quiet).
        # This mirrors the trigger-based ``disabled: true`` declared in the API
        # capability definition and prevents commands that the appliance would ignore
        # or that would silently revert a mode setting.
        if self._is_disabled_by_trigger():
            raise HomeAssistantError(
                f"'{self.entity_attr}' cannot be adjusted in the current mode.",
                translation_domain=DOMAIN,
                translation_key="control_disabled_by_mode",
                translation_placeholders={"attr": self.entity_attr},
            )

        # Check if entity is locked by program (min=max, step=0, or not supported)
        if self._is_locked_by_program():
            current_program = self._get_current_program_name() or "unknown"
            locked_value = self._get_locked_value()
            if self.entity_attr in {
                "targetFoodProbeTemperatureC",
                "targetFoodProbeTemperatureF",
            }:
                food_probe_state = self._food_probe_insertion_state()
                if food_probe_state == FOOD_PROBE_STATE_NOT_INSERTED:
                    raise HomeAssistantError(
                        "Food probe must be inserted to set target temperature.",
                        translation_domain=DOMAIN,
                        translation_key="food_probe_not_inserted",
                    )
                elif not self._is_supported_by_program():
                    raise HomeAssistantError(
                        f"Food probe temperature not supported by program '{current_program}'",
                        translation_domain=DOMAIN,
                        translation_key="food_probe_not_supported_by_program",
                        translation_placeholders={"program": current_program},
                    )
                else:
                    unit_suffix = "\u00b0F" if self.entity_attr.endswith("F") else "\u00b0C"
                    raise HomeAssistantError(
                        f"Food probe temperature locked at {locked_value}{unit_suffix} for program '{current_program}'",
                        translation_domain=DOMAIN,
                        translation_key="food_probe_locked_by_program",
                        translation_placeholders={
                            "value": str(locked_value),
                            "program": current_program,
                        },
                    )
            elif not self._is_supported_by_program():
                raise HomeAssistantError(
                    f"'{self.entity_attr}' not supported by program '{current_program}'",
                    translation_domain=DOMAIN,
                    translation_key="not_supported_by_program",
                    translation_placeholders={
                        "attr": self.entity_attr,
                        "program": current_program,
                    },
                )
            else:
                # Locked due to min=max or step=0
                raise HomeAssistantError(
                    f"'{self.entity_attr}' locked at {locked_value} for program '{current_program}'",
                    translation_domain=DOMAIN,
                    translation_key="control_locked",
                    translation_placeholders={
                        "attr": self.entity_attr,
                        "value": str(locked_value),
                        "program": current_program,
                    },
                )

        # ADD RANGE VALIDATION HERE
        min_val = self.native_min_value
        max_val = self.native_max_value

        if min_val is not None and value < min_val:
            raise HomeAssistantError(
                f"Value {value} is below minimum {min_val} for {self.entity_attr}",
                translation_domain=DOMAIN,
                translation_key="value_below_minimum",
                translation_placeholders={
                    "value": str(value),
                    "min_val": str(min_val),
                    "attr": self.entity_attr,
                },
            )
        if max_val is not None and value > max_val:
            raise HomeAssistantError(
                f"Value {value} is above maximum {max_val} for {self.entity_attr}",
                translation_domain=DOMAIN,
                translation_key="value_above_maximum",
                translation_placeholders={
                    "value": str(value),
                    "max_val": str(max_val),
                    "attr": self.entity_attr,
                },
            )

        _LOGGER.debug(
            "Electrolux set %s to %s (min: %s, max: %s)",
            self.entity_attr,
            value,
            min_val,
            max_val,
        )

        _LOGGER.debug(
            "Electrolux number entity %s setting value: raw=%s, unit=%s",
            self.entity_attr,
            value,
            self.unit,
        )

        # AC target temperature cannot be set while the appliance is off — the
        # Electrolux API returns HTTP 500 in that case. Mirror the climate-entity
        # guard for this code path so the number slider behaves consistently.
        # Both ``applianceState`` and ``mode`` are inspected because the
        # climate-entity OFF command optimistically writes ``mode=OFF`` before
        # the ``applianceState=Off`` SSE event arrives.
        if self._is_ac_target_temperature_control():
            appliance_state = self.reported_state.get("applianceState")
            mode_value = self.reported_state.get("mode")
            is_off = (isinstance(appliance_state, str) and appliance_state.upper() == "OFF") or (
                isinstance(mode_value, str) and mode_value.upper() == "OFF"
            )
            if is_off:
                raise HomeAssistantError(
                    f"Cannot set '{self.entity_attr}' while appliance is off. Turn the appliance on first.",
                    translation_domain=DOMAIN,
                    translation_key="set_temperature_while_off",
                    translation_placeholders={"attr": self.entity_attr},
                )

        # Rate limit commands
        await self._rate_limit_command()

        # Check if appliance is connected before sending command
        if not self.is_connected():
            connectivity_state = self.reported_state.get("connectivityState", "unknown")
            _LOGGER.warning(
                "Appliance %s is not connected (state: %s), cannot set %s",
                self.pnc_id,
                connectivity_state,
                self.entity_attr,
            )
            raise HomeAssistantError(
                f"Appliance is offline (current state: {connectivity_state}). "
                "Please check that the appliance is plugged in, has network connectivity and is connected to cloud services.",
                translation_domain=DOMAIN,
                translation_key="appliance_offline",
                translation_placeholders={"state": str(connectivity_state)},
            )

        if legacy_ac_c_capability is not None:
            try:
                c_target = fahrenheit_to_celsius(float(value))
            except TypeError, ValueError:
                return
            if c_target is None:
                return
            formatted = format_command_for_appliance(
                legacy_ac_c_capability,
                "targetTemperatureC",
                c_target,
            )
            _LOGGER.debug(
                "Redirecting %s write %s°F to targetTemperatureC %s°C (#59)",
                self.entity_attr,
                value,
                c_target,
            )
            await execute_command_with_error_handling(
                self.api,
                self.pnc_id,
                {"targetTemperatureC": formatted},
                "targetTemperatureC",
                _LOGGER,
                legacy_ac_c_capability,
            )
            self._apply_optimistic_update("targetTemperatureC", c_target)
            return

        if temperature_route is not None:
            canonical_attr, canonical_capability = temperature_route
            canonical_value = self._convert_temperature_value(
                value,
                self.entity_attr,
                canonical_attr,
            )
            command_capability = self._temperature_command_capability(
                canonical_attr,
                canonical_capability,
            )
            formatted = format_command_for_appliance(
                command_capability,
                canonical_attr,
                canonical_value,
                step_from_minimum=canonical_attr.endswith("F"),
            )
            command = self._temperature_command_payload(canonical_attr, formatted)
            _LOGGER.debug(
                "Routing %s=%s to canonical %s=%s with command %s",
                self.entity_attr,
                value,
                canonical_attr,
                formatted,
                command,
            )
            try:
                await execute_command_with_error_handling(
                    self.api,
                    self.pnc_id,
                    command,
                    canonical_attr,
                    _LOGGER,
                    command_capability,
                )
            except (AuthenticationError, HomeAssistantError) as command_ex:
                auth_ex = command_ex if isinstance(command_ex, AuthenticationError) else command_ex.__cause__
                if not isinstance(auth_ex, AuthenticationError):
                    raise
                _LOGGER.error(
                    "Electrolux authentication error setting %s to %s",
                    self.entity_attr,
                    value,
                )
                cast_coordinator = cast(ElectroluxCoordinator, self.coordinator)
                await cast_coordinator.handle_authentication_error(auth_ex)
                return
            self._apply_optimistic_update(canonical_attr, formatted)
            cast_coordinator = cast(ElectroluxCoordinator, self.coordinator)
            cast_coordinator.async_set_updated_data(cast_coordinator.data)
            cast_coordinator._schedule_state_refresh(self.pnc_id)
            return

        # Remote control validation removed - API handles this with precise appliance-specific rules.
        # Different appliances have different states (ENABLED, NOT_SAFETY_RELEVANT_ENABLED, persistentRemoteControl)
        # that only the API can accurately validate. Error handling in util.py displays friendly messages.

        # Convert UI minutes back to seconds for time entities
        command_value: int | float  # Add explicit type annotation
        if self.unit == UnitOfTime.SECONDS:
            # If user sets '1' (minute), send '60' (seconds) to the API
            command_value = time_minutes_to_seconds(value) or 0
            _LOGGER.debug(
                "Electrolux time entity %s: converting UI value %s minutes to %s seconds for API",
                self.entity_attr,
                value,
                command_value,
            )
        else:
            command_value = value
            _LOGGER.debug(
                "Electrolux non-time entity %s: using value %s directly",
                self.entity_attr,
                command_value,
            )

        cap_step = _get_capability_constraint(self.capability, "step")
        # Convert to int whenever the value is a whole number and the step itself
        # has no fractional part (step=None, 1, 30, etc.).  This avoids sending
        # 90.0 to the API for integer-stepped controls like antiCreaseValue,
        # which returns HTTP 500 when it receives a float.
        step_has_fraction = cap_step is not None and cap_step != int(cap_step)
        if not step_has_fraction and isinstance(command_value, float) and command_value.is_integer():
            command_value = int(command_value)

        client: ElectroluxApiClient = self.api

        # Format the value according to appliance capabilities
        formatted_value = format_command_for_appliance(self.capability, self.entity_attr, command_value)

        # Save old cached value for rollback BEFORE sse update
        old_cached_value = command_value

        # Build the inner command. The SDK adds the DAM command envelope.
        if not self.is_dam_appliance:
            # Legacy appliances: send as top-level property, but respect entity_source
            # when the capability key has a slash (e.g. userSelections/antiCreaseValue).
            if self.entity_source == "userSelections":
                reported = (
                    self.appliance_status.get("properties", {}).get("reported", {}) if self.appliance_status else {}
                )
                program_uid = reported.get("userSelections", {}).get("programUID")
                # Appliance-level keys (e.g. autoDoorOpener) are not listed by any
                # program's constraint dict and are silently rejected by the cloud
                # when bundled into a program-targeted payload, so they must be
                # written on their own (fixes #232). Program-level keys keep the
                # programUID bundle.
                if self._is_program_level_key():
                    if not program_uid:
                        _LOGGER.error(
                            "Cannot send command: programUID missing for appliance %s",
                            self.pnc_id,
                        )
                        raise HomeAssistantError(
                            "Cannot change setting: appliance state is incomplete. "
                            "Please wait for the appliance to initialize.",
                            translation_domain=DOMAIN,
                            translation_key="appliance_state_incomplete",
                        )

                    command = {
                        "userSelections": {
                            "programUID": program_uid,
                            self.entity_attr: formatted_value,
                        }
                    }
                else:
                    self._warn_if_appliance_level_write(self.entity_attr)
                    command = {self.entity_source: {self.entity_attr: formatted_value}}
            elif self.entity_source:
                command = {self.entity_source: {self.entity_attr: formatted_value}}
            else:
                command = {self.entity_attr: formatted_value}
        elif self.entity_attr in ["targetDuration", "startTime"]:
            # DAM appliances: time settings wrapped in appliance type
            appliance_type = getattr(self.get_appliance, "appliance_type", "oven").lower()
            command = {appliance_type: {self.entity_attr: formatted_value}}
        elif self.entity_source == "latamUserSelections":
            _LOGGER.debug("Electrolux: Detected latamUserSelections, building full command.")
            # Get the current state of all latam selections
            current_selections = (
                self.appliance_status.get("properties", {}).get("reported", {}).get("latamUserSelections", {})
                if self.appliance_status
                else {}
            )
            if not current_selections:
                _LOGGER.error("Could not retrieve current latamUserSelections to build command.")
                return

            # Create a copy to modify
            new_selections = current_selections.copy()
            # Update only the value we want to change
            new_selections[self.entity_attr] = formatted_value
            # Assemble the final command with the entire block
            command = {"latamUserSelections": new_selections}
        elif self.entity_source == "userSelections":
            # Safer access to avoid KeyError if userSelections is missing
            reported = self.appliance_status.get("properties", {}).get("reported", {}) if self.appliance_status else {}
            program_uid = reported.get("userSelections", {}).get("programUID")

            # Appliance-level keys (e.g. autoDoorOpener) are not listed by any
            # program's constraint dict and are silently rejected by the cloud
            # when bundled into a program-targeted payload, so they must be
            # written on their own (fixes #232). Program-level keys keep the
            # programUID bundle.
            if self._is_program_level_key():
                if not program_uid:
                    _LOGGER.error(
                        "Cannot send command: programUID missing for appliance %s",
                        self.pnc_id,
                    )
                    raise HomeAssistantError(
                        "Cannot change setting: appliance state is incomplete. "
                        "Please wait for the appliance to initialize.",
                        translation_domain=DOMAIN,
                        translation_key="appliance_state_incomplete",
                    )

                command = {
                    self.entity_source: {
                        "programUID": program_uid,
                        self.entity_attr: formatted_value,
                    },
                }
            else:
                self._warn_if_appliance_level_write(self.entity_attr)
                command = {self.entity_source: {self.entity_attr: formatted_value}}
        elif self.entity_source:
            command = {self.entity_source: {self.entity_attr: formatted_value}}
        else:
            command = {self.entity_attr: formatted_value}

        appliance = self.get_appliance
        appliance_data = getattr(appliance, "data", None)
        live_capabilities = getattr(appliance_data, "capabilities", None) or {}
        capability_key = f"{self.entity_source}/{self.entity_attr}" if self.entity_source else self.entity_attr
        live_capability = live_capabilities.get(capability_key) or live_capabilities.get(self.entity_attr)
        if not isinstance(live_capability, dict):
            live_capability = self.capability

        trigger_context = []
        for driver_attr, driver_capability in live_capabilities.items():
            if "/" in driver_attr or not isinstance(driver_capability, dict):
                continue
            for trigger in driver_capability.get("triggers", []):
                if not isinstance(trigger, dict):
                    continue
                action = trigger.get("action")
                if not isinstance(action, dict) or self.entity_attr not in action:
                    continue
                trigger_context.append(
                    {
                        "driver": driver_attr,
                        "reported_value": self.reported_state.get(driver_attr),
                        "condition": trigger.get("condition"),
                        "action": {self.entity_attr: action[self.entity_attr]},
                    }
                )

        _LOGGER.debug(
            "Electrolux number write context for %s on appliance %s: requested_value=%s, "
            "command_value=%s, command=%s, capability_key=%s, live_capability=%s, "
            "entity_capability=%s, trigger_context=%s",
            self.entity_attr,
            self.pnc_id,
            value,
            command_value,
            command,
            capability_key,
            live_capability,
            self.capability,
            trigger_context,
        )
        _LOGGER.debug("Electrolux set value %s", command)
        _LOGGER.debug("Electrolux sending command to appliance %s: %s", self.pnc_id, command)
        try:
            result = await execute_command_with_error_handling(
                client, self.pnc_id, command, self.entity_attr, _LOGGER, self.capability
            )
            _LOGGER.debug(
                "Electrolux command successful for %s: result=%s",
                self.entity_attr,
                result,
            )

            # Optimistically update local state using base class helper method
            # Store the API value (seconds for time entities, raw value otherwise)
            self._apply_optimistic_update(
                self.entity_attr,
                command_value,
                "API value, will be confirmed by SSE",
            )
            if (self.entity_attr == "Fanspeed" and not self.entity_source) or (
                self.catalog_entry is not None and self.catalog_entry.command_state_path is not None
            ):
                # The read-only speed sensor shares this reported value, and a
                # matching SSE confirmation may be discarded as a duplicate.
                self.coordinator.async_set_updated_data(self.coordinator.data)

        except AuthenticationError as auth_ex:
            _LOGGER.error(
                "Electrolux authentication error setting %s, rolling back from %s to %s",
                self.entity_attr,
                value,
                old_cached_value,
            )
            # Handle authentication errors by triggering reauthentication
            coordinator: ElectroluxCoordinator = self.coordinator  # type: ignore[assignment]
            await coordinator.handle_authentication_error(auth_ex)
            return
        except Exception as ex:
            # Rollback on any error
            _LOGGER.error(
                "Electrolux command error setting %s to %s (command_value=%s), rolling back: %s",
                self.entity_attr,
                value,
                command_value,
                ex,
            )
            # Re-raise the error
            raise

    @property
    def available(self) -> bool:
        """Check if the entity is supported.

        Number entities normally remain available regardless of program
        *locking* (min=max, step=0) so the UI does not flicker in/out
        between cycle states. Trigger-driven *disabling* is different:
        ``_is_disabled_by_trigger`` returns ``True`` when the current
        capability state marks this attribute ``disabled: true``, which
        means the Electrolux API will reject writes (HTTP 406
        ``COMMAND_VALIDATION_ERROR: Capability disabled``). In that case
        the slider should be unavailable so HA UI greys it out and
        automations stop trying to write (#72).
        """
        if self._is_disabled_by_trigger():
            return False
        route = self._temperature_command_route()
        if route is not None:
            canonical_attr, capability = route
            if capability.get("disabled") or self._is_disabled_by_trigger(canonical_attr):
                return False
        legacy_ac_c_capability = self._legacy_ac_celsius_command_capability()
        if legacy_ac_c_capability is not None and (
            legacy_ac_c_capability.get("disabled") or self._is_disabled_by_trigger("targetTemperatureC")
        ):
            return False
        return super().available

    @property
    def entity_registry_enabled_default(self) -> bool:
        """Return if the entity should be enabled when first added to the entity registry."""
        # Delegate to the base class so catalog overrides and dynamic
        # suppression rules apply (e.g. targetMicrowavePower on combi-microwave
        # ovens where every MICROWAVE_* program is remotely disabled, #193).
        return super().entity_registry_enabled_default
