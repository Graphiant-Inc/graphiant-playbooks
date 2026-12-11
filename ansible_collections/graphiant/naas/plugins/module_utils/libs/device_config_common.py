"""
Shared helpers for device ``PUT /v1/devices/{id}/config`` managers.

Used by ``device_system_manager``, ``edge_services_manager``, ``traffic_policy_manager``, and intended for future
managers (e.g. ``ntp_manager``, ``static_routes_manager``) that need idempotency,
``diff_plan``, check mode, and the list-of-single-key-dicts YAML pattern.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Optional, Tuple

from .exceptions import ConfigurationError, DeviceNotFoundError
from .logger import setup_logger

LOG = setup_logger()

# API payload keys redacted in library log output (non-Ansible paths).
# Add names here for new secret fields; see CREDENTIAL_MANAGEMENT_GUIDE.md.
_SENSITIVE_LOG_KEYS = frozenset(
    {
        "localWebServerPassword",
        "presharedKey",
        "psk",
        "cak",
        "md5Password",
        "key",  # OSPFv2 MD5 authentication key (interface.authentication.authentication.key)
    }
)


_REDACTED = "********"
_REDACTED_CHANGED = "******** (changed)"

# Keep "redact" (and not "secret"/"password") in these helper names: CodeQL's clear-text-logging
# query treats calls to functions named like secrets as sensitive sources, which taints every
# redacted payload and every result dict it lands in. Names containing "redact" are exempt.


def _redact_is_unset(value: Any) -> bool:
    """A secret is 'not set' when it is absent/None/empty -- those stay visible (rendered as-is)
    instead of being masked, so a removal (None/"") or a first-time add reads as a real change."""
    return value is None or value == ""


def _redact_has_value(value: Any) -> bool:
    """True if ``value`` carries any real (set) secret scalar, recursing into dicts/lists."""
    if isinstance(value, dict):
        return any(_redact_has_value(item) for item in value.values())
    if isinstance(value, list):
        return any(_redact_has_value(item) for item in value)
    return not _redact_is_unset(value)


def _redact_value(value: Any) -> Any:
    """Mask a secret for logging: a real scalar becomes '********'; a 'not set' scalar (None/"")
    stays visible, so a removal logs as null rather than a misleading '********'. A dict/list value
    (e.g. the ``{"md5Password": <scalar>}`` nullable wrapper the API uses) is masked to '********'
    when it carries any real value, and left as-is when every value is 'not set' -- so a removal
    stays visible and a real value never leaks (the whole wrapper is hidden, inner keys and all)."""
    if isinstance(value, (dict, list)):
        return _REDACTED if _redact_has_value(value) else value
    return value if _redact_is_unset(value) else _REDACTED


def redact_sensitive_for_log(value: Any) -> Any:
    """
    Return a deep copy of ``value`` with known secret field names masked for logging.

    Redaction is by JSON key name (Graphiant API / config fields), not by vault values. A real
    secret value is masked to ``'********'``; a 'not set' value (``None`` or ``""``) is left
    visible, so a removal payload (for example ``md5Password: null``) is logged as ``null``, not
    ``'********'``. Does not modify the original object; safe on ``to_dict()`` output before ``LOG.info``.
    """
    if isinstance(value, dict):
        return {
            key: (_redact_value(item) if key in _SENSITIVE_LOG_KEYS else redact_sensitive_for_log(item))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_sensitive_for_log(item) for item in value]
    return value


def redact_sensitive_diff_pair(before: Any, after: Any) -> tuple:
    """Redact secrets in a ``before``/``after`` diff pair so a *changed* or *added* secret
    stays visible as a change without revealing either value.

    Walks both sides in parallel. For a sensitive key (``_SENSITIVE_LOG_KEYS``):
      - set on both sides and differing -> ``before`` ``'********'``, ``after`` ``'******** (changed)'``
      - set on both sides and equal -> both ``'********'``
      - set on one side only -> that side ``'********'``, the other left as-is (``null``/absent),
        so an add or a removal renders as a real change.

    A plain single-side ``redact_sensitive_for_log`` masks both sides to the same ``'********'``,
    which hides a secret-only change entirely (the whole before/after collapses to equal). Use this
    for the ``--diff`` before/after; keep ``redact_sensitive_for_log`` for one-sided payload logging.
    """
    if isinstance(before, dict) and isinstance(after, dict):
        red_before: Dict[str, Any] = {}
        red_after: Dict[str, Any] = {}
        for key, item in before.items():
            if key in _SENSITIVE_LOG_KEYS:
                red_before[key] = _redact_value(item)
            elif key in after:
                red_before[key] = redact_sensitive_diff_pair(item, after[key])[0]
            else:
                red_before[key] = redact_sensitive_for_log(item)
        for key, item in after.items():
            if key in _SENSITIVE_LOG_KEYS:
                both_set = key in before and not _redact_is_unset(before[key]) and not _redact_is_unset(item)
                changed = both_set and before[key] != item
                red_after[key] = _REDACTED_CHANGED if changed else _redact_value(item)
            elif key in before:
                red_after[key] = redact_sensitive_diff_pair(before[key], item)[1]
            else:
                red_after[key] = redact_sensitive_for_log(item)
        return red_before, red_after
    return redact_sensitive_for_log(before), redact_sensitive_for_log(after)


def format_config_payload_for_log(payload: Any) -> str:
    """Format a config payload dict for ``LOG.info`` without logging secret values."""
    return json.dumps(redact_sensitive_for_log(payload), indent=2)


def coerce_str(val: Any) -> str:
    """Normalize optional scalars to a stripped string (empty when None)."""
    return "" if val is None else str(val).strip()


def sdk_to_dict(obj: Any) -> Dict[str, Any]:
    """Coerce SDK model or mapping to ``dict``."""
    if obj is None:
        return {}
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "to_dict"):
        try:
            d = obj.to_dict()
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}
    return {}


def unwrap_device(root: Dict[str, Any]) -> Dict[str, Any]:
    """Return inner ``device`` dict from GET response when present."""
    inner = root.get("device")
    return inner if isinstance(inner, dict) else root


def as_dict(block: Any) -> Dict[str, Any]:
    """Alias for ``sdk_to_dict`` (nested config blocks)."""
    return sdk_to_dict(block)


def device_not_found_message(device_name: str, enterprise_name: str) -> str:
    return (
        f"Device '{device_name}' is not found in the current enterprise: "
        f"{enterprise_name}. Please check device name."
    )


def missing_devices_message(missing: List[str], enterprise_name: str) -> str:
    """
    Combined not-found message for several unresolved devices from one target list (see
    ``device_lifecycle_manager.change_state``/``schedule_upgrade``/``rollback``) — collected
    across the whole batch rather than failing on just the first one encountered, so a config
    file with several bad names surfaces all of them in one run instead of one fix-and-retry
    cycle per name. Managers whose device resolution loop already has every device's live state
    in memory up front (e.g. from one shared list-returning GET) can adopt this cheaply; one that
    resolves each device via its own API call (``fetch_device_by_name``) would need to fetch
    every device before failing to do the same, which is a bigger behavior change — not done here.
    """
    return (
        f"{len(missing)} device(s) not found in the current enterprise '{enterprise_name}': "
        f"{', '.join(missing)}. Please check device name(s)."
    )


def fetch_device_by_name(gsdk: Any, device_name: str, enterprise_name: str) -> Tuple[int, Dict[str, Any]]:
    """
    Resolve portal hostname to device id and normalized GET ``device`` dict.

    Raises:
        DeviceNotFoundError: Unknown device name.
        ConfigurationError: GET failed.
    """
    device_id = gsdk.get_device_id(device_name)
    if device_id is None:
        raise DeviceNotFoundError(device_not_found_message(device_name, enterprise_name))

    gcs = gsdk.get_device_info(device_id)
    if gcs is None:
        raise ConfigurationError(f"Failed to retrieve device info for device_id={device_id}")

    info_dict = gcs.to_dict() if hasattr(gcs, "to_dict") else gcs
    device_dict = unwrap_device(sdk_to_dict(info_dict))
    return device_id, device_dict


def lan_segment_names_from_device(device_dict: Any) -> frozenset:
    """
    LAN segment names configured on an edge, from the device GET's top-level ``segments``.

    Accepts both shapes the GET can return: a list of ``{"name": ...}`` objects or a dict
    keyed by segment name.
    """
    names: set = set()
    segments = device_dict.get("segments") if isinstance(device_dict, dict) else None
    if isinstance(segments, dict):
        names.update(nm for nm in (coerce_str(k) for k in segments) if nm)
    elif isinstance(segments, list):
        for seg in segments:
            if isinstance(seg, dict):
                nm = coerce_str(seg.get("name"))
                if nm:
                    names.add(nm)
    return frozenset(names)


def interface_names_from_device(device_dict: Any) -> frozenset:
    """
    Main interface and subinterface names on an edge, from the device GET's top-level
    ``interfaces``. Subinterfaces are reported as their own ``name`` when set, otherwise as
    ``<parent>.<vlan>``; ``subinterfaces`` may be a dict keyed by VLAN or a list.
    """
    names: set = set()
    interfaces = device_dict.get("interfaces") if isinstance(device_dict, dict) else None
    for iface in interfaces or []:
        if not isinstance(iface, dict):
            continue
        parent = coerce_str(iface.get("name"))
        if parent:
            names.add(parent)
        subs = iface.get("subinterfaces")
        if isinstance(subs, dict):
            for vlan_key, sub in subs.items():
                if parent and vlan_key is not None:
                    names.add(f"{parent}.{vlan_key}")
                if isinstance(sub, dict):
                    sub_nm = coerce_str(sub.get("name"))
                    if sub_nm:
                        names.add(sub_nm)
        elif isinstance(subs, list):
            for sub in subs:
                if not isinstance(sub, dict):
                    continue
                sub_nm = coerce_str(sub.get("name"))
                if sub_nm:
                    names.add(sub_nm)
                elif parent and sub.get("vlan") is not None:
                    names.add(f"{parent}.{sub['vlan']}")
    return frozenset(names)


def named_items_from_device(device_dict: Any, key: str) -> List[str]:
    """
    Sorted ``name`` values of a top-level list in the device GET, e.g. ``circuits`` or
    ``ipsecTunnels`` -- the valid choices for a reference to one of them.
    """
    items = device_dict.get(key) if isinstance(device_dict, dict) else None
    names = set()
    for item in items or []:
        if isinstance(item, dict):
            nm = coerce_str(item.get("name"))
            if nm:
                names.add(nm)
    return sorted(names)


_LAN_REF_KEYS = ("lan", "lanSegment", "lan_segment")


def _lan_ref_name(obj: Dict[str, Any]) -> Optional[str]:
    """LAN segment an interface/subinterface dict is attached to (``lan`` may be ``{"name": ...}``)."""
    for key in _LAN_REF_KEYS:
        val = obj.get(key)
        if val is None:
            continue
        if isinstance(val, dict):
            val = val.get("name")
        nm = coerce_str(val)
        return nm or None
    return None


def segment_interface_names_from_device(device_dict: Any, seg_name: str) -> frozenset:
    """
    Interface and subinterface names on an edge attached to LAN segment ``seg_name``, from the
    device GET's top-level ``interfaces``. Subinterfaces are reported as ``<parent>.<vlan>``;
    ``subinterfaces`` may be a list (with ``vlan``) or a dict keyed by VLAN.
    """
    names: set = set()
    interfaces = device_dict.get("interfaces") if isinstance(device_dict, dict) else None
    for iface in interfaces or []:
        if not isinstance(iface, dict):
            continue
        parent = coerce_str(iface.get("name"))
        if not parent:
            continue
        if _lan_ref_name(iface) == seg_name:
            names.add(parent)
        subs = iface.get("subinterfaces")
        if isinstance(subs, dict):
            sub_items = list(subs.items())
        elif isinstance(subs, list):
            sub_items = [(sub.get("vlan") if isinstance(sub, dict) else None, sub) for sub in subs]
        else:
            sub_items = []
        for vlan, sub in sub_items:
            if vlan is not None and isinstance(sub, dict) and _lan_ref_name(sub) == seg_name:
                names.add(f"{parent}.{vlan}")
    return frozenset(names)


def merge_dict_override(merged: Dict[str, Any], ov: Dict[str, Any]) -> Dict[str, Any]:
    """Default module-param override: shallow merge onto the YAML row."""
    merged.update(ov)
    return merged


def load_device_list_yaml_config(
    yaml_key: str,
    config_yaml_file: Optional[str],
    module_params: Optional[Dict[str, Any]],
    render_config_file: Callable[[str], Dict[str, Any]],
    *,
    missing_input_error: str,
    build_row_from_params: Callable[[Dict[str, Any]], Dict[str, Any]],
    validate_device_cfg: Callable[[str, Dict[str, Any]], Dict[str, Any]],
    merge_override: Optional[Callable[[Dict[str, Any], Dict[str, Any]], Dict[str, Any]]] = None,
) -> Dict[str, Dict[str, Any]]:
    """
    Load ``{yaml_key: [{device_name: settings}, ...]}`` plus optional module-param overrides.

    Same structural pattern as ``device_system`` / ``edge_services`` YAML files.
    """
    path = coerce_str(config_yaml_file) or None
    cfg = render_config_file(path) or {} if path else {}

    raw = cfg.get(yaml_key)
    by_name: Dict[str, Dict[str, Any]] = {}
    if raw is None:
        pass
    elif not isinstance(raw, list):
        raise ConfigurationError(f"'{yaml_key}' must be a list of device entries")
    else:
        for entry in raw:
            if not isinstance(entry, dict) or not entry:
                raise ConfigurationError(
                    f"Each entry in '{yaml_key}' must be a non-empty dict keyed by portal device name"
                )
            for dev, c in entry.items():
                by_name[dev] = c if isinstance(c, dict) else {}

    mp = module_params or {}
    portal = coerce_str(mp.get("device"))
    if not path and not portal:
        raise ConfigurationError(missing_input_error)

    if not path:
        by_name[portal] = build_row_from_params(mp)

    merge = merge_override or merge_dict_override
    target = coerce_str(mp.get("device"))
    override_row = build_row_from_params(mp)
    if target and override_row:
        if target in by_name:
            by_name[target] = merge(dict(by_name[target]), override_row)
        else:
            by_name[target] = dict(override_row)

    return {name: validate_device_cfg(name, c) for name, c in by_name.items()}


def new_apply_result(**extra: Any) -> Dict[str, Any]:
    """Standard manager result skeleton (``diff_plan``, device lists, ``changed``)."""
    result: Dict[str, Any] = {
        "changed": False,
        "configured_devices": [],
        "skipped_devices": [],
        "diff_plan": [],
    }
    result.update(extra)
    return result


def push_device_config_raw(
    execute_concurrent_tasks: Callable[..., Any],
    put_fn: Callable[..., Any],
    to_push: Dict[int, Dict[str, Any]],
    *,
    log_prefix: str,
) -> None:
    """Run ``put_device_config_raw`` (or compatible) for all pending device payloads."""
    if not to_push:
        return
    LOG.info("%s Pushing payload for %d device(s)...", log_prefix, len(to_push))
    execute_concurrent_tasks(put_fn, to_push)


def ansible_diff_from_plan(diff_plan: List[Dict[str, Any]]) -> Dict[str, str]:
    """Build Ansible ``diff`` dict (string before/after) from manager ``diff_plan``."""
    before_chunks: List[str] = []
    after_chunks: List[str] = []
    for item in diff_plan:
        dev = item.get("device", "")
        branch = item.get("branch", "")
        header = f"=== {dev} ({branch}) ===\n"
        before_chunks.append(header + json.dumps(item.get("before") or {}, sort_keys=True, indent=2))
        after_chunks.append(header + json.dumps(item.get("after") or {}, sort_keys=True, indent=2))
    return {"before": "\n\n".join(before_chunks) + "\n", "after": "\n\n".join(after_chunks) + "\n"}


def apply_module_diff(module: Any, exit_payload: Dict[str, Any], details: Dict[str, Any]) -> None:
    """Populate ``diff`` in *exit_payload* when the playbook is run with ``--diff``.

    Call this just before ``module.exit_json(**exit_payload)`` in every module that
    supports diff mode.  *details* is the manager result dict (contains ``diff_plan``).
    """
    diff_plan = (details or {}).get("diff_plan") or []
    if getattr(module, "_diff", False) and diff_plan:
        exit_payload["diff"] = ansible_diff_from_plan(diff_plan)


def dtype_from_device_role(role: Any) -> Optional[str]:
    """Map portal ``role`` to config branch name (``edge`` or ``core``)."""
    r = coerce_str(role).lower()
    if r == "core":
        return "core"
    if r == "cpe":
        return "edge"
    return None


def normalized_device_type(raw: Any) -> Optional[str]:
    """Return ``edge`` or ``core`` when set; ``None`` when absent."""
    if raw is None or coerce_str(raw) == "":
        return None
    dt = coerce_str(raw).lower()
    if dt not in ("edge", "core"):
        raise ConfigurationError("'device_type' must be 'edge' or 'core'.")
    return dt
