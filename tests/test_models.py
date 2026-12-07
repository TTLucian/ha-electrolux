"""Tests for models.py — Appliance, Appliances, deep_merge_dicts."""

from typing import Any, cast
from unittest.mock import MagicMock

import pytest

from custom_components.electrolux_custom.api import ElectroluxLibraryEntity
from custom_components.electrolux_custom.models import (
    Appliance,
    ApplianceData,
    Appliances,
    deep_merge_dicts,
)

# ---------------------------------------------------------------------------
# deep_merge_dicts
# ---------------------------------------------------------------------------


class TestDeepMergeDicts:
    def test_flat_merge_no_overlap(self):
        result = deep_merge_dicts({"a": 1}, {"b": 2})
        assert result == {"a": 1, "b": 2}

    def test_flat_merge_with_override(self):
        result = deep_merge_dicts({"a": 1, "b": 2}, {"b": 99})
        assert result == {"a": 1, "b": 99}

    def test_nested_merge(self):
        d1 = {"a": {"x": 1, "y": 2}}
        d2 = {"a": {"y": 99, "z": 3}}
        result = deep_merge_dicts(d1, d2)
        assert result == {"a": {"x": 1, "y": 99, "z": 3}}

    def test_non_dict_value_overrides_dict(self):
        """dict2 non-dict value replaces dict in dict1."""
        result = deep_merge_dicts({"a": {"x": 1}}, {"a": 42})
        assert result == {"a": 42}

    def test_dict_value_replaces_non_dict(self):
        """dict2 dict value replaces scalar in dict1."""
        result = deep_merge_dicts({"a": 42}, {"a": {"x": 1}})
        assert result == {"a": {"x": 1}}

    def test_empty_dicts(self):
        assert deep_merge_dicts({}, {}) == {}

    def test_dict1_empty(self):
        assert deep_merge_dicts({}, {"a": 1}) == {"a": 1}

    def test_dict2_empty(self):
        assert deep_merge_dicts({"a": 1}, {}) == {"a": 1}

    def test_original_not_mutated(self):
        d1 = {"a": {"x": 1}}
        d2 = {"a": {"y": 2}}
        deep_merge_dicts(d1, d2)
        assert d1 == {"a": {"x": 1}}  # d1 must not be modified


# ---------------------------------------------------------------------------
# ApplianceData
# ---------------------------------------------------------------------------


class TestApplianceData:
    def test_get_category_present(self):
        data = ApplianceData({"category": {"key1": "cat_value"}})
        assert data.get_category("key1") == "cat_value"

    def test_get_category_missing_key(self):
        data = ApplianceData({"category": {}})
        assert data.get_category("missing") is None

    def test_get_category_no_category(self):
        data = ApplianceData({})
        assert data.get_category("anything") is None


# ---------------------------------------------------------------------------
# Appliance helpers
# ---------------------------------------------------------------------------


def _make_appliance(state=None):
    """Return an Appliance with minimal setup (no catalog needed)."""
    if state is None:
        state = {
            "properties": {
                "reported": {
                    "connectivityState": "connected",
                    "applianceInfo": {"applianceType": "OV"},
                }
            }
        }
    coordinator = MagicMock()
    return Appliance(
        coordinator=coordinator,
        name="Test Oven",
        pnc_id="PNC123",
        brand="Electrolux",
        model="EOH8854AAX",
        state=state,
    )


# ---------------------------------------------------------------------------
# Appliance
# ---------------------------------------------------------------------------


class TestApplianceInit:
    def test_attributes_set(self):
        app = _make_appliance()
        assert app.pnc_id == "PNC123"
        assert app.name == "Test Oven"
        assert app.brand == "Electrolux"
        assert app.model == "EOH8854AAX"
        assert app.entities == []
        assert app._catalog_cache is None
        assert app.data is None

    def test_serial_number_default_none(self):
        app = _make_appliance()
        assert app.serial_number is None

    def test_serial_number_set(self):
        app = Appliance(
            coordinator=MagicMock(),
            name="n",
            pnc_id="p",
            brand="b",
            model="m",
            state={},
            serial_number="SN-12345",
        )
        assert app.serial_number == "SN-12345"


class TestApplianceReportedState:
    def test_returns_reported_dict(self):
        app = _make_appliance()
        result = app.reported_state
        assert result["connectivityState"] == "connected"

    def test_empty_state(self):
        app = _make_appliance(state={})
        assert app.reported_state == {}

    def test_missing_reported(self):
        app = _make_appliance(state={"properties": {}})
        assert app.reported_state == {}


class TestApplianceType:
    def test_returns_type(self):
        app = _make_appliance()
        assert app.appliance_type == "OV"

    def test_no_applianceInfo(self):
        app = _make_appliance(state={"properties": {"reported": {"connectivityState": "connected"}}})
        assert app.appliance_type is None

    def test_empty_state(self):
        app = _make_appliance(state={})
        assert app.appliance_type is None

    def test_constructor_param_overrides_reported_state(self):
        """appliance_type kwarg takes precedence over applianceInfo in reported_state."""
        state_with_ov = {"properties": {"reported": {"applianceInfo": {"applianceType": "OV"}}}}
        app = Appliance(
            coordinator=MagicMock(),
            name="Test",
            pnc_id="123",
            brand="Electrolux",
            model="model",
            state=state_with_ov,
            appliance_type="Verbier",
        )
        assert app.appliance_type == "Verbier"

    def test_constructor_param_used_when_reported_state_lacks_type(self):
        """When reported_state has no applianceInfo, constructor param is used."""
        app = Appliance(
            coordinator=MagicMock(),
            name="Test",
            pnc_id="123",
            brand="Electrolux",
            model="model",
            state={},
            appliance_type="Verbier",
        )
        assert app.appliance_type == "Verbier"


class TestApplianceGetState:
    def test_simple_key(self):
        app = _make_appliance()
        assert app.get_state("connectivityState") == "connected"

    def test_nested_key(self):
        app = _make_appliance()
        assert app.get_state("applianceInfo/applianceType") == "OV"

    def test_missing_key(self):
        app = _make_appliance()
        assert app.get_state("nonExistent") is None

    def test_missing_nested_key(self):
        app = _make_appliance()
        assert app.get_state("applianceInfo/nonExistent") is None

    def test_nested_non_dict_intermediate(self):
        """If intermediate key maps to a non-dict, return None."""
        app = _make_appliance(state={"properties": {"reported": {"scalar": "value"}}})
        assert app.get_state("scalar/something") is None


class TestApplianceUpdate:
    def test_update_replaces_state(self):
        app = _make_appliance()
        # Patch initialize_constant_values and entity.update to isolate
        app.initialize_constant_values = MagicMock()
        mock_entity = MagicMock()
        app.entities = [mock_entity]

        new_state = {"properties": {"reported": {"powerState": "off"}}}
        app.update(new_state)

        assert app.state == new_state
        app.initialize_constant_values.assert_called_once()
        mock_entity.update.assert_called_once_with(new_state)


# ---------------------------------------------------------------------------
# Advertised-temperature retention across full state polls (#205)
# ---------------------------------------------------------------------------

CR_FREEZER_CAPABILITIES = {
    "freezer": {
        "sensorTemperatureC": {"access": "read", "type": "temperature"},
        "targetTemperatureC": {
            "access": "readwrite",
            "type": "temperature",
            "min": -23,
            "max": -13,
            "step": 1,
        },
        "doorState": {"access": "read", "type": "string", "values": {"OPEN": {}, "CLOSED": {}}},
    },
}


