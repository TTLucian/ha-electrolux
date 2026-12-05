"""Tests for ElectroluxApiClient and related utilities in api_client.py."""

from __future__ import annotations

import asyncio
import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from electrolux_group_developer_sdk.client.appliance_client import (
    ApplianceClient,
)
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError

from custom_components.electrolux_custom.api_client import (
    ElectroluxApiClient,
    _SseStreamDropFilter,
    get_electrolux_session,
    retry_with_backoff,
    safe_api_call,
)
from custom_components.electrolux_custom.const import USER_AGENT

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_client(hass=None, config_entry=None):
    """Create an ElectroluxApiClient with SDK internals mocked out."""
    with (
        patch("custom_components.electrolux_custom.api_client.ApplianceClient") as mock_sdk,
        patch("custom_components.electrolux_custom.api_client.ElectroluxTokenManager") as mock_tm,
    ):
        mock_tm_instance = MagicMock()
        mock_tm_instance.set_auth_error_callback = MagicMock()
        mock_tm_instance.set_token_update_callback_with_expiry = MagicMock()
        mock_tm.return_value = mock_tm_instance
        mock_sdk.return_value = MagicMock()
        client = ElectroluxApiClient("key", "access", "refresh", hass, config_entry)
        return client


# ---------------------------------------------------------------------------
# get_electrolux_session
# ---------------------------------------------------------------------------


class TestGetElectroluxSession:
    def test_initializes_sdk_with_external_user_agent(self):
        with (
            patch("custom_components.electrolux_custom.api_client.ApplianceClient") as mock_sdk,
            patch("custom_components.electrolux_custom.api_client.ElectroluxTokenManager") as mock_tm,
        ):
            token_manager = MagicMock()
            mock_tm.return_value = token_manager

            ElectroluxApiClient("api_key", "access_token", "refresh_token")

        mock_sdk.assert_called_once_with(
            token_manager=token_manager,
            external_user_agent=USER_AGENT,
        )

    def test_returns_api_client_instance(self):
        with (
            patch("custom_components.electrolux_custom.api_client.ApplianceClient"),
            patch("custom_components.electrolux_custom.api_client.ElectroluxTokenManager") as mock_tm,
        ):
            mock_tm.return_value = MagicMock()
            hass = MagicMock()
            session = get_electrolux_session(
                "api_key",
                "access_token",
                "refresh_token",
                hass=hass,
                config_entry=None,
            )
        assert isinstance(session, ElectroluxApiClient)

    def test_returns_client_without_hass(self):
        with (
            patch("custom_components.electrolux_custom.api_client.ApplianceClient"),
            patch("custom_components.electrolux_custom.api_client.ElectroluxTokenManager") as mock_tm,
        ):
            mock_tm.return_value = MagicMock()
            session = get_electrolux_session("api_key", "token", "refresh")
        assert isinstance(session, ElectroluxApiClient)


# ---------------------------------------------------------------------------
# retry_with_backoff
# ---------------------------------------------------------------------------


class TestRetryWithBackoff:
    @pytest.mark.asyncio
    async def test_success_on_first_try(self):
        async def coro():
            return "ok"

        result = await retry_with_backoff(coro, max_retries=2)
        assert result == "ok"

    @pytest.mark.asyncio
    async def test_connection_error_first_attempt_sleeps_and_reraises(self):
        """After connection error on first attempt, retry fails (coroutine reuse) and raises."""
        sleep_called = []

        async def net_fail():
            raise ConnectionError("connection refused")

        async def fake_sleep(delay):
            sleep_called.append(delay)

        with patch("asyncio.sleep", side_effect=fake_sleep), pytest.raises(ConnectionError):
            await retry_with_backoff(net_fail, max_retries=2, base_delay=0.01)

        # Sleep was called at least once (backoff triggered)
        assert len(sleep_called) >= 1

    @pytest.mark.asyncio
    async def test_timeout_error_first_attempt_sleeps_and_reraises(self):
        """TimeoutError on first attempt triggers backoff sleep."""
        sleep_called = []

        async def timeout_fail():
            raise TimeoutError("timed out")

        async def fake_sleep(delay):
            sleep_called.append(delay)

        with patch("asyncio.sleep", side_effect=fake_sleep), pytest.raises(TimeoutError):
            await retry_with_backoff(timeout_fail, max_retries=2, base_delay=0.01)

        assert len(sleep_called) >= 1

    @pytest.mark.asyncio
    async def test_asyncio_timeout_error_triggers_backoff(self):
        """asyncio.TimeoutError on first attempt triggers backoff sleep."""
        sleep_called = []

        async def asyncio_timeout():
            raise TimeoutError()

        async def fake_sleep(delay):
            sleep_called.append(delay)

        with patch("asyncio.sleep", side_effect=fake_sleep), pytest.raises(TimeoutError):
            await retry_with_backoff(asyncio_timeout, max_retries=2, base_delay=0.01)

        assert len(sleep_called) >= 1

    @pytest.mark.asyncio
    async def test_connection_error_all_retries_exhausted_logs_error(self):
        """Last retry attempt logs error instead of warning."""
        mock_logger = MagicMock()

        async def always_fails():
            raise ConnectionError("always fails")

        with patch("asyncio.sleep", new_callable=AsyncMock), pytest.raises(ConnectionError):
            await retry_with_backoff(always_fails, max_retries=0, base_delay=0.01, logger=mock_logger)

        # With max_retries=0, there's exactly one attempt, error should be logged
        assert mock_logger.error.called

    @pytest.mark.asyncio
    async def test_non_network_error_not_retried(self):
        call_count = 0

        async def value_error():
            nonlocal call_count
            call_count += 1
            raise ValueError("bad value")

        with pytest.raises(ValueError, match="bad value"):
            await retry_with_backoff(value_error, max_retries=3)
        assert call_count == 1

    @pytest.mark.asyncio
    async def test_delay_capped_at_max_delay(self):
        sleep_calls = []

        async def always_fails():
            raise ConnectionError("fail")

        async def mock_sleep(delay):
            sleep_calls.append(delay)

        with patch("asyncio.sleep", side_effect=mock_sleep), pytest.raises(ConnectionError):
            await retry_with_backoff(
                always_fails,
                max_retries=5,
                base_delay=10.0,
                max_delay=15.0,
                backoff_factor=3.0,
            )

        # First sleep should be ~10, subsequent (if reached) should be capped at 15
        # At minimum the first sleep was called
        assert len(sleep_calls) >= 1
        assert sleep_calls[0] == 10.0

    @pytest.mark.asyncio
    async def test_custom_logger_used(self):
        """Custom logger is passed through correctly."""
        mock_logger = MagicMock()

        async def always_fails():
            raise ConnectionError("net fail")

        with patch("asyncio.sleep", new_callable=AsyncMock), pytest.raises(ConnectionError):
            await retry_with_backoff(always_fails, max_retries=0, base_delay=0.01, logger=mock_logger)

        # Logger.error should have been called (max_retries=0, single attempt)
        assert mock_logger.error.called


