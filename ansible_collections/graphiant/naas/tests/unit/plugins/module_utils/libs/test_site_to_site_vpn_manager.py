# -*- coding: utf-8 -*-
# Copyright (c) Graphiant, Inc. | GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt)
"""Unit tests for SiteToSiteVpnManager."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from ansible_collections.graphiant.naas.plugins.module_utils.libs.exceptions import ConfigurationError

from ansible_collections.graphiant.naas.plugins.module_utils.libs.site_to_site_vpn_manager import (
    SiteToSiteVpnManager,
)

_drop_secrets = SiteToSiteVpnManager._drop_secrets


def test_drop_secrets_removes_preshared_key() -> None:
    vpn = {"name": "vpn-1", "presharedKey": "top-secret"}
    result = _drop_secrets(vpn)
    assert "presharedKey" not in result
    assert result["name"] == "vpn-1"


def test_drop_secrets_removes_md5_password() -> None:
    vpn = {"name": "vpn-1", "bgp": {"md5Password": "bgp-secret", "asn": 65001}}
    result = _drop_secrets(vpn)
    assert "md5Password" not in result["bgp"]
    assert result["bgp"]["asn"] == 65001


def test_drop_secrets_removes_both_secrets() -> None:
    vpn = {
        "name": "vpn-1",
        "presharedKey": "psk-secret",
        "bgp": {"md5Password": "bgp-secret", "remoteIp": "10.0.0.1"},
    }
    result = _drop_secrets(vpn)
    assert "presharedKey" not in result
    assert "md5Password" not in result["bgp"]
    assert result["bgp"]["remoteIp"] == "10.0.0.1"


def test_drop_secrets_handles_list() -> None:
    data = [
        {"name": "vpn-1", "presharedKey": "s1"},
        {"name": "vpn-2", "presharedKey": "s2", "md5Password": "m2"},
    ]
    result = _drop_secrets(data)
    assert isinstance(result, list)
    assert "presharedKey" not in result[0]
    assert "presharedKey" not in result[1]
    assert "md5Password" not in result[1]


def test_drop_secrets_handles_none() -> None:
    assert _drop_secrets(None) is None


def test_drop_secrets_handles_scalar() -> None:
    assert _drop_secrets("unchanged") == "unchanged"
    assert _drop_secrets(42) == 42


def test_drop_secrets_nested_list_of_dicts() -> None:
    data = {"vpns": [{"presharedKey": "s", "port": 500}]}
    result = _drop_secrets(data)
    assert "presharedKey" not in result["vpns"][0]
    assert result["vpns"][0]["port"] == 500


def test_drop_secrets_empty_bgp_dict_passes_through() -> None:
    """Static-routing VPNs show bgp: {} in API state; _drop_secrets must not corrupt it."""
    vpn = {"port": 500, "bgp": {}, "static": {"destinationPrefix": ["0.0.0.0/0"]}}
    result = _drop_secrets(vpn)
    assert result["bgp"] == {}
    assert result["static"] == {"destinationPrefix": ["0.0.0.0/0"]}


def test_drop_secrets_empty_static_dict_passes_through() -> None:
    """BGP-routing VPNs show static: {} in API state; _drop_secrets must not corrupt it."""
    vpn = {"port": 500, "bgp": {"peerAsn": 123, "md5Password": "secret"}, "static": {}}
    result = _drop_secrets(vpn)
    assert result["static"] == {}
    assert "md5Password" not in result["bgp"]
    assert result["bgp"]["peerAsn"] == 123


def test_drop_secrets_non_secret_ike_fields_pass_through() -> None:
    """localIkePeerIdentity and remoteIkePeerIdentity are not secrets and must be preserved."""
    vpn = {
        "presharedKey": "top-secret",
        "localIkePeerIdentity": "192.168.1.1",
        "remoteIkePeerIdentity": "10.0.0.1",
    }
    result = _drop_secrets(vpn)
    assert "presharedKey" not in result
    assert result["localIkePeerIdentity"] == "192.168.1.1"
    assert result["remoteIkePeerIdentity"] == "10.0.0.1"


def test_drop_secrets_bgp_address_families_list_passes_through() -> None:
    """API returns addressFamilies as a list with extra fields (id, holdTimer, keepaliveTimer);
    _drop_secrets must leave them intact since they contain no secrets."""
    vpn = {
        "bgp": {
            "peerAsn": 123,
            "holdTimer": 90,
            "keepaliveTimer": 30,
            "addressFamilies": [{"addressFamily": "ipv4", "id": 1612592}],
        }
    }
    result = _drop_secrets(vpn)
    assert result["bgp"]["holdTimer"] == 90
    assert result["bgp"]["keepaliveTimer"] == 30
    assert result["bgp"]["addressFamilies"] == [{"addressFamily": "ipv4", "id": 1612592}]


def test_drop_secrets_delete_before_snapshot_is_redacted() -> None:
    """Verify the delete diff before-snapshot pattern used in delete_site_to_site_vpn."""
    existing_s2s = {
        "vpn-1": {
            "presharedKey": "replace-with-your-preshared-key1",
            "bgp": {"md5Password": "replace-with-your-bgp-md5-password1"},
        }
    }
    to_delete = ["vpn-1"]
    before_snapshot = {"siteToSiteVpn": {n: _drop_secrets(existing_s2s.get(n)) for n in to_delete}}
    assert "presharedKey" not in before_snapshot["siteToSiteVpn"]["vpn-1"]
    assert "md5Password" not in before_snapshot["siteToSiteVpn"]["vpn-1"]["bgp"]


# ---------------------------------------------------------------------------
# _validate_vpn_config -- references checked before the comparison (create only)
# ---------------------------------------------------------------------------

def _make_manager() -> SiteToSiteVpnManager:
    config_utils = MagicMock()
    config_utils.gsdk = MagicMock()
    mgr = SiteToSiteVpnManager(config_utils)
    mgr.gsdk.get_lan_segments_dict.return_value = {"lan-1": 1, "lan-2": 2}
    mgr.gsdk.get_global_ipsec_profiles.return_value = {"Default VPN Profile": object(), "prof-a": object()}
    return mgr


_EDGE = {"circuits": [{"name": "c-gi2"}, {"name": "c-gi5"}]}

_VALID = {"name": "vpn-1", "lan": "lan-1", "localCircuit": "c-gi2", "vpnProfile": "prof-a"}


@pytest.mark.parametrize(
    "cfg",
    [
        _VALID,
        {**_VALID, "vpnProfile": "Default VPN Profile"},
        {k: v for k, v in _VALID.items() if k != "vpnProfile"},  # profile omitted -> API default
        {**_VALID, "vpnProfile": None},
        {**_VALID, "lan": "lan-2"},  # segment need only exist in the enterprise
    ],
)
def test_validate_vpn_config_accepts_valid(cfg) -> None:
    _make_manager()._validate_vpn_config(cfg, _EDGE, "vpn-1", "edge-1")  # must not raise


@pytest.mark.parametrize(
    "change, match, hint, listing",
    [
        (
            {"localCircuit": "no-such-circuit"},
            "localCircuit 'no-such-circuit' not found on this edge",
            "interface_management.yml --tags wan",
            "Circuits on this edge: ['c-gi2', 'c-gi5']",
        ),
        (
            {"lan": "no-such-seg"},
            "LAN segment 'no-such-seg' does not exist in this enterprise",
            "lan_segments_management.yml --tags configure",
            "LAN segments in this enterprise: ['lan-1', 'lan-2']",
        ),
        (
            {"vpnProfile": "no-such-profile"},
            "vpnProfile 'no-such-profile' not found",
            "site_to_site_vpn.yml --tags vpn_profiles",
            "VPN profiles in this enterprise: ['Default VPN Profile', 'prof-a']",
        ),
    ],
)
def test_validate_vpn_config_rejects_bad_reference(change, match, hint, listing) -> None:
    with pytest.raises(ConfigurationError, match=match) as exc:
        _make_manager()._validate_vpn_config({**_VALID, **change}, _EDGE, "vpn-1", "edge-1")
    msg = str(exc.value)
    assert "Device 'edge-1', VPN 'vpn-1'" in msg
    assert hint in msg
    assert listing in msg


def test_validate_vpn_config_fetches_enterprise_lists_once() -> None:
    mgr = _make_manager()
    for _attempt in range(3):
        mgr._validate_vpn_config(_VALID, _EDGE, "vpn-1", "edge-1")
    assert mgr.gsdk.get_lan_segments_dict.call_count == 1
    assert mgr.gsdk.get_global_ipsec_profiles.call_count == 1


def _create_cfg(**overrides) -> dict:
    vpn = {**_VALID, "presharedKey": "k", "destinationAddress": "100.1.1.1", **overrides}
    return {"siteToSiteVpn": [{"edge-1": [vpn]}]}


def _device_info() -> SimpleNamespace:
    return SimpleNamespace(device=SimpleNamespace(ipsec_tunnels=[]), to_dict=lambda: {"device": _EDGE})


def test_create_fails_before_any_push_on_bad_reference() -> None:
    """A bad reference fails before validation/push, so a dry run catches it too."""
    mgr = _make_manager()
    mgr.gsdk.get_device_id.return_value = 42
    mgr.gsdk.get_device_info.return_value = _device_info()
    with patch.object(mgr, "render_config_file", return_value=_create_cfg(localCircuit="nope")), \
         patch.object(mgr, "execute_concurrent_tasks") as push:
        with pytest.raises(ConfigurationError, match="localCircuit 'nope' not found on this edge"):
            mgr.create_site_to_site_vpn("f.yaml")
    push.assert_not_called()


def test_create_valid_config_proceeds_to_push() -> None:
    mgr = _make_manager()
    mgr.gsdk.get_device_id.return_value = 42
    mgr.gsdk.get_device_info.return_value = _device_info()
    with patch.object(mgr, "render_config_file", return_value=_create_cfg()), \
         patch.object(mgr, "execute_concurrent_tasks") as push:
        result = mgr.create_site_to_site_vpn("f.yaml")
    assert result["changed"] is True
    assert push.call_count == 2  # show_validated_payload, then put_device_config


def test_diff_before_is_driven_by_config() -> None:
    """--diff "before" shows only the VPNs and fields in the config, so other VPNs on the device and
    API-filled fields don't render as removals."""
    existing = {
        "vpn-1": {
            "vpnProfile": "prof-a",
            "lan": "lan-1",
            "localIkePeerIdentity": "100.64.1.1",
            "bgp": {},
            "static": {"destinationPrefix": ["0.0.0.0/0"], "extra": 1},
        },
        "vpn-2": {"vpnProfile": "prof-a"},
    }
    intended = {
        "vpn-1": {"vpnProfile": "Default VPN Profile", "lan": "lan-1", "static": {"destinationPrefix": ["0.0.0.0/0"]}},
        "vpn-new": {"lan": "lan-1"},
    }
    assert SiteToSiteVpnManager._diff_before(intended, existing) == {
        "vpn-1": {"vpnProfile": "prof-a", "lan": "lan-1", "static": {"destinationPrefix": ["0.0.0.0/0"]}},
    }


