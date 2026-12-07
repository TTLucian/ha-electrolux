"""Test select platform for Electrolux."""

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError

from custom_components.electrolux_custom.const import SELECT
from custom_components.electrolux_custom.entity import ElectroluxEntity
from custom_components.electrolux_custom.select import ElectroluxSelect

# Real dishwasher capabilities (verbatim excerpt of samples/DW-911473025_00.json).
# Program constraint dicts key their entries *namespaced* —
# "userSelections/glassCareOption" — which is what the #232 programUID gate has
# to match; see tests/test_program_level_key.py.
DW_CAPS = json.loads((Path(__file__).parent / "fixtures" / "dw_user_selections.json").read_text())["capabilities"]


def _set_appliance_capabilities(coordinator, caps=DW_CAPS) -> None:
    """Attach real capabilities to the coordinator's mocked appliance."""
    coordinator.data["appliances"].get_appliance.return_value.data.capabilities = caps


class _FakeStore:
    """Minimal stand-in for homeassistant.helpers.storage.Store in unit tests.

    Reads/writes a shared ``backing`` dict so a second instance (a simulated
    restart) sees what an earlier one persisted via async_delay_save.
    """

    def __init__(self, backing):
        self._backing = backing

    async def async_load(self):
        return dict(self._backing)

    def async_delay_save(self, data_func, delay=0):
        self._backing.clear()
        self._backing.update(data_func())


def _fake_store(backing):
    """Return a Store(...) replacement that always yields a _FakeStore(backing)."""
    return lambda *args, **kwargs: _FakeStore(backing)


