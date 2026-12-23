# -*- coding: utf-8 -*-
# Copyright (c) Graphiant, Inc. | GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt)
"""GraphiantPortalClient authentication order: API key (default), then access token, then username/password."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from ansible_collections.graphiant.naas.plugins.module_utils.libs.gcsdk_client import (
    APIError,
    ApiException,
    GraphiantPortalClient,
)

GOOD_TOKEN = "good-token"
GOOD_KEY = "gr-api.uuid.good"


class _FakeApiClient:
    """Stand-in for graphiant_sdk.ApiClient: only default_headers is used."""

    def __init__(self) -> None:
        self.default_headers = {"User-Agent": "ua"}


class _SdkWithSetApiKey(_FakeApiClient):
    """A graphiant-sdk that has ApiClient.set_api_key: the collection must not depend on it."""

    def set_api_key(self, api_key) -> None:
        raise AssertionError("set_api_key must not be called; the key is sent as a raw header")


def _api_key_header(client: GraphiantPortalClient):
    return [v for k, v in client.api_client.default_headers.items() if k.lower() == "x-api-key"]


def _make_client(access_token=None, api_key=None, username=None, password=None, api_client=None):
    with patch.object(GraphiantPortalClient, "__init__", return_value=None):
        client = GraphiantPortalClient()
    client.config = SimpleNamespace(username=username, password=password, host="https://h")
    client.api_client = api_client if api_client is not None else _FakeApiClient()
    client.api = MagicMock()
    client.bearer_token = None
    client.enterprise_info = None
    client.check_mode = False
    client._access_token = access_token  # pylint: disable=protected-access
    client._api_key = api_key  # pylint: disable=protected-access

    def fake_enterprise_info():
        """Accept only the good token (as bearer) or the good key (with an empty bearer)."""
        if client.bearer_token == f"Bearer {GOOD_TOKEN}":
            return {"enterprise_id": 1, "company_name": "via-token"}
        if client.bearer_token == "" and _api_key_header(client) == [GOOD_KEY]:
            return {"enterprise_id": 1, "company_name": "via-key"}
        return None

    client.get_enterprise_info = MagicMock(side_effect=fake_enterprise_info)

    def fake_password_login():
        if (client.config.username, client.config.password) != ("u", "p"):
            raise APIError("v1_auth_login_post: Got UnauthorizedException.")
        client.bearer_token = "Bearer from-password"
        client.enterprise_info = {"enterprise_id": 1, "company_name": "via-password"}

    client._login_with_password = MagicMock(side_effect=fake_password_login)  # pylint: disable=protected-access
    return client


def test_api_key_is_default_over_access_token() -> None:
    client = _make_client(access_token=GOOD_TOKEN, api_key=GOOD_KEY, username="u", password="p")
    client.set_bearer_token()
    assert client.enterprise_info["company_name"] == "via-key"
    assert client.bearer_token == ""
    assert _api_key_header(client) == [GOOD_KEY]
    client._login_with_password.assert_not_called()  # pylint: disable=protected-access


def test_access_token_used_when_no_api_key() -> None:
    client = _make_client(access_token=GOOD_TOKEN, username="u", password="p")
    client.set_bearer_token()
    assert client.enterprise_info["company_name"] == "via-token"
    assert client.bearer_token == f"Bearer {GOOD_TOKEN}"
    assert _api_key_header(client) == []
    client._login_with_password.assert_not_called()  # pylint: disable=protected-access


@pytest.mark.parametrize("api_client_cls", [_FakeApiClient, _SdkWithSetApiKey])
def test_api_key_alone(api_client_cls) -> None:
    client = _make_client(api_key=f"  {GOOD_KEY}  ", api_client=api_client_cls())
    client.set_bearer_token()
    assert client.enterprise_info["company_name"] == "via-key"
    assert client.bearer_token == ""
    assert _api_key_header(client) == [GOOD_KEY]


def test_api_key_is_sent_as_raw_header_replacing_any_existing() -> None:
    api_client = _FakeApiClient()
    api_client.default_headers["x-api-key"] = "stale"
    client = _make_client(api_key=GOOD_KEY, api_client=api_client)
    client.set_bearer_token()
    assert client.api_client.default_headers == {"User-Agent": "ua", "X-API-Key": GOOD_KEY}


def test_rejected_api_key_falls_back_to_access_token() -> None:
    client = _make_client(access_token=GOOD_TOKEN, api_key="revoked", username="u", password="p")
    client.set_bearer_token()
    assert client.enterprise_info["company_name"] == "via-token"
    assert client.bearer_token == f"Bearer {GOOD_TOKEN}"
    assert _api_key_header(client) == []
    client._login_with_password.assert_not_called()  # pylint: disable=protected-access


@pytest.mark.parametrize("api_client_cls", [_FakeApiClient, _SdkWithSetApiKey])
def test_rejected_api_key_is_cleared_before_password_login(api_client_cls) -> None:
    client = _make_client(api_key="revoked", username="u", password="p", api_client=api_client_cls())
    client.set_bearer_token()
    assert client.enterprise_info["company_name"] == "via-password"
    assert client.bearer_token == "Bearer from-password"
    assert _api_key_header(client) == []
    assert client.api_client.default_headers["User-Agent"] == "ua"


def test_access_token_only_rejected_without_password_keeps_message() -> None:
    client = _make_client(access_token="expired")
    with pytest.raises(APIError) as exc:
        client.set_bearer_token()
    assert str(exc.value) == (
        "Access token was invalid or expired, and username/password were not provided for fallback login."
    )


def test_token_and_key_rejected_without_password() -> None:
    client = _make_client(access_token="expired", api_key="revoked")
    with pytest.raises(APIError, match="^API key and Access token were invalid or expired"):
        client.set_bearer_token()


def test_api_key_rejected_then_password_fails() -> None:
    client = _make_client(api_key="revoked", username="u", password="wrong")
    with pytest.raises(APIError) as exc:
        client.set_bearer_token()
    assert str(exc.value).startswith(
        "API key (GRAPHIANT_API_KEY / api_key) was not accepted by the API, "
        "then username/password login also failed."
    )


def test_everything_rejected_names_both_credentials() -> None:
    client = _make_client(access_token="expired", api_key="revoked", username="u", password="wrong")
    with pytest.raises(APIError, match="API key .* and Access token .* were not accepted by the API"):
        client.set_bearer_token()


def test_no_credentials_message_mentions_api_key() -> None:
    client = _make_client()
    with pytest.raises(APIError, match="GRAPHIANT_API_KEY"):
        client.set_bearer_token()


# ---- get_enterprise_info: enterprise name lookup is best effort ----


def test_enterprise_name_lookup_failure_keeps_session() -> None:
    with patch.object(GraphiantPortalClient, "__init__", return_value=None):
        client = GraphiantPortalClient()
    client.api = MagicMock()
    client.bearer_token = ""
    client.api.v1_auth_user_get.return_value = SimpleNamespace(enterprise_id=42)
    client.api.v1_enterprises_get.side_effect = ApiException(status=403, reason="Forbidden")
    assert client.get_enterprise_info() == {"enterprise_id": 42, "company_name": None}