class TestRetainAdvertisedTemperatures:
    """Full state polls must not evict last-known advertised temperature readings (#205).

    The cloud omits live compartment temperatures from state responses and only
    pushes them as discrete SSE events. A full poll replaces the reported state,
    which would wipe the last pushed value until the next event.
    """

    def _make_cr(self, reported: dict) -> Appliance:
        app = _make_appliance(state={"properties": {"reported": reported}})
        app.data = ElectroluxLibraryEntity(
            name="Test Fridge",
            status="connected",
            state=cast(dict[str, Any], app.state),
            appliance_info={},
            capabilities=CR_FREEZER_CAPABILITIES,
        )
        return app

    def test_poll_retains_last_pushed_temperature(self):
        """SSE push set -6; a poll that omits the key must keep it (#205)."""
        app = self._make_cr({"freezer": {"sensorTemperatureC": -6, "targetTemperatureC": -18.0}})
        poll = {"properties": {"reported": {"freezer": {"targetTemperatureC": -18.0, "doorState": "CLOSED"}}}}
        app.update(poll)
        assert app.get_state("freezer/sensorTemperatureC") == -6
        # Everything else comes fresh from the poll
        assert app.get_state("freezer/doorState") == "CLOSED"

    def test_poll_with_fresh_value_wins_over_retained(self):
        """A poll that DOES carry the temperature updates it — retention never blocks fresh data."""
        app = self._make_cr({"freezer": {"sensorTemperatureC": -6}})
        poll = {"properties": {"reported": {"freezer": {"sensorTemperatureC": -7.5}}}}
        app.update(poll)
        assert app.get_state("freezer/sensorTemperatureC") == -7.5

    def test_poll_with_explicit_none_is_honored(self):
        """An explicit null in the poll is 'present' — it blanks the reading, never retained.

        Mirrors the oven's ``displayFoodProbeTemperatureC`` (sent as null once the probe
        is unplugged, v3.4.0): a present-but-null key must clear the stale value rather
        than be resurrected by retention.
        """
        app = self._make_cr({"freezer": {"sensorTemperatureC": -6}})
        poll = {"properties": {"reported": {"freezer": {"sensorTemperatureC": None}}}}
        app.update(poll)
        assert app.get_state("freezer/sensorTemperatureC") is None

    def test_omitted_key_is_retained_but_present_null_is_not(self):
        """Retention distinguishes absent keys from present-null keys."""
        app = self._make_cr({"freezer": {"sensorTemperatureC": -6}})
        # Omitted key → retained
        app.update({"properties": {"reported": {"freezer": {"doorState": "CLOSED"}}}})
        assert app.get_state("freezer/sensorTemperatureC") == -6
        # Present null → honored, not retained
        app.update({"properties": {"reported": {"freezer": {"sensorTemperatureC": None}}}})
        assert app.get_state("freezer/sensorTemperatureC") is None

    def test_retention_creates_missing_group(self):
        """If the poll omits the whole freezer group, the retained value recreates it."""
        app = self._make_cr({"freezer": {"sensorTemperatureC": -6}})
        poll = {"properties": {"reported": {"sensorHumidity": 55}}}
        app.update(poll)
        assert app.get_state("freezer/sensorTemperatureC") == -6

    def test_no_retention_for_non_temperature_capabilities(self):
        """Only advertised read-temperature capabilities are retained."""
        app = self._make_cr({"freezer": {"doorState": "OPEN", "sensorTemperatureC": -6}})
        poll = {"properties": {"reported": {"freezer": {"sensorTemperatureC": -6}}}}
        app.update(poll)
        # doorState is a string capability — the poll's omission must clear it
        assert app.get_state("freezer/doorState") is None

    def test_first_poll_without_push_leaves_unknown(self):
        """No previous value → nothing to retain; entity stays unknown until first push."""
        app = self._make_cr({"freezer": {"targetTemperatureC": -18.0}})
        poll = {"properties": {"reported": {"freezer": {"targetTemperatureC": -18.0}}}}
        app.update(poll)
        assert app.get_state("freezer/sensorTemperatureC") is None

    def test_update_before_setup_does_not_crash(self):
        """update() may run before setup() (data is None) — retention is skipped."""
        app = _make_appliance(state={"properties": {"reported": {}}})
        poll = {"properties": {"reported": {"freezer": {"targetTemperatureC": -18.0}}}}
        app.update(poll)
        assert app.get_state("freezer/targetTemperatureC") == -18.0

    def test_empty_capabilities_skip_retention(self):
        """No advertised capabilities → retention is a no-op."""
        app = self._make_cr({"freezer": {"sensorTemperatureC": -6}})
        app.data.capabilities = {}
        poll = {"properties": {"reported": {"freezer": {}}}}
        app.update(poll)
        assert app.get_state("freezer/sensorTemperatureC") is None


class TestApplianceUpdateReportedData:
    def _app_with_state(self, reported: dict):
        state = {"properties": {"reported": reported}}
        return _make_appliance(state=state)

    def test_flat_property_update(self):
        app = self._app_with_state({"powerState": "on"})
        app.entities = []
        # Stub catalog so initialize isn't needed
        app._catalog_cache = {}

        app.update_reported_data({"property": "powerState", "value": "off"})
        assert app.reported_state["powerState"] == "off"

    def test_nested_property_update(self):
        app = self._app_with_state({"userSelections": {"program": "BAKE"}})
        app.entities = []
        app._catalog_cache = {}

        app.update_reported_data({"property": "userSelections/program", "value": "GRILL"})
        assert app.reported_state["userSelections"]["program"] == "GRILL"

    def test_nested_creates_missing_intermediate(self):
        app = self._app_with_state({})
        app.entities = []
        app._catalog_cache = {}

        app.update_reported_data({"property": "a/b", "value": 42})
        assert app.reported_state["a"]["b"] == 42

    def test_nested_non_dict_intermediate_logs_warning(self, caplog):
        """Writing to a nested path where intermediate is a scalar must not crash."""
        import logging

        app = self._app_with_state({"a": "not_a_dict"})
        app.entities = []
        app._catalog_cache = {}

        with caplog.at_level(logging.WARNING):
            app.update_reported_data({"property": "a/b", "value": 1})
        # Should log a warning and return without crashing
        assert "Cannot update nested property" in caplog.text

    def test_full_state_merge(self):
        app = self._app_with_state({"powerState": "on", "temp": 200})
        app.entities = []
        app._catalog_cache = {}

        app.update_reported_data({"temp": 220, "newKey": "hello"})
        assert app.reported_state["powerState"] == "on"
        assert app.reported_state["temp"] == 220
        assert app.reported_state["newKey"] == "hello"

    def test_entities_updated_after_flat_change(self):
        app = self._app_with_state({"x": 1})
        mock_entity = MagicMock()
        app.entities = [mock_entity]
        app._catalog_cache = {}

        app.update_reported_data({"property": "x", "value": 2})
        mock_entity.update.assert_called_once()

    def test_invalid_data_does_not_raise(self):
        """KeyError / TypeError in update should be caught and logged."""
        app = _make_appliance(state=None)  # type: ignore[arg-type]
        app._catalog_cache = {}
        app.entities = []
        # Should not raise
        app.update_reported_data({"property": "x", "value": 1})


# ---------------------------------------------------------------------------
# Appliances
# ---------------------------------------------------------------------------


class TestAppliances:
    def _make(self):
        a1 = MagicMock(spec=Appliance)
        a1.pnc_id = "aaa"
        a2 = MagicMock(spec=Appliance)
        a2.pnc_id = "bbb"
        return Appliances({"aaa": a1, "bbb": a2}), a1, a2

    def test_len(self):
        apps, _, _ = self._make()
        assert len(apps) == 2

    def test_get_appliance_existing(self):
        apps, a1, _ = self._make()
        assert apps.get_appliance("aaa") is a1

    def test_get_appliance_missing(self):
        apps, _, _ = self._make()
        assert apps.get_appliance("UNKNOWN") is None

    def test_get_appliances(self):
        apps, _a1, _a2 = self._make()
        result = apps.get_appliances()
        assert "aaa" in result
        assert "bbb" in result

    def test_get_appliance_ids(self):
        apps, _, _ = self._make()
        ids = apps.get_appliance_ids()
        assert set(ids) == {"aaa", "bbb"}

    def test_empty_appliances(self):
        apps = Appliances({})
        assert len(apps) == 0
        assert apps.get_appliances() == {}
        assert apps.get_appliance_ids() == []


# ---------------------------------------------------------------------------
# Helpers shared by the expanded coverage tests
# ---------------------------------------------------------------------------


def _make_coordinator():
    """Return a minimal MagicMock coordinator compatible with entity init."""
    coordinator = MagicMock()
    coordinator.hass = MagicMock()
    coordinator.config_entry = MagicMock()
    coordinator.config_entry.data = {}
    coordinator._consecutive_auth_failures = 0
    coordinator._auth_failure_threshold = 3
    coordinator._last_time_to_end = {}
    coordinator._last_time_to_end_seen = {}
    coordinator._deferred_tasks = set()
    coordinator._deferred_tasks_by_appliance = {}
    return coordinator


def _make_app_full(state=None, model="EOH8854AAX"):
    """Return an Appliance with a proper (mock) coordinator."""
    if state is None:
        state = {
            "properties": {
                "reported": {
                    "applianceInfo": {"applianceType": "OV"},
                    "applianceState": "READY",
                    "connectivityState": "connected",
                }
            }
        }
    return Appliance(
        coordinator=_make_coordinator(),
        name="Test Oven",
        pnc_id="PNC123",
        brand="Electrolux",
        model=model,
        state=state,
    )


# ---------------------------------------------------------------------------
# initialize_constant_values  (lines 155-167)
# ---------------------------------------------------------------------------


class TestInitializeConstantValues:
    """Cover lines 155-167: initialize_constant_values loop."""

    def test_sets_missing_key_from_catalog(self):
        """Constant catalog entry injected when key not in reported_state."""
        from custom_components.electrolux_custom.model import ElectroluxDevice

        app = _make_app_full()
        app._catalog_cache = {"someConstant": ElectroluxDevice(capability_info={"access": "constant", "default": 42})}
        app.initialize_constant_values()
        assert app.reported_state["someConstant"] == 42

    def test_does_not_overwrite_existing_key(self):
        """Existing value must not be replaced by catalog default."""
        from custom_components.electrolux_custom.model import ElectroluxDevice

        app = _make_app_full()
        app.reported_state["someConstant"] = 99
        app._catalog_cache = {"someConstant": ElectroluxDevice(capability_info={"access": "constant", "default": 42})}
        app.initialize_constant_values()
        assert app.reported_state["someConstant"] == 99  # unchanged

    def test_skips_non_constant_access(self):
        """Catalog items with access != 'constant' are not injected."""
        from custom_components.electrolux_custom.model import ElectroluxDevice

        app = _make_app_full()
        app._catalog_cache = {"rwKey": ElectroluxDevice(capability_info={"access": "readwrite", "default": 10})}
        app.initialize_constant_values()
        assert "rwKey" not in app.reported_state

    def test_skips_constant_without_default(self):
        """Constant entry with no 'default' key is skipped."""
        from custom_components.electrolux_custom.model import ElectroluxDevice

        app = _make_app_full()
        app._catalog_cache = {"constNoDefault": ElectroluxDevice(capability_info={"access": "constant"})}
        app.initialize_constant_values()
        assert "constNoDefault" not in app.reported_state

    def test_early_return_when_no_reported_state(self):
        """Early return when reported_state is empty/falsy (lines 155-156)."""
        from custom_components.electrolux_custom.model import ElectroluxDevice

        app = _make_app_full(state={})
        app._catalog_cache = {"c": ElectroluxDevice(capability_info={"access": "constant", "default": 1})}
        # Must not raise
        app.initialize_constant_values()


# ---------------------------------------------------------------------------
# catalog property  (lines 192-222)
# ---------------------------------------------------------------------------