@pytest.mark.parametrize(
    "existing_routing, intended_routing, removed",
    [
        ({"bgp": {"peerAsn": 123}, "static": {}}, {"static": {"destinationPrefix": ["0.0.0.0/0"]}}, "bgp"),
        ({"static": {"destinationPrefix": ["0.0.0.0/0"]}, "bgp": {}}, {"bgp": {"peerAsn": 123}}, "static"),
    ],
)
def test_diff_before_shows_replaced_routing_mode(existing_routing, intended_routing, removed) -> None:
    """Switching routing mode replaces the other mode on the device, so "before" keeps it and the diff
    shows it being removed (scalar fields still merge and stay projected)."""
    existing = {"vpn-1": {"lan": "lan-1", "mtu": 1400, **existing_routing}}
    intended = {"vpn-1": {"lan": "lan-1", **intended_routing}}
    before = SiteToSiteVpnManager._diff_before(intended, existing)["vpn-1"]
    assert before[removed] == existing_routing[removed]
    assert removed not in intended["vpn-1"]  # so the diff renders it as removed
    assert "mtu" not in before  # merged field the config doesn't set stays hidden


def test_diff_before_same_routing_mode_not_extended() -> None:
    """Same mode on both sides: an empty other-mode stub on the device isn't shown."""
    existing = {"vpn-1": {"static": {"destinationPrefix": ["0.0.0.0/0"]}, "bgp": {}}}
    intended = {"vpn-1": {"static": {"destinationPrefix": ["0.0.0.0/0"]}}}
    assert SiteToSiteVpnManager._diff_before(intended, existing) == {
        "vpn-1": {"static": {"destinationPrefix": ["0.0.0.0/0"]}}
    }


