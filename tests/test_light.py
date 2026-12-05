"""Tests for native Electrolux light entities."""

import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.light import ATTR_BRIGHTNESS, ATTR_COLOR_TEMP_KELVIN, ColorMode
from homeassistant.exceptions import HomeAssistantError

from custom_components.electrolux_custom.const import LIGHT
from custom_components.electrolux_custom.light import (
    ElectroluxLight,
    _api_color_to_kelvin,
    _kelvin_to_api_color,
    _supports_hood_light,
    async_setup_entry,
)
from custom_components.electrolux_custom.models import Appliance, Appliances

HOOD_CAPABILITIES = {
    "lightIntensity": {
        "access": "readwrite",
        "type": "number",
        "min": 0,
        "max": 100,
        "step": 1,
    },
    "lightColorTemperature": {
        "access": "readwrite",
        "type": "number",
        "min": 0,
        "max": 100,
        "step": 1,
    },
}


def _make_light(
    appliance_type: str,
    capabilities: dict[str, Any],
    reported: dict[str, Any],
    *,
    entity_attr: str,
    entity_source: str | None,
    translation_key: str,
) -> tuple[ElectroluxLight, Appliance, MagicMock]:
    coordinator = MagicMock()
    coordinator.hass = MagicMock()
    coordinator.config_entry = MagicMock(data={"api_key": "test-key"})
    coordinator.api = MagicMock()
    coordinator.async_set_updated_data = MagicMock()
    coordinator._schedule_state_refresh = MagicMock()

    appliance = Appliance(
        coordinator=coordinator,
        name="Test appliance",
        pnc_id="APPLIANCE_PNC",
        brand="Electrolux",
        model="MODEL",
        appliance_type=appliance_type,
        state={"properties": {"reported": reported}},
    )
    appliance.data = MagicMock(capabilities=capabilities)
    appliance.data.get_capability.side_effect = capabilities.get
    coordinator.data = {"appliances": Appliances({"APPLIANCE_PNC": appliance})}

    entity = ElectroluxLight(
        coordinator=coordinator,
        name=appliance.name,
        config_entry=coordinator.config_entry,
        pnc_id=appliance.pnc_id,
        entity_type=LIGHT,
        entity_name=translation_key,
        entity_attr=entity_attr,
        entity_source=entity_source,
        capability=_capability_for_path(capabilities, entity_source, entity_attr),
        unit=None,
        device_class=None,
        entity_category=None,
        icon="mdi:lightbulb",
        catalog_entry=None,
        translation_key=translation_key,
    )
    entity.hass = coordinator.hass
    entity.appliance_status = appliance.state
    entity.reported_state = appliance.reported_state
    return entity, appliance, coordinator


def _capability_for_path(capabilities: dict[str, Any], source: str | None, attr: str) -> dict[str, Any]:
    path = f"{source}/{attr}" if source else attr
    node: Any = capabilities
    for part in path.split("/"):
        if not isinstance(node, dict):
            return {}
        node = node.get(part, {})
    return node if isinstance(node, dict) else {}


def _make_hood_light(
    reported: dict[str, Any] | None = None,
    capabilities: dict[str, Any] | None = None,
) -> tuple[ElectroluxLight, Appliance, MagicMock]:
    return _make_light(
        "HD",
        capabilities or HOOD_CAPABILITIES,
        reported
        or {
            "lightIntensity": 100,
            "lightColorTemperature": 17,
            "connectivityState": "connected",
        },
        entity_attr="lightIntensity",
        entity_source=None,
        translation_key="hood_light",
    )