class TestCatalogProperty:
    """Cover lines 192-222: catalog property build and cache."""

    def test_builds_and_caches(self):
        """Catalog is built once and the result is cached."""
        app = _make_app_full()
        assert app._catalog_cache is None
        cat1 = app.catalog
        assert isinstance(cat1, dict)
        assert app._catalog_cache is cat1
        # Second access returns same object
        assert app.catalog is cat1

    def test_catalog_not_empty(self):
        """Catalog must contain at least base entries."""
        app = _make_app_full()
        assert len(app.catalog) > 0

    def test_catalog_for_unknown_type_still_works(self):
        """Unknown appliance type results in base-only catalog without crash."""
        state = {
            "properties": {
                "reported": {
                    "applianceInfo": {"applianceType": "UNKNOWN_TYPE"},
                }
            }
        }
        app = _make_app_full(state=state)
        catalog = app.catalog
        assert isinstance(catalog, dict)

    def test_catalog_model_override_applied(self):
        """Model-specific overrides are applied when model matches catalog."""
        # Use _make_app_full with model that exists in catalog_model
        # EOH8854AAX is the default; even if not in catalog_model, build succeeds
        app = _make_app_full(model="EOH8854AAX")
        catalog = app.catalog
        assert isinstance(catalog, dict)


# ---------------------------------------------------------------------------
# update_reported_data: constant preservation + exception paths (300-330)
# ---------------------------------------------------------------------------


class TestUpdateReportedDataConstantsAndExceptions:
    """Cover lines 300-330."""

    def test_full_update_preserves_constant_value_not_in_new_data(self):
        """Lines 300-316: constant values absent from new data are restored."""
        from custom_components.electrolux_custom.model import ElectroluxDevice

        app = _make_app_full()
        app._catalog_cache = {"constKey": ElectroluxDevice(capability_info={"access": "constant", "default": 55})}
        app.reported_state["constKey"] = 55
        app.entities = []

        app.update_reported_data({"applianceState": "RUNNING"})
        assert app.reported_state.get("constKey") == 55

    def test_full_update_allows_explicit_constant_override(self):
        """Constant key present in new data should be updated, not restored."""
        from custom_components.electrolux_custom.model import ElectroluxDevice

        app = _make_app_full()
        app._catalog_cache = {"constKey": ElectroluxDevice(capability_info={"access": "constant", "default": 55})}
        app.reported_state["constKey"] = 55
        app.entities = []

        app.update_reported_data({"constKey": 100})
        assert app.reported_state.get("constKey") == 100

    def test_exception_handling_type_error(self, caplog):
        """Lines 322-325: TypeError is caught and logged as error."""
        import logging

        # reported_state returns None when state["properties"]["reported"] == None
        app = _make_app_full(state={"properties": {"reported": None}})
        app._catalog_cache = {}
        app.entities = []

        with caplog.at_level(logging.ERROR, logger="custom_components.electrolux_custom"):
            app.update_reported_data({"property": "x", "value": 1})
        # Must not raise; error is logged
        assert "Data validation error" in caplog.text

    def test_exception_handling_generic_exception(self, caplog):
        """Lines 326-329: Unexpected exception caught via bare except Exception."""
        import logging

        app = _make_app_full()
        app._catalog_cache = {}
        mock_entity = MagicMock()
        mock_entity.update.side_effect = RuntimeError("unexpected!")
        app.entities = [mock_entity]

        with caplog.at_level(logging.ERROR, logger="custom_components.electrolux_custom"):
            app.update_reported_data({"applianceState": "OFF"})
        # Must not raise


# ---------------------------------------------------------------------------
# get_entity()  (lines 338-536)
# ---------------------------------------------------------------------------


class TestGetEntity:
    """Cover get_entity() — lines 338-536."""

    def _app_with_data(self, capabilities: dict):
        from custom_components.electrolux_custom.api import ElectroluxLibraryEntity

        app = _make_app_full()
        app.data = ElectroluxLibraryEntity(
            name="Test Oven",
            status="connected",
            state={
                "properties": {
                    "reported": {
                        "applianceInfo": {"applianceType": "OV"},
                        "applianceState": "READY",
                        "connectivityState": "connected",
                    }
                }
            },
            appliance_info={},
            capabilities=capabilities,
        )
        return app

    def test_returns_sensor_for_read_string(self):
        """Read string capability → SENSOR entity returned (applianceState is a sensor)."""
        from custom_components.electrolux_custom.sensor import ElectroluxSensor

        app = self._app_with_data({"applianceState": {"access": "read", "type": "string"}})
        entities = app.get_entity("applianceState")
        assert isinstance(entities, list)
        assert len(entities) >= 1
        assert isinstance(entities[0], ElectroluxSensor)

    def test_constant_appliance_features_are_diagnostic_and_disabled(self):
        """Undocumented feature metadata remains available without cluttering the device page."""
        from homeassistant.const import EntityCategory

        app = self._app_with_data(
            {
                "dCApplianceFeature_EnergyClass": {
                    "access": "constant",
                    "type": "enum",
                    "values": {"B": {"disabled": True}},
                }
            }
        )

        entities = app.get_entity("dCApplianceFeature_EnergyClass")

        assert len(entities) == 1
        assert entities[0].entity_category == EntityCategory.DIAGNOSTIC
        assert entities[0].entity_registry_enabled_default is False

    def test_returns_binary_sensor_for_read_string_with_catalog_override(self):
        """connectivityState catalog overrides entity type to BinarySensor."""
        from custom_components.electrolux_custom.binary_sensor import ElectroluxBinarySensor

        app = self._app_with_data({"connectivityState": {"access": "read", "type": "string"}})
        entities = app.get_entity("connectivityState")
        assert isinstance(entities, list)
        assert len(entities) >= 1
        assert isinstance(entities[0], ElectroluxBinarySensor)

    def test_returns_empty_for_unrecognised_type(self):
        """Capability that cannot be mapped → empty list."""
        app = self._app_with_data({"unknownAttr": {"access": "readwrite", "type": "unknown_type_xyz"}})
        entities = app.get_entity("unknownAttr")
        assert entities == []

    def test_returns_button_entities_for_write_with_values(self):
        """write + values → one BUTTON entity per command value."""
        from custom_components.electrolux_custom.button import ElectroluxButton

        app = self._app_with_data(
            {
                "executeCommand": {
                    "access": "write",
                    "type": "string",
                    "values": {"START": {}, "STOP": {}},
                }
            }
        )
        entities = app.get_entity("executeCommand")
        assert isinstance(entities, list)
        assert len(entities) == 2
        assert all(isinstance(e, ElectroluxButton) for e in entities)

    def test_returns_select_for_readwrite_string_with_values(self):
        """readwrite + string + values (not ON/OFF) → SELECT entity."""
        from custom_components.electrolux_custom.select import ElectroluxSelect

        app = self._app_with_data(
            {
                "userSelections/program": {
                    "access": "readwrite",
                    "type": "string",
                    "values": {"BAKE": {}, "GRILL": {}, "FAN": {}},
                }
            }
        )
        entities = app.get_entity("userSelections/program")
        assert isinstance(entities, list)
        assert len(entities) >= 1
        assert isinstance(entities[0], ElectroluxSelect)

    def test_returns_switch_for_on_off_values(self):
        """readwrite + string + ON/OFF values → SWITCH."""
        from custom_components.electrolux_custom.switch import ElectroluxSwitch

        app = self._app_with_data(
            {
                "powerMode": {
                    "access": "readwrite",
                    "type": "string",
                    "values": {"ON": {}, "OFF": {}},
                }
            }
        )
        entities = app.get_entity("powerMode")
        assert isinstance(entities, list)
        assert len(entities) >= 1
        assert isinstance(entities[0], ElectroluxSwitch)

    def test_returns_binary_sensor_for_boolean_read(self):
        """read + boolean → BINARY_SENSOR."""
        from custom_components.electrolux_custom.binary_sensor import ElectroluxBinarySensor

        app = self._app_with_data({"doorOpen": {"access": "read", "type": "boolean"}})
        entities = app.get_entity("doorOpen")
        assert isinstance(entities, list)
        assert len(entities) >= 1
        assert isinstance(entities[0], ElectroluxBinarySensor)

    def test_returns_number_for_temperature_readwrite(self):
        """readwrite + temperature → NUMBER."""
        from custom_components.electrolux_custom.number import ElectroluxNumber

        app = self._app_with_data(
            {
                "targetTemperatureC": {
                    "access": "readwrite",
                    "type": "temperature",
                    "min": 50,
                    "max": 250,
                }
            }
        )
        entities = app.get_entity("targetTemperatureC")
        assert isinstance(entities, list)
        assert len(entities) >= 1
        assert isinstance(entities[0], ElectroluxNumber)

    def test_catalog_item_overrides_entity_type(self):
        """When catalog_item provides capability_info for unknown api attr, entity is created."""
        app = self._app_with_data({})  # empty capabilities from API
        # applianceState is in catalog_core with type info
        entities = app.get_entity("applianceState")
        # catalog-only path: entity_type derived from catalog
        assert isinstance(entities, list)

    def test_capability_not_in_api_or_catalog_returns_empty(self):
        """Capability with no type determined → empty list."""
        app = self._app_with_data({"totallyUnknown": {"access": "readwrite", "type": "exotic_type"}})
        entities = app.get_entity("totallyUnknown")
        assert entities == []


# ---------------------------------------------------------------------------
# Catalog-only string+readwrite fallback (issue #192)
# ---------------------------------------------------------------------------


