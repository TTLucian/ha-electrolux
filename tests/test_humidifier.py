"""Tests for the native Electrolux dehumidifier entity."""

import json
from pathlib import Path
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.humidifier import (
    HumidifierDeviceClass,
    HumidifierEntityFeature,
)
from homeassistant.exceptions import HomeAssistantError

from custom_components.electrolux_custom.const import HUMIDIFIER
from custom_components.electrolux_custom.humidifier import (
    ElectroluxHumidifier,
    _supports_native_dehumidifier,
    async_setup_entry,
)
from custom_components.electrolux_custom.models import Appliance, Appliances

DH_CAPABILITIES = {
    "executeCommand": {
        "access": "write",
        "type": "string",
        "values": {"OFF": {}, "ON": {}},
    },
    "mode": {
        "access": "readwrite",
        "type": "string",
        "values": {
            "AUTO": {},
            "CONTINUOUS": {},
            "DRY": {},
            "OFF": {"disabled": True},
            "QUIET": {},
        },
        "triggers": [
            {
                "condition": {"operand_1": "value", "operand_2": "DRY", "operator": "eq"},
                "action": {"targetHumidity": {"disabled": False}},
            },
            {
                "condition": {"operand_1": "value", "operand_2": "DRY", "operator": "ne"},
                "action": {"targetHumidity": {"disabled": True}},
            },
        ],
    },
    "targetHumidity": {
        "access": "readwrite",
        "type": "number",
        "min": 35,
        "max": 85,
        "step": 5,
    },
    "sensorHumidity": {"access": "read", "type": "number"},
}
DH_MODE_CAPABILITY = cast(dict[str, Any], DH_CAPABILITIES["mode"])
DH_TARGET_HUMIDITY_CAPABILITY = cast(dict[str, Any], DH_CAPABILITIES["targetHumidity"])
HUSKY_CAPABILITIES = {
    **DH_CAPABILITIES,
    "executeCommand": {
        "access": "readwrite",
        "type": "string",
        "values": {"ON": {}, "OFF": {}},
    },
    "mode": {
        "access": "readwrite",
        "type": "string",
        "values": {
            "AUTO": {},
            "QUIET": {},
            "CONTINUOUS": {},
            "DRY": {},
            "FANONLY": {},
            "OFF": {"disabled": True},
        },
        "triggers": [
            {
                "condition": {"operand_1": "value", "operand_2": mode, "operator": "eq"},
                "action": {"targetHumidity": {"disabled": disabled}},
            }
            for mode, disabled in [
                ("DRY", False),
                ("CONTINUOUS", False),
                ("QUIET", True),
                ("FANONLY", True),
                ("AUTO", True),
            ]
        ],
    },
}


