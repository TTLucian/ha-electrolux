"""SSE-vs-REST ordering guard for applied snapshots (#233).

A REST poll can return a snapshot older than the SSE event that armed it, because
the cloud's REST view lags its own SSE bus. Applying it verbatim makes an entity
jump backwards - measured as a false `Running` 13.9s after a dishwasher cycle
ended, which fires `to: "Running"` triggers.

The guard rejects a polled value only when SSE has *already moved away from that
exact value* inside a short window. A value SSE never delivered still comes
through, so a dropped SSE event is recovered by the next poll rather than
suppressed for up to the 6-hourly refresh.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.electrolux_custom import coordinator as coord_mod
from custom_components.electrolux_custom.api import ElectroluxLibraryEntity
from custom_components.electrolux_custom.const import CONF_API_KEY
from custom_components.electrolux_custom.coordinator import ElectroluxCoordinator
from custom_components.electrolux_custom.fan import ElectroluxFan
from custom_components.electrolux_custom.models import Appliance, Appliances, _get_nested_value
from custom_components.electrolux_custom.number import ElectroluxNumber
from custom_components.electrolux_custom.sensor import ElectroluxSensor
from custom_components.electrolux_custom.switch import ElectroluxSwitch

PNC = "dw1"


class _Clock:
    """Monotonic clock the coordinator reads through hass.loop.time()."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _make_coordinator() -> tuple[ElectroluxCoordinator, _Clock]:
    clock = _Clock()
    hass = MagicMock()
    hass.loop = MagicMock()
    hass.loop.time.side_effect = clock
    entry = MagicMock()
    entry.data = {CONF_API_KEY: "k"}
    entry.entry_id = "e1"
    entry.title = "T"

    with patch(
        "homeassistant.helpers.update_coordinator.DataUpdateCoordinator.__init__",
        return_value=None,
    ):
        coord = ElectroluxCoordinator.__new__(ElectroluxCoordinator)
    coord.hass = hass
    coord.api = MagicMock()
    coord.platforms = []
    coord.renew_interval = 7200
    coord.renew_task = None
    coord.listen_task = None
    coord.data = {}
    coord._deferred_tasks = set()
    coord._deferred_tasks_by_appliance = {}
    coord._appliances_lock = __import__("asyncio").Lock()
    coord._manual_sync_lock = __import__("asyncio").Lock()
    coord._last_cleanup_time = 0
    coord._last_update_times = {}
    coord._last_known_connectivity = {}
    coord._last_sse_restart_time = 0.0
    coord._last_sse_message_time = 0.0
    coord._sse_stall_monitor_task = None
    coord._consecutive_sse_restarts = 0
    coord._last_manual_sync_time = 0.0
    coord._last_time_to_end = {}
    coord._last_time_to_end_seen = {}
    coord._consecutive_auth_failures = 0
    coord._auth_failure_threshold = 3
    coord._last_token_update = 0.0
    coord._appliances_cache = None
    coord.config_entry = entry
    coord.last_update_success = True
    coord._last_remote_control = {}
    coord._pending_state_refresh_tasks = {}
    coord._sse_value_history = {}
    coord._commanded_value_history = {}
    coord._sse_retry_task = None
    return coord, clock


def _make_appliance(reported: dict) -> Appliance:
    state = {"properties": {"reported": dict(reported)}}
    return Appliance(
        coordinator=None,
        name="dw",
        pnc_id=PNC,
        brand="Electrolux",
        model="dw",
        state=state,
        appliance_type="DW",
    )


def _rest_body(reported: dict) -> dict:
    return {"properties": {"reported": dict(reported)}}


def _sse(coord: ElectroluxCoordinator, prop: str, value, clock: _Clock) -> None:
    """Record one SSE delivery the way _process_incremental_update does."""
    coord._record_sse_values(PNC, {prop: value})
    clock.advance(0.0)


def _feed_history(coord, clock, *values, gap: float = 0.2) -> None:
    """Deliver a sequence of applianceState values, ``gap`` seconds apart.

    The default gap is deliberately small, but callers must pass a realistic one
    for anything that exercises age pruning. A real dishwasher holds RUNNING for
    the length of the cycle - hours, not fractions of a second - and a machine
    held at READY_TO_START while a program is set does so for minutes. A 0.2s
    gap keeps every entry inside the authority window, so the age paths are never
    reached and a regression there stays invisible (issue #233).
    """
    for value in values:
        _sse(coord, "applianceState", value, clock)
        clock.advance(gap)


def _wire(coord: ElectroluxCoordinator, appliance: Appliance) -> None:
    # The real container rather than a mock: coordinator declares
    # _appliances_cache as None first, so a MagicMock is not assignable and, more
    # to the point, the real Appliances is what production hands it.
    apps = Appliances({PNC: appliance})
    coord.data = {"appliances": apps}
    coord._appliances_cache = apps


