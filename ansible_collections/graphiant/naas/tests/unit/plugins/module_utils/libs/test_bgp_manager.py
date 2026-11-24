# -*- coding: utf-8 -*-
# Copyright (c) Graphiant, Inc. | GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt)
"""Unit tests for BGPManager idempotency and diff support."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from ansible_collections.graphiant.naas.plugins.module_utils.libs.bgp_manager import BGPManager
from ansible_collections.graphiant.naas.plugins.module_utils.libs.device_config_common import (
    redact_sensitive_diff_pair,
)
from ansible_collections.graphiant.naas.plugins.module_utils.libs.exceptions import ConfigurationError


def _make_manager() -> BGPManager:
    config_utils = MagicMock()
    config_utils.gsdk = MagicMock()
    config_utils.template = MagicMock()
    return BGPManager(config_utils)


def _desired_payload(config: dict, action: str = "add") -> dict:
    """Build a desired device payload via the manager's static builder (no gsdk needed)."""
    route_policies = config.get("routePolicies") or []
    return BGPManager._build_bgp_peering(  # pylint: disable=protected-access
        action=action,
        segments=config.get("segments") or [],
        route_policies=route_policies,
        global_ids={name: idx + 1 for idx, name in enumerate(route_policies)},
    )


# A GET-response neighbor that exactly matches the desired defaults for 10.1.1.1/peerAs 65001.
def _get_neighbor(**overrides) -> dict:
    base = {
        "remoteAddress": "10.1.1.1",
        "peerAsn": 65001,
        "holdTimer": 90,
        "keepaliveTimer": 30,
        "multiHop": 1,
        "sendCommunity": True,
        "asOverride": False,
        "removePrivateAs": False,
        "bfd": {"enabled": False},
        "addressFamilies": [
            {"addressFamily": "ipv4"},
            {"addressFamily": "ipv6"},
        ],
    }
    base.update(overrides)
    return base


def _device_dict(neighbors=None, aggregations=None, routing_policies=None, seg_name="lan-1") -> dict:
    return {
        "segments": [
            {
                "name": seg_name,
                "bgpNeighbors": neighbors or [],
                "bgpAggregations": aggregations or [],
            }
        ],
        "routingPolicies": routing_policies or [],
    }


_NEIGHBOR_CFG = {"remoteIpv4Address": "10.1.1.1", "peerAs": 65001}


# --- normalized helpers ------------------------------------------------------

def test_normalized_desired_matches_get_for_identical_neighbor() -> None:
    payload = _desired_payload({"segments": [{"lanSegment": "lan-1", "neighbors": [_NEIGHBOR_CFG]}]})
    desired = payload["segments"]["lan-1"]["bgpNeighbors"]["10.1.1.1"]["neighbor"]
    d_norm = BGPManager._normalized_neighbor_from_desired(desired)
    e_norm = BGPManager._normalized_neighbor_from_get(_get_neighbor())
    # Every key the desired push asserts is already present with the same value.
    assert not BGPManager._sparse_differs(d_norm, e_norm)


# --- configure idempotency --------------------------------------------------

def test_device_diff_no_change_when_neighbor_matches() -> None:
    mgr = _make_manager()
    payload = _desired_payload({"segments": [{"lanSegment": "lan-1", "neighbors": [_NEIGHBOR_CFG]}]})
    device_dict = _device_dict(neighbors=[_get_neighbor()])
    changed, _before, _after = mgr._device_diff(payload, device_dict, action="add")
    assert changed is False


def test_device_diff_change_when_peerAsn_differs() -> None:
    mgr = _make_manager()
    payload = _desired_payload({"segments": [{"lanSegment": "lan-1", "neighbors": [_NEIGHBOR_CFG]}]})
    device_dict = _device_dict(neighbors=[_get_neighbor(peerAsn=99999)])
    changed, _before, _after = mgr._device_diff(payload, device_dict, action="add")
    assert changed is True


def test_device_diff_change_when_neighbor_absent() -> None:
    mgr = _make_manager()
    payload = _desired_payload({"segments": [{"lanSegment": "lan-1", "neighbors": [_NEIGHBOR_CFG]}]})
    device_dict = _device_dict(neighbors=[])
    changed, _before, _after = mgr._device_diff(payload, device_dict, action="add")
    assert changed is True


def test_device_diff_change_when_inbound_policy_differs() -> None:
    mgr = _make_manager()
    cfg = {"remoteIpv4Address": "10.1.1.1", "peerAs": 65001, "ipv4InboundFilter": "p1"}
    payload = _desired_payload({"segments": [{"lanSegment": "lan-1", "neighbors": [cfg]}]})
    # Device currently has a different inbound policy attached.
    existing = _get_neighbor(
        addressFamilies=[{"addressFamily": "ipv4", "inboundPolicy": "other"}, {"addressFamily": "ipv6"}]
    )
    device_dict = _device_dict(neighbors=[existing])
    changed, _before, _after = mgr._device_diff(payload, device_dict, action="add")
    assert changed is True


def test_device_diff_no_change_when_inbound_policy_matches() -> None:
    mgr = _make_manager()
    cfg = {"remoteIpv4Address": "10.1.1.1", "peerAs": 65001, "ipv4InboundFilter": "p1"}
    payload = _desired_payload({"segments": [{"lanSegment": "lan-1", "neighbors": [cfg]}]})
    existing = _get_neighbor(
        addressFamilies=[{"addressFamily": "ipv4", "inboundPolicy": "p1"}, {"addressFamily": "ipv6"}]
    )
    device_dict = _device_dict(neighbors=[existing])
    changed, _before, _after = mgr._device_diff(payload, device_dict, action="add")
    assert changed is False


def test_device_diff_aggregation_match_and_mismatch() -> None:
    mgr = _make_manager()
    cfg = {
        "lanSegment": "lan-1",
        "bgpAggregations": [{"prefix": "1.1.1.0/27", "asSet": True, "summaryOnly": True}],
    }
    payload = _desired_payload({"segments": [cfg]})

    matching = _device_dict(aggregations=[{"prefix": "1.1.1.0/27", "asSet": True, "summaryOnly": True}])
    assert mgr._device_diff(payload, matching, action="add")[0] is False

    mismatch = _device_dict(aggregations=[{"prefix": "1.1.1.0/27", "asSet": False, "summaryOnly": True}])
    assert mgr._device_diff(payload, mismatch, action="add")[0] is True


def test_aggregation_partial_update_is_sparse_and_no_reset() -> None:
    """A partial update of an existing aggregation sends only the flags the config sets, so the
    other flag is not reset, the diff shows no phantom change, and a matching flag is idempotent."""
    mgr = _make_manager()
    # Config sets only asSet (summaryOnly omitted); the aggregation already exists on the device.
    cfg = {"lanSegment": "lan-1", "bgpAggregations": [{"prefix": "1.1.1.0/27", "asSet": True}]}
    device_dict = _device_dict(aggregations=[{"prefix": "1.1.1.0/27", "asSet": True, "summaryOnly": True}])
    payload = mgr._build_device_payload({"segments": [cfg]}, "add", device_dict=device_dict)

    config = payload["segments"]["lan-1"]["bgpAggregations"]["1.1.1.0/27"]["config"]
    assert config["asSet"] is True
    assert "summaryOnly" not in config  # omitted -> the merge leaves the device's value alone

    changed, before, after = mgr._device_diff(payload, device_dict, action="add")
    assert changed is False  # asSet matches, summaryOnly not asserted
    b = before["segments"]["lan-1"]["bgpAggregations"]["1.1.1.0/27"]
    a = after["segments"]["lan-1"]["bgpAggregations"]["1.1.1.0/27"]
    assert "summaryOnly" not in b and "summaryOnly" not in a  # no phantom deletion

    # Changing the asserted flag is still detected.
    flipped = mgr._build_device_payload(
        {"segments": [{"lanSegment": "lan-1", "bgpAggregations": [{"prefix": "1.1.1.0/27", "asSet": False}]}]},
        "add",
        device_dict=device_dict,
    )
    assert mgr._device_diff(flipped, device_dict, action="add")[0] is True


def test_build_aggregation_new_gets_both_flags() -> None:
    """A new aggregation (not on the device) still gets both flags, defaulted."""
    mgr = _make_manager()
    device_dict = _device_dict(aggregations=[])
    config = mgr._build_device_payload(
        {"segments": [{"lanSegment": "lan-1", "bgpAggregations": [{"prefix": "9.9.9.0/27", "asSet": True}]}]},
        "add",
        device_dict=device_dict,
    )["segments"]["lan-1"]["bgpAggregations"]["9.9.9.0/27"]["config"]
    assert config["asSet"] is True
    assert config["summaryOnly"] is False


def test_device_diff_change_when_route_policy_not_attached() -> None:
    mgr = _make_manager()
    payload = _desired_payload(
        {
            "routePolicies": ["demo_bgp_inbound_filter"],
            "segments": [{"lanSegment": "lan-1", "neighbors": [_NEIGHBOR_CFG]}],
        }
    )
    # Neighbor matches, but the device-level routing policy is not attached yet.
    device_dict = _device_dict(neighbors=[_get_neighbor()], routing_policies=[])
    assert mgr._device_diff(payload, device_dict, action="add")[0] is True

    device_dict_attached = _device_dict(
        neighbors=[_get_neighbor()], routing_policies=[{"name": "demo_bgp_inbound_filter"}]
    )
    assert mgr._device_diff(payload, device_dict_attached, action="add")[0] is False


