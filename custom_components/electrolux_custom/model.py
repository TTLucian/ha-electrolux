"""Define Electrolux data models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, TypedDict

from homeassistant.components.binary_sensor.const import BinarySensorDeviceClass
from homeassistant.components.button.const import ButtonDeviceClass
from homeassistant.components.number import NumberDeviceClass
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.components.switch.const import SwitchDeviceClass
from homeassistant.const import EntityCategory, Platform


@dataclass
class ElectroluxDevice:
    """Define class for main domain information."""

    # use to override the internal naming logic
    # with a name defined in the catalog
    friendly_name: str | None = None

    # dictionary of the device capability
    # override and replace bad api data
    capability_info: dict[str, Any] = field(default_factory=dict)

    # type used here will override internal definitions / guesstimates
    # entity_platform will override the device_class specified
    device_class: (
        BinarySensorDeviceClass | ButtonDeviceClass | NumberDeviceClass | SensorDeviceClass | SwitchDeviceClass | None
    ) = None

    # native unit of measurement (matches what the API reports)
    unit: str | None = None

    # state class for sensor entities (e.g. total_increasing for cumulative counters)
    # None lets Home Assistant apply its default (usually no state class)
    state_class: Any | None = None

    # Optional reported-state path when the API capability name and reported
    # state shape differ (for example dishwasher maintenance item 1).
    state_path: str | None = None

    # Optional canonical reported-state path used after a successful command.
    # Keep this explicit rather than treating every state_path as a command
    # alias: state_path also serves read-only sensors and discovery-only fields.
    command_state_path: str | None = None

    # suggested display unit override (e.g., suggest minutes while native is seconds)
    # when None, the sensor platform applies a smart default for duration sensors
    suggested_unit: str | None = None

    # Map the item to a HA category
    entity_category: EntityCategory | None = None

    # Define a custom icon for the entity
    entity_icon: str | None = None

    # invert the true / false state of the entity
    state_invert: bool = False

    # mode for text entities (text, password, etc.)
    mode: str | None = None

    # some entities return a string dict in capabilities but
    # an int in the api values. A defined dictionary can convert
    # those values from integer back to dictionary
    value_mapping: dict[int | float | str, str] = field(default_factory=dict)

    # some on/off entiites derive their state from different api values
    # for instance, the state of the iceMaker is derived from
    # "iceMaker/applianceState" and controlled via "iceMaker/executeCommand"
    # by applying a state_mapping to "iceMaker/executeCommand" one entity can
    # display both and the button can be converted to a switch
    state_mapping: str | None = None

    # wear counters reported as m² cleaned since the part was replaced: when set,
    # the sensor shows the remaining life in % of this rated life (as the app does)
    lifetime_sqm: float | None = None

    # enable the entity by default but can be disabled in the catalog
    # some entities are not useful for most users and clog the logbook
    entity_registry_enabled_default: bool = True

    # there is no device class type for Select entities
    # other entities can derive their type via device_class
    # once Select entities have a device_class this is not needed
    entity_platform: Platform | None = None

    # Optional fallback used when a model reports a value in reported_state but no
    # longer advertises a writable capability for it. This lets the integration
    # expose state visibility without synthesizing unsupported controls.
    reported_only_entity_platform: Platform | None = None

    # Device class override paired with reported_only_entity_platform.
    reported_only_device_class: (
        BinarySensorDeviceClass | ButtonDeviceClass | NumberDeviceClass | SensorDeviceClass | SwitchDeviceClass | None
    ) = None

    # Custom icons map according to values : useful for execute commands buttons
    entity_icons_value_map: dict[str, str] | None = None

    entity_value_named: bool = False

    # Maps each button value to the applianceState values in which it is available.
    # When the current applianceState is NOT in the list the button will be grayed out.
    # Leave as None to impose no state restriction (always available when connected).
    # Example: {"STOPRESET": ["RUNNING", "PAUSED"], "START": ["READY_TO_START"]}
    available_when_states: dict[str, list[str]] | None = None

    # Translated enum states: maps the reported value (compared as a lowercase
    # string) to a state key. The sensor then reports that key, lists the keys as
    # its options and Home Assistant translates them (entity.sensor.<key>.state).
    translated_states: dict[str, str] | None = None


class ElectroluxTokenStore(TypedDict):
    """Serialized exposed entities storage storage collection."""

    accounts: dict[str, dict[str, Any]]