class TestSupersededValueRejected:
    """The measured failure: the poll returns a value SSE already left behind."""

    def test_superseded_appliance_state_is_not_restored(self):
        """RUNNING -> END_OF_CYCLE -> OFF, then a poll proposing RUNNING."""
        coord, clock = _make_coordinator()
        _feed_history(coord, clock, "RUNNING", "END_OF_CYCLE", "OFF")
        appliance = _make_appliance({"applianceState": "OFF"})
        _wire(coord, appliance)

        coord._apply_rest_status(appliance, _rest_body({"applianceState": "RUNNING"}))

        assert appliance.reported_state["applianceState"] == "OFF"

    def test_end_of_cycle_transition_is_preserved(self):
        coord, clock = _make_coordinator()
        _feed_history(coord, clock, "RUNNING", "END_OF_CYCLE")
        appliance = _make_appliance({"applianceState": "END_OF_CYCLE"})
        _wire(coord, appliance)

        coord._apply_rest_status(appliance, _rest_body({"applianceState": "RUNNING"}))

        assert appliance.reported_state["applianceState"] == "END_OF_CYCLE"

    def test_guard_reports_the_retained_property(self):
        coord, clock = _make_coordinator()
        _feed_history(coord, clock, "RUNNING", "OFF")

        retain = coord._superseded_by_sse(PNC, {"applianceState": "RUNNING"})

        assert retain == {"applianceState"}


class TestNewValuesStillPass:
    """The reason this is value-scoped rather than a blanket time window."""

    def test_value_sse_never_delivered_is_applied(self):
        """A dropped SSE event must not strand the state until the 6h refresh."""
        coord, clock = _make_coordinator()
        _feed_history(coord, clock, "RUNNING", "OFF")
        appliance = _make_appliance({"applianceState": "OFF"})
        _wire(coord, appliance)

        coord._apply_rest_status(appliance, _rest_body({"applianceState": "ALARM"}))

        assert appliance.reported_state["applianceState"] == "ALARM"

    def test_poll_agreeing_with_sse_is_applied(self):
        coord, clock = _make_coordinator()
        _feed_history(coord, clock, "RUNNING", "OFF")
        appliance = _make_appliance({"applianceState": "OFF"})
        _wire(coord, appliance)

        coord._apply_rest_status(appliance, _rest_body({"applianceState": "OFF"}))

        assert appliance.reported_state["applianceState"] == "OFF"

    def test_no_sse_history_means_no_guard(self):
        coord, _ = _make_coordinator()
        appliance = _make_appliance({"applianceState": "OFF"})
        _wire(coord, appliance)

        coord._apply_rest_status(appliance, _rest_body({"applianceState": "RUNNING"}))

        assert appliance.reported_state["applianceState"] == "RUNNING"