class TestElectroluxSelect:
    """Test the Electrolux Select entity."""

    @pytest.fixture
    def mock_coordinator(self):
        """Create a mock coordinator."""
        coordinator = MagicMock()
        coordinator.hass = MagicMock()
        coordinator.hass.loop = MagicMock()
        coordinator.hass.loop.time.return_value = 1000000.0
        coordinator.config_entry = MagicMock()
        coordinator._last_update_times = {}
        return coordinator

    @pytest.fixture
    def mock_coordinator_with_program_caps(self):
        """Create a mock coordinator with program-level capability data."""
        coordinator = MagicMock()
        coordinator.hass = MagicMock()
        coordinator.hass.loop = MagicMock()
        coordinator.hass.loop.time.return_value = 1000000.0
        coordinator.config_entry = MagicMock()
        coordinator._last_update_times = {}
        mock_appliance = MagicMock()
        mock_appliance.data = MagicMock()
        mock_appliance.data.capabilities = {
            "program": {
                "values": {
                    "TEST_PROGRAM": {
                        "testAttr": {"disabled": False},
                    }
                }
            }
        }
        coordinator.data = {"appliances": MagicMock()}
        coordinator.data["appliances"].get_appliance.return_value = mock_appliance
        return coordinator

    @pytest.fixture
    def mock_capability(self):
        """Create a mock capability with options."""
        return {
            "access": "readwrite",
            "type": "string",
            "values": {
                "OPTION1": {"label": "Option 1"},
                "OPTION2": {"label": "Option 2"},
                "DISABLED_OPTION": {"disabled": True},
            },
        }

    @pytest.fixture
    def select_entity(self, mock_coordinator, mock_capability):
        """Create a test select entity."""
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=mock_capability,
            name="Test Select",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="test_select",
            entity_attr="testAttr",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:test",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        entity.appliance_status = {"properties": {"reported": {"testAttr": "OPTION1"}}}
        entity.reported_state = {"testAttr": "OPTION1"}
        return entity

    def test_entity_domain(self, select_entity):
        """Test entity domain property."""
        assert select_entity.entity_domain == "select"

    def test_options_list_creation(self, select_entity):
        """Test that options list is created correctly from capability values."""
        expected_options = {"Option 1": "OPTION1", "Option 2": "OPTION2"}
        assert select_entity.options_list == expected_options

    def test_options_list_excludes_disabled(self, select_entity):
        """Test that disabled options are excluded from options list."""
        assert "DISABLED_OPTION" not in select_entity.options_list.values()

    def test_options_property(self, select_entity):
        """Test options property returns the keys of options_list."""
        assert set(select_entity.options) == {"Option 1", "Option 2"}

    def test_current_option_basic(self, select_entity):
        """Test current_option returns the formatted label."""
        assert select_entity.current_option == "Option 1"

    def test_current_option_none_value(self, select_entity):
        """Test current_option handles None values."""
        select_entity.extract_value = MagicMock(return_value=None)
        assert select_entity.current_option == ""

    def test_current_option_unknown_value(self, select_entity):
        """Test current_option handles unknown values."""
        select_entity.appliance_status = {"properties": {"reported": {"testAttr": "UNKNOWN"}}}
        select_entity.reported_state = {"testAttr": "UNKNOWN"}
        assert select_entity.current_option == "Unknown"

    def test_format_label_basic(self, select_entity):
        """Test basic label formatting."""
        assert select_entity.format_label("test_value") == "Test Value"

    def test_format_label_with_label_in_capability(self, mock_coordinator):
        """Test label formatting uses capability label if available."""
        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {
                "OPTION1": {"label": "Custom Label"},
            },
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Test Select",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="test_select",
            entity_attr="testAttr",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:test",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        # The options_list should use the custom label
        assert entity.options_list["Custom Label"] == "OPTION1"

    def test_format_label_disabled_option(self, select_entity):
        """Test that disabled options are formatted normally."""
        assert select_entity.format_label("DISABLED_OPTION") == "Disabled Option"

    @pytest.mark.asyncio
    async def test_async_select_option(self, select_entity):
        """Test selecting an option."""
        select_entity.api = MagicMock()
        select_entity.api.execute_appliance_command = AsyncMock()
        select_entity.is_remote_control_enabled = MagicMock(return_value=True)
        select_entity.appliance_status = {"properties": {"reported": {"remoteControl": "ENABLED"}}}

        with patch("custom_components.electrolux_custom.select.format_command_for_appliance") as mock_format:
            mock_format.return_value = "OPTION2"
            await select_entity.async_select_option("Option 2")

            mock_format.assert_called_once_with(select_entity.capability, "testAttr", "OPTION2")

    @pytest.mark.asyncio
    async def test_async_select_option_invalid_option(self, select_entity):
        """Test selecting an invalid option raises error."""
        with pytest.raises(HomeAssistantError, match="Invalid option"):
            await select_entity.async_select_option("Invalid Option")

    @pytest.mark.asyncio
    async def test_async_select_option_remote_control_disabled(self, select_entity):
        """Test selecting option when remote control is disabled - command is sent optimistically to API."""
        select_entity.appliance_status = {"properties": {"reported": {"remoteControl": "DISABLED"}}}

        # With optimistic sending, command should be sent to API (API will validate)
        # Mock the API to simulate successful call (API would reject if truly disabled)
        select_entity.api.execute_appliance_command = AsyncMock(return_value=None)
        await select_entity.async_select_option("Option 1")

        # Verify command was sent to API (not blocked client-side)
        select_entity.api.execute_appliance_command.assert_called_once()

    @pytest.mark.asyncio
    async def test_select_with_user_selections_source_program_level_key(
        self, mock_coordinator_with_program_caps, mock_capability
    ):
        """Test select command with userSelections source bundles programUID for program-level keys."""
        entity = ElectroluxSelect(
            coordinator=mock_coordinator_with_program_caps,
            capability=mock_capability,
            name="Test Select",
            config_entry=mock_coordinator_with_program_caps.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="test_select",
            entity_attr="testAttr",
            entity_source="userSelections",
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:test",
        )
        entity.hass = mock_coordinator_with_program_caps.hass  # Set hass for the entity
        entity.api = MagicMock()
        entity.api.execute_appliance_command = AsyncMock()
        entity.is_remote_control_enabled = MagicMock(return_value=True)
        entity.appliance_status = {
            "properties": {
                "reported": {
                    "remoteControl": "ENABLED",
                    "userSelections": {"programUID": "TEST_PROGRAM"},
                }
            }
        }

        with patch("custom_components.electrolux_custom.select.format_command_for_appliance") as mock_format:
            mock_format.return_value = "OPTION1"
            await entity.async_select_option("Option 1")

            # Verify command structure for Legacy appliance with userSelections source
            call_args = entity.api.execute_appliance_command.call_args
            pnc_id, command = call_args[0]
            assert pnc_id == "TEST_PNC"
            # Program-level key with programUID bundled
            assert command == {"userSelections": {"programUID": "TEST_PROGRAM", "testAttr": "OPTION1"}}

    @pytest.mark.asyncio
    async def test_select_with_appliance_source(self, mock_coordinator, mock_capability):
        """Test select command with appliance-type entity source."""
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=mock_capability,
            name="Test Select",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="test_select",
            entity_attr="testAttr",
            entity_source="oven",
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:test",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        entity.api = MagicMock()
        entity.api.execute_appliance_command = AsyncMock()
        entity.is_remote_control_enabled = MagicMock(return_value=True)
        entity.appliance_status = {"properties": {"reported": {"remoteControl": "ENABLED"}}}

        with patch("custom_components.electrolux_custom.select.format_command_for_appliance") as mock_format:
            mock_format.return_value = "OPTION1"
            await entity.async_select_option("Option 1")

            # Verify command structure for Legacy appliance with appliance source
            call_args = entity.api.execute_appliance_command.call_args
            pnc_id, command = call_args[0]
            assert pnc_id == "TEST_PNC"
            # Legacy appliances with entity_source also wrap the command in the source container
            assert command == {"oven": {"testAttr": "OPTION1"}}

    def test_available_property_remote_control_disabled(self, select_entity):
        """Test availability when remote control is disabled (but connected)."""
        select_entity.is_connected = MagicMock(return_value=True)
        select_entity.is_remote_control_enabled = MagicMock(return_value=False)
        assert select_entity.available  # Should be available even with remote control disabled

    def test_available_property_remote_control_enabled(self, select_entity):
        """Test availability when remote control is enabled."""
        select_entity.is_connected = MagicMock(return_value=True)
        select_entity.is_remote_control_enabled = MagicMock(return_value=True)
        assert select_entity.available

    def test_select_without_options(self, mock_coordinator):
        """Test select entity with no options in capability."""
        capability = {"access": "readwrite", "type": "string"}
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Test Select",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="test_select",
            entity_attr="testAttr",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:test",
        )
        entity.hass = mock_coordinator.hass  # Set hass for the entity
        assert entity.options_list == {}
        assert entity.options == []

    def test_current_option_case_insensitive_match(self, mock_coordinator):
        """Reported state value 'heat' matches capability option 'HEAT' case-insensitively.

        Bogong AC (and other models) report mode values lowercase while capabilities
        define them uppercase. Verify correct label is returned without dynamic add.
        """
        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {
                "AUTO": {},
                "COOL": {},
                "HEAT": {},
                "DRY": {},
                "FANONLY": {},
                "OFF": {"disabled": True},
            },
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Mode",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="mode",
            entity_attr="mode",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:fan",
        )
        entity.hass = mock_coordinator.hass
        entity.appliance_status = {"properties": {"reported": {"mode": "heat"}}}
        entity.reported_state = {"mode": "heat"}

        label = entity.current_option
        assert label == "Heat"
        # 'heat' must NOT be added as a duplicate dynamic entry alongside 'HEAT'
        assert list(entity.options_list.values()).count("HEAT") == 1
        assert "heat" not in entity.options_list.values()

    def test_current_option_disabled_value_returns_readonly_label(self, mock_coordinator):
        """Disabled capability value (e.g. mode=OFF) returns a transient
        read-only label, not the empty string. The label is NOT persisted
        in ``options_list`` (#58).

        Background: PR #57 made disabled values silently skipped, which
        meant ``current_option`` returned ``""`` and HA UI rendered
        ``unknown`` whenever the device entered such a state on its own.
        """
        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {
                "AUTO": {},
                "COOL": {},
                "HEAT": {},
                "DRY": {},
                "FANONLY": {},
                "OFF": {"disabled": True},
            },
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Mode",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="mode",
            entity_attr="mode",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:fan",
        )
        entity.hass = mock_coordinator.hass
        entity.appliance_status = {"properties": {"reported": {"mode": "OFF"}}}
        entity.reported_state = {"mode": "OFF"}

        label = entity.current_option
        assert label == "Off"
        # Persistent options list still excludes disabled values.
        assert "OFF" not in entity.options_list.values()
        assert "Off" not in entity.options_list
        # The transient label appears in the on-the-fly options list
        # so SelectEntity does not warn that current_option is missing.
        assert "Off" in entity.options

    def test_current_option_disabled_autoclean_uses_readonly_companion(self, mock_coordinator):
        """``mode=autoClean`` is marked disabled in the Bogong AC catalog.

        When the appliance enters autoClean on its own (e.g. user pressed
        the panel button), the Select keeps writable-only options and becomes
        unknown while the separate mode-state sensor preserves visibility.
        """
        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {
                "AUTO": {},
                "COOL": {},
                "HEAT": {},
                "DRY": {},
                "FANONLY": {},
                "AUTOCLEAN": {"disabled": True},
            },
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Mode",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="mode",
            entity_attr="mode",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:fan",
        )
        entity.hass = mock_coordinator.hass
        entity.appliance_status = {"properties": {"reported": {"mode": "autoClean"}}}
        entity.reported_state = {"mode": "autoClean"}
        appliance = MagicMock()
        appliance.catalog = {"modeState": CATALOG_AC["modeState"]}
        mock_coordinator.data = {
            "appliances": MagicMock(get_appliance=MagicMock(return_value=appliance)),
        }

        assert entity.current_option == "Autoclean"
        assert "Autoclean" not in entity.options
        assert entity.state is None
        # No persistence in the catalog-derived options list.
        assert "Autoclean" not in entity.options_list

    @pytest.mark.asyncio
    async def test_disabled_current_value_is_not_writable_through_select(self, mock_coordinator):
        """A disabled current mode is never accepted as a Select write."""
        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {"COOL": {}, "AUTOCLEAN": {"disabled": True}},
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Mode",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="mode",
            entity_attr="mode",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:fan",
        )
        entity.hass = mock_coordinator.hass
        entity.appliance_status = {
            "properties": {
                "reported": {
                    "mode": "autoClean",
                    "connectivityState": "connected",
                }
            }
        }
        entity.reported_state = entity.appliance_status["properties"]["reported"]
        entity.api.execute_appliance_command = AsyncMock()
        appliance = MagicMock()
        appliance.catalog = {"modeState": CATALOG_AC["modeState"]}
        mock_coordinator.data = {
            "appliances": MagicMock(get_appliance=MagicMock(return_value=appliance)),
        }

        with pytest.raises(HomeAssistantError, match="Invalid option"):
            await entity.async_select_option("Autoclean")

        entity.api.execute_appliance_command.assert_not_awaited()

    def test_options_drops_transient_label_when_value_changes(self, mock_coordinator):
        """Transient label is included only while the device is in the
        disabled state; switching to a normal value drops it."""
        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {
                "COOL": {},
                "HEAT": {},
                "AUTOCLEAN": {"disabled": True},
            },
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Mode",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="mode",
            entity_attr="mode",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:fan",
        )
        entity.hass = mock_coordinator.hass

        # Without a read-only companion, preserve the legacy transient label.
        entity.appliance_status = {"properties": {"reported": {"mode": "autoClean"}}}
        entity.reported_state = {"mode": "autoClean"}
        assert "Autoclean" in entity.options

        # Move to cool → transient gone.
        entity.appliance_status = {"properties": {"reported": {"mode": "cool"}}}
        entity.reported_state = {"mode": "cool"}
        assert "Autoclean" not in entity.options
        assert "Cool" in entity.options


class TestSelectAvailableProperty:
    """Test the available property for select entities."""

    @pytest.fixture
    def mock_coordinator(self):
        coordinator = MagicMock()
        coordinator.hass = MagicMock()
        coordinator.hass.loop = MagicMock()
        coordinator.hass.loop.time.return_value = 1000000.0
        coordinator.config_entry = MagicMock()
        coordinator._last_update_times = {}
        return coordinator

    @pytest.fixture
    def mock_capability(self):
        return {
            "access": "readwrite",
            "type": "string",
            "values": {"OPT1": {"label": "Opt 1"}},
        }

    def test_available_super_returns_false(self, mock_coordinator, mock_capability):
        """Test available returns False when super().available is False (no appliance_status)."""
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=mock_capability,
            name="Test",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="test",
            entity_attr="testAttr",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:test",
        )
        entity.hass = mock_coordinator.hass
        entity.appliance_status = None  # triggers super().available = False
        assert entity.available is False


