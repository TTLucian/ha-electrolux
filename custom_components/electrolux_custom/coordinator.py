"""Electrolux integration."""

import asyncio
import json
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryNotReady,
    HomeAssistantError,
)
from homeassistant.helpers import issue_registry
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import ElectroluxLibraryEntity
from .auth_errors import is_auth_error, is_forbidden_resource_error
from .const import DOMAIN, TIME_ENTITIES_TO_UPDATE, ApplianceDesyncAttribute
from .discovery import new_appliance_signal
from .models import Appliance, Appliances, ApplianceState, _get_nested_value, _has_nested_key
from .util import (
    AuthenticationError,
    ElectroluxApiClient,
    NetworkError,
)

_LOGGER: logging.Logger = logging.getLogger(__package__)

# Configuration constants
#
# SSE (Server-Sent Events) Configuration:
# - SSE_RENEW_INTERVAL_HOURS: How often to renew the SSE connection
#   to prevent timeouts and ensure fresh connection
#
# API Timeouts:
# - APPLIANCE_STATE_TIMEOUT: Max time to wait for appliance state
# - APPLIANCE_CAPABILITY_TIMEOUT: Max time to wait for capabilities
# - SETUP_TIMEOUT_TOTAL: Total timeout for all appliances during setup
# - UPDATE_TIMEOUT: Timeout for background state updates
#
# Deferred Update Configuration:
# - DEFERRED_UPDATE_DELAY: Delay before checking appliance state after
#   cycle completion (Electrolux doesn't send final update)
# - TIME_ENTITY_THRESHOLD_HIGH: Trigger deferred update when time
#   remaining is below this threshold
#
# Cleanup:
# - CLEANUP_INTERVAL: How often to check for removed appliances

SSE_RENEW_INTERVAL_HOURS = 6
APPLIANCE_STATE_TIMEOUT = 12.0  # seconds
APPLIANCE_CAPABILITY_TIMEOUT = 12.0  # seconds
SETUP_TIMEOUT_TOTAL = 30.0  # seconds
UPDATE_TIMEOUT = 15.0  # seconds
FIRST_REFRESH_TIMEOUT = 15.0  # seconds for initial setup refresh
CAPABILITY_RETRY_DELAY = 30.0  # seconds between startup capability retry attempts
SSE_RESYNC_DEBOUNCE = 60.0  # seconds between full-state resyncs after SSE reconnect
DEFERRED_UPDATE_DELAY = 70  # seconds
DEFERRED_TASK_LIMIT = 5  # maximum concurrent deferred tasks
STATE_CHANGE_REFRESH_DELAY = 10  # seconds: delay after applianceState change before re-polling
# How long after an SSE write a REST snapshot can still be treated as older than
# it. The post-transition poll fires STATE_CHANGE_REFRESH_DELAY after the event,
# and the measured SSE-write-to-snapshot-apply gap was 10.147s (issue #233), so
# the window must exceed the delay itself; 10 exactly would still let it through.
SSE_AUTHORITY_WINDOW = STATE_CHANGE_REFRESH_DELAY + 5
# Reported option snapshots lagged successful writes by up to ~45s on the WM in
# #257; keep the command value authoritative slightly longer than that interval.
COMMAND_STATE_AUTHORITY_WINDOW = 60.0
COMMAND_VALUE_HISTORY_MAX = 8
PROGRAM_STATE_PATHS = ("userSelections/programUID", "cyclePersonalization/programUID", "program")
# Lifecycle properties worth ordering. Deliberately narrow: a wrong state on
# applianceState is a real false trigger, whereas suppressing a fast-toggling
# property would be its own regression.
SSE_ORDERED_PROPERTIES = frozenset(
    {
        ApplianceDesyncAttribute.APPLIANCE_STATE.value,
        ApplianceDesyncAttribute.TIME_TO_END.value,
        ApplianceDesyncAttribute.DOOR_STATE.value,
        ApplianceDesyncAttribute.DOOR_LOCK.value,
        ApplianceDesyncAttribute.POWER_STATE.value,
        ApplianceDesyncAttribute.WORK_MODE.value,
        "Workmode",
        "Fanspeed",
        ApplianceDesyncAttribute.HOB_WORK_MODE.value,
        ApplianceDesyncAttribute.STATUS.value,
        ApplianceDesyncAttribute.ROBOT_STATUS.value,
        ApplianceDesyncAttribute.ACTIVITY.value,
        ApplianceDesyncAttribute.TARGET_TEMPERATURE_C.value,
        ApplianceDesyncAttribute.TARGET_TEMPERATURE_F.value,
        # Reported as userSelections/programUID, and matched on the leaf name.
        # Unlike a fast-toggling property it only changes on an explicit program
        # selection, so it cannot churn the history — and a stale one is exactly
        # as misleading as a stale applianceState: the program select shows the
        # wrong program until the next poll corrects it (#233).
        ApplianceDesyncAttribute.PROGRAM_UID.value,
        # Verified on a washer: the 10s follow-up poll reverted six of seven
        # option writes by re-proposing a superseded spin speed. Unlike a
        # fast-toggling property this one holds its value between selections,
        # so the bounded delay costs nothing.
        ApplianceDesyncAttribute.ANALOG_SPIN_SPEED.value,
        # Connectivity state. A stale REST poll can put back a "disconnected"
        # that SSE has already replaced, blanking every entity (#266).
        ApplianceDesyncAttribute.CONNECTIVITY_STATE.value,
    }
)
SSE_ORDERED_PROPERTY_NAMES = frozenset(name.casefold() for name in SSE_ORDERED_PROPERTIES)
# Upper bound on remembered SSE values per property, so a chatty appliance cannot
# grow the history without limit. Entries are normally pruned by age (the authority
# window); this only caps the worst case. Three is the minimum that catches the
# reported RUNNING -> END_OF_CYCLE -> OFF sequence, where the poll returned the
# *oldest* of the three - a depth of two would evict it before the guard sees it.
SSE_VALUE_HISTORY_MAX = 8
CLEANUP_INTERVAL = 3600  # 1 hour in seconds (reduced from 24h for better UX)
TASK_CANCEL_TIMEOUT = 2.0  # seconds for task cancellation timeouts
TASK_CANCEL_EXCEPTIONS = (TimeoutError, asyncio.CancelledError)
WEBSOCKET_DISCONNECT_TIMEOUT = 5.0  # seconds for websocket disconnect
WEBSOCKET_BACKOFF_DELAY = 300  # 5 minutes in seconds for backoff
WEBSOCKET_RETRY_DELAY = 15.0  # seconds for renewal retry backoff
API_DISCONNECT_TIMEOUT = 3.0  # seconds for API disconnect
SSE_RESTART_BASE_COOLDOWN = 15.0  # seconds: base cooldown before first SSE restart attempt
SSE_RESTART_MAX_COOLDOWN = 1800.0  # 30 minutes: maximum exponential backoff cooldown
SSE_STALL_THRESHOLD = 300.0  # seconds without SSE messages before considering stream stalled
SSE_STALL_CHECK_INTERVAL = 60.0  # seconds between watchdog checks
SSE_DISCONNECT_GRACE_PERIOD = 30.0  # seconds grace period before marking SSE stream offline
API_PROBE_TIMEOUT = 15.0  # seconds timeout for REST health check probe
API_PROBE_FAILURE_THRESHOLD = 2  # consecutive failed probes required to mark REST API offline

# String constants for data keys
APPLIANCE_ID_KEY = "applianceId"
APPLIANCE_ID_ALT_KEY = "appliance_id"
PROPERTY_KEY = "property"
VALUE_KEY = "value"
CONNECTIVITY_STATE_KEY = "connectivityState"
USER_ID_KEY = "userId"
TIMESTAMP_KEY = "timestamp"

# Connectivity states
STATE_CONNECTED = "connected"
STATE_DISCONNECTED = "disconnected"

# Time entity thresholds
# NOTE: Appliances like dishwashers count time in minutes but the API reports
# in seconds, so timeToEnd steps in 60s increments (120 → 60 → 0) and never
# reaches 1s. Setting the high threshold to 60 means the trigger fires at the
# last-minute mark (timeToEnd = 60), which is the final non-zero SSE value for
# those appliances. For second-granularity appliances any value in (0, 60] also
# triggers the deferred poll, with repeated triggers simply resetting the timer.
TIME_ENTITY_THRESHOLD_LOW = 0
TIME_ENTITY_THRESHOLD_HIGH = 60  # seconds (1 minute — covers minute-granularity appliances)

# Some appliance models stop pushing timeToEnd over the SSE stream entirely while
# still pushing other properties (door, connectivity, etc.) normally — the stream
# stays alive so the connection-level stall watchdog above never notices (#104).
# This tracks timeToEnd freshness per appliance instead of per connection, and
# forces a REST poll when it goes stale while the countdown is actually meaningful.
ACTIVE_TIME_TO_END_STATES = {"RUNNING", "PAUSED", "DELAYED_START"}
IDLE_APPLIANCE_STATES = {"OFF", "IDLE", "READY_TO_START", "END_OF_CYCLE"}
TIME_TO_END_STALE_THRESHOLD = 240.0  # seconds without a timeToEnd refresh before polling
TIME_TO_END_STALL_CHECK_INTERVAL = 60.0  # seconds between staleness checks