# --- deconfigure idempotency ------------------------------------------------

def test_device_diff_delete_change_only_when_present() -> None:
    mgr = _make_manager()
    payload = _desired_payload(
        {"segments": [{"lanSegment": "lan-1", "neighbors": [_NEIGHBOR_CFG]}]}, action="delete"
    )
    present = _device_dict(neighbors=[_get_neighbor()])
    assert mgr._device_diff(payload, present, action="delete")[0] is True

    absent = _device_dict(neighbors=[])
    assert mgr._device_diff(payload, absent, action="delete")[0] is False


# --- per-entry state: absent on configure -----------------------------------

def test_device_diff_per_neighbor_absent_change_only_when_present() -> None:
    mgr = _make_manager()
    cfg = {
        "lanSegment": "lan-1",
        "neighbors": [{"remoteIpv4Address": "10.1.1.1", "peerAs": 65001, "state": "absent"}],
    }
    payload = _desired_payload({"segments": [cfg]}, action="add")
    # Sanity: the builder produced a deletion payload for this neighbor under configure.
    assert payload["segments"]["lan-1"]["bgpNeighbors"]["10.1.1.1"] == {"neighbor": None}

    present = _device_dict(neighbors=[_get_neighbor()])
    assert mgr._device_diff(payload, present, action="add")[0] is True

    absent = _device_dict(neighbors=[])
    assert mgr._device_diff(payload, absent, action="add")[0] is False


def test_device_diff_mixed_absent_and_present_neighbors() -> None:
    mgr = _make_manager()
    cfg = {
        "lanSegment": "lan-1",
        "neighbors": [
            {"remoteIpv4Address": "10.1.1.1", "peerAs": 65001},  # keep (already matches)
            {"remoteIpv4Address": "10.1.1.2", "peerAs": 65002, "state": "absent"},  # remove
        ],
    }
    payload = _desired_payload({"segments": [cfg]}, action="add")

    # Matching neighbor present, absent-target already gone -> no change.
    device_dict = _device_dict(neighbors=[_get_neighbor()])
    assert mgr._device_diff(payload, device_dict, action="add")[0] is False

    # Absent-target still on the device -> change needed (just to remove it).
    with_target = _device_dict(
        neighbors=[_get_neighbor(), _get_neighbor(remoteAddress="10.1.1.2", peerAsn=65002)]
    )
    assert mgr._device_diff(payload, with_target, action="add")[0] is True


# --- detach a single policy from a kept neighbor via `absent` ----------------

def test_device_diff_detach_policy_via_absent_change_only_when_attached() -> None:
    mgr = _make_manager()
    cfg = {
        "remoteIpv4Address": "10.1.1.1",
        "peerAs": 65001,
        "ipv4InboundFilter": "absent",  # detach inbound, keep the neighbor
    }
    payload = _desired_payload({"segments": [{"lanSegment": "lan-1", "neighbors": [cfg]}]}, action="add")
    # The neighbor is kept (not a deletion), only its inbound policy is nulled.
    assert payload["segments"]["lan-1"]["bgpNeighbors"]["10.1.1.1"]["neighbor"] is not None

    # Inbound policy currently attached -> detaching it is a change.
    attached = _device_dict(
        neighbors=[_get_neighbor(addressFamilies=[{"addressFamily": "ipv4", "inboundPolicy": "p1"},
                                                  {"addressFamily": "ipv6"}])]
    )
    assert mgr._device_diff(payload, attached, action="add")[0] is True

    # Inbound policy already absent -> no change.
    already = _device_dict(
        neighbors=[_get_neighbor(addressFamilies=[{"addressFamily": "ipv4"}, {"addressFamily": "ipv6"}])]
    )
    assert mgr._device_diff(payload, already, action="add")[0] is False


# --- detach_policies (detach) idempotency -----------------------------------

def test_device_diff_detach_change_only_when_policy_attached() -> None:
    mgr = _make_manager()
    cfg = {
        "remoteIpv4Address": "10.1.1.1",
        "peerAs": 65001,
        "ipv4InboundFilter": "p1",
        "ipv4OutboundFilter": "p2",
    }
    payload = _desired_payload({"segments": [{"lanSegment": "lan-1", "neighbors": [cfg]}]}, action="detach")

    attached = _device_dict(
        neighbors=[
            _get_neighbor(
                addressFamilies=[
                    {"addressFamily": "ipv4", "inboundPolicy": "p1", "outboundPolicy": "p2"},
                    {"addressFamily": "ipv6"},
                ]
            )
        ]
    )
    assert mgr._device_diff(payload, attached, action="detach")[0] is True

    already_detached = _device_dict(
        neighbors=[_get_neighbor(addressFamilies=[{"addressFamily": "ipv4"}, {"addressFamily": "ipv6"}])]
    )
    assert mgr._device_diff(payload, already_detached, action="detach")[0] is False


def test_build_device_payload_detach_bare_neighbor_nulls_all_four() -> None:
    """A bare neighbor (no filter fields) under detach nulls all four policies and
    touches nothing else -- no timers/BFD/scaffolding."""
    mgr = _make_manager()
    config = {"segments": [{"lanSegment": "lan-1", "neighbors": [{"remoteIpv4Address": "10.1.1.1"}]}]}
    neighbor = mgr._build_device_payload(config, "detach")["segments"]["lan-1"]["bgpNeighbors"][
        "10.1.1.1"
    ]["neighbor"]
    assert set(neighbor) == {"remoteAddress", "addressFamilies"}
    ipv4 = neighbor["addressFamilies"]["ipv4"]["family"]
    ipv6 = neighbor["addressFamilies"]["ipv6"]["family"]
    assert ipv4["inboundPolicy"] == {"policy": None}
    assert ipv4["outboundPolicy"] == {"policy": None}
    assert ipv6["inboundPolicy"] == {"policy": None}
    assert ipv6["outboundPolicy"] == {"policy": None}


@pytest.mark.parametrize("blank", [None, "", "   "])
def test_build_device_payload_detach_blank_filter_targets_only_that_field(blank) -> None:
    """Regression: a filter field listed with a blank/null value (e.g. an undefined Jinja
    variable rendering to None/"") must detach only that one field -- membership, not
    truthiness. A blank value must not collapse the named list and trip the bare-neighbor
    fallback that nulls all four."""
    mgr = _make_manager()
    config = {
        "segments": [
            {
                "lanSegment": "lan-1",
                "neighbors": [{"remoteIpv4Address": "10.1.1.1", "ipv4OutboundFilter": blank}],
            }
        ]
    }
    neighbor = mgr._build_device_payload(config, "detach")["segments"]["lan-1"]["bgpNeighbors"][
        "10.1.1.1"
    ]["neighbor"]
    assert set(neighbor) == {"remoteAddress", "addressFamilies"}
    # Only the listed ipv4 outbound policy is detached; the other three are left untouched.
    assert set(neighbor["addressFamilies"]) == {"ipv4"}
    ipv4 = neighbor["addressFamilies"]["ipv4"]["family"]
    assert ipv4 == {"addressFamily": "ipv4", "outboundPolicy": {"policy": None}}


def test_device_diff_detach_bare_neighbor_change_when_any_policy_attached() -> None:
    """Regression: a bare-neighbor detach must detect an attached policy on
    ANY family (incl. IPv6, which the old force_detach path skipped) and report a change."""
    mgr = _make_manager()
    config = {"segments": [{"lanSegment": "lan-1", "neighbors": [{"remoteIpv4Address": "10.1.1.1"}]}]}
    payload = mgr._build_device_payload(config, "detach")

    # Only an IPv6 outbound policy is attached; nothing else.
    attached_ipv6 = _device_dict(
        neighbors=[
            _get_neighbor(
                addressFamilies=[{"addressFamily": "ipv4"}, {"addressFamily": "ipv6", "outboundPolicy": "v6out"}]
            )
        ]
    )
    assert mgr._device_diff(payload, attached_ipv6, action="detach")[0] is True

    # Nothing attached anywhere -> genuinely already detached.
    none_attached = _device_dict(
        neighbors=[_get_neighbor(addressFamilies=[{"addressFamily": "ipv4"}, {"addressFamily": "ipv6"}])]
    )
    assert mgr._device_diff(payload, none_attached, action="detach")[0] is False


def test_detach_of_absent_neighbor_is_pruned_and_no_change() -> None:
    """Detaching policies from a neighbor that isn't on the device is a no-op: the entry is
    pruned so nothing is pushed, and the device reports no change."""
    mgr = _make_manager()
    config = {"segments": [{"lanSegment": "lan-1", "neighbors": [{"remoteIpv4Address": "10.9.9.9"}]}]}
    payload = mgr._build_device_payload(config, "detach")
    device_dict = _device_dict(neighbors=[])  # target neighbor not present

    pruned = mgr._prune_absent_noops(payload, device_dict, action="detach")
    assert pruned["segments"] == {}  # empty segment dropped, nothing to push
    assert mgr._device_diff(pruned, device_dict, action="detach")[0] is False