# ---------------------------------------------------------------------------
# safe_api_call
# ---------------------------------------------------------------------------


class TestSafeApiCall:
    @pytest.mark.asyncio
    async def test_success_with_retry(self):
        async def ok():
            return 42

        result = await safe_api_call(ok, "test op", retry_network_errors=True)
        assert result == 42

    @pytest.mark.asyncio
    async def test_success_without_retry(self):
        async def ok():
            return "hello"

        result = await safe_api_call(ok, "test op", retry_network_errors=False)
        assert result == "hello"

    @pytest.mark.asyncio
    async def test_network_error_no_retry_raises_home_assistant_error(self):
        """With retry_network_errors=False, ConnectionError raises 'Network connection failed'."""

        async def net_fail():
            raise ConnectionError("connection refused")

        with pytest.raises(HomeAssistantError, match="Network connection failed"):
            await safe_api_call(net_fail, "test op", retry_network_errors=False)

    @pytest.mark.asyncio
    async def test_auth_error_401_raises_config_entry_auth_failed(self):
        async def auth_fail():
            raise RuntimeError("401 Unauthorized")

        with pytest.raises(ConfigEntryAuthFailed):
            await safe_api_call(auth_fail, "test op", retry_network_errors=False)

    @pytest.mark.asyncio
    async def test_auth_error_unauthorized_keyword(self):
        async def auth_fail():
            raise RuntimeError("unauthorized access denied")

        with pytest.raises(ConfigEntryAuthFailed):
            await safe_api_call(auth_fail, "test op", retry_network_errors=False)

    @pytest.mark.asyncio
    async def test_auth_error_invalid_grant(self):
        async def auth_fail():
            raise RuntimeError("invalid grant error")

        with pytest.raises(ConfigEntryAuthFailed):
            await safe_api_call(auth_fail, "test op", retry_network_errors=False)

    @pytest.mark.asyncio
    async def test_auth_error_token_keyword(self):
        async def auth_fail():
            raise RuntimeError("token expired")

        with pytest.raises(ConfigEntryAuthFailed):
            await safe_api_call(auth_fail, "test op", retry_network_errors=False)

    @pytest.mark.asyncio
    async def test_auth_error_forbidden_keyword(self):
        async def auth_fail():
            raise RuntimeError("403 forbidden")

        with pytest.raises(ConfigEntryAuthFailed):
            await safe_api_call(auth_fail, "test op", retry_network_errors=False)

    @pytest.mark.asyncio
    async def test_auth_error_auth_keyword(self):
        async def auth_fail():
            raise RuntimeError("authentication failed")

        with pytest.raises(ConfigEntryAuthFailed):
            await safe_api_call(auth_fail, "test op", retry_network_errors=False)

    @pytest.mark.asyncio
    async def test_rate_limit_429(self):
        async def rate_fail():
            raise RuntimeError("429 Too Many Requests")

        with pytest.raises(HomeAssistantError, match="Too many requests"):
            await safe_api_call(rate_fail, "test op", retry_network_errors=False)

    @pytest.mark.asyncio
    async def test_rate_limit_throttled(self):
        async def rate_fail():
            raise RuntimeError("request throttled")

        with pytest.raises(HomeAssistantError, match="Too many requests"):
            await safe_api_call(rate_fail, "test op", retry_network_errors=False)

    @pytest.mark.asyncio
    async def test_generic_error_raises_home_assistant_error(self):
        async def generic_fail():
            raise RuntimeError("something broke")

        with pytest.raises(HomeAssistantError, match="Operation failed"):
            await safe_api_call(generic_fail, "my operation", retry_network_errors=False)

    @pytest.mark.asyncio
    async def test_uses_default_logger_when_none_provided(self):
        async def ok():
            return "result"

        result = await safe_api_call(ok, "test op", logger=None)
        assert result == "result"


# ---------------------------------------------------------------------------
# ElectroluxApiClient.__init__ with hass
# ---------------------------------------------------------------------------


class TestApiClientInit:
    def test_init_without_hass_no_handler_attached(self):
        with (
            patch("custom_components.electrolux_custom.api_client.ApplianceClient"),
            patch("custom_components.electrolux_custom.api_client.ElectroluxTokenManager") as mock_tm,
        ):
            mock_tm.return_value = MagicMock()
            client = ElectroluxApiClient("key", "access", "refresh", hass=None)
        mock_tm.return_value.set_auth_error_callback.assert_called_once_with(client._trigger_reauth)

    def test_init_with_hass_does_not_attach_global_token_handler(self):
        hass = MagicMock()
        with (
            patch("custom_components.electrolux_custom.api_client.ApplianceClient"),
            patch("custom_components.electrolux_custom.api_client.ElectroluxTokenManager") as mock_tm,
            patch("custom_components.electrolux_custom.api_client.logging.getLogger") as mock_get_logger,
        ):
            mock_tm_instance = MagicMock()
            mock_tm_instance.set_auth_error_callback = MagicMock()
            mock_tm_instance.set_token_update_callback_with_expiry = MagicMock()
            mock_tm.return_value = mock_tm_instance
            mock_logger_instance = MagicMock()
            mock_get_logger.return_value = mock_logger_instance
            client = ElectroluxApiClient("key", "access", "refresh", hass=hass)
        mock_logger_instance.addHandler.assert_not_called()
        assert client.config_entry is None

    def test_init_with_hass_configures_only_its_token_manager_callback(self):
        """An SDK logger used by all Electrolux clients must not trigger this entry."""
        hass = MagicMock()
        with (
            patch("custom_components.electrolux_custom.api_client.ApplianceClient"),
            patch("custom_components.electrolux_custom.api_client.ElectroluxTokenManager") as mock_tm,
            patch("custom_components.electrolux_custom.api_client.logging.getLogger") as mock_get_logger,
        ):
            token_manager = MagicMock()
            mock_tm.return_value = token_manager
            client = ElectroluxApiClient("key", "access", "refresh", hass=hass)
        token_manager.set_auth_error_callback.assert_called_once_with(client._trigger_reauth)
        mock_get_logger.return_value.addHandler.assert_not_called()

    def test_set_token_update_callback(self):
        client = _make_client()
        cb = MagicMock()
        client.set_token_update_callback(cb)
        assert client._token_manager._on_token_update == cb

    def test_set_token_update_callback_with_expiry(self):
        client = _make_client()
        cb = MagicMock()
        client.set_token_update_callback_with_expiry(cb)
        client._token_manager.set_token_update_callback_with_expiry.assert_called_once_with(  # type: ignore[union-attr,attr-defined]
            cb
        )


# ---------------------------------------------------------------------------
# _trigger_reauth
# ---------------------------------------------------------------------------