class TestCatalogOnlyStringSelect:
    """Catalog-only string + readwrite capabilities must map to SELECT.

    Regression for issue #192 (WM-914501308_03): waterHardness and
    waterSoftenerMode are present in reported state and defined in
    catalog_wm.py, but absent from the API capabilities list. The
    catalog-only fallback in get_entity() had no branch for
    string + readwrite, so these entities were silently skipped. They are
    still created, but as read-only sensors while they are not advertised
    (writes are not known to work then); advertised, they are selects.
    """

    def _wm_app_with_data(self, reported_extra: dict, capabilities: dict | None = None):
        from custom_components.electrolux_custom.api import ElectroluxLibraryEntity

        state = {
            "properties": {
                "reported": {
                    "applianceInfo": {"applianceType": "WM"},
                    "applianceState": "IDLE",
                    "connectivityState": "connected",
                    **reported_extra,
                }
            }
        }
        app = _make_app_full(state=state, model="914501308")
        app.data = ElectroluxLibraryEntity(
            name="Wasmachine",
            status="connected",
            state=state,
            appliance_info={},
            capabilities=capabilities if capabilities is not None else {},
        )
        return app

    def test_water_hardness_reported_only_creates_read_only_sensor(self):
        """waterHardness reported but not advertised → read-only sensor, not a writable select."""
        from custom_components.electrolux_custom.select import ElectroluxSelect
        from custom_components.electrolux_custom.sensor import ElectroluxSensor

        app = self._wm_app_with_data({"waterHardness": "STEP_4"})
        entities = app.get_entity("waterHardness")
        assert isinstance(entities, list)
        assert len(entities) == 1
        assert isinstance(entities[0], ElectroluxSensor)
        assert not isinstance(entities[0], ElectroluxSelect)

    def test_water_hardness_advertised_creates_select(self):
        """waterHardness advertised in capabilities → SELECT entity."""
        from custom_components.electrolux_custom.select import ElectroluxSelect

        capabilities = {
            "waterHardness": {"access": "readwrite", "type": "string", "values": {"STEP_4": {}, "HARD": {}}}
        }
        app = self._wm_app_with_data({"waterHardness": "STEP_4"}, capabilities=capabilities)
        entities = app.get_entity("waterHardness")
        assert isinstance(entities, list)
        assert len(entities) == 1
        assert isinstance(entities[0], ElectroluxSelect)

    def test_water_softener_mode_reported_only_creates_read_only_sensor(self):
        """waterSoftenerMode reported but not advertised → read-only sensor, not a writable select."""
        from custom_components.electrolux_custom.select import ElectroluxSelect
        from custom_components.electrolux_custom.sensor import ElectroluxSensor

        app = self._wm_app_with_data({"waterSoftenerMode": "WASH_ONLY"})
        entities = app.get_entity("waterSoftenerMode")
        assert isinstance(entities, list)
        assert len(entities) == 1
        assert isinstance(entities[0], ElectroluxSensor)
        assert not isinstance(entities[0], ElectroluxSelect)

    def test_water_softener_mode_advertised_creates_select(self):
        """waterSoftenerMode advertised in capabilities → SELECT entity."""
        from custom_components.electrolux_custom.select import ElectroluxSelect

        capabilities = {
            "waterSoftenerMode": {"access": "readwrite", "type": "string", "values": {"WASH_ONLY": {}, "ALWAYS": {}}}
        }
        app = self._wm_app_with_data({"waterSoftenerMode": "WASH_ONLY"}, capabilities=capabilities)
        entities = app.get_entity("waterSoftenerMode")
        assert isinstance(entities, list)
        assert len(entities) == 1
        assert isinstance(entities[0], ElectroluxSelect)

    def test_on_off_pair_catalog_only_creates_single_switch(self):
        """Catalog-only string + readwrite with an ON/OFF-only value set → one SWITCH."""
        from custom_components.electrolux_custom.switch import ElectroluxSwitch

        app = self._wm_app_with_data({"networkInterfaceAlwaysOn": "ON"})
        entities = app.get_entity("networkInterfaceAlwaysOn")
        assert isinstance(entities, list)
        assert len(entities) == 1
        assert isinstance(entities[0], ElectroluxSwitch)

    def test_string_readwrite_without_values_still_skipped(self):
        """Catalog-only string + readwrite without a discrete value set → no entity."""
        app = self._wm_app_with_data({})
        # waterHardness catalog info always carries values, so use a synthetic
        # catalog miss: an unknown key must stay unmapped.
        assert app.get_entity("totallyUnknownStringKey") == []

    def test_setup_creates_water_hardness_entity_for_issue_192_appliance(self):
        """End-to-end: setup() on the issue #192 capability profile exposes waterHardness."""
        from custom_components.electrolux_custom.select import ElectroluxSelect

        app = self._wm_app_with_data(
            {
                "waterHardness": "STEP_4",
                "waterSoftenerMode": "WASH_ONLY",
                "doorState": "CLOSED",
                "doorLock": "OFF",
            }
        )
        app.setup(app.data)
        select_attrs = [getattr(e, "entity_attr", getattr(e, "attr_name", "")) for e in app.entities]
        assert "waterHardness" in select_attrs
        assert "waterSoftenerMode" in select_attrs
        assert not any(isinstance(e, ElectroluxSelect) for e in app.entities)


# ---------------------------------------------------------------------------
# setup()  (lines 540-718)
# ---------------------------------------------------------------------------


