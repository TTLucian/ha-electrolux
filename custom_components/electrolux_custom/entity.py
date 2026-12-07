"""Entity platform for Electrolux."""

import hashlib
import logging
import re
import time
from dataclasses import dataclass
from enum import Enum, auto
from typing import Any, cast

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from .const import (
    CONF_API_KEY,
    DOMAIN,
    FOOD_PROBE_STATE_NOT_INSERTED,
    REMOTE_CONTROL_DISABLED,
    REMOTE_CONTROL_ENABLED,
    REMOTE_CONTROL_NOT_SAFETY_RELEVANT_ENABLED,
)
from .coordinator import ElectroluxCoordinator
from .model import ElectroluxDevice
from .models import Appliance, Appliances, ApplianceState, _set_nested_value
from .util import ElectroluxApiClient

# Numbered care and maintenance entries, e.g. "applianceCareAndMaintenance0/3".
_MAINTENANCE_SOURCE = re.compile(r"applianceCareAndMaintenance\d+/(\d+)")

_LOGGER: logging.Logger = logging.getLogger(__package__)

# Selects that several sources share by leaf name (userSelections, cyclePersonalization,
# dwywDataToDryer). Outside userSelections they get a source-prefixed translation key.
_SOURCE_SPECIFIC_SELECT_SOURCES = frozenset({"cyclePersonalization", "dwywDataToDryer"})
_SOURCE_SPECIFIC_SELECT_KEYS = frozenset(
    {"analogspinspeed", "analogtemperature", "extrarinsenumber", "programuid", "timemanagerlevel"}
)
_BLOCKED_USER_SELECTION_WRITES = frozenset(
    {
        ("911434933_00", "autoDoorOpener"),
    }
)


class UserSelectionsCommandPolicy(Enum):
    """Preserve the existing command-shape policy for one userSelections caller."""

    MINIMAL_REQUIRED_PROGRAM_UID = auto()
    MINIMAL_OPTIONAL_PROGRAM_UID = auto()
    FULL_IF_PROGRAM_LEVEL = auto()
    FULL_IF_PROGRAM_UID = auto()
    ALWAYS_WITH_PROGRAM_UID = auto()
    PROGRAM_UID_WRAPPER_OR_FLAT = auto()
    BARE = auto()


