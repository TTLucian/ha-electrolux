"""Light platform for Electrolux hoods and ovens."""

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
_OVEN_TYPE = "OV"
_STRUCTURED_OVEN_TYPE = "SO"
_STRUCTURED_OVEN_SOURCES = ("upperOven", "lowerOven")
_LIGHT_INTENSITY_ATTR = "lightIntensity"
_LIGHT_COLOR_TEMPERATURE_ATTR = "lightColorTemperature"
_CAVITY_LIGHT_ATTR = "cavityLight"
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
    """Return whether the appliance exposes a writable hood light."""
    return appliance.appliance_type == _HOOD_TYPE and all(
        _writable_capability(appliance, attr, {"number", "int", "integer"}) is not None
        for attr in (_LIGHT_INTENSITY_ATTR, _LIGHT_COLOR_TEMPERATURE_ATTR)
    )


def _structured_oven_light_sources(appliance: Any) -> list[str]:
    """Return known structured-oven cavity sources with writable lights."""
    if appliance.appliance_type != _STRUCTURED_OVEN_TYPE:
        return []
    return [
        source
        for source in _STRUCTURED_OVEN_SOURCES
        if _writable_capability(
            appliance,
            f"{source}/{_CAVITY_LIGHT_ATTR}",
            {"boolean", "string"},
        )
        is not None
    ]


def _supports_oven_light(appliance: Any) -> bool:
    """Return whether a regular oven exposes a writable cavity light."""
    return appliance.appliance_type == _OVEN_TYPE and (
        _writable_capability(appliance, _CAVITY_LIGHT_ATTR, {"boolean", "string"}) is not None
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
                    light_kind="hood",
                    translation_key="hood_light",
                )
            )

        if _supports_oven_light(appliance):
            entities.append(
                ElectroluxLight(
                    coordinator=coordinator,
                    name=appliance.name,
                    config_entry=entry,
                    pnc_id=appliance.pnc_id,
                    entity_type=LIGHT,
                    entity_name="cavity_light",
                    entity_attr=_CAVITY_LIGHT_ATTR,
                    entity_source=None,
                    capability=_live_capability(appliance, _CAVITY_LIGHT_ATTR) or {},
                    unit=None,
                    device_class=None,
                    entity_category=None,
                    icon="mdi:lightbulb",
                    catalog_entry=None,
                    light_kind="cavity",
                    translation_key="cavity_light",
                )
            )

        for source in _structured_oven_light_sources(appliance):
            entities.append(
                ElectroluxLight(
                    coordinator=coordinator,
                    name=appliance.name,
                    config_entry=entry,
                    pnc_id=appliance.pnc_id,
                    entity_type=LIGHT,
                    entity_name=f"{source}_cavity_light",
                    entity_attr=_CAVITY_LIGHT_ATTR,
                    entity_source=source,
                    capability=_live_capability(appliance, f"{source}/{_CAVITY_LIGHT_ATTR}") or {},
                    unit=None,
                    device_class=None,
                    entity_category=None,
                    icon="mdi:lightbulb",
                    catalog_entry=None,
                    light_kind="cavity",
                    translation_key=f"{source.removesuffix('Oven').lower()}_oven_cavity_light",
                )
            )
        return entities

    async_setup_appliance_entities(hass, entry, async_add_entities, _build_entities, add_empty_initial=True)