class ElectroluxCoordinator(DataUpdateCoordinator):
    """Class to manage fetching data from the API."""

    api: ElectroluxApiClient

    def __init__(
        self,
        hass: HomeAssistant,
        client: ElectroluxApiClient,
        renew_interval: int,
        username: str,
    ) -> None:
        """Initialize."""
        self.hass = hass
        self.api = client
        self.platforms: list[str] = []
        self.renew_task: asyncio.Task | None = None
        self.listen_task: asyncio.Task | None = None
        self.renew_interval = renew_interval
        self._deferred_tasks: set = set()  # Track deferred update tasks
        self._deferred_tasks_by_appliance: dict[str, asyncio.Task] = {}  # Track deferred tasks by appliance
        self._appliances_lock = asyncio.Lock()  # Shared lock for appliances dict
        self._manual_sync_lock = asyncio.Lock()  # Prevent concurrent manual sync operations
        self._last_cleanup_time = 0  # Track when we last ran appliance cleanup
        self._last_update_times: dict[str, float] = {}  # Track last update time per appliance
        self._last_known_connectivity: dict[str, str] = {}  # Track previous connectivity state per appliance
        self._last_sse_restart_time = 0.0  # Track when we last restarted SSE
        self._last_sse_message_time = 0.0  # Track last time any SSE event was received
        self._sse_data_received_since_connect = False  # Track if data arrived on current connection
        self._sse_stall_monitor_task: asyncio.Task | None = None
        self._consecutive_sse_restarts = 0  # Track consecutive watchdog restarts for backoff
        self._last_sse_restart_log_count = 0  # Track restarts since last summary log
        self._last_manual_sync_time = 0.0  # Track when we last performed manual sync
        self._last_time_to_end: dict[
            str, float | None
        ] = {}  # Track timeToEnd values to detect skipped updates (debug for Electrolux bug)
        self._last_time_to_end_seen: dict[
            str, float
        ] = {}  # Track when timeToEnd was last refreshed (SSE or REST) per appliance (#104)
        self._time_to_end_monitor_task: asyncio.Task | None = None
        self._consecutive_auth_failures = 0  # Track consecutive auth failures before creating repair
        self._auth_failure_threshold = 3  # Number of consecutive auth failures before repair
        self._last_token_update = 0.0  # Time of the last token refresh (unused since the update listener was removed)
        # Annotated: without it mypy infers the attribute as None from this line and
        # then rejects the real Appliances assigned in _setup_entities.
        self._appliances_cache: Appliances | None = None  # Cache appliances reference for hot path lookups
        self._pending_capability_retry: set[str] = (
            set()
        )  # Appliances that need capability re-fetch (initial fetch failed)
        self._appliance_discovery_lock = asyncio.Lock()
        self._capability_retry_task: asyncio.Task | None = None
        self._last_sse_resync_time = 0.0
        self._pending_sse_resync_task: asyncio.Task | None = None
        self._sse_retry_task: asyncio.Task | None = None
        self._last_remote_control: dict[
            str, str
        ] = {}  # Track remoteControl state per appliance to detect panel interactions
        self._pending_state_refresh_tasks: dict[
            str, asyncio.Task
        ] = {}  # Deduplicate _refresh_after_appliance_state_change tasks per appliance
        # appliance_id -> property -> [(monotonic_ts, value), ...] for SSE-delivered
        # lifecycle values, used to tell a REST snapshot that is merely old apart
        # from one carrying a genuinely new value (#233).
        self._sse_value_history: dict[str, dict[str, list[tuple[float, Any]]]] = {}
        # Reported values sent successfully but not yet reflected by REST.
        self._commanded_value_history: dict[str, dict[str, list[tuple[float, Any]]]] = {}

        # Real-time API & SSE stream diagnostic tracking
        self._api_connected: bool = True
        self._consecutive_api_failures: int = 0
        self._last_api_success_time: float = time.time()
        self._last_api_status_code: int | None = 200
        self._last_api_error: str | None = None
        self._api_health_monitor_task: asyncio.Task | None = None

        self._sse_connected: bool = False
        self._sse_connection_state: str = "disconnected"
        self._last_sse_event_time: float = 0.0
        self._last_sse_disconnect_reason: str | None = None
        self._consecutive_sse_drops: int = 0
        self._sse_disconnect_debounce_task: asyncio.Task | None = None

        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(
                hours=SSE_RENEW_INTERVAL_HOURS
            ),  # Health check every 6 hours instead of 30 seconds
        )

    @property
    def api_connected(self) -> bool:
        """Return whether the REST API gateway is reachable and operational."""
        return self._api_connected

    @property
    def last_api_success_time(self) -> float:
        """Return timestamp of last successful API interaction."""
        return self._last_api_success_time

    @property
    def last_api_status_code(self) -> int | None:
        """Return HTTP status code of last API interaction."""
        return self._last_api_status_code

    @property
    def last_api_error(self) -> str | None:
        """Return last API error message if any."""
        return self._last_api_error

    @property
    def consecutive_api_failures(self) -> int:
        """Return count of consecutive failed API checks."""
        return self._consecutive_api_failures

    @property
    def diagnostics_signal(self) -> str:
        """Return the dispatcher signal for cloud diagnostic entities."""
        config_entry = getattr(self, "config_entry", None)
        entry_id = getattr(config_entry, "entry_id", None) or "default"
        return f"{DOMAIN}_diagnostics_update_{entry_id}"

    def _notify_diagnostics(self) -> None:
        """Refresh cloud diagnostic entities without notifying appliance entities."""
        async_dispatcher_send(self.hass, self.diagnostics_signal)

    @property
    def sse_connected(self) -> bool:
        """Return whether the live SSE event stream is actively connected."""
        return self._sse_connected

    @property
    def sse_connection_state(self) -> str:
        """Return current SSE stream connection state."""
        return self._sse_connection_state

    @property
    def last_sse_event_time(self) -> float:
        """Return timestamp of last received SSE event frame."""
        return self._last_sse_event_time

    @property
    def last_sse_disconnect_reason(self) -> str | None:
        """Return reason for last SSE stream disconnection."""
        return self._last_sse_disconnect_reason

    @property
    def consecutive_sse_drops(self) -> int:
        """Return total count of SSE stream disconnections."""
        return self._consecutive_sse_drops

    @property
    def current_sse_backoff_seconds(self) -> float:
        """Return current SSE reconnect backoff duration in seconds."""
        if self._consecutive_sse_restarts == 0:
            return 0.0
        return self._sse_backoff_seconds(self._consecutive_sse_restarts)

    def record_api_success(self) -> None:
        """Record successful REST API interaction and reset failure counters."""
        self._consecutive_api_failures = 0
        self._api_connected = True
        self._last_api_status_code = 200
        self._last_api_success_time = time.time()
        self._last_api_error = None
        self._notify_diagnostics()

    def record_api_failure(
        self,
        status_code: int | None = None,
        error: str | None = None,
        immediate_disconnect: bool = False,
    ) -> None:
        """Record failed REST API interaction with failure debouncing."""
        self._consecutive_api_failures += 1
        self._last_api_status_code = status_code
        self._last_api_error = error
        if (
            immediate_disconnect
            or self._consecutive_api_failures >= API_PROBE_FAILURE_THRESHOLD
            or (isinstance(status_code, int) and status_code >= 429)
        ):
            self._api_connected = False
        self._notify_diagnostics()

    def record_sse_disconnect(
        self,
        reason: str | None = None,
        is_cancellation: bool = False,
    ) -> None:
        """Record SSE stream disconnection with reconnection grace period."""
        debounce_task = getattr(self, "_sse_disconnect_debounce_task", None)
        is_existing_grace_period = debounce_task is not None and not debounce_task.done()

        if not is_existing_grace_period:
            self._consecutive_sse_drops = getattr(self, "_consecutive_sse_drops", 0) + 1
        elif not hasattr(self, "_consecutive_sse_drops"):
            self._consecutive_sse_drops = 0

        self._last_sse_disconnect_reason = reason or ("Stream cancelled" if is_cancellation else "Stream disconnected")
        self._sse_connection_state = "reconnecting" if is_cancellation else "disconnected"

        if is_existing_grace_period:
            pass
        elif self._sse_connected and self.hass:

            async def _debounce_disconnect() -> None:
                try:
                    await asyncio.sleep(SSE_DISCONNECT_GRACE_PERIOD)
                    if getattr(self, "_sse_connection_state", None) == "streaming":
                        return
                    self._sse_connected = False
                    self._sse_connection_state = "disconnected"
                    if hasattr(self, "_listeners"):
                        self.async_update_listeners()
                except asyncio.CancelledError:
                    pass
                finally:
                    if getattr(self, "_sse_disconnect_debounce_task", None) is asyncio.current_task():
                        self._sse_disconnect_debounce_task = None

            self._sse_disconnect_debounce_task = self.hass.async_create_task(
                _debounce_disconnect(),
                name=f"{DOMAIN}-sse-disconnect-debounce",
            )
        else:
            self._sse_connected = False

        if hasattr(self, "_listeners"):
            self.async_update_listeners()

    async def async_login(self) -> bool:
        """Authenticate with the service."""
        _LOGGER.debug(
            "Authenticating — token_valid=%s",
            (self.api._token_manager.is_token_valid() if hasattr(self.api, "_token_manager") else "N/A"),
        )
        try:
            await self.api.get_appliances_list()
            _LOGGER.debug("Authentication successful")
            return True
        except AuthenticationError as ex:
            _LOGGER.error("Authentication failed — invalid credentials: %s", ex)
            raise ConfigEntryAuthFailed("Invalid credentials") from ex
        except NetworkError as ex:
            _LOGGER.error("Network error during authentication: %s", ex)
            raise ConfigEntryNotReady from ex
        except Exception as ex:
            _LOGGER.exception("Unexpected error during authentication")
            raise ConfigEntryNotReady from ex

    def setup_token_refresh_callback(self) -> None:
        """Set up the token refresh callback to update config entry with new tokens."""
        if not hasattr(self, "config_entry") or self.config_entry is None:
            _LOGGER.warning("No config_entry available, cannot set up token refresh callback")
            return

        # Capture config_entry in local variable to satisfy mypy
        config_entry = self.config_entry
        _LOGGER.debug(
            "Registering token refresh callback for config entry %s (%s)",
            config_entry.entry_id,
            config_entry.title,
        )

        def on_token_update(access_token: str, refresh_token: str, api_key: str, expires_at: int) -> None:
            """Callback to update config entry with refreshed tokens and expiration."""
            expiry_time = datetime.fromtimestamp(expires_at, tz=UTC)
            time_until_expiry = expires_at - int(time.time())

            _LOGGER.debug(
                "Token refreshed — new expiry: %s (%.1fh from now)",
                expiry_time.isoformat(),
                time_until_expiry / 3600,
            )
            # Log last 5 characters of new refresh token for debugging rotation chain
            refresh_suffix = refresh_token[-5:] if len(refresh_token) >= 5 else "<short>"
            _LOGGER.debug("New refresh token suffix: ...%s", refresh_suffix)
            new_data = dict(config_entry.data)
            new_data["access_token"] = access_token
            new_data["refresh_token"] = refresh_token
            new_data["token_expires_at"] = expires_at

            try:
                # Time of the last token refresh. Nothing reads it since the update
                # listener was removed; kept so this change stays narrow.
                self._last_token_update = time.time()

                # Persist the rotated tokens. No update listener is registered, so this
                # does not reload the entry.
                self.hass.config_entries.async_update_entry(config_entry, data=new_data)
                issue_registry.async_delete_issue(
                    self.hass,
                    DOMAIN,
                    f"invalid_refresh_token_{config_entry.entry_id}",
                )

                _LOGGER.info(
                    "Tokens persisted to config entry (valid for %.1fh)",
                    time_until_expiry / 3600,
                )
            except Exception as ex:
                _LOGGER.error(
                    "CRITICAL: Failed to persist new tokens to config entry: %s. "
                    "Tokens are refreshed in memory but will be lost on restart!",
                    ex,
                )
                # Tokens are still valid in memory, so operation can continue
                # but user should be aware of persistence failure

        self.api.set_token_update_callback_with_expiry(on_token_update)
        _LOGGER.debug("Token refresh callback registered")

    async def handle_authentication_error(self, exception: Exception) -> None:
        """Handle authentication errors by raising ConfigEntryAuthFailed.

        This method should be called when authentication errors are detected
        during command execution or other API calls outside the normal update cycle.
        """
        _LOGGER.debug("Handling authentication error: %s", exception)
        if is_auth_error(exception):
            _LOGGER.warning(f"Authentication failed during operation: {exception}")
            raise ConfigEntryAuthFailed("Token expired or invalid - please reauthenticate") from exception

    async def deferred_update(self, appliance_id: str, delay: int) -> None:
        """Deferred update due to Electrolux not sending updated data at the end of the appliance program/cycle."""
        _LOGGER.debug(f"[DEFERRED-DEBUG] Deferred update scheduled for {appliance_id}, waiting {delay}s...")
        await asyncio.sleep(delay)
        _LOGGER.debug(f"[DEFERRED-DEBUG] Deferred update executing for {appliance_id} after {delay}s delay")
        if self.data is None:
            _LOGGER.warning("No coordinator data available for deferred update")
            return
        appliances: Any = self.data.get("appliances", None)
        if not appliances:
            return
        try:
            appliance: Appliance = appliances.get_appliance(appliance_id)
            if appliance:
                # Log current state before polling
                current_time_to_end = appliance.state.get("timeToEnd", "<not set>")
                _LOGGER.debug(f"[DEFERRED-DEBUG] Before API poll: {appliance_id} timeToEnd = {current_time_to_end}")

                appliance_status = await self.api.get_appliance_state(appliance_id)

                # Log what the API returned
                api_time_to_end = appliance_status.get("timeToEnd", "<not in response>")
                _LOGGER.debug(
                    f"[DEFERRED-DEBUG] API poll result for {appliance_id}: timeToEnd = {api_time_to_end}. "
                    f"Full state keys: {list(appliance_status.keys())}"
                )

                # Check if this update actually changed anything
                if current_time_to_end == api_time_to_end:
                    _LOGGER.debug(
                        f"[DEFERRED-DEBUG] NO CHANGE detected! API returned same timeToEnd={api_time_to_end}. "
                        f"This suggests SSE may have already sent the final update, or state is truly stuck."
                    )
                else:
                    _LOGGER.debug(
                        f"[DEFERRED-DEBUG] State CHANGED: {current_time_to_end} -> {api_time_to_end}. "
                        f"This confirms SSE did NOT send the final update - Electrolux bug exists!"
                    )

                self._apply_rest_status(appliance, appliance_status)
                self.async_set_updated_data(self.data)
                self._mark_time_to_end_fresh(appliance_id)
        except asyncio.CancelledError:
            # Always re-raise cancellation
            raise
        except (ConnectionError, TimeoutError) as ex:
            # Network errors during background task — log and return (not UpdateFailed)
            _LOGGER.error(f"Network error during deferred update for {appliance_id}: {ex}")
            return
        except (KeyError, ValueError, TypeError) as ex:
            # Data validation errors during background task — log and return
            _LOGGER.error(f"Data error during deferred update for {appliance_id}: {ex}")
            return
        except Exception:
            # Catch-all for unexpected errors in background task
            _LOGGER.exception(f"Unexpected error during deferred update for {appliance_id}")
            return

    def _mark_time_to_end_fresh(self, appliance_id: str) -> None:
        """Record that timeToEnd was just refreshed (via SSE or REST) for an appliance."""
        self._last_time_to_end_seen[appliance_id] = self.hass.loop.time()

    def _schedule_state_refresh(self, appliance_id: str) -> None:
        """Schedule a deduped _refresh_after_appliance_state_change task.

        Cancels any in-flight refresh for the same appliance before creating a new
        one, so rapid SSE transitions (e.g. multiple TEMPORARY_LOCKED unlock events
        or coincident applianceState + remoteControl changes) result in only one
        API poll instead of an unbounded pile-up.
        """
        existing = self._pending_state_refresh_tasks.get(appliance_id)
        if existing and not existing.done():
            _LOGGER.debug(
                "Cancelling in-flight state-refresh for %s (superseded by new trigger)",
                appliance_id,
            )
            existing.cancel()

        task = self.hass.async_create_task(self._refresh_after_appliance_state_change(appliance_id))
        if task is None:
            # In some test environments async_create_task is mocked and returns None
            return
        self._pending_state_refresh_tasks[appliance_id] = task

        def _cleanup(t: asyncio.Task, app_id: str = appliance_id) -> None:
            # Only clear the entry if it still points at *this* task. A cancelled
            # task's done-callback runs one loop iteration later, by which time
            # the replacement is already stored; popping unconditionally would
            # orphan the replacement — it could no longer be cancelled and it
            # would apply a REST snapshot older than the SSE it overwrote (#230).
            # Mirrors the guarded cleanup in _schedule_deferred_update.
            if self._pending_state_refresh_tasks.get(app_id) is t:
                self._pending_state_refresh_tasks.pop(app_id, None)

        task.add_done_callback(_cleanup)

    async def _refresh_after_appliance_state_change(self, appliance_id: str) -> None:
        """Poll fresh appliance state after applianceState changes via SSE.

        The Electrolux API may stop pushing SSE updates for some sensor properties
        (e.g. displayTemperatureC) after the appliance transitions state (e.g. oven
        turns off). A short follow-up poll ensures those sensors reflect accurate
        values without waiting for the 6-hour coordinator refresh cycle.
        """
        await asyncio.sleep(STATE_CHANGE_REFRESH_DELAY)
        # Belt and braces for #230: cancellation is cooperative, so re-check that
        # we are still the registered refresh before applying anything. If a newer
        # trigger superseded us, its poll is the authoritative one and ours carries
        # a snapshot that predates the SSE we would overwrite.
        pending = self._pending_state_refresh_tasks.get(appliance_id)
        if pending is not None and pending is not asyncio.current_task():
            _LOGGER.debug(
                "Discarding superseded state-refresh for %s before applying",
                appliance_id,
            )
            return
        if self.data is None:
            return
        appliances: Any = self.data.get("appliances")
        if not appliances:
            return
        try:
            appliance = appliances.get_appliance(appliance_id)
            if not appliance:
                return
            _LOGGER.debug("Polling fresh state for %s after panel/state transition", appliance_id)
            status = await self.api.get_appliance_state(appliance_id)
            self._apply_rest_status(appliance, status)
            self.async_set_updated_data(self.data)
            self._mark_time_to_end_fresh(appliance_id)
            _LOGGER.debug("State-change refresh completed for %s", appliance_id)
        except asyncio.CancelledError:
            raise
        except Exception as ex:
            _LOGGER.warning(
                "State-change refresh failed for %s — sensor values may be stale until next poll: %s",
                appliance_id,
                ex,
            )

    @staticmethod
    def _is_ordered_property(path: str) -> bool:
        """True when a property is one of the ordered lifecycle keys.

        Compared on the leaf name so namespaced properties are covered too: the
        cloud reports ``upperOven/targetTemperatureC`` as a single key, and the
        scope list is written in flat form.
        """
        return path.rsplit("/", 1)[-1].casefold() in SSE_ORDERED_PROPERTY_NAMES

    def _record_sse_values(self, appliance_id: str, values: dict[str, Any]) -> None:
        """Remember recently SSE-delivered lifecycle values for this appliance.

        Only properties in SSE_ORDERED_PROPERTIES are tracked, and entries are
        pruned by age rather than a fixed depth: a poll can legitimately return a
        value from several transitions back, so what matters is "delivered inside
        the authority window", not "the last N".
        """
        now = self.hass.loop.time()
        per_appliance = self._sse_value_history.setdefault(appliance_id, {})
        for prop, value in values.items():
            command_history = self._commanded_value_history.get(appliance_id, {})
            command_path = next((path for path in command_history if path.casefold() == prop.casefold()), None)
            commanded = command_history.get(command_path, []) if command_path else []
            if command_path is not None and commanded and value != commanded[-1][1]:
                command_history.pop(command_path, None)
                if not command_history:
                    self._commanded_value_history.pop(appliance_id)
            if not self._is_ordered_property(prop):
                continue
            history = per_appliance.setdefault(prop, [])
            if history and history[-1][1] == value:
                continue  # duplicate SSE frame - already the newest entry
            history.append((now, value))
            if not self._prune_sse_history(history, now):
                del per_appliance[prop]

    def _prune_sse_history(self, history: list[tuple[float, Any]], now: float) -> bool:
        """Drop entries superseded longer ago than the authority window.

        An entry is superseded by the one that *replaced* it, so its age is
        measured from its successor's timestamp, not from its own delivery time.
        That distinction is the whole point (#233): a dishwasher delivers RUNNING
        once at the start of a ~2h cycle, and under a delivery-age rule that
        entry fell out of the history the moment END_OF_CYCLE arrived - leaving
        nothing for ``_superseded_by_sse`` to compare against, so the
        post-transition poll could restore RUNNING. Here it survives until the
        transition that replaced it has itself aged out.

        The newest entry is always kept, even when stale: it is still the best
        local value, and the age check in ``_superseded_by_sse`` decides
        authority.
        """
        cutoff = now - SSE_AUTHORITY_WINDOW
        while len(history) > 1 and history[1][0] < cutoff:
            history.pop(0)
        if len(history) > SSE_VALUE_HISTORY_MAX:
            del history[: len(history) - SSE_VALUE_HISTORY_MAX]
        return bool(history)

    def _superseded_by_sse(self, appliance_id: str, reported: dict[str, Any]) -> set[str]:
        """Return the properties whose polled value is older than SSE already is.

        A poll is only rejected when it proposes a value that SSE has *already
        moved away from* inside the authority window. A value SSE has never
        delivered still comes through, so a dropped SSE event is recovered by the
        next poll rather than suppressed - the failure mode a blanket time window
        would introduce.
        """
        per_appliance = self._sse_value_history.get(appliance_id)
        if not per_appliance or not isinstance(reported, dict):
            return set()

        now = self.hass.loop.time()
        retain: set[str] = set()
        for prop, history in per_appliance.items():
            if not history:
                continue
            newest_ts, newest_value = history[-1]
            # Outside the window the poll is authoritative again.
            if now - newest_ts > SSE_AUTHORITY_WINDOW:
                continue
            if not _has_nested_key(reported, prop):
                continue
            polled = _get_nested_value(reported, prop)
            # Only reject a value SSE has already superseded; the current SSE value
            # agreeing is not a conflict, and an unseen value is new information.
            if polled == newest_value:
                continue
            # A value counts as superseded while the entry that replaced it is
            # still inside the authority window - the same successor-timestamp
            # rule _prune_sse_history uses, kept in step deliberately (#233).
            superseded = {
                history[index][1]
                for index in range(len(history) - 1)
                if now - history[index + 1][0] <= SSE_AUTHORITY_WINDOW
            }
            if polled in superseded:
                retain.add(prop)
                _LOGGER.debug(
                    "REST snapshot for %s proposes superseded %s=%s (SSE has %s) - retaining SSE value",
                    appliance_id,
                    prop,
                    polled,
                    newest_value,
                )
        return retain

    def _record_commanded_value(
        self,
        appliance_id: str,
        path: str,
        previous: Any,
        commanded: Any,
    ) -> None:
        """Remember a successful command until REST or SSE confirms a value."""
        now = self.hass.loop.time()
        per_appliance = self._commanded_value_history.setdefault(appliance_id, {})
        history = per_appliance.setdefault(path, [])
        if not history or history[-1][1] != previous:
            history.append((now, previous))
        history.append((now, commanded))
        while len(history) > 1 and now - history[1][0] > COMMAND_STATE_AUTHORITY_WINDOW:
            history.pop(0)
        if len(history) > COMMAND_VALUE_HISTORY_MAX:
            del history[: len(history) - COMMAND_VALUE_HISTORY_MAX]

    def _record_commanded_user_selections(
        self,
        appliance_id: str,
        previous: dict[str, Any],
        commanded: dict[str, Any],
    ) -> None:
        """Remember the values in successful full-selection writes until REST confirms them."""
        for key, value in commanded.items():
            if key != "programUID":
                self._record_commanded_value(
                    appliance_id,
                    f"userSelections/{key}",
                    previous.get(key),
                    value,
                )

    def _clear_commanded_user_selections(self, appliance_id: str) -> None:
        """Stop retaining selections from the program that was just changed."""
        self._commanded_value_history.pop(appliance_id, None)

    @staticmethod
    def _active_program(
        reported: dict[str, Any],
        previous: dict[str, Any] | None = None,
        retained_paths: set[str] | None = None,
    ) -> Any:
        """Return the program identifier, honoring a fresher retained value."""
        for path in PROGRAM_STATE_PATHS:
            if retained_paths and path in retained_paths and previous is not None and _has_nested_key(previous, path):
                return _get_nested_value(previous, path)
        for path in PROGRAM_STATE_PATHS:
            if _has_nested_key(reported, path):
                return _get_nested_value(reported, path)
        return None

    def _superseded_by_command(self, appliance_id: str, reported: dict[str, Any]) -> set[str]:
        """Retain REST values that disagree with a recent successful write."""
        per_appliance = self._commanded_value_history.get(appliance_id)
        if not per_appliance or not isinstance(reported, dict):
            return set()

        now = self.hass.loop.time()
        retain: set[str] = set()
        for path, history in list(per_appliance.items()):
            while len(history) > 1 and now - history[1][0] > COMMAND_STATE_AUTHORITY_WINDOW:
                history.pop(0)
            if len(history) < 2 or now - history[-1][0] > COMMAND_STATE_AUTHORITY_WINDOW:
                del per_appliance[path]
                continue
            if not _has_nested_key(reported, path):
                continue
            polled = _get_nested_value(reported, path)
            if polled == history[-1][1]:
                # The REST snapshot confirms the command. Stop protecting this
                # path so a subsequent appliance-side change is authoritative.
                del per_appliance[path]
                continue
            retain.add(path)
        if not per_appliance:
            self._commanded_value_history.pop(appliance_id, None)
        return retain

    def _apply_rest_status(self, appliance: Appliance, status: Any) -> None:
        """The single place a REST snapshot is applied, with the SSE ordering guard.

        All five poll paths funnel through here so no apply site can bypass the
        guard (#233).
        """
        retain: set[str] = set()
        reported = None
        program_changed = False
        if isinstance(status, dict):
            candidate = status.get("properties", {})
            if isinstance(candidate, dict):
                reported = candidate.get("reported")
        if isinstance(reported, dict):
            previous = appliance.reported_state
            retain = self._superseded_by_sse(appliance.pnc_id, reported)
            previous_program = self._active_program(previous)
            incoming_program = self._active_program(reported, previous, retain)
            program_changed = (
                previous_program is not None and incoming_program is not None and previous_program != incoming_program
            )
            if not program_changed:
                retain.update(self._superseded_by_command(appliance.pnc_id, reported))
        if retain:
            appliance.update(status, retain=retain)
        else:
            # Keep the plain call when there is nothing to guard, so the common
            # path is exactly what it was before this existed.
            appliance.update(status)
        if program_changed:
            self._clear_commanded_user_selections(appliance.pnc_id)

    def incoming_data(self, data: dict[str, Any]) -> None:
        """Process incoming data."""
        debounce_task = getattr(self, "_sse_disconnect_debounce_task", None)
        if debounce_task and not debounce_task.done():
            debounce_task.cancel()
        self._sse_disconnect_debounce_task = None

        # Track stream liveness for stalled-SSE watchdog logic.
        now = self.hass.loop.time()
        self._last_sse_message_time = now
        self._sse_data_received_since_connect = True
        self._sse_connected = True
        self._sse_connection_state = "streaming"
        self._last_sse_event_time = time.time()
        self._consecutive_sse_drops = 0

        appliance_id_dbg = data.get(APPLIANCE_ID_KEY) or data.get(APPLIANCE_ID_ALT_KEY)
        property_dbg = data.get(PROPERTY_KEY)
        if appliance_id_dbg and property_dbg:
            _LOGGER.debug(
                "SSE message received: appliance=%s property=%s",
                appliance_id_dbg,
                property_dbg,
            )
        else:
            _LOGGER.debug(
                "SSE message received: non-incremental payload keys=%s",
                list(data.keys()),
            )

        # Update reported data
        if self.data is None:
            _LOGGER.warning("No coordinator data available for incoming data update")
            return
        # Use cached appliances reference for hot path optimization
        appliances: Any = self._appliances_cache
        if not appliances:
            _LOGGER.warning("No appliances data available for incoming data update")
            return

        # Handle incremental updates: {"applianceId": "...", "property": "...", "value": "..."}
        if self._is_incremental_update(data):
            self._process_incremental_update(data, appliances)
            return

        # Handle bulk updates: {"appliance_id1": {...}, "appliance_id2": {...}}
        self._process_bulk_update(data, appliances)

    def _is_incremental_update(self, data: dict[str, Any]) -> bool:
        """Return True if data contains incremental update fields."""
        return bool(data) and APPLIANCE_ID_KEY in data and PROPERTY_KEY in data and VALUE_KEY in data

    def _process_incremental_update(self, data: dict[str, Any], appliances: Any) -> None:
        """Process an incremental property update."""
        appliance_id = data[APPLIANCE_ID_KEY]
        # Remember what SSE delivered before applying, so a later REST poll that
        # still proposes a superseded value cannot roll the state back (#233).
        self._record_sse_values(appliance_id, {data[PROPERTY_KEY]: data[VALUE_KEY]})

        # Track timeToEnd to detect when the appliance skips the deferred-update
        # trigger window entirely (Electrolux bug: no final-state push on cycle end).
        if data[PROPERTY_KEY] == "timeToEnd":
            new_value = data[VALUE_KEY]
            old_value = self._last_time_to_end.get(appliance_id)
            self._mark_time_to_end_fresh(appliance_id)

            _LOGGER.debug(
                "timeToEnd for %s: %s → %s",
                appliance_id,
                old_value,
                new_value,
            )

            # Detect if we skipped the trigger window entirely (e.g. 120 → 0)
            # and compensate. With threshold=60 the normal trigger fires at 60s,
            # so only values that jumped past 60 without stopping there need this.
            if old_value is not None and old_value > TIME_ENTITY_THRESHOLD_HIGH and new_value == 0:
                _LOGGER.debug(
                    "timeToEnd jumped %s→0 for %s skipping trigger window — scheduling compensating deferred update",
                    old_value,
                    appliance_id,
                )
                self._schedule_deferred_update(appliance_id)

            # Desync recovery: if timeToEnd is decrementing while applianceState is NOT
            # in an active running/drying state, the appliance has started running but the
            # applianceState SSE event was dropped by the cloud. Force a state refresh.
            appliance = appliances.get_appliance(appliance_id) if appliances else None
            current_state = (
                str(appliance.reported_state.get("applianceState") if appliance else "").upper().replace(" ", "_")
            )
            if (
                current_state not in ACTIVE_TIME_TO_END_STATES
                and old_value is not None
                and new_value is not None
                and 0 < new_value < old_value
            ):
                _LOGGER.info(
                    "timeToEnd decremented (%s → %s) while applianceState=%s for %s — desync detected, scheduling state refresh",
                    old_value,
                    new_value,
                    current_state,
                    appliance_id,
                )
                self._schedule_state_refresh(appliance_id)

            # Track this value for next comparison
            self._last_time_to_end[appliance_id] = new_value

        _LOGGER.debug(
            "SSE update received for %s: %s",
            appliance_id,
            json.dumps({k: ("REDACTED" if k == USER_ID_KEY else v) for k, v in data.items()}),
        )

        # Log info message when appliance becomes offline
        if data[PROPERTY_KEY] == CONNECTIVITY_STATE_KEY and str(data[VALUE_KEY]).lower() == STATE_DISCONNECTED:
            _LOGGER.info(f"Device {appliance_id} is now offline")

        appliance = appliances.get_appliance(appliance_id)
        if appliance is None:
            _LOGGER.warning(f"Received incremental data for unknown appliance {appliance_id}, ignoring")
            return

        # Check if value actually changed (Electrolux SSE sometimes sends duplicates)
        # Use get_state() to handle nested paths like "upperOven/runningTime"
        old_value = appliance.get_state(data[PROPERTY_KEY])
        new_value = data[VALUE_KEY]
        value_changed = old_value != new_value

        if not value_changed:
            _LOGGER.debug(
                "SSE duplicate (unchanged) for %s: %s",
                appliance_id,
                json.dumps({k: ("REDACTED" if k == USER_ID_KEY else v) for k, v in data.items()}),
            )
            # Still update last seen time even if value unchanged (keeps appliance alive)
            self._last_update_times[appliance_id] = self.hass.loop.time()
            return

        try:
            # Use {"property": ..., "value": ...} format so update_reported_data correctly
            # handles nested paths like "upperOven/runningTime" via its nested-write logic
            appliance.update_reported_data({"property": data[PROPERTY_KEY], "value": data[VALUE_KEY]})
        except (KeyError, ValueError, TypeError) as ex:
            _LOGGER.error(f"Data validation error updating incremental data for appliance {appliance_id}: {ex}")
            return
        except Exception:
            _LOGGER.exception(f"Unexpected error updating incremental data for appliance {appliance_id}")
            return

        if data[PROPERTY_KEY] in PROGRAM_STATE_PATHS:
            self._clear_commanded_user_selections(appliance_id)

        # Notify entities of the update
        self.async_set_updated_data(self.data)

        # Mark appliance as connected since we're receiving data (unless explicitly set to disconnected)
        if data[PROPERTY_KEY] != CONNECTIVITY_STATE_KEY or str(data[VALUE_KEY]).lower() != STATE_DISCONNECTED:
            if appliance.state.get("connectivityState") == "disconnected":
                _LOGGER.info(f"Device {appliance_id} is back online")
            appliance.state["connectivityState"] = "connected"

        # Update last seen time for this appliance (real-time updates via SSE)
        self._last_update_times[appliance_id] = self.hass.loop.time()

        # When applianceState transitions, schedule a fresh API poll so that sensors
        # like displayTemperatureC update accurately even if SSE goes silent in the
        # new state (e.g. the API stops pushing oven temperature when it turns off).
        if data[PROPERTY_KEY] == "applianceState":
            _LOGGER.debug(
                "applianceState changed to %s for %s — scheduling state refresh",
                data[VALUE_KEY],
                appliance_id,
            )
            self._schedule_state_refresh(appliance_id)

        # When remoteControl transitions OUT of TEMPORARY_LOCKED the user interacted
        # with the physical panel and may have changed options (extraPowerOption,
        # sanitizeOption, glassCareOption, programUID, etc.).  The Electrolux API does
        # NOT push SSE events for those nested userSelections changes, so we trigger a
        # fresh full-state poll to pick them up.
        prev_rc = self._last_remote_control.get(appliance_id)
        curr_rc = str(data[VALUE_KEY]) if data[PROPERTY_KEY] == "remoteControl" else None
        if curr_rc is not None:
            self._last_remote_control[appliance_id] = curr_rc
        if data[PROPERTY_KEY] == "remoteControl" and prev_rc == "TEMPORARY_LOCKED" and curr_rc != "TEMPORARY_LOCKED":
            _LOGGER.debug(
                "remoteControl left TEMPORARY_LOCKED for %s — scheduling state refresh to capture panel option changes",
                appliance_id,
            )
            self._schedule_state_refresh(appliance_id)

        # Check for deferred update due to Electrolux bug: no data sent when appliance cycle is over
        self._check_deferred_update(data, appliance_id)

    def _check_deferred_update(self, data: dict[str, Any], appliance_id: str) -> None:
        """Schedule deferred update if time entity reaches threshold."""
        appliance_data = {data[PROPERTY_KEY]: data[VALUE_KEY]}
        if self._should_defer_update(appliance_data):
            _LOGGER.debug(
                "%s=%s for %s is in deferred-update trigger range (0, %s] — scheduling check in %ds",
                data[PROPERTY_KEY],
                data[VALUE_KEY],
                appliance_id,
                TIME_ENTITY_THRESHOLD_HIGH,
                DEFERRED_UPDATE_DELAY,
            )
            self._schedule_deferred_update(appliance_id)

    def _should_defer_update(self, appliance_data: dict[str, Any]) -> bool:
        """Return True if any time entity value is at threshold."""
        for key, value in appliance_data.items():
            if key in TIME_ENTITIES_TO_UPDATE and (
                value is not None and TIME_ENTITY_THRESHOLD_LOW < value <= TIME_ENTITY_THRESHOLD_HIGH
            ):
                return True
        return False

    def _schedule_deferred_update(self, appliance_id: str) -> None:
        """Schedule a deferred update for an appliance."""
        # Cancel existing deferred task for this appliance if any
        if appliance_id in self._deferred_tasks_by_appliance:
            old_task = self._deferred_tasks_by_appliance[appliance_id]
            if not old_task.done():
                _LOGGER.debug("Cancelling existing deferred update for %s", appliance_id)
                old_task.cancel()

        # Check if we can add more deferred tasks
        if len(self._deferred_tasks) >= DEFERRED_TASK_LIMIT:
            _LOGGER.debug(f"Skipping deferred update for {appliance_id}, too many active tasks")
            return

        # Create new deferred task
        task = self.hass.async_create_task(self.deferred_update(appliance_id, DEFERRED_UPDATE_DELAY))
        self._deferred_tasks.add(task)
        self._deferred_tasks_by_appliance[appliance_id] = task

        # Cleanup callback
        def cleanup_deferred(t: asyncio.Task, app_id: str = appliance_id) -> None:
            """Remove task from tracking when done."""
            self._deferred_tasks.discard(t)  # prevent set from growing unbounded
            # app_id is captured by VALUE at definition time
            if self._deferred_tasks_by_appliance.get(app_id) == t:
                # Use pop for safety as established in previous fixes
                self._deferred_tasks_by_appliance.pop(app_id, None)

        task.add_done_callback(cleanup_deferred)

    async def _cleanup_appliance_tasks(self, tasks: list[asyncio.Task], appliance_id: str | None) -> None:
        """Cancel and cleanup appliance setup tasks with improved error handling.

        Args:
            tasks: List of tasks to cancel
            appliance_id: Appliance ID for logging (optional)
        """
        # Cancel all tasks
        for task in tasks:
            if not task.done():
                task.cancel()

        # Wait for cancellations to complete, ensuring cleanup finishes even on cancel
        if tasks:
            try:
                await asyncio.gather(*tasks, return_exceptions=True)
            except asyncio.CancelledError:
                # Drain remaining cancellations before propagating
                await asyncio.gather(*tasks, return_exceptions=True)
                _LOGGER.debug(f"Task cleanup interrupted for appliance {appliance_id or 'unknown'}")
                raise
            except Exception as ex:
                _LOGGER.debug(f"Error during task cleanup for appliance {appliance_id or 'unknown'}: {ex}")

    def _process_bulk_update(self, data: dict[str, Any], appliances: Any) -> None:
        """Process a bulk appliance state update."""
        # Extract appliance ID from the SSE payload
        appliance_id = data.get(APPLIANCE_ID_KEY) or data.get(APPLIANCE_ID_ALT_KEY)
        if not appliance_id:
            _LOGGER.warning(f"No applianceId found in SSE data: {data}")
            return

        appliance = appliances.get_appliance(appliance_id)
        if appliance is None:
            _LOGGER.warning(f"Received data for unknown appliance {appliance_id}, ignoring")
            return

        # Extract the actual appliance data from the payload
        appliance_data = data.get("data") or data.get("state") or data
        if appliance_data == data:
            # If no specific data field, assume the whole payload except applianceId is the data
            appliance_data = {
                k: v
                for k, v in data.items()
                if k
                not in [
                    APPLIANCE_ID_KEY,
                    APPLIANCE_ID_ALT_KEY,
                    USER_ID_KEY,
                    TIMESTAMP_KEY,
                ]
            }

        # Check if any values actually changed (Electrolux SSE sometimes sends duplicates)
        any_changed = False
        for key, new_value in appliance_data.items():
            old_value = appliance.reported_state.get(key)
            if old_value != new_value:
                any_changed = True
                break

        if not any_changed:
            _LOGGER.debug(
                f"Skipping duplicate bulk SSE update for {appliance_id}: all {len(appliance_data)} properties unchanged"
            )
            # Still update last seen time even if values unchanged (keeps appliance alive)
            self._last_update_times[appliance_id] = self.hass.loop.time()
            return

        _LOGGER.debug(f"Electrolux appliance state updated for {appliance_id} (bulk: {list(appliance_data.keys())})")

        # Bulk frames carry many properties at once; record them all (#233).
        self._record_sse_values(appliance_id, appliance_data)

        try:
            appliance.update_reported_data(appliance_data)
        except (KeyError, ValueError, TypeError) as ex:
            _LOGGER.error(f"Data validation error updating reported data for appliance {appliance_id}: {ex}")
            return
        except Exception:
            _LOGGER.exception(f"Unexpected error updating reported data for appliance {appliance_id}")
            return

        # Mark appliance as connected since we're receiving data (unless explicitly set to disconnected)
        connectivity_in_data = appliance_data.get(CONNECTIVITY_STATE_KEY)
        if connectivity_in_data is None or str(connectivity_in_data).lower() != STATE_DISCONNECTED:
            if appliance.state.get("connectivityState") == "disconnected":
                _LOGGER.info(f"Device {appliance_id} is back online")
            appliance.state["connectivityState"] = "connected"

        # Update last seen time for this appliance
        self._last_update_times[appliance_id] = self.hass.loop.time()

        self.async_set_updated_data(self.data)

        # Check for deferred update due to Electrolux bug: no data sent when appliance cycle is over
        if self._should_defer_update(appliance_data):
            _LOGGER.debug(
                "Bulk update for %s triggered deferred-update check in %ds",
                appliance_id,
                DEFERRED_UPDATE_DELAY,
            )
            self._schedule_deferred_update(appliance_id)

    async def _refresh_all_appliances(self) -> None:
        """Refresh state for all appliances (used after SSE reconnection)."""
        if self.data is None:
            _LOGGER.warning("Coordinator data not initialized, skipping refresh")
            return

        appliances: Appliances = self.data.get("appliances")  # type: ignore[assignment,union-attr]
        app_dict = appliances.get_appliances()

        if not app_dict:
            _LOGGER.debug("No appliances to refresh")
            return

        async def _update_single(app_id: str, app_obj) -> bool:
            """Update single appliance. Returns success status."""
            try:
                status = await asyncio.wait_for(self.api.get_appliance_state(app_id), timeout=UPDATE_TIMEOUT)
                self._apply_rest_status(app_obj, status)

                # Update connectivity state
                new_state = status.get("connectivityState", "connected")
                app_obj.state["connectivityState"] = new_state
                self._last_known_connectivity[app_id] = new_state

                # Update last seen time
                self._last_update_times[app_id] = self.hass.loop.time()
                self._mark_time_to_end_fresh(app_id)
                return True
            except Exception as ex:
                _LOGGER.debug(f"Failed to refresh {app_id}: {ex}")
                return False

        # Run all updates concurrently
        results = await asyncio.gather(
            *(_update_single(aid, aobj) for aid, aobj in app_dict.items()),
            return_exceptions=True,
        )

        successful = sum(1 for r in results if r is True)
        _LOGGER.info(f"Refreshed {successful}/{len(app_dict)} appliances after SSE reconnection")

        # Notify HA of state changes
        self.async_set_updated_data(self.data)

    async def _perform_sse_resync(self) -> None:
        """Refresh all appliance states after a confirmed SSE connection/reconnection."""
        self._last_sse_resync_time = self.hass.loop.time()
        _LOGGER.info("SSE connected - refreshing all appliance states to sync after reconnection")
        try:
            await self._refresh_all_appliances()
        except Exception as ex:
            _LOGGER.warning(
                "Failed to refresh appliance states after SSE reconnection: %s",
                ex,
            )

    async def _delayed_sse_resync(self, delay: float) -> None:
        """Run a trailing SSE resync after the debounce period."""
        try:
            await asyncio.sleep(delay)
            await self._perform_sse_resync()
        finally:
            self._pending_sse_resync_task = None

    async def _discover_new_appliances(
        self,
        appliances_list: list[dict[str, Any]] | None = None,
    ) -> list[str]:
        """Set up appliances added to the account after the config entry loaded."""
        config_entry = getattr(self, "config_entry", None)
        if config_entry is None:
            return []

        discovery_lock = getattr(self, "_appliance_discovery_lock", None)
        if discovery_lock is None:
            discovery_lock = self._appliance_discovery_lock = asyncio.Lock()

        async with discovery_lock:
            if appliances_list is None:
                try:
                    appliances_list = await self.api.get_appliances_list()
                except asyncio.CancelledError:
                    raise
                except Exception as ex:
                    _LOGGER.warning("Failed to check for newly added appliances: %s", ex)
                    return []

            if not isinstance(appliances_list, list) or not appliances_list:
                return []
            if self.data is None:
                return []
            appliances = self.data.get("appliances")
            if appliances is None:
                return []

            existing_ids = set(appliances.appliances)
            new_appliances: dict[str, dict[str, Any]] = {}
            for appliance_json in appliances_list:
                if not isinstance(appliance_json, dict):
                    continue
                appliance_id = appliance_json.get("applianceId")
                if isinstance(appliance_id, str) and appliance_id and appliance_id not in existing_ids:
                    new_appliances[appliance_id] = appliance_json

            added_ids: list[str] = []
            for appliance_id, appliance_json in new_appliances.items():
                try:
                    await self._setup_single_appliance(appliance_json)
                except asyncio.CancelledError:
                    raise
                except Exception as ex:
                    _LOGGER.warning("Failed to set up newly added appliance %s: %s", appliance_id, ex)
                    continue

                appliance = appliances.get_appliance(appliance_id)
                if appliance is None:
                    _LOGGER.warning(
                        "New appliance %s was not added because its setup did not produce an appliance object",
                        appliance_id,
                    )
                    continue

                try:
                    self.api.add_appliance_listener(appliance_id, self.incoming_data)
                except Exception as ex:
                    _LOGGER.warning("Failed to register SSE listener for new appliance %s: %s", appliance_id, ex)

                async_dispatcher_send(
                    self.hass,
                    new_appliance_signal(config_entry.entry_id),
                    appliance,
                )
                added_ids.append(appliance_id)

            if added_ids:
                _LOGGER.info("Added %d newly discovered appliance(s): %s", len(added_ids), ", ".join(added_ids))
            return added_ids

    async def _on_sse_connected(self) -> None:
        """Handle actual SSE connection events, including internal SDK reconnects."""
        pending_retry = getattr(self, "_sse_retry_task", None)
        if pending_retry and pending_retry is not asyncio.current_task() and not pending_retry.done():
            pending_retry.cancel()
        if getattr(self, "_sse_retry_task", None) is not asyncio.current_task():
            self._sse_retry_task = None
        debounce_task = getattr(self, "_sse_disconnect_debounce_task", None)
        if debounce_task and not debounce_task.done():
            debounce_task.cancel()
        self._sse_disconnect_debounce_task = None

        self._sse_connected = True
        self._sse_connection_state = "streaming"
        self._last_sse_disconnect_reason = None
        self._consecutive_sse_drops = 0
        if hasattr(self, "_listeners"):
            self.async_update_listeners()

        now = self.hass.loop.time()
        # Seed watchdog timestamp at connection-open time so a fresh stream gets
        # a full quiet window before being considered stalled.
        self._last_sse_message_time = now
        # Only reset the consecutive restart counter if the previous connection
        # actually received data.  If the stream was restarted by the watchdog
        # but no data arrived (idle appliances + server keep-alives), the
        # backoff should escalate to avoid a 15-minute restart loop.
        if self._consecutive_sse_restarts > 0 and self._sse_data_received_since_connect:
            _LOGGER.debug(
                "SSE connection established with data received, resetting restart counter (was %d)",
                self._consecutive_sse_restarts,
            )
            self._consecutive_sse_restarts = 0
            self._last_sse_restart_log_count = 0
        elif self._consecutive_sse_restarts > 0:
            _LOGGER.debug(
                "SSE reconnected but no data received on previous connection, "
                "keeping restart counter at %d for backoff",
                self._consecutive_sse_restarts,
            )
        self._sse_data_received_since_connect = False
        await self._discover_new_appliances()
        elapsed = now - self._last_sse_resync_time

        if elapsed >= SSE_RESYNC_DEBOUNCE:
            pending = self._pending_sse_resync_task
            if pending and not pending.done():
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)
            self._pending_sse_resync_task = None
            await self._perform_sse_resync()
            return

        delay = max(SSE_RESYNC_DEBOUNCE - elapsed, 0)
        pending = self._pending_sse_resync_task
        if pending and not pending.done():
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)

        self._pending_sse_resync_task = self.hass.async_create_task(
            self._delayed_sse_resync(delay),
            name=f"{DOMAIN}-sse-resync",
        )

    def _on_sse_disconnected(self, error: BaseException | None = None) -> None:
        """Handle SSE stream disconnection callback from SDK."""
        if isinstance(error, asyncio.CancelledError):
            return
        reason = str(error) if error and str(error) else "Stream closed by server"
        self.record_sse_disconnect(reason=reason, is_cancellation=False)

    async def listen_websocket(self) -> None:
        """Listen for state changes."""
        pending_retry = getattr(self, "_sse_retry_task", None)
        if pending_retry and pending_retry is not asyncio.current_task() and not pending_retry.done():
            pending_retry.cancel()
        if getattr(self, "_sse_retry_task", None) is not asyncio.current_task():
            self._sse_retry_task = None

        if self.data is None:
            _LOGGER.warning("No coordinator data available, skipping SSE setup")
            return
        appliances: Any = self.data.get("appliances", None)
        if appliances is None:
            _LOGGER.warning("No appliance data available, skipping SSE setup")
            return

        ids = appliances.get_appliance_ids()
        if not isinstance(ids, list):
            ids = []
        _LOGGER.debug(
            "Electrolux listen_websocket for %d appliance(s): %s",
            len(ids),
            ",".join(ids),
        )
        if not ids:
            _LOGGER.debug("No known appliances yet; keeping the account stream open for runtime discovery")

        # watch_for_appliance_state_updates in util.py handles kill-before-restart safely
        try:
            await self.api.watch_for_appliance_state_updates(
                ids,
                self.incoming_data,
                on_connected=self._on_sse_connected,
                on_disconnected=self._on_sse_disconnected,
            )
            self._ensure_sse_stall_monitor_started()
            self._ensure_time_to_end_monitor_started()
            self._ensure_api_health_monitor_started()
            _LOGGER.debug(f"Successfully started SSE listening for {len(ids)} appliances")

        except Exception as ex:
            _LOGGER.error(f"Failed to start SSE listening: {ex}")
            raise

    def _ensure_api_health_monitor_started(self) -> None:
        """Ensure the REST API health monitor task is running."""
        task = getattr(self, "_api_health_monitor_task", None)
        if task is not None and not task.done():
            return

        self._api_health_monitor_task = self.hass.async_create_task(
            self._monitor_api_health_loop(),
            name=f"{DOMAIN}-api-health-monitor",
        )
        _LOGGER.debug("Electrolux API health monitor task started")

    async def _monitor_api_health_loop(self) -> None:
        """Periodically check Electrolux REST API gateway health via public ping endpoint."""
        try:
            while True:
                await self._check_api_health()
                await asyncio.sleep(60)
        except asyncio.CancelledError:
            _LOGGER.debug("Electrolux API health monitor loop cancelled")
            raise
        except Exception as ex:
            _LOGGER.debug("Electrolux API health monitor loop exception: %s", ex)

    async def _check_api_health(self) -> None:
        """Probe the Electrolux API /ping endpoint to verify gateway connectivity."""
        url = "https://api.developer.electrolux.one/ping"
        try:
            session = async_get_clientsession(self.hass)
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=API_PROBE_TIMEOUT)) as resp:
                if resp.status == 200:
                    self.record_api_success()
                else:
                    self.record_api_failure(status_code=resp.status, error=f"HTTP {resp.status}")
        except Exception as ex:
            self.record_api_failure(status_code=None, error=str(ex))

    def _ensure_sse_stall_monitor_started(self) -> None:
        """Ensure the SSE stall watchdog task is running."""
        task = getattr(self, "_sse_stall_monitor_task", None)
        if task is not None and not task.done():
            return

        self._sse_stall_monitor_task = self.hass.async_create_task(self._monitor_sse_stall_loop())
        _LOGGER.debug(
            "SSE watchdog monitor started (interval=%.0fs threshold=%.0fs)",
            SSE_STALL_CHECK_INTERVAL,
            SSE_STALL_THRESHOLD,
        )

    async def _monitor_sse_stall_loop(self) -> None:
        """Background loop that checks SSE liveness every minute."""
        try:
            while True:
                await asyncio.sleep(SSE_STALL_CHECK_INTERVAL)

                if not self.data:
                    _LOGGER.debug("SSE watchdog cycle: skipped (no coordinator data)")
                    continue

                appliances = self.data.get("appliances")
                if not appliances:
                    _LOGGER.debug("SSE watchdog cycle: skipped (no appliances object)")
                    continue

                app_dict = appliances.get_appliances()
                if not app_dict:
                    _LOGGER.debug("SSE watchdog cycle: skipped (empty appliance map)")
                    continue

                now = self.hass.loop.time()
                age = now - self._last_sse_message_time if self._last_sse_message_time > 0 else float("inf")
                _LOGGER.debug(
                    "SSE watchdog cycle: app_count=%d last_message_age=%.1fs threshold=%.1fs",
                    len(app_dict),
                    age,
                    SSE_STALL_THRESHOLD,
                )

                await self._restart_sse_if_stalled(app_dict)
        except asyncio.CancelledError:
            _LOGGER.debug("SSE watchdog monitor cancelled")
            raise
        except Exception as ex:
            _LOGGER.warning("SSE watchdog monitor failed unexpectedly: %s", ex)
            raise

    def _ensure_time_to_end_monitor_started(self) -> None:
        """Ensure the timeToEnd staleness watchdog task is running."""
        task = getattr(self, "_time_to_end_monitor_task", None)
        if task is not None and not task.done():
            return

        self._time_to_end_monitor_task = self.hass.async_create_task(self._monitor_time_to_end_staleness_loop())
        _LOGGER.debug(
            "timeToEnd staleness monitor started (interval=%.0fs threshold=%.0fs)",
            TIME_TO_END_STALL_CHECK_INTERVAL,
            TIME_TO_END_STALE_THRESHOLD,
        )

    async def _monitor_time_to_end_staleness_loop(self) -> None:
        """Background loop that REST-polls actively-running appliances whose
        timeToEnd hasn't been refreshed recently.

        Some appliance models stop pushing timeToEnd over the SSE stream entirely
        while still pushing other properties normally (#104). The connection-level
        stall watchdog can't detect this — the stream stays alive and other
        properties keep arriving — so this tracks timeToEnd freshness per appliance
        instead of per connection.
        """
        try:
            while True:
                await asyncio.sleep(TIME_TO_END_STALL_CHECK_INTERVAL)

                if not self.data:
                    continue
                appliances = self.data.get("appliances")
                if not appliances:
                    continue
                app_dict = appliances.get_appliances()
                if not app_dict:
                    continue

                now = self.hass.loop.time()
                for appliance_id, appliance in app_dict.items():
                    state = appliance.reported_state.get("applianceState")
                    if isinstance(state, str):
                        state = state.upper().replace(" ", "_")
                    if state not in ACTIVE_TIME_TO_END_STATES:
                        continue

                    last_seen = self._last_time_to_end_seen.get(appliance_id)
                    age = now - last_seen if last_seen else float("inf")
                    if age <= TIME_TO_END_STALE_THRESHOLD:
                        continue

                    pending = self._pending_state_refresh_tasks.get(appliance_id)
                    if pending and not pending.done():
                        # Already being refreshed by the state-transition poll
                        continue

                    _LOGGER.debug(
                        "timeToEnd stale for %s (%.1fs since last update, state=%s) — polling REST state",
                        appliance_id,
                        age,
                        state,
                    )
                    await self._poll_time_to_end(appliance_id)
        except asyncio.CancelledError:
            _LOGGER.debug("timeToEnd staleness monitor cancelled")
            raise
        except Exception as ex:
            _LOGGER.warning("timeToEnd staleness monitor failed unexpectedly: %s", ex)
            raise

    async def _poll_time_to_end(self, appliance_id: str) -> None:
        """Refresh one appliance's REST state to recover a stale timeToEnd value."""
        if self.data is None:
            return
        appliances: Any = self.data.get("appliances")
        if not appliances:
            return
        appliance = appliances.get_appliance(appliance_id)
        if not appliance:
            return
        try:
            status = await self.api.get_appliance_state(appliance_id)
            self._apply_rest_status(appliance, status)
            self.async_set_updated_data(self.data)
            self._mark_time_to_end_fresh(appliance_id)
        except asyncio.CancelledError:
            raise
        except Exception as ex:
            _LOGGER.warning(
                "timeToEnd staleness poll failed for %s — will retry next cycle: %s",
                appliance_id,
                ex,
            )

    async def renew_websocket(self):
        """Renew SSE event stream."""
        consecutive_failures = 0
        max_consecutive_failures = 5
        next_interval = self.renew_interval

        while True:
            try:
                await asyncio.sleep(next_interval)
                _LOGGER.debug("Electrolux renew SSE event stream")

                # Validate token before reconnection to avoid using expired tokens
                # This is a medium-priority improvement to prevent websocket connection failures
                token_refreshed = True
                if hasattr(self.api, "_token_manager"):
                    token_manager = self.api._token_manager
                    if not token_manager.is_token_valid():
                        _LOGGER.debug("Token invalid/expiring before websocket renewal, triggering refresh")
                        try:
                            # Give refresh up to 30 seconds to complete
                            token_refreshed = await asyncio.wait_for(token_manager.refresh_token(), timeout=30.0)
                            if not token_refreshed:
                                _LOGGER.warning(
                                    "Token refresh returned False before websocket renewal — skipping reconnect"
                                )
                        except TimeoutError:
                            _LOGGER.warning("Token refresh timed out before websocket renewal")
                            token_refreshed = False
                        except Exception as ex:
                            _LOGGER.warning(f"Token refresh failed before websocket renewal: {ex}")
                            token_refreshed = False

                if token_refreshed:
                    # Cancel existing SSE task before disconnecting
                    # Note: util.py watch_for_appliance_state_updates handles kill-before-restart,
                    # but we still need to disconnect here for renewal

                    # Disconnect and reconnect with timeout
                    try:
                        await asyncio.wait_for(
                            self.api.disconnect_websocket(),
                            timeout=WEBSOCKET_DISCONNECT_TIMEOUT,
                        )
                        await asyncio.wait_for(self.listen_websocket(), timeout=UPDATE_TIMEOUT)
                        consecutive_failures = 0  # Reset on success
                        next_interval = self.renew_interval
                    except TimeoutError:
                        _LOGGER.warning("Timeout during websocket renewal")
                        consecutive_failures += 1
                    except Exception as ex:
                        _LOGGER.error("Error during websocket renewal: %s", ex)
                        consecutive_failures += 1
                else:
                    consecutive_failures += 1

                # If renewal or token refresh failed, use short/bounded retry delay instead of 2h renew_interval
                if consecutive_failures > 0:
                    if consecutive_failures >= max_consecutive_failures:
                        _LOGGER.warning(
                            "SSE reconnection failed %d times in a row — backing off for %ds before retry",
                            consecutive_failures,
                            WEBSOCKET_BACKOFF_DELAY,
                        )
                        next_interval = WEBSOCKET_BACKOFF_DELAY
                        consecutive_failures = 0
                    else:
                        next_interval = WEBSOCKET_RETRY_DELAY

            except asyncio.CancelledError:
                _LOGGER.debug("Websocket renewal cancelled")
                raise
            except Exception as ex:
                _LOGGER.error(f"Electrolux renew SSE failed {ex}")
                next_interval = WEBSOCKET_RETRY_DELAY

    async def close_websocket(self):
        """Close SSE event stream."""
        # Cancel renewal task
        if self.renew_task and not self.renew_task.done():
            self.renew_task.cancel()
            try:
                await asyncio.wait_for(self.renew_task, timeout=TASK_CANCEL_TIMEOUT)
            except TASK_CANCEL_EXCEPTIONS:
                _LOGGER.debug("Electrolux renewal task cancelled/timeout during close")

        # Cancel the SSE listen task
        if self.listen_task and not self.listen_task.done():
            self.listen_task.cancel()
            try:
                await asyncio.wait_for(self.listen_task, timeout=TASK_CANCEL_TIMEOUT)
            except TASK_CANCEL_EXCEPTIONS:
                _LOGGER.debug("SSE listen task cancelled/timeout during close")

        # Cancel all deferred tasks.
        # Build the union of both tracking structures to handle any edge case where
        # a task appears in _deferred_tasks_by_appliance but not in _deferred_tasks.
        all_deferred = set(self._deferred_tasks)
        all_deferred.update(self._deferred_tasks_by_appliance.values())
        for task in all_deferred:
            if not task.done():
                task.cancel()
        if all_deferred:
            await asyncio.gather(*all_deferred, return_exceptions=True)
        self._deferred_tasks.clear()
        self._deferred_tasks_by_appliance.clear()

        # Cancel all pending state-refresh tasks (memory leak if left running)
        refresh_tasks = list(self._pending_state_refresh_tasks.values())
        for task in refresh_tasks:
            if not task.done():
                task.cancel()
        if refresh_tasks:
            await asyncio.gather(*refresh_tasks, return_exceptions=True)
        self._pending_state_refresh_tasks.clear()

        pending_sse_resync_task = getattr(self, "_pending_sse_resync_task", None)
        if pending_sse_resync_task and not pending_sse_resync_task.done():
            pending_sse_resync_task.cancel()
            await asyncio.gather(pending_sse_resync_task, return_exceptions=True)
        self._pending_sse_resync_task = None

        sse_monitor_task = getattr(self, "_sse_stall_monitor_task", None)
        if sse_monitor_task and not sse_monitor_task.done():
            sse_monitor_task.cancel()
            await asyncio.gather(sse_monitor_task, return_exceptions=True)
        self._sse_stall_monitor_task = None

        time_to_end_monitor_task = getattr(self, "_time_to_end_monitor_task", None)
        if time_to_end_monitor_task and not time_to_end_monitor_task.done():
            time_to_end_monitor_task.cancel()
            await asyncio.gather(time_to_end_monitor_task, return_exceptions=True)
        self._time_to_end_monitor_task = None

        sse_retry_task = getattr(self, "_sse_retry_task", None)
        if sse_retry_task and not sse_retry_task.done():
            sse_retry_task.cancel()
            await asyncio.gather(sse_retry_task, return_exceptions=True)
        self._sse_retry_task = None
        api_health_monitor_task = getattr(self, "_api_health_monitor_task", None)
        if api_health_monitor_task and not api_health_monitor_task.done():
            api_health_monitor_task.cancel()
            await asyncio.gather(api_health_monitor_task, return_exceptions=True)
        self._api_health_monitor_task = None

        debounce_task = getattr(self, "_sse_disconnect_debounce_task", None)
        if debounce_task and not debounce_task.done():
            debounce_task.cancel()
            await asyncio.gather(debounce_task, return_exceptions=True)
        self._sse_disconnect_debounce_task = None

        self._sse_connected = False
        self._sse_connection_state = "disconnected"

        # Close API connection - util.py handles SSE stream cleanup
        try:
            await asyncio.wait_for(self.api.close(), timeout=API_DISCONNECT_TIMEOUT)
        except (TimeoutError, Exception) as ex:
            if isinstance(ex, asyncio.TimeoutError):
                _LOGGER.debug("Electrolux API close timeout")
            else:
                _LOGGER.error(f"Electrolux close SSE failed {ex}")

    async def setup_entities(self):
        """Configure entities."""
        _LOGGER.debug("Electrolux setup_entities")
        appliances = Appliances({})
        self.data = {"appliances": appliances}
        self._appliances_cache = appliances  # Cache for hot path
        try:
            appliances_list = await self.api.get_appliances_list()
            if appliances_list is None:
                _LOGGER.error("Electrolux unable to retrieve appliances list. Cancelling setup")
                raise ConfigEntryNotReady("Electrolux unable to retrieve appliances list. Cancelling setup")
            _LOGGER.debug(f"Electrolux get_appliances_list {self.api} {json.dumps(appliances_list)}")

            # Process appliances concurrently to reduce setup time
            appliance_tasks = []
            for appliance_json in appliances_list:
                appliance_id = appliance_json.get("applianceId")
                if appliance_id:
                    task = self._setup_single_appliance(appliance_json)
                    appliance_tasks.append(task)

            # Wait for all appliance setup tasks with a global timeout
            try:
                await asyncio.wait_for(
                    asyncio.gather(*appliance_tasks, return_exceptions=True),
                    timeout=30.0,  # Total timeout for all appliances
                )
            except TimeoutError:
                _LOGGER.warning("Timeout setting up appliances, cancelling pending tasks")
                # asyncio.wait_for already cancelled the gather and its internal
                # tasks; nothing more to do here.

        except asyncio.CancelledError:
            _LOGGER.debug("Electrolux setup_entities cancelled")
            raise
        except Exception as exception:
            _LOGGER.debug("setup_entities: %s", exception)
            raise UpdateFailed from exception
        return self.data

    async def _setup_single_appliance(self, appliance_json: dict[str, Any]) -> None:
        """Setup a single appliance concurrently."""
        # Extract metadata always available from the list API response.
        # These are used when state/info API calls time out so that the
        # minimal appliance still has the correct type (and therefore the
        # correct catalog entities, e.g. timeToEnd for washers).
        _appliance_type_hint: str | None = appliance_json.get("applianceType")
        _model_hint: str = appliance_json.get("applianceData", {}).get("modelName") or "Unknown"

        try:
            appliance_id = appliance_json.get("applianceId")
            connection_status = appliance_json.get("connectionState")
            appliance_name = appliance_json.get("applianceData", {}).get("applianceName")

            # Track timing for diagnostics
            start_time = self.hass.loop.time()

            # Make concurrent API calls for this appliance
            info_task = asyncio.create_task(
                asyncio.wait_for(
                    self.api.get_appliances_info([appliance_id]),
                    timeout=APPLIANCE_STATE_TIMEOUT,
                )
            )
            state_task = asyncio.create_task(
                asyncio.wait_for(
                    self.api.get_appliance_state(appliance_id),
                    timeout=APPLIANCE_STATE_TIMEOUT,
                )
            )
            capabilities_task = asyncio.create_task(
                asyncio.wait_for(
                    self.api.get_appliance_capabilities(appliance_id),
                    timeout=APPLIANCE_CAPABILITY_TIMEOUT,
                )
            )

            # Wait for info and state (required), capabilities optional
            try:
                appliance_infos, appliance_state = await asyncio.gather(
                    info_task,
                    state_task,
                    return_exceptions=False,
                )

                elapsed = self.hass.loop.time() - start_time
                _LOGGER.debug(
                    "Appliance %s required data fetched in %.2f seconds",
                    appliance_id,
                    elapsed,
                )
            except (ConnectionError, TimeoutError) as ex:
                # Enhanced diagnostic logging for network issues
                elapsed = self.hass.loop.time() - start_time
                error_type = type(ex).__name__
                _LOGGER.warning(
                    "Network error getting required data for appliance %s (%s) after %.2f seconds: %s - %s",
                    appliance_id,
                    appliance_name or "Unknown",
                    elapsed,
                    error_type,
                    ex,
                )

                # Log which specific API calls failed
                info_status = (
                    "completed"
                    if info_task.done() and not info_task.exception()
                    else ("failed" if info_task.done() else "pending")
                )
                state_status = (
                    "completed"
                    if state_task.done() and not state_task.exception()
                    else ("failed" if state_task.done() else "pending")
                )

                _LOGGER.debug(
                    "Appliance %s setup failure details - get_appliances_info: %s, get_appliance_state: %s",
                    appliance_id,
                    info_status,
                    state_status,
                )

                # Log individual task exceptions for more context
                if info_task.done() and info_task.exception():
                    _LOGGER.debug(
                        "get_appliances_info exception for %s: %s",
                        appliance_id,
                        info_task.exception(),
                    )
                if state_task.done() and state_task.exception():
                    _LOGGER.debug(
                        "get_appliance_state exception for %s: %s",
                        appliance_id,
                        state_task.exception(),
                    )

                _LOGGER.info(
                    "Appliance %s will be created with minimal data and populated during next update cycle (within 6 hours)",
                    appliance_id,
                )

                # Cleanup ALL pending tasks for this appliance with improved pattern
                await self._cleanup_appliance_tasks([info_task, state_task, capabilities_task], appliance_id)

                # Create minimal appliance entry so it can be populated during update cycle
                # This prevents permanent loss of appliance due to transient network errors
                if not appliance_id:
                    _LOGGER.error("Cannot create minimal appliance without appliance_id")
                    return

                minimal_state = {
                    "properties": {
                        "reported": {
                            "applianceInfo": {"applianceType": _appliance_type_hint},
                        }
                    },
                    "connectionState": "disconnected",
                    "connectivityState": "disconnected",
                }

                appliance = Appliance(
                    coordinator=self,
                    pnc_id=appliance_id,
                    name=appliance_name or "Unknown",
                    brand="Electrolux",
                    model=_model_hint,
                    state=cast(ApplianceState, minimal_state),
                    appliance_type=_appliance_type_hint,
                )

                # Thread-safe addition to appliances dict
                async with self._appliances_lock:
                    self.data["appliances"].appliances[appliance_id] = appliance

                # CRITICAL: Call setup() even for minimal appliances
                # This creates entities from catalog so they persist as "unavailable"
                # instead of being removed entirely from HA
                appliance.setup(
                    ElectroluxLibraryEntity(
                        name=appliance_name or "Unknown",
                        status="disconnected",
                        state=minimal_state,
                        appliance_info={},
                        capabilities={},
                    )
                )

                _LOGGER.debug(
                    "Created minimal appliance entry for %s (%s) with catalog entities, will populate during next 6-hour update cycle",
                    appliance_id,
                    appliance_name or "Unknown",
                )
                return
            except Exception as ex:
                # Enhanced diagnostic logging for unexpected errors
                elapsed = self.hass.loop.time() - start_time
                error_type = type(ex).__name__
                _LOGGER.warning(
                    "Unexpected error getting required data for appliance %s (%s) after %.2f seconds: %s - %s",
                    appliance_id,
                    appliance_name or "Unknown",
                    elapsed,
                    error_type,
                    ex,
                )

                # Log which specific API calls failed
                info_status = (
                    "completed"
                    if info_task.done() and not info_task.exception()
                    else ("failed" if info_task.done() else "pending")
                )
                state_status = (
                    "completed"
                    if state_task.done() and not state_task.exception()
                    else ("failed" if state_task.done() else "pending")
                )

                _LOGGER.debug(
                    "Appliance %s setup failure details - get_appliances_info: %s, get_appliance_state: %s",
                    appliance_id,
                    info_status,
                    state_status,
                )

                # Log individual task exceptions with stack trace for unexpected errors
                if info_task.done() and info_task.exception():
                    _LOGGER.debug(
                        "get_appliances_info exception for %s: %s",
                        appliance_id,
                        info_task.exception(),
                        exc_info=info_task.exception(),
                    )
                if state_task.done() and state_task.exception():
                    _LOGGER.debug(
                        "get_appliance_state exception for %s: %s",
                        appliance_id,
                        state_task.exception(),
                        exc_info=state_task.exception(),
                    )

                # Cleanup ALL pending tasks for this appliance with improved pattern
                await self._cleanup_appliance_tasks([info_task, state_task, capabilities_task], appliance_id)
                return

            # Try to get capabilities
            appliance_capabilities = None
            try:
                appliance_capabilities = await capabilities_task
            except Exception as ex:
                _LOGGER.warning(
                    "Could not get capabilities for appliance %s (%s): %s - %s. "
                    "Will retry automatically on the next update cycle.",
                    appliance_id,
                    appliance_name or "Unknown",
                    type(ex).__name__,
                    ex,
                )
                if appliance_id:
                    self._pending_capability_retry.add(appliance_id)
                    self._schedule_capability_retry()

            # Process appliance data
            appliance_info = appliance_infos[0] if appliance_infos else None
            appliance_model = appliance_info.get("model") if appliance_info else ""
            if not appliance_model:
                appliance_model = appliance_json.get("applianceData", {}).get("modelName", "")
            brand = appliance_info.get("brand") if appliance_info else ""
            if not brand:
                brand = "Electrolux"
            serial_number = appliance_info.get("serial_number") if appliance_info else None

            # Create appliance object
            if not appliance_id:
                _LOGGER.error("Missing appliance_id for appliance, skipping")
                return

            appliance = Appliance(
                coordinator=self,
                pnc_id=appliance_id,
                name=appliance_name or "Unknown",
                brand=brand,
                model=appliance_model,
                state=cast(ApplianceState, appliance_state),
                serial_number=serial_number,
                appliance_type=_appliance_type_hint,
            )

            # Thread-safe addition to appliances dict
            async with self._appliances_lock:
                self.data["appliances"].appliances[appliance_id] = appliance

            appliance.setup(
                ElectroluxLibraryEntity(
                    name=appliance_name or "Unknown",
                    status=connection_status or "unknown",
                    state=appliance_state,
                    appliance_info=appliance_info or {},
                    capabilities=appliance_capabilities or {},
                )
            )

            _LOGGER.debug("Successfully set up appliance %s", appliance_id)

        except (KeyError, ValueError, TypeError, AttributeError) as ex:
            # Data validation/processing error after successful API calls
            # Create minimal appliance entry to prevent loss
            error_type = type(ex).__name__
            failed_appliance_id = appliance_json.get("applianceId")
            failed_appliance_name = appliance_json.get("applianceData", {}).get("applianceName")

            _LOGGER.warning(
                "Data validation error setting up appliance %s (%s): %s - %s",
                failed_appliance_id,
                failed_appliance_name or "Unknown",
                error_type,
                ex,
            )

            # Create minimal appliance entry if we have an ID
            if failed_appliance_id:
                try:
                    minimal_state = {
                        "properties": {
                            "reported": {
                                "applianceInfo": {"applianceType": _appliance_type_hint},
                            }
                        },
                        "connectionState": "disconnected",
                        "connectivityState": "disconnected",
                    }

                    minimal_appliance = Appliance(
                        coordinator=self,
                        pnc_id=failed_appliance_id,
                        name=failed_appliance_name or "Unknown",
                        brand="Electrolux",
                        model=_model_hint,
                        state=cast(ApplianceState, minimal_state),
                        appliance_type=_appliance_type_hint,
                    )

                    async with self._appliances_lock:
                        self.data["appliances"].appliances[failed_appliance_id] = minimal_appliance

                    # CRITICAL: Call setup() even for minimal appliances
                    # This creates entities from catalog so they persist as "unavailable"
                    # instead of being removed entirely from HA
                    minimal_appliance.setup(
                        ElectroluxLibraryEntity(
                            name=failed_appliance_name or "Unknown",
                            status="disconnected",
                            state=minimal_state,
                            appliance_info={},
                            capabilities={},
                        )
                    )

                    _LOGGER.info(
                        "Created minimal appliance entry for %s (%s) after data validation error with catalog entities, "
                        "will populate during next update cycle (within 6 hours)",
                        failed_appliance_id,
                        failed_appliance_name or "Unknown",
                    )
                except Exception as create_ex:
                    _LOGGER.error(
                        "Failed to create minimal appliance entry for %s: %s",
                        failed_appliance_id,
                        create_ex,
                    )

        except (ConnectionError, TimeoutError) as ex:
            # Network error during object creation or setup() call
            # Create minimal appliance entry to prevent loss
            error_type = type(ex).__name__
            failed_appliance_id = appliance_json.get("applianceId")
            failed_appliance_name = appliance_json.get("applianceData", {}).get("applianceName")

            _LOGGER.warning(
                "Network error during setup finalization for appliance %s (%s): %s - %s",
                failed_appliance_id,
                failed_appliance_name or "Unknown",
                error_type,
                ex,
            )

            # Create minimal appliance entry if we have an ID
            if failed_appliance_id:
                try:
                    minimal_state = {
                        "properties": {
                            "reported": {
                                "applianceInfo": {"applianceType": _appliance_type_hint},
                            }
                        },
                        "connectionState": "disconnected",
                        "connectivityState": "disconnected",
                    }

                    minimal_appliance = Appliance(
                        coordinator=self,
                        pnc_id=failed_appliance_id,
                        name=failed_appliance_name or "Unknown",
                        brand="Electrolux",
                        model=_model_hint,
                        state=cast(ApplianceState, minimal_state),
                        appliance_type=_appliance_type_hint,
                    )

                    async with self._appliances_lock:
                        self.data["appliances"].appliances[failed_appliance_id] = minimal_appliance

                    # CRITICAL: Call setup() even for minimal appliances
                    # This creates entities from catalog so they persist as "unavailable"
                    # instead of being removed entirely from HA
                    minimal_appliance.setup(
                        ElectroluxLibraryEntity(
                            name=failed_appliance_name or "Unknown",
                            status="disconnected",
                            state=minimal_state,
                            appliance_info={},
                            capabilities={},
                        )
                    )

                    _LOGGER.info(
                        "Created minimal appliance entry for %s (%s) after network error with catalog entities, "
                        "will populate during next update cycle (within 6 hours)",
                        failed_appliance_id,
                        failed_appliance_name or "Unknown",
                    )
                except Exception as create_ex:
                    _LOGGER.error(
                        "Failed to create minimal appliance entry for %s: %s",
                        failed_appliance_id,
                        create_ex,
                    )

        except Exception as ex:
            # Unexpected error - still create minimal entry to prevent loss
            error_type = type(ex).__name__
            failed_appliance_id = appliance_json.get("applianceId")
            failed_appliance_name = appliance_json.get("applianceData", {}).get("applianceName")

            _LOGGER.exception(
                "Unexpected error setting up appliance %s (%s): %s",
                failed_appliance_id,
                failed_appliance_name or "Unknown",
                error_type,
            )

            # Create minimal appliance entry if we have an ID
            if failed_appliance_id:
                try:
                    minimal_state = {
                        "properties": {
                            "reported": {
                                "applianceInfo": {"applianceType": _appliance_type_hint},
                            }
                        },
                        "connectionState": "disconnected",
                        "connectivityState": "disconnected",
                    }

                    minimal_appliance = Appliance(
                        coordinator=self,
                        pnc_id=failed_appliance_id,
                        name=failed_appliance_name or "Unknown",
                        brand="Electrolux",
                        model=_model_hint,
                        state=cast(ApplianceState, minimal_state),
                        appliance_type=_appliance_type_hint,
                    )

                    async with self._appliances_lock:
                        self.data["appliances"].appliances[failed_appliance_id] = minimal_appliance

                    _LOGGER.info(
                        "Created minimal appliance entry for %s (%s) after unexpected error, "
                        "will populate during next update cycle (within 6 hours)",
                        failed_appliance_id,
                        failed_appliance_name or "Unknown",
                    )
                except Exception as create_ex:
                    _LOGGER.error(
                        "Failed to create minimal appliance entry for %s: %s",
                        failed_appliance_id,
                        create_ex,
                    )

    async def _async_update_data(self) -> dict[str, Any]:
        """Update data for all appliances concurrently."""
        # Check if auth has failed and trigger reauth
        if hasattr(self.api, "_auth_failed") and self.api._auth_failed:
            _LOGGER.debug("Auth failure detected, triggering reauth")
            raise ConfigEntryAuthFailed("Authentication failed - please reauthenticate")

        if self.data is None:
            _LOGGER.warning("Coordinator data not initialized, skipping update")
            return {"appliances": Appliances({})}
        appliances: Appliances = self.data.get("appliances")  # type: ignore[assignment,union-attr]
        app_dict = appliances.get_appliances()

        if not app_dict:
            return self.data

        async def _update_single(app_id: str, app_obj) -> tuple[bool, bool]:
            """Returns (success, came_online) tuple."""
            try:
                # Use a strict timeout for the background refresh
                status = await asyncio.wait_for(self.api.get_appliance_state(app_id), timeout=UPDATE_TIMEOUT)
                self._apply_rest_status(app_obj, status)

                # Track connectivity transitions for SSE restart logic
                old_state = self._last_known_connectivity.get(app_id)
                new_state = status.get("connectivityState", "connected")  # Default to connected if not specified

                # Check if this appliance just came online
                came_online = old_state == "disconnected" and new_state == "connected"

                # Mark as connected since we successfully got state from API
                app_obj.state["connectivityState"] = new_state

                # Update our memory for next check
                self._last_known_connectivity[app_id] = new_state

                # Update last seen time for successful updates
                self._last_update_times[app_id] = self.hass.loop.time()
                return True, came_online  # Success + transition info
            except asyncio.CancelledError:
                raise
            except Exception as ex:
                if is_forbidden_resource_error(ex):
                    _LOGGER.warning(
                        "Appliance %s is not registered or temporarily unowned (FORBIDDEN_RESOURCE); marking disconnected: %s",
                        app_id,
                        ex,
                    )
                    app_obj.state["connectivityState"] = "disconnected"
                    self._last_known_connectivity[app_id] = "disconnected"
                    return False, False

                # Check if this is an authentication error - these should still fail the update
                if is_auth_error(ex):
                    _LOGGER.warning(f"[AUTH-DEBUG] Authentication error during data update: {ex}")
                    # Increment consecutive auth failure counter
                    self._consecutive_auth_failures += 1
                    _LOGGER.warning(
                        f"[AUTH-DEBUG] Consecutive auth failures: {self._consecutive_auth_failures}/{self._auth_failure_threshold}"
                    )

                    # Only create repair issue after threshold is exceeded
                    # This allows token manager's automatic refresh to recover first
                    if self._consecutive_auth_failures >= self._auth_failure_threshold:
                        _LOGGER.error(
                            f"[AUTH-DEBUG] Auth failure threshold exceeded ({self._auth_failure_threshold}), creating repair issue"
                        )
                        if self.config_entry is not None:
                            entry_id = self.config_entry.entry_id
                            entry_title = self.config_entry.title
                        else:
                            entry_id = "<unknown>"
                            entry_title = "<unknown>"

                        issue_registry.async_create_issue(
                            self.hass,
                            DOMAIN,
                            f"invalid_refresh_token_{entry_id}",
                            is_fixable=True,
                            severity=issue_registry.IssueSeverity.ERROR,
                            translation_key="invalid_refresh_token",
                            translation_placeholders={"entry_title": entry_title},
                        )
                        raise ConfigEntryAuthFailed("Token expired or invalid") from ex
                    else:
                        _LOGGER.info(
                            f"[AUTH-DEBUG] Auth failure {self._consecutive_auth_failures}/{self._auth_failure_threshold}, "
                            f"allowing token manager to retry before creating repair"
                        )
                        # Return failure but don't raise - let token manager handle it
                        return False, False
                # For other errors, just log and return failure
                _LOGGER.warning(f"Failed to update {app_id} during refresh: {ex}")
                return False, False  # Failure + no transition

        # Run all updates concurrently
        results = await asyncio.gather(
            *(_update_single(aid, aobj) for aid, aobj in app_dict.items()),
            return_exceptions=True,
        )

        # Process results
        successful = 0
        newly_online_appliances = []
        other_errors = []

        _LOGGER.debug("Update results: %s", results)

        keys_list = list(app_dict.keys())
        for i, result in enumerate(results):
            app_id = keys_list[i]
            if isinstance(result, tuple) and len(result) == 2:
                success, came_online = result
                if success:
                    successful += 1
                    if came_online:
                        newly_online_appliances.append(app_id)
                        _LOGGER.info(f"Appliance {app_id} came back online!")
                else:
                    other_errors.append(f"{app_id}: Update failed")
            elif isinstance(result, ConfigEntryAuthFailed):
                # Re-raise auth errors immediately to trigger re-auth flow
                raise result
            elif isinstance(result, Exception):
                # Capture the actual exception message
                other_errors.append(f"{app_id}: {type(result).__name__}: {result!s}")
            else:
                # Fallback for unexpected result types
                other_errors.append(f"{app_id}: Unexpected result: {result}")

        # Reset auth failure counter if ANY update succeeded
        # This means token refresh is working, any failures were temporary
        if successful > 0:
            if self._consecutive_auth_failures > 0:
                _LOGGER.info(
                    f"[AUTH-DEBUG] Updates succeeded, resetting auth failure counter "
                    f"(was {self._consecutive_auth_failures})"
                )
                self._consecutive_auth_failures = 0

            # API is reachable — retry capabilities for any appliances whose initial
            # fetch failed at startup.  We only attempt this when state polling succeeds
            # so we don't hammer a still-unavailable API.
            if getattr(self, "_pending_capability_retry", None):
                self._schedule_capability_retry()

        # Trigger SSE restart if appliances came back online
        if newly_online_appliances and self._can_restart_sse():
            _LOGGER.info(f"Restarting SSE stream to include {len(newly_online_appliances)} newly online appliance(s)")
            try:
                # Disconnect existing SSE
                await asyncio.wait_for(
                    self.api.disconnect_websocket(),
                    timeout=WEBSOCKET_DISCONNECT_TIMEOUT,
                )
                # Reconnect with updated appliance list
                await asyncio.wait_for(self.listen_websocket(), timeout=UPDATE_TIMEOUT)
                _LOGGER.debug("SSE stream restarted successfully for newly online appliances")
            except Exception as ex:
                _LOGGER.warning(f"Failed to restart SSE stream for newly online appliances: {ex}")
                # Don't raise - this is not critical, normal renewal will handle it

        # Watchdog for silent stalls: stream appears connected but no incremental
        # messages have arrived for a long period while at least one appliance is online.
        await self._restart_sse_if_stalled(app_dict)

        # Improved logging for the failure case
        if successful == 0 and len(app_dict) > 0:
            error_detail = "; ".join(other_errors) if other_errors else "Unknown internal error"
            _LOGGER.error(f"All appliance updates failed. Errors: [{error_detail}]")
            raise UpdateFailed(f"All appliance updates failed: {error_detail}")

        # Log partial failures
        if other_errors:
            _LOGGER.debug(f"Some appliances failed to update ({successful}/{len(app_dict)} successful)")

        # Periodically clean up removed appliances (once per day)
        current_time = self.hass.loop.time()
        if current_time - getattr(self, "_last_cleanup_time", 0) > CLEANUP_INTERVAL:  # 24 hours
            _LOGGER.debug("Running periodic appliance cleanup")
            await self.cleanup_removed_appliances()
            self._last_cleanup_time = int(current_time)

        # Note: Appliances are not marked offline based on update timeouts.
        # Connectivity is determined by explicit "connectivityState" messages
        # or API polling failures. Idle appliances that don't send updates
        # remain marked as connected.

        # Return a new dict to ensure coordinator detects change and notifies entities
        # Without this, returning the same object reference prevents entity updates
        return dict(self.data)

    @staticmethod
    def _sse_backoff_seconds(restarts: int) -> float:
        """Calculate progressive exponential backoff in seconds for SSE restarts."""
        return min(
            SSE_RESTART_BASE_COOLDOWN * min(2**restarts, 120),
            SSE_RESTART_MAX_COOLDOWN,
        )

    def handle_sse_stream_failure(self, error: Exception | None = None) -> None:
        """Handle background SSE stream failures (e.g. get_livestream_config failure) by applying progressive backoff."""
        if not self.hass or not self.hass.is_running:
            return

        # Cancel any existing scheduled retry task
        pending = getattr(self, "_sse_retry_task", None)
        if pending and not pending.done():
            pending.cancel()

        self._consecutive_sse_restarts += 1
        backoff = self._sse_backoff_seconds(self._consecutive_sse_restarts)
        err_msg = str(error) if error else "stream ended unexpectedly"

        _LOGGER.warning(
            "[STREAM-SETUP] Stream initialization failed (%s). Retrying in %0.1fs (attempt %d)",
            err_msg,
            backoff,
            self._consecutive_sse_restarts,
        )

        self._sse_retry_task = self.hass.async_create_task(
            self._delayed_sse_retry(backoff),
            name=f"{DOMAIN}-sse-stream-retry",
        )

    async def _delayed_sse_retry(self, delay: float) -> None:
        """Retry starting the SSE stream after backoff delay."""
        try:
            await asyncio.sleep(delay)
            _LOGGER.debug(
                "Executing scheduled SSE stream setup retry (attempt %d)",
                self._consecutive_sse_restarts,
            )
            # Clear retry task reference before calling listen_websocket so it doesn't cancel itself
            self._sse_retry_task = None
            await self.listen_websocket()
        except asyncio.CancelledError:
            _LOGGER.debug("Scheduled SSE stream setup retry cancelled")
            raise
        except Exception as ex:
            _LOGGER.warning("Scheduled SSE stream setup retry failed: %s", ex)
        finally:
            if getattr(self, "_sse_retry_task", None) is asyncio.current_task():
                self._sse_retry_task = None

    @staticmethod
    def _attribute_values_differ(val1: Any, val2: Any) -> bool:
        """Compare two attribute values for equality, safely handling numerics, booleans, strings, and nulls."""
        if val1 == val2:
            return False
        if val1 is None or val2 is None:
            return True
        if isinstance(val1, bool) or isinstance(val2, bool):
            return str(val1).lower() != str(val2).lower()
        try:
            return float(val1) != float(val2)
        except ValueError, TypeError:
            pass
        return str(val1).strip() != str(val2).strip()

    async def _restart_sse_if_stalled(self, app_dict: dict[str, Any]) -> None:
        """Restart SSE if stream is stale while at least one appliance is connected."""
        sse_task = getattr(self.api, "_sse_task", None)
        if not sse_task or sse_task.done():
            _LOGGER.debug("SSE stall check skipped: SSE task is not running")
            return

        connected_apps = {
            aid: app
            for aid, app in app_dict.items()
            if str(app.state.get("connectivityState", "")).lower() == STATE_CONNECTED
        }
        if not connected_apps:
            _LOGGER.debug("SSE stall check skipped: no connected appliances")
            return

        now = self.hass.loop.time()
        age = now - self._last_sse_message_time if self._last_sse_message_time > 0 else float("inf")

        if age <= SSE_STALL_THRESHOLD:
            _LOGGER.debug(
                "SSE stall check: healthy (last message %.1fs ago, threshold %.1fs)",
                age,
                SSE_STALL_THRESHOLD,
            )
            return

        # Cooldown guard: do not probe server during exponential backoff window
        effective_cooldown = self._sse_backoff_seconds(self._consecutive_sse_restarts)
        if now - self._last_sse_restart_time <= effective_cooldown:
            _LOGGER.debug(
                "SSE stall check skipped: restart cooldown is active (%.1fs elapsed, cooldown %.1fs)",
                now - self._last_sse_restart_time,
                effective_cooldown,
            )
            return

        async def _probe(aid: str) -> tuple[str, Any]:
            try:
                state = await asyncio.wait_for(
                    self.api.get_appliance_state(aid),
                    timeout=UPDATE_TIMEOUT,
                )
                return aid, state
            except Exception as ex:
                return aid, ex

        probe_results = await asyncio.gather(*(_probe(aid) for aid in connected_apps))

        desync_detected = False
        desync_reason = None
        verified_count = 0

        for aid, res in probe_results:
            app = connected_apps[aid]

            if isinstance(res, Exception):
                if is_auth_error(res):
                    _LOGGER.warning("SSE silence probe detected authentication failure for %s: %s", aid, res)
                    self._consecutive_auth_failures += 1
                    desync_detected = True
                    desync_reason = f"authentication failure on {aid}: {res}"
                    break
                _LOGGER.debug("SSE silence check: unable to query state for %s: %s", aid, res)
                continue

            if not isinstance(res, dict):
                _LOGGER.debug("SSE silence check: invalid response format for %s: %s", aid, type(res))
                continue

            remote_reported = res.get("properties", {}).get("reported")
            if not isinstance(remote_reported, dict) or not remote_reported:
                _LOGGER.debug("SSE silence check: empty or missing reported properties for %s", aid)
                continue

            verified_count += 1
            local_reported = (
                app.reported_state if hasattr(app, "reported_state") and isinstance(app.reported_state, dict) else {}
            )

            for attr in ApplianceDesyncAttribute:
                key = attr.value
                remote_has = key in remote_reported
                local_has = key in local_reported

                if not remote_has and not local_has:
                    continue

                remote_val = remote_reported.get(key)
                local_val = local_reported.get(key)

                if self._attribute_values_differ(remote_val, local_val):
                    desync_detected = True
                    desync_reason = f"{aid} {key}: remote={remote_val} vs local={local_val}"
                    break

            if desync_detected:
                break

        # Symmetrical verification: retain socket if all connected appliances match cloud state
        if not desync_detected and verified_count == len(connected_apps) and verified_count > 0:
            _LOGGER.debug(
                "SSE silence check: all %d appliance(s) match cloud state (%.1fs quiet), stream healthy",
                verified_count,
                age,
            )
            self._last_sse_message_time = now
            return

        # Handle failed/partial verification: check fallback threshold to avoid permanent stall suppression
        if not desync_detected:
            if age > 2 * SSE_STALL_THRESHOLD:
                _LOGGER.warning(
                    "SSE stream silent for %.1fs (fallback threshold %.1fs exceeded) and REST verification unreachable (%d/%d verified) — forcing restart",
                    age,
                    2 * SSE_STALL_THRESHOLD,
                    verified_count,
                    len(connected_apps),
                )
                desync_detected = True
                desync_reason = f"persistent silence ({age:.1f}s) with unverified REST state"
            else:
                _LOGGER.debug(
                    "SSE silence check: partial or failed REST verification (%d/%d verified, %.1fs quiet), skipping restart",
                    verified_count,
                    len(connected_apps),
                    age,
                )
                return

        # Double-check restart cooldown before executing restart
        if not self._can_restart_sse():
            _LOGGER.debug(
                "SSE desync detected (%s) but restart cooldown is active",
                desync_reason,
            )
            return

        _LOGGER.warning(
            "SSE desync detected (%s, %.1fs since last message) — restarting stream",
            desync_reason,
            age,
        )
        self._consecutive_sse_restarts += 1
        self._last_sse_restart_log_count = getattr(self, "_last_sse_restart_log_count", 0) + 1

        backoff_seconds = self._sse_backoff_seconds(self._consecutive_sse_restarts)
        backoff_desc = f"{int(backoff_seconds)}s" if backoff_seconds < 60 else f"{backoff_seconds / 60:.1f}min"
        log_count = getattr(self, "_last_sse_restart_log_count", 0)
        if log_count <= 3 or log_count % 5 == 0:
            _LOGGER.info(
                "SSE watchdog initiating stream restart (restart #%d, backoff %s)",
                self._consecutive_sse_restarts,
                backoff_desc,
            )
        else:
            _LOGGER.debug(
                "SSE watchdog initiating stream restart (restart #%d)",
                self._consecutive_sse_restarts,
            )

        try:
            await asyncio.wait_for(
                self.api.disconnect_websocket(),
                timeout=WEBSOCKET_DISCONNECT_TIMEOUT,
            )
            await asyncio.wait_for(self.listen_websocket(), timeout=UPDATE_TIMEOUT)
            _LOGGER.info("SSE watchdog restart completed")
        except Exception as ex:
            _LOGGER.warning("SSE watchdog restart failed: %s", ex)

    def _schedule_capability_retry(self) -> None:
        """Ensure a background retry loop exists for appliances missing capabilities."""
        if not self._pending_capability_retry:
            return

        task = self._capability_retry_task
        if task is not None and not task.done():
            return

        self._capability_retry_task = self.hass.async_create_task(
            self._retry_missing_capabilities_loop(),
            name=f"{DOMAIN}-capability-retry",
        )

    async def _retry_missing_capabilities_loop(self) -> None:
        """Retry missing capabilities in the background until they recover or unload."""
        try:
            while self._pending_capability_retry:
                await asyncio.sleep(CAPABILITY_RETRY_DELAY)
                reloaded = await self._retry_missing_capabilities()
                if reloaded:
                    return
        finally:
            self._capability_retry_task = None

    async def _retry_missing_capabilities(self) -> bool:
        """Retry fetching capabilities for appliances whose initial startup fetch failed.

        Called from the update loop on every cycle while there are pending appliances.
        As soon as any appliance's capabilities become available (API recovered), an
        integration reload is scheduled so all entities are created correctly.
        """
        succeeded: set[str] = set()
        for app_id in list(self._pending_capability_retry):
            try:
                caps = await asyncio.wait_for(
                    self.api.get_appliance_capabilities(app_id),
                    timeout=APPLIANCE_CAPABILITY_TIMEOUT,
                )
                if caps:
                    succeeded.add(app_id)
                    _LOGGER.info(
                        "Capabilities recovered for appliance %s — scheduling reload to create entities",
                        app_id,
                    )
            except Exception as ex:
                _LOGGER.debug(
                    "Capability retry still failing for appliance %s: %s",
                    app_id,
                    ex,
                )

        if succeeded:
            self._pending_capability_retry -= succeeded
            _LOGGER.info(
                "Capabilities restored for %d appliance(s); triggering integration reload",
                len(succeeded),
            )
            if self.config_entry is not None:
                # Schedule asynchronously so we don't reload while still inside the
                # update cycle (which would cancel this coordinator mid-execution).
                self.hass.async_create_task(self.hass.config_entries.async_reload(self.config_entry.entry_id))
            return True

        return False

    async def async_cancel_capability_retry(self) -> None:
        """Cancel any background capability retry task during unload."""
        task = self._capability_retry_task
        if task is None or task.done():
            return

        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    def _can_restart_sse(self) -> bool:
        """Check if we can restart SSE (debounced with progressive exponential backoff).

        Uses progressive exponential backoff based on consecutive restarts:
        restarts start fast (15s, 30s, 60s, 120s...) for quick recovery from transient
        glitches, and scale up to 30 minutes during sustained outages to avoid hammering
        the server and spamming logs.
        """
        current_time = self.hass.loop.time()
        effective_cooldown = self._sse_backoff_seconds(self._consecutive_sse_restarts)

        if current_time - self._last_sse_restart_time > effective_cooldown:
            self._last_sse_restart_time = current_time
            return True
        return False

    async def cleanup_removed_appliances(self) -> None:
        """Remove appliances that no longer exist in the account."""
        try:
            # Get current appliance list from API
            appliances_list = await self.api.get_appliances_list()
            if not appliances_list:
                # If API returns None/empty, don't remove appliances - this could be a temporary API issue
                _LOGGER.debug(
                    "API returned no appliances list, skipping cleanup to avoid removing appliances due to temporary issues"
                )
                return

            # Validate that we got a proper list with at least some appliances
            # If the API returns an empty list when we have appliances, it might be an error
            if self.data and self.data.get("appliances") and len(self.data["appliances"].appliances) > 0:
                # We have tracked appliances but API returned empty list - this could be an API issue
                # Only proceed with cleanup if we're confident the list is valid
                if len(appliances_list) == 0:
                    _LOGGER.warning(
                        "API returned empty appliance list while tracking appliances - skipping cleanup to prevent accidental removal"
                    )
                    return

            # Get current appliance IDs
            current_ids = set()
            for appliance_json in appliances_list:
                if appliance_id := appliance_json.get("applianceId"):
                    current_ids.add(appliance_id)

            # Get appliances we're tracking
            if self.data is None:
                _LOGGER.warning("No coordinator data available for cleanup")
                return
            tracked_appliances = self.data.get("appliances")
            if not tracked_appliances:
                return

            tracked_ids = set(tracked_appliances.appliances.keys())

            # Find appliances that are not in the current API list
            missing_ids = tracked_ids - current_ids

            if missing_ids:
                # CRITICAL FIX: Don't remove disconnected/offline appliances
                # Only remove appliances that are truly deleted from account
                truly_removed_ids = []

                for appliance_id in missing_ids:
                    appliance = tracked_appliances.appliances.get(appliance_id)
                    if appliance:
                        connectivity = appliance.state.get("connectivityState", "").lower()
                        connection = appliance.state.get("connectionState", "").lower()

                        # If appliance is disconnected/offline, keep it (user may have unplugged it)
                        if connectivity == "disconnected" or connection == "disconnected":
                            _LOGGER.info(
                                f"Keeping offline appliance {appliance_id} (connectivity: {connectivity}, "
                                f"connection: {connection}) - not removing disconnected appliances"
                            )
                            continue

                        # If we don't have connectivity info or it's connected but missing from API,
                        # it's likely truly removed from account
                        truly_removed_ids.append(appliance_id)
                    else:
                        # No appliance object - safe to remove
                        truly_removed_ids.append(appliance_id)

                if truly_removed_ids:
                    _LOGGER.info(
                        f"Removing {len(truly_removed_ids)} appliances truly deleted from account: {truly_removed_ids}"
                    )

                    # Remove from tracking with lock protection
                    async with self._appliances_lock:
                        for appliance_id in truly_removed_ids:
                            removed = tracked_appliances.appliances.pop(appliance_id, None)
                            if removed:
                                _LOGGER.debug(f"Removed appliance {appliance_id} from tracking")

                    # Clean up tracking dictionaries to prevent memory leaks
                    for appliance_id in truly_removed_ids:
                        try:
                            self.api.remove_appliance_listeners(appliance_id)
                        except Exception as ex:
                            _LOGGER.warning("Failed to remove SSE listeners for appliance %s: %s", appliance_id, ex)
                        # Clean up update time tracking
                        self._last_update_times.pop(appliance_id, None)
                        # Clean up connectivity tracking
                        self._last_known_connectivity.pop(appliance_id, None)
                        # Clean up time tracking
                        self._last_time_to_end.pop(appliance_id, None)
                        self._last_time_to_end_seen.pop(appliance_id, None)
                        # Clean up remote control tracking
                        self._last_remote_control.pop(appliance_id, None)
                        # Clean up SSE value history (#233) - same leak precedent as #180
                        self._sse_value_history.pop(appliance_id, None)
                        self._commanded_value_history.pop(appliance_id, None)
                        # Cancel and clean up any deferred tasks
                        if appliance_id in self._deferred_tasks_by_appliance:
                            task = self._deferred_tasks_by_appliance.pop(appliance_id)
                            self._deferred_tasks.discard(task)
                            if not task.done():
                                task.cancel()
                        # Cancel and clean up any pending state-refresh tasks
                        if appliance_id in self._pending_state_refresh_tasks:
                            task = self._pending_state_refresh_tasks.pop(appliance_id)
                            if not task.done():
                                task.cancel()
                        _LOGGER.debug(f"Cleaned up tracking dictionaries for removed appliance {appliance_id}")

                    # Trigger entity registry cleanup
                    self.async_set_updated_data(self.data)
                else:
                    _LOGGER.debug(f"All {len(missing_ids)} missing appliances are offline/disconnected - keeping them")

        except Exception as ex:
            _LOGGER.debug("Error during appliance cleanup: %s", ex)

    async def perform_manual_sync(self, appliance_id: str, appliance_name: str) -> None:
        """Perform manual sync operation in a thread-safe manner.

        Args:
            appliance_id: The ID of the appliance triggering the sync
            appliance_name: The name of the appliance for logging

        Raises:
            HomeAssistantError: If manual sync fails or is rate limited
        """
        # Use lock to prevent concurrent manual sync operations
        async with self._manual_sync_lock:
            _LOGGER.info(
                "Starting manual sync for appliance %s (%s)",
                appliance_name,
                appliance_id,
            )

            # Check if appliance has minimal data (no capabilities = needs full reload)
            _appliances_obj: Appliances | None = self.data.get("appliances")  # type: ignore[assignment]
            _appliance_obj = _appliances_obj.get_appliance(appliance_id) if _appliances_obj else None
            has_capabilities = bool(_appliance_obj and _appliance_obj.data and _appliance_obj.data.capabilities)

            if not has_capabilities:
                _LOGGER.warning(
                    "Appliance %s (%s) has minimal data (no capabilities). "
                    "Manual sync will trigger full integration reload to recreate entities.",
                    appliance_name,
                    appliance_id,
                )
                _LOGGER.info(
                    "Triggering integration reload to recover entities for appliance %s (%s)",
                    appliance_name,
                    appliance_id,
                )
                try:
                    if self.config_entry is None:
                        raise HomeAssistantError("Config entry is not available")

                    await self.hass.config_entries.async_reload(self.config_entry.entry_id)
                    _LOGGER.info(
                        "Integration reload initiated successfully for appliance %s (%s)",
                        appliance_name,
                        appliance_id,
                    )
                    return  # Reload will recreate everything, no need to continue
                except Exception as ex:
                    error_msg = f"Failed to reload integration: {ex}"
                    _LOGGER.error(
                        "Integration reload failed for appliance %s (%s): %s",
                        appliance_name,
                        appliance_id,
                        ex,
                    )
                    raise HomeAssistantError(error_msg) from ex

            # Check if we're within the manual sync cooldown period (1 minute)
            current_time = self.hass.loop.time()
            MANUAL_SYNC_COOLDOWN = 60  # 1 minute
            if current_time - self._last_manual_sync_time < MANUAL_SYNC_COOLDOWN:
                cooldown_remaining = MANUAL_SYNC_COOLDOWN - (current_time - self._last_manual_sync_time)
                seconds_remaining = int(cooldown_remaining)
                error_msg = (
                    f"Manual sync is rate limited to prevent API overload. "
                    f"Please wait {seconds_remaining} more second(s) before trying again. "
                    f"Note: Manual sync is rarely needed - real-time updates work automatically via SSE."
                )
                _LOGGER.warning(
                    "Manual sync blocked by cooldown for appliance %s (%s): %d seconds remaining",
                    appliance_name,
                    appliance_id,
                    seconds_remaining,
                )
                raise HomeAssistantError(error_msg)

            # Update the manual sync timestamp
            self._last_manual_sync_time = current_time

            # Log warning about sensible usage
            _LOGGER.info(
                "Manual sync initiated for appliance %s (%s). "
                "This will refresh ALL appliances and causes significant API load. "
                "Please use sparingly - real-time SSE updates work automatically.",
                appliance_name,
                appliance_id,
            )

            try:
                # Step 1: Disconnect websocket safely
                _LOGGER.debug(
                    "Manual sync step 1: Disconnecting websocket for appliance %s",
                    appliance_id,
                )
                await asyncio.wait_for(
                    self.api.disconnect_websocket(),
                    timeout=WEBSOCKET_DISCONNECT_TIMEOUT,
                )

                # Step 2: Force fresh API poll for all data
                _LOGGER.debug(
                    "Manual sync step 2: Requesting coordinator refresh for appliance %s",
                    appliance_id,
                )
                await self.async_request_refresh()

                # Step 3: Start fresh real-time stream
                _LOGGER.debug(
                    "Manual sync step 3: Starting fresh websocket connection for appliance %s",
                    appliance_id,
                )
                await asyncio.wait_for(self.listen_websocket(), timeout=UPDATE_TIMEOUT)

                _LOGGER.info(
                    "Manual sync completed successfully for appliance %s (%s)",
                    appliance_name,
                    appliance_id,
                )

            except TimeoutError as timeout_ex:
                error_msg = f"Manual sync timed out: {timeout_ex}"
                _LOGGER.error(
                    "Manual sync timeout for appliance %s (%s): %s",
                    appliance_name,
                    appliance_id,
                    timeout_ex,
                )
                # Try to restart websocket even on timeout to recover
                try:
                    await asyncio.wait_for(self.listen_websocket(), timeout=UPDATE_TIMEOUT)
                except Exception:
                    _LOGGER.error(
                        "Failed to recover websocket after timeout for appliance %s",
                        appliance_id,
                    )
                raise HomeAssistantError(error_msg) from timeout_ex

            except Exception as ex:
                error_msg = f"Manual sync failed: {ex}"
                _LOGGER.error(
                    "Manual sync failed for appliance %s (%s): %s",
                    appliance_name,
                    appliance_id,
                    ex,
                )
                # Try to restart websocket to recover from failed state
                try:
                    await asyncio.wait_for(self.listen_websocket(), timeout=UPDATE_TIMEOUT)
                except Exception as recovery_ex:
                    _LOGGER.error(
                        "Failed to recover websocket after error for appliance %s: %s",
                        appliance_id,
                        recovery_ex,
                    )
                raise HomeAssistantError(error_msg) from ex

    # Optional health check for debugging
    def get_health_status(self) -> dict[str, Any]:
        """Return integration health status for diagnostics."""
        return {
            "websocket_connected": self.listen_task is not None and not self.listen_task.done(),
            "appliances_count": (len(self.data.get("appliances", {})) if self.data else 0),
            "last_update_success": self.last_update_success,
        }
