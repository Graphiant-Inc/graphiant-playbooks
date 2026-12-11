# -*- coding: utf-8 -*-
# Copyright (c) Graphiant, Inc. | GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt)
"""Unit tests for StaticRoutesManager."""

from __future__ import annotations

import pytest
from unittest.mock import MagicMock, patch

from ansible_collections.graphiant.naas.plugins.module_utils.libs.static_routes_manager import StaticRoutesManager
from ansible_collections.graphiant.naas.plugins.module_utils.libs.exceptions import ConfigurationError


def _make_manager() -> StaticRoutesManager:
    config_utils = MagicMock()
    config_utils.gsdk = MagicMock()
    return StaticRoutesManager(config_utils)


# ---------------------------------------------------------------------------
# _normalize_route
# ---------------------------------------------------------------------------

def test_normalize_route_none_returns_none() -> None:
    assert StaticRoutesManager._normalize_route(None) is None


def test_normalize_route_non_dict_returns_none() -> None:
    assert StaticRoutesManager._normalize_route("bad") is None


def test_normalize_route_int_admin_distance() -> None:
    route = {"destinationPrefix": "10.0.0.0/8", "administrativeDistance": 10, "nextHops": []}
    norm = StaticRoutesManager._normalize_route(route)
    assert norm["administrativeDistance"] == {"distance": "10"}


def test_normalize_route_dict_admin_distance() -> None:
    route = {"destinationPrefix": "10.0.0.0/8", "administrativeDistance": {"distance": 20}, "nextHops": []}
    norm = StaticRoutesManager._normalize_route(route)
    assert norm["administrativeDistance"] == {"distance": "20"}


def test_normalize_route_sorts_next_hops() -> None:
    route = {
        "destinationPrefix": "0.0.0.0/0",
        "nextHops": [
            {"nextHopAddress": "192.168.1.2"},
            {"nextHopAddress": "192.168.1.1"},
        ],
    }
    norm = StaticRoutesManager._normalize_route(route)
    addrs = [nh["nextHopAddress"] for nh in norm["nextHops"]]
    assert addrs == sorted(addrs)


def test_normalize_route_canonicalizes_outgoing_interface_aliases() -> None:
    route = {
        "destinationPrefix": "0.0.0.0/0",
        "nextHops": [{"thirdPartyIpsecTunnel": "tun0"}],
    }
    norm = StaticRoutesManager._normalize_route(route)
    assert norm["nextHops"][0]["outgoingInterface"] == "tun0"


# ---------------------------------------------------------------------------
# _build_next_hop
# ---------------------------------------------------------------------------

def test_build_next_hop_interface() -> None:
    nh = StaticRoutesManager._build_next_hop({"interface": "eth0", "nextHopAddress": "10.0.0.1"})
    assert nh == {"interface": "eth0", "nextHopAddress": "10.0.0.1"}


def test_build_next_hop_circuit() -> None:
    nh = StaticRoutesManager._build_next_hop({"circuit": "wan-1"})
    assert nh == {"circuit": "wan-1"}


def test_build_next_hop_ipsec_tunnel() -> None:
    nh = StaticRoutesManager._build_next_hop({"thirdPartyIpsecTunnel": "tun0"})
    assert nh == {"thirdPartyIpsecTunnel": "tun0"}


def test_build_next_hop_invalid_raises() -> None:
    with pytest.raises(ConfigurationError, match="Invalid nextHop"):
        StaticRoutesManager._build_next_hop({"unknown": "x"})


def test_build_next_hop_non_dict_raises() -> None:
    with pytest.raises(ConfigurationError):
        StaticRoutesManager._build_next_hop("bad")


# ---------------------------------------------------------------------------
# _build_static_routes
# ---------------------------------------------------------------------------

def test_build_static_routes_configure() -> None:
    routes = [{"destinationPrefix": "10.0.0.0/8", "nextHops": [{"interface": "eth0"}]}]
    result = StaticRoutesManager._build_static_routes(routes, "configure")
    assert "10.0.0.0/8" in result
    assert result["10.0.0.0/8"]["route"]["destinationPrefix"] == "10.0.0.0/8"