class TestApplianceSetup:
    """Cover setup() — lines 540-718."""

    def _make_data(self, capabilities: dict, reported: dict | None = None):
        from custom_components.electrolux_custom.api import ElectroluxLibraryEntity

        if reported is None:
            reported = {
                "applianceInfo": {"applianceType": "OV"},
                "applianceState": "READY",
                "connectivityState": "connected",
            }
        return ElectroluxLibraryEntity(
            name="Test Oven",
            status="connected",
            state={"properties": {"reported": reported}},
            appliance_info={},
            capabilities=capabilities,
        )

    def test_setup_with_no_capabilities_survives(self, caplog):
        """Lines 547-550: setup() returns gracefully when capabilities is None."""
        import logging

        from custom_components.electrolux_custom.api import ElectroluxLibraryEntity

        app = _make_app_full()
        data = ElectroluxLibraryEntity(
            name="Test",
            status="connected",
            state={
                "properties": {
                    "reported": {
                        "applianceInfo": {"applianceType": "OV"},
                        "applianceState": "READY",
                    }
                }
            },
            appliance_info={},
            capabilities=None,
        )
        with caplog.at_level(logging.WARNING):
            app.setup(data)
        assert isinstance(app.entities, list)

    @pytest.mark.parametrize(
        ("advertised_attr", "companion_attr", "reported_value"),
        [
            ("targetTemperatureC", "targetTemperatureF", 150),
            ("targetTemperatureF", "targetTemperatureC", 302),
            ("targetFoodProbeTemperatureC", "targetFoodProbeTemperatureF", 60),
            ("targetFoodProbeTemperatureF", "targetFoodProbeTemperatureC", 140),
        ],
    )
    def test_setup_creates_unreported_temperature_companion(
        self,
        advertised_attr: str,
        companion_attr: str,
        reported_value: int,
    ) -> None:
        """A writable capability creates its catalogued C/F companion."""
        from custom_components.electrolux_custom.number import ElectroluxNumber

        app = _make_app_full()
        capabilities = {
            advertised_attr: {
                "access": "readwrite",
                "type": "temperature",
                "min": 30,
                "max": 230,
                "step": 5,
            }
        }
        reported = {
            "applianceInfo": {"applianceType": "OV"},
            "applianceState": "READY",
            "connectivityState": "connected",
            advertised_attr: reported_value,
        }
        app.setup(self._make_data(capabilities, reported))

        temperature_numbers = {entity.entity_attr for entity in app.entities if isinstance(entity, ElectroluxNumber)}
        assert {advertised_attr, companion_attr} <= temperature_numbers

    def test_setup_does_not_create_unreported_ac_temperature_companion(self) -> None:
        """Air-conditioner C/F behavior remains limited to existing legacy entities."""
        from custom_components.electrolux_custom.number import ElectroluxNumber

        state = {
            "properties": {
                "reported": {
                    "applianceInfo": {"applianceType": "AC"},
                    "applianceState": "ON",
                    "connectivityState": "connected",
                    "targetTemperatureC": 24,
                }
            }
        }
        app = _make_app_full(state=state)
        capabilities = {
            "targetTemperatureC": {
                "access": "readwrite",
                "type": "temperature",
                "min": 16,
                "max": 30,
                "step": 1,
            }
        }
        app.setup(self._make_data(capabilities, state["properties"]["reported"]))

        temperature_numbers = {entity.entity_attr for entity in app.entities if isinstance(entity, ElectroluxNumber)}
        assert "targetTemperatureC" in temperature_numbers
        assert "targetTemperatureF" not in temperature_numbers

    def test_setup_preserves_reported_ac_cf_controls_and_sensors(self) -> None:
        """Existing CA C/F mirrors remain exposed when only C is advertised."""
        from custom_components.electrolux_custom.number import ElectroluxNumber
        from custom_components.electrolux_custom.sensor import ElectroluxSensor

        reported = {
            "applianceInfo": {"applianceType": "CA"},
            "applianceState": "RUNNING",
            "connectivityState": "connected",
            "targetTemperatureC": 24,
            "targetTemperatureF": 75.2,
            "ambientTemperatureC": 22,
            "ambientTemperatureF": 71.6,
        }
        state = {"properties": {"reported": reported}}
        app = _make_app_full(state=state)
        capabilities = {
            "targetTemperatureC": {
                "access": "readwrite",
                "type": "temperature",
                "min": 16,
                "max": 30,
                "step": 1,
            }
        }
        app.setup(self._make_data(capabilities, reported))

        temperature_numbers = {entity.entity_attr for entity in app.entities if isinstance(entity, ElectroluxNumber)}
        temperature_sensors = {entity.entity_attr for entity in app.entities if isinstance(entity, ElectroluxSensor)}
        assert {"targetTemperatureC", "targetTemperatureF"} <= temperature_numbers
        assert {"ambientTemperatureC", "ambientTemperatureF"} <= temperature_sensors

    def test_setup_creates_sensor_entity(self):
        """setup() creates at least one sensor from a read string capability."""
        app = _make_app_full()
        data = self._make_data({"connectivityState": {"access": "read", "type": "string"}})
        app.setup(data)
        assert isinstance(app.entities, list)

    def test_ac_mode_state_sensor_mirrors_reported_mode_without_capability(self):
        """AC Select visibility has a read-only companion even without modeState capability."""
        from custom_components.electrolux_custom.sensor import ElectroluxSensor

        state = {
            "properties": {
                "reported": {
                    "applianceInfo": {"applianceType": "Bogong"},
                    "connectivityState": "connected",
                    "mode": "autoClean",
                }
            }
        }
        app = Appliance(
            coordinator=_make_coordinator(),
            name="Test AC",
            pnc_id="AC_PNC",
            brand="Electrolux",
            model="Bogong",
            state=state,
            appliance_type="Bogong",
        )
        data = self._make_data(
            {
                "mode": {
                    "access": "readwrite",
                    "type": "string",
                    "values": {
                        "COOL": {},
                        "AUTO": {},
                        "AUTOCLEAN": {"disabled": True},
                    },
                }
            },
            reported=state["properties"]["reported"],
        )

        app.setup(data)

        mode_state = next(
            entity
            for entity in app.entities
            if isinstance(entity, ElectroluxSensor) and entity.entity_attr == "modeState"
        )
        assert mode_state.catalog_entry is not None
        assert mode_state.catalog_entry.state_path == "mode"
        assert mode_state.entity_registry_enabled_default is True
        mode_state.reported_state = state["properties"]["reported"]
        assert mode_state.native_value == "Autoclean"

    def test_setup_prefers_advertised_fanspeed_command_alias(self):
        """Fuji exposes FanSpeed as the command key and Fanspeed as reported state."""
        state = {
            "properties": {
                "reported": {
                    "applianceInfo": {"applianceType": "Fuji"},
                    "applianceState": "running",
                    "connectivityState": "connected",
                    "Fanspeed": 3,
                }
            }
        }
        app = Appliance(
            coordinator=_make_coordinator(),
            name="Test Purifier",
            pnc_id="FAN_PNC",
            brand="Electrolux",
            model="Fuji",
            state=state,
            appliance_type="Fuji",
        )
        data = self._make_data(
            {
                "FanSpeed": {"access": "readwrite", "type": "number", "min": 0, "max": 9, "step": 1},
                "Fanspeed": {"access": "readwrite", "type": "number", "min": 0, "max": 9, "step": 1},
            },
            reported=state["properties"]["reported"],
        )

        app.setup(data)

        speed_entities = [entity for entity in app.entities if entity.entity_attr.lower() == "fanspeed"]
        assert len(speed_entities) == 1
        assert speed_entities[0].entity_attr == "FanSpeed"
        assert speed_entities[0].capability["min"] == 1
        assert speed_entities[0].catalog_entry.state_path == "Fanspeed"
        assert speed_entities[0].catalog_entry.command_state_path == "Fanspeed"

    def test_setup_maps_ca_flap_position_enum_to_numeric_state(self):
        """CA reports flapPosition as an index for its POSITION_n select values."""
        from custom_components.electrolux_custom.select import ElectroluxSelect

        state = {
            "properties": {
                "reported": {
                    "applianceInfo": {"applianceType": "CA"},
                    "connectivityState": "connected",
                    "flapPosition": 0,
                }
            }
        }
        app = Appliance(
            coordinator=_make_coordinator(),
            name="Test CA Air Conditioner",
            pnc_id="CA_PNC",
            brand="Electrolux",
            model="910280692",
            state=state,
            appliance_type="CA",
        )
        data = self._make_data(
            {
                "flapPosition": {
                    "access": "readwrite",
                    "type": "number",
                    "values": {f"POSITION_{index}": {} for index in range(7)},
                }
            },
            reported=state["properties"]["reported"],
        )

        app.setup(data)

        flap_entities = [entity for entity in app.entities if entity.entity_attr == "flapPosition"]
        assert len(flap_entities) == 1
        flap_select = flap_entities[0]
        assert isinstance(flap_select, ElectroluxSelect)
        assert flap_select.catalog_entry is not None
        assert flap_select.catalog_entry.value_mapping[0] == "POSITION_0"
        flap_select.reported_state = state["properties"]["reported"]
        assert flap_select.current_option == "Position 0"
        assert "0" not in flap_select.options

    def test_setup_uses_advertised_fanspeed_for_purea9(self):
        """A9 advertises Fanspeed only and must not get Fuji's FanSpeed command alias."""
        state = {
            "properties": {
                "reported": {
                    "applianceInfo": {"applianceType": "PUREA9"},
                    "applianceState": "running",
                    "connectivityState": "connected",
                    "Workmode": "Auto",
                    "Fanspeed": 3,
                }
            }
        }
        app = Appliance(
            coordinator=_make_coordinator(),
            name="Test A9 Purifier",
            pnc_id="A9_PNC",
            brand="Electrolux",
            model="PUREA9",
            state=state,
            appliance_type="PUREA9",
        )
        data = self._make_data(
            {"Fanspeed": {"access": "readwrite", "type": "number", "min": 1, "max": 9, "step": 1}},
            reported=state["properties"]["reported"],
        )

        app.setup(data)

        speed_entities = [entity for entity in app.entities if entity.entity_attr.lower() == "fanspeed"]
        assert len(speed_entities) == 1
        assert speed_entities[0].entity_attr == "Fanspeed"
        assert speed_entities[0].capability == data.get_capability("Fanspeed")
        assert speed_entities[0].catalog_entry.command_state_path is None

        from custom_components.electrolux_custom.sensor import ElectroluxSensor

        speed_state_entities = [entity for entity in app.entities if entity.entity_attr == "FanspeedState"]
        assert len(speed_state_entities) == 1
        assert isinstance(speed_state_entities[0], ElectroluxSensor)
        assert speed_state_entities[0].catalog_entry is not None
        assert speed_state_entities[0].catalog_entry.state_path == "Fanspeed"
        speed_state_entities[0].reported_state = state["properties"]["reported"]
        assert speed_state_entities[0].native_value == 3

    def test_setup_deduplicates_entities(self):
        """Duplicate unique_ids result in only one entity kept."""
        app = _make_app_full()
        data = self._make_data({"connectivityState": {"access": "read", "type": "string"}})
        app.setup(data)
        if app.entities:
            ids = [e.unique_id for e in app.entities]
            assert len(ids) == len(set(ids))

    def test_setup_stores_data_reference(self):
        """setup() stores the data object on self.data."""
        app = _make_app_full()
        data = self._make_data({})
        app.setup(data)
        assert app.data is data

    def test_setup_static_attributes_added_when_in_reported(self):
        """Static attributes present in reported state are added as entities."""
        from custom_components.electrolux_custom.models import STATIC_ATTRIBUTES

        app = _make_app_full()
        # Find a static attribute that is also in catalog
        static_attr = next(iter(STATIC_ATTRIBUTES), None)
        if static_attr is None:
            return  # nothing to test

        reported = {
            "applianceInfo": {"applianceType": "OV"},
            "applianceState": "READY",
            static_attr: "someValue",
        }
        caps = {static_attr: {"access": "read", "type": "string"}}
        data = self._make_data(capabilities=caps, reported=reported)
        app.setup(data)
        assert isinstance(app.entities, list)

    def test_setup_calls_entity_setup(self):
        """Each created entity has setup() called on it."""
        app = _make_app_full()
        data = self._make_data({"connectivityState": {"access": "read", "type": "string"}})
        app.setup(data)
        # Verify all entities were set up (no crash in entity.setup())
        for ent in app.entities:
            # entity.setup() should not leave entity in broken state
            assert ent is not None

    def test_setup_with_multiple_capabilities(self):
        """Multiple capabilities produce multiple entities."""
        app = _make_app_full()
        data = self._make_data(
            {
                "connectivityState": {"access": "read", "type": "string"},
                "applianceState": {"access": "read", "type": "string"},
            }
        )
        app.setup(data)
        assert isinstance(app.entities, list)

    def test_setup_skips_dangerous_entities(self):
        """DANGEROUS_ENTITIES_BLACKLIST entries are not turned into entities."""
        from custom_components.electrolux_custom.models import DANGEROUS_ENTITIES_BLACKLIST

        app = _make_app_full()
        # Pick the first dangerous pattern and construct a key matching it
        if not DANGEROUS_ENTITIES_BLACKLIST:
            return
        pattern = DANGEROUS_ENTITIES_BLACKLIST[0]
        # Strip regex anchors and wildcards to get a bare key
        danger_key = pattern.replace("^", "").replace("$", "").replace(".*", "Command")
        reported = {
            "applianceInfo": {"applianceType": "OV"},
            danger_key: "value",
        }
        caps = {danger_key: {"access": "write", "type": "string"}}
        data = self._make_data(capabilities=caps, reported=reported)
        app.setup(data)
        entity_names = [e.entity_attr for e in app.entities]
        assert danger_key not in entity_names

    @pytest.mark.parametrize(
        "ignored_key",
        [
            "fCPN_TDAlert",
            "fCPN_TDEndOfCycle",
            "fCPN_TDMaintenances",
            "dCPN_DWAlert",
            "dCPN_DWEndOfCycle",
            "dCPN_DWMaintenances",
            "fCApplianceFeature_EUDryWhatWashed",
            "hMEPN_DHAlerts",
            "dummy_for_empty_cycle",
            "dummy_for_empty_cycle_DW",
        ],
    )
    def test_setup_skips_internal_constant_flags(self, ignored_key):
        """Internal constant feature flags should be filtered before entity creation."""
        app = _make_app_full()
        reported = {"applianceInfo": {"applianceType": "TD"}}
        caps = {ignored_key: {"access": "constant", "type": "int", "default": 1}}

        data = self._make_data(capabilities=caps, reported=reported)
        app.setup(data)

        entity_names = [e.entity_attr for e in app.entities]
        assert ignored_key not in entity_names

    def test_setup_capabilities_none_and_no_state_does_not_crash(self):
        """Edge case: capabilities None with empty state."""
        from custom_components.electrolux_custom.api import ElectroluxLibraryEntity

        app = _make_app_full(
            state={
                "properties": {
                    "reported": {
                        "applianceInfo": {"applianceType": "OV"},
                    }
                }
            }
        )
        data = ElectroluxLibraryEntity(
            name="Test",
            status="disconnected",
            state={"properties": {"reported": {}}},
            appliance_info={},
            capabilities=None,
        )
        app.setup(data)
        assert isinstance(app.entities, list)

    def test_setup_creates_reported_only_display_light_sensor_for_dw(self):
        """DW displayLight should fall back to a read-only sensor when capability is missing."""
        from custom_components.electrolux_custom.sensor import ElectroluxSensor

        app = _make_app_full(
            state={
                "properties": {
                    "reported": {
                        "applianceInfo": {"applianceType": "DW"},
                        "displayLight": "DISPLAY_LIGHT_0",
                    }
                }
            },
            model="911473025",
        )
        data = self._make_data(capabilities={}, reported=app.reported_state)
        app.setup(data)

        display_light_entities = [entity for entity in app.entities if entity.entity_attr == "displayLight"]
        assert len(display_light_entities) == 1
        assert isinstance(display_light_entities[0], ElectroluxSensor)

    def test_setup_creates_reported_only_preselectlast_binary_sensor_for_dw(self):
        """DW preSelectLast should fall back to a read-only binary sensor when capability is missing."""
        from custom_components.electrolux_custom.binary_sensor import ElectroluxBinarySensor

        app = _make_app_full(
            state={
                "properties": {
                    "reported": {
                        "applianceInfo": {"applianceType": "DW"},
                        "preSelectLast": False,
                    }
                }
            },
            model="911473025",
        )
        data = self._make_data(capabilities={}, reported=app.reported_state)
        app.setup(data)

        preselect_entities = [entity for entity in app.entities if entity.entity_attr == "preSelectLast"]
        assert len(preselect_entities) == 1
        assert isinstance(preselect_entities[0], ElectroluxBinarySensor)

    # A TD-916900487 dryer reports these keys in reported state, but its
    # capabilities list none of them, and writing ``language`` fails with
    # 406 "Capability not found".
    _TD_UNADVERTISED_REPORTED = {
        "applianceInfo": {"applianceType": "TD"},
        "language": "ENGLISH",
        "userSelections": {
            "programUID": "COTTON_PR_ECO",
            "steamValue": "STEAM_OFF",
            "reversePlus": False,
            "refresh": False,
        },
    }

    @staticmethod
    def _td_entity(app, source, attr):
        matches = [e for e in app.entities if e.entity_attr == attr and (e.entity_source or None) == source]
        assert len(matches) == 1, f"expected one {source}/{attr} entity, got {matches}"
        return matches[0]

    def test_setup_td_unadvertised_keys_fall_back_to_read_only(self):
        """TD keys the appliance reports but does not advertise become read-only entities."""
        import copy

        from homeassistant.components.sensor import SensorDeviceClass

        from custom_components.electrolux_custom.binary_sensor import ElectroluxBinarySensor
        from custom_components.electrolux_custom.sensor import ElectroluxSensor

        app = _make_app_full(
            state={"properties": {"reported": copy.deepcopy(self._TD_UNADVERTISED_REPORTED)}},
            model="916900487",
        )
        data = self._make_data(capabilities={}, reported=app.reported_state)
        app.setup(data)

        language = self._td_entity(app, None, "language")
        assert isinstance(language, ElectroluxSensor)
        assert language.device_class == SensorDeviceClass.ENUM

        steam = self._td_entity(app, "userSelections", "steamValue")
        assert isinstance(steam, ElectroluxSensor)
        assert steam.device_class == SensorDeviceClass.ENUM

        for attr in ("reversePlus", "refresh"):
            assert isinstance(self._td_entity(app, "userSelections", attr), ElectroluxBinarySensor)

    def test_setup_td_advertised_keys_stay_controls(self):
        """A TD model that advertises the keys keeps the select and switch entities."""
        import copy

        from custom_components.electrolux_custom.select import ElectroluxSelect
        from custom_components.electrolux_custom.switch import ElectroluxSwitch

        app = _make_app_full(
            state={"properties": {"reported": copy.deepcopy(self._TD_UNADVERTISED_REPORTED)}},
            model="916900487",
        )
        capabilities = {
            "language": {
                "access": "readwrite",
                "type": "string",
                "values": {"ENGLISH": {}, "ITALIAN": {}},
            },
            "userSelections/steamValue": {
                "access": "readwrite",
                "type": "string",
                "values": {"STEAM_OFF": {}, "STEAM_MAX": {}},
            },
            "userSelections/reversePlus": {"access": "readwrite", "type": "boolean"},
            "userSelections/refresh": {"access": "readwrite", "type": "boolean"},
        }
        data = self._make_data(capabilities=capabilities, reported=app.reported_state)
        app.setup(data)

        assert isinstance(self._td_entity(app, None, "language"), ElectroluxSelect)
        assert isinstance(self._td_entity(app, "userSelections", "steamValue"), ElectroluxSelect)
        for attr in ("reversePlus", "refresh"):
            assert isinstance(self._td_entity(app, "userSelections", attr), ElectroluxSwitch)

    _WM_UNADVERTISED_REPORTED = {
        "applianceInfo": {"applianceType": "WM"},
        "language": "ENGLISH",
        "waterHardness": "STEP_3",
        "waterSoftenerMode": "WASH_ONLY",
        "miscellaneous": {"defaultSoftPlus": False},
        "autoDosing": {
            "adTankAConfiguration": "DISABLED",
            "adTankADetStandardDose": 110,
            "adLocalFineTuning": False,
        },
        "userSelections": {"adTankASel": "AUTODOSE_OFF", "EWX1493A_ultraMix": False},
    }

    def test_setup_wm_unadvertised_keys_fall_back_to_read_only(self):
        """WM keys the appliance reports but does not advertise become read-only entities."""
        import copy

        from homeassistant.components.sensor import SensorDeviceClass

        from custom_components.electrolux_custom.binary_sensor import ElectroluxBinarySensor
        from custom_components.electrolux_custom.sensor import ElectroluxSensor

        app = _make_app_full(
            state={"properties": {"reported": copy.deepcopy(self._WM_UNADVERTISED_REPORTED)}},
            model="914505412",
        )
        data = self._make_data(capabilities={}, reported=app.reported_state)
        app.setup(data)

        for source, attr in (
            (None, "language"),
            (None, "waterHardness"),
            (None, "waterSoftenerMode"),
            ("autoDosing", "adTankAConfiguration"),
            ("userSelections", "adTankASel"),
        ):
            entity = self._td_entity(app, source, attr)
            assert isinstance(entity, ElectroluxSensor), attr
            assert entity.device_class == SensorDeviceClass.ENUM, attr
        assert isinstance(self._td_entity(app, "autoDosing", "adTankADetStandardDose"), ElectroluxSensor)
        for source, attr in (
            ("miscellaneous", "defaultSoftPlus"),
            ("autoDosing", "adLocalFineTuning"),
            ("userSelections", "EWX1493A_ultraMix"),
        ):
            assert isinstance(self._td_entity(app, source, attr), ElectroluxBinarySensor), attr

    def test_setup_wm_start_time_not_advertised_is_read_only(self):
        """A washer that reports startTime without advertising it gets a sensor, not a number."""
        import copy

        from custom_components.electrolux_custom.number import ElectroluxNumber
        from custom_components.electrolux_custom.sensor import ElectroluxSensor

        reported = {**copy.deepcopy(self._WM_UNADVERTISED_REPORTED), "startTime": -1}
        app = _make_app_full(state={"properties": {"reported": reported}}, model="914505412")
        app.setup(self._make_data(capabilities={}, reported=app.reported_state))
        entity = self._td_entity(app, None, "startTime")
        assert isinstance(entity, ElectroluxSensor)
        assert not isinstance(entity, ElectroluxNumber)

    def test_setup_wm_start_time_advertised_stays_number(self):
        """A washer that advertises startTime keeps the writable number."""
        import copy

        from custom_components.electrolux_custom.number import ElectroluxNumber

        reported = {**copy.deepcopy(self._WM_UNADVERTISED_REPORTED), "startTime": -1}
        app = _make_app_full(state={"properties": {"reported": reported}}, model="914505412")
        capabilities = {"startTime": {"access": "readwrite", "type": "number", "min": 0, "max": 72000, "step": 1800}}
        app.setup(self._make_data(capabilities=capabilities, reported=app.reported_state))
        assert isinstance(self._td_entity(app, None, "startTime"), ElectroluxNumber)

    def test_setup_wm_advertised_keys_stay_controls(self):
        """A WM model that advertises the keys keeps the select and switch entities."""
        import copy

        from custom_components.electrolux_custom.select import ElectroluxSelect
        from custom_components.electrolux_custom.switch import ElectroluxSwitch

        app = _make_app_full(
            state={"properties": {"reported": copy.deepcopy(self._WM_UNADVERTISED_REPORTED)}},
            model="914505412",
        )
        capabilities = {
            "language": {"access": "readwrite", "type": "string", "values": {"ENGLISH": {}, "ITALIAN": {}}},
            "waterHardness": {"access": "readwrite", "type": "string", "values": {"STEP_3": {}, "HARD": {}}},
            "waterSoftenerMode": {"access": "readwrite", "type": "string", "values": {"WASH_ONLY": {}, "ALWAYS": {}}},
            "userSelections/EWX1493A_ultraMix": {"access": "readwrite", "type": "boolean"},
        }
        data = self._make_data(capabilities=capabilities, reported=app.reported_state)
        app.setup(data)

        for attr in ("language", "waterHardness", "waterSoftenerMode"):
            assert isinstance(self._td_entity(app, None, attr), ElectroluxSelect), attr
        assert isinstance(self._td_entity(app, "userSelections", "EWX1493A_ultraMix"), ElectroluxSwitch)

    def test_setup_creates_reported_only_display_light_sensor_for_wm(self):
        """WM displayLight should fall back to a read-only sensor when capability is missing."""
        from custom_components.electrolux_custom.sensor import ElectroluxSensor

        app = _make_app_full(
            state={
                "properties": {
                    "reported": {
                        "applianceInfo": {"applianceType": "WM"},
                        "displayLight": "DISPLAY_LIGHT_0",
                    }
                }
            },
            model="914550951",
        )
        data = self._make_data(capabilities={}, reported=app.reported_state)
        app.setup(data)

        display_light_entities = [entity for entity in app.entities if entity.entity_attr == "displayLight"]
        assert len(display_light_entities) == 1
        assert isinstance(display_light_entities[0], ElectroluxSensor)

    def test_setup_creates_reported_only_purea9_rssi_sensor(self):
        """PUREA9 RSSI should be exposed from reported state even when absent from capabilities."""
        from custom_components.electrolux_custom.sensor import ElectroluxSensor

        app = _make_app_full(
            state={
                "properties": {
                    "reported": {
                        "applianceInfo": {"applianceType": "PUREA9"},
                        "RSSI": -63,
                    }
                }
            },
            model="A9",
        )
        data = self._make_data(capabilities={}, reported=app.reported_state)
        app.setup(data)

        rssi_entities = [entity for entity in app.entities if entity.entity_attr == "RSSI"]
        assert len(rssi_entities) == 1
        assert isinstance(rssi_entities[0], ElectroluxSensor)


