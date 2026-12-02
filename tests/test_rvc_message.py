"""Tests for the PUREi9 robot message sensor (messageList)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import EntityCategory

from custom_components.electrolux.coordinator import ElectroluxCoordinator
from custom_components.electrolux.models import Appliance, Appliances
from custom_components.electrolux.rvc_message import (
    ERROR_STATES,
    OPTIONS,
    ElectroluxRobotMessageSensor,
    create_robot_message_sensor,
    message_attributes,
    message_state,
    messages_of,
)

# Reported by a PUREi9.2 that got stuck mid-run (robotStatus 11 at the same time)
STUCK = {
    "Messages": [
        {
            "ID": 2,
            "InternalErrorID": 10005,
            "Text": "Please help me get free",
            "Timestamp": 1796198068,
            "Type": 0,
            "UserErrorID": 15,
        }
    ]
}

COMPONENT = Path(__file__).parents[1] / "custom_components" / "electrolux"


class TestMessageList:
    def test_empty_list_is_no_message(self):
        assert messages_of({"Messages": []}) == []
        assert message_state({"Messages": []}) == "none"

    def test_lone_timestamp_is_no_message(self):
        """The app API has been seen sending {"Messages": {"timestamp": ...}}."""
        assert message_state({"Messages": {"timestamp": 1795073555}}) == "none"

    def test_missing_or_invalid_is_no_message(self):
        for value in (None, "", 0, [], {}, {"Messages": None}, {"Messages": "x"}):
            assert message_state(value) == "none"

    def test_stuck_robot(self):
        assert message_state(STUCK) == "robot_stuck"
        attrs = message_attributes(STUCK)
        assert attrs["error_code"] == "E:15"
        assert attrs["text"] == "Please help me get free"
        assert attrs["internal_error_id"] == 10005
        assert attrs["count"] == 1
        assert attrs["time"] is not None

    def test_latest_message_wins(self):
        value = {"Messages": [{"UserErrorID": 13, "Text": "a"}, {"UserErrorID": 16, "Text": "b"}]}
        assert message_state(value) == "vision_system_blocked"
        assert message_attributes(value)["text"] == "b"
        assert message_attributes(value)["count"] == 2

    def test_key_case_and_string_code(self):
        assert message_state({"Messages": [{"usererrorid": "22", "text": "hot"}]}) == "temperature_too_high"
        assert message_attributes({"Messages": [{"usererrorid": "22", "text": "hot"}]})["text"] == "hot"

    def test_unknown_or_missing_code_is_other(self):
        assert message_state({"Messages": [{"UserErrorID": 99}]}) == "other"
        assert message_state({"Messages": [{"Text": "Dust bin full"}]}) == "other"
        assert message_state({"Messages": [{"UserErrorID": True}]}) == "other"
        attrs = message_attributes({"Messages": [{"Text": "Dust bin full"}]})
        assert attrs["error_code"] is None
        assert attrs["time"] is None

    def test_no_message_attributes(self):
        assert message_attributes({"Messages": []}) == {
            "error_code": None,
            "text": None,
            "time": None,
            "internal_error_id": None,
            "count": 0,
        }

    def test_every_manual_code_has_a_state(self):
        assert sorted(ERROR_STATES) == [10, 11, 12, 13, 14, 15, 16, 17, 20, 21, 22, 23, 30, 31, 40, 41, 42]
        assert OPTIONS[0] == "none" and OPTIONS[-1] == "other"
        assert len(set(OPTIONS)) == len(OPTIONS)


# en/sv plus the languages whose texts come from the PUREi9 manual's troubleshooting table
_TRANSLATED = ["strings.json"] + [
    f"translations/{lang}.json" for lang in ("en", "sv", "de", "fr", "it", "da", "nb", "fi", "pl", "cs", "sk", "hr")
]


@pytest.mark.parametrize("path", _TRANSLATED)
def test_every_state_is_translated(path: str):
    data = json.loads((COMPONENT / path).read_text(encoding="utf-8"))
    states = data["entity"]["sensor"]["robotmessage"]["state"]
    assert set(states) == set(OPTIONS)
    for code, state in ERROR_STATES.items():
        assert states[state].endswith(f"(E:{code})"), (path, state)


def _sensor(reported: dict[str, Any], connected: bool = True) -> ElectroluxRobotMessageSensor:
    appliance = MagicMock(pnc_id="RVC_PNC")
    appliance.name = "Robot"
    sensor = create_robot_message_sensor(MagicMock(), MagicMock(), appliance)
    sensor.hass = MagicMock()
    sensor.appliance_status = {"properties": {"reported": reported}}
    sensor.reported_state = reported
    sensor.is_connected = MagicMock(return_value=connected)  # type: ignore[method-assign]
    return sensor


class TestRobotMessageSensor:
    def test_entity(self):
        sensor = _sensor({"messageList": {"Messages": []}})
        assert sensor.translation_key == "robotmessage"
        assert sensor.device_class == SensorDeviceClass.ENUM
        assert sensor.options == OPTIONS
        assert sensor.entity_category == EntityCategory.DIAGNOSTIC
        assert sensor.native_value == "none"

    def test_stuck(self):
        sensor = _sensor({"robotStatus": "11", "messageList": STUCK})
        assert sensor.native_value == "robot_stuck"
        assert sensor.extra_state_attributes["error_code"] == "E:15"

    def test_offline_is_unknown(self):
        assert _sensor({"messageList": STUCK}, connected=False).native_value is None

    def test_no_message_list_reported_is_unknown(self):
        """A missing messageList is unknown; only an empty list means no message."""
        assert _sensor({}).native_value is None
        assert _sensor({"messageList": {"Messages": []}}).native_value == "none"


def _coordinator(appliances: Appliances) -> ElectroluxCoordinator:
    """A coordinator with just the state incoming_data() needs (as in test_coordinator_update_paths)."""
    with patch("homeassistant.helpers.update_coordinator.DataUpdateCoordinator.__init__", return_value=None):
        coord = ElectroluxCoordinator.__new__(ElectroluxCoordinator)
    coord.hass = MagicMock()
    coord.hass.loop.time.return_value = 1_000_000.0
    coord.data = {"appliances": appliances}
    coord._appliances_cache = appliances
    coord._last_update_times = {}
    coord._last_sse_message_time = 0.0
    coord._last_time_to_end = {}
    coord._last_time_to_end_seen = {}
    coord._sse_value_history = {}
    coord._commanded_value_history = {}
    coord._deferred_tasks = set()
    coord._deferred_tasks_by_appliance = {}
    coord._last_known_connectivity = {}
    coord._last_remote_control = {}
    coord._pending_state_refresh_tasks = {}
    return coord


class TestCoordinatorUpdatePath:
    """messageList pushed over SSE reaches the sensor, and so does the clear."""

    def _setup(self) -> tuple[ElectroluxCoordinator, ElectroluxRobotMessageSensor]:
        reported = {"connectivityState": "connected", "robotStatus": "1", "messageList": {"Messages": []}}
        appliance = Appliance(
            coordinator=MagicMock(),
            name="Robot",
            pnc_id="RVC_PNC",
            brand="Electrolux",
            model="PUREi9",
            state={"properties": {"reported": reported}},
        )
        appliance.entities = []
        appliance._catalog_cache = {}
        coord = _coordinator(Appliances({"RVC_PNC": appliance}))
        sensor = _sensor(reported)
        sensor.coordinator = coord
        sensor.is_connected = MagicMock(return_value=True)  # type: ignore[method-assign]
        sensor.async_write_ha_state = MagicMock()  # type: ignore[method-assign]
        coord.async_set_updated_data = MagicMock(  # type: ignore[method-assign]
            side_effect=lambda _data: sensor._handle_coordinator_update()
        )
        sensor._handle_coordinator_update()
        return coord, sensor

    def test_message_and_clear(self):
        coord, sensor = self._setup()
        assert sensor.native_value == "none"

        coord.incoming_data({"applianceId": "RVC_PNC", "property": "robotStatus", "value": "11"})
        coord.incoming_data({"applianceId": "RVC_PNC", "property": "messageList", "value": STUCK})
        assert sensor.native_value == "robot_stuck"
        assert sensor.extra_state_attributes["error_code"] == "E:15"
        assert sensor.extra_state_attributes["text"] == "Please help me get free"

        coord.incoming_data({"applianceId": "RVC_PNC", "property": "messageList", "value": {"Messages": []}})
        assert sensor.native_value == "none"
        assert sensor.extra_state_attributes["error_code"] is None

    def test_duplicate_push_does_not_notify(self):
        coord, sensor = self._setup()
        coord.incoming_data({"applianceId": "RVC_PNC", "property": "messageList", "value": STUCK})
        calls = coord.async_set_updated_data.call_count  # type: ignore[attr-defined]
        coord.incoming_data({"applianceId": "RVC_PNC", "property": "messageList", "value": STUCK})
        assert coord.async_set_updated_data.call_count == calls  # type: ignore[attr-defined]
        assert sensor.native_value == "robot_stuck"


@pytest.mark.asyncio
async def test_sensor_setup_adds_the_message_sensor_for_purei9():
    from custom_components.electrolux.sensor import async_setup_entry

    appliance = MagicMock(appliance_type="PUREi9", pnc_id="RVC_PNC", entities=[])
    appliance.name = "Robot"
    coordinator = MagicMock()
    coordinator.data = {"appliances": MagicMock()}
    coordinator.data["appliances"].appliances = {"RVC_PNC": appliance}
    add_entities = MagicMock()
    with patch("custom_components.electrolux.sensor.create_last_cleaning_sensors", return_value=[]):
        await async_setup_entry(MagicMock(), MagicMock(runtime_data=coordinator), add_entities)
    added = add_entities.call_args.args[0]
    assert sum(isinstance(e, ElectroluxRobotMessageSensor) for e in added) == 1