def test_build_static_routes_deconfigure_sets_null_route() -> None:
    routes = [{"destinationPrefix": "10.0.0.0/8", "nextHops": []}]
    result = StaticRoutesManager._build_static_routes(routes, "deconfigure")
    assert result["10.0.0.0/8"] == {"route": None}


def test_build_static_routes_dict_input() -> None:
    routes_dict = {"10.1.0.0/16": {"nextHops": [{"circuit": "wan-1"}]}}
    result = StaticRoutesManager._build_static_routes(routes_dict, "configure")
    assert "10.1.0.0/16" in result


def test_build_static_routes_missing_prefix_raises() -> None:
    with pytest.raises(ConfigurationError, match="destinationPrefix"):
        StaticRoutesManager._build_static_routes([{"nextHops": []}], "configure")


# ---------------------------------------------------------------------------
# _payload_differs_from_existing
# ---------------------------------------------------------------------------

def _device_info_with_routes(seg_name: str, prefix: str, next_hop_addr: str) -> dict:
    return {
        "device": {
            "segments": [{"name": seg_name}],
            "edge": {
                "segments": {
                    seg_name: {
                        "staticRoutes": {
                            prefix: {
                                "route": {
                                    "destinationPrefix": prefix,
                                    "nextHops": [{"nextHopAddress": next_hop_addr}],
                                }
                            }
                        }
                    }
                }
            }
        }
    }


def test_payload_differs_returns_true_when_route_changed() -> None:
    mgr = _make_manager()
    payload = {
        "edge": {"segments": {"lan-1": {"staticRoutes": {
            "10.0.0.0/8": {"route": {"destinationPrefix": "10.0.0.0/8", "nextHops": [{"nextHopAddress": "10.0.0.2"}]}}
        }}}}
    }
    device_info = _device_info_with_routes("lan-1", "10.0.0.0/8", "10.0.0.1")
    assert mgr._payload_differs_from_existing(payload, device_info) is True


def test_payload_differs_returns_false_when_route_matches() -> None:
    mgr = _make_manager()
    payload = {
        "edge": {"segments": {"lan-1": {"staticRoutes": {
            "10.0.0.0/8": {"route": {"destinationPrefix": "10.0.0.0/8", "nextHops": [{"nextHopAddress": "10.0.0.1"}]}}
        }}}}
    }
    device_info = _device_info_with_routes("lan-1", "10.0.0.0/8", "10.0.0.1")
    assert mgr._payload_differs_from_existing(payload, device_info) is False


def test_payload_differs_deconfigure_no_op_when_already_absent() -> None:
    mgr = _make_manager()
    payload = {"edge": {"segments": {"lan-1": {"staticRoutes": {"192.168.0.0/24": {"route": None}}}}}}
    device_info = {"device": {"edge": {"segments": {"lan-1": {"staticRoutes": {}}}}}}
    assert mgr._payload_differs_from_existing(payload, device_info) is False


# ---------------------------------------------------------------------------
# apply_static_routes — idempotency and diff_plan
# ---------------------------------------------------------------------------

_YAML_CFG = {
    "staticRoutes": [
        {
            "edge-1": {
                "segments": [
                    {
                        "lanSegment": "lan-1-test",
                        "staticRoutes": [
                            {"destinationPrefix": "10.0.0.0/8", "nextHops": [{"nextHopAddress": "10.0.0.1"}]}
                        ],
                    }
                ]
            }
        }
    ]
}


def test_apply_static_routes_skips_when_no_diff() -> None:
    mgr = _make_manager()
    mgr.gsdk.get_device_id.return_value = 42
    device_info = _device_info_with_routes("lan-1-test", "10.0.0.0/8", "10.0.0.1")
    info_mock = MagicMock()
    info_mock.to_dict.return_value = device_info
    mgr.gsdk.get_device_info.return_value = info_mock

    with patch.object(mgr, "render_config_file", return_value=_YAML_CFG):
        result = mgr.apply_static_routes("f.yaml", operation="configure")

    assert result["changed"] is False
    assert "edge-1" in result["skipped_devices"]
    mgr.gsdk.put_device_config_raw.assert_not_called()