class TestTriggerReauth:
    @pytest.mark.asyncio
    async def test_trigger_reauth_sets_auth_failed(self, monkeypatch):
        client = _make_client()

        async def _noop(msg):
            pass

        monkeypatch.setattr(client, "_report_token_refresh_error", _noop)
        await client._trigger_reauth("token expired")
        assert client._auth_failed is True

    @pytest.mark.asyncio
    async def test_trigger_reauth_with_coordinator_schedules_refresh(self, monkeypatch):
        hass = MagicMock()
        hass.async_create_task = MagicMock()
        client = _make_client(hass=hass)
        coordinator = MagicMock()
        coordinator.async_refresh = AsyncMock()
        client.coordinator = coordinator

        async def _noop(msg):
            pass

        monkeypatch.setattr(client, "_report_token_refresh_error", _noop)
        await client._trigger_reauth("bad token")
        hass.async_create_task.assert_called_once()

    @pytest.mark.asyncio
    async def test_trigger_reauth_without_coordinator_does_not_schedule(self, monkeypatch):
        hass = MagicMock()
        hass.loop = MagicMock()
        hass.loop.call_soon_threadsafe = MagicMock()
        client = _make_client(hass=hass)
        client.coordinator = None  # No coordinator

        async def _noop(msg):
            pass

        monkeypatch.setattr(client, "_report_token_refresh_error", _noop)
        await client._trigger_reauth("bad token")
        hass.loop.call_soon_threadsafe.assert_not_called()


# ---------------------------------------------------------------------------
# _report_token_refresh_error
# ---------------------------------------------------------------------------


class TestReportTokenRefreshError:
    @pytest.mark.asyncio
    async def test_with_config_entry_uses_entry_id_in_issue(self, monkeypatch):
        hass = MagicMock()
        entry = MagicMock()
        entry.entry_id = "abc123"
        hass.config_entries.async_entries.return_value = [entry]
        client = _make_client(hass=hass)

        captured = {}

        def fake_create_issue(hass_arg, domain, issue_id, **kwargs):
            captured["issue_id"] = issue_id

        monkeypatch.setattr(
            "custom_components.electrolux_custom.api_client.issue_registry.async_create_issue",
            fake_create_issue,
        )
        await client._report_token_refresh_error("token failed")
        assert captured["issue_id"] == "invalid_refresh_token_abc123"

    @pytest.mark.asyncio
    async def test_without_entries_uses_generic_issue_id(self, monkeypatch):
        hass = MagicMock()
        hass.config_entries.async_entries.return_value = []
        client = _make_client(hass=hass)

        captured = {}

        def fake_create_issue(hass_arg, domain, issue_id, **kwargs):
            captured["issue_id"] = issue_id

        monkeypatch.setattr(
            "custom_components.electrolux_custom.api_client.issue_registry.async_create_issue",
            fake_create_issue,
        )
        await client._report_token_refresh_error("generic failure")
        assert captured["issue_id"] == "invalid_refresh_token"

    @pytest.mark.asyncio
    async def test_exception_during_issue_creation_is_logged(self, monkeypatch):
        hass = MagicMock()
        hass.config_entries.async_entries.return_value = []
        client = _make_client(hass=hass)

        monkeypatch.setattr(
            "custom_components.electrolux_custom.api_client.issue_registry.async_create_issue",
            MagicMock(side_effect=RuntimeError("issue registry failed")),
        )
        # Should not raise
        await client._report_token_refresh_error("error")


# ---------------------------------------------------------------------------
# _handle_api_call
# ---------------------------------------------------------------------------


class TestHandleApiCall:
    @pytest.mark.asyncio
    async def test_success_returns_result(self):
        client = _make_client()

        async def coro():
            return {"data": 42}

        result = await client._handle_api_call(coro())
        assert result == {"data": 42}

    @pytest.mark.asyncio
    async def test_auth_error_401_raises_config_entry_auth_failed(self):
        client = _make_client()

        async def coro():
            raise RuntimeError("401 Unauthorized")

        with pytest.raises(ConfigEntryAuthFailed):
            await client._handle_api_call(coro())

    @pytest.mark.asyncio
    async def test_auth_error_unauthorized(self):
        client = _make_client()

        async def coro():
            raise RuntimeError("unauthorized request")

        with pytest.raises(ConfigEntryAuthFailed):
            await client._handle_api_call(coro())

    @pytest.mark.asyncio
    async def test_auth_error_invalid_grant(self):
        client = _make_client()

        async def coro():
            raise RuntimeError("invalid grant")

        with pytest.raises(ConfigEntryAuthFailed):
            await client._handle_api_call(coro())

    @pytest.mark.asyncio
    async def test_auth_error_token_keyword(self):
        client = _make_client()

        async def coro():
            raise RuntimeError("token has expired")

        with pytest.raises(ConfigEntryAuthFailed):
            await client._handle_api_call(coro())

    @pytest.mark.asyncio
    async def test_auth_error_forbidden(self):
        client = _make_client()

        async def coro():
            raise RuntimeError("403 forbidden access")

        with pytest.raises(ConfigEntryAuthFailed):
            await client._handle_api_call(coro())

    @pytest.mark.asyncio
    async def test_non_auth_error_reraises(self):
        client = _make_client()

        async def coro():
            raise ValueError("bad input")

        with pytest.raises(ValueError, match="bad input"):
            await client._handle_api_call(coro())


# ---------------------------------------------------------------------------
# get_appliances_list
# ---------------------------------------------------------------------------


class TestGetAppliancesList:
    def _make_appliance(self, appliance_id, name, appliance_type, model="Unknown"):
        a = MagicMock()
        a.applianceId = appliance_id
        a.applianceName = name
        a.applianceType = appliance_type
        a.model = model
        return a

    @pytest.mark.asyncio
    async def test_returns_correctly_formatted_list(self, monkeypatch):
        client = _make_client()
        appliance = self._make_appliance("123_00:ABC", "My Oven", "OVEN", "MyModel")
        client._handle_api_call = AsyncMock(return_value=[appliance])

        result = await client.get_appliances_list()
        assert len(result) == 1
        assert result[0]["applianceId"] == "123_00:ABC"
        assert result[0]["applianceName"] == "My Oven"
        assert result[0]["applianceType"] == "OVEN"
        assert result[0]["applianceData"]["modelName"] == "MyModel"

    @pytest.mark.asyncio
    async def test_model_extracted_from_pnc_when_unknown(self, monkeypatch):
        client = _make_client()
        appliance = self._make_appliance("944188772_00:ABCDEF", "Fridge", "REF", "Unknown")
        client._handle_api_call = AsyncMock(return_value=[appliance])

        result = await client.get_appliances_list()
        assert result[0]["applianceData"]["modelName"] == "944188772"

    @pytest.mark.asyncio
    async def test_model_not_extracted_from_short_pnc(self, monkeypatch):
        client = _make_client()
        appliance = self._make_appliance("ABC_00:DEF", "Small", "TYPE", "Unknown")
        client._handle_api_call = AsyncMock(return_value=[appliance])

        result = await client.get_appliances_list()
        # "ABC" is not all digits or too short (<6), so model stays "Unknown"
        assert result[0]["applianceData"]["modelName"] == "Unknown"

    @pytest.mark.asyncio
    async def test_empty_appliance_list(self, monkeypatch):
        client = _make_client()
        client._handle_api_call = AsyncMock(return_value=[])

        result = await client.get_appliances_list()
        assert result == []