class TestCommandedSelectionOrdering:
    def test_stale_rest_sibling_is_retained_when_payload_reasserts_its_value(self):
        coord, clock = _make_coordinator()
        appliance = _make_appliance({"userSelections": {"EWX1493A_nightCycle": True, "EWX1493A_preWashPhase": False}})
        _wire(coord, appliance)
        coord._record_commanded_user_selections(
            PNC,
            appliance.reported_state["userSelections"],
            {"EWX1493A_nightCycle": True, "EWX1493A_preWashPhase": True},
        )
        appliance.reported_state["userSelections"]["EWX1493A_preWashPhase"] = True

        coord._apply_rest_status(
            appliance,
            _rest_body({"userSelections": {"EWX1493A_nightCycle": False, "EWX1493A_preWashPhase": False}}),
        )

        assert appliance.reported_state["userSelections"]["EWX1493A_nightCycle"] is True
        assert appliance.reported_state["userSelections"]["EWX1493A_preWashPhase"] is True

        clock.advance(coord_mod.COMMAND_STATE_AUTHORITY_WINDOW + 1)
        coord._apply_rest_status(
            appliance,
            _rest_body({"userSelections": {"EWX1493A_nightCycle": False, "EWX1493A_preWashPhase": False}}),
        )

        assert appliance.reported_state["userSelections"]["EWX1493A_nightCycle"] is False
        assert appliance.reported_state["userSelections"]["EWX1493A_preWashPhase"] is False

    def test_rest_confirmation_clears_history_for_later_appliance_change(self):
        coord, _ = _make_coordinator()
        appliance = _make_appliance({"userSelections": {"EWX1493A_nightCycle": False}})
        _wire(coord, appliance)
        coord._record_commanded_user_selections(
            PNC,
            appliance.reported_state["userSelections"],
            {"EWX1493A_nightCycle": True},
        )
        appliance.reported_state["userSelections"]["EWX1493A_nightCycle"] = True

        coord._apply_rest_status(
            appliance,
            _rest_body({"userSelections": {"EWX1493A_nightCycle": True}}),
        )
        assert PNC not in coord._commanded_value_history

        coord._apply_rest_status(
            appliance,
            _rest_body({"userSelections": {"EWX1493A_nightCycle": False}}),
        )

        assert appliance.reported_state["userSelections"]["EWX1493A_nightCycle"] is False

    def test_rest_program_change_clears_pending_option_history(self):
        coord, _ = _make_coordinator()
        appliance = _make_appliance({"userSelections": {"programUID": "COTTON", "EWX1493A_nightCycle": True}})
        _wire(coord, appliance)
        coord._commanded_value_history[PNC] = {"userSelections/EWX1493A_nightCycle": [(1000.0, False), (1000.0, True)]}

        coord._apply_rest_status(
            appliance,
            _rest_body({"userSelections": {"programUID": "DELICATES", "EWX1493A_nightCycle": False}}),
        )

        assert PNC not in coord._commanded_value_history
        assert appliance.reported_state["userSelections"]["EWX1493A_nightCycle"] is False

    def test_sse_program_change_clears_pending_option_history(self):
        coord, clock = _make_coordinator()
        appliance = _make_appliance({"userSelections": {"programUID": "COTTON", "EWX1493A_nightCycle": True}})
        _wire(coord, appliance)
        coord.async_set_updated_data = MagicMock()
        coord._commanded_value_history[PNC] = {"userSelections/EWX1493A_nightCycle": [(1000.0, False), (1000.0, True)]}

        coord._process_incremental_update(
            {"applianceId": PNC, "property": "userSelections/programUID", "value": "DELICATES"},
            coord._appliances_cache,
        )

        assert PNC not in coord._commanded_value_history
        assert appliance.reported_state["userSelections"]["programUID"] == "DELICATES"