def test_detach_does_not_build_aggregations() -> None:
    """Detach touches only routing policies -- it must not build (and therefore cannot create)
    aggregations, even when the detach config lists bgpAggregations not on the device."""
    mgr = _make_manager()
    config = {
        "segments": [
            {
                "lanSegment": "lan-1",
                "neighbors": [{"remoteIpv4Address": "10.1.1.1", "ipv4InboundFilter": "p1"}],
                "bgpAggregations": [{"prefix": "1.1.1.0/27", "asSet": True}],
            }
        ]
    }
    device_dict = _device_dict(neighbors=[_get_neighbor()], aggregations=[])  # aggregation not on device
    seg = mgr._build_device_payload(config, "detach", device_dict=device_dict)["segments"]["lan-1"]
    assert "bgpAggregations" not in seg  # detach never emits aggregations


def test_prune_keeps_new_neighbor_on_configure() -> None:
    """A configure that adds a brand-new neighbor (not yet on the device) is NOT pruned."""
    mgr = _make_manager()
    payload = _desired_payload(
        {"segments": [{"lanSegment": "lan-1", "neighbors": [{"remoteIpv4Address": "10.1.1.1", "peerAs": 1}]}]}
    )
    device_dict = _device_dict(neighbors=[])  # new neighbor
    pruned = mgr._prune_absent_noops(payload, device_dict, action="add")
    assert "10.1.1.1" in pruned["segments"]["lan-1"]["bgpNeighbors"]


# --- apply() end-to-end (mocked I/O) ---------------------------------------

@patch("ansible_collections.graphiant.naas.plugins.module_utils.libs.bgp_manager.fetch_device_by_name")
def test_apply_skips_matching_device_and_pushes_changed(mock_fetch) -> None:
    mgr = _make_manager()
    mgr.gsdk.enterprise_info = {"company_name": "acme"}

    config = {
        "bgpPeering": [
            {"edge-match": {"segments": [{"lanSegment": "lan-1", "neighbors": [_NEIGHBOR_CFG]}]}},
            {"edge-diff": {"segments": [{"lanSegment": "lan-1", "neighbors": [_NEIGHBOR_CFG]}]}},
        ]
    }
    mgr.render_config_file = MagicMock(return_value=config)

    # apply() builds the payload itself via _build_device_payload (no route
    # policies here, so gsdk is not consulted).

    def _fetch(_gsdk, device_name, _enterprise):
        if device_name == "edge-match":
            return 1, _device_dict(neighbors=[_get_neighbor()])
        return 2, _device_dict(neighbors=[_get_neighbor(peerAsn=99999)])

    mock_fetch.side_effect = _fetch
    mgr.execute_concurrent_tasks = MagicMock()

    result = mgr.apply("bgp.yaml", action="add")

    assert result["changed"] is True
    assert result["skipped_devices"] == ["edge-match"]
    assert result["configured_devices"] == ["edge-diff"]
    assert len(result["diff_plan"]) == 1
    # Only the changed device is pushed.
    pushed = mgr.execute_concurrent_tasks.call_args[0][1]
    assert list(pushed.keys()) == [2]


@patch("ansible_collections.graphiant.naas.plugins.module_utils.libs.bgp_manager.fetch_device_by_name")
def test_apply_no_push_when_all_match(mock_fetch) -> None:
    mgr = _make_manager()
    mgr.gsdk.enterprise_info = {"company_name": "acme"}
    config = {"bgpPeering": [{"edge-1": {"segments": [{"lanSegment": "lan-1", "neighbors": [_NEIGHBOR_CFG]}]}}]}
    mgr.render_config_file = MagicMock(return_value=config)
    mock_fetch.return_value = (1, _device_dict(neighbors=[_get_neighbor()]))
    mgr.execute_concurrent_tasks = MagicMock()

    result = mgr.apply("bgp.yaml", action="add")

    assert result["changed"] is False
    assert result["skipped_devices"] == ["edge-1"]
    assert result["configured_devices"] == []
    mgr.execute_concurrent_tasks.assert_not_called()


@patch("ansible_collections.graphiant.naas.plugins.module_utils.libs.bgp_manager.fetch_device_by_name")
def test_apply_deconfigure_drops_segment_not_on_edge(mock_fetch) -> None:
    """R5: on deconfigure, a segment the edge no longer has is dropped from the pushed payload, so it
    can't carry e.g. ``ebgpMultipath`` for a segment the device doesn't know about (which could make
    the API reject the whole push)."""
    mgr = _make_manager()
    mgr.gsdk.enterprise_info = {"company_name": "acme"}
    config = {
        "bgpPeering": [
            {
                "edge-1": {
                    "segments": [
                        {"lanSegment": "lan-1", "neighbors": [_NEIGHBOR_CFG]},
                        {
                            "lanSegment": "gone-seg",
                            "ebgpMultipath": False,
                            "neighbors": [{"remoteIpv4Address": "10.2.2.2", "peerAs": 2}],
                        },
                    ]
                }
            }
        ]
    }
    mgr.render_config_file = MagicMock(return_value=config)
    # The device has only 'lan-1' (with the matching neighbor) -- 'gone-seg' is already gone.
    mock_fetch.return_value = (1, _device_dict(neighbors=[_get_neighbor()]))
    mgr.execute_concurrent_tasks = MagicMock()

    result = mgr.apply("bgp.yaml", action="delete")

    assert result["changed"] is True
    pushed = mgr.execute_concurrent_tasks.call_args[0][1]
    segments = pushed[1]["edge"]["segments"]
    assert "gone-seg" not in segments  # dropped before build
    assert "lan-1" in segments


@patch("ansible_collections.graphiant.naas.plugins.module_utils.libs.bgp_manager.fetch_device_by_name")
def test_apply_configure_removal_only_on_missing_segment_is_noop(mock_fetch) -> None:
    """Configure with an entry that only removes (state: absent) from a segment no longer on the
    edge reports no change and pushes nothing, matching the pre-validation behavior."""
    mgr = _make_manager()
    mgr.gsdk.enterprise_info = {"company_name": "acme"}
    config = {
        "bgpPeering": [
            {
                "edge-1": {
                    "segments": [
                        {
                            "lanSegment": "gone-seg",
                            "neighbors": [{"remoteIpv4Address": "10.2.2.2", "state": "absent"}],
                        }
                    ]
                }
            }
        ]
    }
    mgr.render_config_file = MagicMock(return_value=config)
    mock_fetch.return_value = (1, _device_dict(neighbors=[_get_neighbor()]))
    mgr.execute_concurrent_tasks = MagicMock()

    result = mgr.apply("bgp.yaml", action="add")

    assert result["changed"] is False
    mgr.execute_concurrent_tasks.assert_not_called()


# --- sparse payload for an existing neighbor --------------------------------

def test_explicit_null_numeric_resets_to_default_idempotently() -> None:
    """An explicit null on a numeric field resets it to its default and stays idempotent:
    holdTimer: null -> 90 (not {timer: null})."""
    mgr = _make_manager()
    cfg = {"lanSegment": "lan-1", "neighbors": [{"remoteIpv4Address": "10.1.1.1", "peerAs": 65001, "holdTimer": None}]}
    # Device already at the default -> resetting to default is a no-op.
    at_default = _device_dict(neighbors=[_get_neighbor()])
    payload = mgr._build_device_payload({"segments": [cfg]}, "add", device_dict=at_default)
    neighbor = payload["segments"]["lan-1"]["bgpNeighbors"]["10.1.1.1"]["neighbor"]
    assert neighbor["holdTimerValue"] == {"timer": 90}  # not {"timer": None}
    assert mgr._device_diff(payload, at_default, action="add")[0] is False
    # Device at a non-default value -> the null reset is a real change (back to the default).
    off = _device_dict(neighbors=[_get_neighbor(holdTimer=180)])
    assert mgr._device_diff(
        mgr._build_device_payload({"segments": [cfg]}, "add", device_dict=off), off, action="add"
    )[0] is True


def test_explicit_null_boolean_is_rejected() -> None:
    """A boolean field has no meaningful null (usually an undefined Jinja variable), so an explicit
    null is rejected -- omit the field to leave it unchanged, or write true/false. This avoids
    bfd: null silently turning BFD off on a BFD-enabled neighbor."""
    mgr = _make_manager()
    for field in ("bfd", "sendCommunity", "asOverride", "remotePrivateAs"):
        cfg = {"segments": [{"lanSegment": "lan-1",
                             "neighbors": [{"remoteIpv4Address": "10.1.1.1", "peerAs": 1, field: None}]}]}
        with pytest.raises(ConfigurationError, match="must be true or false, not null"):
            mgr._build_device_payload(cfg, "add", device_dict=_device_dict(neighbors=[_get_neighbor()]))