class TestSelectFormatLabel:
    """Test format_label with temperature units."""

    @pytest.fixture
    def mock_coordinator(self):
        coordinator = MagicMock()
        coordinator.hass = MagicMock()
        coordinator.hass.loop = MagicMock()
        coordinator.hass.loop.time.return_value = 1000000.0
        coordinator.config_entry = MagicMock()
        coordinator._last_update_times = {}
        return coordinator

    def test_format_label_celsius(self, mock_coordinator):
        """Test format_label appends °C for Celsius unit."""
        from homeassistant.const import UnitOfTemperature

        capability = {"access": "readwrite", "type": "number", "values": {}}
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Temp",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="targetTemp",
            entity_attr="targetTemp",
            entity_source=None,
            unit=UnitOfTemperature.CELSIUS,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:thermometer",
        )
        entity.hass = mock_coordinator.hass
        assert entity.format_label(30) == "30 °C"

    def test_format_label_fahrenheit(self, mock_coordinator):
        """Test format_label appends °F for Fahrenheit unit."""
        from homeassistant.const import UnitOfTemperature

        capability = {"access": "readwrite", "type": "number", "values": {}}
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Temp",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="targetTemp",
            entity_attr="targetTemp",
            entity_source=None,
            unit=UnitOfTemperature.FAHRENHEIT,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:thermometer",
        )
        entity.hass = mock_coordinator.hass
        assert entity.format_label(80) == "80 °F"

    def test_format_label_none_returns_none(self, mock_coordinator):
        """Test format_label with None returns None."""
        capability = {"access": "readwrite", "type": "string", "values": {}}
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Test",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="test",
            entity_attr="test",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:test",
        )
        entity.hass = mock_coordinator.hass
        assert entity.format_label(None) is None


class TestSelectCurrentOption:
    """Test current_option with program support and value_mapping."""

    @pytest.fixture
    def mock_coordinator(self):
        coordinator = MagicMock()
        coordinator.hass = MagicMock()
        coordinator.hass.loop = MagicMock()
        coordinator.hass.loop.time.return_value = 1000000.0
        coordinator.config_entry = MagicMock()
        coordinator._last_update_times = {}
        return coordinator

    @pytest.fixture
    def mock_capability(self):
        return {
            "access": "readwrite",
            "type": "string",
            "values": {
                "OPTION1": {"label": "Option 1"},
                "OPTION2": {"label": "Option 2"},
            },
        }

    def test_current_option_non_config_not_supported_returns_empty(self, mock_coordinator, mock_capability):
        """Test current_option returns empty string when non-CONFIG entity is not supported by program."""
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=mock_capability,
            name="Test",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="test",
            entity_attr="testAttr",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.DIAGNOSTIC,  # non-CONFIG
            icon="mdi:test",
        )
        entity.hass = mock_coordinator.hass
        entity.appliance_status = {"properties": {"reported": {"testAttr": "OPTION1"}}}
        entity._reported_state_cache = {"testAttr": "OPTION1"}
        entity._is_supported_by_program = MagicMock(return_value=False)
        assert entity.current_option == ""

    def test_current_option_with_catalog_value_mapping(self, mock_coordinator, mock_capability):
        """Test current_option applies value_mapping from catalog_entry."""
        from custom_components.electrolux_custom.model import ElectroluxDevice

        catalog_entry = ElectroluxDevice(
            capability_info=mock_capability,
            value_mapping={"RAW_VAL": "OPTION1"},
        )
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=mock_capability,
            name="Test",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="test",
            entity_attr="testAttr",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:test",
            catalog_entry=catalog_entry,
        )
        entity.hass = mock_coordinator.hass
        # Reported state returns "RAW_VAL" which maps to "OPTION1" via value_mapping
        entity.appliance_status = {"properties": {"reported": {"testAttr": "RAW_VAL"}}}
        entity._reported_state_cache = {"testAttr": "RAW_VAL"}
        # current_option should map "RAW_VAL" → "OPTION1" → find label "Option 1"
        assert entity.current_option == "Option 1"

    def test_numeric_enum_current_option_uses_mapped_value(self, mock_coordinator):
        """CA flapPosition reports an index but advertises POSITION_n values."""
        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        capability = {
            "access": "readwrite",
            "type": "number",
            "values": {f"POSITION_{index}": {} for index in range(7)},
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Air conditioner",
            config_entry=mock_coordinator.config_entry,
            pnc_id="CA_PNC",
            entity_type=SELECT,
            entity_name="flapPosition",
            entity_attr="flapPosition",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:fan-chevron-down",
            catalog_entry=CATALOG_AC["flapPosition"],
        )
        entity.hass = mock_coordinator.hass
        entity.reported_state = {"flapPosition": 0}

        assert entity.current_option == "Position 0"
        assert "0" not in entity.options

    def test_numeric_enum_string_current_option_uses_mapped_value(self, mock_coordinator):
        """Stringified numeric API values use the same enum mapping."""
        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        capability = {
            "access": "readwrite",
            "type": "number",
            "values": {f"POSITION_{index}": {} for index in range(7)},
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Air conditioner",
            config_entry=mock_coordinator.config_entry,
            pnc_id="CA_PNC",
            entity_type=SELECT,
            entity_name="flapPosition",
            entity_attr="flapPosition",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:fan-chevron-down",
            catalog_entry=CATALOG_AC["flapPosition"],
        )
        entity.reported_state = {"flapPosition": "1"}

        assert entity.current_option == "Position 1"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("index", range(7))
    async def test_numeric_enum_command_sends_number(self, mock_coordinator, index: int):
        """CA flapPosition commands must use the numeric value, not POSITION_n."""
        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        capability = {
            "access": "readwrite",
            "type": "number",
            "values": {f"POSITION_{index}": {} for index in range(7)},
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Air conditioner",
            config_entry=mock_coordinator.config_entry,
            pnc_id="CA_PNC",
            entity_type=SELECT,
            entity_name="flapPosition",
            entity_attr="flapPosition",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:fan-chevron-down",
            catalog_entry=CATALOG_AC["flapPosition"],
        )
        entity.hass = mock_coordinator.hass
        entity.reported_state = {"flapPosition": 0, "connectivityState": "connected"}
        entity.api = MagicMock()
        entity._rate_limit_command = AsyncMock()
        entity._apply_optimistic_update = MagicMock()

        with patch(
            "custom_components.electrolux_custom.select.execute_command_with_error_handling",
            new_callable=AsyncMock,
        ) as execute:
            await entity.async_select_option(f"Position {index}")

        assert execute.call_args.args[2] == {"flapPosition": index}

    @pytest.mark.asyncio
    @pytest.mark.parametrize("model", ["910280692", "910280694"])
    async def test_verified_ca_flap_position_is_read_only(self, mock_coordinator, model: str):
        """Known CA models retain flap state but reject unsupported API writes."""
        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        appliance = MagicMock()
        appliance.model = model
        appliance.appliance_type = "CA"
        appliance.state = {
            "properties": {
                "reported": {
                    "flapPosition": 3,
                    "connectivityState": "connected",
                }
            }
        }
        mock_coordinator.data = {"appliances": MagicMock()}
        mock_coordinator.data["appliances"].get_appliance.return_value = appliance
        capability = {
            "access": "readwrite",
            "type": "number",
            "values": {f"POSITION_{index}": {} for index in range(7)},
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Air conditioner",
            config_entry=mock_coordinator.config_entry,
            pnc_id=f"{model}_00:test",
            entity_type=SELECT,
            entity_name="flapPosition",
            entity_attr="flapPosition",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:fan-chevron-down",
            catalog_entry=CATALOG_AC["flapPosition"],
        )
        entity.hass = mock_coordinator.hass
        entity.reported_state = appliance.state["properties"]["reported"]
        entity.api = MagicMock()
        entity._rate_limit_command = AsyncMock()

        assert entity.current_option == "Position 3"
        assert entity.options == ["Position 3"]

        with (
            patch(
                "custom_components.electrolux_custom.select.execute_command_with_error_handling",
                new_callable=AsyncMock,
            ) as execute,
            pytest.raises(HomeAssistantError, match="does not currently support"),
        ):
            await entity.async_select_option("Position 4")

        execute.assert_not_awaited()
        entity._rate_limit_command.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_numeric_enum_does_not_restore_stale_numeric_option(self, mock_coordinator):
        """Upgrade removes a persisted "0" discovery superseded by POSITION_0."""
        from custom_components.electrolux_custom.catalogs.catalog_ac import CATALOG_AC

        capability = {
            "access": "readwrite",
            "type": "number",
            "values": {f"POSITION_{index}": {} for index in range(7)},
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Air conditioner",
            config_entry=mock_coordinator.config_entry,
            pnc_id="CA_PNC",
            entity_type=SELECT,
            entity_name="flapPosition",
            entity_attr="flapPosition",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:fan-chevron-down",
            catalog_entry=CATALOG_AC["flapPosition"],
        )
        entity.hass = mock_coordinator.hass
        backing = {"0": "0"}
        entity._get_discovered_store = MagicMock(return_value=_FakeStore(backing))

        await entity._async_restore_discovered_programs()

        assert "0" not in entity.options
        assert backing == {}

    def test_current_option_discovers_and_persists_unknown_value(self, mock_coordinator, mock_capability):
        """Unknown runtime values should become available options and persist."""
        mock_coordinator.config_entry.data = {"api_key": "test-api-key"}
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=mock_capability,
            name="Program",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="program",
            entity_attr="program",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:toaster-oven",
        )
        entity.hass = mock_coordinator.hass
        entity.appliance_status = {"properties": {"reported": {"program": "GUIDED_AIRFRY_PLUS"}}}
        entity._reported_state_cache = {"program": "GUIDED_AIRFRY_PLUS"}

        assert entity.current_option == "Guided Airfry Plus"
        assert "Guided Airfry Plus" in entity.options