class TestCommandedTopLevelOrdering:
    @pytest.mark.asyncio
    async def test_fuji_power_updates_shared_state_authority_and_siblings(self) -> None:
        """Fuji executeCommand power shares semantic state with fan and switch."""
        coord, _ = _make_coordinator()
        state: dict[str, Any] = {
            "properties": {
                "reported": {
                    "Workmode": "manual",
                    "Fanspeed": 2,
                    "applianceState": "off",
                    "connectivityState": "connected",
                }
            }
        }
        appliance = Appliance(
            coordinator=coord,
            name="Fuji",
            pnc_id=PNC,
            brand="Electrolux",
            model="Fuji",
            appliance_type="Fuji",
            state=state,
        )
        _wire(coord, appliance)
        appliance.setup(
            ElectroluxLibraryEntity(
                name="Fuji",
                status="connected",
                state=state,
                appliance_info={},
                capabilities={
                    "Workmode": {
                        "access": "readwrite",
                        "type": "string",
                        "values": {"manual": {}, "auto": {}},
                    },
                    "Fanspeed": {
                        "access": "readwrite",
                        "type": "number",
                        "min": 0,
                        "max": 9,
                        "step": 1,
                    },
                    "FanSpeed": {
                        "access": "readwrite",
                        "type": "number",
                        "min": 0,
                        "max": 9,
                        "step": 1,
                    },
                    "executeCommand": {
                        "access": "write",
                        "type": "string",
                        "values": {"on": {}, "off": {}},
                    },
                },
            )
        )
        fan = next(entity for entity in appliance.entities if isinstance(entity, ElectroluxFan))
        power = next(
            entity
            for entity in appliance.entities
            if isinstance(entity, ElectroluxSwitch) and entity.entity_attr == "executeCommand"
        )
        fan._send_command = AsyncMock()
        coord.async_set_updated_data = MagicMock()

        await fan.async_turn_on()

        fan._send_command.assert_awaited_once_with(
            "executeCommand",
            "on",
            fan.get_capability("executeCommand"),
        )
        assert appliance.reported_state["applianceState"] == "running"
        assert fan.is_on is True
        assert power.is_on is True
        assert set(coord._commanded_value_history[PNC]) == {"applianceState"}
        coord.async_set_updated_data.assert_called_once_with(coord.data)

        coord._apply_rest_status(appliance, _rest_body({"applianceState": "off"}))
        assert appliance.reported_state["applianceState"] == "running"
        assert set(coord._commanded_value_history[PNC]) == {"applianceState"}

        coord._record_sse_values(PNC, {"applianceState": "running"})
        assert set(coord._commanded_value_history[PNC]) == {"applianceState"}

        coord._apply_rest_status(appliance, _rest_body({"applianceState": "running"}))
        assert PNC not in coord._commanded_value_history

        await fan.async_turn_off()
        assert set(coord._commanded_value_history[PNC]) == {"applianceState"}
        coord._record_sse_values(PNC, {"applianceState": "running"})
        assert PNC not in coord._commanded_value_history

    @pytest.mark.asyncio
    async def test_fuji_fanspeed_number_uses_reported_path_for_state_and_authority(self) -> None:
        """Fuji writes FanSpeed but synchronizes reported Fanspeed and authority."""
        coord, _ = _make_coordinator()
        state: dict[str, Any] = {
            "properties": {
                "reported": {
                    "Workmode": "Manual",
                    "Fanspeed": 2,
                    "connectivityState": "connected",
                }
            }
        }
        appliance = Appliance(
            coordinator=coord,
            name="Fuji",
            pnc_id=PNC,
            brand="Electrolux",
            model="Fuji",
            state=state,
            appliance_type="Fuji",
        )
        _wire(coord, appliance)
        capability = {
            "access": "readwrite",
            "type": "number",
            "min": 0,
            "max": 9,
            "step": 1,
        }
        appliance.setup(
            ElectroluxLibraryEntity(
                name="Fuji",
                status="connected",
                state=state,
                appliance_info={},
                capabilities={
                    "FanSpeed": capability,
                    "Fanspeed": capability,
                },
            )
        )
        number = next(
            entity
            for entity in appliance.entities
            if isinstance(entity, ElectroluxNumber) and entity.entity_attr == "FanSpeed"
        )
        sensor = next(
            entity
            for entity in appliance.entities
            if isinstance(entity, ElectroluxSensor) and entity.entity_attr == "FanspeedState"
        )
        published: list[datetime | int | float | str | None] = []
        number._rate_limit_command = AsyncMock()
        object.__setattr__(
            sensor,
            "async_write_ha_state",
            MagicMock(side_effect=lambda: published.append(sensor.native_value)),
        )
        coord.async_set_updated_data = MagicMock(side_effect=lambda _data: sensor._handle_coordinator_update())

        with patch(
            "custom_components.electrolux_custom.number.execute_command_with_error_handling",
            new_callable=AsyncMock,
        ) as send_command:
            await number.async_set_native_value(4)

        assert send_command.call_args.args[2] == {"FanSpeed": 4}
        assert appliance.reported_state["Fanspeed"] == 4
        assert "FanSpeed" not in appliance.reported_state
        assert set(coord._commanded_value_history[PNC]) == {"Fanspeed"}
        assert published == [4]

        coord._apply_rest_status(appliance, _rest_body({"Fanspeed": 2}))
        assert appliance.reported_state["Fanspeed"] == 4
        assert set(coord._commanded_value_history[PNC]) == {"Fanspeed"}

        coord._apply_rest_status(appliance, _rest_body({"Fanspeed": 4}))
        assert PNC not in coord._commanded_value_history

        with patch(
            "custom_components.electrolux_custom.number.execute_command_with_error_handling",
            new_callable=AsyncMock,
        ):
            await number.async_set_native_value(5)

        assert set(coord._commanded_value_history[PNC]) == {"Fanspeed"}
        coord._record_sse_values(PNC, {"Fanspeed": 5})
        assert set(coord._commanded_value_history[PNC]) == {"Fanspeed"}
        coord._record_sse_values(PNC, {"Fanspeed": 3})
        assert PNC not in coord._commanded_value_history

    @pytest.mark.asyncio
    async def test_fanspeed_number_updates_sensor_before_duplicate_sse(self) -> None:
        """A successful number write publishes the shared speed without waiting for SSE."""
        coord, _ = _make_coordinator()
        state: dict[str, Any] = {"properties": {"reported": {"Workmode": "Manual", "Fanspeed": 2}}}
        appliance = Appliance(
            coordinator=coord,
            name="Purifier",
            pnc_id=PNC,
            brand="Electrolux",
            model="PUREA9",
            appliance_type="PUREA9",
            state=state,
        )
        _wire(coord, appliance)
        capability = {"access": "readwrite", "type": "number", "min": 1, "max": 9, "step": 1}
        appliance.setup(
            ElectroluxLibraryEntity(
                name="Purifier",
                status="connected",
                state=state,
                appliance_info={},
                capabilities={"Fanspeed": capability},
            )
        )
        number = next(e for e in appliance.entities if isinstance(e, ElectroluxNumber) and e.entity_attr == "Fanspeed")
        sensor = next(
            e for e in appliance.entities if isinstance(e, ElectroluxSensor) and e.entity_attr == "FanspeedState"
        )
        published: list[datetime | int | float | str | None] = []
        number._rate_limit_command = AsyncMock()
        object.__setattr__(
            sensor, "async_write_ha_state", MagicMock(side_effect=lambda: published.append(sensor.native_value))
        )
        coord.async_set_updated_data = MagicMock(side_effect=lambda _data: sensor._handle_coordinator_update())

        with patch(
            "custom_components.electrolux_custom.number.execute_command_with_error_handling",
            new_callable=AsyncMock,
        ) as send_command:
            send_command.side_effect = HomeAssistantError("Command rejected")
            with pytest.raises(HomeAssistantError, match="Command rejected"):
                await number.async_set_native_value(5)
            assert published == []
            assert sensor.native_value == 2
            send_command.side_effect = None
            await number.async_set_native_value(5)

        assert send_command.call_args.args[2] == {"Fanspeed": 5}
        assert published == [5]

        coord._process_incremental_update(
            {"applianceId": PNC, "property": "Fanspeed", "value": 5},
            coord._appliances_cache,
        )
        assert published == [5]

        coord._process_incremental_update(
            {"applianceId": PNC, "property": "Fanspeed", "value": 3},
            coord._appliances_cache,
        )
        assert published == [5, 3]

    def test_workmode_survives_stale_rest_without_sse_confirmation(self):
        coord, clock = _make_coordinator()
        appliance = _make_appliance({"Workmode": "Manual", "Fanspeed": 2})
        _wire(coord, appliance)
        coord._record_commanded_value(PNC, "Workmode", "Manual", "Auto")
        appliance.reported_state["Workmode"] = "Auto"

        coord._apply_rest_status(appliance, _rest_body({"Workmode": "Manual", "Fanspeed": 2}))

        assert appliance.reported_state["Workmode"] == "Auto"

        clock.advance(coord_mod.COMMAND_STATE_AUTHORITY_WINDOW + 1)
        coord._apply_rest_status(appliance, _rest_body({"Workmode": "Manual", "Fanspeed": 2}))
        assert appliance.reported_state["Workmode"] == "Manual"

    def test_fanspeed_is_ordered_case_insensitively(self):
        coord, _ = _make_coordinator()
        _sse(coord, "Fanspeed", 2, _Clock())
        _sse(coord, "FANSPEED", 3, _Clock())

        assert coord._is_ordered_property("Fanspeed")
        assert coord._is_ordered_property("FanSpeed")
        assert coord._sse_value_history[PNC]["Fanspeed"][-1][1] == 2
        assert coord._sse_value_history[PNC]["FANSPEED"][-1][1] == 3

    def test_matching_sse_keeps_command_authority_until_rest_confirms(self):
        coord, _ = _make_coordinator()
        appliance = _make_appliance({"Workmode": "Auto"})
        _wire(coord, appliance)
        coord._record_commanded_value(PNC, "Workmode", "Manual", "Auto")

        coord._record_sse_values(PNC, {"Workmode": "Auto"})
        assert PNC in coord._commanded_value_history

        coord._apply_rest_status(appliance, _rest_body({"Workmode": "Manual"}))
        assert appliance.reported_state["Workmode"] == "Auto"

    def test_conflicting_sse_replaces_pending_command(self):
        coord, _ = _make_coordinator()
        coord._record_commanded_value(PNC, "Workmode", "Manual", "Auto")

        coord._record_sse_values(PNC, {"Workmode": "Manual"})

        assert PNC not in coord._commanded_value_history


