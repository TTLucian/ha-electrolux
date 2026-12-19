"""Models and types for Electrolux."""

from __future__ import annotations

import copy
import logging
import re
from collections.abc import Collection
from typing import TYPE_CHECKING, Any, TypedDict, cast

if TYPE_CHECKING:
    from .entity import ElectroluxEntity

from homeassistant.components.binary_sensor.const import BinarySensorDeviceClass
from homeassistant.components.button.const import ButtonDeviceClass
from homeassistant.components.number import NumberDeviceClass
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.components.switch.const import SwitchDeviceClass
from homeassistant.const import EntityCategory, Platform, UnitOfTime

from .const import (
    BINARY_SENSOR,
    BUTTON,
    CLIMATE,
    DANGEROUS_ENTITIES_BLACKLIST,
    FAN,
    NUMBER,
    PLATFORMS,
    SELECT,
    SENSOR,
    STATIC_ATTRIBUTES,
    SWITCH,
    TEMPERATURE_UNIT_PAIR_APPLIANCE_TYPES,
    TEMPERATURE_UNIT_PAIRS,
    TEXT,
)
from .model import ElectroluxDevice

_LOGGER: logging.Logger = logging.getLogger(__package__)


def deep_merge_dicts(dict1: dict[str, Any], dict2: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge two dictionaries.

    This function performs a deep merge where nested dictionaries are merged
    recursively rather than being replaced. Non-dict values from dict2 will
    override those in dict1.

    Used primarily for merging catalog configurations where nested structures
    need to be combined while preserving both dictionaries' contributions.

    Args:
        dict1: Base dictionary (lower priority)
        dict2: Override dictionary (higher priority)

    Returns:
        dict[str, Any]: Merged dictionary with dict2 values taking precedence
    """
    result = dict1.copy()
    for key, value in dict2.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = deep_merge_dicts(result[key], value)
        else:
            result[key] = value
    return result


class ApplianceState(TypedDict, total=False):
    """TypedDict for appliance state structure."""

    properties: dict[str, Any]
    connectionState: str
    connectivityState: str


# Catalog entries that must never be created unless the appliance advertises the
# matching capability. Matched on the *leaf* name, so a namespaced entry such as
# ``upperOven/targetMicrowavePower`` is covered by ``targetMicrowavePower``.
#
# The catalog is deliberately generous: it creates an entry for any key with
# ``capability_info`` even when the API does not declare it, because reported
# state often carries keys the capability list omits (``targetDuration`` and
# ``targetDurationProgram`` on most ovens, for example). Those entities are
# harmless - a missing key just reads as unknown.
#
# ``targetMicrowavePower`` is not harmless. A plain oven reports it in reported
# state as 65535, the unsigned 16-bit max used as a not-applicable sentinel, and
# never declares ``targetMicrowavePower`` as a capability. The number platform
# reads the capability to build its range, so a min and max of 0 is produced and
# the user gets a zero-width slider that can never move (#252). Presence in
# ``capabilities`` is the only signal that separates the two cases across the
# sampled models: advertised by GT3_CMW and GT3_PS1_Ca, absent on PUX_AEG_AP and
# SPX_AO4TK1. Program count is not usable - GT3_PS1_Ca advertises the capability
# with zero microwave programs, and GT3_CMW advertises it with every microwave
# program disabled.
#
# ``FanSpeed`` is Fuji's command-key alias for reported ``Fanspeed``. Its
# ``state_path`` would otherwise cause an unadvertised command entity to be
# created on appliances that report ``Fanspeed`` but only advertise that key.
CAPABILITY_REQUIRED_CATALOG_KEYS: frozenset[str] = frozenset(
    {"targetMicrowavePower", "FanSpeed", "heatingQualitativeLevel"}
)


def _temperature_counterpart_path(catalog_key: str) -> str | None:
    """Return the companion unit capability path for a writable temperature key."""
    source, separator, leaf = catalog_key.rpartition("/")
    counterpart = TEMPERATURE_UNIT_PAIRS.get(leaf)
    if counterpart is None:
        return None
    return f"{source}/{counterpart}" if separator else counterpart


class ApplianceData:
    """Class for appliance data from API."""

    def __init__(self, data: dict[str, Any]) -> None:
        self._data = data

    def get_category(self, key: str) -> str | None:
        """Get category for a key."""
        # Implement based on original logic, perhaps return key or something
        return self._data.get("category", {}).get(key)


def _has_nested_key(state: dict[str, Any], path: str) -> bool:
    """Return True if the slash-separated path exists in ``state``, even when its value is None.

    This is what retention keys on: a temperature sensor should be carried over a
    full poll only when the poll *omits* it entirely. Explicitly-nulled keys must
    count as "present" so the incoming value is honored — e.g. the oven's
    ``displayFoodProbeTemperatureC`` is sent as ``null`` when the probe is
    disconnected (v3.4.0 blanks it), and must not be resurrected from a stale
    reading. The Electrolux cloud omits compartment temperatures (CR) rather than
    nulling them (#205).
    """
    node: Any = state
    parts = path.split("/")
    for index, part in enumerate(parts):
        if not isinstance(node, dict):
            return False
        if index == len(parts) - 1:
            return part in node
        node = node.get(part)
        if node is None:
            return False
    return False


def _get_nested_value(state: dict[str, Any], path: str, default: Any = None) -> Any:
    """Return the value at a slash-separated path, or ``default`` if any hop is missing."""
    node: Any = state
    for part in path.split("/"):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


def _set_nested_value(state: dict[str, Any], path: str, value: Any) -> None:
    """Set the value at a slash-separated path, creating intermediate dicts."""
    parts = path.split("/")
    for part in parts[:-1]:
        if not isinstance(state.get(part), dict):
            state[part] = {}
        state = state[part]
    state[parts[-1]] = value


def _iter_capability_paths(capabilities: dict[str, Any]) -> list[str]:
    """Enumerate every capability path, slash-separated for nested capability groups.

    Mirrors the enumeration in ``ElectroluxLibraryEntity.sources_list()``: a top-level
    entry that itself carries ``access``/``type`` is a flat capability; a group dict
    contributes one path per child that carries ``access``/``type``.
    """
    paths: list[str] = []
    for key, value in capabilities.items():
        if isinstance(value, dict) and "access" in value and "type" in value:
            paths.append(key)
        elif isinstance(value, dict):
            for sub_key, sub_value in value.items():
                if isinstance(sub_value, dict) and "access" in sub_value and "type" in sub_value:
                    paths.append(f"{key}/{sub_key}")
    return paths


class Appliance:
    """Define the Appliance Class.

    Note: pnc_id and appliance_id refer to the same thing:
    - pnc_id: Used internally (historical name)
    - appliance_id: Used in API calls (API name)
    Both represent the unique appliance identifier.
    """

    brand: str
    device: str
    entities: list[Any]
    coordinator: Any
    data: Any

    def __init__(
        self,
        coordinator: Any,
        name: str,
        pnc_id: str,
        brand: str,
        model: str,
        state: ApplianceState | dict[str, Any],
        serial_number: str | None = None,
        appliance_type: str | None = None,
    ) -> None:
        """Initialize the appliance."""
        self.data = None
        self.coordinator = coordinator
        self.model = model
        self.pnc_id = pnc_id
        self.name = name
        self.brand = brand
        self.state: ApplianceState = cast(ApplianceState, state)
        self.serial_number: str | None = serial_number
        self.entities: list[Any] = []
        self._catalog_cache: dict[str, Any] | None = None
        self._appliance_type: str | None = appliance_type

    @property
    def reported_state(self) -> dict[str, Any]:
        """Return the reported state of the appliance."""
        return cast(dict[str, Any], self.state).get("properties", {}).get("reported", {})

    @property
    def appliance_type(self) -> str | None:
        """Return the reported type of the appliance.

        OV: Oven
        CR: Combi Refrigerator
        WM: Washing Machine
        WD: Washer Dryer
        AC: Air Conditioner
        """
        # Prefer the explicitly-passed type (from appliances_list API field).
        # Fall back to reported_state.applianceInfo.applianceType for backward
        # compatibility with minimal-state objects that embed it there.
        return self._appliance_type or self.reported_state.get("applianceInfo", {}).get("applianceType")

    def update(
        self,
        appliance_status: ApplianceState | dict[str, Any],
        retain: Collection[str] | None = None,
    ) -> None:
        """Update appliance status.

        ``retain`` names slash-separated paths whose local value is newer than
        the incoming snapshot and must therefore survive the full replace. The
        coordinator computes it from SSE ordering (#233); see
        ``_retain_sse_authoritative_values``.
        """
        new_state = cast(ApplianceState, appliance_status)
        # Retain last-known advertised temperature readings before the full-state
        # replace: the Electrolux cloud omits live compartment temperatures
        # (e.g. freezer/sensorTemperatureC) from state responses and only pushes
        # them as discrete SSE events (#205). Without this, every poll would evict
        # the last pushed reading until the next event.
        if isinstance(new_state, dict):
            self._retain_advertised_temperature_values(new_state)
            if retain:
                self._retain_sse_authoritative_values(new_state, retain)
        self.state = new_state
        self.initialize_constant_values()
        for entity in self.entities:
            entity.update(self.state)

    def _retain_sse_authoritative_values(
        self,
        new_state: ApplianceState | dict[str, Any],
        paths: Collection[str],
    ) -> None:
        """Keep SSE-delivered values that a REST snapshot would roll backwards (#233).

        The cloud's REST view can lag its own SSE bus, so a poll issued after an
        SSE event can carry a snapshot older than the event it overwrites. When
        the coordinator flags a path here, the locally-held value came from SSE
        more recently than the incoming one and wins.

        Only values actually present in the poll are considered: an omitted key
        is the temperature case above, not an ordering conflict.
        """
        new_reported = new_state.get("properties", {}).get("reported")
        if not isinstance(new_reported, dict):
            return

        for path in paths:
            if not _has_nested_key(new_reported, path):
                continue
            local_value = self.get_state(path)
            if local_value is None:
                continue
            incoming = _get_nested_value(new_reported, path)
            if incoming == local_value:
                continue
            _set_nested_value(new_reported, path, local_value)
            _LOGGER.debug("Retained SSE-authoritative value for %s over REST snapshot", path)

    def _retain_advertised_temperature_values(self, new_state: ApplianceState | dict[str, Any]) -> None:
        """Carry last-known readings over a full state poll for advertised temperature sensors.

        A capability qualifies when the appliance itself advertises it (``access: read``,
        ``type: temperature``) AND the incoming poll *omits* the key entirely (not merely
        carries ``None``) while a previous non-``None`` value exists. Advertise-driven so it
        covers every cavity (fridge/freezer/extraCavity/iceMaker, C and F variants) without
        hardcoding names. Key-presence, rather than value, is deliberate: explicit ``null``
        keys (e.g. the oven's ``displayFoodProbeTemperatureC`` when the probe is unplugged)
        must be honored, and only genuinely-omitted sensors retained (#205).
        """
        if self.data is None:
            return
        capabilities = getattr(self.data, "capabilities", None)
        if not isinstance(capabilities, dict) or not capabilities:
            return

        new_reported = new_state.get("properties", {}).get("reported")
        if not isinstance(new_reported, dict):
            return

        for path in _iter_capability_paths(capabilities):
            capability = self.data.get_capability(path)
            if not isinstance(capability, dict):
                continue
            if capability.get("access") != "read" or capability.get("type") != "temperature":
                continue

            if _has_nested_key(new_reported, path):
                continue  # poll carries this key (even as null) — honor it

            old_value = self.get_state(path)
            if old_value is None:
                continue  # nothing retained yet — first push hasn't happened

            _set_nested_value(new_reported, path, old_value)
            _LOGGER.debug("Retained last-known temperature reading for %s across state poll", path)

    def initialize_constant_values(self) -> None:
        """Initialize constant values from catalog in reported_state."""
        if not self.reported_state:
            return

        # Initialize constant values from catalog
        for key, catalog_item in self.catalog.items():
            if (
                catalog_item.capability_info.get("access") == "constant"
                and catalog_item.capability_info.get("default") is not None
            ):
                # Only set if not already present in reported_state
                if key not in self.reported_state:
                    self.reported_state[key] = catalog_item.capability_info["default"]
                    _LOGGER.debug(
                        "Electrolux initialized constant value for %s: %s",
                        key,
                        catalog_item.capability_info["default"],
                    )

    @property
    def catalog(self) -> dict[str, Any]:
        """Return the defined catalog for the appliance.

        This method builds a comprehensive entity catalog by merging multiple
        layers of configuration in priority order: base entities, appliance-type
        specific entities, and model-specific overrides.

        The merging process ensures that more specific configurations override
        general ones, allowing for appliance-specific customizations while
        maintaining a consistent base set of entities.

        Returns:
            dict[str, Any]: Complete catalog of entities for this appliance
        """
        # Return cached catalog if available
        if self._catalog_cache is not None:
            return self._catalog_cache

        from .catalog_core import (
            _get_catalog_base,
            _get_catalog_by_type,
            _get_catalog_model,
        )

        # Start with the base catalog
        new_catalog = copy.deepcopy(_get_catalog_base())

        # Merge with appliance-type specific catalog if available
        appliance_type = self.appliance_type
        catalog_by_type = _get_catalog_by_type()
        if appliance_type in catalog_by_type:
            type_catalog = catalog_by_type[appliance_type]
            for key, device in type_catalog.items():
                new_catalog[key] = device

        # Apply model-specific overrides if available
        catalog_model = _get_catalog_model()
        if self.model in catalog_model:
            model_catalog = catalog_model[self.model]
            for key, device in model_catalog.items():
                new_catalog[key] = device

        # Cache and return
        self._catalog_cache = new_catalog
        return new_catalog

    def get_state(self, attr_name: str) -> Any:
        """Retrieve the start from self.reported_state using the attribute name.

        May contain slashes for nested keys.

        This method handles both simple attribute access and nested path
        traversal using slash-separated keys. For example:
        - "temperature" -> direct access
        - "properties/reported/temperature" -> nested access

        The nested access allows for flexible state retrieval from complex
        appliance state structures while maintaining backward compatibility
        with simple attribute names.

        Args:
            attr_name: Attribute name, optionally with slash-separated path

        Returns:
            The attribute value or None if not found
        """

        keys = attr_name.split("/")
        result: dict[str, Any] | None = self.reported_state

        for key in keys:
            if not isinstance(result, dict):
                return None
            result = result.get(key)
            if result is None:
                return None

        return result

    def update_reported_data(self, reported_data: dict[str, Any]) -> None:
        """Update the reported data."""
        _LOGGER.debug("Electrolux update reported data")
        try:
            # Handle incremental updates with "property" and "value" keys
            if "property" in reported_data and "value" in reported_data:
                property_name = reported_data["property"]
                property_value = reported_data["value"]
                _LOGGER.debug(
                    "Electrolux incremental update for property: %s",
                    property_name,
                )
                # Update the specific property in reported_state

                # HANDLE NESTED PROPERTIES
                if "/" in property_name:
                    # Handle nested path like "userSelections/program"
                    parts = property_name.split("/")
                    target = self.reported_state

                    # Navigate to the parent dictionary
                    for part in parts[:-1]:
                        if part not in target:
                            target[part] = {}
                        elif not isinstance(target[part], dict):
                            _LOGGER.warning(
                                "Cannot update nested property %s: parent %s is not a dict",
                                property_name,
                                part,
                            )
                            return
                        target = target[part]

                    # Set the final value
                    target[parts[-1]] = property_value
                else:
                    # Simple flat property update
                    self.reported_state[property_name] = property_value
            else:
                # Handle full state updates - preserve constant values
                # Store constant values before merge
                constant_values = {}
                for key, catalog_item in self.catalog.items():
                    if catalog_item.capability_info.get("access") == "constant" and key in self.reported_state:
                        constant_values[key] = self.reported_state[key]

                # Perform the merge
                self.reported_state.update(deep_merge_dicts(self.reported_state, reported_data))

                # Restore constant values that may have been overwritten
                for key, value in constant_values.items():
                    if key not in reported_data:  # Only restore if not explicitly updated
                        self.reported_state[key] = value

            _LOGGER.debug("Electrolux updated reported data")
            for entity in self.entities:
                entity.update(self.state)

        except (KeyError, ValueError, TypeError, AttributeError) as ex:
            _LOGGER.error(
                "Data validation error updating reported data for %s: %s. Data: %s",
                self.pnc_id,
                ex,
                reported_data,
            )
        except Exception:
            _LOGGER.exception(
                "Unexpected error updating reported data for %s. Data: %s",
                self.pnc_id,
                reported_data,
            )

    def get_entity(self, capability: str) -> list[ElectroluxEntity]:
        """Return the entity."""
        entity_type = self.data.get_entity_type(capability)
        entity_name = self.data.get_entity_name(capability)
        entity_attr = self.data.get_entity_attr(capability)
        category = self.data.get_category(capability)
        capability_info = self.data.get_capability(capability)
        device_class = self.data.get_entity_device_class(capability)
        entity_category = None
        entity_icon = None
        unit = self.data.get_entity_unit(capability)
        state_class = None
        display_name = self.data.get_sensor_name(capability)

        # get the item definition from the catalog
        catalog_item = self.catalog.get(capability, None)
        # The API exposes dCApplianceFeature_* as constant capability values.
        # Their semantics are not documented well enough to remove, but they
        # are technical appliance metadata rather than primary user controls.
        # Keep them available for diagnosis while disabling them by default.
        if (
            catalog_item is None
            and capability.startswith("dCApplianceFeature_")
            and capability_info
            and capability_info.get("access") == "constant"
        ):
            catalog_item = ElectroluxDevice(
                capability_info=capability_info,
                entity_category=EntityCategory.DIAGNOSTIC,
                entity_icon="mdi:information-outline",
                friendly_name="Appliance feature",
                entity_registry_enabled_default=False,
            )
        using_reported_only_fallback = False
        if catalog_item:
            # Check if catalog specifies a custom entity_source
            if catalog_item.capability_info.get("entity_source"):
                category = catalog_item.capability_info["entity_source"]
            if capability_info is None:
                capability_info = catalog_item.capability_info
                if self.get_state(capability) is not None and catalog_item.reported_only_entity_platform is not None:
                    using_reported_only_fallback = True
                    capability_info = {
                        **capability_info,
                        "access": "read",
                    }
                    entity_type = catalog_item.reported_only_entity_platform

                # For catalog-only entities, determine entity type from capability_info
                if entity_type is None and capability_info:
                    cap_type = capability_info.get("type")
                    access = capability_info.get("access", "read")
                    if cap_type == "climate":
                        entity_type = CLIMATE
                    elif (
                        cap_type in ("number", "int")
                        and access
                        in (
                            "readwrite",
                            "write",
                        )
                        or cap_type == "temperature"
                        and access in ("readwrite", "write")
                    ):
                        entity_type = NUMBER
                    elif cap_type == "boolean" and access == "readwrite":
                        entity_type = SWITCH
                    elif (
                        cap_type == "string"
                        and access == "readwrite"
                        and isinstance(capability_info.get("values"), dict)
                        and capability_info["values"]
                    ):
                        # Mirror api.get_entity_type(): string + readwrite with a
                        # discrete value set is a selectable option list → SELECT
                        # (or a single optimistic SWITCH for ON/OFF-only pairs).
                        upper_values = {str(k).upper() for k in capability_info["values"]}
                        entity_type = SWITCH if upper_values == {"ON", "OFF"} else SELECT
                    elif access == "write":
                        entity_type = BUTTON
                    elif access == "read":
                        entity_type = SENSOR
            else:
                # CRITICAL: API capability_info is the source of truth for device capabilities
                # Catalog provides metadata (icons, friendly names, entity_source, etc.)
                # Start with catalog as base, then let API values completely override
                catalog_capability = catalog_item.capability_info.copy()

                # For specific fields like "values", API should completely replace catalog
                # (not merge) to prevent catalog template values from appearing on devices
                # that don't support them (e.g., HEAT mode on cooling-only AC units)
                if "values" in capability_info:
                    catalog_capability.pop("values", None)
                if "min" in capability_info:
                    catalog_capability.pop("min", None)
                # Override API min=0 with catalog min>0 (0 means "not set") (#311)
                if (
                    capability_info.get("min") == 0
                    and catalog_item
                    and getattr(catalog_item, "capability_info", {}).get("min", 0) > 0
                ):
                    capability_info["min"] = catalog_item.capability_info["min"]
                if "max" in capability_info:
                    catalog_capability.pop("max", None)
                if "step" in capability_info:
                    catalog_capability.pop("step", None)

                # Merge: catalog base + API overrides (API wins on conflicts)
                merged = {**catalog_capability, **capability_info}
                capability_info = merged

            device_class = catalog_item.device_class
            unit = catalog_item.unit
            state_class = catalog_item.state_class
            entity_category = catalog_item.entity_category
            entity_icon = catalog_item.entity_icon

            if using_reported_only_fallback:
                device_class = catalog_item.reported_only_device_class

        # Ensure time entities have correct unit for conversion
        if not unit and entity_attr in ["startTime", "targetDuration"]:
            unit = UnitOfTime.SECONDS

        # override the api determined type by the catalog entity_type
        if isinstance(device_class, BinarySensorDeviceClass):
            entity_type = BINARY_SENSOR
        if isinstance(device_class, ButtonDeviceClass):
            entity_type = BUTTON
        if isinstance(device_class, NumberDeviceClass):
            entity_type = NUMBER
        if isinstance(device_class, SensorDeviceClass):
            entity_type = SENSOR
        if isinstance(device_class, SwitchDeviceClass):
            entity_type = SWITCH

        # override the api determined type by the catalog entity_platform
        if not using_reported_only_fallback and catalog_item and isinstance(catalog_item.entity_platform, Platform):
            entity_type = catalog_item.entity_platform

        # EntityCategory.CONFIG is only valid for actionable platforms (select, number,
        # switch, text, etc.). HA refuses to register SENSOR or BINARY_SENSOR entities
        # with CONFIG and raises an error, leaving them in an unavailable/restored state.
        # Downgrade CONFIG → DIAGNOSTIC for read-only platforms so catalog authors don't
        # have to individually audit every read-only entry they mark as CONFIG.
        if entity_category == EntityCategory.CONFIG and entity_type in (
            SENSOR,
            BINARY_SENSOR,
        ):
            _LOGGER.debug(
                "Electrolux: downgrading entity_category CONFIG → DIAGNOSTIC for "
                "%s (platform %s does not support CONFIG)",
                capability,
                entity_type,
            )
            entity_category = EntityCategory.DIAGNOSTIC

        _LOGGER.debug(
            "Electrolux get_entity. entity_type: %s entity_name: %s entity_attr: %s entity_source: %s capability: %s device_class: %s unit: %s, catalog: %s",
            entity_type,
            entity_name,
            entity_attr,
            category,
            capability_info,
            device_class,
            unit,
            catalog_item,
        )

        def electrolux_entity_factory(
            name: str,
            entity_type: Platform | None,
            entity_name: str,
            entity_attr: str,
            entity_source: str,
            capability: dict[str, Any] | None,
            unit: str | None,
            entity_category: EntityCategory | None,
            device_class: str | None,
            icon: str | None,
            catalog_entry: ElectroluxDevice | None,
            state_class: Any | None = None,
            commands: dict[str, Any] | None = None,
        ):
            from .binary_sensor import ElectroluxBinarySensor
            from .button import ElectroluxButton
            from .climate import ElectroluxClimate
            from .fan import ElectroluxFan
            from .number import ElectroluxNumber
            from .select import ElectroluxSelect
            from .sensor import ElectroluxSensor
            from .switch import ElectroluxSwitch
            from .text import ElectroluxText

            entity_classes = {
                BINARY_SENSOR: ElectroluxBinarySensor,
                BUTTON: ElectroluxButton,
                CLIMATE: ElectroluxClimate,
                FAN: ElectroluxFan,
                NUMBER: ElectroluxNumber,
                SELECT: ElectroluxSelect,
                SENSOR: ElectroluxSensor,
                SWITCH: ElectroluxSwitch,
                TEXT: ElectroluxText,
            }

            entity_class = entity_classes.get(entity_type) if entity_type else None

            if entity_class is None:
                _LOGGER.debug("Unknown entity type %s for %s", entity_type, name)
                raise ValueError(f"Unknown entity type: {entity_type}")

            entity_params = {
                "coordinator": self.coordinator,
                "config_entry": self.coordinator.config_entry,
                "pnc_id": self.pnc_id,
                "name": name,
                "entity_type": entity_type,
                "entity_name": entity_name,
                "entity_attr": entity_attr,
                "entity_source": entity_source,
                "capability": capability,
                "unit": unit,
                "entity_category": entity_category,
                "device_class": device_class,
                "icon": icon,
                "catalog_entry": catalog_entry,
            }
            if state_class is not None:
                entity_params["state_class"] = state_class

            if commands is None:
                return [entity_class(**entity_params)]

            entities: list[Any] = []
            # Replace entity name and icons for multi-entities attribute (one value = one entity)
            for command in commands:
                entity = {**entity_params, "val_to_send": command}
                if catalog_item:
                    if catalog_item.entity_value_named:
                        entity["name"] = command
                    else:
                        # Include command value in the name so that each button produces a
                        # distinct log line and a distinct self._name from the start.
                        # The button's name property would append the value anyway; setting
                        # it here avoids the duplicate-looking log messages.
                        entity["name"] = f"{display_name} {command}"
                    if catalog_item.entity_icons_value_map and catalog_item.entity_icons_value_map.get(command, None):
                        entity["icon"] = catalog_item.entity_icons_value_map.get(command)
                else:
                    entity["name"] = f"{display_name} {command}"
                # Instanciate the new entity and append it
                entities.append(entity_class(**entity))
            return entities

        if entity_type in PLATFORMS:
            commands = capability_info.get("values", {}) if entity_type == BUTTON and capability_info else None
            return electrolux_entity_factory(
                name=display_name,
                entity_type=entity_type,
                entity_name=entity_name,
                entity_attr=entity_attr,
                entity_source=category,
                capability=capability_info,
                unit=unit,
                entity_category=entity_category,
                device_class=device_class,
                icon=entity_icon,
                state_class=state_class,
                catalog_entry=catalog_item,
                commands=commands,
            )

        return []

    def setup(self, data: Any) -> None:
        """Configure the entity."""
        self.data: Any = data
        self.entities: list[Any] = []
        entities: list[Any] = []
        # Extraction of the appliance capabilities & mapping to the known entities of the component
        # [ "applianceState", "autoDosing",..., "userSelections/analogTemperature",...]
        capabilities_names = self.data.sources_list()
        has_fan_speed_alias = bool(
            capabilities_names and "FanSpeed" in self.catalog and "FanSpeed" in capabilities_names
        )

        if capabilities_names is None and self.state:
            # No capabilities returned (unstable API)
            # We could rebuild them from catalog but this creates entities that are
            # not required by each device type (fridge, dryer, vacumn etc are all different)
            _LOGGER.warning("Electrolux API returned no capability definition")

        # Add static attribute
        # these are attributes that are not in the capability entry
        # but are returned by the api independantly
        for static_attribute in STATIC_ATTRIBUTES:
            _LOGGER.debug("Electrolux static_attribute %s", static_attribute)
            # attr not found in state, next attr
            attr_in_reported = static_attribute in self.reported_state
            attr_at_top_level = self.state.get(static_attribute) is not None if self.state else False
            if not (attr_in_reported or attr_at_top_level):
                continue
            # Skip if covered by the catalog or capabilities loops to avoid duplicate
            # entities.  The catalog loop handles attrs in catalog that are absent from
            # the API capabilities list; the capabilities loop handles attrs that ARE in
            # the API capabilities.  Both paths use catalog_item.capability_info as
            # fallback, so the capability injection done below is redundant there.
            if static_attribute in self.catalog or (capabilities_names and static_attribute in capabilities_names):
                continue
            if catalog_item := self.catalog.get(static_attribute, None):
                if not (entity := self.get_entity(static_attribute)):
                    # catalog definition and automatic checks fail to determine type
                    _LOGGER.debug("Electrolux static_attribute undefined %s", static_attribute)
                    continue
                # add to the capability dict
                keys = static_attribute.split("/")
                capabilities = self.data.capabilities
                if capabilities is not None:
                    for key in keys[:-1]:
                        capabilities = capabilities.setdefault(key, {})
                    capabilities[keys[-1]] = catalog_item.capability_info
                _LOGGER.debug("Electrolux adding static_attribute %s", static_attribute)
                entities.extend(entity)

        # Add catalog entities that have capability_info defined, even if not in API capabilities
        # This ensures entities like targetDuration are always created for applicable appliance types

        # Detect food probe support once before the catalog loop so we can decide whether
        # to persist food probe display entities when the probe is disconnected.
        # Primary signal: foodProbeInsertionState is only advertised by ovens that physically
        # have a food probe slot — it is the definitive hardware-presence indicator.
        # Fallback: any food-probe-related capability in the capabilities list (covers edge
        # cases where the hardware sensor key name may differ across appliance generations).
        _food_probe_fallback_keys = {
            "targetFoodProbeTemperatureC",
            "targetFoodProbeTemperatureF",
            "displayFoodProbeTemperatureC",
            "displayFoodProbeTemperatureF",
        }
        has_food_probe = bool(
            capabilities_names
            and (
                "foodProbeInsertionState" in capabilities_names
                or any(k in capabilities_names for k in _food_probe_fallback_keys)
            )
        )

        for catalog_key, catalog_item in self.catalog.items():
            if has_fan_speed_alias and catalog_key == "Fanspeed":
                continue

            # SECURITY: Skip dangerous entities that could damage appliance functionality
            # Check against DANGEROUS_ENTITIES_BLACKLIST (e.g., networkInterface/command, networkInterface/startUpCommand)
            is_dangerous = any(re.match(pattern, catalog_key) for pattern in DANGEROUS_ENTITIES_BLACKLIST)
            if is_dangerous:
                _LOGGER.info(
                    "Skipping dangerous entity %s - blocked by DANGEROUS_ENTITIES_BLACKLIST for safety",
                    catalog_key,
                )
                continue

            # A few catalog entries only make sense when the appliance actually
            # advertises the matching capability. Every other entry is created
            # even when the API does not declare it — that is deliberate, and is
            # what makes targetDuration and friends exist on models that omit
            # them. The microwave power control is the exception: a plain oven
            # reports the key in reported state as a not-applicable sentinel
            # (65535) and never declares the capability, so creating the entity
            # yields a number with min == max == 0 — a control that can never be
            # used. Advertised by GT3_CMW and GT3_PS1_Ca; not by PUX_AEG_AP or
            # SPX_AO4TK1, so presence in capabilities is the only reliable signal.
            if catalog_key.rsplit("/", 1)[-1] in CAPABILITY_REQUIRED_CATALOG_KEYS and not _has_nested_key(
                self.data.capabilities or {}, catalog_key
            ):
                _LOGGER.debug(
                    "Skipping catalog entity %s - appliance does not advertise the capability",
                    catalog_key,
                )
                continue

            if catalog_item.capability_info and (capabilities_names is None or catalog_key not in capabilities_names):
                # Special cases: entities that should always be created even if not in capabilities or reported state
                # - manualSync: Local operation that doesn't depend on API capabilities
                # - displayFoodProbeTemperatureF/C: These sensors vanish from reported state when the food probe
                #   is physically disconnected. We keep them alive (showing "unknown") so they don't disappear
                #   entirely from the UI — but ONLY on devices that actually advertise food probe capabilities.
                #   displayTemperatureF is a normal capability and does NOT belong here.
                is_always_created_entity = catalog_key == "manualSync" or (
                    has_food_probe and catalog_key in {"displayFoodProbeTemperatureF", "displayFoodProbeTemperatureC"}
                )
                temperature_counterpart_path = _temperature_counterpart_path(catalog_key)
                counterpart_capability = (
                    self.data.get_capability(temperature_counterpart_path) if temperature_counterpart_path else None
                )
                is_temperature_companion = bool(
                    str(self.appliance_type or "").casefold() in TEMPERATURE_UNIT_PAIR_APPLIANCE_TYPES
                    and isinstance(counterpart_capability, dict)
                    and counterpart_capability.get("access") in {"readwrite", "write"}
                )

                # Check if entity is in appliance state
                # Use get_state() to properly handle nested paths with slashes (e.g., "networkInterface/linkQualityIndicator")
                # Special case for fan-platform entities (e.g. "Workmode/fan"): the "/fan" suffix is a
                # synthetic discriminator — it never appears as a real key in reported state or capabilities.
                # Instead, check the parent key (e.g. "Workmode") which IS the actual API/state key.
                if catalog_item.entity_platform == Platform.FAN:
                    fan_base_key = catalog_key.rpartition("/")[0] or catalog_key
                    attr_in_reported = self.get_state(fan_base_key) is not None
                    attr_at_top_level = self.state.get(fan_base_key) is not None if self.state else False
                    # Also create if the parent key is a known capability — the fan entity
                    # must appear even before Workmode is first written to reported state
                    # (e.g. fresh appliance, first boot, or appliance powered off at setup).
                    if (
                        not attr_in_reported
                        and not attr_at_top_level
                        and capabilities_names
                        and fan_base_key in capabilities_names
                    ):
                        attr_in_reported = True
                else:
                    state_path = catalog_item.state_path or catalog_key
                    attr_in_reported = self.get_state(state_path) is not None
                    attr_at_top_level = self.state.get(state_path) is not None if self.state else False

                    # Dishwasher alert-code entries are derived from the
                    # reported ``alerts`` array rather than being literal
                    # state paths. Create them when the appliance advertises
                    # the aggregate alert capability.
                    if catalog_key.startswith("alerts/") and (
                        "alerts" in (capabilities_names or []) or self.get_state("alerts") is not None
                    ):
                        attr_in_reported = True

                if not (attr_in_reported or attr_at_top_level or is_always_created_entity or is_temperature_companion):
                    _LOGGER.debug(
                        "Skipping catalog entity %s - not in appliance state or API capabilities",
                        catalog_key,
                    )
                    continue

                # Check if this entity should be created for this appliance type
                if entity := self.get_entity(catalog_key):
                    _LOGGER.debug(
                        "Electrolux adding catalog entity %s not in API capabilities",
                        catalog_key,
                    )
                    entities.extend(list(entity))

        # For each capability src
        if capabilities_names:
            for capability in capabilities_names:
                if has_fan_speed_alias and capability == "Fanspeed":
                    continue

                # SECURITY: Skip dangerous entities that could damage appliance functionality
                # Check against DANGEROUS_ENTITIES_BLACKLIST (e.g., networkInterface/command, networkInterface/startUpCommand)
                is_dangerous = any(re.match(pattern, capability) for pattern in DANGEROUS_ENTITIES_BLACKLIST)
                if is_dangerous:
                    _LOGGER.info(
                        "Skipping dangerous entity %s from API capabilities - blocked by DANGEROUS_ENTITIES_BLACKLIST for safety",
                        capability,
                    )
                    continue

                if entity := self.get_entity(capability):
                    entities.extend(list(entity))
                else:
                    _LOGGER.debug("Could not create entity for capability %s", capability)

        # Setup each found entity
        # Deduplicate entities by unique_id to prevent duplicates
        unique_entities = {}
        for ent in entities:
            unique_id = ent.unique_id
            if unique_id not in unique_entities:
                unique_entities[unique_id] = ent
            else:
                _LOGGER.debug(
                    "Skipping duplicate entity with unique_id %s for appliance %s",
                    unique_id,
                    self.pnc_id,
                )

        self.entities = list(unique_entities.values())
        for ent in self.entities:
            ent.setup(data)


class Appliances:
    """Appliance class definition."""

    def __init__(self, appliances: dict[str, Appliance]) -> None:
        """Initialize the class."""
        self.appliances = appliances

    def __len__(self) -> int:
        """Return the number of appliances."""
        return len(self.appliances)

    def get_appliance(self, pnc_id: str) -> Appliance | None:
        """Return the appliance."""
        return self.appliances.get(pnc_id, None)

    def get_appliances(self) -> dict[str, Appliance]:
        """Return all appliances."""
        return self.appliances

    def get_appliance_ids(self) -> list[str]:
        """Return all appliance ids."""
        return list(self.appliances)
