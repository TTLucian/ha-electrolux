"""Test ElectroluxTokenManager token refresh with 401 Unauthorized response."""

import asyncio
import time
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.electrolux_custom.util import ElectroluxTokenManager


class TestElectroluxTokenManager401:
    """Test token refresh behavior with 401 Unauthorized response."""

    @pytest.mark.asyncio
    async def test_get_auth_data_401_triggers_callback(self):
        """Test that get_auth_data triggers auth error callback on 401 during refresh."""
        # Create mock callback to track if it's called
        mock_callback = AsyncMock()

        # Create expired JWT payload (expired 1 hour ago)
        expired_time = int(time.time()) - 3600
        mock_jwt_payload = {"exp": expired_time, "sub": "test_user"}

        # Create token manager instance
        token_manager = ElectroluxTokenManager(
            access_token="test_access",
            refresh_token="test_refresh",
            api_key="test_api_key",
        )

        # Set the auth error callback
        token_manager.set_auth_error_callback(mock_callback)

        # Mock the request to raise a 401 Unauthorized error
        mock_exception = Exception("401 Unauthorized")
        with (
            patch(
                "custom_components.electrolux_custom.token_manager.jwt.decode",
                return_value=mock_jwt_payload,
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.request",
                side_effect=mock_exception,
            ),
        ):
            # Call get_auth_data (this will trigger refresh due to expired token)
            # SDK raises exception when refresh fails
            with pytest.raises(Exception, match="Token expired and refresh failed"):
                await token_manager.get_auth_data()

            # Assert that the auth error callback was triggered with the error message
            mock_callback.assert_called_once()
            call_args = mock_callback.call_args[0][0]  # First positional argument
            assert "401 Unauthorized" in call_args

    @pytest.mark.asyncio
    async def test_get_auth_data_400_invalid_grant_triggers_callback(self):
        """Test that get_auth_data triggers auth error callback on 400 Bad Request with invalid_grant."""
        # Create mock callback to track if it's called
        mock_callback = AsyncMock()

        # Create expired JWT payload (expired 1 hour ago)
        expired_time = int(time.time()) - 3600
        mock_jwt_payload = {"exp": expired_time, "sub": "test_user"}

        # Create token manager instance
        token_manager = ElectroluxTokenManager(
            access_token="test_access",
            refresh_token="test_refresh",
            api_key="test_api_key",
        )

        # Set the auth error callback
        token_manager.set_auth_error_callback(mock_callback)

        # Mock the request to raise a 400 Bad Request with invalid_grant error
        mock_exception = Exception("400 Bad Request: invalid grant")
        with (
            patch(
                "custom_components.electrolux_custom.token_manager.jwt.decode",
                return_value=mock_jwt_payload,
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.request",
                side_effect=mock_exception,
            ),
        ):
            # Call get_auth_data (this will trigger refresh)
            # SDK raises exception when refresh fails
            with pytest.raises(Exception, match="Token expired and refresh failed"):
                await token_manager.get_auth_data()

            # Assert that the auth error callback was triggered with the error message
            mock_callback.assert_called_once()
            call_args = mock_callback.call_args[0][0]  # First positional argument
            assert "invalid grant" in call_args

    @pytest.mark.asyncio
    async def test_get_auth_data_200_refreshes_token(self):
        """Test that get_auth_data successfully refreshes expired token."""
        # Create expired JWT payload (expired 1 hour ago)
        expired_time = int(time.time()) - 3600
        mock_expired_jwt = {"exp": expired_time, "sub": "test_user"}

        # Create fresh JWT payload (expires in 12 hours)
        fresh_time = int(time.time()) + 43200
        mock_fresh_jwt = {"exp": fresh_time, "sub": "test_user"}

        # Create token manager instance
        token_manager = ElectroluxTokenManager(
            access_token="test_access",
            refresh_token="test_refresh",
            api_key="test_api_key",
        )

        # Mock the request to return a successful 200 OK response
        mock_response = {
            "accessToken": "new_access_token",
            "refreshToken": "new_refresh_token",
            "expiresIn": 43200,
        }

        jwt_decode_call_count = [0]

        def mock_jwt_decode(token, **kwargs):
            jwt_decode_call_count[0] += 1
            # First calls check old token (expired), later calls check new token (fresh)
            if token == "test_access":
                return mock_expired_jwt
            else:
                return mock_fresh_jwt

        with (
            patch(
                "custom_components.electrolux_custom.token_manager.jwt.decode",
                side_effect=mock_jwt_decode,
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.request",
                return_value=mock_response,
            ),
        ):
            # Call get_auth_data (this will trigger refresh due to expired token)
            auth_data = await token_manager.get_auth_data()

            # Assert that the returned auth data has the new tokens
            assert auth_data.access_token == "new_access_token"
            assert auth_data.refresh_token == "new_refresh_token"
            assert auth_data.api_key == "test_api_key"

            # Verify token is now considered valid
            assert token_manager.is_token_valid() is True

    @pytest.mark.asyncio
    async def test_concurrent_sdk_refresh_calls(self):
        """Test concurrent refresh_token() calls don't cause race conditions."""
        fixed_time = 1000000000

        # Calculate times relative to the mocked time
        expired_time = fixed_time - 3600  # Expired 1 hour ago
        mock_expired_jwt = {"exp": expired_time, "sub": "test_user"}

        # Fresh token after refresh
        fresh_time = fixed_time + 43200  # Expires in 12 hours
        mock_fresh_jwt = {"exp": fresh_time, "sub": "test_user"}

        token_manager = ElectroluxTokenManager(
            access_token="test_access",
            refresh_token="test_refresh",
            api_key="test_api_key",
        )

        refresh_call_count = 0
        jwt_call_count = 0

        async def mock_request(method, url, json_body):
            nonlocal refresh_call_count
            refresh_call_count += 1
            await asyncio.sleep(0.1)  # Simulate network delay
            return {
                "accessToken": f"new_access_{refresh_call_count}",
                "refreshToken": f"new_refresh_{refresh_call_count}",
                "expiresIn": 43200,
            }

        def mock_jwt_decode(token, **kwargs):
            nonlocal jwt_call_count
            jwt_call_count += 1
            # First token is always expired to force refresh
            # After refresh, new tokens are fresh
            if "new_access" in token:
                return mock_fresh_jwt
            else:
                return mock_expired_jwt

        with (
            patch(
                "custom_components.electrolux_custom.token_manager.jwt.decode",
                side_effect=mock_jwt_decode,
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.request",
                side_effect=mock_request,
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.time.time",
                return_value=1000000000,
            ),
        ):
            # Simulate SDK calling refresh_token() directly from 3 concurrent 401 responses
            results = await asyncio.gather(
                token_manager.refresh_token(),
                token_manager.refresh_token(),
                token_manager.refresh_token(),
            )

            # All should succeed (no "Invalid grant")
            assert all(results), "All concurrent refresh calls should succeed"

            # Should only make ONE actual HTTP request (others wait and skip due to lock)
            assert refresh_call_count == 1, f"Expected 1 HTTP request, got {refresh_call_count}"

            # Verify tokens were updated
            auth_data = await token_manager.get_auth_data()
            assert "new_access_1" in auth_data.access_token
            assert "new_refresh_1" in auth_data.refresh_token

    @pytest.mark.asyncio
    async def test_proactive_refresh_15_min_buffer(self):
        """Test that tokens are proactively refreshed 15 minutes before expiry."""
        current_time = int(time.time())
        # Token expires in 10 minutes (600 seconds) - should trigger refresh
        expiring_soon_time = current_time + 600
        mock_expiring_jwt = {"exp": expiring_soon_time, "sub": "test_user"}

        # Fresh token expires in 12 hours
        fresh_time = current_time + 43200
        mock_fresh_jwt = {"exp": fresh_time, "sub": "test_user"}

        token_manager = ElectroluxTokenManager(
            access_token="test_access",
            refresh_token="test_refresh",
            api_key="test_api_key",
        )

        mock_response = {
            "accessToken": "refreshed_token",
            "refreshToken": "refreshed_refresh",
            "expiresIn": 43200,
        }

        refresh_called = False

        async def mock_request(method, url, json_body):
            nonlocal refresh_called
            refresh_called = True
            return mock_response

        def mock_jwt_decode(token, **kwargs):
            if token == "test_access":
                return mock_expiring_jwt
            else:
                return mock_fresh_jwt

        with (
            patch(
                "custom_components.electrolux_custom.token_manager.jwt.decode",
                side_effect=mock_jwt_decode,
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.request",
                side_effect=mock_request,
            ),
        ):
            # SDK's get_auth_data() should trigger proactive refresh
            auth_data = await token_manager.get_auth_data()

            # Verify refresh was called proactively
            assert refresh_called, "Proactive refresh should have been triggered"
            assert auth_data.access_token == "refreshed_token"

    @pytest.mark.asyncio
    async def test_valid_token_no_refresh(self):
        """Test that valid tokens don't trigger unnecessary refresh."""
        current_time = int(time.time())
        # Token expires in 2 hours (7200 seconds) - should NOT trigger refresh
        valid_time = current_time + 7200
        mock_valid_jwt = {"exp": valid_time, "sub": "test_user"}

        token_manager = ElectroluxTokenManager(
            access_token="test_access",
            refresh_token="test_refresh",
            api_key="test_api_key",
        )

        refresh_called = False

        async def mock_request(method, url, json_body):
            nonlocal refresh_called
            refresh_called = True
            return {}

        with (
            patch(
                "custom_components.electrolux_custom.token_manager.jwt.decode",
                return_value=mock_valid_jwt,
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.request",
                side_effect=mock_request,
            ),
        ):
            # Should return auth data without refresh
            auth_data = await token_manager.get_auth_data()

            # Verify NO refresh was called
            assert not refresh_called, "Valid token should not trigger refresh"
            assert auth_data.access_token == "test_access"

    @pytest.mark.asyncio
    async def test_refresh_cooldown_after_failure(self):
        """Test that failed refresh sets up cooldown tracking.

        This verifies that _last_failed_refresh is set and _consecutive_failures
        is tracked correctly. The actual cooldown enforcement is tested in
        test_exponential_backoff_on_repeated_failures.
        """
        fixed_time = 1000000000
        # Token expires in 10 minutes (within 15-min buffer, so needs refresh)
        expiring_time = fixed_time + 600
        mock_expiring_jwt = {"exp": expiring_time, "sub": "test_user"}

        mock_exception = Exception("Network error")
        refresh_attempts = 0

        async def mock_request(method, url, json_body):
            nonlocal refresh_attempts
            refresh_attempts += 1
            raise mock_exception

        # Patch time.time() before creating TokenManager to avoid clock skew detection
        # during initialization
        with (
            patch(
                "custom_components.electrolux_custom.token_manager.jwt.decode",
                return_value=mock_expiring_jwt,
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.request",
                side_effect=mock_request,
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.time.time",
                return_value=fixed_time,
            ),
        ):
            token_manager = ElectroluxTokenManager(
                access_token="test_access",
                refresh_token="test_refresh",
                api_key="test_api_key",
            )

            # Verify initial state
            assert token_manager._consecutive_failures == 0
            assert token_manager._last_failed_refresh == 0

            # First refresh fails (token is expiring, triggers refresh)
            result1 = await token_manager.refresh_token()
            assert result1 is False
            assert refresh_attempts == 1

            # Verify cooldown tracking is set up correctly
            assert token_manager._consecutive_failures == 1
            assert token_manager._last_failed_refresh == fixed_time

    @pytest.mark.asyncio
    async def test_token_update_callback_with_expiry(self):
        """Test that token update callback receives expiry timestamp."""
        fixed_time = 1000000000
        expired_time = fixed_time - 3600  # Expired 1 hour ago
        mock_expired_jwt = {"exp": expired_time, "sub": "test_user"}

        fresh_time = fixed_time + 43200  # Expires in 12 hours
        mock_fresh_jwt = {"exp": fresh_time, "sub": "test_user"}

        token_manager = ElectroluxTokenManager(
            access_token="test_access",
            refresh_token="test_refresh",
            api_key="test_api_key",
        )

        callback_data = {}

        def mock_callback_with_expiry(access_token, refresh_token, api_key, expires_at):
            callback_data["access_token"] = access_token
            callback_data["refresh_token"] = refresh_token
            callback_data["expires_at"] = expires_at

        token_manager.set_token_update_callback_with_expiry(mock_callback_with_expiry)

        mock_response = {
            "accessToken": "new_token",
            "refreshToken": "new_refresh",
            "expiresIn": 43200,
        }

        def mock_jwt_decode(token, **kwargs):
            if token == "test_access":
                return mock_expired_jwt
            elif "new_token" in token:
                return mock_fresh_jwt
            else:
                return mock_expired_jwt

        with (
            patch(
                "custom_components.electrolux_custom.token_manager.jwt.decode",
                side_effect=mock_jwt_decode,
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.request",
                return_value=mock_response,
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.time.time",
                return_value=fixed_time,
            ),
        ):
            # Trigger refresh via get_auth_data since token is expired
            await token_manager.get_auth_data()

            # Verify callback was called with expiry timestamp
            assert callback_data["access_token"] == "new_token"
            assert callback_data["refresh_token"] == "new_refresh"
            assert callback_data["expires_at"] == fixed_time + 43200

    @pytest.mark.asyncio
    async def test_jwt_decode_failure_forces_refresh(self):
        """Test that JWT decode failure marks token as invalid and forces refresh."""
        token_manager = ElectroluxTokenManager(
            access_token="malformed_token",
            refresh_token="test_refresh",
            api_key="test_api_key",
        )

        # JWT decode raises exception for malformed token
        with patch(
            "custom_components.electrolux_custom.token_manager.jwt.decode",
            side_effect=Exception("Invalid JWT"),
        ):
            # is_token_valid should return False for malformed token
            assert token_manager.is_token_valid() is False

    @pytest.mark.asyncio
    async def test_missing_exp_claim_marks_invalid(self):
        """Test that JWT without exp claim is marked as invalid."""
        mock_jwt_no_exp = {"sub": "test_user"}  # Missing 'exp' claim

        token_manager = ElectroluxTokenManager(
            access_token="test_access",
            refresh_token="test_refresh",
            api_key="test_api_key",
        )

        with patch(
            "custom_components.electrolux_custom.token_manager.jwt.decode",
            return_value=mock_jwt_no_exp,
        ):
            # Token should be considered invalid without exp claim
            assert token_manager.is_token_valid() is False

    @pytest.mark.asyncio
    async def test_network_error_doesnt_trigger_reauth(self):
        """Test that network errors don't trigger reauth callback."""
        mock_callback = AsyncMock()

        expired_time = int(time.time()) - 3600
        mock_expired_jwt = {"exp": expired_time, "sub": "test_user"}

        token_manager = ElectroluxTokenManager(
            access_token="test_access",
            refresh_token="test_refresh",
            api_key="test_api_key",
        )

        token_manager.set_auth_error_callback(mock_callback)

        # Network error (not auth error)
        mock_exception = Exception("Connection timeout")

        with (
            patch(
                "custom_components.electrolux_custom.token_manager.jwt.decode",
                return_value=mock_expired_jwt,
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.request",
                side_effect=mock_exception,
            ),
        ):
            result = await token_manager.refresh_token()

            # Refresh should fail but NOT trigger reauth
            assert result is False
            mock_callback.assert_not_called()

    @pytest.mark.asyncio
    async def test_exponential_backoff_on_repeated_failures(self):
        """Test that consecutive failures trigger progressive exponential backoff (15→30→60→120→240→300s)."""
        fixed_time = 1000000000
        expired_time = fixed_time - 3600
        mock_expired_jwt = {"exp": expired_time, "sub": "test_user"}

        token_manager = ElectroluxTokenManager(
            access_token="test_access",
            refresh_token="test_refresh",
            api_key="test_api_key",
        )

        mock_exception = Exception("Network error")
        refresh_attempts = 0

        async def mock_request(method, url, json_body):
            nonlocal refresh_attempts
            refresh_attempts += 1
            raise mock_exception

        current_time = fixed_time

        def mock_time():
            return current_time

        with (
            patch(
                "custom_components.electrolux_custom.token_manager.jwt.decode",
                return_value=mock_expired_jwt,
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.request",
                side_effect=mock_request,
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.time.time",
                side_effect=mock_time,
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.random.uniform",
                return_value=1.0,
            ),
        ):
            # First failure: cooldown = 15s
            result1 = await token_manager.refresh_token()
            assert result1 is False
            assert token_manager._consecutive_failures == 1
            assert token_manager._current_backoff == 15.0
            assert refresh_attempts == 1

            # Advance time by 16 seconds (past first cooldown)
            current_time += 16

            # Second failure: cooldown = 30s
            result2 = await token_manager.refresh_token()
            assert result2 is False
            assert token_manager._consecutive_failures == 2
            assert token_manager._current_backoff == 30.0
            assert refresh_attempts == 2

            # Advance time by 31 seconds (past second cooldown)
            current_time += 31

            # Third failure: cooldown = 60s
            result3 = await token_manager.refresh_token()
            assert result3 is False
            assert token_manager._consecutive_failures == 3
            assert token_manager._current_backoff == 60.0
            assert refresh_attempts == 3

            # Advance time by 61 seconds (past third cooldown)
            current_time += 61

            # Fourth failure: cooldown = 120s
            result4 = await token_manager.refresh_token()
            assert result4 is False
            assert token_manager._consecutive_failures == 4
            assert token_manager._current_backoff == 120.0
            assert refresh_attempts == 4

            # Advance time by 121 seconds (past fourth cooldown)
            current_time += 121

            # Fifth failure: cooldown = 240s
            result5 = await token_manager.refresh_token()
            assert result5 is False
            assert token_manager._consecutive_failures == 5
            assert token_manager._current_backoff == 240.0
            assert refresh_attempts == 5

            # Advance time by 241 seconds (past fifth cooldown)
            current_time += 241

            # Sixth failure: cooldown = 300s (capped at max)
            result6 = await token_manager.refresh_token()
            assert result6 is False
            assert token_manager._consecutive_failures == 6
            assert token_manager._current_backoff == 300.0
            assert refresh_attempts == 6

    @pytest.mark.asyncio
    async def test_expired_token_strictly_respects_backoff_cooldown(self):
        """Test that expired tokens strictly respect backoff cooldown and do not spam refresh requests."""
        fixed_time = 1000000000
        expired_time = fixed_time - 3600  # Expired 1 hour ago
        mock_expired_jwt = {"exp": expired_time, "sub": "test_user"}

        token_manager = ElectroluxTokenManager(
            access_token="test_access",
            refresh_token="test_refresh",
            api_key="test_api_key",
        )

        mock_exception = Exception("Network error")
        refresh_attempts = 0

        async def mock_request(method, url, json_body):
            nonlocal refresh_attempts
            refresh_attempts += 1
            raise mock_exception

        current_time = fixed_time

        def mock_time():
            return current_time

        with (
            patch(
                "custom_components.electrolux_custom.token_manager.jwt.decode",
                return_value=mock_expired_jwt,
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.request",
                side_effect=mock_request,
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.time.time",
                side_effect=mock_time,
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.random.uniform",
                return_value=1.0,
            ),
        ):
            # First refresh fails, setting 15s cooldown
            result1 = await token_manager.refresh_token()
            assert result1 is False
            assert refresh_attempts == 1
            assert token_manager._current_backoff == 15.0

            # is_token_valid returns False (token is expired)
            is_valid = token_manager.is_token_valid()
            assert is_valid is False

            # Immediate second refresh MUST be blocked by cooldown
            result2 = await token_manager.refresh_token()
            assert result2 is False
            assert refresh_attempts == 1, "Immediate refresh must be blocked by cooldown"

            # Advance time by 5s (< 15s cooldown) -> still blocked
            current_time += 5
            result3 = await token_manager.refresh_token()
            assert result3 is False
            assert refresh_attempts == 1, "Refresh within cooldown must be blocked"

            # Advance time past 15s cooldown -> retry allowed
            current_time += 11
            result4 = await token_manager.refresh_token()
            assert result4 is False
            assert refresh_attempts == 2, "Refresh after cooldown expired should be attempted"

    @pytest.mark.asyncio
    async def test_token_refresh_429_classified_as_transient(self):
        """Test that HTTP 429 Too Many Requests is classified as transient (does not trigger reauth latch)."""
        fixed_time = 1000000000
        token_manager = ElectroluxTokenManager(
            access_token="test_access",
            refresh_token="test_refresh",
            api_key="test_api_key",
        )
        mock_auth_cb = AsyncMock()
        token_manager.set_auth_error_callback(mock_auth_cb)

        with (
            patch.object(token_manager, "is_token_valid", return_value=False),
            patch(
                "custom_components.electrolux_custom.token_manager.request",
                side_effect=Exception(
                    "ClientResponseError: 429, message='', url='https://api.developer.electrolux.one/api/v1/token/refresh'"
                ),
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.time.time",
                return_value=fixed_time,
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.random.uniform",
                return_value=1.0,
            ),
        ):
            result = await token_manager.refresh_token()
            assert result is False
            assert token_manager._permanent_auth_failure is False
            assert token_manager._consecutive_failures == 1
            assert token_manager._current_backoff == 15.0
            mock_auth_cb.assert_not_called()

    @pytest.mark.asyncio
    async def test_token_refresh_503_classified_as_transient(self):
        """Test that HTTP 503 Service Unavailable is classified as transient."""
        fixed_time = 1000000000
        token_manager = ElectroluxTokenManager(
            access_token="test_access",
            refresh_token="test_refresh",
            api_key="test_api_key",
        )
        mock_auth_cb = AsyncMock()
        token_manager.set_auth_error_callback(mock_auth_cb)

        with (
            patch.object(token_manager, "is_token_valid", return_value=False),
            patch(
                "custom_components.electrolux_custom.token_manager.request",
                side_effect=Exception("503 Service Temporarily Unavailable"),
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.time.time",
                return_value=fixed_time,
            ),
        ):
            result = await token_manager.refresh_token()
            assert result is False
            assert token_manager._permanent_auth_failure is False
            assert token_manager._consecutive_failures == 1
            mock_auth_cb.assert_not_called()

    @pytest.mark.asyncio
    async def test_token_refresh_permanent_401_triggers_auth_latch(self):
        """Test that 401 Unauthorized triggers permanent auth failure latch and reauth callback."""
        fixed_time = 1000000000
        token_manager = ElectroluxTokenManager(
            access_token="test_access",
            refresh_token="test_refresh",
            api_key="test_api_key",
        )
        mock_auth_cb = AsyncMock()
        token_manager.set_auth_error_callback(mock_auth_cb)

        with (
            patch.object(token_manager, "is_token_valid", return_value=False),
            patch(
                "custom_components.electrolux_custom.token_manager.request",
                side_effect=Exception("401 Unauthorized: invalid_grant"),
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.time.time",
                return_value=fixed_time,
            ),
        ):
            result = await token_manager.refresh_token()
            assert result is False
            assert token_manager._permanent_auth_failure is True
            assert token_manager._consecutive_failures == 0
            mock_auth_cb.assert_called_once()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "error_string",
        [
            "401 connection reset",
            "401 ClientResponseError: unauthorized (connection reset by peer)",
            "ClientResponseError: 401, message='Unauthorized', url='...': connection closed",
            "invalid_grant: timeout contacting token endpoint",
        ],
    )
    async def test_token_refresh_overlapping_error_message_classified_as_permanent(self, error_string):
        """Test that compound error messages containing both permanent and transient substrings

        (e.g., '401 connection reset') are strictly classified as permanent auth failures.
        """
        fixed_time = 1000000000
        token_manager = ElectroluxTokenManager(
            access_token="test_access",
            refresh_token="test_refresh",
            api_key="test_api_key",
        )
        mock_auth_cb = AsyncMock()
        token_manager.set_auth_error_callback(mock_auth_cb)

        with (
            patch.object(token_manager, "is_token_valid", return_value=False),
            patch(
                "custom_components.electrolux_custom.token_manager.request",
                side_effect=Exception(error_string),
            ),
            patch(
                "custom_components.electrolux_custom.token_manager.time.time",
                return_value=fixed_time,
            ),
        ):
            result = await token_manager.refresh_token()
            assert result is False
            assert token_manager._permanent_auth_failure is True
            assert token_manager._consecutive_failures == 0
            mock_auth_cb.assert_called_once()


