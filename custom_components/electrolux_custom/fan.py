"""Fan platform for Electrolux air purifiers.

This fan entity combines Workmode and Fanspeed control into a unified Home Assistant
fan interface. The entity dynamically adapts to different air purifier models:

Model-Specific Capabilities:
- A9 (PUREA9):
  * Fanspeed: 1-9 (9 speed levels)
  * Workmode: Manual, Auto, PowerOff
  * Preset modes: Manual, Auto
  * Speed percentage: 1=11%, 5=56%, 9=100%

- Muju (UltimateHome 500):
  * Fanspeed: 1-5 (5 speed levels)
  * Workmode: Auto, Manual, Quiet, PowerOff
  * Preset modes: Auto, Manual, Quiet
  * Speed percentage: 1=20%, 3=60%, 5=100%

Dynamic Adaptation:
The fan entity reads capabilities directly from the appliance API, not from the
catalog. This ensures correct behavior for each model:
- Speed range detected from Fanspeed capability (min/max attributes)
- Preset modes extracted from Workmode capability (values excluding PowerOff)
- Percentage conversion uses Home Assistant's ordered_list_item helpers

Features:
- TURN_ON/TURN_OFF: Uses Workmode=PowerOff or executeCommand on/off as advertised
- SET_SPEED: Percentage-based speed control (0-100%)
- PRESET_MODE: Quick access to operation modes (Manual, Auto, Quiet)
"""

import logging
from typing import Any, cast

from homeassistant.components.fan import FanEntity
from homeassistant.components.fan.const import FanEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util.percentage import (
    ordered_list_item_to_percentage,
    percentage_to_ordered_list_item,
)

from .const import DOMAIN, FAN
from .coordinator import ElectroluxCoordinator
from .discovery import async_setup_appliance_entities
from .entity import ElectroluxEntity, UserSelectionsCommandPolicy
from .util import (
    AuthenticationError,
    ElectroluxApiClient,
    execute_command_with_error_handling,
    format_command_for_appliance,
)