@dataclass(frozen=True, slots=True)
class UserSelectionsCommand:
    """Command plus optional full-selection authority metadata."""

    command: dict[str, Any]
    previous_selections: dict[str, Any] | None = None
    commanded_selections: dict[str, Any] | None = None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Configure entity platform."""
    coordinator = entry.runtime_data
    if appliances := coordinator.data.get("appliances", None):
        for appliance_id, appliance in appliances.appliances.items():
            entities = [entity for entity in appliance.entities if entity.entity_type == "entity"]

            # Filter out fPPN_ prefixed entities if a matching non-prefixed entity exists
            filtered_entities = []
            entity_attrs = {entity.entity_attr for entity in entities}

            for entity in entities:
                entity_attr_lower = entity.entity_attr.lower()
                # Skip fPPN prefixed entities if a matching non-prefixed entity exists
                if entity_attr_lower.startswith("fppn"):
                    base_attr = entity_attr_lower.replace("fppn_", "").replace("fppn", "").strip("_")
                    # Build a set of candidate bare names to match against.
                    # fPPN keys often embed a 2-4 char appliance-type abbreviation
                    # (e.g. "fPPN_OVWaterTankEmpty" → base "ovwatertankempty" → also
                    # try stripping the "ov" prefix → "watertankempty").
                    base_attrs_to_try = {base_attr}
                    for prefix_len in (2, 3, 4):
                        if len(base_attr) > prefix_len:
                            base_attrs_to_try.add(base_attr[prefix_len:])
                    # Check if any non-fPPN version exists
                    has_matching_base = any(
                        other_attr.lower().replace("fppn_", "").replace("fppn", "").strip("_") in base_attrs_to_try
                        for other_attr in entity_attrs
                        if not other_attr.lower().startswith("fppn")
                    )
                    if has_matching_base:
                        _LOGGER.debug(
                            "Skipping duplicate fPPN entity %s for appliance %s (base entity exists)",
                            entity.entity_attr,
                            appliance_id,
                        )
                        continue

                filtered_entities.append(entity)

            entities = filtered_entities
            _LOGGER.debug(
                "Electrolux add %d entities to registry for appliance %s",
                len(entities),
                appliance_id,
            )
            # Register suggested object_ids so new installs get clean, slugified ids
            # while existing entities tracked by the entity registry (via unique_id)
            # are preserved.
            try:
                registry = er.async_get(hass)
                for entity in entities:
                    try:
                        brand = getattr(appliance, "brand", "") or ""
                        name = getattr(appliance, "name", "") or ""
                        source = entity.entity_source or ""
                        attr = entity.entity_attr or ""
                        object_id = "_".join(part for part in [brand, name, source, attr] if part)
                        object_id = slugify(object_id)
                        if not object_id:
                            fallback_parts = [entity.pnc_id]
                            if attr:
                                fallback_parts.append(str(attr))
                            object_id = slugify("_".join(fallback_parts)) or "electrolux_entity"
                        registry.async_get_or_create(
                            entity.entity_domain,
                            DOMAIN,
                            entity.unique_id,
                            suggested_object_id=object_id,
                            config_entry=entry,
                        )
                    except Exception:  # defensive: ensure entity creation still proceeds
                        _LOGGER.debug("Could not register suggested id for entity %s", entity)
            except Exception:
                _LOGGER.debug("Entity registry unavailable, skipping suggested id registration")

            async_add_entities(entities)


class ElectroluxEntity(CoordinatorEntity):
    """Class for Electorolux devices."""

    _attr_has_entity_name = True

    appliance_status: ApplianceState | dict[str, Any] | None

    @property
    def _name_translation_key(self) -> str | None:
        """Return translation key for entity name resolution."""
        return super()._name_translation_key

    def __init__(
        self,
        coordinator: ElectroluxCoordinator,
        name: str,
        config_entry,
        pnc_id: str,
        entity_type: Platform | None,
        entity_name,
        entity_attr: str,
        entity_source,
        capability: dict[str, Any],
        unit: str | None,
        device_class: Any,
        entity_category: EntityCategory | None,
        icon: str | None,
        state_class: Any | None = None,
        catalog_entry: ElectroluxDevice | None = None,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self.root_attribute = ["properties", "reported"]
        self.data: Appliances | None = None
        self.coordinator = coordinator

        # Initialize appliance_status from coordinator data immediately
        # This ensures entities have state on first load, not just after SSE updates
        self.appliance_status: ApplianceState | dict[str, Any] | None = None
        if coordinator.data:
            appliances = coordinator.data.get("appliances")
            if appliances:
                appliance = appliances.get_appliance(pnc_id)
                if appliance:
                    self.appliance_status = appliance.state

        self._name = name
        self._icon = icon
        self._device_class = device_class
        self._entity_category = entity_category
        self._catalog_entry = catalog_entry
        self.api: ElectroluxApiClient = coordinator.api
        self.entity_name = entity_name
        self.entity_attr = entity_attr
        self.entity_type = entity_type
        self.entity_source = entity_source
        self.config_entry = config_entry
        self.pnc_id = pnc_id
        self.unit = unit
        self._state_class = state_class
        self.capability = capability

        # Performance cache: reported_state updated by coordinator
        # Initialize cache from appliance_status if available
        self._reported_state_cache: dict[str, Any] = {}
        if self.appliance_status and isinstance(self.appliance_status, dict):
            self._reported_state_cache = self.appliance_status.get("properties", {}).get("reported", {})

        # Performance cache: program support/constraints (cleared on program change)
        self._program_cache_key = self._get_current_program_name()
        self._is_supported_cache: bool | None = None
        self._constraints_cache: dict[str, Any] = {}

        # Set entity_key for consistent FRIENDLY_NAMES lookup
        # Strip any 'fppn' prefix (with or without underscore) and make case-insensitive for robust matching
        entity_attr_lower = entity_attr.lower()
        if entity_attr_lower.startswith("fppn_"):
            self.entity_key = entity_attr_lower.replace("fppn_", "").strip("_")
        elif entity_attr_lower.startswith("fppn"):
            self.entity_key = entity_attr_lower.replace("fppn", "").strip("_")
        else:
            self.entity_key = entity_attr_lower.strip("_")

        # Set translation_key for icons.json lookup and HA entity-name translation.
        # Sanitize entity_attr to a valid HA translation key: lowercase, non-alphanumeric → '_',
        # collapse duplicate underscores, strip leading/trailing underscores.
        # Use entity_key (which strips any fPPN prefix) so the key matches the
        # catalog/strings.json translations, which never carry the fPPN prefix.
        _tk = self.entity_key.replace("/", "_")
        while "__" in _tk:
            _tk = _tk.replace("__", "_")
        self._attr_translation_key = _tk.strip("_")
        # These selects exist under userSelections and under other sources with the
        # same leaf name; give the others their own key so each can be named apart.
        if (
            entity_type == Platform.SELECT
            and entity_source in _SOURCE_SPECIFIC_SELECT_SOURCES
            and self._attr_translation_key in _SOURCE_SPECIFIC_SELECT_KEYS
        ):
            self._attr_translation_key = f"{entity_source.lower()}_{self._attr_translation_key}"

        # The care and maintenance entries are numbered ("applianceCareAndMaintenance0/3"):
        # pass the number so one translation key names all of them ("Maintenance {index} ...").
        if self.entity_source and (match := _MAINTENANCE_SOURCE.fullmatch(self.entity_source)):
            self._attr_translation_placeholders = {"index": match.group(1)}

        # Do not force `entity_id` here. Home Assistant's entity registry
        # manages stable `entity_id` values based on `unique_id`.
        # Preserving or migrating existing entity_ids should be done
        # via the entity registry APIs during setup, not by assigning
        # `self.entity_id` here which can break users' automations.

        _LOGGER.debug("Electrolux new entity %s for appliance %s", name, pnc_id)

    def setup(self, data: Appliances) -> None:
        """Initialize setup."""
        self.data = data

    @property
    def entity_domain(self) -> str:
        """Entity domain for the entry. Must be overridden by subclasses."""
        raise NotImplementedError  # pragma: no cover

    @property
    def name(self) -> str:
        """Return the entity name, localized when Home Assistant can resolve it.

        Home Assistant resolves the name from ``translation_key`` against the user's
        language catalog (``translations/<lang>.json``), falling back to the English
        ``strings.json``. When no translation key exists, or the entity has not been
        attached to a platform yet (e.g. during unit tests), fall back to the
        integration's English display name so every entity always has a valid label.
        """
        if self.platform_data is not None and self.translation_key is not None:
            if (name_translation_key := self._name_translation_key) and (
                name := self.platform_data.platform_translations.get(name_translation_key)
            ):
                return self._substitute_name_placeholders(name)
        return self._name

    @property
    def unique_id(self) -> str:
        """Return a unique ID to use for this entity."""
        # Use stable unique_id based on API key hash for consistent entity IDs
        api_key = self.config_entry.data.get(CONF_API_KEY, "")
        api_key_hash = hashlib.sha256(api_key.encode()).hexdigest()[:16] if api_key else "unknown"
        # Normalize entity_attr by removing fPPN prefix for consistent unique_ids
        normalized_attr = self.entity_attr.lower()
        if normalized_attr.startswith("fppn_"):
            normalized_attr = normalized_attr.replace("fppn_", "").strip("_")
        elif normalized_attr.startswith("fppn"):
            normalized_attr = normalized_attr.replace("fppn", "").strip("_")
        else:
            normalized_attr = normalized_attr.strip("_")
        return f"{api_key_hash}-{normalized_attr}-{self.entity_source or 'root'}-{self.pnc_id}"

    # NOTE: available property is intentionally not implemented
    # Reason: Setting available=False hides the entity value completely,
    # which is undesirable - we want users to see the last known state
    # even when the appliance is disconnected.
    #
    # If we need to show connection status, we should:
    # 1. Add a separate connection_state sensor
    # 2. Use entity attributes to show "Last updated: X minutes ago"
    # 3. Keep the entity available=True to preserve value visibility
    # @property
    # def available(self) -> bool:
    #     if (self._entity_category == EntityCategory.DIAGNOSTIC
    #             or self.entity_attr in ALWAYS_ENABLED_ATTRIBUTES):
    #         return True
    #     connection_state = self.get_connection_state()
    #     if connection_state and connection_state != "disconnected":
    #         return True
    #     return False

    @property
    def should_poll(self) -> bool:
        """Confirm if device should be polled."""
        return False

    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator.

        State updates arrive via SSE streaming with sub-second latency,
        so no optimistic caching is needed.
        """
        if self.coordinator.data is None:
            return

        appliances = self.coordinator.data.get("appliances", None)
        if appliances is None:
            return

        # Update internal state from SSE stream
        appliance = appliances.get_appliance(self.pnc_id)
        if appliance is None:
            # Appliance was removed from the coordinator; skip update
            return
        self.appliance_status = appliance.state

        # Performance: Cache reported_state to avoid repeated dict lookups
        if self.appliance_status and isinstance(self.appliance_status, dict):
            self._reported_state_cache = self.appliance_status.get("properties", {}).get("reported", {})
        else:
            self._reported_state_cache = {}

        # Performance: Invalidate program caches if program changed.
        current_program = self._get_current_program_name()
        if current_program != self._program_cache_key:
            self._program_cache_key = current_program
            self._is_supported_cache = None
            self._constraints_cache.clear()

        self.async_write_ha_state()

    def get_state_attr(self, path: str) -> str | None:
        """Return value of other appliance attributes.

        Used for the evaluation of state_mapping one property to another.
        """
        if path in self.reported_state:
            return self.reported_state[path]

        value: Any = self.reported_state
        for part in path.split("/"):
            if not isinstance(value, dict):
                return None
            value = value.get(part)
            if value is None:
                return None
        return value

    @property
    def reported_state(self) -> dict[str, Any]:
        """Return reported state of the appliance.

        Performance: Returns cached value populated in _handle_coordinator_update()
        to avoid repeated dict.get() chains (called dozens of times per render).
        """
        return self._reported_state_cache

    @reported_state.setter
    def reported_state(self, value: dict[str, Any] | None) -> None:
        """Set reported state for testing purposes."""
        if not hasattr(self, "appliance_status") or not self.appliance_status:
            self.appliance_status = {"properties": {"reported": {}}}

        # Ensure properties structure exists
        if not isinstance(self.appliance_status, dict):
            self.appliance_status = {"properties": {"reported": {}}}
        elif "properties" not in self.appliance_status or not isinstance(self.appliance_status["properties"], dict):
            self.appliance_status["properties"] = {"reported": {}}
        elif "reported" not in self.appliance_status["properties"] or not isinstance(
            self.appliance_status["properties"]["reported"], dict
        ):
            self.appliance_status["properties"]["reported"] = {}

        if value is None:
            self.appliance_status["properties"]["reported"] = {}
            self._reported_state_cache = {}
        else:
            self.appliance_status["properties"]["reported"] = value
            # Also update the cache for testing (normally done by _handle_coordinator_update)
            self._reported_state_cache = value

    def _command_state_path(self, attr: str) -> str:
        """Return the reported-state path corresponding to a command attribute."""
        command_path = f"{self.entity_source}/{attr}" if self.entity_source else attr
        if attr != self.entity_attr or self.catalog_entry is None:
            return command_path
        return self.catalog_entry.command_state_path or command_path

    def _apply_optimistic_update(self, attr: str, value: Any, log_message: str | None = None) -> None:
        """Apply optimistic state update after successful command.

        This updates the local state immediately to prevent UI "snap back" while
        waiting for SSE confirmation. SSE updates will override if actual state differs.

        For entities with entity_source (e.g. userSelections/extraPowerOption),
        the update is written into the correct nested sub-dict so that
        extract_value() continues to read from the right location and SSE
        incremental updates (which also target the nested path) are not masked
        by a stale top-level key.

        Args:
            attr: Attribute name to update (leaf key, without source prefix)
            value: New value (should be API format, not UI format)
            log_message: Optional custom log message suffix
        """
        if (
            self.appliance_status
            and isinstance(self.appliance_status, dict)
            and "properties" in self.appliance_status
            and "reported" in self.appliance_status["properties"]
        ):
            reported = self.appliance_status["properties"]["reported"]
            command_path = f"{self.entity_source}/{attr}" if self.entity_source else attr
            state_path = self._command_state_path(attr)
            previous_value = self.get_state_attr(state_path)
            cast(ElectroluxCoordinator, self.coordinator)._record_commanded_value(
                self.pnc_id,
                state_path,
                previous_value,
                value,
            )

            if state_path != command_path:
                _set_nested_value(reported, state_path, value)
                _set_nested_value(self._reported_state_cache, state_path, value)
            elif self.entity_source:
                if "/" in self.entity_source:
                    # Multi-level source path — navigate to the innermost dict
                    r_target: dict[str, Any] = reported
                    c_target: dict[str, Any] = self._reported_state_cache
                    for part in self.entity_source.split("/"):
                        if not isinstance(r_target.get(part), dict):
                            r_target[part] = {}
                        r_target = r_target[part]
                        if not isinstance(c_target.get(part), dict):
                            c_target[part] = {}
                        c_target = c_target[part]
                    r_target[attr] = value
                    c_target[attr] = value
                else:
                    # Single-level source: e.g., "userSelections", "fridge", "freezer"
                    if not isinstance(reported.get(self.entity_source), dict):
                        reported[self.entity_source] = {}
                    reported[self.entity_source][attr] = value
                    if not isinstance(self._reported_state_cache.get(self.entity_source), dict):
                        self._reported_state_cache[self.entity_source] = {}
                    self._reported_state_cache[self.entity_source][attr] = value
            else:
                reported[attr] = value
                self._reported_state_cache[attr] = value

            # Only write state if entity has been added to HA (skip in tests)
            if self.entity_id:
                self.async_write_ha_state()

            # Log with custom message or default
            if log_message:
                _LOGGER.debug(
                    "Optimistically updated %s to %s (%s)",
                    state_path,
                    value,
                    log_message,
                )
            else:
                _LOGGER.debug(
                    "Optimistically updated %s to %s (will be confirmed by SSE)",
                    state_path,
                    value,
                )

            # Apply capability-defined trigger side-effects.
            # E.g. setting extraPowerOption=True causes the appliance to also
            # reset glassCareOption and extraSilentOption to False.  We mirror
            # those changes locally so sibling switch entities update immediately.
            self._apply_triggered_updates(attr, value)

    def _apply_triggered_updates(self, attr: str, new_value: Any) -> None:
        """Write optimistic side-effects from capability triggers.

        When a switch is toggled, the appliance may automatically reset related
        options (e.g. extraPowerOption=True forces glassCareOption=False).  This
        method reads the capability triggers for the changed attribute and writes
        the triggered ``default`` values into the shared ``reported`` dict, then
        notifies the coordinator so all sibling entities re-render.

        Only ``{operand_1: "value", operand_2: X, operator: "eq"}`` conditions
        are handled — these cover all known DW/WM/dryer option triggers.

        A trigger action's ``default`` is treated as a forced value only when
        the action contains nothing but ``default``.  Actions that also carry
        schema metadata (min/max/step/type/access/values/disabled) describe
        constraints in the new mode but do not mean the device changed the
        value — writing such defaults into ``reported`` produces phantom UI
        state until the next coordinator poll (see issue #70).
        """
        if not self.appliance_status:
            return

        # tDEconomy switches are mutually exclusive: when one is toggled ON, the
        # others must be off in HA's state as well (#309).
        if attr.startswith("tDEconomy_") and new_value:
            reported = cast(dict, self.appliance_status).get("properties", {}).get("reported", {})
            if isinstance(reported, dict):
                us = reported.get("userSelections")
                if isinstance(us, dict):
                    for sibling in ("tDEconomy_Eco", "tDEconomy_Quick", "tDEconomy_Night"):
                        if sibling != attr:
                            us[sibling] = False
                            cache = self._reported_state_cache
                            if isinstance(cache.get("userSelections"), dict):
                                cache["userSelections"][sibling] = False
            self.coordinator.async_set_updated_data(self.coordinator.data)

        appliance = self.get_appliance
        if not (hasattr(appliance, "data") and appliance.data):
            return
        if not (hasattr(appliance.data, "capabilities") and appliance.data.capabilities):
            return

        cap_key = f"{self.entity_source}/{attr}" if self.entity_source else attr
        cap_def = appliance.data.capabilities.get(cap_key) or appliance.data.capabilities.get(attr)
        if not isinstance(cap_def, dict):
            return

        triggers = cap_def.get("triggers", [])
        if not triggers:
            return

        reported = cast(dict, self.appliance_status).get("properties", {}).get("reported", {})
        if not isinstance(reported, dict):
            return
        applied = False
        constraints_changed = False

        for trigger in triggers:
            if not isinstance(trigger, dict):
                continue

            # Evaluate trigger condition.
            # The common form is {operand_1: "value", operand_2: expected, operator: "eq"},
            # where "value" is a placeholder for the new value being set.
            condition = trigger.get("condition", {})
            operator = "eq"
            if condition:
                operator = condition.get("operator", "eq")
                op1 = condition.get("operand_1")
                op2 = condition.get("operand_2")
                # Resolve "value" placeholder to the actual new value
                if op1 == "value":
                    op1 = new_value
                if op2 == "value":
                    op2 = new_value
                # Skip complex (dict) operands — not needed for known triggers
                if isinstance(op1, dict) or isinstance(op2, dict):
                    continue
                if operator == "eq" and op1 != op2:
                    continue
                if operator == "ne" and op1 == op2:
                    continue

            action = trigger.get("action", {})
            for affected_key, action_def in action.items():
                if not isinstance(action_def, dict):
                    continue
                if "default" not in action_def:
                    if affected_key != attr:
                        constraints_changed = True
                    continue
                triggered_value = action_def["default"]
                # "$default" is a sentinel meaning "restore the program default" or
                # "keep as-is" — not a literal value to write. Skip it to avoid
                # sending the string "$default" to the cloud (#309 follow-up).
                if triggered_value == "$default":
                    continue
                # Only apply scalar defaults; dict/list values are capability-level
                # metadata (e.g. Workmode triggers that describe Fanspeed constraints)
                # — writing them directly to reported state would corrupt select
                # entity options (they would appear as str(dict) option labels).
                if isinstance(triggered_value, (dict, list)):
                    _LOGGER.debug(
                        "Skipping non-scalar trigger default for %s: %s",
                        affected_key,
                        triggered_value,
                    )
                    continue

                # Constraints-declaration shape (issue #70): the action describes
                # what the affected attribute looks like in the new mode but the
                # device does not actually reset the value.  A force-value
                # action contains nothing but ``default``; anything else is a
                # constraints declaration and the default is informational.
                # _is_disabled_by_trigger handles availability/lockout via a
                # separate code path against the same ``action_def``.
                if action_def.keys() != {"default"}:
                    if affected_key != attr:
                        constraints_changed = True
                    _LOGGER.debug(
                        "Skipping trigger default for %s — action declares constraints, not a forced value",
                        affected_key,
                    )
                    continue

                # Write into the shared reported dict (reference shared by all entities
                # for this appliance) and keep the per-entity cache consistent.
                if "/" in affected_key:
                    source, leaf = affected_key.split("/", 1)
                    # Cross-attribute triggers with a "ne" (not-equal) condition are
                    # advisory: the appliance may not honour them on a write to a
                    # different attribute, so don't apply optimistically (#267).
                    # Same-attribute and "eq" triggers still apply optimistically.
                    if leaf != attr and operator == "ne":
                        _LOGGER.debug(
                            "Skipping optimistic apply of cross-attribute 'ne' trigger %s -> %s (#267)",
                            attr,
                            leaf,
                        )
                        continue
                    if not isinstance(reported.get(source), dict):
                        reported[source] = {}
                    reported[source][leaf] = triggered_value
                    cache = self._reported_state_cache
                    if not isinstance(cache.get(source), dict):
                        cache[source] = {}
                    cache[source][leaf] = triggered_value
                else:
                    if affected_key != attr and operator == "ne":
                        _LOGGER.debug(
                            "Skipping optimistic apply of cross-attribute 'ne' trigger %s -> %s (#267)",
                            attr,
                            affected_key,
                        )
                        continue
                    reported[affected_key] = triggered_value
                    self._reported_state_cache[affected_key] = triggered_value

                applied = True
                _LOGGER.debug(
                    "Trigger applied: %s=%s → %s set to %s (will be confirmed by SSE)",
                    cap_key,
                    new_value,
                    affected_key,
                    triggered_value,
                )

        if applied or constraints_changed:
            # Notify the coordinator so sibling entities re-render with changed
            # reported values or capability constraints. Passing coordinator.data
            # back is a lightweight in-place update (same object reference).
            self.coordinator.async_set_updated_data(self.coordinator.data)

    def _is_disabled_by_trigger(self, attr_name: str | None = None) -> bool:
        """Return True if this entity's attribute is dynamically disabled by a trigger.

        Some appliances declare triggers on one capability (e.g. Workmode) whose
        actions mark another capability (e.g. Fanspeed) as ``disabled: true``
        depending on the current state value.  For example, on the Muju air
        purifier the Workmode=Auto trigger disables Fanspeed — sending a Fanspeed
        command in that state silently reverts the mode to Manual on the appliance.

        Only ``{operand_1: "value", operand_2: X, operator: "eq"}`` conditions are
        evaluated — these cover all known trigger shapes in the wild.
        """
        attr_name = attr_name or self.entity_attr
        if not attr_name:
            return False

        appliance = self.get_appliance
        if not (hasattr(appliance, "data") and appliance.data):
            return False
        if not (hasattr(appliance.data, "capabilities") and appliance.data.capabilities):
            return False

        caps = appliance.data.capabilities
        reported = self.reported_state

        for cap_key, cap_def in caps.items():
            # Only check top-level capabilities — sub-keys (e.g. "userSelections/programUID")
            # are not the driving state for trigger conditions.
            if "/" in cap_key or not isinstance(cap_def, dict):
                continue
            triggers = cap_def.get("triggers", [])
            if not triggers:
                continue

            # Get the current value of this driving capability from reported state.
            current_value = reported.get(cap_key)
            if current_value is None:
                continue

            for trigger in triggers:
                if not isinstance(trigger, dict):
                    continue
                condition = trigger.get("condition", {})
                # The Electrolux capability catalog uses UPPER values
                # (e.g. ``FANONLY``) while the device's reported state
                # uses camelCase / lowercase (e.g. ``fanOnly`` on Bogong).
                # Fold both sides for comparison. The select entity's
                # mode lookup compensates the same way (#57); the proper
                # fix would be to normalise on ingest, but that's a
                # broader refactor.
                if (
                    condition.get("operator") == "eq"
                    and condition.get("operand_1") == "value"
                    and str(condition.get("operand_2")).casefold() == str(current_value).casefold()
                ):
                    action = trigger.get("action", {})
                    action_for_attr = action.get(attr_name)
                    if isinstance(action_for_attr, dict) and action_for_attr.get("disabled"):
                        return True

        return False

    def _build_full_user_selections(self, changed_attr: str, new_value: Any) -> dict[str, Any]:
        """Return a complete ``userSelections`` payload for a command.

        Some appliances (e.g. certain Electrolux dishwashers) treat a partial
        ``userSelections`` write as a full replacement: any field that is not
        included in the payload is reset to its default (usually ``false``).
        This causes sibling options — e.g. ``sanitizeOption`` — to turn off
        whenever any other option is toggled.

        This helper builds a payload from the current reported ``userSelections``
        dict, omitting fields whose capability declares ``"access": "read"``
        (e.g. computed scores like ``ecoScore``, ``energyScore``), overrides the
        changed field, and then applies the capability triggers for the changed
        attribute so that mutually-exclusive options are resolved in the outgoing
        payload rather than left for the appliance to silently override.
        """
        reported = (
            cast(dict, self.appliance_status).get("properties", {}).get("reported", {}) if self.appliance_status else {}
        )
        current: dict[str, Any] = dict(reported.get("userSelections", {}))

        # Determine which fields are read-only so we can exclude them.
        caps: dict[str, Any] = {}
        try:
            appliance = self.get_appliance
            if hasattr(appliance, "data") and appliance.data:
                caps = appliance.data.capabilities or {}
        except Exception:
            pass

        merged: dict[str, Any] = {}
        for key, val in current.items():
            if key == "programUID":
                merged[key] = val
                continue
            cap = caps.get(f"userSelections/{key}")
            # Skip fields with no capability entry (not known to the API) or
            # fields that are read-only (computed scores like ecoScore).
            if not isinstance(cap, dict):
                continue
            if cap.get("access") == "read":
                continue
            # Out-of-range number = "not applicable" sentinel (dryingTime 65535).
            # Such a value is not a real setting and the cloud rejects the whole
            # payload with 406 "Number out of range" when it is carried along
            # (#297). Skip it so sibling options can still be written.
            if (
                isinstance(val, (int, float))
                and not isinstance(val, bool)
                and not cap.get("min", val) <= val <= cap.get("max", val)
            ):
                continue
            # A reported value the API marks disabled is carried as-is. The
            # program-level filter below may replace a disabled spin-speed value
            # with that program's writable default; omitting it without a valid
            # default made the washer silently fall back to no spin (#257).
            merged[key] = val

        # Program-level filtering: skip fields that are disabled or not listed
        # for the current program. Carrying them causes "Capability disabled"
        # rejections (#309 follow-up).
        current_program = current.get("programUID")
        if current_program:
            program_caps = self._get_program_capabilities(str(current_program))
            if program_caps:
                to_remove = []
                for key in merged:
                    if key == "programUID" or key == changed_attr:
                        continue
                    prog_cap = program_caps.get(f"userSelections/{key}")
                    if not isinstance(prog_cap, dict):
                        prog_cap = program_caps.get(key)
                    if not isinstance(prog_cap, dict):
                        # Field not listed for this program — skip it
                        to_remove.append(key)
                        continue
                    # Check if the program marks this field as disabled
                    if prog_cap.get("disabled") is True:
                        to_remove.append(key)
                        continue
                    # Check if the current value is disabled for this program
                    values = prog_cap.get("values")
                    current_val = merged.get(key)
                    if isinstance(values, dict) and current_val is not None:
                        entry = values.get(current_val)
                        if entry is None and isinstance(current_val, str):
                            entry = values.get(current_val.upper()) or values.get(current_val.lower())
                        if isinstance(entry, dict) and entry.get("disabled") is True:
                            if key == "analogSpinSpeed":
                                default = prog_cap.get("default")
                                allowed_values = prog_cap.get("values")
                                default_is_listed = not isinstance(allowed_values, dict) or (
                                    default in allowed_values
                                    or (
                                        isinstance(default, str)
                                        and any(
                                            isinstance(allowed_value, str)
                                            and allowed_value.casefold() == default.casefold()
                                            for allowed_value in allowed_values
                                        )
                                    )
                                )
                                if (
                                    default is not None
                                    and default_is_listed
                                    and not self._capability_value_disabled(caps, f"userSelections/{key}", default)
                                    and not self._capability_value_disabled({key: prog_cap}, key, default)
                                ):
                                    merged[key] = default
                                    continue
                                # Keep the rejected value rather than omit it:
                                # omission was observed to reset the washer to
                                # no spin, while carrying it fails loudly.
                                continue
                            to_remove.append(key)
                            continue
                for key in to_remove:
                    del merged[key]

        # Always override with the new value (and ensure programUID is present).
        merged[changed_attr] = new_value

        # tDEconomy switches (Eco/Quick/Night) are mutually exclusive: only one
        # can be on at a time. When writing one ON, force the others off so the
        # payload doesn't carry conflicting values that the cloud rejects with
        # "Capability disabled" (#309).
        if changed_attr.startswith("tDEconomy_") and new_value:
            for sibling in ("tDEconomy_Eco", "tDEconomy_Quick", "tDEconomy_Night"):
                if sibling != changed_attr and sibling in merged:
                    merged[sibling] = False

        # Apply the capability triggers for the changed attribute so that
        # mutually-exclusive options are resolved in the command payload itself.
        # For example, enabling glassCareOption should force extraPowerOption,
        # extraSilentOption and sanitizeOption to False in the same payload.
        cap_key = f"userSelections/{changed_attr}"
        cap_def = caps.get(cap_key, {})
        for trigger in cap_def.get("triggers", []) if isinstance(cap_def, dict) else []:
            if not isinstance(trigger, dict):
                continue
            condition = trigger.get("condition", {})
            if condition:
                operator = condition.get("operator", "eq")
                op1 = condition.get("operand_1")
                op2 = condition.get("operand_2")
                if op1 == "value":
                    op1 = new_value
                if op2 == "value":
                    op2 = new_value
                if isinstance(op1, dict) or isinstance(op2, dict):
                    continue
                if operator == "eq" and op1 != op2:
                    continue
                if operator == "ne" and op1 == op2:
                    continue
            action = trigger.get("action", {})
            for affected_key, action_def in action.items():
                if not isinstance(action_def, dict) or "default" not in action_def:
                    continue
                # affected_key is like "userSelections/extraPowerOption"; extract
                # the leaf name that corresponds to a key in merged.
                if affected_key.startswith("userSelections/"):
                    leaf = affected_key[len("userSelections/") :]
                    if leaf in merged:
                        default = action_def["default"]
                        if self._capability_value_disabled(caps, affected_key, default):
                            # The trigger's own default is a value the API marks
                            # unwritable, so applying it would produce a payload
                            # the cloud rejects with 406 "Value disabled" (#257).
                            # The current reported value stays in place - it was
                            # accepted by the appliance, and omitting the key is
                            # the variant the reporter expects to work. The mutual
                            # exclusion the trigger expresses is then resolved by
                            # the appliance rather than by us.
                            _LOGGER.debug(
                                "Trigger default for %s is %s=%s which the capability marks disabled - keeping the current value",
                                changed_attr,
                                leaf,
                                default,
                            )
                            continue
                        merged[leaf] = default

        return merged

    def _build_user_selections_command(
        self,
        new_value: Any,
        *,
        policy: UserSelectionsCommandPolicy,
        attribute: str | None = None,
    ) -> UserSelectionsCommand:
        """Build a ``userSelections`` command without changing its wire shape."""
        changed_attr = attribute or self.entity_attr
        blocked_model = self._blocked_user_selections_write(changed_attr)
        if blocked_model:
            _LOGGER.error(
                "Cannot send userSelections/%s for appliance %s: tested command shapes reset the selected program",
                changed_attr,
                self.pnc_id,
            )
            raise HomeAssistantError(
                f"Command for {changed_attr} is not supported by this appliance model.",
                translation_domain=DOMAIN,
                translation_key="command_not_supported_by_model",
                translation_placeholders={"model": blocked_model},
            )

        if policy in {
            UserSelectionsCommandPolicy.FULL_IF_PROGRAM_LEVEL,
            UserSelectionsCommandPolicy.FULL_IF_PROGRAM_UID,
        }:
            reported = self.reported_state
        else:
            reported = (
                cast(dict[str, Any], self.appliance_status).get("properties", {}).get("reported", {})
                if self.appliance_status
                else {}
            )
        raw_selections = reported.get("userSelections", {})
        current_selections = dict(raw_selections) if isinstance(raw_selections, dict) else {}
        program_uid = current_selections.get("programUID")

        if policy is UserSelectionsCommandPolicy.PROGRAM_UID_WRAPPER_OR_FLAT:
            if program_uid:
                return UserSelectionsCommand(
                    command={
                        "userSelections": {
                            "programUID": program_uid,
                            changed_attr: new_value,
                        }
                    },
                )
            return UserSelectionsCommand(command={changed_attr: new_value})

        if policy is UserSelectionsCommandPolicy.BARE:
            return UserSelectionsCommand(
                command={"userSelections": {changed_attr: new_value}},
            )

        if policy is UserSelectionsCommandPolicy.ALWAYS_WITH_PROGRAM_UID:
            return UserSelectionsCommand(
                command={
                    "userSelections": {
                        "programUID": program_uid,
                        changed_attr: new_value,
                    }
                },
            )

        if policy is UserSelectionsCommandPolicy.FULL_IF_PROGRAM_UID:
            selections = self._build_full_user_selections(changed_attr, new_value)
            if selections.get("programUID"):
                return UserSelectionsCommand(
                    command={"userSelections": selections},
                    previous_selections=current_selections,
                    commanded_selections=selections,
                )
            selections = {changed_attr: new_value}
            return UserSelectionsCommand(
                command={"userSelections": selections},
                previous_selections=current_selections,
                commanded_selections=selections,
            )

        if not self._is_program_level_key():
            self._warn_if_appliance_level_write(changed_attr)
            return UserSelectionsCommand(
                command={"userSelections": {changed_attr: new_value}},
            )

        if policy is UserSelectionsCommandPolicy.FULL_IF_PROGRAM_LEVEL:
            selections = self._build_full_user_selections(changed_attr, new_value)
            return UserSelectionsCommand(
                command={"userSelections": selections},
                previous_selections=current_selections,
                commanded_selections=selections,
            )

        if policy is UserSelectionsCommandPolicy.MINIMAL_REQUIRED_PROGRAM_UID and not program_uid:
            _LOGGER.error(
                "Cannot send command: programUID missing for appliance %s",
                self.pnc_id,
            )
            raise HomeAssistantError(
                "Cannot change setting: appliance state is incomplete. Please wait for the appliance to initialize.",
                translation_domain=DOMAIN,
                translation_key="appliance_state_incomplete",
            )

        if policy in {
            UserSelectionsCommandPolicy.MINIMAL_REQUIRED_PROGRAM_UID,
            UserSelectionsCommandPolicy.MINIMAL_OPTIONAL_PROGRAM_UID,
        }:
            return UserSelectionsCommand(
                command={
                    "userSelections": {
                        "programUID": program_uid,
                        changed_attr: new_value,
                    }
                },
            )

        raise ValueError(f"Unsupported userSelections command policy: {policy}")

    def _blocked_user_selections_write(self, attribute: str) -> str | None:
        """Return the exact PNC for a userSelections write known to be destructive."""
        if self.entity_source != "userSelections":
            return None
        if self.capability.get("access") != "readwrite" or self.capability.get("type") != "boolean":
            return None
        if self.pnc_id.startswith("1:"):
            return None

        pnc = self.pnc_id.partition(":")[0]
        if (pnc, attribute) in _BLOCKED_USER_SELECTION_WRITES:
            return pnc
        return None

    @staticmethod
    def _capability_value_disabled(caps: dict[str, Any], cap_key: str, value: Any) -> bool:
        """True when the capability marks this exact value ``"disabled": true``.

        A capability's ``values`` map carries the remote-control permission per
        value - a microwave program disabled in #193, a washer's
        ``analogSpinSpeed: DISABLED`` in #257. Writing one of those is rejected
        by the cloud with HTTP 406 ``COMMAND_VALIDATION_ERROR`` / "Value
        disabled", so a payload must never carry one.
        """
        cap_def = caps.get(cap_key)
        if not isinstance(cap_def, dict):
            return False
        values = cap_def.get("values")
        if not isinstance(values, dict):
            return False
        entry = values.get(value)
        if entry is None and isinstance(value, str):
            entry = values.get(value.upper()) or values.get(value.lower())
        return isinstance(entry, dict) and bool(entry.get("disabled"))

    @property
    def is_dam_appliance(self) -> bool:
        """Return True if this is a DAM (One Connected Platform) appliance."""
        return self.pnc_id.startswith("1:")

    @property
    def available(self) -> bool:
        """Return True if entity is available.

        Entities remain available even when disconnected - they will show 'unknown' state.
        Only unavailable if appliance_status doesn't exist (integration not loaded).
        """
        # Must have appliance status to be available
        return not (not hasattr(self, "appliance_status") or self.appliance_status is None)

    def is_connected(self) -> bool:
        """Check if the appliance is connected.

        Returns True if connectivityState is 'connected' or not reported (assume connected).
        Returns False if connectivityState is 'disconnected' or other offline states.
        """

        # Check explicit connectivity state from appliance reports
        connectivity_state = self.reported_state.get("connectivityState")
        if connectivity_state is not None:
            connectivity_str = str(connectivity_state).lower()
            if connectivity_str != "connected":
                return False

        # If connectivity state is reported as connected, or no state reported (backwards compatibility)
        return True

    @property
    def icon(self) -> str | None:
        """Return the icon based on current selection."""
        # Check catalog entry first for static icon
        if self._catalog_entry and hasattr(self._catalog_entry, "entity_icon"):
            return self._catalog_entry.entity_icon

        # Check entity_icons_value_map from catalog for value-specific icons
        current_value = self.extract_value()
        if (
            self._catalog_entry
            and hasattr(self._catalog_entry, "entity_icons_value_map")
            and self._catalog_entry.entity_icons_value_map
            and current_value in self._catalog_entry.entity_icons_value_map
        ):
            return self._catalog_entry.entity_icons_value_map[str(current_value)]

        # Check for value-specific icons in capability values
        if current_value is not None and self.capability.get("values"):
            value_data = self.capability["values"].get(str(current_value), {})
            if isinstance(value_data, dict) and "icon" in value_data:
                return value_data["icon"]

        # Default icon fallback
        return self._icon

    def _is_microwave_power_attr(self) -> bool:
        """True for the microwave power control, plain or namespaced.

        Structured ovens carry it as ``upperOven/targetMicrowavePower``, so the
        comparison is on the leaf name. The #193 guard previously matched the flat
        string only, which meant the structured-oven entity was never covered.
        """
        return str(self.entity_attr).rsplit("/", 1)[-1] == "targetMicrowavePower"

    def _microwave_programs_all_disabled(self) -> bool:
        """Return True when every MICROWAVE_* program value is remotely disabled.

        Combi-microwave ovens (keyModel GT3_CMW) advertise a ``program``
        capability that includes MICROWAVE_* values, but Electrolux marks each
        of them ``"disabled": true`` in the live capability schema — remote
        starting of microwave functions is not permitted. On such models the
        ``targetMicrowavePower`` control can never be exercised, so it is
        hidden by default (#193). Returns False for models that DO allow
        microwave programs (entity stays enabled) and for appliances without
        MICROWAVE_* values at all.
        """
        try:
            appliance = self.get_appliance
            appliance_data = getattr(appliance, "data", None)
        except KeyError, AttributeError, TypeError:
            return False
        capabilities = getattr(appliance_data, "capabilities", None)
        if not isinstance(capabilities, dict):
            return False
        values = capabilities.get("program", {})
        if not isinstance(values, dict):
            return False
        values = values.get("values", {})
        if not isinstance(values, dict):
            return False
        microwave_values = [
            value
            for key, value in values.items()
            if str(key).upper().startswith("MICROWAVE_") and isinstance(value, dict)
        ]
        if not microwave_values:
            return False
        return all(bool(value.get("disabled")) for value in microwave_values)

    @property
    def entity_registry_enabled_default(self) -> bool:
        """Return if the entity should be enabled when first added to the entity registry."""
        # Dynamic suppression: on combi-microwave ovens where the API disables
        # remote selection of every MICROWAVE_* program, the microwave power
        # control can never do anything — register it but keep it disabled by
        # default so users can still enable it explicitly (#193).
        if self._is_microwave_power_attr() and self._microwave_programs_all_disabled():
            return False

        # Note: a microwave power control the appliance never advertises is
        # suppressed at creation time in Appliance.setup()
        # (CAPABILITY_REQUIRED_CATALOG_KEYS), so it never reaches this property.
        # Keep the logic in one place rather than here: an
        # ``entity_registry_enabled_default`` of False is only consulted for a
        # *new* registry entry, so it could not have helped the existing users
        # who already had the phantom entity registered.

        # Use catalog entry value if available, otherwise default to True
        if self._catalog_entry:
            return self._catalog_entry.entity_registry_enabled_default

        # Hide DWYW (Dry-What-You-Wash) entities by default - they're only relevant
        # when a washer is communicating with a dryer, not for standalone appliances
        entity_path = f"{self.entity_source}/{self.entity_attr}" if self.entity_source else self.entity_attr
        return "dwyw" not in entity_path.lower()

    # @property
    # def get_entity(self) -> ApplianceEntity:
    #     return self.get_appliance.get_entity(self.entity_type, self.entity_attr, self.entity_source, None)

    @property
    def get_appliance(self) -> Appliance:
        """Return the appliance device."""
        return self.coordinator.data["appliances"].get_appliance(self.pnc_id)

    @property
    def device_info(self) -> DeviceInfo:
        """Return identifiers of the device."""
        appliance = self.get_appliance
        model = appliance.model
        brand = appliance.brand or "Electrolux"
        name = appliance.name
        appliance_type = appliance.appliance_type

        # Fallback model when API returns nothing useful
        if not model or model == "Unknown":
            if appliance_type and appliance_type != "Unknown":
                model = str(appliance_type)
            else:
                model = name or "Unknown Appliance"

        # ----------------------------------------------------------------
        # Build a descriptive model string for the HA device info panel.
        #
        # Device IDs come in two formats:
        #   Standard:  "{pnc}_{suffix}:{mac}"  e.g. "916099949_00:50712918-443E075944BD"
        #   Long/Muju: plain numeric string     e.g. "956006959323006505087076"
        #
        # We extract the human-readable part (before the MAC address colon)
        # and prefix it with the appliance type code from the reported state.
        # Format: "Model: TD-916099949_00"
        # ----------------------------------------------------------------
        raw_pnc = self.pnc_id
        # DAM devices have a "1:" prefix e.g. "1:950022200_00:34509998-443E074D965A"
        # Strip it so the rest of the parsing logic is identical
        effective_pnc = raw_pnc.removeprefix("1:")
        # Split MAC address from device ID on ':'
        pnc_parts = effective_pnc.split(":", 1)
        short_id = pnc_parts[0]
        # The suffix after ':' is "{8-char-id}-{12-char-MAC}" e.g. "31862190-443E07363DAB"
        # Extract and format the MAC part as "44:3E:07:36:3D:AB"
        mac_address: str | None = None
        if len(pnc_parts) > 1:
            raw_suffix = pnc_parts[1]
            # MAC is the 12-char hex string after the '-'
            dash_pos = raw_suffix.rfind("-")
            if dash_pos != -1:
                mac_raw = raw_suffix[dash_pos + 1 :]
                if len(mac_raw) == 12 and all(c in "0123456789ABCDEFabcdef" for c in mac_raw):
                    mac_address = ":".join(mac_raw[i : i + 2].upper() for i in range(0, 12, 2))
                else:
                    mac_address = raw_suffix
            else:
                mac_address = raw_suffix

        # Standard format has an underscore-separated suffix and a numeric PNC
        is_standard = "_" in short_id and short_id.split("_")[0].isdigit()

        # For long numeric IDs (Telica, Muju, etc.), the pnc_id is the applianceId,
        # not the real PNC. Extract the human-readable PNC and serial from
        # applianceData in the reported state when available.
        real_pnc = None
        real_serial = appliance.serial_number or None
        reported = self.get_appliance.reported_state
        if isinstance(reported, dict):
            appliance_data = reported.get("applianceData")
            if isinstance(appliance_data, dict):
                real_pnc = appliance_data.get("pnc") or None
                real_serial = appliance_data.get("sn") or real_serial

        if is_standard:
            # e.g. "Model: TD-916099949_00" or "Model: AC-950022200_00" (DAM prefix stripped)
            type_display = appliance_type.replace("DAM_", "") if appliance_type else None
            type_part = f"{type_display}-" if type_display else ""
            display_model = f"Model: {type_part}{short_id}"
        elif real_pnc and real_pnc != short_id:
            # Long IDs with a real PNC available (e.g. Telica: pnc_id=950011709551065891110697,
            # real PNC=950011709). Show the real PNC so device info is human-readable.
            type_display = appliance_type.replace("DAM_", "") if appliance_type else None
            type_part = f"{type_display}-" if type_display else ""
            display_model = f"Model: {type_part}{real_pnc}"
        else:
            # Long/Muju IDs – show as-is with type prefix when known
            type_display = appliance_type.replace("DAM_", "") if appliance_type else None
            type_part = f"{type_display}-" if type_display else ""
            display_model = f"Model: {type_part}{short_id}"

        device_info = DeviceInfo(
            identifiers={(DOMAIN, self.pnc_id)},
            name=name or model,
            model=display_model,
            manufacturer=brand,
            serial_number=real_serial,
        )
        if mac_address:
            device_info.connections = {(CONNECTION_NETWORK_MAC, mac_address)}

        return device_info

    @property
    def entity_category(self) -> EntityCategory | None:
        """Return entity category."""
        return self._entity_category

    @property
    def device_class(self) -> Any:
        """Return the device class of the sensor."""
        return self._device_class

    def extract_value(self) -> int | float | str | bool | None:
        """Return the appliance attributes of the entity with program constraint handling."""
        # When appliance is offline, only connectivityState should show its value
        # All other entities return None (displayed as "unknown") to avoid showing stale data
        # that may have been changed manually on the appliance while disconnected
        if self.entity_attr != "connectivityState" and not self.is_connected():
            return None

        # 1. Constant access check
        if self.capability.get("access") == "constant":
            # Standard format uses "default"; DAM format uses "value"
            val = self.capability.get("default")
            if val is None:
                val = self.capability.get("value")
            return val

        # 2. Support/Constraint Check (The "Lock" logic)
        # If the program or hardware (probe not inserted) doesn't support the entity:
        if not self._is_supported_by_program():
            if self.entity_attr == "targetFoodProbeTemperatureC":
                # Look for program-specific min first, then global min, then default to 0
                min_val = self._get_program_constraint("min") or self.capability.get("min", 0)
                # Throttle logging to reduce noise - only log once per hour or when value changes
                current_time = time.time()
                log_key = f"probe_not_supported_{self.entity_attr}"
                last_log = getattr(self, f"_last_log_{log_key}", 0.0)
                if current_time - last_log > 3600:  # Log once per hour
                    _LOGGER.debug(
                        "%s is not supported/inserted; locking UI to min: %s",
                        self.entity_attr,
                        min_val,
                    )
                    setattr(self, f"_last_log_{log_key}", current_time)
                return min_val

            # For other entities (like Target Temp), you might want to return None or min
            # depending on how you want the HA UI to look when disabled.

        # 3. Standard Data Extraction
        value: Any | None = None
        if self.entity_source == "applianceInfo":
            # ``applianceInfo`` is part of the reported properties
            # (``properties.reported.applianceInfo``); the top level of
            # ``appliance_status`` only carries ``properties`` and the connection
            # state, so reading it there always gave None. The top-level lookup is
            # kept as a fallback for callers that still pass it there.
            info_sources: list[Any] = [self.reported_state.get("applianceInfo")]
            if isinstance(self.appliance_status, dict):
                info_sources.append(self.appliance_status.get("applianceInfo"))
            for appliance_info in info_sources:
                if isinstance(appliance_info, dict) and appliance_info.get(self.entity_attr) is not None:
                    value = appliance_info[self.entity_attr]
                    break
        else:
            # Look in reported_state (where most live oven data is)
            state_path = self.catalog_entry.state_path if self.catalog_entry else None
            if isinstance(state_path, str) and state_path:
                value = self.get_state_attr(state_path)

            if value is None:
                value = self.reported_state.get(self.entity_attr)

            # Handle nested paths (e.g., userSelections/values)
            if value is None and self.entity_source:
                if "/" in self.entity_source:
                    parts = self.entity_source.split("/")
                    category: dict[str, Any] | None = self.reported_state
                    for part in parts:
                        if isinstance(category, dict):
                            category = category.get(part, None)
                        else:
                            category = None
                            break
                    if category and isinstance(category, dict):
                        value = cast(Any, category.get(self.entity_attr))
                else:
                    category = self.reported_state.get(self.entity_source, None)
                    if category and isinstance(category, dict):
                        value = category.get(self.entity_attr)

        return value

    def update(self, appliance_status: ApplianceState | dict[str, Any]) -> None:
        """Update the appliance status."""
        # ApplianceState is a TypedDict that can be assigned to dict[str, Any]
        self.appliance_status = appliance_status
        # if self.hass:
        #     self.async_write_ha_state()

    @property
    def json_path(self) -> str | None:
        """Return the path to the entry."""
        if self.entity_source:
            return f"{self.entity_source}/{self.entity_attr}"
        return self.entity_attr

    def is_remote_control_enabled(self) -> bool:
        """Check if remote control is enabled for this appliance.

        Returns True if remote control status is any enabled variant:
        - ENABLED: Standard remote control enabled
        - NOT_SAFETY_RELEVANT_ENABLED: Remote control enabled for non-safety features
        - persistentRemoteControl: Always-on remote control
        - None: Some appliances don't report status (assume enabled)

        Returns False if:
        - DISABLED: Remote control explicitly disabled
        """
        if not hasattr(self, "appliance_status") or not self.appliance_status:
            return False

        # Check for remoteControl in the appliance status
        remote_control_status = self.appliance_status.get("remoteControl")
        if remote_control_status is None:
            # Also check in properties.reported
            reported = self.appliance_status.get("properties", {}).get("reported", {})
            remote_control_status = reported.get("remoteControl")

        _LOGGER.debug(
            "Remote control status for appliance %s: %s",
            self.pnc_id,
            remote_control_status,
        )

        # Allow None as a valid enabled state (some appliances don't report remoteControl)
        if remote_control_status is None:
            return True

        if remote_control_status:
            status_str = str(remote_control_status)
            # Check for any enabled variant
            result = (
                REMOTE_CONTROL_ENABLED in status_str or REMOTE_CONTROL_NOT_SAFETY_RELEVANT_ENABLED in status_str
            ) and REMOTE_CONTROL_DISABLED not in status_str
            _LOGGER.debug(
                "Remote control enabled check for %s: %s -> %s",
                self.pnc_id,
                remote_control_status,
                result,
            )
            return result

        # If no remote control status found, assume it's enabled
        return True

    @property
    def catalog_entry(self) -> ElectroluxDevice | None:
        """Return matched catalog entry."""
        return self._catalog_entry

    # @property
    # def extra_state_attributes(self) -> dict[str, Any]:
    #     """Return the state attributes of the sensor."""
    #     return {
    #         "Path": self.json_path,
    #         "entity_type": str(self.entity_type),
    #         "entity_category": str(self.entity_category),
    #         "device_class": str(self.device_class),
    #         "capability": str(self.capability),
    #     }

    async def _rate_limit_command(self) -> None:
        """Rate limiting removed - Electrolux API handles its own rate limits.

        The API will return RATE_LIMIT_EXCEEDED errors if commands are sent too quickly.
        With SSE streaming providing instant updates, artificial delays are unnecessary.
        """

    def _get_program_capabilities(self, current_program: str) -> dict:
        """Get program-specific capabilities from the correct location.

        Different appliance types store program capabilities in different places:
        - Ovens/Dishwashers: capabilities["program"]["values"][program_name]
        - Dryers: capabilities["userSelections/programUID"]["values"][program_name]
        - Alternative: capabilities["cyclePersonalization/programUID"]["values"][program_name]
        """
        if not (hasattr(self.get_appliance, "data") and self.get_appliance.data):
            return {}

        appliance_data = self.get_appliance.data
        if not (hasattr(appliance_data, "capabilities") and appliance_data.capabilities):
            return {}

        capabilities = appliance_data.capabilities

        if self.entity_source:
            scoped_capabilities: Any = capabilities
            for part in self.entity_source.split("/"):
                if not isinstance(scoped_capabilities, dict):
                    scoped_capabilities = None
                    break
                scoped_capabilities = scoped_capabilities.get(part)
            if isinstance(scoped_capabilities, dict):
                program_caps = scoped_capabilities.get("program", {}).get("values", {}).get(current_program, {})
                if program_caps:
                    return program_caps

        # Try "program" location first (ovens, dishwashers, washers)
        program_caps = capabilities.get("program", {}).get("values", {}).get(current_program, {})
        if program_caps:
            return program_caps

        # Try "userSelections/programUID" location (dryers)
        program_caps = capabilities.get("userSelections/programUID", {}).get("values", {}).get(current_program, {})
        if program_caps:
            return program_caps

        # Try "cyclePersonalization/programUID" location (alternative)
        program_caps = (
            capabilities.get("cyclePersonalization/programUID", {}).get("values", {}).get(current_program, {})
        )
        return program_caps

    def _get_current_program_name(self) -> str | None:
        """Get the current program name from reported state.

        Different appliance types store the program name in different locations:
        - Ovens/Dishwashers: reported["program"]
        - Dryers: reported["userSelections"]["programUID"]
        - Alternative: reported["cyclePersonalization"]["programUID"]

        Returns:
            str | None: The current program name, or None if not found
        """
        if self.entity_source:
            scoped_state: Any = self.reported_state
            for part in self.entity_source.split("/"):
                if not isinstance(scoped_state, dict):
                    scoped_state = None
                    break
                scoped_state = scoped_state.get(part)
            if isinstance(scoped_state, dict):
                current_program = scoped_state.get("program")
                if current_program:
                    return current_program

        # Try "program" location first (ovens, dishwashers)
        current_program = self.reported_state.get("program")
        if current_program:
            return current_program

        # Try "userSelections/programUID" location (dryers)
        user_selections = self.reported_state.get("userSelections", {})
        if isinstance(user_selections, dict):
            current_program = user_selections.get("programUID")
            if current_program:
                return current_program

        # Try "cyclePersonalization/programUID" location (alternative)
        cycle_personalization = self.reported_state.get("cyclePersonalization", {})
        if isinstance(cycle_personalization, dict):
            current_program = cycle_personalization.get("programUID")
            if current_program:
                return current_program

        return None

    def _is_supported_by_program(self) -> bool:
        """Check if the entity is supported by the current program.

        Performance: Cache the result since this is called 5+ times per render
        with expensive capability traversal. Invalidated when program changes.
        """
        # Return cached result if available (invalidated on program change)
        if self._is_supported_cache is not None:
            return self._is_supported_cache

        # Compute support status
        if self.entity_attr in [
            "program",
            "programUID",  # Always support programUID (entity_attr without source prefix)
            "userSelections/programUID",
        ]:
            self._is_supported_cache = True
            return True

        current_program = self._get_current_program_name()

        if not current_program:
            self._is_supported_cache = True
            return True  # If no program found, assume supported

        # Get program-specific capabilities from the correct location
        program_caps = self._get_program_capabilities(current_program)
        if not program_caps:
            self._is_supported_cache = True
            return True  # If no program caps found, assume supported

        # Build the full capability path (entity_source/entity_attr)
        # Program capabilities use full paths like "userSelections/humidityTarget"
        full_entity_path = f"{self.entity_source}/{self.entity_attr}" if self.entity_source else self.entity_attr

        # If the entity is not in the program capabilities, it's not supported
        # For temperature entities, also check the other unit since API may only have C or F constraints
        entity_found = full_entity_path in program_caps or self.entity_attr in program_caps

        if not entity_found:
            if self.entity_attr.endswith("TemperatureF") or self.entity_attr.endswith("FoodProbeTemperatureF"):
                # F entity: check for C counterpart
                counterpart_attr = self.entity_attr[:-1] + "C"
                counterpart_path = (
                    f"{self.entity_source}/{counterpart_attr}" if self.entity_source else counterpart_attr
                )
                entity_found = counterpart_path in program_caps or counterpart_attr in program_caps
                if entity_found:
                    _LOGGER.debug(
                        "F entity %s supported via C counterpart %s in program %s",
                        self.entity_attr,
                        counterpart_attr,
                        current_program,
                    )
            elif self.entity_attr.endswith("TemperatureC") or self.entity_attr.endswith("FoodProbeTemperatureC"):
                # C entity: check for F counterpart
                counterpart_attr = self.entity_attr[:-1] + "F"
                counterpart_path = (
                    f"{self.entity_source}/{counterpart_attr}" if self.entity_source else counterpart_attr
                )
                entity_found = counterpart_path in program_caps or counterpart_attr in program_caps
                if entity_found:
                    _LOGGER.debug(
                        "C entity %s supported via F counterpart %s in program %s",
                        self.entity_attr,
                        counterpart_attr,
                        current_program,
                    )

        if not entity_found:
            # Special check for targetDuration: always available regardless of program
            if self.entity_attr == "targetDuration":
                self._is_supported_cache = True
                return True
            self._is_supported_cache = False
            return False

        # Get the entity capability definition (try full path first, then just attr)
        entity_cap = program_caps.get(full_entity_path) or program_caps.get(self.entity_attr)

        # For temperature entities, also try the other unit if not found
        if not entity_cap:
            if self.entity_attr.endswith("TemperatureF") or self.entity_attr.endswith("FoodProbeTemperatureF"):
                # F entity: try C counterpart
                counterpart_attr = self.entity_attr[:-1] + "C"
                counterpart_path = (
                    f"{self.entity_source}/{counterpart_attr}" if self.entity_source else counterpart_attr
                )
                entity_cap = program_caps.get(counterpart_path) or program_caps.get(counterpart_attr)
            elif self.entity_attr.endswith("TemperatureC") or self.entity_attr.endswith("FoodProbeTemperatureC"):
                # C entity: try F counterpart
                counterpart_attr = self.entity_attr[:-1] + "F"
                counterpart_path = (
                    f"{self.entity_source}/{counterpart_attr}" if self.entity_source else counterpart_attr
                )
                entity_cap = program_caps.get(counterpart_path) or program_caps.get(counterpart_attr)
        disabled = False
        if isinstance(entity_cap, dict):
            disabled = entity_cap.get("disabled", False)

        # Process triggers that affect this entity
        if not (hasattr(self.get_appliance, "data") and self.get_appliance.data):
            self._is_supported_cache = not disabled
            return not disabled
        if not (hasattr(self.get_appliance.data, "capabilities") and self.get_appliance.data.capabilities):
            self._is_supported_cache = not disabled
            return not disabled

        all_capabilities = self.get_appliance.data.capabilities
        for cap_name, cap_def in all_capabilities.items():
            if isinstance(cap_def, dict) and "triggers" in cap_def:
                for trigger in cap_def["triggers"]:
                    if isinstance(trigger, dict) and "action" in trigger:
                        action = trigger["action"]
                        # Check if this trigger affects our entity
                        if self.entity_attr in action:
                            # Check if the condition is met
                            if self._evaluate_trigger_condition(trigger.get("condition", {}), cap_name):
                                # Apply the action
                                entity_action = action[self.entity_attr]
                                if isinstance(entity_action, dict) and "disabled" in entity_action:
                                    disabled = entity_action["disabled"]
                                    _LOGGER.debug(
                                        "Trigger applied to %s: disabled=%s (trigger from %s)",
                                        self.entity_attr,
                                        disabled,
                                        cap_name,
                                    )

        # If disabled by triggers or program settings, not supported
        if disabled:
            self._is_supported_cache = False
            return False

        # Special check for food probe temperature: only available if probe is inserted
        if self.entity_attr in [
            "targetFoodProbeTemperatureC",
            "targetFoodProbeTemperatureF",
        ]:
            food_probe_state = self.reported_state.get("foodProbeInsertionState")
            if food_probe_state == FOOD_PROBE_STATE_NOT_INSERTED:
                self._is_supported_cache = False
                return False

        # targetDuration is always available regardless of program
        if self.entity_attr == "targetDuration":
            self._is_supported_cache = True
            return True

        self._is_supported_cache = True
        return True

    def _warn_if_appliance_level_write(self, entity_attr: str) -> None:
        """Log when a ``userSelections`` write targets an appliance-level key.

        Such a key is one no program lists, e.g. ``autoDoorOpener``. It must be
        written without ``programUID`` (see the call sites) because bundling it
        with ``programUID`` makes the cloud silently ignore the write (#232).
        Neither shape is known to work, so this is logged rather than swallowed.
        A user who sees it knows the switch did not take, instead of wondering
        whether HA is at fault.
        """
        if self._is_program_level_key():
            return
        _LOGGER.warning(
            "Writing userSelections/%s on appliance %s, which no program lists. The write is sent "
            "without programUID, but the appliance may ignore the option entirely and the value "
            "will revert on the next refresh.",
            entity_attr,
            self.pnc_id,
        )

    def _is_program_level_key(self) -> bool:
        """Return True when a ``userSelections`` write must carry ``programUID``.

        Some appliances (e.g. dishwashers, washers) accept a program-scoped
        ``userSelections`` payload only when it is bundled with the active
        ``programUID``; every program lists the options it supports inside its
        own constraint dict. Keys that no program lists are appliance-level
        (e.g. ``autoDoorOpener``) and are silently rejected by the cloud when
        they are bundled into a program-targeted payload, so they have to be
        written on their own (fixes #232).

        .. warning::
           That rule was withdrawn in v3.8.0. On hardware (#232) a write
           without ``programUID`` for a program-level key was accepted and
           then reset the selected program: ``timeToEnd`` 16200 → 780,
           ``ecoScore`` 7 → 1, confirmed on the appliance display as
           4:30 → 0:13. The same toggle from the Electrolux app left the
           program untouched, so the corruption came from the write shape,
           not the command. Call sites now bundle ``programUID`` only for
           program-level keys and write appliance-level keys bare.

        Constraint dicts key their entries either bare (``startTime``) or
        namespaced with the entity source (``userSelections/glassCareOption``),
        so both forms are matched. Verified against real device dumps: the
        dishwasher/washer option dicts use the namespaced form
        (``samples/DW-*.json``, ``samples/WM-*.json``).

        Program constraints live in ``program`` (ovens), ``userSelections/programUID``
        (dishwashers, washers, dryers) or ``cyclePersonalization/programUID``
        (alternative layout) — see ``_get_program_capabilities``.

        Returns True when the appliance exposes no usable program metadata:
        without evidence the previous behaviour (bundle ``programUID``) is kept,
        since dropping it for a genuine program option makes the write fail
        silently in the cloud.
        """
        try:
            appliance = self.get_appliance
            if not (hasattr(appliance, "data") and appliance.data):
                return True
            caps = appliance.data.capabilities
            if not isinstance(caps, dict):
                return True

            names = {self.entity_attr}
            if self.entity_source:
                names.add(f"{self.entity_source}/{self.entity_attr}")

            found_program_metadata = False
            for cap_key in ("program", "userSelections/programUID", "cyclePersonalization/programUID"):
                values = (caps.get(cap_key) or {}).get("values")
                if not isinstance(values, dict):
                    continue
                for prog_constraints in values.values():
                    if not isinstance(prog_constraints, dict):
                        continue
                    found_program_metadata = True
                    if names & set(prog_constraints):
                        return True
        except Exception:
            return True
        return not found_program_metadata

    def _get_program_constraint_for_attr(self, attr_name: str, key: str) -> int | float | str | bool | None:
        """Get one program constraint for a specific entity attribute."""
        current_program = self._get_current_program_name()
        if not current_program:
            return None

        try:
            program_caps = self._get_program_capabilities(current_program)
        except AttributeError:
            return None
        except KeyError:
            return None
        if not program_caps:
            return None

        full_attr_path = f"{self.entity_source}/{attr_name}" if self.entity_source else attr_name
        for path in (full_attr_path, attr_name):
            capability = program_caps.get(path)
            if isinstance(capability, dict) and key in capability:
                return capability[key]
        return None

    def _get_program_constraint(self, key: str) -> int | float | str | bool | None:
        """Get a specific constraint (min/max/step) for the current program.

        For F temperature entities, automatically looks up the C counterpart's constraints
        since the API only provides program constraints in Celsius.

        Performance: Cache constraints since this is called 4+ times per render
        (min, max, step, default). Invalidated when program changes.
        """
        # Return cached value if available
        if key in self._constraints_cache:
            return self._constraints_cache[key]

        current_program = self._get_current_program_name()
        if not current_program:
            return None

        try:
            # Try to get constraint for the entity's full path, then leaf attr.
            value = self._get_program_constraint_for_attr(self.entity_attr, key)

            # If not found and this is a temperature entity, try the other unit
            # API may provide constraints in only C or only F depending on appliance region
            if value is None:
                if self.entity_attr.endswith("TemperatureF") or self.entity_attr.endswith("FoodProbeTemperatureF"):
                    # F entity: try C counterpart
                    counterpart_attr = self.entity_attr[:-1] + "C"  # temperatureF -> temperatureC
                    value = self._get_program_constraint_for_attr(counterpart_attr, key)
                    if value is not None:
                        _LOGGER.debug(
                            "Using C constraint for F entity %s: %s=%s (from %s)",
                            self.entity_attr,
                            key,
                            value,
                            counterpart_attr,
                        )
                elif self.entity_attr.endswith("TemperatureC") or self.entity_attr.endswith("FoodProbeTemperatureC"):
                    # C entity: try F counterpart
                    counterpart_attr = self.entity_attr[:-1] + "F"  # temperatureC -> temperatureF
                    value = self._get_program_constraint_for_attr(counterpart_attr, key)
                    if value is not None:
                        _LOGGER.debug(
                            "Using F constraint for C entity %s: %s=%s (from %s)",
                            self.entity_attr,
                            key,
                            value,
                            counterpart_attr,
                        )

            # Cache the result (cleared on program change)
            self._constraints_cache[key] = value
            return value
        except AttributeError:
            return None
        except KeyError:
            return None

    def _evaluate_trigger_condition(self, condition: dict, trigger_cap_name: str) -> bool:
        """Evaluate a trigger condition."""
        if not condition:
            return True

        operator = condition.get("operator", "eq")
        operand1 = condition.get("operand_1")
        operand2 = condition.get("operand_2")

        # Handle nested operands
        if isinstance(operand1, dict):
            operand1 = self._evaluate_operand(operand1, trigger_cap_name)
        if isinstance(operand2, dict):
            operand2 = self._evaluate_operand(operand2, trigger_cap_name)

        # Evaluate based on operator
        if operator == "eq":
            return operand1 == operand2
        elif operator == "and":
            return bool(operand1) and bool(operand2)
        elif operator == "or":
            return bool(operand1) or bool(operand2)

        return False

    def _evaluate_operand(self, operand: dict, trigger_cap_name: str) -> int | float | str | bool | None:
        """Evaluate a trigger operand."""
        if "operand_1" in operand and "operand_2" in operand:
            # This is a nested condition
            return self._evaluate_trigger_condition(operand, trigger_cap_name)
        elif "operand_1" in operand:
            # Reference to another capability
            cap_name = operand["operand_1"]
            if cap_name == "value":
                # Special case: refers to the capability that has the trigger
                return self.reported_state.get(trigger_cap_name)
            else:
                # Get the value from reported state
                return self.reported_state.get(cap_name)
        else:
            # Literal value
            return operand.get("value")