# ---------------------------------------------------------------------------
# Lookup failures -> "could not validate", not "not found"
# ---------------------------------------------------------------------------

def test_validate_empty_profiles_is_could_not_validate() -> None:
    mgr = _make_manager()
    mgr.gsdk.get_global_ipsec_profiles.return_value = {}  # API error swallowed by the client
    with pytest.raises(ConfigurationError, match="could not validate vpnProfile 'prof-a'") as exc:
        mgr._validate_vpn_config(_VALID, _EDGE, "vpn-1", "edge-1")
    assert "not found" not in str(exc.value)


def test_validate_empty_lan_segments_is_could_not_validate() -> None:
    mgr = _make_manager()
    mgr.gsdk.get_lan_segments_dict.return_value = {}
    with pytest.raises(ConfigurationError, match="could not validate lan 'lan-1'") as exc:
        mgr._validate_vpn_config(_VALID, _EDGE, "vpn-1", "edge-1")
    assert "does not exist" not in str(exc.value)


def test_validate_no_circuits_is_could_not_validate() -> None:
    mgr = _make_manager()
    with pytest.raises(ConfigurationError, match="could not validate localCircuit 'c-gi2'") as exc:
        mgr._validate_vpn_config(_VALID, {"circuits": []}, "vpn-1", "edge-1")
    assert "not found" not in str(exc.value)