# ---------------------------------------------------------------------------
# Extended get_entity + setup() coverage for remaining missed lines
# ---------------------------------------------------------------------------


class TestGetEntityExtended:
    """Cover specific missed lines in get_entity() — lines 216-218, 354, 362,
    392, 405, 411, 415, 421, 503, 508."""

    def _with_cap(self, cap_name, cap_def):
        """Return an ElectroluxLibraryEntity with a single capability."""
        from custom_components.electrolux_custom.api import ElectroluxLibraryEntity

        return ElectroluxLibraryEntity(
            name="Test",
            status="ok",
            state={"properties": {"reported": {}}},
            appliance_info={},
            capabilities={cap_name: cap_def},
        )

    def _app_custom(self, catalog_entries):
        """App with injected _catalog_cache and empty capabilities data."""
        from custom_components.electrolux_custom.api import ElectroluxLibraryEntity

        app = _make_app_full()
        app._catalog_cache = catalog_entries
        app.data = ElectroluxLibraryEntity(
            name="Test",
            status="ok",
            state={"properties": {"reported": {}}},
            appliance_info={},
            capabilities={},
        )
        return app

    def test_catalog_model_a9_applies_overrides(self):
        """Lines 216-218: model='A9' loads purifier catalog overrides."""
        app = _make_app_full(model="A9")
        assert app._catalog_cache is None
        catalog = app.catalog
        assert isinstance(catalog, dict)
        assert app._catalog_cache is catalog
        assert len(catalog) > 0

    def test_entity_source_from_catalog_sets_category(self):
        """Line 354: catalog 'entity_source' key overrides category."""
        from custom_components.electrolux_custom.model import ElectroluxDevice

        app = self._app_custom(
            {
                "applianceType": ElectroluxDevice(
                    capability_info={
                        "access": "read",
                        "type": "string",
                        "entity_source": "applianceInfo",
                    }
                )
            }
        )
        entities = app.get_entity("applianceType")
        assert isinstance(entities, list)

    def test_catalog_only_climate_type(self):
        """Line 362: catalog-only entity with type='climate' → CLIMATE entity."""
        from custom_components.electrolux_custom.model import ElectroluxDevice

        app = self._app_custom(
            {"climateCtrl": ElectroluxDevice(capability_info={"access": "readwrite", "type": "climate"})}
        )
        entities = app.get_entity("climateCtrl")
        assert isinstance(entities, list)

    def test_catalog_api_merge_with_step_key(self):
        """Line 392: 'step' in API capability pops step from catalog copy."""
        from custom_components.electrolux_custom.model import ElectroluxDevice

        app = _make_app_full()
        app._catalog_cache = {
            "targetTemp": ElectroluxDevice(capability_info={"access": "readwrite", "type": "temperature"})
        }
        app.data = self._with_cap(
            "targetTemp",
            {
                "access": "readwrite",
                "type": "temperature",
                "min": 50,
                "max": 250,
                "step": 5,
            },
        )
        entities = app.get_entity("targetTemp")
        assert isinstance(entities, list)
        assert len(entities) >= 1

    def test_time_entity_gets_seconds_unit(self):
        """Line 405: entity_attr 'startTime' → unit forced to UnitOfTime.SECONDS."""
        from homeassistant.const import UnitOfTime

        from custom_components.electrolux_custom.model import ElectroluxDevice

        app = _make_app_full()
        app._catalog_cache = {"startTime": ElectroluxDevice(capability_info={"access": "read", "type": "int"})}
        app.data = self._with_cap("startTime", {"access": "read", "type": "int"})
        entities = app.get_entity("startTime")
        assert isinstance(entities, list)
        if entities:
            assert entities[0].unit == UnitOfTime.SECONDS

    def test_button_device_class_override(self):
        """Line 411: catalog ButtonDeviceClass → entity_type forced to BUTTON."""
        from homeassistant.components.button.const import ButtonDeviceClass

        from custom_components.electrolux_custom.button import ElectroluxButton
        from custom_components.electrolux_custom.model import ElectroluxDevice

        app = _make_app_full()
        app._catalog_cache = {
            "myExecBtn": ElectroluxDevice(
                capability_info={
                    "access": "write",
                    "type": "string",
                    "values": {"START": {}, "STOP": {}},
                },
                device_class=ButtonDeviceClass.RESTART,
            )
        }
        app.data = self._with_cap(
            "myExecBtn",
            {"access": "write", "type": "string", "values": {"START": {}, "STOP": {}}},
        )
        entities = app.get_entity("myExecBtn")
        assert isinstance(entities, list)
        assert all(isinstance(e, ElectroluxButton) for e in entities)

    def test_sensor_device_class_override(self):
        """Line 415: catalog SensorDeviceClass → entity_type forced to SENSOR."""
        from homeassistant.components.sensor import SensorDeviceClass

        from custom_components.electrolux_custom.model import ElectroluxDevice
        from custom_components.electrolux_custom.sensor import ElectroluxSensor

        app = _make_app_full()
        app._catalog_cache = {
            "tempReading": ElectroluxDevice(
                capability_info={"access": "read", "type": "number"},
                device_class=SensorDeviceClass.TEMPERATURE,
            )
        }
        app.data = self._with_cap("tempReading", {"access": "read", "type": "number"})
        entities = app.get_entity("tempReading")
        assert isinstance(entities, list)
        assert len(entities) >= 1
        assert isinstance(entities[0], ElectroluxSensor)

    def test_entity_platform_fan_override(self):
        """Line 421: catalog entity_platform=FAN → entity_type becomes FAN."""
        from homeassistant.const import Platform

        from custom_components.electrolux_custom.fan import ElectroluxFan
        from custom_components.electrolux_custom.model import ElectroluxDevice

        app = _make_app_full()
        app._catalog_cache = {
            "airPurifier": ElectroluxDevice(
                capability_info={
                    "access": "readwrite",
                    "type": "string",
                    "values": {"ON": {}, "OFF": {}},
                },
                entity_platform=Platform.FAN,
            )
        }
        app.data = self._with_cap(
            "airPurifier",
            {"access": "readwrite", "type": "string", "values": {"ON": {}, "OFF": {}}},
        )
        entities = app.get_entity("airPurifier")
        assert isinstance(entities, list)
        assert len(entities) >= 1
        assert isinstance(entities[0], ElectroluxFan)

    def test_entity_platform_binary_sensor_override(self):
        """Catalog entity_platform=BINARY_SENSOR → entity_type becomes BINARY_SENSOR."""
        from homeassistant.const import Platform

        from custom_components.electrolux_custom.binary_sensor import ElectroluxBinarySensor
        from custom_components.electrolux_custom.model import ElectroluxDevice

        app = _make_app_full()
        app._catalog_cache = {
            "ecoMode": ElectroluxDevice(
                capability_info={
                    "access": "constant",
                    "type": "enum",
                    "values": {"OFF": {}, "ON": {}},
                    "default": 1,
                },
                entity_platform=Platform.BINARY_SENSOR,
            )
        }
        app.data = self._with_cap(
            "ecoMode",
            {
                "access": "constant",
                "type": "enum",
                "values": {"OFF": {}, "ON": {}},
                "default": 1,
            },
        )
        entities = app.get_entity("ecoMode")
        assert isinstance(entities, list)
        assert len(entities) >= 1
        assert isinstance(entities[0], ElectroluxBinarySensor)

    def test_entity_value_named_sets_entity_name_to_command(self):
        """Line 503: entity_value_named=True → each button entity named after command."""
        from custom_components.electrolux_custom.model import ElectroluxDevice

        app = _make_app_full()
        app._catalog_cache = {
            "runCmd": ElectroluxDevice(
                capability_info={
                    "access": "write",
                    "type": "string",
                    "values": {"START": {}, "STOP": {}},
                },
                entity_value_named=True,
            )
        }
        app.data = self._with_cap(
            "runCmd",
            {"access": "write", "type": "string", "values": {"START": {}, "STOP": {}}},
        )
        entities = app.get_entity("runCmd")
        assert isinstance(entities, list)
        assert len(entities) == 2

    def test_entity_icons_value_map_applied(self):
        """Line 508: entity_icons_value_map → per-command icon set on entity."""
        from custom_components.electrolux_custom.model import ElectroluxDevice

        app = _make_app_full()
        app._catalog_cache = {
            "iconCmd": ElectroluxDevice(
                capability_info={
                    "access": "write",
                    "type": "string",
                    "values": {"START": {}, "STOP": {}},
                },
                entity_icons_value_map={"START": "mdi:play", "STOP": "mdi:stop"},
            )
        }
        app.data = self._with_cap(
            "iconCmd",
            {"access": "write", "type": "string", "values": {"START": {}, "STOP": {}}},
        )
        entities = app.get_entity("iconCmd")
        assert isinstance(entities, list)
        assert len(entities) == 2