class TestWindow:
    def test_poll_wins_once_the_window_has_expired(self):
        coord, clock = _make_coordinator()
        _feed_history(coord, clock, "RUNNING", "OFF")
        clock.advance(coord_mod.SSE_AUTHORITY_WINDOW + 1)
        appliance = _make_appliance({"applianceState": "OFF"})
        _wire(coord, appliance)

        coord._apply_rest_status(appliance, _rest_body({"applianceState": "RUNNING"}))

        assert appliance.reported_state["applianceState"] == "RUNNING"

    def test_window_exceeds_the_measured_10_147s_gap(self):
        """A 10s window would still let the reported snapshot through."""
        assert coord_mod.SSE_AUTHORITY_WINDOW > 10.147
        assert coord_mod.SSE_AUTHORITY_WINDOW == coord_mod.STATE_CHANGE_REFRESH_DELAY + 5


class TestScope:
    def test_untracked_property_is_never_retained(self):
        coord, clock = _make_coordinator()
        _feed_history(coord, clock, "RUNNING", "OFF")
        appliance = _make_appliance({"doorState": "OPEN"})
        _wire(coord, appliance)

        # doorState is not in SSE_ORDERED_PROPERTIES here, so nothing is remembered
        # for it and the poll wins.
        assert "doorState" not in coord._superseded_by_sse(PNC, {"doorState": "CLOSED"})
        assert "doorState" not in coord._sse_value_history.get(PNC, {})

    def test_duplicate_sse_values_do_not_grow_history(self):
        coord, clock = _make_coordinator()
        for _ in range(5):
            _sse(coord, "applianceState", "OFF", clock)
            clock.advance(0.1)

        history = coord._sse_value_history[PNC]["applianceState"]
        assert len(history) == 1

    def test_history_depth_is_kept_within_the_window(self):
        """Age pruning, not a fixed depth - a poll may return a value 3 steps back."""
        coord, clock = _make_coordinator()
        _feed_history(coord, clock, "RUNNING", "END_OF_CYCLE", "OFF")

        history = coord._sse_value_history[PNC]["applianceState"]
        assert [value for _, value in history] == ["RUNNING", "END_OF_CYCLE", "OFF"]

    def test_history_is_pruned_by_age(self):
        """A value drops out once the entry that replaced it ages past the window.

        Superseded, not superseded long ago: the entry that leaves the history is
        the one whose *successor* fell outside the window, so OFF stays until the
        READY_TO_START that replaced it ages out in turn.
        """
        coord, clock = _make_coordinator()
        _feed_history(coord, clock, "RUNNING", "END_OF_CYCLE", "OFF")
        clock.advance(coord_mod.SSE_AUTHORITY_WINDOW + 1)
        _sse(coord, "applianceState", "READY_TO_START", clock)

        history = coord._sse_value_history[PNC]["applianceState"]
        assert [value for _, value in history] == ["OFF", "READY_TO_START"]

    def test_history_prunes_by_supersession_not_delivery_age(self):
        """A long-held value is dropped only when its *successor* ages out.

        The old code compared each entry's own delivery time against the window,
        so a value held for the length of a cycle was pruned the moment the next
        transition arrived, and the poll could then restore it (issue #233).
        """
        coord, clock = _make_coordinator()
        # RUNNING held for two hours, then the cycle ends.
        _feed_history(coord, clock, "RUNNING", gap=7200)
        _sse(coord, "applianceState", "END_OF_CYCLE", clock)
        clock.advance(3)
        _sse(coord, "applianceState", "OFF", clock)

        history = coord._sse_value_history[PNC]["applianceState"]
        assert [value for _, value in history] == ["RUNNING", "END_OF_CYCLE", "OFF"]

    def test_long_held_state_is_not_restored_by_a_poll(self):
        """#233 live case: RUNNING held for a whole cycle, then the cycle ends.

        Reported with a recorder timeline: RUNNING is delivered at the start of a
        ~2h cycle, so by the time the post-transition poll runs its entry has been
        pruned on delivery age and history[:-1] is empty. The poll's stale RUNNING
        must not come back.
        """
        coord, clock = _make_coordinator()
        _feed_history(coord, clock, "RUNNING", gap=7200)
        _sse(coord, "applianceState", "END_OF_CYCLE", clock)
        clock.advance(3)
        _sse(coord, "applianceState", "OFF", clock)
        appliance = _make_appliance({"applianceState": "OFF"})
        _wire(coord, appliance)
        clock.advance(7.1)  # the STATE_CHANGE_REFRESH_DELAY poll

        coord._apply_rest_status(appliance, _rest_body({"applianceState": "RUNNING"}))

        assert appliance.reported_state["applianceState"] == "OFF"

    def test_state_held_while_setting_a_program_is_not_restored(self):
        """#233 second live case: READY_TO_START held for minutes, then started.

        The machine sat at READY_TO_START for 3.5 min while the program was set,
        so that entry is older than the window by the time the post-transition
        poll returns it 10.1s after RUNNING arrived.
        """
        coord, clock = _make_coordinator()
        _feed_history(coord, clock, "READY_TO_START", gap=219)
        _sse(coord, "applianceState", "RUNNING", clock)
        appliance = _make_appliance({"applianceState": "RUNNING"})
        _wire(coord, appliance)
        clock.advance(10.147)

        coord._apply_rest_status(appliance, _rest_body({"applianceState": "READY_TO_START"}))

        assert appliance.reported_state["applianceState"] == "RUNNING"

    def test_value_sse_never_delivered_still_applies(self):
        """The dropped-SSE-event recovery must survive the change.

        A value SSE never announced is new information, not a rollback, and the
        next poll has to be able to deliver it.
        """
        coord, clock = _make_coordinator()
        _feed_history(coord, clock, "RUNNING", "OFF")
        appliance = _make_appliance({"applianceState": "OFF"})
        _wire(coord, appliance)
        clock.advance(5)

        coord._apply_rest_status(appliance, _rest_body({"applianceState": "ALARM"}))

        assert appliance.reported_state["applianceState"] == "ALARM"

    def test_poll_outside_the_window_is_authoritative(self):
        """Once the window has passed, REST is trusted again."""
        coord, clock = _make_coordinator()
        _feed_history(coord, clock, "RUNNING", "OFF")
        appliance = _make_appliance({"applianceState": "OFF"})
        _wire(coord, appliance)
        clock.advance(coord_mod.SSE_AUTHORITY_WINDOW + 5)

        coord._apply_rest_status(appliance, _rest_body({"applianceState": "RUNNING"}))

        assert appliance.reported_state["applianceState"] == "RUNNING"

    def test_history_has_a_hard_cap(self):
        coord, clock = _make_coordinator()
        for index in range(20):
            _sse(coord, "applianceState", f"STATE_{index}", clock)
            clock.advance(0.01)

        assert len(coord._sse_value_history[PNC]["applianceState"]) <= coord_mod.SSE_VALUE_HISTORY_MAX

    def test_other_properties_are_left_alone_by_the_retain(self):
        """Only the ordered property is held back; the rest of the body applies."""
        coord, clock = _make_coordinator()
        _feed_history(coord, clock, "RUNNING", "OFF")
        appliance = _make_appliance({"applianceState": "OFF", "timeToEnd": 0})
        _wire(coord, appliance)

        coord._apply_rest_status(appliance, _rest_body({"applianceState": "RUNNING", "timeToEnd": 60}))

        assert appliance.reported_state["applianceState"] == "OFF"
        assert appliance.reported_state["timeToEnd"] == 60

    def test_appliances_do_not_share_history(self):
        coord, clock = _make_coordinator()
        _feed_history(coord, clock, "RUNNING", "OFF")

        assert coord._superseded_by_sse("other-appliance", {"applianceState": "RUNNING"}) == set()