_LOGGER: logging.Logger = logging.getLogger(__package__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Configure fan platform."""

    def _build_entities(appliance: Any) -> list[Any]:
        entities = [entity for entity in appliance.entities if entity.entity_type == FAN]
        _LOGGER.debug(
            "Electrolux add %d FAN entities to registry for appliance %s",
            len(entities),
            appliance.pnc_id,
        )
        return entities

    async_setup_appliance_entities(hass, entry, async_add_entities, _build_entities, add_empty_initial=True)


class ElectroluxFan(ElectroluxEntity, FanEntity):
    """Electrolux Fan entity for air purifiers."""

    def __init__(
        self,
        coordinator: Any,
        name: str,
        config_entry,
        pnc_id: str,
        entity_type,
        entity_name,
        entity_attr,
        entity_source,
        capability: dict[str, Any],
        unit,
        device_class: str,
        entity_category,
        icon: str,
        catalog_entry=None,
    ) -> None:
        """Initialize the Fan entity."""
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

        # Get speed range from Fanspeed capability
        self._speed_range = (1, 9)  # Default (A9 range; Muju/Verbier use 1-5 from API)
        has_fanspeed_cap = False
        if fanspeed_cap := self.get_capability("Fanspeed") or self.get_capability("FanSpeed"):
            has_fanspeed_cap = True
            raw_min_speed = fanspeed_cap.get("min")
            raw_max_speed = fanspeed_cap.get("max")
            min_speed = max(
                int(raw_min_speed) if isinstance(raw_min_speed, (int, float)) else 1,
                1,
            )
            max_speed = int(raw_max_speed) if isinstance(raw_max_speed, (int, float)) else 9
            self._speed_range = (min_speed, max_speed)

        # Get available preset modes from Workmode capability
        self._preset_modes: list[str] = []
        if workmode_cap := self.get_capability("Workmode"):
            if values := workmode_cap.get("values", {}):
                # Extract all modes except PowerOff (that's handled by on/off)
                self._preset_modes = [mode for mode in values if mode.lower() != "poweroff"]

        self._attr_preset_modes = self._preset_modes if self._preset_modes else None
        self._attr_speed_count = self._speed_range[1] - self._speed_range[0] + 1

        # Build supported features — only include PRESET_MODE / SET_SPEED when the
        # appliance actually provides the underlying capabilities.  Without this,
        # HA logs a validation warning if preset_modes / speed_count is empty/zero.
        features = FanEntityFeature.TURN_ON | FanEntityFeature.TURN_OFF
        if has_fanspeed_cap:
            features |= FanEntityFeature.SET_SPEED
        if self._preset_modes:
            features |= FanEntityFeature.PRESET_MODE
        # Store static capability-based features; supported_features property
        # will dynamically remove SET_SPEED when the current mode disables it.
        self._attr_supported_features = features

    def _is_fanspeed_disabled(self) -> bool:
        """Return True if Fanspeed is disabled for the current Workmode.

        The appliance capability doc declares triggers on Workmode that mark
        Fanspeed as ``disabled: true`` for Auto, Quiet, and PowerOff modes.
        Sending a Fanspeed command in those modes causes the firmware to
        automatically revert Workmode to Manual, which is the root cause of the
        HomeKit "Auto → Manual" regression reported by Muju users.
        """
        current_mode = self.get_state_attr("Workmode")
        if not current_mode:
            return False
        workmode_cap = self.get_capability("Workmode")
        if not workmode_cap:
            return False
        for trigger in workmode_cap.get("triggers", []):
            condition = trigger.get("condition", {})
            if (
                condition.get("operator") == "eq"
                and condition.get("operand_1") == "value"
                and str(condition.get("operand_2")).casefold() == str(current_mode).casefold()
            ) and any(trigger.get("action", {}).get(key, {}).get("disabled") for key in ("Fanspeed", "FanSpeed")):
                return True
        return False

    def _uses_execute_command_power_control(self) -> bool:
        """Return whether on/off is advertised through executeCommand, not Workmode."""
        workmode_cap = self.get_capability("Workmode")
        workmode_values = workmode_cap.get("values", {}) if workmode_cap else {}
        if any(str(value).casefold() == "poweroff" for value in workmode_values):
            return False

        execute_cap = self.get_capability("executeCommand")
        execute_values = execute_cap.get("values", {}) if execute_cap else {}
        return all(any(str(value).casefold() == supported for value in execute_values) for supported in ("on", "off"))

    @property
    def supported_features(self) -> FanEntityFeature:
        """Return supported features, hiding SET_SPEED when fanspeed is mode-locked.

        When the appliance is in Auto or Quiet mode the Fanspeed capability is
        declared ``disabled: true`` by a Workmode trigger.  Removing SET_SPEED
        from the feature flags causes the HA fan card to hide the speed slider
        entirely, preventing the user from dragging it and hitting an error.
        """
        features = self._attr_supported_features
        if self._is_fanspeed_disabled():
            features &= ~FanEntityFeature.SET_SPEED
        return features

    def get_capability(self, attr_name: str) -> dict[str, Any] | None:
        """Get capability definition for an attribute from appliance.

        Reads from the appliance's ElectroluxLibraryEntity.capabilities dict
        (populated during setup() from get_appliance_capabilities API call).
        Note: appliance_status is ApplianceState which only holds reported state
        and connectivity — capabilities are stored separately on appliance.data.
        """
        try:
            appliances = self.coordinator.data.get("appliances")
            if appliances is not None:
                appliance = appliances.appliances.get(self.pnc_id)
                if appliance is not None and appliance.data is not None:
                    caps = appliance.data.capabilities
                    if caps:
                        return caps.get(attr_name)

        except KeyError:
            pass
        except AttributeError:
            pass
        return None

    @property
    def entity_domain(self):
        """Entity domain for the entry."""
        return FAN

    @property
    def is_on(self) -> bool | None:
        """Return true if the fan is on, None if state is unknown (e.g. offline).

        ``Workmode`` is read through ``get_state_attr``, which bypasses the
        offline guard of ``extract_value`` and would happily return the last
        reported value of a disconnected appliance. Reporting ``False`` here
        would claim the fan is off while the appliance is unreachable, so an
        offline appliance (or a missing power-state property) reports None — the same
        "unknown" convention used by sensor/number/binary_sensor/switch (#231).
        """
        if not self.is_connected():
            return None

        if self._uses_execute_command_power_control():
            appliance_state = self.get_state_attr("applianceState")
            if appliance_state is None:
                return None
            return str(appliance_state).casefold() != "off"

        workmode = self.get_state_attr("Workmode")
        if workmode is None:
            return None

        # Fan is off only when Workmode is PowerOff
        return str(workmode).lower() != "poweroff"

    @property
    def percentage(self) -> int | None:
        """Return the current speed percentage.

        Returns None when Fanspeed is disabled for the current Workmode (e.g.
        Auto, Quiet).  A None percentage tells Home Assistant (and the HomeKit
        Bridge) that speed is not user-controllable in this mode, preventing
        the bridge from issuing a redundant set_percentage call that would
        cause the appliance firmware to revert Workmode to Manual.
        """
        if self.is_on is None:
            # Unknown state (appliance offline / Workmode not reported) must not
            # be reported as 0% — that is a positive "fan is off" claim (#231).
            return None

        if not self.is_on:
            return 0

        # Fanspeed is locked by the appliance in Auto/Quiet/PowerOff modes.
        # Reporting None prevents HomeKit Bridge from calling set_percentage.
        if self._is_fanspeed_disabled():
            return None

        fanspeed = self.get_state_attr("Fanspeed")
        if fanspeed is None:
            return None

        try:
            speed_value = int(fanspeed)
            # Map speed value to percentage (0-100)
            min_speed, max_speed = self._speed_range
            speed_value = max(speed_value, min_speed)
            speed_value = min(speed_value, max_speed)

            # Create ordered list for percentage conversion
            speed_range = list(range(min_speed, max_speed + 1))
            percentage = ordered_list_item_to_percentage(speed_range, speed_value)
            return percentage

        except (ValueError, TypeError) as ex:
            _LOGGER.warning("Could not convert Fanspeed value %s to percentage: %s", fanspeed, ex)
            return None

    @property
    def preset_mode(self) -> str | None:
        """Return the current preset mode."""
        if not self.is_on:
            return None

        workmode = self.get_state_attr("Workmode")
        if workmode is None:
            return None

        # Return current mode if it's not PowerOff
        mode = str(workmode)
        return mode if mode.lower() != "poweroff" else None

    async def async_turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Turn on the fan."""
        # Check if appliance is connected
        if not self.is_connected():
            connectivity_state = self.reported_state.get("connectivityState", "unknown")
            _LOGGER.warning(
                "Appliance %s is not connected (state: %s), cannot turn on fan",
                self.pnc_id,
                connectivity_state,
            )
            raise HomeAssistantError(
                f"Appliance is offline (current state: {connectivity_state}). "
                "Please check that the appliance is plugged in, has network connectivity and is connected to cloud services.",
                translation_domain=DOMAIN,
                translation_key="appliance_offline",
                translation_placeholders={"state": str(connectivity_state)},
            )

        if self._uses_execute_command_power_control():
            execute_cap = self.get_capability("executeCommand")
            if execute_cap is None:
                _LOGGER.error("executeCommand capability not found for appliance %s", self.pnc_id)
                return

            await self._send_command("executeCommand", "on", execute_cap)
            self._apply_appliance_state("running")

            current_mode = self.get_state_attr("Workmode")
            execute_target_mode = preset_mode or (
                str(current_mode) if current_mode and str(current_mode).casefold() != "poweroff" else "Manual"
            )
            if preset_mode or not current_mode or str(current_mode).casefold() == "poweroff":
                await self._send_workmode_command(execute_target_mode)

            if percentage is not None and not self._is_fanspeed_disabled():
                await self._set_percentage(percentage)
            return

        # Determine target mode
        target_mode = None
        if preset_mode:
            target_mode = preset_mode
        else:
            # Use last known mode or default to Manual
            current_mode = self.get_state_attr("Workmode")
            if current_mode and str(current_mode).lower() != "poweroff":
                target_mode = str(current_mode)
            else:
                target_mode = "Manual"

        # Turn on with the target preset mode
        await self._send_workmode_command(target_mode)

        # Set speed only when the new mode permits it.  After
        # _send_workmode_command applies the optimistic state update,
        # _is_fanspeed_disabled() correctly reflects whether Fanspeed is
        # locked by the new mode (e.g. Auto or Quiet).  Silently skip rather
        # than error — the caller explicitly chose a mode that locks speed.
        if percentage is not None and not self._is_fanspeed_disabled():
            await self._set_percentage(percentage)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off the fan."""
        # Check if appliance is connected
        if not self.is_connected():
            connectivity_state = self.reported_state.get("connectivityState", "unknown")
            _LOGGER.warning(
                "Appliance %s is not connected (state: %s), cannot turn off fan",
                self.pnc_id,
                connectivity_state,
            )
            raise HomeAssistantError(
                f"Appliance is offline (current state: {connectivity_state}). "
                "Please check that the appliance is plugged in, has network connectivity and is connected to cloud services.",
                translation_domain=DOMAIN,
                translation_key="appliance_offline",
                translation_placeholders={"state": str(connectivity_state)},
            )

        if self._uses_execute_command_power_control():
            execute_cap = self.get_capability("executeCommand")
            if execute_cap is None:
                _LOGGER.error("executeCommand capability not found for appliance %s", self.pnc_id)
                return

            await self._send_command("executeCommand", "off", execute_cap)
            self._apply_appliance_state("off")
            return

        # Set Workmode to PowerOff
        await self._send_workmode_command("PowerOff")

    async def async_set_percentage(self, percentage: int) -> None:
        """Set the speed percentage of the fan."""
        # Check if appliance is connected
        if not self.is_connected():
            connectivity_state = self.reported_state.get("connectivityState", "unknown")
            _LOGGER.warning(
                "Appliance %s is not connected (state: %s), cannot set fan speed",
                self.pnc_id,
                connectivity_state,
            )
            raise HomeAssistantError(
                f"Appliance is offline (current state: {connectivity_state}). "
                "Please check that the appliance is plugged in, has network connectivity and is connected to cloud services.",
                translation_domain=DOMAIN,
                translation_key="appliance_offline",
                translation_placeholders={"state": str(connectivity_state)},
            )

        if percentage == 0:
            await self.async_turn_off()
            return

        # If Fanspeed is disabled for the current mode (e.g. Auto, Quiet), refuse
        # the command with a clear error.  Silently auto-switching to Manual is
        # confusing — the user must choose Manual explicitly.  The ``percentage``
        # property already returns None in disabled modes so HomeKit Bridge will
        # not call this method in the first place (see v3.5.8 release notes).
        if self._is_fanspeed_disabled():
            current_mode = str(self.get_state_attr("Workmode") or "the current mode")
            # The speed slider is hidden via dynamic supported_features (v3.6.0)
            # so this path is only reached during the brief iOS/Safari rendering
            # lag after a mode switch, or from an automation that passes both
            # preset_mode=Auto/Quiet and percentage.  Log a warning and bail —
            # the mode lock is correctly in place, no user-visible error needed.
            _LOGGER.warning(
                "Fan speed not adjusted: Fanspeed is disabled in %s mode",
                current_mode,
            )
            return

        # Turn on if currently off
        if not self.is_on:
            current_workmode = self.get_state_attr("Workmode")
            if self._uses_execute_command_power_control():
                execute_cap = self.get_capability("executeCommand")
                if execute_cap is None:
                    _LOGGER.error("executeCommand capability not found for appliance %s", self.pnc_id)
                    return

                await self._send_command("executeCommand", "on", execute_cap)
                self._apply_appliance_state("running")
            if not current_workmode or str(current_workmode).casefold() == "poweroff":
                await self._send_workmode_command("Manual")

        await self._set_percentage(percentage)

    async def _set_percentage(self, percentage: int) -> None:
        """Internal method to set fan speed percentage."""
        # Convert percentage to speed value
        min_speed, max_speed = self._speed_range
        speed_range = list(range(min_speed, max_speed + 1))

        try:
            speed_value = percentage_to_ordered_list_item(speed_range, percentage)
        except ValueError:
            _LOGGER.warning("Invalid percentage %s for speed range %s", percentage, speed_range)
            return

        # Get the Fanspeed capability for the appliance
        fanspeed_attr = "FanSpeed" if self.get_capability("FanSpeed") else "Fanspeed"
        fanspeed_cap = self.get_capability(fanspeed_attr)
        if not fanspeed_cap:
            _LOGGER.error("Fanspeed capability not found for appliance %s", self.pnc_id)
            return

        # Send command to set fan speed
        await self._send_command(fanspeed_attr, speed_value, fanspeed_cap)
        self._apply_fanspeed_state(speed_value)

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set the preset mode of the fan."""
        # Check if appliance is connected
        if not self.is_connected():
            connectivity_state = self.reported_state.get("connectivityState", "unknown")
            _LOGGER.warning(
                "Appliance %s is not connected (state: %s), cannot set preset mode",
                self.pnc_id,
                connectivity_state,
            )
            raise HomeAssistantError(
                f"Appliance is offline (current state: {connectivity_state}). "
                "Please check that the appliance is plugged in, has network connectivity and is connected to cloud services.",
                translation_domain=DOMAIN,
                translation_key="appliance_offline",
                translation_placeholders={"state": str(connectivity_state)},
            )

        if preset_mode not in self._preset_modes:
            _LOGGER.warning(
                "Invalid preset mode %s. Available modes: %s",
                preset_mode,
                self._preset_modes,
            )
            raise HomeAssistantError(
                f"Invalid preset mode '{preset_mode}'. Available modes: {', '.join(self._preset_modes)}",
                translation_domain=DOMAIN,
                translation_key="invalid_preset_mode",
                translation_placeholders={
                    "mode": preset_mode,
                    "modes": ", ".join(self._preset_modes),
                },
            )

        await self._send_workmode_command(preset_mode)

    def _apply_workmode_state(self, mode: str) -> None:
        """Optimistically write Workmode to the shared reported state.

        The fan entity has entity_source="Workmode" and entity_attr="fan" so
        the regular _apply_optimistic_update would nest the update under
        reported["Workmode"]["Workmode"], which would turn the Workmode value
        into a dict.  This helper writes directly to the top-level key.
        """
        if (
            self.appliance_status
            and isinstance(self.appliance_status, dict)
            and "properties" in self.appliance_status
            and "reported" in self.appliance_status["properties"]
        ):
            reported = self.appliance_status["properties"]["reported"]
            cast(ElectroluxCoordinator, self.coordinator)._record_commanded_value(
                self.pnc_id,
                "Workmode",
                reported.get("Workmode"),
                mode,
            )
            reported["Workmode"] = mode
            self._reported_state_cache["Workmode"] = mode
            if self.entity_id:
                self.async_write_ha_state()
            self.coordinator.async_set_updated_data(self.coordinator.data)

    def _apply_fanspeed_state(self, speed: int) -> None:
        """Optimistically write Fanspeed to the shared reported state."""
        if (
            self.appliance_status
            and isinstance(self.appliance_status, dict)
            and "properties" in self.appliance_status
            and "reported" in self.appliance_status["properties"]
        ):
            reported = self.appliance_status["properties"]["reported"]
            cast(ElectroluxCoordinator, self.coordinator)._record_commanded_value(
                self.pnc_id,
                "Fanspeed",
                reported.get("Fanspeed"),
                speed,
            )
            reported["Fanspeed"] = speed
            self._reported_state_cache["Fanspeed"] = speed
            if self.entity_id:
                self.async_write_ha_state()
            self.coordinator.async_set_updated_data(self.coordinator.data)

    def _apply_appliance_state(self, state: str) -> None:
        """Optimistically update the reported appliance power state."""
        if (
            self.appliance_status
            and isinstance(self.appliance_status, dict)
            and "properties" in self.appliance_status
            and "reported" in self.appliance_status["properties"]
        ):
            reported = self.appliance_status["properties"]["reported"]
            cast(ElectroluxCoordinator, self.coordinator)._record_commanded_value(
                self.pnc_id,
                "applianceState",
                reported.get("applianceState"),
                state,
            )
            reported["applianceState"] = state
            self._reported_state_cache["applianceState"] = state
            if self.entity_id:
                self.async_write_ha_state()
            self.coordinator.async_set_updated_data(self.coordinator.data)

    async def _send_workmode_command(self, mode: str) -> None:
        """Send Workmode command to appliance."""
        workmode_cap = self.get_capability("Workmode")
        if not workmode_cap:
            _LOGGER.error("Workmode capability not found for appliance %s", self.pnc_id)
            return

        await self._send_command("Workmode", mode, workmode_cap)
        # Optimistic update: reflect new mode immediately without waiting for SSE.
        # Must NOT use _apply_optimistic_update here — the fan entity has
        # entity_source="Workmode" which would nest the write under
        # reported["Workmode"]["Workmode"] instead of reported["Workmode"].
        self._apply_workmode_state(mode)

    async def _send_command(self, attr_name: str, value: Any, capability: dict[str, Any]) -> None:
        """Send command to appliance."""
        client: ElectroluxApiClient = self.api

        # Use dynamic capability-based value formatting
        command_value = format_command_for_appliance(capability, attr_name, value)

        command: dict[str, Any]
        if not self.is_dam_appliance:
            # Legacy appliances: only wrap under entity_source when attr_name is NOT
            # itself a top-level capability. This handles namespace sub-keys like
            # "upperOven/executeCommand" (entity_source="upperOven", attr_name not top-level)
            # vs. "Workmode/fan" (entity_source="Workmode" IS a top-level flat capability,
            # so send {"Workmode": mode} instead of {"Workmode": {"Workmode": mode}}).
            if self.entity_source == "userSelections" and not self.get_capability(attr_name):
                command = self._build_user_selections_command(
                    command_value,
                    policy=UserSelectionsCommandPolicy.BARE,
                    attribute=attr_name,
                ).command
            elif self.entity_source and not self.get_capability(attr_name):
                command = {self.entity_source: {attr_name: command_value}}
            else:
                command = {attr_name: command_value}
        elif self.entity_source:
            if self.entity_source == "userSelections":
                command = self._build_user_selections_command(
                    command_value,
                    policy=UserSelectionsCommandPolicy.ALWAYS_WITH_PROGRAM_UID,
                    attribute=attr_name,
                ).command
            elif not self.get_capability(attr_name):
                command = {self.entity_source: {attr_name: command_value}}
            else:
                command = {attr_name: command_value}
        else:
            command = {attr_name: command_value}

        _LOGGER.debug("Electrolux fan sending command for %s: %s", attr_name, command_value)

        try:
            await execute_command_with_error_handling(client, self.pnc_id, command, attr_name, _LOGGER, capability)
        except AuthenticationError as auth_ex:
            # Handle authentication errors by triggering reauthentication
            coordinator: ElectroluxCoordinator = self.coordinator  # type: ignore[assignment]
            await coordinator.handle_authentication_error(auth_ex)
            raise
        except Exception:
            # Re-raise any errors from execute_command_with_error_handling
            raise
        # Note: optimistic state updates are handled by the callers (_send_workmode_command
        # and _set_percentage) via _apply_workmode_state / _apply_fanspeed_state which write
        # directly to the top-level reported keys.  Calling _apply_optimistic_update here
        # would corrupt reported["Workmode"] from a string into a nested dict because the
        # fan entity has entity_source="Workmode" (from the catalog key "Workmode/fan").