def test_explicit_null_non_timer_fields_are_left_unchanged() -> None:
    """null on a non-timer, non-boolean field (allowAsIn, minimumInterval, localMultiplier) is
    treated as omitting it -- it is never emitted, so it no longer sends {count: null} or an
    empty bfd object."""
    mgr = _make_manager()
    cfg = {
        "segments": [
            {
                "lanSegment": "lan-1",
                "neighbors": [
                    {"remoteIpv4Address": "10.1.1.1", "peerAs": 1, "allowAsIn": None,
                     "minimumInterval": None, "localMultiplier": None}
                ],
            }
        ]
    }
    neighbor = mgr._build_device_payload(cfg, "add", device_dict=_device_dict(neighbors=[_get_neighbor()]))[
        "segments"
    ]["lan-1"]["bgpNeighbors"]["10.1.1.1"]["neighbor"]
    assert "allowAsIn" not in neighbor  # not {"count": None}
    assert "bfd" not in neighbor  # no empty {"bfd": {}}


def test_explicit_null_timer_on_new_neighbor_uses_default() -> None:
    """holdTimer: null on a brand-new neighbor sends the default (90), not {timer: null}."""
    mgr = _make_manager()
    cfg = {"segments": [{"lanSegment": "lan-1",
                         "neighbors": [{"remoteIpv4Address": "10.1.1.1", "peerAs": 1, "holdTimer": None}]}]}
    neighbor = mgr._build_device_payload(cfg, "add", device_dict=_device_dict(neighbors=[]))[  # not on device
        "segments"
    ]["lan-1"]["bgpNeighbors"]["10.1.1.1"]["neighbor"]
    assert neighbor["holdTimerValue"] == {"timer": 90}


def test_device_diff_detects_allow_as_in_zero() -> None:
    """allowAsIn: 0 is a value, not 'unset' -- a change to 0 is detected, and 0 == 0 is idempotent."""
    mgr = _make_manager()
    cfg = {"remoteIpv4Address": "10.1.1.1", "peerAs": 65001, "allowAsIn": 0}
    payload = _desired_payload({"segments": [{"lanSegment": "lan-1", "neighbors": [cfg]}]})
    assert mgr._device_diff(payload, _device_dict(neighbors=[_get_neighbor(allowAsIn=5)]), action="add")[0] is True
    assert mgr._device_diff(payload, _device_dict(neighbors=[_get_neighbor(allowAsIn=0)]), action="add")[0] is False


def test_build_device_payload_existing_neighbor_is_sparse() -> None:
    """A partial update of an EXISTING neighbor sends only the keys the user wrote --
    no timer, BFD, community or scaffolding keys that would reset the neighbor."""
    mgr = _make_manager()
    config = {"segments": [{"lanSegment": "lan-1", "neighbors": [{"remoteIpv4Address": "10.1.1.1", "peerAs": 65001}]}]}
    device_dict = _device_dict(neighbors=[_get_neighbor()])  # neighbor already on the device
    neighbor = mgr._build_device_payload(config, "add", device_dict=device_dict)["segments"]["lan-1"][
        "bgpNeighbors"
    ]["10.1.1.1"]["neighbor"]
    # Only the explicitly-written field plus the (empty) address-family skeleton go out.
    assert neighbor["peerAsn"] == 65001
    for untouched in (
        "holdTimerValue",
        "keepaliveTimerValue",
        "ebgpMultihopTtl",
        "bfd",
        "sendCommunity",
        "asOverride",
        "removePrivateAs",
        "enabled",
        "state",
        "bgpType",
        "maxPrefixValue",
        "md5Password",
    ):
        assert untouched not in neighbor


def test_build_device_payload_new_neighbor_gets_defaults() -> None:
    """A NEW neighbor (not on the device) still gets the full defaults and scaffolding."""
    mgr = _make_manager()
    config = {"segments": [{"lanSegment": "lan-1", "neighbors": [{"remoteIpv4Address": "10.1.1.1", "peerAs": 65001}]}]}
    device_dict = _device_dict(neighbors=[])  # not present yet
    neighbor = mgr._build_device_payload(config, "add", device_dict=device_dict)["segments"]["lan-1"][
        "bgpNeighbors"
    ]["10.1.1.1"]["neighbor"]
    assert neighbor["holdTimerValue"] == {"timer": 90}
    assert neighbor["keepaliveTimerValue"] == {"timer": 30}
    assert neighbor["ebgpMultihopTtl"] == {"multiHop": 1}
    assert neighbor["bfd"] == {"bfd": {"enabled": False}}
    assert neighbor["sendCommunity"] is True
    assert neighbor["enabled"] is True
    assert neighbor["state"] == "UnknownBGPNeighborState"


def test_device_diff_no_change_on_partial_update_of_existing_neighbor() -> None:
    """A partial update that matches the device is a no-op even though timers/BFD differ
    from the builder defaults -- the sparse payload never asserts them."""
    mgr = _make_manager()
    config = {"segments": [{"lanSegment": "lan-1", "neighbors": [{"remoteIpv4Address": "10.1.1.1", "peerAs": 65001}]}]}
    # Device has non-default timers/BFD the user never mentioned; only peerAs is asserted.
    device_dict = _device_dict(
        neighbors=[_get_neighbor(holdTimer=180, keepaliveTimer=60, bfd={"enabled": True, "minimumInterval": 300})]
    )
    payload = mgr._build_device_payload(config, "add", device_dict=device_dict)
    changed, _before, _after = mgr._device_diff(payload, device_dict, action="add")
    assert changed is False


def test_device_diff_partial_bfd_minimum_interval_is_detected() -> None:
    """Changing only a BFD sub-field (minimumInterval, no bfd: key) on a neighbor that has BFD
    on is detected and pushed. The payload is the bare sparse form the portal UI sends --
    ``bfd: {bfd: {minimumInterval: N}}`` with no ``enabled`` (the API merges it without turning
    BFD off), and the sub-field is still compared."""
    mgr = _make_manager()
    cfg = {"remoteIpv4Address": "10.1.1.1", "peerAs": 65001, "minimumInterval": 2000}
    device_dict = _device_dict(
        neighbors=[_get_neighbor(bfd={"enabled": True, "minimumInterval": 1000, "multiplier": 3})]
    )
    payload = mgr._build_device_payload(
        {"segments": [{"lanSegment": "lan-1", "neighbors": [cfg]}]}, "add", device_dict=device_dict
    )
    # Matches the UI payload exactly: only the sub-field, no enabled.
    bfd = payload["segments"]["lan-1"]["bgpNeighbors"]["10.1.1.1"]["neighbor"]["bfd"]["bfd"]
    assert bfd == {"minimumInterval": 2000}

    changed, before, after = mgr._device_diff(payload, device_dict, action="add")
    assert changed is True
    b = before["segments"]["lan-1"]["bgpNeighbors"]["10.1.1.1"]
    a = after["segments"]["lan-1"]["bgpNeighbors"]["10.1.1.1"]
    assert b["bfdMinimumInterval"] == 1000
    assert a["bfdMinimumInterval"] == 2000

    # Re-asserting the same interval the device already has is idempotent.
    same = _device_dict(neighbors=[_get_neighbor(bfd={"enabled": True, "minimumInterval": 2000, "multiplier": 3})])
    payload_same = mgr._build_device_payload(
        {"segments": [{"lanSegment": "lan-1", "neighbors": [cfg]}]}, "add", device_dict=same
    )
    assert mgr._device_diff(payload_same, same, action="add")[0] is False


def test_device_diff_new_entry_before_is_empty() -> None:
    """A brand-new neighbor/aggregation (not on the device) shows an empty ``before`` -- "not
    there" -- rather than every key set to null, so a create reads as additions."""
    mgr = _make_manager()
    cfg = {
        "lanSegment": "lan-1",
        "neighbors": [{"remoteIpv4Address": "10.1.1.1", "peerAs": 65001, "ipv4InboundFilter": "absent"}],
        "bgpAggregations": [{"prefix": "1.1.1.0/27", "asSet": True}],
    }
    device_dict = _device_dict(neighbors=[], aggregations=[])  # clean device
    payload = mgr._build_device_payload({"segments": [cfg]}, "add", device_dict=device_dict)
    changed, before, after = mgr._device_diff(payload, device_dict, action="add")
    assert changed is True
    seg_before = before["segments"]["lan-1"]
    assert seg_before["bgpNeighbors"]["10.1.1.1"] == {}
    assert seg_before["bgpAggregations"]["1.1.1.0/27"] == {}
    # The create still shows the fields on the "after" side (incl. the detached inbound policy).
    assert after["segments"]["lan-1"]["bgpNeighbors"]["10.1.1.1"]["ipv4Inbound"] is None