class TestNestedPaths:
    def test_nested_retain_uses_the_path_helpers(self):
        """Retain must work for slash-separated paths, not flat names."""
        coord, clock = _make_coordinator()
        _sse(coord, "upperOven/targetTemperatureC", 180, clock)
        clock.advance(0.2)
        _sse(coord, "upperOven/targetTemperatureC", 200, clock)
        appliance = _make_appliance({"upperOven": {"targetTemperatureC": 200}})
        _wire(coord, appliance)

        coord._apply_rest_status(appliance, {"properties": {"reported": {"upperOven": {"targetTemperatureC": 180}}}})

        assert _get_nested_value(appliance.reported_state, "upperOven/targetTemperatureC") == 200

    def test_get_nested_value_missing_returns_default(self):
        assert _get_nested_value({"a": {"b": 1}}, "a/zzz", "fallback") == "fallback"
        assert _get_nested_value({"a": {"b": 1}}, "a/b") == 1
        assert _get_nested_value({}, "x") is None


class TestAllApplySitesAreGuarded:
    @pytest.mark.parametrize(
        ("line_hint", "marker"),
        [
            ("deferred_update", "appliance_status"),
            ("_refresh_after_appliance_state_change", "status"),
        ],
    )
    def test_no_unguarded_appliance_update_remains(self, line_hint, marker):
        """Regression: any new `appliance.update(` must go through the guard."""
        import inspect

        source = inspect.getsource(coord_mod)
        # Everything after the guard's own definition is call sites; the two calls
        # inside _apply_rest_status are the guard itself.
        _, _, after = source.partition("def _apply_rest_status(")
        _, _, call_sites = after.partition("    def incoming_data(")
        offenders = [
            line.strip() for line in call_sites.splitlines() if "appliance.update(" in line or "app_obj.update(" in line
        ]
        assert offenders == [], f"unguarded apply sites: {offenders}"

    def test_cleanup_pops_the_history(self):
        """#180 precedent: the dict must not leak on appliance removal."""
        import inspect

        source = inspect.getsource(coord_mod)
        assert "_sse_value_history.pop(appliance_id, None)" in source