# ---------------------------------------------------------------------------
# get_appliances_info
# ---------------------------------------------------------------------------


class TestGetAppliancesInfo:
    def _make_details(self, model="Unknown", brand="Electrolux"):
        d = MagicMock()
        d.model = model
        d.brand = brand
        d.deviceType = "OVEN"
        d.variant = "v1"
        d.color = "silver"
        return d

    @pytest.mark.asyncio
    async def test_returns_info_with_known_model(self, monkeypatch):
        client = _make_client()
        client._handle_api_call = AsyncMock(return_value=self._make_details("OvenModel123"))

        result = await client.get_appliances_info(["app1"])
        assert len(result) == 1
        assert result[0]["model"] == "OvenModel123"
        assert result[0]["brand"] == "Electrolux"

    @pytest.mark.asyncio
    async def test_model_extracted_from_pnc_when_unknown(self, monkeypatch):
        client = _make_client()
        client._handle_api_call = AsyncMock(return_value=self._make_details("Unknown"))

        result = await client.get_appliances_info(["944188772_00:DEF"])
        assert result[0]["model"] == "944188772"

    @pytest.mark.asyncio
    async def test_skips_appliance_on_exception(self, monkeypatch):
        client = _make_client()
        client._handle_api_call = AsyncMock(side_effect=Exception("API error"))

        result = await client.get_appliances_info(["bad_appliance"])
        assert result == []

    @pytest.mark.asyncio
    async def test_multiple_appliances(self, monkeypatch):
        client = _make_client()
        client._handle_api_call = AsyncMock(
            side_effect=[
                self._make_details("Model1"),
                self._make_details("Model2"),
            ]
        )

        result = await client.get_appliances_info(["app1", "app2"])
        assert len(result) == 2
        assert result[0]["model"] == "Model1"
        assert result[1]["model"] == "Model2"


# ---------------------------------------------------------------------------
# get_appliance_state
# ---------------------------------------------------------------------------


class TestGetApplianceState:
    @pytest.mark.asyncio
    async def test_dict_response_with_properties(self, monkeypatch):
        client = _make_client()

        state_dict = {"properties": {"reported": {"temp": 180}}}
        client._handle_api_call = AsyncMock(return_value=state_dict)

        result = await client.get_appliance_state("app1")
        assert result["applianceId"] == "app1"
        assert result["properties"]["reported"]["temp"] == 180

    @pytest.mark.asyncio
    async def test_object_response_with_properties_attr(self, monkeypatch):
        client = _make_client()

        state_obj = MagicMock()
        state_obj.properties = {"reported": {"status": "on"}}
        # Make isinstance(state_obj, dict) return False
        client._handle_api_call = AsyncMock(return_value=state_obj)

        result = await client.get_appliance_state("app2")
        assert result["applianceId"] == "app2"
        assert result["properties"]["reported"]["status"] == "on"

    @pytest.mark.asyncio
    async def test_invalid_response_raises_home_assistant_error(self, monkeypatch):
        """Response that is neither dict nor has properties attribute raises error."""
        client = _make_client()

        state_obj = MagicMock(spec=["something_else"])  # no .properties
        # Make isinstance check fail too
        client._handle_api_call = AsyncMock(return_value=state_obj)

        with pytest.raises(HomeAssistantError):
            await client.get_appliance_state("app3")

    @pytest.mark.asyncio
    async def test_dict_response_missing_nested_keys(self, monkeypatch):
        """Dict response with empty nested structure still works."""
        client = _make_client()
        # dict without 'properties' key
        client._handle_api_call = AsyncMock(return_value={"other": "data"})

        result = await client.get_appliance_state("app4")
        assert result["properties"]["reported"] == {}


# ---------------------------------------------------------------------------
# get_appliance_capabilities
# ---------------------------------------------------------------------------


class TestGetApplianceCapabilities:
    @pytest.mark.asyncio
    async def test_returns_capabilities_when_present(self, monkeypatch):
        client = _make_client()
        details = MagicMock()
        details.capabilities = {"mode": ["cool", "heat"]}
        client._handle_api_call = AsyncMock(return_value=details)

        _details = details

        async def _fake_safe_call_present(coro, *a, **kw):
            if asyncio.iscoroutine(coro):
                coro.close()
            return _details

        with patch(
            "custom_components.electrolux_custom.api_client.safe_api_call",
            side_effect=_fake_safe_call_present,
        ):
            result = await client.get_appliance_capabilities("app1")
        assert result == {"mode": ["cool", "heat"]}

    @pytest.mark.asyncio
    async def test_returns_empty_dict_when_no_capabilities(self, monkeypatch):
        client = _make_client()
        details = MagicMock()
        details.capabilities = None
        client._handle_api_call = AsyncMock(return_value=details)

        _details = details

        async def _fake_safe_call_no_cap(coro, *a, **kw):
            if asyncio.iscoroutine(coro):
                coro.close()
            return _details

        with patch(
            "custom_components.electrolux_custom.api_client.safe_api_call",
            side_effect=_fake_safe_call_no_cap,
        ):
            result = await client.get_appliance_capabilities("app1")
        assert result == {}

    @pytest.mark.asyncio
    async def test_returns_empty_dict_when_capabilities_attr_missing(self, monkeypatch):
        client = _make_client()
        details = MagicMock(spec=["something"])  # no capabilities attr

        _details = details

        async def _fake_safe_call_no_attr(coro, *a, **kw):
            if asyncio.iscoroutine(coro):
                coro.close()
            return _details

        with patch(
            "custom_components.electrolux_custom.api_client.safe_api_call",
            side_effect=_fake_safe_call_no_attr,
        ):
            result = await client.get_appliance_capabilities("app1")
        assert result == {}


# ---------------------------------------------------------------------------
# watch_for_appliance_state_updates
# ---------------------------------------------------------------------------