class ElectroluxLight(ElectroluxEntity, LightEntity):
    """Additive light entity for one hood or oven light."""

    def __init__(self, *args: Any, light_kind: str, translation_key: str, **kwargs: Any) -> None:
        """Initialize a native Electrolux light."""
        super().__init__(*args, **kwargs)
        self._light_kind = light_kind
        self._attr_translation_key = translation_key
        if light_kind == "hood":
            self._attr_supported_color_modes = {ColorMode.COLOR_TEMP}
            self._attr_color_mode = ColorMode.COLOR_TEMP
            self._attr_min_color_temp_kelvin = _COLOR_KELVIN_RANGE[0]
            self._attr_max_color_temp_kelvin = _COLOR_KELVIN_RANGE[1]
        else:
            self._attr_supported_color_modes = {ColorMode.ONOFF}
            self._attr_color_mode = ColorMode.ONOFF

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
        if self._light_kind == "hood":
            intensity = self._reported_number(_LIGHT_INTENSITY_ATTR)
            return None if intensity is None else intensity > 0
        value = self.get_state_attr(self._cavity_light_path)
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.casefold() == "on"
        return None

    @property
    def brightness(self) -> int | None:
        """Return the hood light's brightness from 0 to 255."""
        if self._light_kind != "hood" or not self.is_connected():
            return None
        intensity = self._reported_number(_LIGHT_INTENSITY_ATTR)
        return None if intensity is None else value_to_brightness(_BRIGHTNESS_SCALE, intensity)

    @property
    def color_temp_kelvin(self) -> int | None:
        """Return the hood light's temperature in Kelvin."""
        if self._light_kind != "hood" or not self.is_connected():
            return None
        return _api_color_to_kelvin(self._reported_number(_LIGHT_COLOR_TEMPERATURE_ATTR))

    @property
    def color_mode(self) -> ColorMode:
        """Return the supported light color mode."""
        return ColorMode.COLOR_TEMP if self._light_kind == "hood" else ColorMode.ONOFF

    @property
    def supported_color_modes(self) -> set[ColorMode]:
        """Return the supported light color modes."""
        return {self.color_mode}

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on the light and optionally set brightness/color temperature."""
        self._raise_if_offline()
        if self._light_kind == "hood":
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

            if (color_temp := kwargs.get(ATTR_COLOR_TEMP_KELVIN)) is not None:
                api_color = _kelvin_to_api_color(int(color_temp))
                await self._async_set_numeric_light_value(
                    _LIGHT_COLOR_TEMPERATURE_ATTR,
                    api_color,
                )
            return

        if self.is_on is not True:
            await self._async_set_cavity_light(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off the light."""
        self._raise_if_offline()
        if self._light_kind == "hood":
            intensity = self._reported_number(_LIGHT_INTENSITY_ATTR)
            if intensity != 0:
                await self._async_set_numeric_light_value(_LIGHT_INTENSITY_ATTR, 0)
            return
        if self.is_on is not False:
            await self._async_set_cavity_light(False)

    @property
    def _cavity_light_path(self) -> str:
        """Return the reported-state path for an oven cavity light."""
        return f"{self.entity_source}/{_CAVITY_LIGHT_ATTR}" if self.entity_source else _CAVITY_LIGHT_ATTR

    def _reported_number(self, attr_name: str) -> float | None:
        """Return a reported numeric light property."""
        value = self.get_state_attr(attr_name)
        if isinstance(value, bool) or not isinstance(value, int | float):
            return None
        return float(value)

    def _require_capability(self, path: str) -> dict[str, Any]:
        """Return a live capability or raise a translated command error."""
        expected_types = (
            {"boolean", "string"} if path.rsplit("/", 1)[-1] == _CAVITY_LIGHT_ATTR else {"number", "int", "integer"}
        )
        capability = _writable_capability(self.get_appliance, path, expected_types)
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

    async def _async_set_cavity_light(self, value: bool) -> None:
        """Set a regular or structured oven cavity light."""
        path = self._cavity_light_path
        capability = self._require_capability(path)
        command_value = format_command_for_appliance(capability, _CAVITY_LIGHT_ATTR, value)
        await self._async_execute_light_command(_CAVITY_LIGHT_ATTR, command_value, capability)

    async def _async_execute_light_command(
        self,
        attr_name: str,
        command_value: Any,
        capability: dict[str, Any],
    ) -> None:
        """Execute a light command and refresh every sibling that reads the value."""
        command: dict[str, Any]
        if self.entity_source:
            command = {self.entity_source: {attr_name: command_value}}
        else:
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