class TestNativeLightSetup:
    def test_hood_requires_writable_intensity(self):
        _, appliance, _ = _make_hood_light()
        assert _supports_hood_light(appliance)

        appliance.data.capabilities = {}
        appliance.data.get_capability.side_effect = {}.get
        assert not _supports_hood_light(appliance)

    @pytest.mark.parametrize(
        "capability",
        [
            {"access": "read", "type": "number", "min": 0, "max": 100, "step": 1},
            {"access": "readwrite", "type": "string"},
            {"access": "readwrite", "type": "number", "disabled": True},
        ],
    )
    def test_hood_rejects_unusable_capability(self, capability):
        capabilities = {**HOOD_CAPABILITIES, "lightIntensity": capability}
        _, appliance, _ = _make_hood_light(capabilities=capabilities)

        assert not _supports_hood_light(appliance)

    def test_brightness_only_hood_is_supported(self):
        entity, appliance, _ = _make_hood_light(capabilities={"lightIntensity": HOOD_CAPABILITIES["lightIntensity"]})

        assert _supports_hood_light(appliance)
        assert entity.supported_color_modes == {ColorMode.BRIGHTNESS}
        assert entity.color_temp_kelvin is None

    @pytest.mark.asyncio
    async def test_setup_adds_only_hood_and_excludes_pure_onoff_cavity_lights(self):
        coordinator = MagicMock()
        coordinator.hass = MagicMock()
        coordinator.config_entry = MagicMock()
        entry = MagicMock(runtime_data=coordinator, entry_id="entry_1")

        hd = Appliance(
            coordinator=coordinator,
            name="Hood",
            pnc_id="HD_PNC",
            brand="Electrolux",
            model="HD",
            appliance_type="HD",
            state={"properties": {"reported": {"connectivityState": "connected"}}},
        )
        hd.data = MagicMock(capabilities=HOOD_CAPABILITIES)
        hd.data.get_capability.side_effect = HOOD_CAPABILITIES.get

        ov = Appliance(
            coordinator=coordinator,
            name="Oven",
            pnc_id="OV_PNC",
            brand="Electrolux",
            model="OV",
            appliance_type="OV",
            state={"properties": {"reported": {"cavityLight": False, "connectivityState": "connected"}}},
        )
        ov_caps = {
            "cavityLight": {
                "access": "readwrite",
                "type": "boolean",
                "values": {"OFF": {}, "ON": {}},
            }
        }
        ov.data = MagicMock(capabilities=ov_caps)
        ov.data.get_capability.side_effect = ov_caps.get

        so = Appliance(
            coordinator=coordinator,
            name="Oven",
            pnc_id="SO_PNC",
            brand="Electrolux",
            model="SO",
            appliance_type="SO",
            state={"properties": {"reported": {"connectivityState": "connected"}}},
        )
        so_caps = {
            "upperOven": {
                "cavityLight": {
                    "access": "readwrite",
                    "type": "boolean",
                    "values": {"OFF": {}, "ON": {}},
                }
            }
        }
        so.data = MagicMock(capabilities=so_caps)
        so.data.get_capability.side_effect = lambda path: None

        coordinator.data = {"appliances": Appliances({"HD_PNC": hd, "OV_PNC": ov, "SO_PNC": so})}
        add_entities = MagicMock()

        with patch(
            "custom_components.electrolux_custom.discovery.async_dispatcher_connect",
            return_value=MagicMock(),
        ):
            await async_setup_entry(coordinator.hass, entry, add_entities)

        added = add_entities.call_args.args[0]
        assert len(added) == 1
        assert added[0].translation_key == "hood_light"


class TestNativeLightState:
    def test_hood_state_and_color_attributes(self):
        entity, _, _ = _make_hood_light()
        entity._attr_translation_key = None

        assert entity.entity_domain == "light"
        assert entity.is_on is True
        assert entity.brightness == 255
        assert entity.color_temp_kelvin == _api_color_to_kelvin(17)
        assert entity.color_mode == ColorMode.COLOR_TEMP
        assert entity.supported_color_modes == {ColorMode.COLOR_TEMP}
        assert entity.min_color_temp_kelvin == 2200
        assert entity.max_color_temp_kelvin == 6500

    def test_hood_off_has_minimum_home_assistant_brightness(self):
        entity, _, _ = _make_hood_light(
            reported={
                "lightIntensity": 0,
                "lightColorTemperature": 17,
                "connectivityState": "connected",
            }
        )

        assert entity.is_on is False
        assert entity.brightness == 1

    def test_offline_hood_state_is_unknown(self):
        entity, _, _ = _make_hood_light(
            reported={
                "lightIntensity": 100,
                "lightColorTemperature": 17,
                "connectivityState": "disconnected",
            }
        )

        assert entity.is_on is None
        assert entity.brightness is None
        assert entity.color_temp_kelvin is None

    def test_unique_id_does_not_collide_with_existing_capability_entity(self):
        entity, _, _ = _make_hood_light()

        assert entity.unique_id.endswith("-native-light")

    def test_real_state_calculation_has_valid_light_attributes(self):
        entity, _, _ = _make_hood_light()
        entity._attr_translation_key = None

        state = entity._async_calculate_state()

        assert state.state == "on"
        assert state.attributes["supported_color_modes"] == ["color_temp"]
        assert state.attributes["brightness"] == 255
        assert state.attributes["color_temp_kelvin"] == _api_color_to_kelvin(17)