class TestWatchForApplianceStateUpdates:
    @pytest.mark.asyncio
    async def test_creates_sse_task_with_hass(self):
        hass = MagicMock()
        task = MagicMock()
        task.add_done_callback = MagicMock()
        task.done = MagicMock(return_value=False)
        task.cancel = MagicMock()
        _task = task

        def _create_task_side_effect(coro):
            if asyncio.iscoroutine(coro):
                coro.close()
            return _task

        hass.async_create_task = MagicMock(side_effect=_create_task_side_effect)

        client = _make_client(hass=hass)
        client._client = MagicMock()
        client._client.start_event_stream = MagicMock(return_value=MagicMock())

        callback = MagicMock()
        await client.watch_for_appliance_state_updates(["app1"], callback)

        hass.async_create_task.assert_called_once()
        assert client._sse_task is _task

    @pytest.mark.asyncio
    async def test_creates_sse_task_without_hass(self):
        client = _make_client(hass=None)
        client._client = MagicMock()

        async def fake_stream():
            pass

        client._client.start_event_stream = MagicMock(return_value=MagicMock())

        callback = MagicMock()
        with patch("asyncio.create_task") as mock_create_task:
            task = MagicMock()
            task.add_done_callback = MagicMock()

            def _ct_side_effect(coro):
                if asyncio.iscoroutine(coro):
                    coro.close()
                return task

            mock_create_task.side_effect = _ct_side_effect
            await client.watch_for_appliance_state_updates(["app1"], callback)

        mock_create_task.assert_called_once()

    @pytest.mark.asyncio
    async def test_clears_existing_sse_task_before_starting(self):
        hass = MagicMock()
        new_task = MagicMock()
        new_task.add_done_callback = MagicMock()
        new_task.done = MagicMock(return_value=False)
        new_task.cancel = MagicMock()
        hass.async_create_task = MagicMock(return_value=new_task)

        client = _make_client(hass=hass)
        # Set up an existing SSE task
        old_task = MagicMock()
        old_task.done = MagicMock(return_value=False)
        old_task.cancel = MagicMock()
        client._sse_task = old_task
        client.disconnect_websocket = AsyncMock()

        client._client = MagicMock()
        client._client.start_event_stream = MagicMock(return_value=MagicMock())

        callback = MagicMock()
        await client.watch_for_appliance_state_updates(["app1"], callback)
        client.disconnect_websocket.assert_called_once()

    @pytest.mark.asyncio
    async def test_watch_for_appliance_state_updates_passes_lifecycle_callbacks(self):
        hass = MagicMock()
        _task = MagicMock()
        _task.add_done_callback = MagicMock()

        def _create_task_side_effect(coro):
            if asyncio.iscoroutine(coro):
                coro.close()
            return _task

        hass.async_create_task = MagicMock(side_effect=_create_task_side_effect)

        client = _make_client(hass=hass)
        client._client = MagicMock()
        client._client.start_event_stream = MagicMock(return_value=MagicMock())

        callback = MagicMock()
        on_connected = MagicMock()
        on_disconnected = MagicMock()

        await client.watch_for_appliance_state_updates(
            ["app1"],
            callback,
            on_connected=on_connected,
            on_disconnected=on_disconnected,
        )

        client._client.start_event_stream.assert_called_once_with(
            do_on_livestream_opening_list=[on_connected],
            do_on_livestream_closing_list=[on_disconnected],
        )

    @pytest.mark.asyncio
    async def test_sse_failure_callback_cancelled(self):
        """SSE done callback logs when task is cancelled."""
        hass = MagicMock()
        hass.loop = MagicMock()
        hass.loop.call_soon_threadsafe = MagicMock()

        captured_cb = {}

        task = MagicMock()
        task.done = MagicMock(return_value=False)
        task.cancel = MagicMock()

        def capture_done_callback(cb):
            captured_cb["cb"] = cb

        task.add_done_callback = capture_done_callback
        hass.async_create_task = MagicMock(return_value=task)

        client = _make_client(hass=hass)
        client._client = MagicMock()
        client._client.start_event_stream = MagicMock(return_value=MagicMock())

        await client.watch_for_appliance_state_updates(["app1"], MagicMock())

        # Simulate task cancel
        task.cancelled = MagicMock(return_value=True)
        task.exception = MagicMock(return_value=None)
        captured_cb["cb"](task)  # Should not raise

    @pytest.mark.asyncio
    async def test_sse_failure_callback_auth_error_triggers_reauth(self):
        """SSE done callback triggers reauth on auth error."""
        hass = MagicMock()
        hass.loop = MagicMock()
        config_entry = MagicMock()

        captured_cb = {}

        task = MagicMock()
        task.done = MagicMock(return_value=False)
        task.cancel = MagicMock()

        def capture_done_callback(cb):
            captured_cb["cb"] = cb

        task.add_done_callback = capture_done_callback
        hass.async_create_task = MagicMock(return_value=task)

        client = _make_client(hass=hass, config_entry=config_entry)
        client._client = MagicMock()
        client._client.start_event_stream = MagicMock(return_value=MagicMock())

        await client.watch_for_appliance_state_updates(["app1"], MagicMock())

        # Simulate auth error in SSE task
        task.cancelled = MagicMock(return_value=False)
        task.exception = MagicMock(return_value=Exception("401 unauthorized"))

        def _create_task_side_effect(coro):
            if asyncio.iscoroutine(coro):
                coro.close()
            return MagicMock()

        with patch(
            "custom_components.electrolux_custom.api_client.asyncio.create_task",
            side_effect=_create_task_side_effect,
        ) as mock_create_task:
            captured_cb["cb"](task)

        mock_create_task.assert_called()

    @pytest.mark.asyncio
    async def test_sse_failure_callback_regular_error(self):
        """SSE done callback handles regular non-auth errors."""
        hass = MagicMock()
        hass.loop = MagicMock()
        hass.loop.call_soon_threadsafe = MagicMock()

        captured_cb = {}

        task = MagicMock()
        task.done = MagicMock(return_value=False)
        task.cancel = MagicMock()

        def capture_done_callback(cb):
            captured_cb["cb"] = cb

        task.add_done_callback = capture_done_callback
        hass.async_create_task = MagicMock(return_value=task)

        client = _make_client(hass=hass)
        client.coordinator = MagicMock()
        client.coordinator.handle_sse_stream_failure = MagicMock()
        client._client = MagicMock()
        client._client.start_event_stream = MagicMock(return_value=MagicMock())

        await client.watch_for_appliance_state_updates(["app1"], MagicMock())

        # Simulate non-auth error (no reauth, but coordinator stream failure handled)
        task.cancelled = MagicMock(return_value=False)
        error_ex = Exception("general network error")
        task.exception = MagicMock(return_value=error_ex)
        captured_cb["cb"](task)

        # call_soon_threadsafe should not have been called (no auth error)
        hass.loop.call_soon_threadsafe.assert_not_called()
        client.coordinator.handle_sse_stream_failure.assert_called_once_with(error_ex)

    @pytest.mark.asyncio
    async def test_sse_ended_without_exception(self):
        """SSE done callback handles task ending without exception."""
        hass = MagicMock()

        captured_cb = {}
        task = MagicMock()
        task.done = MagicMock(return_value=False)
        task.cancel = MagicMock()

        def capture_done_callback(cb):
            captured_cb["cb"] = cb

        task.add_done_callback = capture_done_callback
        hass.async_create_task = MagicMock(return_value=task)

        client = _make_client(hass=hass)
        client.coordinator = MagicMock()
        client.coordinator.handle_sse_stream_failure = MagicMock()
        client._client = MagicMock()
        client._client.start_event_stream = MagicMock(return_value=MagicMock())

        await client.watch_for_appliance_state_updates(["app1"], MagicMock())

        # Simulate task completed without cancellation or exception
        task.cancelled = MagicMock(return_value=False)
        task.exception = MagicMock(return_value=None)
        captured_cb["cb"](task)

        client.coordinator.handle_sse_stream_failure.assert_called_once_with(None)