def test_apply_static_routes_sets_diff_plan_when_change_needed() -> None:
    mgr = _make_manager()
    mgr.gsdk.get_device_id.return_value = 42
    device_info = _device_info_with_routes("lan-1-test", "10.0.0.0/8", "192.168.99.1")
    info_mock = MagicMock()
    info_mock.to_dict.return_value = device_info
    mgr.gsdk.get_device_info.return_value = info_mock

    with patch.object(mgr, "render_config_file", return_value=_YAML_CFG), \
         patch.object(mgr, "execute_concurrent_tasks"):
        result = mgr.apply_static_routes("f.yaml", operation="configure")

    assert result["diff_plan"]
    entry = result["diff_plan"][0]
    assert entry["device"] == "edge-1"
    assert entry["branch"] == "edge.segments"
    assert "segments" in entry["before"]
    assert "segments" in entry["after"]


def test_apply_static_routes_unsupported_operation_raises() -> None:
    mgr = _make_manager()
    with patch.object(mgr, "render_config_file", return_value=_YAML_CFG):
        with pytest.raises(ConfigurationError, match="Unsupported"):
            mgr.apply_static_routes("f.yaml", operation="reset")


# ---------------------------------------------------------------------------
# _validate_device_payload — edge references
# ---------------------------------------------------------------------------

# lan-1 has Gi1 and Gi6.2000; Gi2 is on other-seg; Gi3 has no segment.
_EDGE = {
    "segments": [{"name": "lan-1"}, {"name": "other-seg"}],
    "interfaces": [
        {"name": "GigabitEthernet1", "lan": "lan-1"},
        {"name": "GigabitEthernet2", "lan": {"name": "other-seg"}},
        {"name": "GigabitEthernet3"},
        {"name": "GigabitEthernet6", "subinterfaces": [{"vlan": 2000, "lan": "lan-1"}]},
    ],
    "circuits": [{"name": "c-gigabitethernet5-0-0"}],
    "ipsecTunnels": [{"name": "s2s-vpn-1"}],
}


def _payload(next_hops, seg="lan-1", operation="configure") -> dict:
    routes = StaticRoutesManager._build_static_routes(
        [{"destinationPrefix": "203.0.113.48/28", "nextHops": next_hops}], operation
    )
    return {"edge": {"segments": {seg: {"staticRoutes": routes}}}}


@pytest.mark.parametrize(
    "next_hops",
    [
        [{"interface": "null0"}],
        [{"interface": "Null0"}],
        [{"interface": "GigabitEthernet1", "nextHopAddress": "10.0.0.1"}],
        [{"interface": "GigabitEthernet6.2000", "nextHopAddress": "10.0.0.1"}],
        [{"circuit": "c-gigabitethernet5-0-0"}],
        [{"thirdPartyIpsecTunnel": "s2s-vpn-1"}],
        [{"nextHopAddress": "10.0.0.1"}],
    ],
)
def test_validate_accepts_valid_next_hops(next_hops) -> None:
    mgr = _make_manager()
    payload = _payload(next_hops)
    assert mgr._validate_device_payload(payload, _EDGE, "configure", "edge-1") is payload