class TestNativeLightCommands:
    @pytest.mark.asyncio
    async def test_hood_turn_on_uses_safe_default_brightness(self):
        entity, appliance, coordinator = _make_hood_light(
            reported={
                "lightIntensity": 0,
                "lightColorTemperature": 17,
                "connectivityState": "connected",
            }
        )

        with patch(
            "custom_components.electrolux_custom.light.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as execute:
            await entity.async_turn_on()

        assert execute.await_args_list[0].args[2] == {"lightIntensity": 70}
        assert appliance.reported_state["lightIntensity"] == 70
        coordinator.async_set_updated_data.assert_called_once()

    @pytest.mark.asyncio
    async def test_hood_turn_on_maps_brightness_and_color_to_api_values(self):
        entity, appliance, coordinator = _make_hood_light(
            reported={
                "lightIntensity": 0,
                "lightColorTemperature": 17,
                "connectivityState": "connected",
            }
        )

        with patch(
            "custom_components.electrolux_custom.light.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as execute:
            await entity.async_turn_on(
                **{
                    ATTR_BRIGHTNESS: 128,
                    ATTR_COLOR_TEMP_KELVIN: 4350,
                }
            )

        assert [call.args[2] for call in execute.await_args_list] == [
            {"lightIntensity": 50},
            {"lightColorTemperature": 50},
        ]
        assert appliance.reported_state["lightIntensity"] == 50
        assert appliance.reported_state["lightColorTemperature"] == 50
        assert coordinator.async_set_updated_data.call_count == 2

    @pytest.mark.asyncio
    async def test_hood_turn_on_does_not_repeat_unchanged_values(self):
        entity, _, coordinator = _make_hood_light()

        with patch(
            "custom_components.electrolux_custom.light.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as execute:
            await entity.async_turn_on()

        execute.assert_not_awaited()
        coordinator.async_set_updated_data.assert_not_called()

    @pytest.mark.asyncio
    async def test_hood_turn_off_sends_zero_and_updates_siblings(self):
        entity, appliance, coordinator = _make_hood_light()

        with patch(
            "custom_components.electrolux_custom.light.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as execute:
            await entity.async_turn_off()

        assert execute.await_args is not None
        assert execute.await_args.args[2] == {"lightIntensity": 0}
        assert appliance.reported_state["lightIntensity"] == 0
        coordinator.async_set_updated_data.assert_called_once()

    @pytest.mark.asyncio
    async def test_hood_turn_on_brightness_zero_turns_off(self):
        entity, _, _ = _make_hood_light()

        with patch(
            "custom_components.electrolux_custom.light.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as execute:
            await entity.async_turn_on(**{ATTR_BRIGHTNESS: 0})

        assert execute.await_args is not None
        assert execute.await_args.args[2] == {"lightIntensity": 0}

    @pytest.mark.asyncio
    async def test_writes_rejected_while_offline(self):
        entity, _, _ = _make_hood_light()
        entity.reported_state["connectivityState"] = "disconnected"

        with pytest.raises(HomeAssistantError, match="offline"):
            await entity.async_turn_on()

    @pytest.mark.asyncio
    async def test_writes_rejected_when_capability_is_disabled_now(self):
        entity, _, _ = _make_hood_light()
        entity.get_appliance.data.capabilities["lightIntensity"]["disabled"] = True

        with pytest.raises(HomeAssistantError, match="unavailable"):
            await entity.async_turn_on(**{ATTR_BRIGHTNESS: 128})

    @pytest.mark.asyncio
    async def test_writes_rejected_when_capability_becomes_read_only(self):
        entity, _, _ = _make_hood_light()
        entity.get_appliance.data.capabilities["lightIntensity"]["access"] = "read"

        with pytest.raises(HomeAssistantError, match="unavailable"):
            await entity.async_turn_off()


def test_color_temperature_mapping_round_trips():
    for value in (0, 17, 50, 100):
        kelvin = _api_color_to_kelvin(value)
        assert kelvin is not None
        assert abs(_kelvin_to_api_color(kelvin) - value) <= 1

    assert _kelvin_to_api_color(2000) == 0
    assert _kelvin_to_api_color(7000) == 100


def test_translation_keys_exist_in_source_and_english():
    folder = Path(__file__).resolve().parent.parent / "custom_components" / "electrolux_custom"
    keys = {
        "hood_light",
    }
    for filename in ("strings.json", "translations/en.json"):
        data = json.loads((folder / filename).read_text(encoding="utf-8"))
        assert keys <= data["entity"]["light"].keys()