class TestSelectAsyncSelectOptionAdvanced:
    """Test async_select_option advanced paths: program check, offline, DAM paths, auth error."""

    @pytest.fixture
    def mock_coordinator(self):
        coordinator = MagicMock()
        coordinator.hass = MagicMock()
        coordinator.hass.loop = MagicMock()
        coordinator.hass.loop.time.return_value = 1000000.0
        coordinator.config_entry = MagicMock()
        coordinator._last_update_times = {}
        return coordinator

    @pytest.fixture
    def mock_capability(self):
        return {
            "access": "readwrite",
            "type": "string",
            "values": {
                "OPTION1": {"label": "Option 1"},
                "OPTION2": {"label": "Option 2"},
            },
        }

    def _make_select(
        self,
        coordinator,
        capability,
        pnc_id="TEST_PNC",
        entity_source=None,
        entity_attr="testAttr",
        entity_category=EntityCategory.CONFIG,
        entity_name="test",
    ):
        entity = ElectroluxSelect(
            coordinator=coordinator,
            capability=capability,
            name="Test Select",
            config_entry=coordinator.config_entry,
            pnc_id=pnc_id,
            entity_type=SELECT,
            entity_name=entity_name,
            entity_attr=entity_attr,
            entity_source=entity_source,
            unit=None,
            device_class="",
            entity_category=entity_category,
            icon="mdi:test",
        )
        entity.hass = coordinator.hass
        entity.appliance_status = {"properties": {"reported": {"connectivityState": "connected"}}}
        entity._reported_state_cache = {"connectivityState": "connected"}
        entity.api = MagicMock()
        entity.api.execute_appliance_command = AsyncMock(return_value=None)
        return entity

    @pytest.mark.asyncio
    async def test_program_change_clears_pending_selection_state(self, mock_coordinator, mock_capability):
        entity = self._make_select(
            mock_coordinator,
            mock_capability,
            entity_source="userSelections",
            entity_attr="programUID",
        )
        entity.appliance_status = {
            "properties": {
                "reported": {
                    "connectivityState": "connected",
                    "userSelections": {"programUID": "COTTON"},
                }
            }
        }
        entity._reported_state_cache = {
            "connectivityState": "connected",
            "userSelections": {"programUID": "COTTON"},
        }

        with (
            patch("custom_components.electrolux_custom.select.format_command_for_appliance", return_value="OPTION2"),
            patch("custom_components.electrolux_custom.select.execute_command_with_error_handling", return_value=None),
        ):
            await entity.async_select_option("Option 2")

        mock_coordinator._clear_commanded_user_selections.assert_called_once_with("TEST_PNC")

    @pytest.mark.asyncio
    async def test_not_supported_by_program_raises(self, mock_coordinator, mock_capability):
        """Test async_select_option raises when non-CONFIG entity is not supported by program."""
        entity = self._make_select(mock_coordinator, mock_capability, entity_category=EntityCategory.DIAGNOSTIC)
        entity._is_supported_by_program = MagicMock(return_value=False)
        entity._get_current_program_name = MagicMock(return_value="Cotton")

        with pytest.raises(HomeAssistantError):
            await entity.async_select_option("Option 1")

    @pytest.mark.asyncio
    async def test_offline_appliance_raises(self, mock_coordinator, mock_capability):
        """Test async_select_option raises HomeAssistantError when appliance is offline."""
        entity = self._make_select(mock_coordinator, mock_capability)
        entity._reported_state_cache = {"connectivityState": "disconnected"}
        entity.appliance_status = {"properties": {"reported": {"connectivityState": "disconnected"}}}

        with pytest.raises(HomeAssistantError, match="offline"):
            await entity.async_select_option("Option 1")

    @pytest.mark.asyncio
    async def test_dam_with_entity_source_not_user_selections(self, mock_coordinator, mock_capability):
        """Test DAM appliance with non-userSelections entity_source nests the command."""
        entity = self._make_select(
            mock_coordinator,
            mock_capability,
            pnc_id="1:TEST_PNC",
            entity_source="airConditioner",
        )

        with patch(
            "custom_components.electrolux_custom.select.format_command_for_appliance",
            return_value="OPTION1",
        ):
            await entity.async_select_option("Option 1")

        entity.api.execute_appliance_command.assert_called_once_with(  # type: ignore[union-attr]
            "1:TEST_PNC",
            {"airConditioner": {"testAttr": "OPTION1"}},
        )

    @pytest.mark.asyncio
    async def test_dam_with_user_selections_and_program_uid(self, mock_coordinator, mock_capability):
        """Test DAM appliance with userSelections includes programUID."""
        entity = self._make_select(
            mock_coordinator,
            mock_capability,
            pnc_id="1:TEST_PNC",
            entity_source="userSelections",
        )
        entity.appliance_status = {
            "properties": {
                "reported": {
                    "connectivityState": "connected",
                    "userSelections": {"programUID": "COTTON"},
                }
            }
        }
        entity._reported_state_cache = {
            "connectivityState": "connected",
            "userSelections": {"programUID": "COTTON"},
        }

        with patch(
            "custom_components.electrolux_custom.select.format_command_for_appliance",
            return_value="OPTION1",
        ):
            await entity.async_select_option("Option 1")

        entity.api.execute_appliance_command.assert_called_once_with(  # type: ignore[union-attr]
            "1:TEST_PNC",
            {"userSelections": {"programUID": "COTTON", "testAttr": "OPTION1"}},
        )

    @pytest.mark.asyncio
    async def test_legacy_user_selections_missing_program_uid_preserves_shape(self, mock_coordinator, mock_capability):
        """Legacy select writes continue to carry a missing programUID as null."""
        entity = self._make_select(
            mock_coordinator,
            mock_capability,
            entity_source="userSelections",
        )
        entity.appliance_status = {
            "properties": {
                "reported": {
                    "connectivityState": "connected",
                    "userSelections": {},
                }
            }
        }
        entity._reported_state_cache = {
            "connectivityState": "connected",
            "userSelections": {},
        }

        with patch(
            "custom_components.electrolux_custom.select.format_command_for_appliance",
            return_value="OPTION1",
        ):
            await entity.async_select_option("Option 1")

        entity.api.execute_appliance_command.assert_called_once_with(  # type: ignore[union-attr]
            "TEST_PNC",
            {"userSelections": {"programUID": None, "testAttr": "OPTION1"}},
        )

    @pytest.mark.asyncio
    async def test_dam_user_selections_missing_program_uid_raises(self, mock_coordinator, mock_capability):
        """Test DAM appliance with userSelections but missing programUID raises error."""
        entity = self._make_select(
            mock_coordinator,
            mock_capability,
            pnc_id="1:TEST_PNC",
            entity_source="userSelections",
        )
        entity.appliance_status = {"properties": {"reported": {"connectivityState": "connected", "userSelections": {}}}}
        entity._reported_state_cache = {
            "connectivityState": "connected",
            "userSelections": {},
        }

        with (
            patch(
                "custom_components.electrolux_custom.select.format_command_for_appliance",
                return_value="OPTION1",
            ),
            pytest.raises(HomeAssistantError, match="appliance state is incomplete"),
        ):
            await entity.async_select_option("Option 1")

    @pytest.mark.asyncio
    async def test_dam_no_source_program_entity_attr(self, mock_coordinator, mock_capability):
        """Test DAM appliance with entity_attr='program' builds userSelections command."""
        entity = self._make_select(
            mock_coordinator,
            mock_capability,
            pnc_id="1:TEST_PNC",
            entity_source=None,
            entity_attr="program",
        )
        entity.appliance_status = {
            "properties": {
                "reported": {
                    "connectivityState": "connected",
                    "userSelections": {"programUID": "COTTON"},
                }
            }
        }
        entity._reported_state_cache = {
            "connectivityState": "connected",
            "userSelections": {"programUID": "COTTON"},
        }

        with patch(
            "custom_components.electrolux_custom.select.format_command_for_appliance",
            return_value="OPTION1",
        ):
            await entity.async_select_option("Option 1")

        entity.api.execute_appliance_command.assert_called_once_with(  # type: ignore[union-attr]
            "1:TEST_PNC",
            {"userSelections": {"programUID": "COTTON", "program": "OPTION1"}},
        )

    @pytest.mark.asyncio
    async def test_dam_no_source_no_program_entity_attr(self, mock_coordinator, mock_capability):
        """Test DAM appliance with no source builds a flat inner command."""
        entity = self._make_select(
            mock_coordinator,
            mock_capability,
            pnc_id="1:TEST_PNC",
            entity_source=None,
            entity_attr="fanMode",
        )

        with patch(
            "custom_components.electrolux_custom.select.format_command_for_appliance",
            return_value="OPTION1",
        ):
            await entity.async_select_option("Option 1")

        entity.api.execute_appliance_command.assert_called_once_with(  # type: ignore[union-attr]
            "1:TEST_PNC",
            {"fanMode": "OPTION1"},
        )

    @pytest.mark.asyncio
    async def test_dam_no_source_program_no_program_uid(self, mock_coordinator, mock_capability):
        """Test DAM program entity with no programUID in userSelections falls back to simple command."""
        entity = self._make_select(
            mock_coordinator,
            mock_capability,
            pnc_id="1:TEST_PNC",
            entity_source=None,
            entity_attr="program",
        )
        entity.appliance_status = {"properties": {"reported": {"connectivityState": "connected", "userSelections": {}}}}
        entity._reported_state_cache = {
            "connectivityState": "connected",
            "userSelections": {},
        }

        with patch(
            "custom_components.electrolux_custom.select.format_command_for_appliance",
            return_value="OPTION1",
        ):
            await entity.async_select_option("Option 1")

        entity.api.execute_appliance_command.assert_called_once_with(  # type: ignore[union-attr]
            "1:TEST_PNC",
            {"program": "OPTION1"},
        )

    @pytest.mark.asyncio
    async def test_auth_error_triggers_reauth(self, mock_coordinator, mock_capability):
        """Test AuthenticationError triggers coordinator.handle_authentication_error."""
        from custom_components.electrolux_custom.util import AuthenticationError

        entity = self._make_select(mock_coordinator, mock_capability)
        mock_coordinator.handle_authentication_error = AsyncMock()
        auth_ex = AuthenticationError("token expired")

        with (
            patch(
                "custom_components.electrolux_custom.select.execute_command_with_error_handling",
                side_effect=auth_ex,
            ),
            patch(
                "custom_components.electrolux_custom.select.format_command_for_appliance",
                return_value="OPTION1",
            ),
        ):
            await entity.async_select_option("Option 1")

        mock_coordinator.handle_authentication_error.assert_called_once_with(auth_ex)

    @pytest.mark.asyncio
    async def test_optimistic_update_applied_on_success(self, mock_coordinator, mock_capability):
        """Test _apply_optimistic_update is called after successful command."""
        entity = self._make_select(mock_coordinator, mock_capability)
        entity._apply_optimistic_update = MagicMock()

        with patch(
            "custom_components.electrolux_custom.select.format_command_for_appliance",
            return_value="OPTION2",
        ):
            await entity.async_select_option("Option 2")

        entity._apply_optimistic_update.assert_called_once_with("testAttr", "OPTION2")


