# -*- coding: utf-8 -*-
# Copyright (c) Graphiant, Inc. | GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt)
"""Unit tests for device_config_common helpers."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from ansible_collections.graphiant.naas.plugins.module_utils.libs.device_config_common import (
    ansible_diff_from_plan,
    apply_module_diff,
    coerce_str,
    device_not_found_message,
    fetch_device_by_name,
    format_config_payload_for_log,
    interface_names_from_device,
    lan_segment_names_from_device,
    load_device_list_yaml_config,
    segment_interface_names_from_device,
    missing_devices_message,
    named_items_from_device,
    normalized_device_type,
    redact_sensitive_for_log,
)
from ansible_collections.graphiant.naas.plugins.module_utils.libs.exceptions import (
    ConfigurationError,
    DeviceNotFoundError,
)


def test_coerce_str() -> None:
    assert coerce_str(None) == ""
    assert coerce_str("  x  ") == "x"


def test_normalized_device_type() -> None:
    assert normalized_device_type(None) is None
    assert normalized_device_type("edge") == "edge"
    with pytest.raises(ConfigurationError, match="device_type"):
        normalized_device_type("invalid")


def test_load_device_list_yaml_config_from_params() -> None:
    def render(_path: str) -> dict:
        return {}

    def build_row(mp: dict) -> dict:
        return {"name": mp["name"]} if mp.get("name") else {}

    def merge(merged: dict, ov: dict) -> dict:
        merged.update(ov)
        return merged

    def validate(_name: str, cfg: dict) -> dict:
        return cfg

    out = load_device_list_yaml_config(
        "device_system",
        None,
        {"device": "edge-1", "name": "edge-1"},
        render,
        missing_input_error="need file or device",
        build_row_from_params=build_row,
        merge_override=merge,
        validate_device_cfg=validate,
    )
    assert out == {"edge-1": {"name": "edge-1"}}


def test_fetch_device_by_name_not_found() -> None:
    gsdk = MagicMock()
    gsdk.get_device_id.return_value = None
    with pytest.raises(DeviceNotFoundError, match="edge-missing"):
        fetch_device_by_name(gsdk, "edge-missing", "Acme")


def test_device_not_found_message() -> None:
    msg = device_not_found_message("edge-missing", "Acme")
    assert "edge-missing" in msg and "Acme" in msg


def test_missing_devices_message() -> None:
    msg = missing_devices_message(["ghost-1", "ghost-2"], "Acme")
    assert "2 device(s)" in msg
    assert "ghost-1" in msg and "ghost-2" in msg and "Acme" in msg


def test_ansible_diff_from_plan() -> None:
    diff_plan = [
        {
            "device": "edge-1",
            "branch": "edge",
            "before": {"name": "a"},
            "after": {"name": "b"},
        }
    ]
    d = ansible_diff_from_plan(diff_plan)
    assert "edge-1" in d["before"] and "edge-1" in d["after"]
    assert '"a"' in d["before"] and '"b"' in d["after"]


def test_redact_sensitive_for_log_by_key_name() -> None:
    payload = {
        "edge": {
            "localWebServerPassword": "ReplaceMe1",
            "dns": {"mode": "DNSModeCloudflare"},
        },
        "siteToSiteVpn": {"vpn-1": {"presharedKey": "secret-psk"}},
    }
    redacted = redact_sensitive_for_log(payload)
    assert redacted["edge"]["localWebServerPassword"] == "********"
    assert redacted["edge"]["dns"]["mode"] == "DNSModeCloudflare"
    assert redacted["siteToSiteVpn"]["vpn-1"]["presharedKey"] == "********"
    assert payload["edge"]["localWebServerPassword"] == "ReplaceMe1"


def test_redact_sensitive_for_log_keeps_unset_secret_visible() -> None:
    """A removal/blank secret (None or "") stays visible so a cleared password logs as null/""
    instead of a misleading '********'; only a real value is masked."""
    payload = {
        "neighbors": {
            "10.0.0.1": {"md5Password": {"md5Password": None}},   # removal -> null sent
            "10.0.0.2": {"md5Password": {"md5Password": ""}},     # blank
            "10.0.0.3": {"md5Password": {"md5Password": "real-secret"}},
        }
    }
    redacted = redact_sensitive_for_log(payload)
    # A wrapper with no real value (removal/blank) stays visible so the log shows null/"";
    # a wrapper carrying a real secret is masked whole to '********'.
    assert redacted["neighbors"]["10.0.0.1"]["md5Password"] == {"md5Password": None}
    assert redacted["neighbors"]["10.0.0.2"]["md5Password"] == {"md5Password": ""}
    assert redacted["neighbors"]["10.0.0.3"]["md5Password"] == "********"
    assert "real-secret" not in str(redacted)


def test_format_config_payload_for_log() -> None:
    text = format_config_payload_for_log({"localWebServerPassword": "ReplaceMe1"})
    assert "ReplaceMe1" not in text
    assert '"localWebServerPassword": "********"' in text


def test_apply_module_diff_sets_diff_when_diff_mode_on() -> None:
    module = MagicMock()
    module._diff = True
    exit_payload: dict = {}
    details = {
        "diff_plan": [
            {
                "device": "edge-1-sdktest",
                "branch": "edge.ntpGlobalObject",
                "before": {},
                "after": {"testing_local": {"config": {"name": "testing_local", "domains": ["time.google.com"]}}},
            }
        ]
    }
    apply_module_diff(module, exit_payload, details)
    assert "diff" in exit_payload
    assert "edge-1-sdktest" in exit_payload["diff"]["before"]
    assert "edge-1-sdktest" in exit_payload["diff"]["after"]


def test_apply_module_diff_no_diff_when_diff_mode_off() -> None:
    module = MagicMock()
    module._diff = False
    exit_payload: dict = {}
    details = {"diff_plan": [{"device": "edge-1", "branch": "edge", "before": {}, "after": {"x": 1}}]}
    apply_module_diff(module, exit_payload, details)
    assert "diff" not in exit_payload


def test_apply_module_diff_no_diff_when_plan_empty() -> None:
    module = MagicMock()
    module._diff = True
    exit_payload: dict = {}
    apply_module_diff(module, exit_payload, {"diff_plan": []})
    assert "diff" not in exit_payload


def test_apply_module_diff_no_diff_when_details_empty() -> None:
    module = MagicMock()
    module._diff = True
    exit_payload: dict = {}
    apply_module_diff(module, exit_payload, {})
    assert "diff" not in exit_payload


@pytest.mark.parametrize(
    "device_dict",
    [
        {"segments": [{"name": "lan-1"}, {"name": " lan-2 "}, {"name": ""}, "junk"]},
        {"segments": {"lan-1": {}, "lan-2": {}}},
    ],
)
def test_lan_segment_names_from_device(device_dict) -> None:
    assert lan_segment_names_from_device(device_dict) == frozenset({"lan-1", "lan-2"})


@pytest.mark.parametrize("device_dict", [None, {}, {"segments": None}, "bad"])
def test_lan_segment_names_from_device_empty(device_dict) -> None:
    assert lan_segment_names_from_device(device_dict) == frozenset()


def test_interface_names_from_device_list_and_dict_subinterfaces() -> None:
    device_dict = {
        "interfaces": [
            {"name": "GigabitEthernet3", "subinterfaces": [{"name": "GigabitEthernet3.100"}, {"vlan": 200}]},
            {"name": "GigabitEthernet5", "subinterfaces": {"300": {}, "400": {"name": "Gi5-custom"}}},
            {"name": "GigabitEthernet4"},
            "junk",
        ]
    }
    assert interface_names_from_device(device_dict) == frozenset(
        {
            "GigabitEthernet3",
            "GigabitEthernet3.100",
            "GigabitEthernet3.200",
            "GigabitEthernet5",
            "GigabitEthernet5.300",
            "GigabitEthernet5.400",
            "Gi5-custom",
            "GigabitEthernet4",
        }
    )


@pytest.mark.parametrize("device_dict", [None, {}, {"interfaces": None}])
def test_interface_names_from_device_empty(device_dict) -> None:
    assert interface_names_from_device(device_dict) == frozenset()


def test_segment_interface_names_from_device() -> None:
    device_dict = {
        "interfaces": [
            {"name": "Gi1", "lan": "lan-1"},
            {"name": "Gi2", "lanSegment": {"name": "lan-1"}},
            {"name": "Gi3", "lan": "other"},
            {"name": "Gi4", "subinterfaces": [{"vlan": 10, "lan": "lan-1"}, {"vlan": 20, "lan": "other"}]},
            {"name": "Gi5", "subinterfaces": {"30": {"lan": {"name": "lan-1"}}}},
            {"name": "Gi6"},
            "junk",
        ]
    }
    assert segment_interface_names_from_device(device_dict, "lan-1") == frozenset({"Gi1", "Gi2", "Gi4.10", "Gi5.30"})
    assert segment_interface_names_from_device(device_dict, "missing") == frozenset()
    assert segment_interface_names_from_device(None, "lan-1") == frozenset()


def test_named_items_from_device() -> None:
    device_dict = {"circuits": [{"name": "c-b"}, {"name": " c-a "}, {"name": ""}, {}, "junk"]}
    assert named_items_from_device(device_dict, "circuits") == ["c-a", "c-b"]
    assert named_items_from_device(device_dict, "ipsecTunnels") == []
    assert named_items_from_device(None, "circuits") == []