def test_device_diff_partial_update_shows_only_asserted_fields() -> None:
    """A partial update of an existing neighbor must not render untouched (merge-preserved)
    fields as deletions: the diff before/after only contain the fields the config asserts."""
    mgr = _make_manager()
    cfg = {"remoteIpv4Address": "10.1.1.1", "peerAs": 65001, "ipv4InboundFilter": "absent"}
    device_dict = _device_dict(
        neighbors=[
            _get_neighbor(
                holdTimer=180,
                keepaliveTimer=60,
                bfd={"enabled": True, "minimumInterval": 1200, "multiplier": 4},
                addressFamilies=[{"addressFamily": "ipv4", "inboundPolicy": "p1"}, {"addressFamily": "ipv6"}],
            )
        ]
    )
    payload = mgr._build_device_payload(
        {"segments": [{"lanSegment": "lan-1", "neighbors": [cfg]}]}, "add", device_dict=device_dict
    )
    changed, before, after = mgr._device_diff(payload, device_dict, action="add")
    assert changed is True  # detaching the inbound policy (p1 -> null) is a real change
    b = before["segments"]["lan-1"]["bgpNeighbors"]["10.1.1.1"]
    a = after["segments"]["lan-1"]["bgpNeighbors"]["10.1.1.1"]
    # Fields the config never mentioned must not appear on either side (no phantom deletions).
    for untouched in ("holdTimer", "keepaliveTimer", "bfdEnabled", "bfdMinimumInterval", "multiHop", "sendCommunity"):
        assert untouched not in b
        assert untouched not in a
    assert set(b) == set(a)  # same keys on both sides -- only asserted fields shown
    assert b["ipv4Inbound"] == "p1"  # the real change is still visible
    assert a["ipv4Inbound"] is None


# --- _build_device_payload (config entry -> edge PUT payload) ---------------

def test_build_device_payload_resolves_routePolicies() -> None:
    mgr = _make_manager()
    mgr.gsdk.get_global_routing_policy_id.side_effect = lambda n: 42 if n == "p1" else 99
    config = {
        "routePolicies": ["p1", "p2"],
        "segments": [
            {
                "lanSegment": "lan-1",
                "neighbors": [
                    {
                        "remoteIpv4Address": "10.1.1.1",
                        "peerAs": 65001,
                        "localInterface": "GigabitEthernet1/0/0.1",
                        "ipv4InboundFilter": "p1",
                        "ipv4OutboundFilter": "p2",
                        "bfd": True,
                        "minimumInterval": 1200,
                        "localMultiplier": 4,
                    }
                ],
                "bgpAggregations": [{"prefix": "1.1.1.0/27", "asSet": True, "summaryOnly": True}],
            }
        ],
    }
    payload = mgr._build_device_payload(config, "add")

    assert payload["routePolicies"] == {
        "p1": {"policy": {"globalId": 42, "isGlobalSync": True}},
        "p2": {"policy": {"globalId": 99, "isGlobalSync": True}},
    }
    neighbor = payload["segments"]["lan-1"]["bgpNeighbors"]["10.1.1.1"]["neighbor"]
    assert neighbor["peerAsn"] == 65001
    assert neighbor["localInterface"] == {"interface": "GigabitEthernet1/0/0.1"}
    assert neighbor["bfd"]["bfd"] == {"enabled": True, "minimumInterval": 1200, "localMultiplier": 4}
    assert neighbor["addressFamilies"]["ipv4"]["family"]["inboundPolicy"] == {"policy": "p1"}
    assert neighbor["addressFamilies"]["ipv4"]["family"]["outboundPolicy"] == {"policy": "p2"}
    aggregation = payload["segments"]["lan-1"]["bgpAggregations"]["1.1.1.0/27"]["config"]
    assert aggregation == {"prefix": "1.1.1.0/27", "asSet": True, "summaryOnly": True, "id": "1.1.1.0/27"}


def test_build_device_payload_delete_and_detach() -> None:
    mgr = _make_manager()
    config = {
        "segments": [
            {
                "lanSegment": "lan-1",
                "neighbors": [
                    {"remoteIpv4Address": "10.1.1.1", "ipv4InboundFilter": "p1", "ipv4OutboundFilter": "p2"}
                ],
                "bgpAggregations": [{"prefix": "1.1.1.0/27"}],
            }
        ]
    }

    delete_payload = mgr._build_device_payload(config, "delete")
    seg = delete_payload["segments"]["lan-1"]
    assert seg["bgpNeighbors"]["10.1.1.1"] == {"neighbor": None}
    assert seg["bgpAggregations"]["1.1.1.0/27"] == {"config": None}

    detach_payload = mgr._build_device_payload(config, "detach")
    family = detach_payload["segments"]["lan-1"]["bgpNeighbors"]["10.1.1.1"]["neighbor"][
        "addressFamilies"
    ]["ipv4"]["family"]
    assert family["inboundPolicy"] == {"policy": None}
    assert family["outboundPolicy"] == {"policy": None}


def test_build_device_payload_per_entry_state_absent_on_configure() -> None:
    mgr = _make_manager()
    config = {
        "segments": [
            {
                "lanSegment": "lan-1",
                "neighbors": [
                    {"remoteIpv4Address": "10.1.1.1", "peerAs": 65001},
                    {"remoteIpv4Address": "10.1.1.2", "peerAs": 65002, "state": "absent"},
                ],
                "bgpAggregations": [
                    {"prefix": "1.1.1.0/27", "asSet": True},
                    {"prefix": "2.2.2.0/27", "state": "absent"},
                ],
            }
        ]
    }
    seg = mgr._build_device_payload(config, "add")["segments"]["lan-1"]
    assert seg["bgpNeighbors"]["10.1.1.1"]["neighbor"]["peerAsn"] == 65001
    assert seg["bgpNeighbors"]["10.1.1.2"] == {"neighbor": None}
    assert seg["bgpAggregations"]["1.1.1.0/27"]["config"]["asSet"] is True
    assert seg["bgpAggregations"]["2.2.2.0/27"] == {"config": None}


def test_build_device_payload_detach_policy_via_absent_keeps_neighbor() -> None:
    mgr = _make_manager()
    config = {
        "segments": [
            {
                "lanSegment": "lan-1",
                "neighbors": [
                    {
                        "remoteIpv4Address": "10.1.1.1",
                        "peerAs": 65001,
                        "ipv4InboundFilter": "absent",
                        "ipv4OutboundFilter": "keep_me",
                    }
                ],
            }
        ]
    }
    neighbor = mgr._build_device_payload(config, "add")["segments"]["lan-1"]["bgpNeighbors"]["10.1.1.1"]["neighbor"]
    ipv4 = neighbor["addressFamilies"]["ipv4"]["family"]
    assert neighbor["peerAsn"] == 65001
    assert ipv4["inboundPolicy"] == {"policy": None}
    assert ipv4["outboundPolicy"] == {"policy": "keep_me"}
    ipv6 = neighbor["addressFamilies"]["ipv6"]["family"]
    assert "inboundPolicy" not in ipv6
    assert "outboundPolicy" not in ipv6


def test_build_device_payload_missing_policy_raises() -> None:
    mgr = _make_manager()
    mgr.gsdk.get_global_routing_policy_id.return_value = None
    with pytest.raises(ConfigurationError, match="not found"):
        mgr._build_device_payload({"segments": [], "routePolicies": ["missing"]}, "add")


def test_build_device_payload_missing_segments_raises() -> None:
    mgr = _make_manager()
    with pytest.raises(ConfigurationError, match="segments"):
        mgr._build_device_payload({"routePolicies": []}, "add")


def test_build_device_payload_accepts_legacy_snake_case_keys() -> None:
    """Pre-26.9.0 snake_case config keys still work (non-breaking) and match camelCase output."""
    mgr = _make_manager()
    snake = {
        "segments": [
            {
                "lan_segment": "lan-1",
                "neighbors": [
                    {
                        "remote_ipv4_address": "10.1.1.1",
                        "peer_as": 65001,
                        "local_interface": "Gig1",
                        "ipv4_inbound_filter": "p1",
                        "hold_timer": 180,
                        "bfd": True,
                        "minimum_interval": 1200,
                        "local_multiplier": 4,
                    }
                ],
                "bgp_aggregations": [{"prefix": "1.1.1.0/27", "as_set": True, "summary_only": True}],
            }
        ]
    }
    camel = {
        "segments": [
            {
                "lanSegment": "lan-1",
                "neighbors": [
                    {
                        "remoteIpv4Address": "10.1.1.1",
                        "peerAs": 65001,
                        "localInterface": "Gig1",
                        "ipv4InboundFilter": "p1",
                        "holdTimer": 180,
                        "bfd": True,
                        "minimumInterval": 1200,
                        "localMultiplier": 4,
                    }
                ],
                "bgpAggregations": [{"prefix": "1.1.1.0/27", "asSet": True, "summaryOnly": True}],
            }
        ]
    }
    assert mgr._build_device_payload(snake, "add") == mgr._build_device_payload(camel, "add")


def test_camelize_prefers_camelcase_when_both_present() -> None:
    """When a config supplies both forms of a key, the camelCase value wins."""
    out = BGPManager._camelize({"peer_as": 1, "peerAs": 2, "state": "absent"})
    assert out == {"peerAs": 2, "state": "absent"}


# --- absent no-op pruning ---------------------------------------------------