# ---------------------------------------------------------------------------
# disconnect_websocket
# ---------------------------------------------------------------------------


class TestDisconnectWebsocket:
    @pytest.mark.asyncio
    async def test_cancels_running_task(self):
        client = _make_client()
        # AsyncMock with side_effect=CancelledError will raise CancelledError when awaited
        mock_task = AsyncMock(side_effect=asyncio.CancelledError())
        mock_task.done = MagicMock(return_value=False)
        mock_task.cancel = MagicMock()
        client._sse_task = mock_task

        await client.disconnect_websocket()

        mock_task.cancel.assert_called_once()
        assert client._sse_task is None

    @pytest.mark.asyncio
    async def test_handles_task_already_done(self):
        client = _make_client()
        task = MagicMock()
        task.done = MagicMock(return_value=True)
        client._sse_task = task

        await client.disconnect_websocket()
        # Task already done, cancel should NOT be called
        task.cancel.assert_not_called()

    @pytest.mark.asyncio
    async def test_no_task_is_noop(self):
        client = _make_client()
        client._sse_task = None
        await client.disconnect_websocket()  # Should not raise

    @pytest.mark.asyncio
    async def test_task_finishes_with_exception_during_disconnect(self):
        client = _make_client()
        client._sse_task = AsyncMock(side_effect=RuntimeError("unexpected"))
        client._sse_task.done = MagicMock(return_value=False)
        client._sse_task.cancel = MagicMock()

        await client.disconnect_websocket()  # Should not raise
        assert client._sse_task is None


# ---------------------------------------------------------------------------
# execute_appliance_command
# ---------------------------------------------------------------------------


class TestExecuteApplianceCommand:
    @pytest.mark.asyncio
    async def test_success(self):
        client = _make_client()
        client._handle_api_call = AsyncMock(return_value={"status": "ok"})

        result = await client.execute_appliance_command("app1", {"temp": 180})
        assert result == {"status": "ok"}

    @pytest.mark.asyncio
    async def test_reraises_exception(self):
        client = _make_client()
        client._handle_api_call = AsyncMock(side_effect=ConfigEntryAuthFailed("auth fail"))

        with pytest.raises(ConfigEntryAuthFailed):
            await client.execute_appliance_command("app1", {"temp": 180})

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("appliance_id", "inner_command", "wire_body"),
        [
            (
                "1:TEST_PNC",
                {
                    "airConditioner": {
                        "targetTemperatureC": 24.0,
                    }
                },
                {
                    "commands": [
                        {
                            "airConditioner": {
                                "targetTemperatureC": 24.0,
                            }
                        }
                    ]
                },
            ),
            (
                "TEST_PNC",
                {
                    "targetTemperatureC": 24.0,
                },
                {
                    "targetTemperatureC": 24.0,
                },
            ),
            (
                "GORDIAS_PNC",
                {
                    "mapCommand": "selectRoomsClean",
                    "mapId": 10,
                    "type": 1,
                    "roomInfo": [
                        {
                            "roomId": 11,
                            "sweepMode": 0,
                            "vacuumMode": "standard",
                            "waterPumpRate": "off",
                            "numberOfCleaningRepetitions": 1,
                        }
                    ],
                },
                {
                    "mapCommand": "selectRoomsClean",
                    "mapId": 10,
                    "type": 1,
                    "roomInfo": [
                        {
                            "roomId": 11,
                            "sweepMode": 0,
                            "vacuumMode": "standard",
                            "waterPumpRate": "off",
                            "numberOfCleaningRepetitions": 1,
                        }
                    ],
                },
            ),
            (
                "CYBELE_PNC",
                {
                    "mapCommand": "selectRoomsClean",
                    "mapId": 10,
                    "type": 0,
                    "roomInfo": [{"roomId": 11}],
                },
                {
                    "mapCommand": "selectRoomsClean",
                    "mapId": 10,
                    "type": 0,
                    "roomInfo": [{"roomId": 11}],
                },
            ),
            (
                "DH_PNC",
                {"executeCommand": "ON"},
                {"executeCommand": "ON"},
            ),
            (
                "DH_PNC",
                {"targetHumidity": 55},
                {"targetHumidity": 55},
            ),
            (
                "HUSKY_PNC",
                {"mode": "DRY"},
                {"mode": "DRY"},
            ),
            (
                "HD_PNC",
                {"lightIntensity": 70},
                {"lightIntensity": 70},
            ),
            (
                "SO_PNC",
                {"upperOven": {"cavityLight": True}},
                {"upperOven": {"cavityLight": True}},
            ),
        ],
    )
    async def test_final_request_wraps_dam_command_once(
        self,
        appliance_id: str,
        inner_command: dict,
        wire_body: dict,
    ):
        """The SDK owns the DAM envelope at the final request boundary."""
        client = _make_client()
        sdk_client = ApplianceClient.__new__(ApplianceClient)
        request_bodies: list[dict] = []

        async def capture_request(method: str, url: str, json_body: dict | None = None):
            if json_body is not None:
                request_bodies.append(json_body)
            return {"status": "ok"}

        setattr(sdk_client, "_send_authorized_request", capture_request)
        client._client = sdk_client

        await client.execute_appliance_command(appliance_id, inner_command)

        assert request_bodies == [wire_body]

    @pytest.mark.asyncio
    async def test_rejects_pre_wrapped_dam_command(self):
        """Platform code cannot accidentally double-wrap a DAM command."""
        client = _make_client()
        client._client.send_command = AsyncMock()

        with pytest.raises(ValueError, match="inner command only"):
            await client.execute_appliance_command(
                "1:TEST_PNC",
                {"commands": [{"airConditioner": {"targetTemperatureC": 24.0}}]},
            )

        client._client.send_command.assert_not_called()


# ---------------------------------------------------------------------------
# get_user_metadata
# ---------------------------------------------------------------------------


class TestGetUserMetadata:
    @pytest.mark.asyncio
    async def test_returns_mock_metadata(self):
        client = _make_client()
        result = await client.get_user_metadata()
        assert result == {"userId": "mock_user"}


# ---------------------------------------------------------------------------
# close
# ---------------------------------------------------------------------------