# ---------------------------------------------------------------------------
# #233 - programUID joins the ordered set
# ---------------------------------------------------------------------------


class TestProgramUidGuarded:
    """#233: a stale programUID must not overwrite a fresher one.

    Reported on hardware: an `update_entity` landed a stale REST snapshot in
    which `timeToEnd` was correctly rejected by the guard while
    `userSelections/programUID` from the same snapshot went through, leaving
    the program select showing the wrong program until the next poll.
    """

    def test_superseded_program_uid_is_not_restored(self):
        coord, clock = _make_coordinator()
        _sse(coord, "userSelections/programUID", "ECO", clock)
        _sse(coord, "userSelections/programUID", "AUTO", clock)
        appliance = _make_appliance({"userSelections": {"programUID": "AUTO"}})
        _wire(coord, appliance)
        clock.advance(5)

        coord._apply_rest_status(appliance, _rest_body({"userSelections": {"programUID": "ECO"}}))

        assert appliance.reported_state["userSelections"]["programUID"] == "AUTO"

    def test_program_uid_never_seen_on_sse_still_applies(self):
        """A panel-initiated program change must not be suppressed.

        The guard only holds back a value SSE has already moved away from, so
        a program the stream never announced is new information and the poll
        delivers it normally.
        """
        coord, clock = _make_coordinator()
        _sse(coord, "userSelections/programUID", "ECO", clock)
        appliance = _make_appliance({"userSelections": {"programUID": "ECO"}})
        _wire(coord, appliance)
        clock.advance(5)

        coord._apply_rest_status(appliance, _rest_body({"userSelections": {"programUID": "QUICK"}}))

        assert appliance.reported_state["userSelections"]["programUID"] == "QUICK"

    def test_program_uid_outside_the_window_is_authoritative(self):
        coord, clock = _make_coordinator()
        _sse(coord, "userSelections/programUID", "ECO", clock)
        appliance = _make_appliance({"userSelections": {"programUID": "ECO"}})
        _wire(coord, appliance)
        clock.advance(coord_mod.SSE_AUTHORITY_WINDOW + 5)

        coord._apply_rest_status(appliance, _rest_body({"userSelections": {"programUID": "AUTO"}}))

        assert appliance.reported_state["userSelections"]["programUID"] == "AUTO"

    def test_sibling_values_from_the_same_snapshot_still_apply(self):
        """Only programUID is held back; the rest of the body goes through."""
        coord, clock = _make_coordinator()
        _sse(coord, "userSelections/programUID", "ECO", clock)
        _sse(coord, "userSelections/programUID", "AUTO", clock)
        appliance = _make_appliance({"userSelections": {"programUID": "AUTO"}})
        _wire(coord, appliance)
        clock.advance(5)

        coord._apply_rest_status(
            appliance,
            _rest_body({"userSelections": {"programUID": "ECO", "autoDoorOpener": True}}),
        )

        assert appliance.reported_state["userSelections"]["programUID"] == "AUTO"
        assert appliance.reported_state["userSelections"]["autoDoorOpener"] is True