@pytest.mark.parametrize(
    "next_hops, match",
    [
        ([{"interface": "GigabitEthernet99/0/0", "nextHopAddress": "10.0.0.1"}], "does not exist on this edge"),
        ([{"interface": "GigabitEthernet6.99", "nextHopAddress": "10.0.0.1"}], "does not exist on this edge"),
        ([{"interface": "GigabitEthernet2", "nextHopAddress": "10.0.0.1"}], "is not on LAN segment 'lan-1'"),
        ([{"interface": "GigabitEthernet3", "nextHopAddress": "10.0.0.1"}], "is not on LAN segment 'lan-1'"),
        ([{"interface": "GigabitEthernet1"}], "requires a 'nextHopAddress'"),
        ([{"circuit": "no-such-circuit"}], r"circuit 'no-such-circuit' not found on this edge"),
        ([{"thirdPartyIpsecTunnel": "no-such-tunnel"}], r"thirdPartyIpsecTunnel 'no-such-tunnel' not found"),
        # a bad hop is caught even after a good one
        ([{"interface": "null0"}, {"circuit": "nope"}], "circuit 'nope' not found"),
    ],
)
def test_validate_rejects_bad_next_hops(next_hops, match) -> None:
    mgr = _make_manager()
    with pytest.raises(ConfigurationError, match=match):
        mgr._validate_device_payload(_payload(next_hops), _EDGE, "configure", "edge-1")


def test_validate_error_lists_valid_choices() -> None:
    mgr = _make_manager()
    with pytest.raises(ConfigurationError) as exc:
        mgr._validate_device_payload(
            _payload([{"interface": "GigabitEthernet2", "nextHopAddress": "10.0.0.1"}]), _EDGE, "configure", "edge-1"
        )
    msg = str(exc.value)
    assert "route 203.0.113.48/28" in msg
    assert "['GigabitEthernet1', 'GigabitEthernet6.2000']" in msg
    with pytest.raises(ConfigurationError) as exc:
        mgr._validate_device_payload(_payload([{"circuit": "x"}]), _EDGE, "configure", "edge-1")
    assert "Circuits on this edge: ['c-gigabitethernet5-0-0']" in str(exc.value)


@pytest.mark.parametrize(
    "next_hops, hint",
    [
        ([{"interface": "GigabitEthernet99/0/0", "nextHopAddress": "10.0.0.1"}], "interface_management.yml --tags lan"),
        ([{"interface": "GigabitEthernet2", "nextHopAddress": "10.0.0.1"}], "interface_management.yml --tags lan"),
        ([{"circuit": "x"}], "interface_management.yml --tags wan"),
        ([{"thirdPartyIpsecTunnel": "x"}], "site_to_site_vpn.yml --tags create"),
    ],
)
def test_validate_errors_include_how_to_configure_hint(next_hops, hint) -> None:
    """Each 'not found' error says how to create the missing reference, like the segment error."""
    mgr = _make_manager()
    with pytest.raises(ConfigurationError) as exc:
        mgr._validate_device_payload(_payload(next_hops), _EDGE, "configure", "edge-1")
    assert hint in str(exc.value)


def test_validate_rejects_segment_not_on_edge_on_configure() -> None:
    mgr = _make_manager()
    with pytest.raises(ConfigurationError, match="LAN segment 'no-such-seg' is not configured on this edge") as exc:
        mgr._validate_device_payload(
            _payload([{"interface": "null0"}], seg="no-such-seg"), _EDGE, "configure", "edge-1"
        )
    assert "interface_management.yml --tags lan" in str(exc.value)
    assert "['lan-1', 'other-seg']" in str(exc.value)


def test_validate_deconfigure_drops_segment_not_on_edge() -> None:
    mgr = _make_manager()
    payload = {
        "edge": {
            "segments": {
                "lan-1": {"staticRoutes": {"10.0.0.0/8": {"route": None}}},
                "gone-seg": {"staticRoutes": {"10.1.0.0/16": {"route": None}}},
            }
        }
    }
    out = mgr._validate_device_payload(payload, _EDGE, "deconfigure", "edge-1")
    assert set(out["edge"]["segments"]) == {"lan-1"}
    assert set(payload["edge"]["segments"]) == {"lan-1", "gone-seg"}  # input not mutated


def test_validate_deconfigure_skips_next_hop_checks() -> None:
    """Deconfigure sends route: null, so next hops are never checked."""
    mgr = _make_manager()
    payload = _payload([{"circuit": "no-such-circuit"}], operation="deconfigure")
    assert mgr._validate_device_payload(payload, _EDGE, "deconfigure", "edge-1") is payload


