"""Select platform for Electrolux."""

import contextlib
import logging
from typing import Any, cast

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, Platform, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.storage import Store

from .api import _filter_numeric_sentinel_values
from .const import DOMAIN, SELECT
from .coordinator import ElectroluxCoordinator
from .entity import ElectroluxEntity
from .model import ElectroluxDevice
from .util import (
    AuthenticationError,
    ElectroluxApiClient,
    execute_command_with_error_handling,
    format_command_for_appliance,
)

_LOGGER: logging.Logger = logging.getLogger(__package__)
PARALLEL_UPDATES = 0

# Storage namespace for persisting discovered program values
DISCOVERED_PROGRAMS_KEY = "electrolux_discovered_programs"
# Schema version for the discovered-programs Store
STORAGE_VERSION = 1
# Debounce window (seconds) for coalescing discovered-program writes to disk
DISCOVERED_SAVE_DELAY = 10
# These CA models report numeric flap positions, but the Developer API crashes
# with HTTP 500 for every flapPosition write tested on the real appliances.
_CA_FLAP_POSITION_WRITE_BLOCKED_MODELS = frozenset({"910280692", "910280694"})


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Configure select platform."""
    coordinator = entry.runtime_data
    if appliances := coordinator.data.get("appliances", None):
        for appliance_id, appliance in appliances.appliances.items():
            entities = [entity for entity in appliance.entities if entity.entity_type == SELECT]
            _LOGGER.debug(
                "Electrolux add %d SELECT entities to registry for appliance %s",
                len(entities),
                appliance_id,
            )
            if appliance.appliance_type in _PUREI9_TYPES:
                entities.append(
                    ElectroluxRvcModeSelect(
                        coordinator=coordinator,
                        name=appliance.name,
                        config_entry=entry,
                        pnc_id=appliance.pnc_id,
                        entity_type=SELECT,
                        entity_name="rvcMode",
                        entity_attr="rvcMode",
                        entity_source=None,
                        capability={},
                        unit=None,
                        device_class=None,
                        entity_category=None,
                        icon="mdi:fan",
                    )
                )
            async_add_entities(entities)


# PUREi9 cleaning mode, "Läge" in the Electrolux app. The PUREi9.2 reports
# powerMode 1-3 (Quiet / Smart / Power); the original PUREi9 only has Eco and
# Power and reports a boolean ecoMode in place of powerMode, while the API
# rejects ecoMode writes, so both generations are set through powerMode.
_PUREI9_TYPES = {"PUREi9"}
_RVC_MODES_GEN2: dict[str, int] = {"quiet": 1, "smart": 2, "power": 3}
_RVC_MODES_GEN1: dict[str, int] = {"eco": 1, "power": 3}


class ElectroluxRvcModeSelect(ElectroluxEntity, SelectEntity):
    """PUREi9 cleaning mode with the option names of the Electrolux app."""

    @property
    def entity_domain(self) -> str:
        """Entity domain for the entry. Used for consistent entity_id."""
        return SELECT

    @property
    def _is_gen1(self) -> bool:
        """Gen 1 PUREi9 reports ecoMode but not powerMode."""
        return self.get_state_attr("ecoMode") is not None and self.get_state_attr("powerMode") is None

    @property
    def _modes(self) -> dict[str, int]:
        return _RVC_MODES_GEN1 if self._is_gen1 else _RVC_MODES_GEN2

    @property
    def options(self) -> list[str]:
        """Return the modes this robot supports."""
        return list(self._modes)

    @property
    def current_option(self) -> str | None:
        """Return the current mode."""
        if self._is_gen1:
            eco: Any = self.get_state_attr("ecoMode")
            return "eco" if eco else "power"
        power_mode: Any = self.get_state_attr("powerMode")
        if isinstance(power_mode, bool):
            return None
        try:
            level = int(power_mode)
        except TypeError, ValueError:
            return None
        return next((mode for mode, value in _RVC_MODES_GEN2.items() if value == level), None)

    async def async_select_option(self, option: str) -> None:
        """Set the cleaning mode."""
        modes = self._modes
        if option not in modes:
            raise HomeAssistantError(f"Unsupported mode '{option}' for this robot.")
        gen1 = self._is_gen1
        value = modes[option]
        await execute_command_with_error_handling(
            self.api, self.pnc_id, {"powerMode": value}, "powerMode", _LOGGER, self.capability
        )
        if gen1:
            self._apply_optimistic_update("ecoMode", option == "eco")
        else:
            self._apply_optimistic_update("powerMode", value)


class ElectroluxSelect(ElectroluxEntity, SelectEntity):
    """Electrolux Select class."""

    def __init__(
        self,
        coordinator: Any,
        name: str,
        config_entry,
        pnc_id: str,
        entity_type: Platform,
        entity_name,
        entity_attr,
        entity_source,
        capability: dict[str, Any],
        unit,
        device_class: str,
        entity_category: EntityCategory | None,
        icon: str,
        catalog_entry: ElectroluxDevice | None = None,
    ) -> None:
        """Initialize the Select entity."""
        super().__init__(
            coordinator=coordinator,
            capability=capability,
            name=name,
            config_entry=config_entry,
            pnc_id=pnc_id,
            entity_type=entity_type,
            entity_name=entity_name,
            entity_attr=entity_attr,
            entity_source=entity_source,
            unit=unit,
            device_class=device_class,
            entity_category=entity_category,
            icon=icon,
            catalog_entry=catalog_entry,
        )
        raw_values: dict[str, Any] | None = self.capability.get("values", None)
        # Only filter numeric sentinel keys (e.g. "0") for non-numeric capabilities.
        # Numeric capabilities (e.g. temperature selects) use numeric strings as real
        # option keys — filtering them would silently drop all valid options.
        values_dict: dict[str, Any] | None = (
            _filter_numeric_sentinel_values(raw_values)
            if isinstance(raw_values, dict) and self.capability.get("type") != "number"
            else raw_values
        )
        self.options_list: dict[str, str] = {}
        if values_dict:
            values_order = list(values_dict)
            program_order = self._get_program_order()
            if program_order:
                values_order = [value for value in program_order if value in values_dict]
                values_order.extend(value for value in values_dict if value not in program_order)

            for value in values_order:
                entry: dict[str, Any] | None = values_dict.get(value)
                if entry and "disabled" in entry:
                    continue

                label = entry.get("label") if entry else self.format_label(value)
                if label is None:
                    label = self.format_label(value)
                if label is not None:
                    self.options_list[label] = value

        # Persistent store for discovered programs (label -> value), backed by
        # homeassistant.helpers.storage so discoveries survive a full restart.
        self._discovered_store: Store | None = None
        self._discovered_data: dict[str, str] = {}
        # Values that are truly "discovered" (not from catalog). Populated during
        # restore (only for values not in options_list) and at runtime when new
        # values are observed. This is a filtered subset of _discovered_data —
        # the store may contain values later provided by catalog updates, which
        # should NOT bypass program-constraint filtering.
        self._discovered_values: set[str] = set()

    def _get_program_order(self) -> list[str]:
        """Return the appliance-provided order for program selections."""
        if self.entity_attr != "programUID":
            return []

        try:
            appliance_data = getattr(self.get_appliance, "data", None)
            capabilities = getattr(appliance_data, "capabilities", None)
        except AttributeError, KeyError, TypeError:
            return []

        if not isinstance(capabilities, dict):
            return []
        order_capability = capabilities.get("userSelections/programsOrder")
        if not isinstance(order_capability, dict):
            return []
        items = order_capability.get("items")
        if not isinstance(items, list):
            return []
        return [item for item in items if isinstance(item, str)]

    def _get_discovered_store(self) -> Store | None:
        """Return the per-entity Store for discovered programs, or None.

        Returns None when hass is unavailable or the unique_id cannot be
        computed (e.g. in unit tests with a mock config entry).
        """
        if not getattr(self, "hass", None):
            return None
        try:
            key = f"{DISCOVERED_PROGRAMS_KEY}_{self.unique_id}".replace("/", "_")
        except TypeError:
            return None
        except AttributeError:
            return None
        return Store(self.hass, STORAGE_VERSION, key)

    async def async_added_to_hass(self) -> None:
        """Restore discovered program values once hass is available.

        HA assigns ``self.hass`` after ``__init__``, so the persistent store can
        only be read here, not in the constructor (#65).
        """
        await super().async_added_to_hass()
        await self._async_restore_discovered_programs()

    async def async_will_remove_from_hass(self) -> None:
        """Clean up persistent store when entity is removed."""
        await super().async_will_remove_from_hass()
        if self._discovered_store is not None:
            await self._discovered_store.async_remove()
            self._discovered_store = None

    async def _async_restore_discovered_programs(self) -> None:
        """Load persisted discovered programs and merge them into options.

        Restores program values observed in reported state in a prior session
        but absent from the initial capabilities (e.g. GUIDED programs on SO
        ovens). Each restored value is added to ``options_list`` (so it renders)
        and ``_discovered_values`` (so it survives program-constraint filtering).
        """
        self._discovered_store = self._get_discovered_store()
        if self._discovered_store is None:
            return

        data = await self._discovered_store.async_load()
        if not isinstance(data, dict):
            return
        self._discovered_data = dict(data)
        cleaned_data = dict(self._discovered_data)

        for label, value in self._discovered_data.items():
            mapped_value = self._mapped_option_value(value)
            if mapped_value != value and mapped_value in self.options_list.values():
                _LOGGER.debug(
                    "Discarding stale discovered option %s for %s; it maps to %s",
                    value,
                    self.entity_attr,
                    mapped_value,
                )
                cleaned_data.pop(label, None)
                continue

            # Only restore values not already provided by capabilities;
            # capabilities take precedence and are not "discovered".
            if value not in self.options_list.values():
                self.options_list[label] = value
                self._discovered_values.add(value)
                _LOGGER.debug(
                    "Restored discovered program %s for %s",
                    value,
                    self.entity_attr,
                )
        if cleaned_data != self._discovered_data:
            self._discovered_data = cleaned_data
            self._discovered_store.async_delay_save(lambda: self._discovered_data)

    def _persist_discovered_program(self, value: str, label: str) -> None:
        """Persist a newly-discovered program value to the entity store.

        Called when an unknown program value is observed in reported state, so
        it remains selectable across HA restarts. Uses a debounced delayed save
        and is a no-op until the store is initialised in async_added_to_hass.
        """
        if self._discovered_store is None:
            return
        if self._discovered_data.get(label) == value:
            return

        self._discovered_data[label] = value
        self._discovered_store.async_delay_save(lambda: self._discovered_data, DISCOVERED_SAVE_DELAY)

        _LOGGER.info(
            "Discovered new program %s (%s) for %s on appliance %s. Will remain available after restart.",
            value,
            label,
            self.entity_attr,
            self.pnc_id,
        )

    @property
    def entity_domain(self):
        """Entity domain for the entry. Used for consistent entity_id."""
        return SELECT

    @property
    def available(self) -> bool:
        """Check if the entity is available."""
        if not super().available:
            return False

        # All select entities are always available regardless of program support
        return True

    def format_label(self, value: str | float | bool | None) -> str | None:
        """Convert input to label string value."""
        if value is None:
            return None
        if isinstance(value, str):
            value = value.replace("_", " ").title()
        if self.unit == UnitOfTemperature.CELSIUS:
            value = f"{value} °C"
        elif self.unit == UnitOfTemperature.FAHRENHEIT:
            value = f"{value} °F"
        return str(value)

    def _mapped_option_value(self, value: Any) -> Any:
        """Map a reported raw value to its catalog-defined option value."""
        if not self.catalog_entry or not self.catalog_entry.value_mapping or isinstance(value, bool):
            return value

        mapping = self.catalog_entry.value_mapping
        try:
            if value in mapping:
                return mapping[value]
        except TypeError:
            return value

        string_value = str(value)
        for raw_value, option_value in mapping.items():
            if str(raw_value) == string_value:
                return option_value
        return value

    def _raw_numeric_option_value(self, value: Any) -> Any:
        """Map a numeric-capability option value back to its raw command value."""
        if (
            str(self.capability.get("type", "")).lower() not in {"number", "float", "integer", "int"}
            or not self.catalog_entry
            or not self.catalog_entry.value_mapping
        ):
            return value

        option_value = str(value).casefold()
        for raw_value, mapped_value in self.catalog_entry.value_mapping.items():
            if str(mapped_value).casefold() != option_value:
                continue
            try:
                float(raw_value)
            except TypeError, ValueError:
                continue
            return raw_value
        return value

    def _ca_flap_position_write_blocked_model(self) -> str | None:
        """Return the model when CA flap writes are known to fail server-side."""
        if self.entity_attr != "flapPosition":
            return None

        appliance = self.get_appliance
        model = str(getattr(appliance, "model", "") or "").partition("_")[0]
        if model in _CA_FLAP_POSITION_WRITE_BLOCKED_MODELS:
            return model

        pnc_model = self.pnc_id.removeprefix("1:").partition("_")[0]
        if pnc_model in _CA_FLAP_POSITION_WRITE_BLOCKED_MODELS:
            return pnc_model
        return None

    @property
    def current_option(self) -> str:
        """Return the current option."""
        # CONFIG entities (persistent settings) are not program-dependent, always check value
        # Other entities need program support check
        if self._entity_category != EntityCategory.CONFIG:
            # If not supported by current program, show no selection
            if not self._is_supported_by_program():
                return ""

        value = self.extract_value()

        if value is None:
            return ""

        if self.catalog_entry and self.catalog_entry.value_mapping:
            mapped_value = self._mapped_option_value(value)
            _LOGGER.debug("Mapping %s: %s to %s", self.json_path, value, mapped_value)
            value = mapped_value

        label = None
        if value is not None:
            str_value = str(value)
            str_value_upper = str_value.upper()
            for k, v in self.options_list.items():
                if v == str_value or v.upper() == str_value_upper:
                    label = k
                    break
            if label is None:
                _LOGGER.debug(
                    "Electrolux value %s not in options list %s, will add dynamically",
                    value,
                    list(self.options_list.values()),
                )
        # When value not in the catalog → add the value to the list dynamically.
        # For non-numeric capability types, guard against numeric sentinel values
        # (e.g. "0") that the appliance may report as a transient/default state.
        # For numeric capability types, all numeric values are valid options.
        if label is None:
            str_value = str(value) if value is not None else ""
            is_numeric_capability = self.capability.get("type") == "number"
            is_numeric_sentinel = str_value != "" and str_value.lstrip("-").isdigit() and not is_numeric_capability
            cap_values: dict = self.capability.get("values") or {}
            is_disabled_value = any(
                k.upper() == str_value.upper() and isinstance(v, dict) and v.get("disabled")
                for k, v in cap_values.items()
            )
            if str_value and not is_numeric_sentinel and not is_disabled_value:
                label = self.format_label(value)
                if label is not None and value is not None:
                    self.options_list[label] = str_value
                    # Mark as discovered so it survives program-constraint
                    # filtering in ``options`` within this session (#65)
                    self._discovered_values.add(str_value)
                    # Persist the discovery so it survives HA restart
                    self._persist_discovered_program(str_value, label)
            elif is_disabled_value:
                # Disabled capability values (e.g. AC ``autoClean``, ``OFF``)
                # are not user-selectable, but the device can be IN that
                # state — show a read-only label so the UI does not display
                # ``unknown`` (#58). The label is NOT persisted in
                # options_list; the ``options`` property injects it
                # transiently while the value is current.
                label = self.format_label(value)
                _LOGGER.debug(
                    "Electrolux disabled-value %r shown as transient read-only label %r for %s",
                    value,
                    label,
                    self.entity_attr,
                )
            else:
                _LOGGER.debug(
                    "Electrolux skipping numeric sentinel value %r for %s",
                    value,
                    self.entity_attr,
                )

        return str(label or "")

    async def async_select_option(self, option: str) -> None:
        """Change the selected option."""
        if model := self._ca_flap_position_write_blocked_model():
            raise HomeAssistantError(
                f"Cannot change flapPosition: the Electrolux Developer API does not "
                f"currently support this command for model {model}.",
                translation_domain=DOMAIN,
                translation_key="command_not_supported_by_model",
                translation_placeholders={"attr": "flapPosition", "model": model},
            )

        # CONFIG entities (persistent settings) are not program-dependent, skip check
        # Other entities need program support check
        if self._entity_category != EntityCategory.CONFIG:
            # Check if supported by current program
            if not self._is_supported_by_program():
                _LOGGER.warning(
                    "Cannot select option %s for appliance %s: not supported by current program",
                    option,
                    self.pnc_id,
                )
                raise HomeAssistantError(
                    f"Cannot change '{self.entity_attr}': not supported by current program '{self._get_current_program_name() or 'unknown'}'",
                    translation_domain=DOMAIN,
                    translation_key="not_supported_by_program",
                    translation_placeholders={
                        "attr": self.entity_attr,
                        "program": self._get_current_program_name() or "unknown",
                    },
                )

        # Check if appliance is connected before sending command
        if not self.is_connected():
            connectivity_state = self.reported_state.get("connectivityState", "unknown")
            _LOGGER.warning(
                "Appliance %s is not connected (state: %s), cannot select option %s",
                self.pnc_id,
                connectivity_state,
                option,
            )
            raise HomeAssistantError(
                f"Appliance is offline (current state: {connectivity_state}). "
                "Please check that the appliance is plugged in, has network connectivity and is connected to cloud services.",
                translation_domain=DOMAIN,
                translation_key="appliance_offline",
                translation_placeholders={"state": str(connectivity_state)},
            )

        # Remote control validation removed - API handles this with precise appliance-specific rules.
        # Different appliances have different states (ENABLED, NOT_SAFETY_RELEVANT_ENABLED, persistentRemoteControl)
        # that only the API can accurately validate. Error handling in util.py displays friendly messages.

        value: Any = self.options_list.get(option, None)
        if value is None:
            raise HomeAssistantError(
                "Invalid option",
                translation_domain=DOMAIN,
                translation_key="invalid_option",
            )

        # Rate limit commands
        await self._rate_limit_command()
        value = self._raw_numeric_option_value(value)

        if (
            isinstance(self.unit, UnitOfTemperature)
            or self.entity_attr.startswith("targetTemperature")
            or self.entity_name.startswith("targetTemperature")
        ):
            # Attempt to convert the option to a float
            with contextlib.suppress(ValueError):
                value = float(value)

        # Format the value according to appliance capabilities
        formatted_value = format_command_for_appliance(self.capability, self.entity_attr, value)

        _LOGGER.debug(
            "Electrolux select option before reported status %s",
            (self.appliance_status.get("properties", {}).get("reported", {}) if self.appliance_status else {}),
        )

        client: ElectroluxApiClient = self.api
        command: dict[str, Any] = {}
        if not self.is_dam_appliance:
            # Legacy appliances: send as top-level property, but respect entity_source
            # when the capability key has a slash (e.g. userSelections/humidityTarget).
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
        elif self.entity_source:
            if self.entity_source == "userSelections":
                # Safer access to avoid KeyError if userSelections is missing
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
                        self.entity_source: {
                            "programUID": program_uid,
                            self.entity_attr: formatted_value,
                        },
                    }
                else:
                    self._warn_if_appliance_level_write(self.entity_attr)
                    command = {self.entity_source: {self.entity_attr: formatted_value}}
            else:
                command = {self.entity_source: {self.entity_attr: formatted_value}}
        else:
            if self.entity_attr == "program":
                # For program changes, include programUID from userSelections
                reported = (
                    self.appliance_status.get("properties", {}).get("reported", {}) if self.appliance_status else {}
                )
                program_uid = reported.get("userSelections", {}).get("programUID")
                if program_uid:
                    command = {
                        "userSelections": {
                            "programUID": program_uid,
                            "program": formatted_value,
                        }
                    }
                else:
                    command = {self.entity_attr: formatted_value}
            else:
                command = {self.entity_attr: formatted_value}

        # Wrap DAM commands in the required format
        if self.is_dam_appliance:
            command = {"commands": [command]}  # type: ignore[dict-item]

        _LOGGER.debug("Electrolux select option %s", command)
        try:
            result = await execute_command_with_error_handling(
                client, self.pnc_id, command, self.entity_attr, _LOGGER, self.capability
            )
        except AuthenticationError as auth_ex:
            # Handle authentication errors by triggering reauthentication
            coordinator: ElectroluxCoordinator = self.coordinator  # type: ignore[assignment]
            await coordinator.handle_authentication_error(auth_ex)
            return  # Explicit return (unreachable but clear)
        except Exception:
            # Re-raise any errors from execute_command_with_error_handling
            raise

        _LOGGER.debug("Electrolux select option result %s", result)

        if self.entity_attr in {"program", "programUID"}:
            cast(ElectroluxCoordinator, self.coordinator)._clear_commanded_user_selections(self.pnc_id)

        # Optimistically update local state using base class helper method
        self._apply_optimistic_update(self.entity_attr, formatted_value)

        # Note: targetTemperatureC is automatically updated by the Electrolux API when program changes
        # We do NOT need to manually send a temperature command - it creates cache conflicts

    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator.

        This method updates the appliance status from coordinator data and
        immediately writes the new state to Home Assistant. Select entities
        rely on the base class's cache management to ensure reported_state
        is always current for option filtering.
        """
        # Call parent to update caches and detect program changes
        super()._handle_coordinator_update()

    @property
    def options(self) -> list[str]:
        """Return a set of selectable options filtered by program constraints.

        This method dynamically filters available options based on the current
        appliance program. When a program specifies allowed values, only those
        options are presented to prevent invalid selections.

        The filtering process:
        1. Start with all configured options from the catalog
        2. Check for program-specific value constraints
        3. Filter options to only include program-allowed values
        4. Fall back to all options if no program constraints exist
        5. If ``current_option`` resolves to a label not in ``options_list``
           (a disabled capability value reported by the device), append it
           so ``SelectEntity``'s ``current_option in options`` invariant
           holds (#58). Read-only by virtue of being absent from
           ``options_list`` — the user can see the state but not select it.

        Returns:
            list[str]: Filtered list of selectable option labels
        """
        if self._ca_flap_position_write_blocked_model():
            current = self.current_option
            return [current] if current else []

        # Start with all available options
        all_options = list(self.options_list.keys())

        # Check for program-specific value constraints
        program_values = self._get_program_constraint("values")
        if program_values is not None and isinstance(program_values, list):
            # Filter options to only include those allowed by the program
            allowed_values = {str(v) for v in program_values}
            all_options = [label for label, value in self.options_list.items() if str(value) in allowed_values]
            # Re-add discovered programs filtered out by program constraints
            # (e.g., GUIDED programs on SO ovens — valid but never enumerated
            # by the API). They are always selectable once discovered. (#65)
            if self._discovered_values:
                for label, value in self.options_list.items():
                    if value in self._discovered_values and label not in all_options:
                        all_options.append(label)

        # Append the current label if it falls outside the persistent
        # options_list — currently only happens for disabled capability
        # values (#58). Reusing ``current_option`` keeps the disabled-value
        # detection in one place.
        current = self.current_option
        if current and current not in all_options:
            all_options.append(current)

        return all_options