class TestSelectOptionsFiltering:
    """Test options property with program constraints."""

    @pytest.fixture
    def mock_coordinator(self):
        coordinator = MagicMock()
        coordinator.hass = MagicMock()
        coordinator.hass.loop = MagicMock()
        coordinator.hass.loop.time.return_value = 1000000.0
        coordinator.config_entry = MagicMock()
        coordinator._last_update_times = {}
        return coordinator

    @pytest.fixture
    def mock_capability(self):
        return {
            "access": "readwrite",
            "type": "string",
            "values": {
                "OPTION1": {"label": "Option 1"},
                "OPTION2": {"label": "Option 2"},
                "OPTION3": {"label": "Option 3"},
            },
        }

    def test_options_filtered_by_program_constraint(self, mock_coordinator, mock_capability):
        """Test options returns only program-allowed options when constraint is set."""
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=mock_capability,
            name="Test",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="test",
            entity_attr="testAttr",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:test",
        )
        entity.hass = mock_coordinator.hass
        entity._get_program_constraint = MagicMock(return_value=["OPTION1", "OPTION3"])

        filtered = entity.options
        assert "Option 1" in filtered
        assert "Option 3" in filtered
        assert "Option 2" not in filtered

    def test_options_no_program_constraint_returns_all(self, mock_coordinator, mock_capability):
        """Test options returns all options when no program constraint."""
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=mock_capability,
            name="Test",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="test",
            entity_attr="testAttr",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:test",
        )
        entity.hass = mock_coordinator.hass
        entity._get_program_constraint = MagicMock(return_value=None)

        filtered = entity.options
        assert set(filtered) == {"Option 1", "Option 2", "Option 3"}

    def test_program_select_uses_appliance_program_order(self, mock_coordinator):
        """Program selectors follow the order published by the appliance."""
        mock_appliance = MagicMock()
        mock_appliance.data.capabilities = {"userSelections/programsOrder": {"items": ["QUICK60", "ECO", "AUTO"]}}
        mock_coordinator.data = {"appliances": MagicMock()}
        mock_coordinator.data["appliances"].get_appliance.return_value = mock_appliance

        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability={
                "access": "readwrite",
                "type": "string",
                "values": {"AUTO": {}, "ECO": {}, "QUICK60": {}},
            },
            name="Program",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="programUID",
            entity_attr="programUID",
            entity_source="userSelections",
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:play-circle",
        )

        assert list(entity.options_list.values()) == ["QUICK60", "ECO", "AUTO"]