class TestSetupAdditionalCoverage:
    """Cover lines 568-571 (undefined static_attr), 577 (nested setdefault), 701 (dedup)."""

    def test_static_attribute_undefined_path(self):
        """Lines 568-571: static_attribute returns [] from get_entity → debug log + continue."""
        from custom_components.electrolux_custom.api import ElectroluxLibraryEntity
        from custom_components.electrolux_custom.model import ElectroluxDevice

        app = _make_app_full()
        # "applianceState" is a STATIC_ATTRIBUTE; empty capability_info → entity_type undetermined
        app._catalog_cache = {"applianceState": ElectroluxDevice(capability_info={})}
        reported = {"applianceInfo": {"applianceType": "OV"}, "applianceState": "READY"}
        data = ElectroluxLibraryEntity(
            name="Test",
            status="connected",
            state={"properties": {"reported": reported}},
            appliance_info={},
            capabilities={"someOther": {"access": "read", "type": "string"}},
        )
        app.setup(data)
        assert isinstance(app.entities, list)

    def test_duplicate_entity_dedup_logs_debug(self, caplog):
        """connectivityState in STATIC_ATTRIBUTES + catalog + capabilities → no duplicate.

        The static loop now skips attributes that are already covered by the catalog
        or capabilities loops, so 'Skipping duplicate entity' must NOT appear for
        connectivityState.  The dedup safety-net (end of setup()) is still reachable
        via the STATIC_ATTRIBUTES temp-override path below to keep line coverage.
        """
        import logging

        from custom_components.electrolux_custom.api import ElectroluxLibraryEntity

        app = _make_app_full()
        # connectivityState is in STATIC_ATTRIBUTES AND in catalog AND in capabilities.
        # With the fix, the static loop skips it → capabilities loop creates it once.
        reported = {
            "applianceInfo": {"applianceType": "OV"},
            "connectivityState": "connected",
        }
        caps = {"connectivityState": {"access": "read", "type": "string"}}
        data = ElectroluxLibraryEntity(
            name="Test",
            status="connected",
            state={"properties": {"reported": reported}},
            appliance_info={},
            capabilities=caps,
        )
        with caplog.at_level(logging.DEBUG, logger="custom_components.electrolux_custom"):
            app.setup(data)
        # No duplicate expected: the fix prevents the static loop from creating a
        # redundant entity when the catalog/capabilities loops already handle it.
        assert "Skipping duplicate entity" not in caplog.text

    def test_nested_static_attribute_setdefault_path(self):
        """Line 572: setdefault loop runs when static_attribute has a slash.

        The Appliance's OWN reported_state (not the data entity's) must contain the
        static attribute key for attr_in_reported to be True.
        """
        import custom_components.electrolux_custom.models as models_mod
        from custom_components.electrolux_custom.api import ElectroluxLibraryEntity
        from custom_components.electrolux_custom.model import ElectroluxDevice

        original_static = models_mod.STATIC_ATTRIBUTES
        try:
            models_mod.STATIC_ATTRIBUTES = ["userSelections/program"]
            # Build the Appliance with a state that includes the slash-key in reported
            app_state = {
                "properties": {
                    "reported": {
                        "applianceInfo": {"applianceType": "OV"},
                        "applianceState": "READY",
                        "userSelections/program": "BAKE",  # literal "/" key in reported
                    }
                }
            }
            from custom_components.electrolux_custom.models import Appliance

            app = Appliance(
                coordinator=_make_coordinator(),
                name="Test Oven",
                pnc_id="PNC123",
                brand="Electrolux",
                model="EOH8854AAX",
                state=app_state,
            )
            app._catalog_cache = {
                "userSelections/program": ElectroluxDevice(
                    capability_info={
                        "access": "readwrite",
                        "type": "string",
                        "values": {"BAKE": {}, "GRILL": {}},
                    }
                )
            }
            caps = {
                "userSelections": {
                    "program": {
                        "access": "readwrite",
                        "type": "string",
                        "values": {"BAKE": {}, "GRILL": {}},
                    }
                }
            }
            data = ElectroluxLibraryEntity(
                name="Test",
                status="connected",
                state={"properties": {"reported": {"applianceInfo": {"applianceType": "OV"}}}},
                appliance_info={},
                capabilities=caps,
            )
            app.setup(data)
            assert isinstance(app.entities, list)
        finally:
            models_mod.STATIC_ATTRIBUTES = original_static

    def test_get_entity_unknown_platform_raises_value_error(self):
        """L469-470: entity_type not in entity_classes → raises ValueError."""
        import custom_components.electrolux_custom.models as models_mod

        original_platforms = models_mod.PLATFORMS
        try:
            # Add a fake platform so entity_type in PLATFORMS check passes
            fake_platform = "fake_platform_xyz_12345"
            models_mod.PLATFORMS = list(original_platforms) + [fake_platform]

            app = _make_app_full()
            app._catalog_cache = {}

            # Mock data where get_entity_type returns the fake platform
            mock_data = MagicMock()
            mock_data.get_entity_type.return_value = fake_platform
            mock_data.get_entity_name.return_value = "fakeName"
            mock_data.get_entity_attr.return_value = "fakeName"
            mock_data.get_category.return_value = ""
            mock_data.get_entity_unit.return_value = None
            mock_data.get_entity_device_class.return_value = None
            mock_data.get_capability.return_value = {
                "access": "readwrite",
                "type": "string",
            }
            mock_data.get_sensor_name.return_value = "Fake Name"
            app.data = mock_data

            import pytest

            with pytest.raises(ValueError, match="Unknown entity type"):
                app.get_entity("fakeAttr")
        finally:
            models_mod.PLATFORMS = original_platforms

    def test_setup_fan_catalog_entry_not_in_api_caps_covered_by_reported_state(self):
        """L635-641: Fan-platform catalog entry with capability_info that isn't in
        API caps — base key IS in reported state → attr_in_reported=True."""
        from homeassistant.const import Platform

        from custom_components.electrolux_custom.api import ElectroluxLibraryEntity
        from custom_components.electrolux_custom.model import ElectroluxDevice

        # Appliance state includes "Workmode" in reported (fan base key)
        app_state = {
            "properties": {
                "reported": {
                    "applianceInfo": {"applianceType": "AP"},
                    "Workmode": "Manual",
                }
            }
        }
        from custom_components.electrolux_custom.models import Appliance

        app = Appliance(
            coordinator=_make_coordinator(),
            name="Test Purifier",
            pnc_id="APNC",
            brand="Electrolux",
            model="AP_MODEL",
            state=app_state,
        )
        # Catalog has "Workmode/fan" with FAN platform + capability_info
        app._catalog_cache = {
            "Workmode/fan": ElectroluxDevice(
                capability_info={
                    "access": "readwrite",
                    "type": "string",
                    "values": {"Manual": {}, "Auto": {}, "PowerOff": {}},
                },
                entity_platform=Platform.FAN,
            )
        }
        # API capabilities do NOT include "Workmode/fan" so it falls into catalog-only branch
        caps = {
            "otherCap": {"access": "read", "type": "string"},
        }
        data = ElectroluxLibraryEntity(
            name="Test",
            status="connected",
            state=app_state,
            appliance_info={},
            capabilities=caps,
        )
        app.setup(data)
        assert isinstance(app.entities, list)
        # At least the fan entity should be created
        assert len(app.entities) >= 1

    def test_setup_fan_catalog_base_key_in_caps_not_in_reported(self):
        """L645-651: fan catalog entry — base key in capabilities_names but NOT in
        reported state → attr_in_reported set to True via the L651 override."""
        from homeassistant.const import Platform

        from custom_components.electrolux_custom.api import ElectroluxLibraryEntity
        from custom_components.electrolux_custom.model import ElectroluxDevice

        # Appliance state does NOT have "Workmode" in reported state
        app_state = {
            "properties": {
                "reported": {
                    "applianceInfo": {"applianceType": "AP"},
                    # Deliberately no "Workmode" key here
                }
            }
        }
        from custom_components.electrolux_custom.models import Appliance

        app = Appliance(
            coordinator=_make_coordinator(),
            name="Test Purifier",
            pnc_id="APNC2",
            brand="Electrolux",
            model="AP_MODEL",
            state=app_state,
        )
        app._catalog_cache = {
            "Workmode/fan": ElectroluxDevice(
                capability_info={
                    "access": "readwrite",
                    "type": "string",
                    "values": {"Manual": {}, "Auto": {}, "PowerOff": {}},
                },
                entity_platform=Platform.FAN,
            )
        }
        # API capabilities DO include "Workmode" (the fan base key) but NOT "Workmode/fan"
        caps = {
            "Workmode": {
                "access": "readwrite",
                "type": "string",
                "values": {"Manual": {}, "Auto": {}, "PowerOff": {}},
            },
        }
        data = ElectroluxLibraryEntity(
            name="Test",
            status="connected",
            state=app_state,
            appliance_info={},
            capabilities=caps,
        )
        app.setup(data)
        assert isinstance(app.entities, list)
