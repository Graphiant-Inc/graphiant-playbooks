# -*- coding: utf-8 -*-
# Copyright (c) Graphiant, Inc. | GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt)
"""graphiant_utils: api_key option and GRAPHIANT_API_KEY resolution."""

from __future__ import annotations

import pytest

from ansible_collections.graphiant.naas.plugins.module_utils import graphiant_utils


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("GRAPHIANT_ACCESS_TOKEN", "GRAPHIANT_API_KEY"):
        monkeypatch.delenv(name, raising=False)


def test_argument_spec_has_api_key_with_no_log() -> None:
    spec = graphiant_utils.graphiant_portal_auth_argument_spec()
    assert spec["api_key"] == dict(type="str", required=False, no_log=True, default=None)


def test_resolved_api_key_prefers_option_and_strips(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GRAPHIANT_API_KEY", "from-env")
    assert graphiant_utils._resolved_api_key({"api_key": "  opt  "}) == "opt"  # pylint: disable=protected-access


def test_resolved_api_key_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GRAPHIANT_API_KEY", " env-key ")
    assert graphiant_utils._resolved_api_key({"api_key": "  "}) == "env-key"  # pylint: disable=protected-access


def test_resolved_api_key_none_when_unset() -> None:
    assert graphiant_utils._resolved_api_key({"api_key": None}) is None  # pylint: disable=protected-access


def test_get_graphiant_connection_api_key_only() -> None:
    conn = graphiant_utils.get_graphiant_connection({"host": "https://api.example.com", "api_key": "k"})
    assert conn.api_key == "k"
    assert conn.access_token is None


def test_get_graphiant_connection_api_key_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GRAPHIANT_API_KEY", "envkey")
    conn = graphiant_utils.get_graphiant_connection({"host": "https://api.example.com"})
    assert conn.api_key == "envkey"


def test_get_graphiant_connection_passes_all_credentials() -> None:
    conn = graphiant_utils.get_graphiant_connection(
        {
            "host": "https://api.example.com",
            "access_token": "tok",
            "api_key": "key",
            "username": "u",
            "password": "p",
        }
    )
    assert (conn.access_token, conn.api_key, conn.username, conn.password) == ("tok", "key", "u", "p")


def test_get_graphiant_connection_error_mentions_api_key() -> None:
    with pytest.raises(ValueError, match="GRAPHIANT_API_KEY"):
        graphiant_utils.get_graphiant_connection({"host": "https://api.example.com"})