def test_prune_absent_noops_drops_delete_of_missing_targets() -> None:
    """A state: absent entry for something not on the device is pruned (avoids a 500)."""
    mgr = _make_manager()
    # Desired: configure 1.1.1.0/27, delete 2.1.1.0/27 (not on device); keep neighbor 10.1.1.1.
    payload = _desired_payload(
        {
            "segments": [
                {
                    "lanSegment": "lan-1",
                    "neighbors": [{"remoteIpv4Address": "10.1.1.1", "peerAs": 1}],
                    "bgpAggregations": [
                        {"prefix": "1.1.1.0/27", "asSet": True},
                        {"prefix": "2.1.1.0/27", "state": "absent"},
                    ],
                }
            ]
        }
    )
    # Device has neither aggregation yet.
    device_dict = _device_dict(neighbors=[], aggregations=[])
    pruned = mgr._prune_absent_noops(payload, device_dict)
    aggs = pruned["segments"]["lan-1"]["bgpAggregations"]
    assert "2.1.1.0/27" not in aggs          # missing delete target pruned
    assert "1.1.1.0/27" in aggs              # real configure kept


def test_prune_absent_noops_keeps_delete_of_existing_target() -> None:
    """A state: absent entry for something that IS on the device is kept (real delete)."""
    mgr = _make_manager()
    payload = _desired_payload(
        {
            "segments": [
                {
                    "lanSegment": "lan-1",
                    "bgpAggregations": [{"prefix": "2.1.1.0/27", "state": "absent"}],
                }
            ]
        }
    )
    device_dict = _device_dict(aggregations=[{"prefix": "2.1.1.0/27", "asSet": True}])
    pruned = mgr._prune_absent_noops(payload, device_dict)
    assert pruned["segments"]["lan-1"]["bgpAggregations"]["2.1.1.0/27"] == {"config": None}


def test_prune_absent_noops_drops_empty_segment() -> None:
    """A segment whose only content is a pruned no-op delete is removed entirely."""
    mgr = _make_manager()
    payload = _desired_payload(
        {"segments": [{"lanSegment": "lan-1", "neighbors": [{"remoteIpv4Address": "10.9.9.9", "peerAs": 1,
                                                             "state": "absent"}]}]},
        action="add",
    )
    device_dict = _device_dict(neighbors=[])  # neighbor not present
    pruned = mgr._prune_absent_noops(payload, device_dict)
    assert pruned["segments"] == {}


# --- segment-level eBGP multipath -------------------------------------------

def test_build_device_payload_ebgp_multipath_enabled() -> None:
    mgr = _make_manager()
    for value in (True, {"enabled": True}):
        seg = mgr._build_device_payload(
            {"segments": [{"lanSegment": "lan-1", "ebgpMultipath": value}]}, "add"
        )["segments"]["lan-1"]
        assert seg["ebgpMultipath"] == {"config": {"enabled": True}}


def test_build_device_payload_ebgp_multipath_snake_alias() -> None:
    """Legacy ``ebgp_multipath`` key is accepted as an alias."""
    mgr = _make_manager()
    seg = mgr._build_device_payload(
        {"segments": [{"lan_segment": "lan-1", "ebgp_multipath": True}]}, "add"
    )["segments"]["lan-1"]
    assert seg["ebgpMultipath"] == {"config": {"enabled": True}}


def test_build_device_payload_ebgp_multipath_disabled_on_delete() -> None:
    mgr = _make_manager()
    seg = mgr._build_device_payload(
        {"segments": [{"lanSegment": "lan-1", "ebgpMultipath": True}]}, "delete"
    )["segments"]["lan-1"]
    assert seg["ebgpMultipath"] == {"config": {"enabled": False}}


# --- vault MD5 password fill ------------------------------------------------

def test_build_device_payload_vault_fills_md5_when_absent() -> None:
    """Vault fills a neighbor's MD5 when the YAML leaves it null/absent (keyed device -> address)."""
    mgr = _make_manager()
    config = {"segments": [{"lanSegment": "lan-1", "neighbors": [{"remoteIpv4Address": "10.1.1.1", "peerAs": 1}]}]}
    vault = {"edge-1": {"10.1.1.1": "s3cret"}}
    neighbor = mgr._build_device_payload(config, "add", "edge-1", vault)["segments"]["lan-1"][
        "bgpNeighbors"
    ]["10.1.1.1"]["neighbor"]
    assert neighbor["md5Password"] == {"md5Password": "s3cret"}


def test_build_device_payload_yaml_md5_wins_over_vault() -> None:
    """A non-null md5Password in the config always wins over the vault value."""
    mgr = _make_manager()
    config = {
        "segments": [
            {"lanSegment": "lan-1", "neighbors": [{"remoteIpv4Address": "10.1.1.1", "peerAs": 1, "md5Password": "y"}]}
        ]
    }
    vault = {"edge-1": {"10.1.1.1": "s3cret"}}
    neighbor = mgr._build_device_payload(config, "add", "edge-1", vault)["segments"]["lan-1"][
        "bgpNeighbors"
    ]["10.1.1.1"]["neighbor"]
    assert neighbor["md5Password"] == {"md5Password": "y"}


def test_build_device_payload_no_md5_omits_the_key() -> None:
    """With no MD5 from config or vault, the key is omitted entirely so a configure never
    overwrites an existing password with null."""
    mgr = _make_manager()
    config = {"segments": [{"lanSegment": "lan-1", "neighbors": [{"remoteIpv4Address": "10.1.1.1", "peerAs": 1}]}]}
    neighbor = mgr._build_device_payload(config, "add")["segments"]["lan-1"]["bgpNeighbors"][
        "10.1.1.1"
    ]["neighbor"]
    assert "md5Password" not in neighbor


def test_device_diff_ebgp_multipath_change_only_when_state_differs() -> None:
    mgr = _make_manager()
    payload = _desired_payload({"segments": [{"lanSegment": "lan-1", "ebgpMultipath": True}]}, action="add")

    # Device GET reports multipath under 'bgpMultipath'.
    off = {"segments": [{"name": "lan-1", "bgpMultipath": {"enabled": False}}]}
    assert mgr._device_diff(payload, off, action="add")[0] is True

    on = {"segments": [{"name": "lan-1", "bgpMultipath": {"enabled": True}}]}
    assert mgr._device_diff(payload, on, action="add")[0] is False


# --- MD5 password comparison ------------------------------------------------

def test_device_diff_md5_change_when_password_differs() -> None:
    """The device GET returns md5Password, so a changed password is detected and pushed."""
    mgr = _make_manager()
    cfg = {"remoteIpv4Address": "10.1.1.1", "peerAs": 65001, "md5Password": "new-secret"}
    device_dict = _device_dict(neighbors=[_get_neighbor(md5Password="old-secret")])
    payload = mgr._build_device_payload({"segments": [{"lanSegment": "lan-1", "neighbors": [cfg]}]},
                                        "add", device_dict=device_dict)
    assert mgr._device_diff(payload, device_dict, action="add")[0] is True


def test_device_diff_md5_no_change_when_password_matches() -> None:
    """An unchanged password on an existing neighbor is a no-op (idempotent, no perpetual change)."""
    mgr = _make_manager()
    cfg = {"remoteIpv4Address": "10.1.1.1", "peerAs": 65001, "md5Password": "same-secret"}
    device_dict = _device_dict(neighbors=[_get_neighbor(md5Password="same-secret")])
    payload = mgr._build_device_payload({"segments": [{"lanSegment": "lan-1", "neighbors": [cfg]}]},
                                        "add", device_dict=device_dict)
    assert mgr._device_diff(payload, device_dict, action="add")[0] is False


def test_device_diff_md5_change_when_added_to_existing_neighbor() -> None:
    """Adding a password to an existing neighbor that has none is detected."""
    mgr = _make_manager()
    cfg = {"remoteIpv4Address": "10.1.1.1", "peerAs": 65001, "md5Password": "brand-new"}
    device_dict = _device_dict(neighbors=[_get_neighbor()])  # no md5 on device
    payload = mgr._build_device_payload({"segments": [{"lanSegment": "lan-1", "neighbors": [cfg]}]},
                                        "add", device_dict=device_dict)
    assert mgr._device_diff(payload, device_dict, action="add")[0] is True


def test_device_diff_md5_redacted_in_diff() -> None:
    """The md5 value never appears in the before/after diff -- it's redacted by key name."""
    from ansible_collections.graphiant.naas.plugins.module_utils.libs.device_config_common import (
        redact_sensitive_for_log,
    )

    mgr = _make_manager()
    cfg = {"remoteIpv4Address": "10.1.1.1", "peerAs": 65001, "md5Password": "new-secret"}
    device_dict = _device_dict(neighbors=[_get_neighbor(md5Password="old-secret")])
    payload = mgr._build_device_payload({"segments": [{"lanSegment": "lan-1", "neighbors": [cfg]}]},
                                        "add", device_dict=device_dict)
    _changed, before, after = mgr._device_diff(payload, device_dict, action="add")
    redacted = redact_sensitive_for_log({"before": before, "after": after})
    assert "new-secret" not in str(redacted)
    assert "old-secret" not in str(redacted)


# --- md5 password stays visible in --diff (pair-aware redaction) -------------

def test_redact_diff_pair_changed_secret_is_visible_without_leaking() -> None:
    """A changed secret must render as a difference (so --diff shows it) while never exposing
    either value -- a plain single-side redact masks both to '********' and hides the change."""
    before, after = redact_sensitive_diff_pair({"md5Password": "old"}, {"md5Password": "new"})
    assert before["md5Password"] == "********"
    assert after["md5Password"] == "******** (changed)"
    assert before != after  # the whole point: the diff is not collapsed to equal
    assert "old" not in str((before, after)) and "new" not in str((before, after))