class TestClose:
    @pytest.mark.asyncio
    async def test_close_disconnects(self):
        hass = MagicMock()
        client = _make_client(hass=hass)
        client.disconnect_websocket = AsyncMock()

        await client.close()

        client.disconnect_websocket.assert_called_once()

    @pytest.mark.asyncio
    async def test_close_without_handler_is_safe(self):
        client = _make_client()
        client.disconnect_websocket = AsyncMock()

        await client.close()  # Should not raise
        client.disconnect_websocket.assert_called_once()


# ---------------------------------------------------------------------------
# retry_with_backoff — L89: NetworkError when loop never executes
# ---------------------------------------------------------------------------


class TestRetryWithBackoffNetworkErrorFallback:
    @pytest.mark.asyncio
    async def test_negative_max_retries_raises_network_error(self):
        """L89: range(0) loop never runs → last_exception is None → NetworkError."""
        from custom_components.electrolux_custom.exceptions import NetworkError

        async def dummy():
            return "unreachable"

        with pytest.raises(NetworkError, match="All retry attempts failed"):
            await retry_with_backoff(dummy, max_retries=-1)


# ---------------------------------------------------------------------------
# get_appliance_capabilities — inner _get_capabilities() execution (L469-472)
# ---------------------------------------------------------------------------


class TestGetApplianceCapabilitiesInnerFunction:
    @pytest.mark.asyncio
    async def test_inner_get_capabilities_function_executed(self):
        """L469-472: inner _get_capabilities() coroutine is awaited by safe_api_call."""
        client = _make_client()

        mock_result = MagicMock()
        mock_result.capabilities = {"mode": {"type": "string", "access": "readwrite"}}
        client._handle_api_call = AsyncMock(return_value=mock_result)
        client._client.get_appliance_details = MagicMock(return_value=MagicMock())

        caps = await client.get_appliance_capabilities("APP123")
        assert caps == {"mode": {"type": "string", "access": "readwrite"}}


# ---------------------------------------------------------------------------
# watch_for_appliance_state_updates — exception during SSE setup (L564-566)
# ---------------------------------------------------------------------------


class TestWatchForApplianceStateUpdatesException:
    @pytest.mark.asyncio
    async def test_exception_during_sse_setup_logs_and_reraises(self):
        """L564-566: exception raised inside try block is caught, logged, re-raised."""
        client = _make_client()

        # Make remove_all_listeners_by_appliance_id raise an exception
        client._client.remove_all_listeners_by_appliance_id = MagicMock(side_effect=RuntimeError("SSE setup exploded"))

        with pytest.raises(RuntimeError, match="SSE setup exploded"):
            await client.watch_for_appliance_state_updates(["APP1"], lambda x: None)


# ---------------------------------------------------------------------------
# _handle_sse_failure callback — task ended without exception (L580)
# ---------------------------------------------------------------------------


class TestHandleSseFailureNoException:
    @pytest.mark.asyncio
    async def test_task_ended_no_exception_logs_debug(self):
        """L580: task.cancelled()=False and task.exception()=None → logs 'ended unexpectedly'."""

        client = _make_client(hass=MagicMock())

        # Capture which branch is taken by observing the mock task
        done_callbacks = []

        class FakeTask:
            def cancelled(self):
                return False

            def exception(self):
                return None  # No exception — triggers the else branch (L580)

            def add_done_callback(self, cb):
                done_callbacks.append(cb)

            def done(self):
                return False

        fake_task = FakeTask()

        async def fake_stream():
            pass

        if client.hass:
            client.hass.async_create_task = MagicMock(return_value=fake_task)

        with patch(
            "custom_components.electrolux_custom.api_client.asyncio.create_task",
            return_value=fake_task,
        ):
            client._client.remove_all_listeners_by_appliance_id = MagicMock()
            client._client.add_listener = MagicMock()
            client._client.start_event_stream = MagicMock(return_value=fake_stream())
            await client.watch_for_appliance_state_updates(["APP1"], lambda x: None)

        # Fire the done callback with the fake_task to exercise L580
        assert len(done_callbacks) == 1
        done_callbacks[0](fake_task)  # triggers the else branch → L580 log


# ---------------------------------------------------------------------------
# disconnect_websocket — exception in outer except (L590-591)
# ---------------------------------------------------------------------------


class TestDisconnectWebsocketException:
    @pytest.mark.asyncio
    async def test_outer_exception_is_logged_not_raised(self):
        """L590-591: exception raised inside disconnect_websocket's outer try → logged."""
        client = _make_client()

        # Make _sse_task.done() raise to trigger the outer except block
        mock_task = MagicMock()
        mock_task.done.side_effect = RuntimeError("task broken")
        client._sse_task = mock_task

        # Should not raise — exception is caught and logged
        await client.disconnect_websocket()


# ---------------------------------------------------------------------------
# L580: disconnect_websocket CancelledError path
# ---------------------------------------------------------------------------


class TestDisconnectWebsocketCancelledPath:
    @pytest.mark.asyncio
    async def test_cancelled_error_on_await_sse_task_is_logged(self):
        """L580: await self._sse_task raises CancelledError → logged at debug level."""
        import asyncio

        client = _make_client()

        # Use a proper awaitable that raises CancelledError
        class _CancelledAwaitable:
            """Awaitable that raises CancelledError when awaited."""

            def done(self):
                return False

            def cancel(self):
                pass

            def __await__(self):
                raise asyncio.CancelledError("task was cancelled")
                yield  # makes this a generator-based awaitable

        client._sse_task = _CancelledAwaitable()  # type: ignore[assignment]
        # Should not raise — CancelledError is caught and logged
        await client.disconnect_websocket()
        assert client._sse_task is None


# ---------------------------------------------------------------------------
# L283-287: _report_token_refresh_error with no hass
# ---------------------------------------------------------------------------


class TestReportTokenRefreshErrorNoHass:
    @pytest.mark.asyncio
    async def test_no_hass_logs_warning_and_returns(self):
        """L283-287: _report_token_refresh_error with hass=None → warning logged, returns."""
        client = _make_client(hass=None)
        client.hass = None
        # Should not raise
        await client._report_token_refresh_error("test refresh failure")


# ---------------------------------------------------------------------------
# _SseStreamDropFilter — #343: expected SSE stream drops are not errors
# ---------------------------------------------------------------------------

SDK_LOGGER_NAME = "electrolux_group_developer_sdk.client.appliance_client"