class TestSelectMissingCoveragePaths:
    """Tests to cover previously uncovered select.py paths."""

    @pytest.fixture
    def mock_coordinator(self):
        coordinator = MagicMock()
        coordinator.hass = MagicMock()
        coordinator.hass.loop = MagicMock()
        coordinator.hass.loop.time.return_value = 1000000.0
        coordinator.config_entry = MagicMock()
        coordinator._last_update_times = {}
        return coordinator

    def test_init_entry_without_label_key_calls_format_label(self, mock_coordinator):
        """Test __init__ calls self.format_label when entry exists but has no 'label' key (line 97)."""
        # Entry with non-empty dict but no 'label' key triggers line 97
        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {
                "OPTION_A": {"access": "read"},  # truthy dict without 'label' -> falls to format_label
                "OPTION_B": {"label": "Named"},
            },
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Test",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="test",
            entity_attr="testAttr",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:test",
        )
        entity.hass = mock_coordinator.hass
        # OPTION_A has no "label" → format_label("OPTION_A") = "Option A"
        assert "Option A" in entity.options_list
        assert "Named" in entity.options_list

    @pytest.mark.asyncio
    async def test_temperature_unit_converts_option_to_float(self, mock_coordinator):
        """Test async_select_option converts value to float for temperature unit (lines 227-228)."""
        from homeassistant.const import UnitOfTemperature

        capability = {
            "access": "readwrite",
            "type": "number",
            "values": {"30.5": {"label": "30.5 °C"}},
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Temp",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="targetTemperature",
            entity_attr="targetTemperatureC",
            entity_source=None,
            unit=UnitOfTemperature.CELSIUS,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:thermometer",
        )
        entity.hass = mock_coordinator.hass
        entity._reported_state_cache = {"connectivityState": "connected"}
        entity.appliance_status = {"properties": {"reported": {"connectivityState": "connected"}}}
        entity.api = MagicMock()
        entity.api.execute_appliance_command = AsyncMock(return_value=None)

        # "30.5 °C" option → value = "30.5" → float("30.5") = 30.5 via contextlib.suppress
        with patch(
            "custom_components.electrolux_custom.select.format_command_for_appliance",
            return_value=30.5,
        ):
            await entity.async_select_option("30.5 °C")

        entity.api.execute_appliance_command.assert_called_once()

    @pytest.mark.asyncio
    async def test_generic_exception_reraised(self, mock_coordinator):
        """Test generic exception from execute_command_with_error_handling is re-raised (lines 319-321)."""
        from homeassistant.exceptions import HomeAssistantError

        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {"OPTION1": {"label": "Option 1"}},
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Test",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="test",
            entity_attr="testAttr",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:test",
        )
        entity.hass = mock_coordinator.hass
        entity._reported_state_cache = {"connectivityState": "connected"}
        entity.appliance_status = {"properties": {"reported": {"connectivityState": "connected"}}}

        generic_err = HomeAssistantError("remote control disabled")
        with (
            patch(
                "custom_components.electrolux_custom.select.execute_command_with_error_handling",
                side_effect=generic_err,
            ),
            patch(
                "custom_components.electrolux_custom.select.format_command_for_appliance",
                return_value="OPTION1",
            ),
            pytest.raises(HomeAssistantError, match="remote control disabled"),
        ):
            await entity.async_select_option("Option 1")

    def test_handle_coordinator_update_calls_super(self, mock_coordinator):
        """Test _handle_coordinator_update calls super()._handle_coordinator_update (line 340)."""
        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {"OPT1": {"label": "Opt 1"}},
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Test",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="test",
            entity_attr="testAttr",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:test",
        )
        entity.hass = mock_coordinator.hass
        entity.appliance_status = {"properties": {"reported": {}}}
        entity._reported_state_cache = {}

        # Call _handle_coordinator_update - it calls super()._handle_coordinator_update()
        # which reads from coordinator data. We just need to call it without error.
        with patch("homeassistant.helpers.entity.Entity.async_write_ha_state") as write_mock:
            entity._handle_coordinator_update()
            write_mock.assert_called_once()
        # If we got here without error, super() was called successfully