def test_redact_diff_pair_added_secret_is_visible() -> None:
    """Adding a password where the device had none shows as an add (None -> redacted), not as
    an unchanged '********' on both sides."""
    before, after = redact_sensitive_diff_pair({"md5Password": None}, {"md5Password": "brand-new"})
    assert before["md5Password"] is None
    assert after["md5Password"] == "********"
    assert before != after


def test_redact_diff_pair_unchanged_secret_collapses_to_equal() -> None:
    """An unchanged password reads as no change -- both sides '********', nothing in the diff."""
    before, after = redact_sensitive_diff_pair({"md5Password": "same"}, {"md5Password": "same"})
    assert before["md5Password"] == after["md5Password"] == "********"


def test_device_diff_md5_only_change_renders_visible_diff() -> None:
    """End to end: when only the password differs, the redacted before/after still differ for
    that neighbor, so Ansible --diff shows the change."""
    mgr = _make_manager()
    cfg = {"remoteIpv4Address": "10.1.1.1", "peerAs": 65001, "md5Password": "new-secret"}
    device_dict = _device_dict(neighbors=[_get_neighbor(md5Password="old-secret")])
    payload = mgr._build_device_payload({"segments": [{"lanSegment": "lan-1", "neighbors": [cfg]}]},
                                        "add", device_dict=device_dict)
    changed, before, after = mgr._device_diff(payload, device_dict, action="add")
    assert changed is True
    red_before, red_after = redact_sensitive_diff_pair(before, after)
    nb = red_before["segments"]["lan-1"]["bgpNeighbors"]["10.1.1.1"]
    na = red_after["segments"]["lan-1"]["bgpNeighbors"]["10.1.1.1"]
    assert nb["md5Password"] == "********"
    assert na["md5Password"] == "******** (changed)"
    assert nb != na
    assert "new-secret" not in str((red_before, red_after))
    assert "old-secret" not in str((red_before, red_after))


# --- md5 password removal (the `absent` sentinel) ---------------------------

def test_build_neighbor_md5_absent_sends_explicit_null() -> None:
    """`md5Password: absent` builds an explicit null the device clears, not the literal 'absent'."""
    mgr = _make_manager()
    config = {"segments": [{"lanSegment": "lan-1",
                            "neighbors": [{"remoteIpv4Address": "10.1.1.1", "peerAs": 65001,
                                           "md5Password": "absent"}]}]}
    neighbor = mgr._build_device_payload(config, "add")["segments"]["lan-1"]["bgpNeighbors"][
        "10.1.1.1"
    ]["neighbor"]
    assert neighbor["md5Password"] == {"md5Password": None}


@pytest.mark.parametrize("blank", ["", "   "])
def test_build_neighbor_md5_blank_is_treated_as_omitted(blank) -> None:
    """A blank md5Password (e.g. an undefined Jinja var -> "") is treated like an omitted field:
    no md5Password is sent, so an empty password is never pushed and any existing one is kept."""
    mgr = _make_manager()
    config = {"segments": [{"lanSegment": "lan-1",
                            "neighbors": [{"remoteIpv4Address": "10.1.1.1", "peerAs": 65001,
                                           "md5Password": blank}]}]}
    neighbor = mgr._build_device_payload(config, "add")["segments"]["lan-1"]["bgpNeighbors"][
        "10.1.1.1"
    ]["neighbor"]
    assert "md5Password" not in neighbor


def test_device_diff_md5_blank_noop_when_password_present() -> None:
    """A blank value leaves an existing password untouched -- no change, nothing pushed."""
    mgr = _make_manager()
    cfg = {"remoteIpv4Address": "10.1.1.1", "peerAs": 65001, "md5Password": ""}
    device_dict = _device_dict(neighbors=[_get_neighbor(md5Password="keep-me")])
    payload = mgr._build_device_payload({"segments": [{"lanSegment": "lan-1", "neighbors": [cfg]}]},
                                        "add", device_dict=device_dict)
    assert mgr._device_diff(payload, device_dict, action="add")[0] is False


def test_device_diff_md5_remove_when_password_present() -> None:
    """Removing a password a neighbor has is a change that gets pushed."""
    mgr = _make_manager()
    cfg = {"remoteIpv4Address": "10.1.1.1", "peerAs": 65001, "md5Password": "absent"}
    device_dict = _device_dict(neighbors=[_get_neighbor(md5Password="old-secret")])
    payload = mgr._build_device_payload({"segments": [{"lanSegment": "lan-1", "neighbors": [cfg]}]},
                                        "add", device_dict=device_dict)
    assert mgr._device_diff(payload, device_dict, action="add")[0] is True


def test_device_diff_md5_remove_noop_when_already_none() -> None:
    """Removing a password a neighbor doesn't have is idempotent (no perpetual change)."""
    mgr = _make_manager()
    cfg = {"remoteIpv4Address": "10.1.1.1", "peerAs": 65001, "md5Password": "absent"}
    device_dict = _device_dict(neighbors=[_get_neighbor()])  # no md5 on device
    payload = mgr._build_device_payload({"segments": [{"lanSegment": "lan-1", "neighbors": [cfg]}]},
                                        "add", device_dict=device_dict)
    assert mgr._device_diff(payload, device_dict, action="add")[0] is False


def test_device_diff_md5_removal_renders_visible_diff() -> None:
    """Removal shows in --diff as the old (redacted) password going to null, without leaking it."""
    mgr = _make_manager()
    cfg = {"remoteIpv4Address": "10.1.1.1", "peerAs": 65001, "md5Password": "absent"}
    device_dict = _device_dict(neighbors=[_get_neighbor(md5Password="old-secret")])
    payload = mgr._build_device_payload({"segments": [{"lanSegment": "lan-1", "neighbors": [cfg]}]},
                                        "add", device_dict=device_dict)
    _changed, before, after = mgr._device_diff(payload, device_dict, action="add")
    red_before, red_after = redact_sensitive_diff_pair(before, after)
    nb = red_before["segments"]["lan-1"]["bgpNeighbors"]["10.1.1.1"]
    na = red_after["segments"]["lan-1"]["bgpNeighbors"]["10.1.1.1"]
    assert nb["md5Password"] == "********"
    assert na["md5Password"] is None
    assert "old-secret" not in str((red_before, red_after))


# --- pre-apply validation ---------------------------------------------------

_IFACE_DEVICE = {
    "interfaces": [
        # GigabitEthernet6.2000 subinterface and GigabitEthernet1 are both on lan-1; the
        # ``lan`` ref uses the {"name": ...} form to exercise InterfaceManager._extract_ref unwrapping.
        {"name": "GigabitEthernet6", "subinterfaces": [{"vlan": 2000, "lan": {"name": "lan-1"}}]},
        {"name": "GigabitEthernet1", "subinterfaces": [], "lan": "lan-1"},
        {"name": "GigabitEthernet2", "subinterfaces": [], "lan": "other-seg"},
    ],
    "segments": [{"name": "lan-1"}],
}


def test_validate_rejects_unknown_filter_policy_but_allows_absent() -> None:
    mgr = _make_manager()
    mgr.gsdk.get_global_routing_policy_id.return_value = None
    with pytest.raises(ConfigurationError, match="routing policy"):
        mgr._validate_neighbor(
            {"remoteIpv4Address": "10.1.1.1", "peerAs": 1, "ipv4InboundFilter": "nope"}, "lan-1", {}
        )
    # 'absent' means detach, not a policy reference -- it must not be validated.
    mgr._validate_neighbor(
        {"remoteIpv4Address": "10.1.1.1", "peerAs": 1, "ipv4InboundFilter": "absent"}, "lan-1", {}
    )


def test_validate_local_interface_presence() -> None:
    mgr = _make_manager()
    with pytest.raises(ConfigurationError, match="localInterface"):
        mgr._validate_neighbor(
            {"remoteIpv4Address": "10.1.1.1", "peerAs": 1, "localInterface": "GigabitEthernet9"}, "lan-1", _IFACE_DEVICE
        )
    # Both a base interface and a name.vlan subinterface are accepted.
    mgr._validate_neighbor(
        {"remoteIpv4Address": "10.1.1.1", "peerAs": 1, "localInterface": "GigabitEthernet6.2000"},
        "lan-1",
        _IFACE_DEVICE,
    )
    mgr._validate_neighbor(
        {"remoteIpv4Address": "10.1.1.1", "peerAs": 1, "localInterface": "GigabitEthernet1"}, "lan-1", _IFACE_DEVICE
    )


def test_validate_rejects_local_interface_on_wrong_segment() -> None:
    """localInterface must be attached to the neighbor's LAN segment; an interface on another
    segment is rejected even though it exists on the device."""
    mgr = _make_manager()
    with pytest.raises(ConfigurationError, match="attached to LAN segment"):
        mgr._validate_neighbor(
            {"remoteIpv4Address": "10.1.1.1", "peerAs": 1, "localInterface": "GigabitEthernet2"},
            "lan-1",
            _IFACE_DEVICE,
        )