def test_apply_configure_fails_fast_on_bad_reference_in_check_mode() -> None:
    """A bad reference fails before the diff/push, so a dry run catches it too."""
    mgr = _make_manager()
    mgr.gsdk.get_device_id.return_value = 42
    info_mock = MagicMock()
    info_mock.to_dict.return_value = {"device": _EDGE}
    mgr.gsdk.get_device_info.return_value = info_mock
    cfg = {
        "staticRoutes": [
            {"edge-1": {"segments": [{"lanSegment": "lan-1", "staticRoutes": [
                {"destinationPrefix": "203.0.113.48/28", "nextHops": [{"circuit": "no-such-circuit"}]}
            ]}]}}
        ]
    }
    with patch.object(mgr, "render_config_file", return_value=cfg), \
         patch.object(mgr, "execute_concurrent_tasks") as push:
        with pytest.raises(ConfigurationError, match="circuit 'no-such-circuit' not found"):
            mgr.apply_static_routes("f.yaml", operation="configure")
    push.assert_not_called()


def test_apply_deconfigure_only_missing_segment_is_noop() -> None:
    mgr = _make_manager()
    mgr.gsdk.get_device_id.return_value = 42
    info_mock = MagicMock()
    info_mock.to_dict.return_value = {"device": _EDGE}
    mgr.gsdk.get_device_info.return_value = info_mock
    cfg = {
        "staticRoutes": [
            {"edge-1": {"segments": [{"lanSegment": "gone-seg", "staticRoutes": [
                {"destinationPrefix": "10.1.0.0/16"}
            ]}]}}
        ]
    }
    with patch.object(mgr, "render_config_file", return_value=cfg), \
         patch.object(mgr, "execute_concurrent_tasks") as push:
        result = mgr.apply_static_routes("f.yaml", operation="deconfigure")
    assert result["changed"] is False
    assert result["skipped_devices"] == ["edge-1"]
    push.assert_not_called()


# ---------------------------------------------------------------------------
# Lookup failures -> "could not validate", not "not found"
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "next_hops, missing_key, match",
    [
        ([{"circuit": "c-gigabitethernet5-0-0"}], "circuits", "could not validate circuit"),
        ([{"thirdPartyIpsecTunnel": "s2s-vpn-1"}], "ipsecTunnels", "could not validate thirdPartyIpsecTunnel"),
        ([{"interface": "GigabitEthernet1", "nextHopAddress": "10.0.0.1"}], "interfaces",
         "could not validate interface"),
    ],
)
def test_validate_empty_device_list_is_could_not_validate(next_hops, missing_key, match) -> None:
    mgr = _make_manager()
    edge = {k: v for k, v in _EDGE.items() if k != missing_key}
    with pytest.raises(ConfigurationError, match=match) as exc:
        mgr._validate_device_payload(_payload(next_hops), edge, "configure", "edge-1")
    assert "not found" not in str(exc.value) and "does not exist" not in str(exc.value)


@pytest.mark.parametrize("operation", ["configure", "deconfigure"])
def test_validate_no_edge_segments_is_could_not_validate(operation) -> None:
    """No segments at all means the device read failed -- even deconfigure must not silently skip."""
    mgr = _make_manager()
    edge = {k: v for k, v in _EDGE.items() if k != "segments"}
    with pytest.raises(ConfigurationError, match="could not validate LAN segments"):
        mgr._validate_device_payload(_payload([{"interface": "null0"}], operation=operation), edge, operation, "edge-1")


def test_apply_empty_device_get_is_could_not_read() -> None:
    mgr = _make_manager()
    mgr.gsdk.get_device_id.return_value = 42
    info_mock = MagicMock()
    info_mock.to_dict.return_value = {}
    mgr.gsdk.get_device_info.return_value = info_mock
    with patch.object(mgr, "render_config_file", return_value=_YAML_CFG), \
         patch.object(mgr, "execute_concurrent_tasks") as push:
        with pytest.raises(ConfigurationError, match="could not read the device configuration"):
            mgr.apply_static_routes("f.yaml", operation="configure")
    push.assert_not_called()
