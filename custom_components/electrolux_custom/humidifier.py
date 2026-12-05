"""Humidifier platform for Electrolux dehumidifiers."""

import logging
from typing import Any, cast

from homeassistant.components.humidifier import (
    HumidifierAction,
    HumidifierDeviceClass,
    HumidifierEntity,
    HumidifierEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, HUMIDIFIER
from .coordinator import ElectroluxCoordinator
from .discovery import async_setup_appliance_entities
from .entity import ElectroluxEntity
from .util import execute_command_with_error_handling

_LOGGER: logging.Logger = logging.getLogger(__package__)
PARALLEL_UPDATES = 0

_DEHUMIDIFIER_TYPES = frozenset({"DH", "Husky"})
_EXECUTE_COMMAND_ATTR = "executeCommand"
_MODE_ATTR = "mode"
_TARGET_HUMIDITY_ATTR = "targetHumidity"
_SENSOR_HUMIDITY_ATTR = "sensorHumidity"
_DEFAULT_MIN_HUMIDITY = 35.0
_DEFAULT_MAX_HUMIDITY = 85.0
_DEFAULT_HUMIDITY_STEP = 5.0


def _casefold(value: Any) -> str:
    """Return a case-folded string for capability/state comparisons."""
    return str(value).casefold()


def _live_capability(appliance: Any, attr_name: str) -> dict[str, Any] | None:
    """Return one live appliance capability mapping."""
    try:
        data = appliance.data
        capability = data.get_capability(attr_name) if data else None
    except AttributeError, KeyError, TypeError:
        return None
    return capability if isinstance(capability, dict) else None


def _writable_values(capability: dict[str, Any] | None) -> dict[str, Any]:
    """Return declared values for a writable capability."""
    if not capability or capability.get("access") not in {"readwrite", "write"} or capability.get("disabled", False):
        return {}
    values = capability.get("values")
    return values if isinstance(values, dict) else {}


def _supports_native_dehumidifier(appliance: Any) -> bool:
    """Return whether the appliance has the complete native dehumidifier contract."""
    if appliance.appliance_type not in _DEHUMIDIFIER_TYPES:
        return False

    execute_values = _writable_values(_live_capability(appliance, _EXECUTE_COMMAND_ATTR))
    enabled_values = [
        value
        for value, metadata in execute_values.items()
        if not (isinstance(metadata, dict) and metadata.get("disabled"))
    ]
    target_capability = _live_capability(appliance, _TARGET_HUMIDITY_ATTR)
    return (
        any(_casefold(value) == "on" for value in enabled_values)
        and any(_casefold(value) == "off" for value in enabled_values)
        and isinstance(target_capability, dict)
        and target_capability.get("access") in {"readwrite", "write"}
        and target_capability.get("type") in {"number", "int"}
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Configure the native dehumidifier platform."""
    coordinator = entry.runtime_data

    def _build_entities(appliance: Any) -> list[Any]:
        if not _supports_native_dehumidifier(appliance):
            return []
        return [
            ElectroluxHumidifier(
                coordinator=coordinator,
                name=appliance.name,
                config_entry=entry,
                pnc_id=appliance.pnc_id,
                entity_type=HUMIDIFIER,
                entity_name="dehumidifier",
                entity_attr="dehumidifier",
                entity_source=None,
                capability={},
                unit=None,
                device_class=HumidifierDeviceClass.DEHUMIDIFIER,
                entity_category=None,
                icon="mdi:air-humidifier-off",
                catalog_entry=None,
            )
        ]

    async_setup_appliance_entities(hass, entry, async_add_entities, _build_entities, add_empty_initial=True)


class ElectroluxHumidifier(ElectroluxEntity, HumidifierEntity):
    """Native Home Assistant surface for an Electrolux dehumidifier."""

    @property
    def entity_domain(self) -> str:
        """Return the Home Assistant entity domain."""
        return HUMIDIFIER

    @property
    def device_class(self) -> HumidifierDeviceClass:
        """Return the dehumidifier device class."""
        return HumidifierDeviceClass.DEHUMIDIFIER

    @property
    def supported_features(self) -> HumidifierEntityFeature:
        """Return optional humidifier features."""
        return HumidifierEntityFeature.MODES if self.available_modes else HumidifierEntityFeature(0)

    @property
    def available_modes(self) -> list[str] | None:
        """Return selectable mode values, excluding the disabled OFF pseudo-mode."""
        capability = _live_capability(self.get_appliance, _MODE_ATTR)
        values = _writable_values(capability)
        modes = [
            str(value)
            for value, metadata in values.items()
            if _casefold(value) != "off" and not (isinstance(metadata, dict) and metadata.get("disabled"))
        ]
        return modes or None

    @property
    def mode(self) -> str | None:
        """Return the current mode using the capability's declared spelling."""
        if not self.is_connected():
            return None
        reported = self.get_state_attr(_MODE_ATTR)
        if reported is None:
            return None
        for mode in self.available_modes or []:
            if _casefold(mode) == _casefold(reported):
                return mode
        return None

    @property
    def min_humidity(self) -> float:
        """Return the live minimum target humidity."""
        return self._target_humidity_constraint("min", _DEFAULT_MIN_HUMIDITY)

    @property
    def max_humidity(self) -> float:
        """Return the live maximum target humidity."""
        return self._target_humidity_constraint("max", _DEFAULT_MAX_HUMIDITY)

    @property
    def target_humidity_step(self) -> float:
        """Return the live target humidity step."""
        return self._target_humidity_constraint("step", _DEFAULT_HUMIDITY_STEP)

    @property
    def current_humidity(self) -> float | None:
        """Return the measured ambient humidity."""
        return self._reported_number(_SENSOR_HUMIDITY_ATTR)

    @property
    def target_humidity(self) -> float | None:
        """Return the target humidity."""
        return self._reported_number(_TARGET_HUMIDITY_ATTR)

    @property
    def is_on(self) -> bool | None:
        """Return power state using the appliance's reported lifecycle state."""
        if not self.is_connected():
            return None
        state = self.get_state_attr("applianceState")
        if state is None:
            return None
        normalized = _casefold(state)
        if normalized in {"running", "on"}:
            return True
        if normalized == "off":
            return False
        return None

    @property
    def action(self) -> HumidifierAction | None:
        """Return the current dehumidification action."""
        if not self.is_connected():
            return None
        is_on = self.is_on
        if is_on is None:
            return None
        if not is_on:
            return HumidifierAction.OFF
        if _casefold(self.get_state_attr(_MODE_ATTR)) == "fanonly":
            return HumidifierAction.IDLE
        return HumidifierAction.DRYING

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the dehumidifier on."""
        await self._async_set_power(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the dehumidifier off."""
        await self._async_set_power(False)

    async def _async_set_power(self, on: bool) -> None:
        """Send a model-validated ON/OFF command."""
        self._raise_if_offline()
        capability = self._require_live_capability(_EXECUTE_COMMAND_ATTR)
        command_value = self._declared_value(capability, "ON" if on else "OFF")
        await execute_command_with_error_handling(
            self.api,
            self.pnc_id,
            {_EXECUTE_COMMAND_ATTR: command_value},
            _EXECUTE_COMMAND_ATTR,
            _LOGGER,
            capability,
        )
        self._apply_optimistic_update("applianceState", self._power_state_value(on))
        cast(ElectroluxCoordinator, self.coordinator).async_set_updated_data(self.coordinator.data)

    async def async_set_humidity(self, humidity: int) -> None:
        """Set target humidity, respecting live constraints and mode triggers."""
        self._raise_if_offline()
        if not self._target_humidity_writable():
            raise HomeAssistantError(
                "Target humidity cannot be adjusted in the current mode.",
                translation_domain=DOMAIN,
                translation_key="control_disabled_by_mode",
                translation_placeholders={"attr": "Target humidity"},
            )

        minimum = self.min_humidity
        maximum = self.max_humidity
        if humidity < minimum:
            raise HomeAssistantError(
                f"Target humidity {humidity} is below the minimum {minimum}.",
                translation_domain=DOMAIN,
                translation_key="value_below_minimum",
                translation_placeholders={
                    "value": str(humidity),
                    "min_val": str(minimum),
                    "attr": "Target humidity",
                },
            )
        if humidity > maximum:
            raise HomeAssistantError(
                f"Target humidity {humidity} is above the maximum {maximum}.",
                translation_domain=DOMAIN,
                translation_key="value_above_maximum",
                translation_placeholders={
                    "value": str(humidity),
                    "max_val": str(maximum),
                    "attr": "Target humidity",
                },
            )

        step = self.target_humidity_step
        rounded = round((humidity - minimum) / step) * step + minimum
        command_value = int(rounded)
        capability = self._require_live_capability(_TARGET_HUMIDITY_ATTR)
        await execute_command_with_error_handling(
            self.api,
            self.pnc_id,
            {_TARGET_HUMIDITY_ATTR: command_value},
            _TARGET_HUMIDITY_ATTR,
            _LOGGER,
            capability,
        )
        self._apply_optimistic_update(_TARGET_HUMIDITY_ATTR, command_value)
        cast(ElectroluxCoordinator, self.coordinator).async_set_updated_data(self.coordinator.data)

    async def async_set_mode(self, mode: str) -> None:
        """Set a declared non-OFF operating mode."""
        self._raise_if_offline()
        requested = _casefold(mode)
        mode_value = next((item for item in self.available_modes or [] if _casefold(item) == requested), None)
        if mode_value is None:
            raise HomeAssistantError(
                f"Unsupported mode '{mode}'.",
                translation_domain=DOMAIN,
                translation_key="invalid_option",
            )

        capability = self._require_live_capability(_MODE_ATTR)
        await execute_command_with_error_handling(
            self.api,
            self.pnc_id,
            {_MODE_ATTR: mode_value},
            _MODE_ATTR,
            _LOGGER,
            capability,
        )
        self._apply_optimistic_update(_MODE_ATTR, mode_value)
        cast(ElectroluxCoordinator, self.coordinator).async_set_updated_data(self.coordinator.data)

    def _raise_if_offline(self) -> None:
        """Reject writes while the appliance is disconnected."""
        if self.is_connected():
            return
        state = self.reported_state.get("connectivityState", "unknown")
        raise HomeAssistantError(
            f"Appliance is offline (current state: {state}).",
            translation_domain=DOMAIN,
            translation_key="appliance_offline",
            translation_placeholders={"state": str(state)},
        )

    def _require_live_capability(self, attr_name: str) -> dict[str, Any]:
        """Return a live capability or fail with a translated command error."""
        capability = _live_capability(self.get_appliance, attr_name)
        if capability is None:
            raise HomeAssistantError(
                f"Capability '{attr_name}' is unavailable for this appliance.",
                translation_domain=DOMAIN,
                translation_key="command_not_supported_by_model",
                translation_placeholders={"attr": attr_name, "model": str(self.get_appliance.model)},
            )
        return capability

    @staticmethod
    def _declared_value(capability: dict[str, Any], requested: str) -> str:
        """Return the API-declared spelling of a requested value."""
        values = _writable_values(capability)
        for value, metadata in values.items():
            if _casefold(value) == _casefold(requested) and not (
                isinstance(metadata, dict) and metadata.get("disabled")
            ):
                return str(value)
        raise HomeAssistantError(
            f"Command value '{requested}' is unavailable for this appliance.",
            translation_domain=DOMAIN,
            translation_key="invalid_option",
        )

    def _reported_number(self, attr_name: str) -> float | None:
        """Return a reported numeric value when the appliance is online."""
        if not self.is_connected():
            return None
        value = self.get_state_attr(attr_name)
        if isinstance(value, bool) or not isinstance(value, int | float):
            return None
        return float(value)

    def _target_humidity_constraint(self, key: str, fallback: float) -> float:
        """Return one live humidity constraint."""
        capability = _live_capability(self.get_appliance, _TARGET_HUMIDITY_ATTR)
        if capability is None:
            return fallback
        value = capability.get(key)
        if isinstance(value, int | float) and not isinstance(value, bool):
            if key == "step" and value <= 0:
                return fallback
            return float(value)
        return fallback

    def _power_state_value(self, on: bool) -> str:
        """Return an optimistic state value matching the appliance's casing."""
        previous = self.get_state_attr("applianceState")
        lower = not isinstance(previous, str) or not previous.isupper()
        state = "running" if on else "off"
        return state if lower else state.upper()

    def _target_humidity_writable(self) -> bool:
        """Evaluate live mode triggers for the target-humidity write."""
        capability = _live_capability(self.get_appliance, _TARGET_HUMIDITY_ATTR)
        if capability is None or capability.get("access") not in {"readwrite", "write"}:
            return False
        enabled = not capability.get("disabled", False)

        mode_capability = _live_capability(self.get_appliance, _MODE_ATTR)
        if mode_capability is None:
            return enabled
        mode = self.get_state_attr(_MODE_ATTR)
        if mode is None:
            return enabled

        triggers = mode_capability.get("triggers")
        if not isinstance(triggers, list):
            return enabled
        for trigger in triggers:
            if not isinstance(trigger, dict) or not self._trigger_matches(trigger.get("condition"), mode):
                continue
            action = trigger.get("action")
            if not isinstance(action, dict):
                continue
            target_action = action.get(_TARGET_HUMIDITY_ATTR)
            if isinstance(target_action, dict) and isinstance(target_action.get("disabled"), bool):
                enabled = not target_action["disabled"]
        return enabled

    @classmethod
    def _trigger_matches(cls, condition: Any, mode: Any) -> bool:
        """Evaluate a mode capability trigger condition."""
        if not isinstance(condition, dict):
            return False
        operator = str(condition.get("operator", "eq")).casefold()
        left = cls._resolve_trigger_operand(condition.get("operand_1"), mode)
        right = cls._resolve_trigger_operand(condition.get("operand_2"), mode)
        if operator == "and":
            return bool(left) and bool(right)
        if operator == "or":
            return bool(left) or bool(right)
        if operator == "eq":
            return _casefold(left) == _casefold(right)
        if operator == "ne":
            return _casefold(left) != _casefold(right)
        return False

    @classmethod
    def _resolve_trigger_operand(cls, operand: Any, mode: Any) -> Any:
        """Resolve nested mode trigger operands."""
        if operand == "value":
            return mode
        if isinstance(operand, dict):
            return cls._trigger_matches(operand, mode)
        return operand