class TestAnalogSpinSpeedGuarded:
    """#257: a stale spin speed must not revert the one the user just picked.

    Measured on a washer: the 10s follow-up poll re-proposed a superseded
    analogSpinSpeed on six of seven option writes, so HA showed the opposite of
    what the appliance displayed. That matters beyond the display, because the
    next command is built from the reported state - a wrong spin speed, or a
    wrong preWashPhase, propagates into the next write.
    """

    def test_superseded_spin_speed_is_not_restored(self):
        coord, clock = _make_coordinator()
        _sse(coord, "userSelections/analogSpinSpeed", "1200_RPM", clock)
        _sse(coord, "userSelections/analogSpinSpeed", "1000_RPM", clock)
        appliance = _make_appliance({"userSelections": {"analogSpinSpeed": "1000_RPM"}})
        _wire(coord, appliance)
        clock.advance(5)

        coord._apply_rest_status(appliance, _rest_body({"userSelections": {"analogSpinSpeed": "1200_RPM"}}))

        assert appliance.reported_state["userSelections"]["analogSpinSpeed"] == "1000_RPM"

    def test_disabled_spin_speed_never_seen_on_sse_still_applies(self):
        """A DISABLED speed the stream never announced is new information."""
        coord, clock = _make_coordinator()
        _sse(coord, "userSelections/analogSpinSpeed", "1200_RPM", clock)
        appliance = _make_appliance({"userSelections": {"analogSpinSpeed": "1200_RPM"}})
        _wire(coord, appliance)
        clock.advance(5)

        coord._apply_rest_status(appliance, _rest_body({"userSelections": {"analogSpinSpeed": "DISABLED"}}))

        assert appliance.reported_state["userSelections"]["analogSpinSpeed"] == "DISABLED"

    def test_sibling_options_are_not_held_back(self):
        """Only the spin speed is retained; a pre-wash change still applies."""
        coord, clock = _make_coordinator()
        _sse(coord, "userSelections/analogSpinSpeed", "1200_RPM", clock)
        _sse(coord, "userSelections/analogSpinSpeed", "1000_RPM", clock)
        appliance = _make_appliance({"userSelections": {"analogSpinSpeed": "1000_RPM", "EWX1493A_preWashPhase": False}})
        _wire(coord, appliance)
        clock.advance(5)

        coord._apply_rest_status(
            appliance,
            _rest_body(
                {
                    "userSelections": {
                        "analogSpinSpeed": "1200_RPM",
                        "EWX1493A_preWashPhase": True,
                    }
                }
            ),
        )

        assert appliance.reported_state["userSelections"]["analogSpinSpeed"] == "1000_RPM"
        assert appliance.reported_state["userSelections"]["EWX1493A_preWashPhase"] is True