def test_empty_enterprise_lists_are_not_cached() -> None:
    """An empty (possibly failed) lookup is retried on the next VPN instead of being cached."""
    mgr = _make_manager()
    mgr.gsdk.get_global_ipsec_profiles.side_effect = [{}, {"prof-a": object()}]
    with pytest.raises(ConfigurationError, match="could not validate"):
        mgr._validate_vpn_config(_VALID, _EDGE, "vpn-1", "edge-1")
    mgr._validate_vpn_config(_VALID, _EDGE, "vpn-2", "edge-1")  # second call succeeds
    assert mgr.gsdk.get_global_ipsec_profiles.call_count == 2


def test_create_fails_with_could_not_read_device_when_get_fails() -> None:
    mgr = _make_manager()
    mgr.gsdk.get_device_id.return_value = 42
    mgr.gsdk.get_device_info.return_value = None  # API error swallowed by the client
    with patch.object(mgr, "render_config_file", return_value=_create_cfg()), \
         patch.object(mgr, "execute_concurrent_tasks") as push:
        with pytest.raises(ConfigurationError, match="could not read the device configuration"):
            mgr.create_site_to_site_vpn("f.yaml")
    push.assert_not_called()


# --- static destinationPrefix: device merges the list; routes via the tunnel add prefixes ---


@pytest.mark.parametrize(
    "prefix, expected",
    [
        ("1.1.1.1/32", "1.1.1.1"),
        ("1.1.1.1", "1.1.1.1"),
        ("0.0.0.0/0", "0.0.0.0/0"),
        ("10.1.0.0/16", "10.1.0.0/16"),
        ("2001:db8::1/128", "2001:db8::1"),
        ("2001:db8::/32", "2001:db8::/32"),
        ("not-a-prefix", "not-a-prefix"),
    ],
)
def test_normalize_prefix(prefix, expected) -> None:
    assert SiteToSiteVpnManager._normalize_prefix(prefix) == expected