def _make_humidifier(
    appliance_type: str = "DH",
    reported: dict | None = None,
    capabilities: dict | None = None,
) -> tuple[ElectroluxHumidifier, Appliance, MagicMock]:
    coordinator = MagicMock()
    coordinator.hass = MagicMock()
    coordinator.config_entry = MagicMock()
    coordinator.config_entry.data = {"api_key": "test-key"}
    coordinator.api = MagicMock()
    coordinator.async_set_updated_data = MagicMock()

    appliance = Appliance(
        coordinator=coordinator,
        name="Dehumidifier",
        pnc_id="DH_PNC",
        brand="Electrolux",
        model="950133061",
        appliance_type=appliance_type,
        state={
            "properties": {
                "reported": reported
                or {
                    "applianceState": "OFF",
                    "mode": "AUTO",
                    "targetHumidity": 35,
                    "sensorHumidity": 55,
                    "connectivityState": "connected",
                }
            }
        },
    )
    live_capabilities = capabilities or DH_CAPABILITIES
    appliance.data = MagicMock()
    appliance.data.capabilities = live_capabilities
    appliance.data.get_capability.side_effect = live_capabilities.get
    coordinator.data = {"appliances": Appliances({"DH_PNC": appliance})}

    entity = ElectroluxHumidifier(
        coordinator=coordinator,
        name=appliance.name,
        config_entry=coordinator.config_entry,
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
    entity.hass = coordinator.hass
    entity.appliance_status = appliance.state
    entity.reported_state = appliance.reported_state
    return entity, appliance, coordinator


class TestNativeDehumidifierSetup:
    @pytest.mark.parametrize("appliance_type", ["DH", "Husky"])
    def test_supports_verified_dehumidifier_types(self, appliance_type):
        _, appliance, _ = _make_humidifier(appliance_type=appliance_type)

        assert _supports_native_dehumidifier(appliance)

    def test_does_not_support_other_appliance_types(self):
        _, appliance, _ = _make_humidifier(appliance_type="AC")

        assert not _supports_native_dehumidifier(appliance)

    def test_requires_complete_writable_contract(self):
        capabilities = {
            **DH_CAPABILITIES,
            "executeCommand": {"access": "read", "type": "string", "values": {"ON": {}, "OFF": {}}},
        }
        _, appliance, _ = _make_humidifier(capabilities=capabilities)

        assert not _supports_native_dehumidifier(appliance)

    def test_rejects_disabled_power_values(self):
        capabilities = {
            **DH_CAPABILITIES,
            "executeCommand": {
                "access": "readwrite",
                "type": "string",
                "values": {"ON": {"disabled": True}, "OFF": {}},
            },
        }
        _, appliance, _ = _make_humidifier(capabilities=capabilities)

        assert not _supports_native_dehumidifier(appliance)

    @pytest.mark.asyncio
    async def test_setup_adds_composite_without_replacing_existing_entities(self):
        _, appliance, coordinator = _make_humidifier()
        existing_entity = MagicMock()
        appliance.entities = [existing_entity]
        entry = MagicMock(runtime_data=coordinator, entry_id="entry_1")
        add_entities = MagicMock()

        with patch(
            "custom_components.electrolux_custom.discovery.async_dispatcher_connect",
            return_value=MagicMock(),
        ):
            await async_setup_entry(coordinator.hass, entry, add_entities)

        added = add_entities.call_args.args[0]
        assert len(added) == 1
        assert isinstance(added[0], ElectroluxHumidifier)
        assert added[0].pnc_id == appliance.pnc_id
        assert appliance.entities == [existing_entity]


class TestNativeDehumidifierState:
    def test_static_properties_and_limits(self):
        entity, _, _ = _make_humidifier()

        assert entity.entity_domain == "humidifier"
        assert entity.device_class == HumidifierDeviceClass.DEHUMIDIFIER
        assert entity.min_humidity == 35
        assert entity.max_humidity == 85
        assert entity.target_humidity_step == 5
        assert entity.supported_features & HumidifierEntityFeature.MODES

    @pytest.mark.parametrize(
        ("reported", "expected"),
        [("RUNNING", True), ("running", True), ("OFF", False), ("off", False), ("unknown", None)],
    )
    def test_power_state_is_case_insensitive(self, reported, expected):
        entity, _, _ = _make_humidifier(
            reported={
                "applianceState": reported,
                "mode": "AUTO",
                "targetHumidity": 35,
                "sensorHumidity": 55,
                "connectivityState": "connected",
            }
        )

        assert entity.is_on is expected

    def test_offline_state_is_unknown(self):
        entity, _, _ = _make_humidifier(
            reported={
                "applianceState": "RUNNING",
                "mode": "DRY",
                "targetHumidity": 35,
                "sensorHumidity": 55,
                "connectivityState": "disconnected",
            }
        )

        assert entity.is_on is None
        assert entity.mode is None
        assert entity.current_humidity is None
        assert entity.target_humidity is None

    def test_humidity_and_canonical_mode_are_reported(self):
        entity, _, _ = _make_humidifier(
            reported={
                "applianceState": "running",
                "mode": "continuous",
                "targetHumidity": 50,
                "sensorHumidity": 52,
                "connectivityState": None,
            }
        )

        assert entity.current_humidity == 52
        assert entity.target_humidity == 50
        assert entity.mode == "CONTINUOUS"
        assert entity.available_modes is not None
        assert "OFF" not in entity.available_modes
        assert entity.action is not None
        assert entity.action.value == "drying"

    def test_fan_only_reports_idle_action(self):
        entity, _, _ = _make_humidifier(
            appliance_type="Husky",
            capabilities=HUSKY_CAPABILITIES,
            reported={
                "applianceState": "running",
                "mode": "fanonly",
                "targetHumidity": 50,
                "sensorHumidity": 55,
                "connectivityState": "connected",
            },
        )

        assert entity.action is not None
        assert entity.action.value == "idle"

    def test_missing_mode_capability_drops_modes_feature(self):
        capabilities = {key: value for key, value in DH_CAPABILITIES.items() if key != "mode"}
        entity, _, _ = _make_humidifier(capabilities=capabilities)

        assert entity.available_modes is None
        assert not entity.supported_features & HumidifierEntityFeature.MODES

    def test_home_assistant_capability_and_state_attributes_are_complete(self):
        entity, _, _ = _make_humidifier(
            reported={
                "applianceState": "RUNNING",
                "mode": "DRY",
                "targetHumidity": 50,
                "sensorHumidity": 55,
                "connectivityState": "connected",
            }
        )

        capability_attributes = entity.capability_attributes
        assert capability_attributes["min_humidity"] == 35
        assert capability_attributes["max_humidity"] == 85
        assert capability_attributes["target_humidity_step"] == 5
        assert "OFF" not in capability_attributes["available_modes"]

        state_attributes = entity.state_attributes
        assert state_attributes["current_humidity"] == 55
        assert state_attributes["humidity"] == 50
        assert state_attributes["mode"] == "DRY"
        assert state_attributes["action"] == "drying"


class TestNativeDehumidifierCommands:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("turn_on", "reported", "expected_state"), [(True, "OFF", "RUNNING"), (False, "running", "off")]
    )
    async def test_power_commands_are_flat_and_optimistic(self, turn_on, reported, expected_state):
        entity, appliance, coordinator = _make_humidifier(
            reported={
                "applianceState": reported,
                "mode": "AUTO",
                "targetHumidity": 35,
                "sensorHumidity": 55,
                "connectivityState": "connected",
            }
        )

        with patch(
            "custom_components.electrolux_custom.humidifier.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as execute:
            await (entity.async_turn_on() if turn_on else entity.async_turn_off())

        command = execute.await_args
        assert command is not None
        expected = "ON" if turn_on else "OFF"
        assert command.args[2] == {"executeCommand": expected}
        assert appliance.reported_state["applianceState"] == expected_state
        coordinator.async_set_updated_data.assert_called_once()

    @pytest.mark.asyncio
    async def test_set_humidity_rounds_to_live_step_and_updates_optimistically(self):
        entity, appliance, coordinator = _make_humidifier(
            reported={
                "applianceState": "RUNNING",
                "mode": "DRY",
                "targetHumidity": 35,
                "sensorHumidity": 55,
                "connectivityState": "connected",
            }
        )

        with patch(
            "custom_components.electrolux_custom.humidifier.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as execute:
            await entity.async_set_humidity(53)

        command = execute.await_args
        assert command is not None
        assert command.args[2] == {"targetHumidity": 55}
        assert appliance.reported_state["targetHumidity"] == 55
        coordinator.async_set_updated_data.assert_called_once()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("mode", ["AUTO", "QUIET"])
    async def test_set_humidity_rejected_when_mode_trigger_disables_it(self, mode):
        entity, _, _ = _make_humidifier(
            reported={
                "applianceState": "RUNNING",
                "mode": mode,
                "targetHumidity": 35,
                "sensorHumidity": 55,
                "connectivityState": "connected",
            }
        )

        with pytest.raises(HomeAssistantError, match="current mode"):
            await entity.async_set_humidity(50)

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("mode", "writable"), [("DRY", True), ("CONTINUOUS", True), ("AUTO", False)])
    async def test_husky_trigger_matrix_matches_verified_modes(self, mode, writable):
        entity, _, _ = _make_humidifier(
            appliance_type="Husky",
            capabilities=HUSKY_CAPABILITIES,
            reported={
                "applianceState": "running",
                "mode": mode.lower(),
                "targetHumidity": 35,
                "sensorHumidity": 55,
                "connectivityState": "connected",
            },
        )

        assert entity._target_humidity_writable() is writable

    @pytest.mark.asyncio
    @pytest.mark.parametrize("humidity", [34, 86])
    async def test_set_humidity_rejects_values_outside_live_range(self, humidity):
        entity, _, _ = _make_humidifier(
            reported={
                "applianceState": "RUNNING",
                "mode": "DRY",
                "targetHumidity": 35,
                "sensorHumidity": 55,
                "connectivityState": "connected",
            }
        )

        with pytest.raises(HomeAssistantError):
            await entity.async_set_humidity(humidity)

    @pytest.mark.asyncio
    async def test_set_mode_uses_declared_value_and_rejects_off(self):
        entity, appliance, _ = _make_humidifier()

        with patch(
            "custom_components.electrolux_custom.humidifier.execute_command_with_error_handling",
            new=AsyncMock(),
        ) as execute:
            await entity.async_set_mode("dry")

        assert execute.await_args is not None
        assert execute.await_args.args[2] == {"mode": "DRY"}
        assert appliance.reported_state["mode"] == "DRY"

        with pytest.raises(HomeAssistantError, match="Unsupported mode"):
            await entity.async_set_mode("OFF")

    @pytest.mark.asyncio
    async def test_writes_are_rejected_offline(self):
        entity, _, _ = _make_humidifier(
            reported={
                "applianceState": "RUNNING",
                "mode": "DRY",
                "targetHumidity": 35,
                "sensorHumidity": 55,
                "connectivityState": "disconnected",
            }
        )

        with pytest.raises(HomeAssistantError, match="offline"):
            await entity.async_turn_on()


class TestTargetHumidityTriggerParity:
    """Characterize the existing humidifier trigger-consumer behavior."""

    @staticmethod
    def _entity(
        *,
        mode_capability: Any = DH_MODE_CAPABILITY,
        target_capability: Any = DH_TARGET_HUMIDITY_CAPABILITY,
        mode: Any = "DRY",
    ) -> ElectroluxHumidifier:
        capabilities: dict[str, Any] = {
            key: value for key, value in DH_CAPABILITIES.items() if key not in {"mode", "targetHumidity"}
        }
        capabilities["targetHumidity"] = target_capability
        if mode_capability is not ...:
            capabilities["mode"] = mode_capability
        reported: dict[str, Any] = {
            "applianceState": "RUNNING",
            "targetHumidity": 35,
            "sensorHumidity": 55,
            "connectivityState": "connected",
        }
        if mode is not ...:
            reported["mode"] = mode
        entity, _, _ = _make_humidifier(reported=reported, capabilities=capabilities)
        return entity

    @pytest.mark.parametrize(
        ("mode_capability", "mode"),
        [
            (..., "DRY"),
            ({**DH_MODE_CAPABILITY, "triggers": None}, "DRY"),
            ({**DH_MODE_CAPABILITY, "triggers": {}}, "DRY"),
            ({**DH_MODE_CAPABILITY, "triggers": [None, "invalid", {}]}, "DRY"),
            (DH_MODE_CAPABILITY, ...),
        ],
    )
    def test_missing_or_malformed_mode_inputs_keep_base_behavior(self, mode_capability, mode):
        entity = self._entity(mode_capability=mode_capability, mode=mode)

        assert entity._target_humidity_writable() is True

    @pytest.mark.parametrize(
        ("condition", "matches"),
        [
            (None, False),
            ("invalid", False),
            ({"operand_1": "value", "operator": "eq"}, False),
            ({}, True),
            (
                {
                    "operator": "and",
                    "operand_1": {
                        "operator": "eq",
                        "operand_1": "value",
                        "operand_2": "dry",
                    },
                    "operand_2": {
                        "operator": "ne",
                        "operand_1": "value",
                        "operand_2": "AUTO",
                    },
                },
                True,
            ),
            (
                {
                    "operator": "or",
                    "operand_1": {
                        "operator": "eq",
                        "operand_1": "value",
                        "operand_2": "AUTO",
                    },
                    "operand_2": {
                        "operator": "eq",
                        "operand_1": "value",
                        "operand_2": "DRY",
                    },
                },
                True,
            ),
        ],
    )
    def test_condition_shapes_keep_existing_match_semantics(self, condition, matches):
        mode_capability = {
            **DH_MODE_CAPABILITY,
            "triggers": [
                {
                    "condition": condition,
                    "action": {"targetHumidity": {"disabled": True}},
                }
            ],
        }
        entity = self._entity(mode_capability=mode_capability, mode="dRy")

        assert entity._target_humidity_writable() is (not matches)

    @pytest.mark.parametrize(
        "trigger",
        [
            {"action": {"targetHumidity": {"disabled": True}}},
            {
                "condition": {
                    "operator": "unsupported",
                    "operand_1": "value",
                    "operand_2": "DRY",
                },
                "action": {"targetHumidity": {"disabled": True}},
            },
        ],
    )
    def test_missing_condition_and_unknown_operator_do_not_match(self, trigger):
        mode_capability = {
            **DH_MODE_CAPABILITY,
            "triggers": [trigger],
        }
        entity = self._entity(mode_capability=mode_capability)

        assert entity._target_humidity_writable() is True

    @pytest.mark.parametrize(
        ("operator", "operand_2", "writable"),
        [
            ("eq", "DRY", False),
            ("ne", "dry", True),
            ("ne", "AUTO", False),
        ],
    )
    def test_eq_and_ne_are_case_insensitive(self, operator, operand_2, writable):
        mode_capability = {
            **DH_MODE_CAPABILITY,
            "triggers": [
                {
                    "condition": {
                        "operator": operator,
                        "operand_1": "value",
                        "operand_2": operand_2,
                    },
                    "action": {"targetHumidity": {"disabled": True}},
                }
            ],
        }
        entity = self._entity(mode_capability=mode_capability, mode="dry")

        assert entity._target_humidity_writable() is writable

    @pytest.mark.parametrize(
        ("action_value", "writable"),
        [
            (True, False),
            (False, True),
            (1, False),
            (0, False),
            ("true", False),
            (None, False),
        ],
    )
    def test_only_boolean_disabled_actions_change_writability(self, action_value, writable):
        target_capability = {
            **DH_TARGET_HUMIDITY_CAPABILITY,
            "disabled": True,
        }
        mode_capability = {
            **DH_MODE_CAPABILITY,
            "triggers": [
                {
                    "condition": {
                        "operator": "eq",
                        "operand_1": "value",
                        "operand_2": "DRY",
                    },
                    "action": {"targetHumidity": {"disabled": action_value}},
                }
            ],
        }
        entity = self._entity(
            mode_capability=mode_capability,
            target_capability=target_capability,
        )

        assert entity._target_humidity_writable() is writable

    @pytest.mark.parametrize(
        "action",
        [
            {},
            {"targetHumidity": None},
            {"targetHumidity": "disabled"},
            {"targetHumidity": {}},
            {"other": {"disabled": False}},
        ],
    )
    def test_only_boolean_target_actions_change_writability(self, action):
        mode_capability = {
            **DH_MODE_CAPABILITY,
            "triggers": [
                {
                    "condition": {
                        "operator": "eq",
                        "operand_1": "value",
                        "operand_2": "DRY",
                    },
                    "action": action,
                }
            ],
        }
        entity = self._entity(mode_capability=mode_capability)

        assert entity._target_humidity_writable() is True

    @pytest.mark.parametrize(
        ("disabled_values", "writable"),
        [
            ([True, False], True),
            ([False, True], False),
        ],
    )
    def test_multiple_matching_actions_preserve_trigger_order(self, disabled_values, writable):
        mode_capability = {
            **DH_MODE_CAPABILITY,
            "triggers": [
                {
                    "condition": {
                        "operator": "eq",
                        "operand_1": "value",
                        "operand_2": "DRY",
                    },
                    "action": {"targetHumidity": {"disabled": disabled}},
                }
                for disabled in disabled_values
            ],
        }
        entity = self._entity(mode_capability=mode_capability)

        assert entity._target_humidity_writable() is writable


def test_translation_key_exists_in_source_and_english():
    folder = Path(__file__).resolve().parent.parent / "custom_components" / "electrolux_custom"
    for filename in ("strings.json", "translations/en.json"):
        data = json.loads((folder / filename).read_text(encoding="utf-8"))
        assert data["entity"]["humidifier"]["dehumidifier"]["name"] == "Dehumidifier"
