"""
Static Routes Manager for Graphiant Playbooks.

This module handles static routes configuration management for Graphiant Playbooks.

Routes are configured under:
  edge.segments.<segment>.staticRoutes

Idempotency: configure uses get_device_info to compare intended static routes to the
device's current state (per segment + prefix). If the desired state already matches,
it skips the config push for that device.

Deconfigure deletes only the prefixes listed (per segment)
and skips pushing when those routes are already absent.

Validation: before the diff (so also under check mode), the edge references in the config are
checked against the device GET -- each ``lanSegment`` must be configured on the edge, and on
configure each next hop's interface (on that segment, with a ``nextHopAddress``), circuit or
third-party IPsec tunnel must exist on the edge. Field formats and ranges (prefix, address,
administrative distance) are left to the SDK.
"""

import json
from typing import Any, Dict, Iterator, List, Optional, Tuple

from .base_manager import BaseManager
from .device_config_common import (
    interface_names_from_device,
    lan_segment_names_from_device,
    named_items_from_device,
    new_apply_result,
    segment_interface_names_from_device,
)
from .logger import setup_logger
from .exceptions import ConfigurationError, DeviceNotFoundError

LOG = setup_logger()


class StaticRoutesManager(BaseManager):
    """
    Manage static routes for a given device via raw device-config payload generation.
    """

    def _payload_differs_from_existing(self, desired_payload: Dict[str, Any], device_info_dict: Any) -> bool:
        """
        Return True if the desired payload would change current device state.

        This checks only the segments/prefixes present in the desired payload.
        """
        desired_edge = (desired_payload or {}).get("edge") or {}
        desired_segments = desired_edge.get("segments") or {}
        if not desired_segments:
            return False

        # Device info may be nested under 'device' or may already be the device dict.
        # Some API calls return a bare list of segments; handle that too.
        device_dict = device_info_dict.get("device") if isinstance(device_info_dict, dict) else None
        if device_dict is None:
            if isinstance(device_info_dict, dict):
                device_dict = device_info_dict
            elif isinstance(device_info_dict, list):
                # Treat list as a segments list
                device_dict = {"segments": device_info_dict}
            else:
                device_dict = {}

        for seg_name, seg_cfg in desired_segments.items():
            desired_static_routes = (seg_cfg or {}).get("staticRoutes") or {}
            if not desired_static_routes:
                continue

            existing_static_routes = self._get_existing_static_routes_for_segment(device_dict, seg_name) or {}

            for prefix, desired_entry in desired_static_routes.items():
                desired_route = (desired_entry or {}).get("route")
                existing_entry = (
                    existing_static_routes.get(prefix) if isinstance(existing_static_routes, dict) else None
                )
                existing_route = (existing_entry or {}).get("route") if isinstance(existing_entry, dict) else None

                # Deconfigure semantics: route=null should be a no-op if missing/already-null
                if desired_route is None:
                    if existing_route is None:
                        continue
                    return True

                # Configure semantics: compare normalized route objects
                if self._normalize_route(desired_route) != self._normalize_route(existing_route):
                    return True

        return False

    @staticmethod
    def _get_existing_static_routes_for_segment(device_dict: Dict[str, Any], seg_name: str) -> Optional[Dict[str, Any]]:
        """
        Extract existing staticRoutes map for a specific segment from the device GET response dict.
        """
        if not isinstance(device_dict, dict):
            return None

        edge = device_dict.get("edge") or {}
        segments = None
        if isinstance(edge, dict):
            segments = edge.get("segments")
        if segments is None:
            segments = device_dict.get("segments")
        if segments is None:
            segments = device_dict.get("lanSegments")

        seg_obj = None
        if isinstance(segments, dict):
            # Common case: segments is a dict keyed by segment name
            seg_obj = segments.get(seg_name)
            if seg_obj is None:
                # Fallback: dict keyed by IDs; try to match by name fields in values
                for seg_value in segments.values():
                    if not isinstance(seg_value, dict):
                        continue
                    candidate = (
                        seg_value.get("name")
                        or seg_value.get("lanSegment")
                        or seg_value.get("lan_segment")
                        or seg_value.get("segment")
                    )
                    if candidate == seg_name:
                        seg_obj = seg_value
                        break
        elif isinstance(segments, list):
            for item in segments:
                if not isinstance(item, dict):
                    continue
                if (
                    item.get("name") == seg_name
                    or item.get("lanSegment") == seg_name
                    or item.get("lan_segment") == seg_name
                    or item.get("segment") == seg_name
                ):
                    seg_obj = item
                    break

        if not isinstance(seg_obj, dict):
            return {}

        static_routes = seg_obj.get("staticRoutes")
        if static_routes is None:
            static_routes = seg_obj.get("static_routes")

        if static_routes is None:
            return {}
        # Newer/alternate shapes: some APIs return staticRoutes as a list of routes
        # with fields like { prefix, administrativeDistance, nextHops:[{outgoingInterface,...}] }.
        if isinstance(static_routes, list):
            out: Dict[str, Any] = {}
            for r in static_routes:
                if not isinstance(r, dict):
                    continue
                prefix = r.get("prefix") or r.get("destinationPrefix")
                if not prefix:
                    continue
                route_obj: Dict[str, Any] = {"destinationPrefix": prefix}
                if r.get("description") is not None:
                    route_obj["description"] = r.get("description")
                if r.get("administrativeDistance") is not None:
                    # API may return int here; normalizer handles int or dict
                    route_obj["administrativeDistance"] = r.get("administrativeDistance")

                nhs = r.get("nextHops") or []
                norm_nhs: List[Dict[str, Any]] = []
                if isinstance(nhs, list):
                    for nh in nhs:
                        if not isinstance(nh, dict):
                            continue
                        nh_obj: Dict[str, Any] = {}
                        if nh.get("outgoingInterface") is not None:
                            nh_obj["outgoingInterface"] = nh.get("outgoingInterface")
                        if nh.get("nextHopAddress") is not None:
                            nh_obj["nextHopAddress"] = nh.get("nextHopAddress")
                        if nh_obj:
                            norm_nhs.append(nh_obj)
                route_obj["nextHops"] = norm_nhs

                out[prefix] = {"route": route_obj}
            return out

        if isinstance(static_routes, dict):
            return static_routes
        return {}

    @staticmethod
    def _normalize_route(route: Any) -> Optional[Dict[str, Any]]:
        """
        Normalize a route object for stable comparisons.

        - Ignores unknown keys
        - Normalizes key casing
        - Normalizes administrativeDistance.distance to string
        - Sorts nextHops (order-insensitive compare)
        """
        if route is None:
            return None
        if not isinstance(route, dict):
            return None

        dest = route.get("destinationPrefix") or route.get("destination_prefix") or route.get("prefix")

        # Administrative distance
        ad = route.get("administrativeDistance") or route.get("administrative_distance") or {}
        dist = None
        if isinstance(ad, dict):
            dist = ad.get("distance")
        elif isinstance(ad, (int, float, str)):
            dist = ad
        if dist is not None:
            dist = str(dist)

        # Next hops
        nhs = route.get("nextHops") or route.get("next_hops") or []
        if nhs is None:
            nhs = []
        norm_nhs: List[Dict[str, Any]] = []
        if isinstance(nhs, list):
            for nh in nhs:
                if not isinstance(nh, dict):
                    continue
                norm_nh: Dict[str, Any] = {}
                # Canonicalize "outgoing interface" regardless of how it is expressed
                outgoing = (
                    nh.get("outgoingInterface")
                    or nh.get("thirdPartyIpsecTunnel")
                    or nh.get("third_party_ipsec_tunnel")
                    or nh.get("circuit")
                    or nh.get("interface")
                )
                if outgoing is not None:
                    norm_nh["outgoingInterface"] = outgoing

                if nh.get("nextHopAddress") is not None or nh.get("next_hop_address") is not None:
                    norm_nh["nextHopAddress"] = nh.get("nextHopAddress") or nh.get("next_hop_address")
                if norm_nh:
                    norm_nhs.append(norm_nh)

        norm_nhs = sorted(norm_nhs, key=lambda x: json.dumps(x, sort_keys=True))

        out: Dict[str, Any] = {"destinationPrefix": dest, "nextHops": norm_nhs}
        if route.get("description") is not None:
            out["description"] = route.get("description")
        if dist is not None:
            out["administrativeDistance"] = {"distance": dist}
        return out

    # --- Pre-apply validation -----------------------------------------------
    # Edge references the SDK schema cannot see. Checked before the diff so a bad reference fails
    # fast with a clear message, including under check mode.

    # Blackhole next hop: a valid ``interface`` value that is never in the device's interface list.
    _BLACKHOLE_INTERFACES = frozenset({"null0"})

    _device_names = staticmethod(named_items_from_device)

    def _validate_next_hop(self, nh: Dict[str, Any], ctx: str, seg_name: str, device_dict: Dict[str, Any]) -> None:
        """Validate one built next hop (configure only) against the device GET."""
        tunnel = nh.get("thirdPartyIpsecTunnel")
        if tunnel is not None:
            tunnels = self._device_names(device_dict, "ipsecTunnels")
            if not tunnels:
                raise ConfigurationError(
                    f"{ctx}: could not validate thirdPartyIpsecTunnel '{tunnel}': no IPsec tunnels were "
                    "returned for this edge (the device read may have failed, or the edge has no "
                    "site-to-site VPNs). Retry; if it persists, create the VPN first "
                    "(e.g. 'site_to_site_vpn.yml --tags create')."
                )
            if str(tunnel) not in tunnels:
                raise ConfigurationError(
                    f"{ctx}: thirdPartyIpsecTunnel '{tunnel}' not found on this edge. Create the "
                    "site-to-site VPN first (e.g. 'site_to_site_vpn.yml --tags create'). "
                    f"IPsec tunnels on this edge: {tunnels}"
                )
            return

        circuit = nh.get("circuit")
        if circuit is not None:
            circuits = self._device_names(device_dict, "circuits")
            if not circuits:
                raise ConfigurationError(
                    f"{ctx}: could not validate circuit '{circuit}': no circuits were returned for this "
                    "edge (the device read may have failed, or the edge has no WAN circuits). Retry; if it "
                    "persists, configure the WAN circuit first (e.g. 'interface_management.yml --tags wan')."
                )
            if str(circuit) not in circuits:
                raise ConfigurationError(
                    f"{ctx}: circuit '{circuit}' not found on this edge. Configure the WAN interface "
                    "and circuit first (e.g. 'interface_management.yml --tags wan'). "
                    f"Circuits on this edge: {circuits}"
                )
            return

        interface = nh.get("interface")
        if interface is not None:
            name = str(interface).strip()
            if name.lower() in self._BLACKHOLE_INTERFACES:
                return
            seg_interfaces = sorted(segment_interface_names_from_device(device_dict, seg_name))
            all_interfaces = interface_names_from_device(device_dict)
            if not all_interfaces:
                raise ConfigurationError(
                    f"{ctx}: could not validate interface '{name}': no interfaces were returned for this "
                    "edge (the device read may have failed). Retry; if it persists, check portal access "
                    "to the device."
                )
            if name not in all_interfaces:
                raise ConfigurationError(
                    f"{ctx}: interface '{name}' does not exist on this edge. Configure it as a LAN "
                    f"interface on segment '{seg_name}' first (e.g. 'interface_management.yml --tags lan'). "
                    f"Interfaces on segment '{seg_name}': {seg_interfaces}"
                )
            if name not in seg_interfaces:
                raise ConfigurationError(
                    f"{ctx}: interface '{name}' is not on LAN segment '{seg_name}'. A static route's "
                    "next-hop interface must be on the route's segment: use one of the interfaces "
                    f"below, or assign this one to '{seg_name}' first (set its 'lan' and run "
                    f"'interface_management.yml --tags lan'). Interfaces on segment '{seg_name}': "
                    f"{seg_interfaces}"
                )
            if nh.get("nextHopAddress") in (None, ""):
                raise ConfigurationError(f"{ctx}: next hop via interface '{name}' requires a 'nextHopAddress'.")

    def _validate_device_payload(
        self, payload: Dict[str, Any], device_dict: Dict[str, Any], operation: str, device_name: str
    ) -> Dict[str, Any]:
        """
        Validate a device's built static-route payload against the device GET and return the
        payload to apply.

        - Each segment must be configured on this edge. On configure that is an error. On
          deconfigure a missing segment is skipped with a warning and dropped from the payload
          (removing routes from a segment the edge doesn't have is a no-op), so teardown order
          doesn't matter.
        - On configure, every next hop's interface/circuit/IPsec tunnel must exist on the edge
          (see ``_validate_next_hop``). A ``null0`` (blackhole) interface needs nothing.
        """
        segments = (payload.get("edge") or {}).get("segments") or {}
        edge_segments = lan_segment_names_from_device(device_dict)
        if segments and not edge_segments:
            # Every edge has at least its default segments, so an empty list means the device read
            # failed. Fail on both operations: on deconfigure, treating it as "segment not on the
            # edge" would silently skip the removal and report no change.
            raise ConfigurationError(
                f"Device '{device_name}': could not validate LAN segments: no segments were returned for "
                "this edge (the device read may have failed). Retry; if it persists, check portal access "
                "to the device."
            )
        kept: Dict[str, Any] = {}
        for seg_name, seg_cfg in segments.items():
            if seg_name not in edge_segments:
                if operation == "deconfigure":
                    LOG.warning(
                        "[static-routes] %s: LAN segment '%s' is not configured on this edge; skipping "
                        "deconfigure for it (nothing to remove).",
                        device_name,
                        seg_name,
                    )
                    continue
                raise ConfigurationError(
                    f"Device '{device_name}': LAN segment '{seg_name}' is not configured on this edge. "
                    "Assign a LAN interface on this edge to it first (e.g. 'interface_management.yml "
                    f"--tags lan'). Segments on this edge: {sorted(edge_segments)}"
                )
            if operation == "configure":
                for prefix, entry in ((seg_cfg or {}).get("staticRoutes") or {}).items():
                    route = (entry or {}).get("route") or {}
                    ctx = f"Device '{device_name}', segment '{seg_name}', route {prefix}"
                    for nh in route.get("nextHops") or []:
                        self._validate_next_hop(nh, ctx, seg_name, device_dict)
            kept[seg_name] = seg_cfg
        if len(kept) == len(segments):
            return payload
        return {**payload, "edge": {**payload.get("edge", {}), "segments": kept}}

    @staticmethod
    def _build_next_hop(nh: Any) -> Dict[str, Any]:
        if not isinstance(nh, dict):
            raise ConfigurationError("Each next_hop must be a dict")

        # YAML schema: camelCase keys only
        if nh.get("thirdPartyIpsecTunnel") is not None:
            return {"thirdPartyIpsecTunnel": nh.get("thirdPartyIpsecTunnel")}

        if nh.get("circuit") is not None:
            return {"circuit": nh["circuit"]}

        if nh.get("interface") is not None:
            hop: Dict[str, Any] = {"interface": nh["interface"]}
            if nh.get("nextHopAddress") is not None:
                hop["nextHopAddress"] = nh.get("nextHopAddress")
            return hop

        if nh.get("nextHopAddress") is not None:
            return {"nextHopAddress": nh.get("nextHopAddress")}

        raise ConfigurationError(
            "Invalid nextHop: expected one of thirdPartyIpsecTunnel, circuit, interface, nextHopAddress"
        )

    @staticmethod
    def _build_static_routes(static_routes_cfg: Any, operation: str) -> Dict[str, Any]:
        """
        Convert a list (or dict) of static route configs into the API payload shape.
        """
        routes: List[Dict[str, Any]]
        if static_routes_cfg is None:
            routes = []
        elif isinstance(static_routes_cfg, list):
            routes = static_routes_cfg
        elif isinstance(static_routes_cfg, dict):
            # Allow dict keyed by prefix -> route_config
            routes = []
            for pfx, rc in static_routes_cfg.items():
                if rc is None:
                    rc = {}
                if not isinstance(rc, dict):
                    raise ConfigurationError("static_routes dict values must be dicts")
                merged = {"destinationPrefix": pfx}
                merged.update(rc)
                routes.append(merged)
        else:
            raise ConfigurationError("'staticRoutes' must be a list or dict")

        static_routes_payload: Dict[str, Any] = {}
        for r in routes:
            if not isinstance(r, dict):
                raise ConfigurationError("Each static route must be a dict")

            prefix = r.get("destinationPrefix")
            if not prefix:
                raise ConfigurationError("Static route missing 'destinationPrefix'")

            if operation == "deconfigure":
                static_routes_payload[prefix] = {"route": None}
                continue

            route_obj: Dict[str, Any] = {"destinationPrefix": prefix}

            if r.get("description") is not None:
                route_obj["description"] = r.get("description")

            # Allow either an int distance (recommended in YAML) or API-shaped dict
            ad_val = r.get("administrativeDistance")
            if ad_val is not None:
                if isinstance(ad_val, dict):
                    # Accept: administrativeDistance: { distance: 10 }
                    dist = ad_val.get("distance")
                    if dist is None:
                        raise ConfigurationError(f"Route {prefix}: 'administrativeDistance' missing 'distance'")
                    route_obj["administrativeDistance"] = {"distance": dist}
                else:
                    # Accept: administrativeDistance: 10
                    route_obj["administrativeDistance"] = {"distance": ad_val}

            next_hops_cfg = r.get("nextHops") or []
            if next_hops_cfg is None:
                next_hops_cfg = []
            if not isinstance(next_hops_cfg, list):
                raise ConfigurationError(f"Route {prefix}: 'nextHops' must be a list")

            route_obj["nextHops"] = [StaticRoutesManager._build_next_hop(nh) for nh in next_hops_cfg]

            static_routes_payload[prefix] = {"route": route_obj}

        return static_routes_payload

    def _iter_device_payloads(self, config_yaml_file: str, operation: str) -> Iterator[Tuple[int, str, Dict[str, Any]]]:
        """
        Iterate through the YAML and yield per-device payloads.

        Yields:
            (device_id, device_name, payload)
        """
        if operation not in ("configure", "deconfigure"):
            raise ConfigurationError(f"Unsupported operation '{operation}'")

        cfg = self.render_config_file(config_yaml_file) or {}
        device_list = cfg.get("staticRoutes") or []
        if not device_list:
            LOG.info("[static-routes] No 'staticRoutes' section found in %s", config_yaml_file)
            return

        for device_entry in device_list:
            if not isinstance(device_entry, dict):
                raise ConfigurationError("Each entry in 'staticRoutes' must be a dict keyed by device name")

            for device_name, device_cfg in device_entry.items():
                if not isinstance(device_cfg, dict):
                    raise ConfigurationError(f"Device '{device_name}' config must be a dict")

                device_id = self.gsdk.get_device_id(device_name)
                if device_id is None:
                    raise DeviceNotFoundError(
                        f"Device '{device_name}' is not found in the current enterprise: "
                        f"{self.gsdk.enterprise_info['company_name']}. Please check device name."
                    )

                segments_cfg = device_cfg.get("segments") or device_cfg.get("lanSegments") or []
                if not isinstance(segments_cfg, list):
                    raise ConfigurationError(f"Device '{device_name}': 'segments' must be a list")

                segments_payload: Dict[str, Any] = {}
                for seg in segments_cfg:
                    if not isinstance(seg, dict):
                        raise ConfigurationError(f"Device '{device_name}': each segment must be a dict")

                    seg_name = seg.get("lanSegment") or seg.get("name")
                    if not seg_name:
                        raise ConfigurationError(f"Device '{device_name}': segment missing 'lanSegment'")

                    static_routes_cfg = seg.get("staticRoutes") or []
                    static_routes_payload = StaticRoutesManager._build_static_routes(
                        static_routes_cfg, operation=operation
                    )
                    segments_payload[seg_name] = {"staticRoutes": static_routes_payload}

                payload: Dict[str, Any] = {"edge": {"segments": segments_payload}}

                yield device_id, device_name, payload

    def apply_static_routes(self, config_yaml_file: str, operation: str) -> dict:
        result = new_apply_result()
        output_config: Dict[int, Dict[str, Any]] = {}

        for device_id, device_name, payload in self._iter_device_payloads(config_yaml_file, operation=operation):
            gcs_device_info = self.gsdk.get_device_info(device_id)
            if gcs_device_info is None:
                raise ConfigurationError(f"Failed to retrieve device info for device_id={device_id}")

            try:
                device_info_dict = gcs_device_info.to_dict()
            except Exception:
                device_info_dict = gcs_device_info

            device_dict = device_info_dict.get("device") if isinstance(device_info_dict, dict) else None
            if device_dict is None:
                device_dict = device_info_dict if isinstance(device_info_dict, dict) else {}
            if not device_dict:
                raise ConfigurationError(
                    f"Device '{device_name}': could not read the device configuration (device GET returned "
                    "no data), so its static routes could not be validated or compared. Retry; if it "
                    "persists, check portal access to the device."
                )

            # Validate edge references before the diff, so a bad reference fails fast even under
            # check mode; on deconfigure, segments no longer on the edge are dropped here.
            payload = self._validate_device_payload(payload, device_dict, operation, device_name)

            if not self._payload_differs_from_existing(payload, device_info_dict):
                LOG.info("[static-routes] ✓ No changes needed for %s (ID: %s), skipping", device_name, device_id)
                result["skipped_devices"].append(device_name)
                continue

            desired_segments = payload.get("edge", {}).get("segments", {})
            before_segments: Dict[str, Any] = {}
            for seg_name in desired_segments:
                before_segments[seg_name] = {
                    "staticRoutes": self._get_existing_static_routes_for_segment(device_dict, seg_name) or {}
                }
            result["diff_plan"].append(
                {
                    "device": device_name,
                    "branch": "edge.segments",
                    "before": {"segments": before_segments},
                    "after": {"segments": desired_segments},
                }
            )

            output_config[device_id] = {"device_id": device_id, "payload": payload}
            result["configured_devices"].append(device_name)

        if not output_config:
            return result

        LOG.info("[static-routes] Pushing payload for %d device(s)...", len(output_config))
        self.execute_concurrent_tasks(self.gsdk.put_device_config_raw, output_config)

        result["changed"] = True
        return result

    def configure(self, config_yaml_file: str) -> dict:
        return self.apply_static_routes(config_yaml_file, operation="configure")

    def deconfigure(self, config_yaml_file: str) -> dict:
        return self.apply_static_routes(config_yaml_file, operation="deconfigure")