class TestDiscoveredPrograms:
    """Test the discovered programs mechanism for programs not enumerated by the API.

    Covers issue #65: GUIDED/MealAssist programs on structured ovens are reported
    by the appliance but never listed in capabilities. The integration dynamically
    adds them to options_list and persists them across restarts.
    """

    @pytest.fixture
    def mock_coordinator(self):
        """Create a mock coordinator with hass.data support."""
        coordinator = MagicMock()
        coordinator.hass = MagicMock()
        coordinator.hass.data = {}
        coordinator.hass.loop = MagicMock()
        coordinator.hass.loop.time.return_value = 1000000.0
        coordinator.config_entry = MagicMock()
        coordinator.config_entry.data = {"api_key": "test_api_key_12345"}
        coordinator._last_update_times = {}

        # Setup mock appliances structure
        mock_appliances = MagicMock()
        mock_appliance = MagicMock()
        mock_appliances.get_appliance.return_value = mock_appliance
        coordinator.data = {"appliances": mock_appliances}

        return coordinator

    @pytest.fixture
    def mock_coordinator_with_program_caps(self):
        """Create a mock coordinator with program-level capability data."""
        coordinator = MagicMock()
        coordinator.hass = MagicMock()
        coordinator.hass.data = {}
        coordinator.hass.loop = MagicMock()
        coordinator.hass.loop.time.return_value = 1000000.0
        coordinator.config_entry = MagicMock()
        coordinator.config_entry.data = {"api_key": "test_api_key_12345"}
        coordinator._last_update_times = {}
        # Simulate appliance capabilities with a program that lists testAttr,
        # making it a program-level key for ``_is_program_level_key``.
        mock_appliance = MagicMock()
        mock_appliance.data = MagicMock()
        mock_appliance.data.capabilities = {
            "program": {
                "values": {
                    "TEST_PROGRAM": {
                        "testAttr": {"disabled": False},
                    }
                }
            }
        }
        mock_appliances = MagicMock()
        mock_appliances.get_appliance.return_value = mock_appliance
        coordinator.data = {"appliances": mock_appliances}

        return coordinator

    @pytest.fixture
    def mock_capability(self):
        """Capability with only base programs (no GUIDED)."""
        return {
            "access": "readwrite",
            "type": "string",
            "values": {
                "BAKE": {"label": "Bake"},
                "BROIL": {"label": "Broil"},
                "STEAM_LOW": {"label": "Steam Low"},
            },
        }

    def test_discovered_program_persisted_on_unknown_value(self, mock_coordinator):
        """Test that unknown reported value triggers _persist_discovered_program."""
        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {
                "BAKE": {"label": "Bake"},
            },
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Program",
            config_entry=mock_coordinator.config_entry,
            pnc_id="OVEN_123",
            entity_type=SELECT,
            entity_name="program",
            entity_attr="program",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:chef-hat",
        )
        entity.hass = mock_coordinator.hass
        entity.appliance_status = {"properties": {"reported": {"program": "GUIDED_GRILLTHIN"}}}
        entity._reported_state_cache = {"program": "GUIDED_GRILLTHIN"}

        with patch.object(entity, "_persist_discovered_program") as mock_persist:
            _ = entity.current_option

        mock_persist.assert_called_once_with("GUIDED_GRILLTHIN", "Guided Grillthin")

    @pytest.mark.asyncio
    async def test_discovered_program_loaded_on_init(self, mock_coordinator):
        """Persisted programs are restored into options_list + _discovered_values."""
        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {
                "BAKE": {"label": "Bake"},
            },
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Program",
            config_entry=mock_coordinator.config_entry,
            pnc_id="OVEN_123",
            entity_type=SELECT,
            entity_name="program",
            entity_attr="program",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:chef-hat",
        )
        entity.hass = mock_coordinator.hass

        backing = {"Guided Airfry Plus": "GUIDED_AIRFRY_PLUS"}
        with patch("custom_components.electrolux_custom.select.Store", new=_fake_store(backing)):
            await entity._async_restore_discovered_programs()

        assert "Guided Airfry Plus" in entity.options_list
        assert entity.options_list["Guided Airfry Plus"] == "GUIDED_AIRFRY_PLUS"
        assert "GUIDED_AIRFRY_PLUS" in entity._discovered_values

    @pytest.mark.asyncio
    async def test_discovered_program_not_duplicated(self, mock_coordinator):
        """A persisted value already provided by capabilities is not re-added."""
        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {
                "BAKE": {"label": "Bake"},
            },
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Program",
            config_entry=mock_coordinator.config_entry,
            pnc_id="OVEN_123",
            entity_type=SELECT,
            entity_name="program",
            entity_attr="program",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:chef-hat",
        )
        entity.hass = mock_coordinator.hass

        # Persisted store contains a value that is already a capability option
        backing = {"Bake": "BAKE"}
        with patch("custom_components.electrolux_custom.select.Store", new=_fake_store(backing)):
            await entity._async_restore_discovered_programs()

        # BAKE is already in options_list, so _discovered_values should NOT include it
        assert "BAKE" not in entity._discovered_values
        # options_list should have exactly one "Bake" entry
        assert list(entity.options_list.values()).count("BAKE") == 1

    @pytest.mark.asyncio
    async def test_options_preserves_discovered_programs(self, mock_coordinator):
        """Test options includes discovered programs even when program constraints filter."""
        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {
                "BAKE": {"label": "Bake"},
                "BROIL": {"label": "Broil"},
            },
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Program",
            config_entry=mock_coordinator.config_entry,
            pnc_id="OVEN_123",
            entity_type=SELECT,
            entity_name="program",
            entity_attr="program",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:chef-hat",
        )
        entity.hass = mock_coordinator.hass

        backing = {"Guided Grillthin": "GUIDED_GRILLTHIN"}
        with patch("custom_components.electrolux_custom.select.Store", new=_fake_store(backing)):
            await entity._async_restore_discovered_programs()

        # Simulate program constraint that only allows BAKE, BROIL
        entity._get_program_constraint = MagicMock(return_value=["BAKE", "BROIL"])

        # GUIDED_GRILLTHIN should still appear in options despite not being allowed
        options = entity.options
        assert "Bake" in options
        assert "Broil" in options
        assert "Guided Grillthin" in options

    def test_guided_program_scenario(self, mock_coordinator):
        """End-to-end: appliance reports GUIDED_GRILLTHIN, entity adds it to options."""
        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {
                "BAKE": {"label": "Bake"},
                "BROIL": {"label": "Broil"},
            },
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Program",
            config_entry=mock_coordinator.config_entry,
            pnc_id="OVEN_123",
            entity_type=SELECT,
            entity_name="program",
            entity_attr="program",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:chef-hat",
        )
        entity.hass = mock_coordinator.hass
        # No discovered programs yet
        assert entity.options_list == {"Bake": "BAKE", "Broil": "BROIL"}
        assert entity._discovered_values == set()

        # Appliance reports GUIDED_GRILLTHIN in reported state
        entity.appliance_status = {"properties": {"reported": {"program": "GUIDED_GRILLTHIN"}}}
        entity._reported_state_cache = {"program": "GUIDED_GRILLTHIN"}

        # current_option dynamically adds the unknown value
        current = entity.current_option
        assert current == "Guided Grillthin"
        assert "Guided Grillthin" in entity.options_list
        assert entity.options_list["Guided Grillthin"] == "GUIDED_GRILLTHIN"
        assert "GUIDED_GRILLTHIN" in entity._discovered_values

        # Value appears in options
        assert "Guided Grillthin" in entity.options

    @pytest.mark.asyncio
    async def test_discovered_programs_survive_restart(self, mock_coordinator) -> None:
        """A fresh entity restores, from persistent storage, what a prior one saved."""
        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {
                "BAKE": {"label": "Bake"},
            },
        }
        # Shared backing dict simulates the on-disk .storage file across a restart.
        backing: dict = {}
        store_patch = patch("custom_components.electrolux_custom.select.Store", new=_fake_store(backing))
        super_patch = patch.object(ElectroluxEntity, "async_added_to_hass", new=AsyncMock())

        # First entity discovers a program at runtime, which persists it to the store.
        entity1 = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Program",
            config_entry=mock_coordinator.config_entry,
            pnc_id="OVEN_123",
            entity_type=SELECT,
            entity_name="program",
            entity_attr="program",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:chef-hat",
        )
        entity1.hass = mock_coordinator.hass
        assert entity1.options_list == {"Bake": "BAKE"}

        with store_patch, super_patch:
            await entity1.async_added_to_hass()
            entity1.appliance_status = {"properties": {"reported": {"program": "GUIDED_GRILLTHIN"}}}
            entity1._reported_state_cache = {"program": "GUIDED_GRILLTHIN"}
            assert entity1.current_option == "Guided Grillthin"

        assert "GUIDED_GRILLTHIN" in entity1._discovered_values
        assert backing == {"Guided Grillthin": "GUIDED_GRILLTHIN"}

        # A second program was persisted in an earlier session.
        backing["Guided Airfry Plus"] = "GUIDED_AIRFRY_PLUS"

        # Second entity — fresh instance (simulates restart), restores from the store.
        entity2 = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Program",
            config_entry=mock_coordinator.config_entry,
            pnc_id="OVEN_123",
            entity_type=SELECT,
            entity_name="program",
            entity_attr="program",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:chef-hat",
        )
        entity2.hass = mock_coordinator.hass
        assert entity2.options_list == {"Bake": "BAKE"}
        assert entity2._discovered_values == set()

        with store_patch, super_patch:
            await entity2.async_added_to_hass()

        assert "Guided Grillthin" in entity2.options_list
        assert "Guided Airfry Plus" in entity2.options_list
        assert "GUIDED_GRILLTHIN" in entity2._discovered_values
        assert "GUIDED_AIRFRY_PLUS" in entity2._discovered_values

    @pytest.mark.asyncio
    async def test_async_added_to_hass_restores_discovered(self, mock_coordinator):
        """async_added_to_hass chains to super() and then restores discovered programs."""
        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {
                "BAKE": {"label": "Bake"},
            },
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Program",
            config_entry=mock_coordinator.config_entry,
            pnc_id="OVEN_123",
            entity_type=SELECT,
            entity_name="program",
            entity_attr="program",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:chef-hat",
        )
        entity.hass = mock_coordinator.hass

        with (
            patch.object(ElectroluxEntity, "async_added_to_hass", new=AsyncMock()) as mock_super,
            patch.object(entity, "_async_restore_discovered_programs", new=AsyncMock()) as mock_restore,
        ):
            await entity.async_added_to_hass()

        mock_super.assert_awaited_once()
        mock_restore.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_async_will_remove_from_hass_removes_store(self, mock_coordinator):
        """Store is deleted and nulled when entity is removed from hass."""
        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {"BAKE": {"label": "Bake"}},
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Program",
            config_entry=mock_coordinator.config_entry,
            pnc_id="OVEN_123",
            entity_type=SELECT,
            entity_name="program",
            entity_attr="program",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:chef-hat",
        )
        entity.hass = mock_coordinator.hass
        mock_store = AsyncMock()
        entity._discovered_store = mock_store

        with patch.object(ElectroluxEntity, "async_will_remove_from_hass", new=AsyncMock()) as mock_super:
            await entity.async_will_remove_from_hass()

        mock_super.assert_awaited_once()
        mock_store.async_remove.assert_awaited_once()
        assert entity._discovered_store is None

    @pytest.mark.asyncio
    async def test_async_will_remove_from_hass_no_store_is_noop(self, mock_coordinator):
        """No error when entity has no store (program-unaware entity)."""
        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {"BAKE": {"label": "Bake"}},
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Program",
            config_entry=mock_coordinator.config_entry,
            pnc_id="OVEN_123",
            entity_type=SELECT,
            entity_name="program",
            entity_attr="program",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:chef-hat",
        )
        entity.hass = mock_coordinator.hass
        entity._discovered_store = None

        with patch.object(ElectroluxEntity, "async_will_remove_from_hass", new=AsyncMock()):
            await entity.async_will_remove_from_hass()  # must not raise

    @pytest.mark.asyncio
    async def test_async_added_to_hass_populates_from_store(self, mock_coordinator):
        """End-to-end: async_added_to_hass runs the real restore and populates state.

        Guards the composition (async_added_to_hass -> real
        _async_restore_discovered_programs -> options_list + _discovered_values),
        which the mocked wrapper test does not.
        """
        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {
                "BAKE": {"label": "Bake"},
            },
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Program",
            config_entry=mock_coordinator.config_entry,
            pnc_id="OVEN_123",
            entity_type=SELECT,
            entity_name="program",
            entity_attr="program",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:chef-hat",
        )
        entity.hass = mock_coordinator.hass
        backing = {"Guided Grillthin": "GUIDED_GRILLTHIN"}

        # Stub only the base lifecycle hook; the real restore must run.
        with (
            patch.object(ElectroluxEntity, "async_added_to_hass", new=AsyncMock()),
            patch("custom_components.electrolux_custom.select.Store", new=_fake_store(backing)),
        ):
            await entity.async_added_to_hass()

        assert entity.options_list["Guided Grillthin"] == "GUIDED_GRILLTHIN"
        assert "GUIDED_GRILLTHIN" in entity._discovered_values

    @pytest.mark.asyncio
    async def test_restore_ignores_malformed_store(self, mock_coordinator):
        """A non-dict persisted payload is ignored instead of raising during restore."""
        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {
                "BAKE": {"label": "Bake"},
            },
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Program",
            config_entry=mock_coordinator.config_entry,
            pnc_id="OVEN_123",
            entity_type=SELECT,
            entity_name="program",
            entity_attr="program",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:chef-hat",
        )
        entity.hass = mock_coordinator.hass

        class _BadStore:
            def __init__(self, *args, **kwargs):
                pass

            async def async_load(self):
                return ["not", "a", "dict"]

        with patch("custom_components.electrolux_custom.select.Store", new=_BadStore):
            await entity._async_restore_discovered_programs()

        assert entity.options_list == {"Bake": "BAKE"}
        assert entity._discovered_values == set()

    def test_discovered_store_key_is_per_entity_and_sanitized(self, mock_coordinator) -> None:
        """The Store key derives from unique_id per-entity and has no path separators."""
        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {"BAKE": {"label": "Bake"}},
        }

        def _make(entity_attr, entity_source):
            entity = ElectroluxSelect(
                coordinator=mock_coordinator,
                capability=capability,
                name="Program",
                config_entry=mock_coordinator.config_entry,
                pnc_id="OVEN_123",
                entity_type=SELECT,
                entity_name=entity_attr,
                entity_attr=entity_attr,
                entity_source=entity_source,
                unit=None,
                device_class="",
                entity_category=EntityCategory.CONFIG,
                icon="mdi:chef-hat",
            )
            entity.hass = mock_coordinator.hass
            return entity

        captured: list[str] = []

        def _capture(hass, version, key):
            captured.append(key)
            return _FakeStore({})

        entity_root = _make("program", None)
        # entity_source with a "/" flows into unique_id and must be sanitized
        entity_nested = _make("programUID", "userSelections/programUID")

        with patch("custom_components.electrolux_custom.select.Store", new=_capture):
            assert entity_root._get_discovered_store() is not None
            assert entity_nested._get_discovered_store() is not None

        # Distinct entities resolve to distinct per-entity keys
        assert captured[0] != captured[1]
        assert all(k.startswith("electrolux_discovered_programs_") for k in captured)
        # Path separators from entity_source are sanitized out of the storage key
        assert "/" not in captured[1]

    def test_options_filtered_by_program_values(self, mock_coordinator):
        """Test options filtering works when _get_program_constraint returns allowed values."""
        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {
                "BAKE": {"label": "Bake"},
                "BROIL": {"label": "Broil"},
                "STEAM": {"label": "Steam"},
            },
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Program",
            config_entry=mock_coordinator.config_entry,
            pnc_id="OVEN_123",
            entity_type=SELECT,
            entity_name="program",
            entity_attr="program",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:chef-hat",
        )
        entity.hass = mock_coordinator.hass

        # Program allows only BAKE and STEAM
        entity._get_program_constraint = MagicMock(return_value=["BAKE", "STEAM"])

        filtered = entity.options
        assert "Bake" in filtered
        assert "Steam" in filtered
        assert "Broil" not in filtered

    def test_options_no_filter_when_no_constraint(self, mock_coordinator):
        """Test all options pass through when no program constraint."""
        capability = {
            "access": "readwrite",
            "type": "string",
            "values": {
                "BAKE": {"label": "Bake"},
                "BROIL": {"label": "Broil"},
            },
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=capability,
            name="Program",
            config_entry=mock_coordinator.config_entry,
            pnc_id="OVEN_123",
            entity_type=SELECT,
            entity_name="program",
            entity_attr="program",
            entity_source=None,
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:chef-hat",
        )
        entity.hass = mock_coordinator.hass

        # No constraint → all options pass through
        entity._get_program_constraint = MagicMock(return_value=None)

        assert set(entity.options) == {"Bake", "Broil"}

    @pytest.mark.asyncio
    async def test_select_option_program_level_key_bundles_program_uid(self, mock_coordinator_with_program_caps):
        """Select option for a program-level key bundles programUID (fixes #232)."""
        mock_capability = {
            "access": "readwrite",
            "type": "string",
            "values": {"OPT1": {"label": "Opt 1"}, "OPT2": {"label": "Opt 2"}},
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator_with_program_caps,
            capability=mock_capability,
            name="Test Select",
            config_entry=mock_coordinator_with_program_caps.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="test_select",
            entity_attr="testAttr",
            entity_source="userSelections",
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:test",
        )
        entity.api = MagicMock()
        entity.api.execute_appliance_command = AsyncMock()
        entity.is_remote_control_enabled = MagicMock(return_value=True)
        entity.appliance_status = {
            "properties": {
                "reported": {
                    "remoteControl": "ENABLED",
                    "userSelections": {"programUID": "TEST_PROGRAM"},
                }
            }
        }
        entity.options_list = {"Opt 1": "OPT1", "Opt 2": "OPT2"}

        with patch("custom_components.electrolux_custom.select.format_command_for_appliance") as mock_format:
            mock_format.return_value = "OPT1"
            await entity.async_select_option("Opt 1")

            call_args = entity.api.execute_appliance_command.call_args
            pnc_id, command = call_args[0]
            assert pnc_id == "TEST_PNC"
            # Program-level key: programUID bundled
            assert command == {"userSelections": {"programUID": "TEST_PROGRAM", "testAttr": "OPT1"}}

    @pytest.mark.asyncio
    async def test_select_option_real_program_option_keeps_program_uid(self, mock_coordinator):
        """Real dishwasher option keeps programUID — no #30 regression (#232)."""
        _set_appliance_capabilities(mock_coordinator)
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability={"access": "readwrite", "type": "string", "values": {"A": {}, "B": {}}},
            name="Program Option",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="test_select",
            entity_attr="xtraDryOption",
            entity_source="userSelections",
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:hair-dryer",
        )
        api = MagicMock()
        api.execute_appliance_command = AsyncMock()
        entity.api = api
        entity.is_remote_control_enabled = MagicMock(return_value=True)  # type: ignore[method-assign]
        entity.appliance_status = {
            "properties": {
                "reported": {
                    "remoteControl": "ENABLED",
                    "userSelections": {"programUID": "ECO"},
                }
            }
        }
        entity.options_list = {"A": "A", "B": "B"}

        with patch("custom_components.electrolux_custom.select.format_command_for_appliance") as mock_format:
            mock_format.return_value = "A"
            await entity.async_select_option("A")

            call_args = api.execute_appliance_command.call_args
            _, command = call_args[0]
            # Listed by the ECO program under "userSelections/xtraDryOption"
            assert command == {"userSelections": {"programUID": "ECO", "xtraDryOption": "A"}}

    @pytest.mark.asyncio
    async def test_dam_appliance_level_key_omits_program_uid(self, mock_coordinator):
        """DAM appliance-level key omits programUID (fixes #232)."""
        _set_appliance_capabilities(mock_coordinator)
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability={"access": "readwrite", "type": "string", "values": {"A": {}, "B": {}}},
            name="Auto Door Opener",
            config_entry=mock_coordinator.config_entry,
            pnc_id="1:TEST_PNC",
            entity_type=SELECT,
            entity_name="test_select",
            entity_attr="autoDoorOpener",
            entity_source="userSelections",
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:door-open",
        )
        api = MagicMock()
        api.execute_appliance_command = AsyncMock()
        entity.api = api
        entity.is_remote_control_enabled = MagicMock(return_value=True)  # type: ignore[method-assign]
        entity.reported_state = {"connectivityState": "connected"}
        entity.appliance_status = {"properties": {"reported": {"userSelections": {"programUID": "ECO"}}}}
        entity.options_list = {"A": "A", "B": "B"}

        with patch("custom_components.electrolux_custom.select.format_command_for_appliance") as mock_format:
            mock_format.return_value = "A"
            await entity.async_select_option("A")

        call_args = api.execute_appliance_command.call_args
        _, command = call_args[0]
        assert command == {"userSelections": {"autoDoorOpener": "A"}}

    @pytest.mark.asyncio
    async def test_select_option_appliance_level_key_omits_program_uid(self, mock_coordinator):
        """Select option for an appliance-level key omits programUID (fixes #232).

        Real dishwasher capabilities: its programs list the options but never
        autoDoorOpener. Bundling programUID is still required - omitting it reset
        the selected program on hardware.
        """
        _set_appliance_capabilities(mock_coordinator)
        mock_capability = {
            "access": "readwrite",
            "type": "string",
            "values": {"OPT1": {"label": "Opt 1"}, "OPT2": {"label": "Opt 2"}},
        }
        entity = ElectroluxSelect(
            coordinator=mock_coordinator,
            capability=mock_capability,
            name="Test Select",
            config_entry=mock_coordinator.config_entry,
            pnc_id="TEST_PNC",
            entity_type=SELECT,
            entity_name="test_select",
            entity_attr="autoDoorOpener",
            entity_source="userSelections",
            unit=None,
            device_class="",
            entity_category=EntityCategory.CONFIG,
            icon="mdi:test",
        )
        entity.api = MagicMock()
        entity.api.execute_appliance_command = AsyncMock()
        entity.is_remote_control_enabled = MagicMock(return_value=True)
        entity.appliance_status = {
            "properties": {
                "reported": {
                    "remoteControl": "ENABLED",
                    "userSelections": {"programUID": "TEST_PROGRAM"},
                }
            }
        }
        entity.options_list = {"Opt 1": "OPT1", "Opt 2": "OPT2"}

        with patch("custom_components.electrolux_custom.select.format_command_for_appliance") as mock_format:
            mock_format.return_value = "OPT1"
            await entity.async_select_option("Opt 1")

            call_args = entity.api.execute_appliance_command.call_args
            pnc_id, command = call_args[0]
            assert pnc_id == "TEST_PNC"
            # Appliance-level key: programUID is omitted (fixes #232)
            assert command == {"userSelections": {"autoDoorOpener": "OPT1"}}