class TestTokenManagerMissingCoverage:
    """Tests targeting the remaining missed lines in token_manager.py."""

    # ── lines 70-73: is_token_valid returns False when no auth data ──────────

    def test_is_token_valid_returns_false_when_no_auth_data(self):
        """Lines 70-73 — is_token_valid returns False when _auth_data is None."""
        from custom_components.electrolux_custom.token_manager import ElectroluxTokenManager

        tm = ElectroluxTokenManager(
            access_token="tok",
            refresh_token="ref",
            api_key="key",
        )
        tm._auth_data = None  # Clear auth data
        assert tm.is_token_valid() is False

    def test_is_token_valid_returns_false_when_access_token_empty(self):
        """Lines 70-73 — is_token_valid returns False when access_token is falsy."""
        from unittest.mock import MagicMock

        from custom_components.electrolux_custom.token_manager import ElectroluxTokenManager

        tm = ElectroluxTokenManager(
            access_token="tok",
            refresh_token="ref",
            api_key="key",
        )
        mock_auth = MagicMock()
        mock_auth.access_token = ""  # falsy
        tm._auth_data = mock_auth
        assert tm.is_token_valid() is False

    # ── lines 118-120: except jwt.ExpiredSignatureError in is_token_valid ────

    def test_is_token_valid_handles_expired_signature_error(self):
        """Lines 118-120 — ExpiredSignatureError is caught and returns False."""
        from unittest.mock import patch

        import jwt as pyjwt

        from custom_components.electrolux_custom.token_manager import ElectroluxTokenManager

        tm = ElectroluxTokenManager(
            access_token="tok",
            refresh_token="ref",
            api_key="key",
        )
        with patch(
            "custom_components.electrolux_custom.token_manager.jwt.decode",
            side_effect=pyjwt.ExpiredSignatureError("token expired"),
        ):
            result = tm.is_token_valid()
        assert result is False

    # ── lines 170-175: refresh_token on cooldown ─────────────────────────────

    @pytest.mark.asyncio
    async def test_refresh_token_returns_false_on_cooldown(self):
        """Lines 170-175 — refresh_token returns False when on cooldown."""
        import time as time_module
        from unittest.mock import patch

        from custom_components.electrolux_custom.token_manager import ElectroluxTokenManager

        tm = ElectroluxTokenManager(
            access_token="tok",
            refresh_token="ref",
            api_key="key",
        )
        current_time = time_module.time()
        tm._consecutive_failures = 1
        tm._current_backoff = 30.0
        tm._last_failed_refresh = current_time - 10.0  # failed 10s ago (backoff=30s)

        with patch.object(tm, "is_token_valid", return_value=False):
            result = await tm.refresh_token()
        assert result is False

    # ── lines 188-191: refresh_token raises when auth_data is missing ─────────

    @pytest.mark.asyncio
    async def test_refresh_token_raises_when_refresh_token_is_none(self):
        """Lines 188-191 — ConfigEntryAuthFailed is raised when refresh_token is None."""
        from unittest.mock import MagicMock, patch

        from homeassistant.exceptions import ConfigEntryAuthFailed

        from custom_components.electrolux_custom.token_manager import ElectroluxTokenManager

        tm = ElectroluxTokenManager(
            access_token="tok",
            refresh_token="ref",
            api_key="key",
        )
        mock_auth = MagicMock()
        mock_auth.refresh_token = None
        tm._auth_data = mock_auth

        with (
            patch.object(tm, "is_token_valid", return_value=False),
            pytest.raises(ConfigEntryAuthFailed, match="Missing refresh token"),
        ):
            await tm.refresh_token()

    # ── line 286: no auth error callback when permanent auth error occurs ─────

    @pytest.mark.asyncio
    async def test_refresh_token_logs_warning_when_no_auth_error_callback(self):
        """Line 286 — logs warning when permanent auth error but no callback registered."""
        from unittest.mock import patch

        from custom_components.electrolux_custom.token_manager import ElectroluxTokenManager

        tm = ElectroluxTokenManager(
            access_token="tok",
            refresh_token="ref",
            api_key="key",
        )
        tm._on_auth_error = None

        with (
            patch.object(tm, "is_token_valid", return_value=False),
            patch(
                "custom_components.electrolux_custom.token_manager.request",
                side_effect=Exception("401 Unauthorized"),
            ),
        ):
            result = await tm.refresh_token()

        assert result is False


# ── lines 159-163: refresh_token skips when permanent_auth_failure is set ────


@pytest.mark.asyncio
async def test_refresh_token_returns_false_when_permanent_auth_failure():
    """L159-163: _permanent_auth_failure=True → refresh_token logs and returns False."""
    from custom_components.electrolux_custom.token_manager import ElectroluxTokenManager

    tm = ElectroluxTokenManager(
        access_token="tok",
        refresh_token="ref",
        api_key="key",
    )
    tm._permanent_auth_failure = True

    result = await tm.refresh_token()
    assert result is False