class TestSseStreamDropFilter:
    def _make_record(self, message: str, level: int = logging.ERROR) -> logging.LogRecord:
        return logging.LogRecord(
            name=SDK_LOGGER_NAME,
            level=level,
            pathname="",
            lineno=0,
            msg=message,
            args=(),
            exc_info=None,
        )

    def _filter(self, record: logging.LogRecord) -> logging.LogRecord:
        _SseStreamDropFilter().filter(record)
        return record

    def test_reported_payload_truncation_is_downgraded(self):
        """The exact record reported in #343 lands as a warning, not an error."""
        record = self._make_record(
            "Unexpected SSE error: Response payload is not completed: "
            "<TransferEncodingError: 400, message='Not enough data to satisfy transfer length header.'>"
        )
        self._filter(record)
        assert record.levelno == logging.WARNING
        assert record.levelname == "WARNING"

    def test_server_closed_connection_is_downgraded(self):
        record = self._filter(self._make_record("Unexpected SSE error: Server disconnected"))
        assert record.levelno == logging.WARNING

    def test_sdk_connection_error_is_downgraded(self):
        """The SDK's ConnectionError branch for a clean server-side close is downgraded too."""
        record = self._filter(self._make_record("SSE connection error: SSE connection closed by server"))
        assert record.levelno == logging.WARNING

    def test_read_timeout_is_downgraded(self):
        record = self._filter(self._make_record("SSE connection error: SSE stream read timed out"))
        assert record.levelno == logging.WARNING

    def test_lazily_formatted_message_is_downgraded(self):
        """The SDK logs with %s placeholders; matching happens after formatting."""
        record = logging.LogRecord(
            name=SDK_LOGGER_NAME,
            level=logging.ERROR,
            pathname="",
            lineno=0,
            msg="Unexpected SSE error: %s",
            args=("Response payload is not completed",),
            exc_info=None,
        )
        self._filter(record)
        assert record.levelno == logging.WARNING

    def test_token_refresh_failure_keeps_error_level(self):
        """Auth failures on the same logger are real errors (#343 release note case)."""
        record = self._filter(self._make_record("Unexpected SSE error: Token expired and refresh failed"))
        assert record.levelno == logging.ERROR

    def test_http_status_error_keeps_error_level(self):
        record = self._filter(self._make_record("SSE HTTP error: 401 - unauthorized"))
        assert record.levelno == logging.ERROR

    def test_json_decode_failure_keeps_error_level(self):
        record = self._filter(self._make_record("Failed to decode SSE JSON: {not json"))
        assert record.levelno == logging.ERROR

    def test_benign_drop_below_error_level_is_left_alone(self):
        record = self._filter(self._make_record("Unexpected SSE error: Server disconnected", level=logging.DEBUG))
        assert record.levelno == logging.DEBUG

    def test_unformattable_record_does_not_break_logging(self):
        record = logging.LogRecord(
            name=SDK_LOGGER_NAME,
            level=logging.ERROR,
            pathname="",
            lineno=0,
            msg="%d",
            args=("not-a-number",),
            exc_info=None,
        )
        # getMessage() raises TypeError on the bad placeholder; the filter swallows it
        assert _SseStreamDropFilter().filter(record) is True
        assert record.levelno == logging.ERROR


# ---------------------------------------------------------------------------
# ElectroluxApiClient — SSE log filter attachment (#343)
# ---------------------------------------------------------------------------


class TestApiClientSseLogFilter:
    def test_client_attaches_filter_to_sdk_logger(self):
        client = _make_client()
        sdk_logger = logging.getLogger(SDK_LOGGER_NAME)
        assert client._sse_log_filter in sdk_logger.filters
        assert client._sse_log_logger is sdk_logger

    @pytest.mark.asyncio
    async def test_close_removes_filter_from_sdk_logger(self):
        client = _make_client()
        sdk_logger = logging.getLogger(SDK_LOGGER_NAME)
        log_filter = client._sse_log_filter
        client.disconnect_websocket = AsyncMock()

        await client.close()

        assert log_filter not in sdk_logger.filters
        assert client._sse_log_filter is None
        assert client._sse_log_logger is None

    @pytest.mark.asyncio
    async def test_sdk_error_reaches_handlers_as_warning(self, caplog):
        """End to end: the SDK's ERROR for a dropped stream is captured as a WARNING."""
        client = _make_client()
        sdk_logger = logging.getLogger(SDK_LOGGER_NAME)
        try:
            with caplog.at_level(logging.DEBUG):
                sdk_logger.error(
                    "Unexpected SSE error: Response payload is not completed: %s",
                    "<TransferEncodingError: 400, message='Not enough data to satisfy transfer length header.'>",
                )
            captured = [record for record in caplog.records if record.name == SDK_LOGGER_NAME]
            assert captured, "expected the SDK record to reach the log handlers"
            assert captured[-1].levelno == logging.WARNING
        finally:
            client.disconnect_websocket = AsyncMock()
            await client.close()


# ---------------------------------------------------------------------------
# get_interactive_maps
# ---------------------------------------------------------------------------


class TestGetInteractiveMaps:
    @pytest.mark.asyncio
    async def test_returns_map_dicts(self):
        client = _make_client()
        maps = [{"id": "map-1", "name": "Ground floor", "zones": []}]
        client._handle_api_call = AsyncMock(return_value=maps)

        assert await client.get_interactive_maps("rvc1") == maps

    @pytest.mark.asyncio
    async def test_drops_non_dict_items(self):
        client = _make_client()
        client._handle_api_call = AsyncMock(return_value=[{"id": "map-1"}, "junk", None])

        assert await client.get_interactive_maps("rvc1") == [{"id": "map-1"}]

    @pytest.mark.asyncio
    async def test_non_list_response_is_empty(self):
        client = _make_client()
        client._handle_api_call = AsyncMock(return_value=None)

        assert await client.get_interactive_maps("rvc1") == []


class TestApplianceListeners:
    def test_add_replaces_existing_listener_registration(self):
        client = _make_client()
        callback = MagicMock()

        client.add_appliance_listener("rvc1", callback)

        client._client.remove_all_listeners_by_appliance_id.assert_called_once_with("rvc1")
        client._client.add_listener.assert_called_once_with("rvc1", callback)

    def test_remove_clears_appliance_listeners(self):
        client = _make_client()

        client.remove_appliance_listeners("rvc1")

        client._client.remove_all_listeners_by_appliance_id.assert_called_once_with("rvc1")


# ---------------------------------------------------------------------------
# get_memory_maps
# ---------------------------------------------------------------------------


class TestGetMemoryMaps:
    @pytest.mark.asyncio
    async def test_returns_map_dicts(self):
        client = _make_client()
        maps = [
            {
                "id": "10",
                "name": "Ground floor",
                "currentMap": True,
                "rooms": [{"id": "11", "name": "Kitchen"}],
            }
        ]
        client._handle_api_call = AsyncMock(return_value=maps)

        assert await client.get_memory_maps("rvc1") == maps

    @pytest.mark.asyncio
    async def test_drops_non_dict_items(self):
        client = _make_client()
        client._handle_api_call = AsyncMock(return_value=[{"id": "10"}, "junk", None])

        assert await client.get_memory_maps("rvc1") == [{"id": "10"}]

    @pytest.mark.asyncio
    async def test_non_list_response_is_empty(self):
        client = _make_client()
        client._handle_api_call = AsyncMock(return_value=None)

        assert await client.get_memory_maps("rvc1") == []
