"""Light platform for feature-rich Electrolux appliance lights."""

import logging
from typing import Any, cast

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ColorMode,
    LightEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util.color import brightness_to_value, value_to_brightness

from .const import DOMAIN, LIGHT
from .coordinator import ElectroluxCoordinator
from .discovery import async_setup_appliance_entities
from .entity import ElectroluxEntity
from .util import execute_command_with_error_handling, format_command_for_appliance

_LOGGER: logging.Logger = logging.getLogger(__package__)
PARALLEL_UPDATES = 0

_HOOD_TYPE = "HD"
_LIGHT_INTENSITY_ATTR = "lightIntensity"
_LIGHT_COLOR_TEMPERATURE_ATTR = "lightColorTemperature"
_BRIGHTNESS_SCALE = (1, 100)
_COLOR_SCALE = (0, 100)
_COLOR_KELVIN_RANGE = (2200, 6500)
_DEFAULT_HOOD_BRIGHTNESS = 70


def _live_capability(appliance: Any, path: str) -> dict[str, Any] | None:
    """Return one live appliance capability mapping."""
    try:
        data = appliance.data
        capability = data.get_capability(path) if data else None
        if not isinstance(capability, dict):
            node: Any = getattr(data, "capabilities", None)
            for part in path.split("/"):
                if not isinstance(node, dict):
                    return None
                node = node.get(part)
            capability = node
    except AttributeError, KeyError, TypeError:
        return None
    return capability if isinstance(capability, dict) else None


def _writable_capability(appliance: Any, path: str, types: set[str]) -> dict[str, Any] | None:
    """Return a writable capability for a light control."""
    capability = _live_capability(appliance, path)
    if capability is None:
        return None
    if capability.get("access") not in {"readwrite", "write"} or capability.get("disabled", False):
        return None
    if str(capability.get("type", "")).casefold() not in types:
        return None
    return capability


