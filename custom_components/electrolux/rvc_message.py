"""Latest message of a PUREi9 (the app's "robot needs help" notices).

The robot reports its messages in ``messageList``, a reported property that the
developer API sends with the other PUREi9 state but which had no entity::

    {"Messages": []}                                   # nothing to report
    {"Messages": [{"ID": 2, "InternalErrorID": 10005,
                   "Text": "Please help me get free", "Timestamp": 1796198068,
                   "Type": 0, "UserErrorID": 15}]}      # stuck mid-run

``UserErrorID`` is the code the robot shows on its display as ``E:<code>`` and
that the manual's troubleshooting table lists (PUREi9 manual, and the same
table on AEG's support site for the RX9/RX9.2). The message above was reported
by a PUREi9.2 that got stuck mid-run, together with ``robotStatus`` 11 (error);
lifting the robot gave only ``robotStatus`` 2 (paused) and no message.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory

from .const import SENSOR
from .entity import ElectroluxEntity

_LOGGER: logging.Logger = logging.getLogger(__package__)

MESSAGE_LIST = "messageList"
STATE_NONE = "none"
STATE_OTHER = "other"

# UserErrorID (E:<code> in the manual) -> translated state
ERROR_STATES: dict[int, str] = {
    10: "bumper_stuck",
    11: "right_wheel_stuck",
    12: "left_wheel_stuck",
    13: "brush_roll_stuck",
    14: "side_brush_stuck",
    15: "robot_stuck",
    16: "vision_system_blocked",
    17: "surface_too_slippery",
    20: "wrong_charging_base",
    21: "battery_malfunction",
    22: "temperature_too_high",
    23: "batteries_not_connected",
    30: "software_error",
    31: "software_update_failed",
    40: "service_needed",
    41: "internal_error",
    42: "system_error",
}

OPTIONS: list[str] = [STATE_NONE, *ERROR_STATES.values(), STATE_OTHER]


def messages_of(message_list: Any) -> list[dict[str, Any]]:
    """The messages in a reported messageList, oldest first."""
    if isinstance(message_list, dict):
        message_list = message_list.get("Messages")
    if isinstance(message_list, dict):
        # a lone {"timestamp": ...} has been seen in place of the list: no message
        message_list = [message_list] if set(message_list) - {"timestamp"} else []
    if not isinstance(message_list, list):
        return []
    return [m for m in message_list if isinstance(m, dict) and m]


def _field(message: dict[str, Any], name: str) -> Any:
    """A message field, whatever its key's case."""
    lower = name.lower()
    for key, value in message.items():
        if str(key).lower() == lower:
            return value
    return None


def _code(message: dict[str, Any]) -> int | None:
    value = _field(message, "UserErrorID")
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except TypeError, ValueError:
        return None


def message_state(message_list: Any) -> str:
    """The sensor state for a reported messageList."""
    messages = messages_of(message_list)
    if not messages:
        return STATE_NONE
    code = _code(messages[-1])
    if code is None:
        return STATE_OTHER
    return ERROR_STATES.get(code, STATE_OTHER)


def message_attributes(message_list: Any) -> dict[str, Any]:
    """Details of the latest message (code as on the display, robot's own text)."""
    messages = messages_of(message_list)
    if not messages:
        return {"error_code": None, "text": None, "time": None, "internal_error_id": None, "count": 0}
    latest = messages[-1]
    code = _code(latest)
    timestamp = _field(latest, "Timestamp")
    when: str | None = None
    if isinstance(timestamp, (int, float)) and not isinstance(timestamp, bool) and timestamp > 0:
        when = datetime.fromtimestamp(timestamp).astimezone().isoformat()
    return {
        "error_code": f"E:{code}" if code is not None else None,
        "text": _field(latest, "Text"),
        "time": when,
        "internal_error_id": _field(latest, "InternalErrorID"),
        "count": len(messages),
    }


class ElectroluxRobotMessageSensor(ElectroluxEntity, SensorEntity):
    """The robot's latest message as a translated cause (e.g. "Robot is stuck")."""

    @property
    def entity_domain(self) -> str:
        """Entity domain for the entry. Used for consistent entity_id."""
        return SENSOR

    @property
    def device_class(self) -> SensorDeviceClass:
        """Return the device class (an enum of the known causes)."""
        return SensorDeviceClass.ENUM

    @property
    def options(self) -> list[str]:
        """Return the possible states."""
        return OPTIONS

    @property
    def native_value(self) -> str | None:
        """Return the cause of the latest message, "none", or unknown if messageList is not reported."""
        if not self.is_connected():
            return None
        message_list = self.get_state_attr(MESSAGE_LIST)
        if message_list is None:
            # Not reported at all is not the same as an empty list
            return None
        return message_state(message_list)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the code, the robot's own text and when it was reported."""
        return message_attributes(self.get_state_attr(MESSAGE_LIST))


def create_robot_message_sensor(coordinator: Any, entry: Any, appliance: Any) -> ElectroluxRobotMessageSensor:
    """Create the latest-message sensor for one PUREi9."""
    return ElectroluxRobotMessageSensor(
        coordinator=coordinator,
        name=appliance.name,
        config_entry=entry,
        pnc_id=appliance.pnc_id,
        entity_type=SENSOR,
        entity_name="robotMessage",
        entity_attr="robotMessage",
        entity_source=None,
        capability={},
        unit=None,
        device_class=SensorDeviceClass.ENUM,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:message-alert-outline",
    )