@pytest.mark.parametrize(
    "intended, existing, covered",
    [
        (["0.0.0.0/0"], ["0.0.0.0/0", "1.1.1.1"], True),  # extra device prefix (static route via tunnel)
        (["b", "a"], ["a", "b"], True),  # order ignored
        (["0.0.0.0/0", "10.9.9.0/24"], ["0.0.0.0/0"], False),  # new prefix -> push
        ([], ["0.0.0.0/0"], True),
    ],
)
def test_prefixes_covered(intended, existing, covered) -> None:
    assert SiteToSiteVpnManager._prefixes_covered(intended, existing) is covered


def test_diff_before_hides_extra_device_prefixes() -> None:
    intended = {"vpn-1": {"static": {"destinationPrefix": ["0.0.0.0/0", "10.9.9.0/24"]}}}
    existing = {"vpn-1": {"static": {"destinationPrefix": ["0.0.0.0/0", "1.1.1.1"]}}}
    before = SiteToSiteVpnManager._diff_before(intended, existing)
    assert before == {"vpn-1": {"static": {"destinationPrefix": ["0.0.0.0/0"]}}}
    assert existing["vpn-1"]["static"]["destinationPrefix"] == ["0.0.0.0/0", "1.1.1.1"]  # not mutated


def _device_with_tunnel(prefixes) -> SimpleNamespace:
    tunnel = {
        "name": "vpn-1", "lan": "lan-1", "localCircuit": "c-gi2", "vpnProfile": "prof-a",
        "destinationAddress": "100.1.1.1", "static": {"destinationPrefix": prefixes},
    }
    t = SimpleNamespace(name="vpn-1", to_dict=lambda: dict(tunnel))
    return SimpleNamespace(device=SimpleNamespace(ipsec_tunnels=[t]), to_dict=lambda: {"device": _EDGE})


def _run_create(config_prefixes, device_prefixes):
    mgr = _make_manager()
    mgr.gsdk.get_device_id.return_value = 42
    mgr.gsdk.get_device_info.return_value = _device_with_tunnel(device_prefixes)
    cfg = _create_cfg(routing={"static": {"destinationPrefix": config_prefixes}})
    with patch.object(mgr, "render_config_file", return_value=cfg), \
         patch.object(mgr, "execute_concurrent_tasks") as push:
        result = mgr.create_site_to_site_vpn("f.yaml")
    return result, push


@pytest.mark.parametrize(
    "config_prefixes, device_prefixes",
    [
        (["0.0.0.0/0"], ["0.0.0.0/0", "1.1.1.1"]),  # static route via the tunnel added 1.1.1.1/32
        (["10.2.0.0/16", "0.0.0.0/0"], ["0.0.0.0/0", "10.2.0.0/16"]),  # order
        (["1.1.1.1/32"], ["1.1.1.1"]),  # device drops /32
    ],
)
def test_create_is_idempotent_when_device_has_configured_prefixes(config_prefixes, device_prefixes) -> None:
    result, push = _run_create(config_prefixes, device_prefixes)
    assert result["changed"] is False
    push.assert_not_called()


def test_create_pushes_new_prefix_and_diff_shows_only_the_addition() -> None:
    result, push = _run_create(["0.0.0.0/0", "10.9.9.0/24"], ["0.0.0.0/0", "1.1.1.1"])
    assert result["changed"] is True
    assert push.call_count == 2
    plan = result["diff_plan"][0]
    assert plan["before"]["siteToSiteVpn"]["vpn-1"]["static"] == {"destinationPrefix": ["0.0.0.0/0"]}
    assert plan["after"]["siteToSiteVpn"]["vpn-1"]["static"] == {"destinationPrefix": ["0.0.0.0/0", "10.9.9.0/24"]}