def test_validate_rejects_local_interface_with_no_segment() -> None:
    """An interface that exists but is attached to no LAN segment gets a distinct message
    ('not attached to any LAN segment') rather than '... attached to LAN segment None'."""
    mgr = _make_manager()
    # GigabitEthernet6 (base) carries no `lan` ref -- only its .2000 subinterface does.
    with pytest.raises(ConfigurationError, match="not attached to any LAN segment"):
        mgr._validate_neighbor(
            {"remoteIpv4Address": "10.1.1.1", "peerAs": 1, "localInterface": "GigabitEthernet6"},
            "lan-1",
            _IFACE_DEVICE,
        )


def test_validate_local_interface_non_numeric_vlan() -> None:
    """A non-numeric VLAN (GigabitEthernet7/0/0.abc) fails with the clear 'does not exist' message,
    not a raw ValueError from int('abc')."""
    mgr = _make_manager()
    with pytest.raises(ConfigurationError, match="does not exist on the device"):
        mgr._validate_neighbor(
            {"remoteIpv4Address": "10.1.1.1", "peerAs": 1, "localInterface": "GigabitEthernet7/0/0.abc"},
            "lan-1",
            _IFACE_DEVICE,
        )


def test_validate_local_interface_error_lists_segment_interfaces() -> None:
    """The hint lists the interfaces on the neighbor's segment (the valid choices), not every
    interface on the device -- so an interface on another segment is not suggested."""
    mgr = _make_manager()
    with pytest.raises(ConfigurationError) as exc:
        mgr._validate_neighbor(
            {"remoteIpv4Address": "10.1.1.1", "peerAs": 1, "localInterface": "GigabitEthernet99"},
            "lan-1",
            _IFACE_DEVICE,
        )
    msg = str(exc.value)
    assert "GigabitEthernet1" in msg and "GigabitEthernet6.2000" in msg
    assert "GigabitEthernet2" not in msg  # on other-seg -- must not be offered as a choice


def test_validate_rejects_unknown_lan_segment() -> None:
    mgr = _make_manager()
    cfg = {"segments": [{"lanSegment": "typo-seg", "neighbors": [{"remoteIpv4Address": "10.1.1.1", "peerAs": 1}]}]}
    with pytest.raises(ConfigurationError, match="LAN segment"):
        mgr._validate_device_config(cfg, _device_dict())


def test_validate_rejects_missing_lan_segment() -> None:
    """A segment entry with no lanSegment gives a clear 'missing lanSegment' error, not a confusing
    "'None' does not exist"."""
    mgr = _make_manager()
    cfg = {"segments": [{"neighbors": [{"remoteIpv4Address": "10.1.1.1", "peerAs": 1}]}]}
    with pytest.raises(ConfigurationError, match="missing required 'lanSegment'"):
        mgr._validate_device_config(cfg, _device_dict())


def test_validate_accepts_valid_config() -> None:
    mgr = _make_manager()
    mgr.gsdk.get_global_routing_policy_id.return_value = 7
    cfg = {
        "segments": [
            {
                "lanSegment": "lan-1",
                "neighbors": [
                    {
                        "remoteIpv4Address": "10.1.1.1",
                        "peerAs": 65001,
                        "holdTimer": 90,
                        "keepaliveTimer": 30,
                        "minimumInterval": 1000,
                        "localMultiplier": 3,
                        "localInterface": "GigabitEthernet6.2000",
                        "ipv4InboundFilter": "p1",
                    }
                ],
                "bgpAggregations": [{"prefix": "10.0.0.0/24"}],
            }
        ]
    }
    mgr._validate_device_config(cfg, _IFACE_DEVICE)  # must not raise


def test_validate_skips_absent_entries() -> None:
    """state: absent neighbors/aggregations are being removed, so they are not validated."""
    mgr = _make_manager()
    cfg = {
        "segments": [
            {
                "lanSegment": "lan-1",
                "neighbors": [{"remoteIpv4Address": "not-an-ip", "peerAs": 1, "state": "absent"}],
                "bgpAggregations": [{"prefix": "not-a-prefix", "state": "absent"}],
            }
        ]
    }
    mgr._validate_device_config(cfg, _device_dict())  # must not raise


# --- validation scoping across actions --------------------------------------
@pytest.mark.parametrize("action", ["delete", "detach"])
def test_validate_skips_missing_edge_segment_on_delete_and_detach(action) -> None:
    """A segment not configured on the edge is a hard error on configure (see
    test_validate_rejects_unknown_lan_segment), but on deconfigure/detach it is skipped as a no-op --
    removing something that isn't there does nothing -- so teardown order (segments before BGP) is fine."""
    mgr = _make_manager()
    cfg = {"segments": [{"lanSegment": "typo", "neighbors": [{"remoteIpv4Address": "10.1.1.1"}]}]}
    mgr._validate_device_config(cfg, _device_dict(), action)  # must not raise


@pytest.mark.parametrize(
    "entry",
    [
        {"lanSegment": "gone-seg", "neighbors": [{"remoteIpv4Address": "10.1.1.1", "state": "absent"}]},
        {"lanSegment": "gone-seg", "bgpAggregations": [{"prefix": "10.0.0.0/24", "state": "absent"}]},
        {
            "lanSegment": "gone-seg",
            "neighbors": [{"remoteIpv4Address": "10.1.1.1", "state": "absent"}],
            "bgpAggregations": [{"prefix": "10.0.0.0/24", "state": "absent"}],
            "ebgpMultipath": None,
        },
        # legacy snake_case keys
        {"lan_segment": "gone-seg", "bgp_aggregations": [{"prefix": "10.0.0.0/24", "state": "absent"}]},
    ],
)
def test_validate_skips_missing_edge_segment_on_removal_only_configure(entry) -> None:
    """On configure, an entry that only removes things (every neighbor/aggregation state: absent)
    from a segment the edge no longer has is skipped as a no-op, like deconfigure/detach -- it
    is not a hard error."""
    mgr = _make_manager()
    skipped = mgr._validate_device_config({"segments": [entry]}, _device_dict(), "add")
    assert skipped == {"gone-seg"}


@pytest.mark.parametrize(
    "entry",
    [
        # one neighbor is being added
        {
            "lanSegment": "gone-seg",
            "neighbors": [
                {"remoteIpv4Address": "10.1.1.1", "state": "absent"},
                {"remoteIpv4Address": "10.1.1.2", "peerAs": 1},
            ],
        },
        # an aggregation is being added
        {"lanSegment": "gone-seg", "bgpAggregations": [{"prefix": "10.0.0.0/24"}]},
        # a segment-level setting is being set
        {
            "lanSegment": "gone-seg",
            "neighbors": [{"remoteIpv4Address": "10.1.1.1", "state": "absent"}],
            "ebgpMultipath": False,
        },
    ],
)
def test_validate_rejects_missing_edge_segment_when_configure_adds(entry) -> None:
    """If a configure entry adds anything to a segment the edge doesn't have, it is still a hard
    error -- and the hint points at attaching the segment via a LAN interface, not at creating it
    enterprise-wide."""
    mgr = _make_manager()
    with pytest.raises(ConfigurationError, match="not configured on this edge") as exc:
        mgr._validate_device_config({"segments": [entry]}, _device_dict(), "add")
    msg = str(exc.value)
    assert "interface_management.yml --tags lan" in msg
    assert "lan_segments_management" not in msg
    assert "Segments on this edge: ['lan-1']" in msg


@pytest.mark.parametrize("config", [None, {}, {"segments": None}, "not-a-dict"])
@pytest.mark.parametrize("action", ["add", "delete", "detach"])
def test_validate_missing_segments_gives_clear_error(config, action) -> None:
    """A null/empty device block fails with the clear 'Missing required parameters' message, not a
    raw AttributeError ('NoneType' object has no attribute 'get')."""
    mgr = _make_manager()
    with pytest.raises(ConfigurationError, match=r"Missing required parameters: \['segments'\]"):
        mgr._validate_device_config(config, _device_dict(), action)


def test_validate_accepts_dict_shaped_device_segments() -> None:
    """The device GET may return ``segments`` keyed by name; those segments count as on the edge."""
    mgr = _make_manager()
    cfg = {"segments": [{"lanSegment": "lan-1", "bgpAggregations": [{"prefix": "10.0.0.0/24"}]}]}
    assert mgr._validate_device_config(cfg, {"segments": {"lan-1": {}}}) == set()


@pytest.mark.parametrize("action", ["delete", "detach"])
def test_validate_filters_and_interface_skipped_on_delete_and_detach(action) -> None:
    """Routing-policy and localInterface checks are not applied on delete/detach, so an unknown
    policy or absent interface there must not fail the operation."""
    mgr = _make_manager()
    mgr.gsdk.get_global_routing_policy_id.return_value = None
    neighbor = {
        "remoteIpv4Address": "10.1.1.1",
        "ipv4InboundFilter": "missing-policy",   # unknown -- would fail on configure
        "localInterface": "GigabitEthernet9",    # absent -- would fail on configure
    }
    mgr._validate_neighbor(neighbor, "lan-1", {}, action)  # must not raise