def _supports_hood_light(appliance: Any) -> bool:
    """Return whether the hood has a verified writable lighting control."""
    return appliance.appliance_type == _HOOD_TYPE and (
        _writable_capability(
            appliance,
            _LIGHT_INTENSITY_ATTR,
            {"number", "int", "integer"},
        )
        is not None
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Configure native light entities."""
    coordinator = entry.runtime_data

    def _build_entities(appliance: Any) -> list[Any]:
        entities: list[Any] = []
        if _supports_hood_light(appliance):
            entities.append(
                ElectroluxLight(
                    coordinator=coordinator,
                    name=appliance.name,
                    config_entry=entry,
                    pnc_id=appliance.pnc_id,
                    entity_type=LIGHT,
                    entity_name="hood_light",
                    entity_attr=_LIGHT_INTENSITY_ATTR,
                    entity_source=None,
                    capability=_live_capability(appliance, _LIGHT_INTENSITY_ATTR) or {},
                    unit=None,
                    device_class=None,
                    entity_category=None,
                    icon="mdi:lightbulb",
                    catalog_entry=None,
                    translation_key="hood_light",
                )
            )

        # Pure on/off OV/SO cavity lights deliberately remain switches. Exposing
        # them in the light domain would make room-wide light commands activate
        # appliance cavities unexpectedly.
        return entities

    async_setup_appliance_entities(hass, entry, async_add_entities, _build_entities, add_empty_initial=True)


class ElectroluxLight(ElectroluxEntity, LightEntity):
    """Additive feature-rich light entity for an Electrolux hood."""

    def __init__(self, *args: Any, translation_key: str, **kwargs: Any) -> None:
        """Initialize a native Electrolux light."""
        super().__init__(*args, **kwargs)
        self._attr_translation_key = translation_key
        self._supports_color_temperature = (
            _writable_capability(
                self.get_appliance,
                _LIGHT_COLOR_TEMPERATURE_ATTR,
                {"number", "int", "integer"},
            )
            is not None
        )
        if self._supports_color_temperature:
            self._attr_supported_color_modes = {ColorMode.COLOR_TEMP}
            self._attr_color_mode = ColorMode.COLOR_TEMP
            self._attr_min_color_temp_kelvin = _COLOR_KELVIN_RANGE[0]
            self._attr_max_color_temp_kelvin = _COLOR_KELVIN_RANGE[1]
        else:
            self._attr_supported_color_modes = {ColorMode.BRIGHTNESS}
            self._attr_color_mode = ColorMode.BRIGHTNESS

    @property
    def entity_domain(self) -> str:
        """Return the Home Assistant entity domain."""
        return LIGHT

    @property
    def unique_id(self) -> str:
        """Keep the composite entity distinct from existing switch/number controls."""
        return f"{super().unique_id}-native-light"

    @property
    def is_on(self) -> bool | None:
        """Return whether the light is on."""
        if not self.is_connected():
            return None
        intensity = self._reported_number(_LIGHT_INTENSITY_ATTR)
        return None if intensity is None else intensity > 0

    @property
    def brightness(self) -> int | None:
        """Return the hood light's brightness from 0 to 255."""
        if not self.is_connected():
            return None
        intensity = self._reported_number(_LIGHT_INTENSITY_ATTR)
        return None if intensity is None else value_to_brightness(_BRIGHTNESS_SCALE, intensity)

    @property
    def color_temp_kelvin(self) -> int | None:
        """Return the hood light's temperature in Kelvin."""
        if not self._supports_color_temperature or not self.is_connected():
            return None
        return _api_color_to_kelvin(self._reported_number(_LIGHT_COLOR_TEMPERATURE_ATTR))

    @property
    def color_mode(self) -> ColorMode:
        """Return the supported light color mode."""
        return ColorMode.COLOR_TEMP if self._supports_color_temperature else ColorMode.BRIGHTNESS

    @property
    def supported_color_modes(self) -> set[ColorMode]:
        """Return the supported light color modes."""
        return {self.color_mode}

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on the light and optionally set brightness/color temperature."""
        self._raise_if_offline()
        brightness = kwargs.get(ATTR_BRIGHTNESS)
        if brightness == 0:
            await self.async_turn_off()
            return

        if brightness is not None:
            intensity = round(brightness_to_value(_BRIGHTNESS_SCALE, int(brightness)))
            await self._async_set_numeric_light_value(_LIGHT_INTENSITY_ATTR, intensity)
        elif not self.is_on:
            await self._async_set_numeric_light_value(
                _LIGHT_INTENSITY_ATTR,
                _DEFAULT_HOOD_BRIGHTNESS,
            )

        if self._supports_color_temperature and (color_temp := kwargs.get(ATTR_COLOR_TEMP_KELVIN)) is not None:
            api_color = _kelvin_to_api_color(int(color_temp))
            await self._async_set_numeric_light_value(
                _LIGHT_COLOR_TEMPERATURE_ATTR,
                api_color,
            )

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off the light."""
        self._raise_if_offline()
        intensity = self._reported_number(_LIGHT_INTENSITY_ATTR)
        if intensity != 0:
            await self._async_set_numeric_light_value(_LIGHT_INTENSITY_ATTR, 0)

    def _reported_number(self, attr_name: str) -> float | None:
        """Return a reported numeric light property."""
        value = self.get_state_attr(attr_name)
        if isinstance(value, bool) or not isinstance(value, int | float):
            return None
        return float(value)

    def _require_capability(self, path: str) -> dict[str, Any]:
        """Return a live capability or raise a translated command error."""
        capability = _writable_capability(self.get_appliance, path, {"number", "int", "integer"})
        if capability is None:
            raise HomeAssistantError(
                f"Light capability '{path}' is unavailable for this appliance.",
                translation_domain=DOMAIN,
                translation_key="command_not_supported_by_model",
                translation_placeholders={"attr": path, "model": str(self.get_appliance.model)},
            )
        return capability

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

    async def _async_set_numeric_light_value(self, attr_name: str, value: int) -> None:
        """Set one hood light numeric property."""
        capability = self._require_capability(attr_name)
        command_value = format_command_for_appliance(capability, attr_name, value)
        current = self._reported_number(attr_name)
        if current is not None and current == command_value:
            return

        await self._async_execute_light_command(attr_name, command_value, capability)

    async def _async_execute_light_command(
        self,
        attr_name: str,
        command_value: Any,
        capability: dict[str, Any],
    ) -> None:
        """Execute a light command and refresh every sibling that reads the value."""
        command = {attr_name: command_value}

        await execute_command_with_error_handling(
            self.api,
            self.pnc_id,
            command,
            attr_name,
            _LOGGER,
            capability,
        )
        self._apply_optimistic_update(attr_name, command_value)
        coordinator = cast(ElectroluxCoordinator, self.coordinator)
        coordinator.async_set_updated_data(self.coordinator.data)
        coordinator._schedule_state_refresh(self.pnc_id)


def _api_color_to_kelvin(value: float | None) -> int | None:
    """Map the API's 0..100 light color scale to Kelvin."""
    if value is None:
        return None
    clamped = max(_COLOR_SCALE[0], min(_COLOR_SCALE[1], value))
    return round(
        _COLOR_KELVIN_RANGE[0]
        + ((clamped - _COLOR_SCALE[0]) / (_COLOR_SCALE[1] - _COLOR_SCALE[0]))
        * (_COLOR_KELVIN_RANGE[1] - _COLOR_KELVIN_RANGE[0])
    )


def _kelvin_to_api_color(value: int) -> int:
    """Map a Kelvin temperature back to the API's 0..100 scale."""
    clamped = max(_COLOR_KELVIN_RANGE[0], min(_COLOR_KELVIN_RANGE[1], value))
    return round(
        _COLOR_SCALE[0]
        + ((clamped - _COLOR_KELVIN_RANGE[0]) / (_COLOR_KELVIN_RANGE[1] - _COLOR_KELVIN_RANGE[0]))
        * (_COLOR_SCALE[1] - _COLOR_SCALE[0])
    )
