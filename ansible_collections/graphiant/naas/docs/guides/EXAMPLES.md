# Example Playbooks

This guide provides detailed examples for using the Graphiant Playbooks collection.

For module reference, see the [Modules documentation](https://github.com/Graphiant-Inc/graphiant-playbooks/tree/main/ansible_collections/graphiant/naas#modules).

## Quick Start

### Working directory

All examples in this guide assume you have changed into the collection directory first:

```bash
cd ansible_collections/graphiant/naas
```

Running playbooks from this directory keeps paths short (`playbooks/<name>`) and ensures logs are written to `playbooks/logs/` relative to where you run the command.

### Environment variables

```bash
export GRAPHIANT_HOST="https://api.graphiant.com"
export GRAPHIANT_USERNAME="your_username"
export GRAPHIANT_PASSWORD="your_password"

# Alternative (SSO): graphiant login, then source ~/.graphiant/env.sh for GRAPHIANT_ACCESS_TOKEN
# Alternative (API key): export GRAPHIANT_API_KEY="gr-api.…"

# Point to the configs folder so the collection resolves config files automatically
# Run this after cd-ing into ansible_collections/graphiant/naas — $(pwd) expands to the correct absolute path
export GRAPHIANT_CONFIGS_PATH=$(pwd)/configs

# Optional: Enable debug callback for readable detailed_logs output (removes `\n` characters)
export ANSIBLE_STDOUT_CALLBACK=debug
```

Setting `GRAPHIANT_CONFIGS_PATH` lets you pass a bare filename like `sample_interface_config.yaml` to `config_file` parameters instead of an absolute path — the collection resolves it against the configs folder automatically.

All modules support `detailed_logs` parameter:
- `true`: Show detailed library logs in task output
- `false`: Show only basic success/error messages (default)

All modules support `state` parameter:
- `present`: Configure/create resources (maps to `configure` operation)
- `absent`: Deconfigure/remove resources (maps to `deconfigure` operation)
- When both `operation` and `state` are provided, `operation` takes precedence

`graphiant_device_system`, `graphiant_edge_services`, and `graphiant_macsec` only support `present` (configure); `absent` is not valid at module level (MACsec PSK removal uses `state: absent` on individual `presharedKeys` entries).

### Config File Path Resolution

Config file paths are resolved in the following order:

1. **Absolute path**: If an absolute path is provided, it is used directly
2. **GRAPHIANT_CONFIGS_PATH**: If set, uses this path directly as the configs directory
3. **Collection's configs folder**: By default, looks in the collection's `configs/` folder. Find the collection location with:
   ```bash
   ansible-galaxy collection list graphiant.naas
   ```
4. **Fallback**: If configs folder cannot be located, falls back to `configs/` in current working directory

Similarly, template paths use `GRAPHIANT_TEMPLATES_PATH` environment variable.

Check `logs/log_<date>.log` under the playbook working directory (for example `playbooks/logs/`). Secrets are masked in Ansible output via `no_log=True` on sensitive module arguments and by the library's `_SENSITIVE_LOG_KEYS` masking in `device_config_common.py` — no task-level `no_log` is needed on module tasks. The `include_vars` task that loads Ansible Vault files keeps `no_log: true` to prevent raw vault content from appearing in verbose output. See [CREDENTIAL_MANAGEMENT_GUIDE.md](CREDENTIAL_MANAGEMENT_GUIDE.md#logging). Do not commit log files.

## Portal UI: Graphiant Automation Workflows

Everything below can also be run without the CLI, directly from the Graphiant portal's **[Graphiant Automation Workflows](https://docs.graphiant.com/docs/graphiant-automation-workflows)** (Automate → Catalog) — a managed, template-based front end for this same collection. Each catalog bundle lets you download one of this collection's own sample YAML files as a starting template, edit and upload it; the portal then validates its syntax, runs a dry run (`ansible-playbook --check`), and — after approval — applies it. Completed runs appear in Execution History and failed runs can be re-run.

| Bundle | Collection module(s) | Sample file(s) |
|---|---|---|
| System Bundle | `graphiant_sites`, `graphiant_device_system` | `sample_sites.yaml`, `sample_device_system.yaml` |
| Network Bundle | `graphiant_interfaces`, `graphiant_vrrp`, `graphiant_lag_interfaces`, `graphiant_macsec` (no-vault) | `sample_interface_config.yaml`, `sample_circuit_config.yaml`, `sample_vrrp_config.yaml`, `sample_lag_interface_config.yaml`, `sample_macsec.yaml` |
| Services Bundle | `graphiant_edge_services`, `graphiant_dhcp_relay`, `graphiant_ntp` | `sample_edge_services.yaml`, `sample_dhcp_relay_config.yaml`, `sample_device_ntp.yaml` |
| Gateway Services Bundle | `graphiant_gateway_services` (no-vault) | `sample_gateway_services_config.yaml` |
| Data Exchange Local Bundle | `graphiant_public_vif` (no-vault), `graphiant_local_extranet` | `sample_public_vif_services.yaml`, `sample_local_extranet_policies.yaml` |
| Policies Bundle | `graphiant_prefix_port_list`, `graphiant_traffic_policy`, `graphiant_security_policy`, `graphiant_nat_policy`, `graphiant_data_assurance` | `sample_prefix_and_port_list.yaml`, `sample_device_traffic_policies.yaml`, `sample_device_security_policies.yaml`, `sample_device_nat_policies.yaml`, `sample_data_assurance_policies.yaml` |
| Routing Bundle | `graphiant_site_to_site_vpn` (no-vault), `graphiant_static_routes`, `graphiant_bgp` (no-vault), `graphiant_ospfv2` (no-vault) | `sample_site_to_site_vpn.yaml`, `sample_static_route.yaml`, `sample_bgp_peering.yaml`, `sample_ospfv2.yaml` |
| System Objects Bundle | `graphiant_global_config` (LAN segments, site lists, prefix sets, BGP/Graphiant filters, SNMP, syslog, IPFIX, global NTP, VPN profiles), `graphiant_sites` (attach/detach) | `sample_global_lan_segments.yaml`, `sample_global_site_lists.yaml`, `sample_global_prefix_lists.yaml`, `sample_global_bgp_filters.yaml`, `sample_global_graphiant_filters.yaml`, `sample_global_snmp_services.yaml`, `sample_global_syslog_servers.yaml`, `sample_global_ipfix_exporters.yaml`, `sample_global_ntp.yaml`, `sample_global_vpn_profiles.yaml`, `sample_site_attachments.yaml` |
| Data Exchange Bundle | `graphiant_data_exchange` (no-vault) | `de_workflows_configs/sample_data_exchange_services.yaml`, `sample_data_exchange_customers.yaml`, `sample_data_exchange_matches.yaml`, `sample_data_exchange_acceptance.yaml` |
| Device Lifecycle Bundle | `graphiant_device_lifecycle` (change_state / schedule_upgrade / rollback) | `sample_device_lifecycle.yaml` |

Two things worth knowing about this portal surface, both specific to how it's wired rather than anything in the modules themselves:
- **Device Lifecycle Bundle**: `change_state`, `schedule_upgrade`, and `rollback` are three separate upload slots that all read the same `device_lifecycle:` file shape. Upload via each operation's own Upload button, not the portal's combined drop zone — a file dropped there with no slot chosen matches every slot sharing that file shape and can fire more than one operation at once.
- **Read-only `_info` modules aren't exposed** — `graphiant_device_lifecycle_info` and every other `_info` module (`graphiant_data_exchange_info`, `graphiant_macsec_info`, etc.) are query-only and have no bundle slot; this portal surface is specifically the upload → validate → dry-run → deploy flow, not a status/reporting one. Use the CLI, or the portal's own status pages, for those.

The portal also pins this collection to one specific released commit at a time, so a module or feature that only just merged to `main` may not be available there yet — check with your Graphiant contact if a bundle looks out of date.

## Device system settings (name, region, site)

### Module: graphiant.naas.graphiant_device_system

`graphiant_device_system` sets the edge, gateway, or core system fields on `PUT /v1/devices/{id}/config` (`name`, `regionName`, `site`). **Configure-only**: `state: present` only—no deconfigure (see **Quick Start**). Missing `site` in both the portal and YAML **fails** the task and leaves other devices in the run untouched.

With `--check`, nothing is pushed; state is still read and would-be payloads are logged under `[check_mode]`. With `--diff`, pending branch edits surface as Ansible `diff` (`before` / `after`) and `details.diff_plan`.

Use `configs/sample_device_system.yaml`; optional top-level `sites` creates sites devices reference by name.

### Playbook

```bash
ansible-playbook playbooks/device_system_management.yml --tag configure -e config_file=sample_device_system.yaml --check
ansible-playbook playbooks/device_system_management.yml --tag configure -e config_file=sample_device_system.yaml --check --diff
ansible-playbook playbooks/device_system_management.yml --tag configure -e config_file=sample_device_system.yaml
ansible-playbook playbooks/device_system_management.yml --tag configure -e config_file=sample_device_system.yaml --diff
```

### Module task

Apply device system settings from a config file.

```yaml
- name: Configure device system settings from YAML
  graphiant.naas.graphiant_device_system:
    <<: *graphiant_client_params
    operation: configure
    system_config_file: "{{ config_file }}"
    detailed_logs: true
    state: present
  register: configure_result
  tags: ['configure']

- name: Display configure result (from YAML)
  ansible.builtin.debug:
    msg: |
      {{ configure_result.msg | trim }}
      configured_devices={{ configure_result.configured_devices | default([]) }}
      skipped_devices={{ configure_result.skipped_devices | default([]) }}
  when: configure_result is defined and configure_result.msg is defined
  tags: ['configure']
```

Apply device system settings from module parameters instead of a config file. 

```yaml
- name: Apply device system settings from module parameters
  graphiant.naas.graphiant_device_system:
    <<: *graphiant_client_params
    operation: configure
    device: "edge-3-sdktest"
    name: "edge-3-sdktest"
    regionName: "us-east-2 (Atlanta)"
    site:
      name: "New York-sdktest"
    detailed_logs: true
    state: present
```

## Edge services (DHCP, DNS, LLDP, LWS password)

### Module: graphiant.naas.graphiant_edge_services

`graphiant_edge_services` configures edge service on the Edge/Gateway devices using `PUT /v1/devices/{id}/config`:

- **LAN segment DHCP subnets** — pools, ranges, static leases; use `state: absent` to remove a subnet
- **LAN interface LLDP** — enable or disable per interface (LAN only)
- **Device local web server password** — from the config YAML file, Ansible Vault (`vault_devices_lws_password`), or module parameters
- **Edge DNS mode** — `DNSModeStatic`, `DNSModeCloudflare`, or `DNSModeDynamic`

Configure-only (`state: present`); core devices are rejected.

Other edge-related settings use different modules: **syslog**, **IPFIX**, and **SNMP** (and global NTP objects) via `graphiant_global_config`; **device-level NTP** via `graphiant_ntp`. Any unstructured device JSON can be pushed with `graphiant_device_config`.

**Prerequisite:** LAN segments and interfaces must exist first (e.g. `interface_management.yml --tag lan`).

With `--check`, nothing is pushed; would-be payloads are logged under `[check_mode]`. With `--diff`, pending updates appear in Ansible `diff` and `details.diff_plan`. LWS plaintext is never shown in diffs—only `localWebServerPasswordConfigured`.

Use `configs/sample_edge_services.yaml`. DHCP subnet API keys combine interface name and `ipPrefix` with a hyphen. LLDP applies to **LAN interfaces only**; the task **fails** if `lldp` references a WAN/circuit interface or an interface that does not exist on the device.

**Local web server password** — precedence: YAML `localWebServerPassword` → `vault_devices_lws_password` → module params. Load vault with `include_vars` and pass `vault_devices_lws_password` to the module ([CREDENTIAL_MANAGEMENT_GUIDE.md](CREDENTIAL_MANAGEMENT_GUIDE.md)); do not reference playbook variables in the config file (Jinja render has no playbook context). Self-contained Jinja (`{% set %}`, loops) is fine — see `configs/de_workflows_configs/`.

- **Default (no force):** password is pushed only when the device has none; if the portal already has a hash, LWS is skipped (DNS/LLDP/DHCP still apply).
- **Vault (recommended):** keys = portal hostnames (e.g. `edge-3-sdktest` in `vault_secrets.yml` and YAML).
- **`localWebServerPasswordForce: true`:** always push when a password is available; task **fails** if no password from YAML, vault, or module params. Clear force after a successful rotate—the portal stores a hash, so force re-pushes every run.

Sensitive arguments (`vault_devices_lws_password`, `localWebServerPassword`) are declared `no_log=True` in the module and masked in library logs — no additional `no_log` needed on the task itself.

#### Vault setup

Required when you configure local web server passwords via Ansible Vault (`vault_devices_lws_password` in `vault_secrets.yml`). Use the `configure` playbook tag and pass `--vault-password-file` on every run (including `--check`). For DNS, LLDP, and DHCP only—or LWS via plaintext in the config YAML or module params—vault is not required; use `configure_without_vault` instead.

```bash
cp ansible_collections/graphiant/naas/configs/vault_secrets.yml.example ansible_collections/graphiant/naas/configs/vault_secrets.yml
# Edit vault_devices_lws_password (keys = portal device hostnames), then:
export ANSIBLE_VAULT_PASSPHRASE="*************"
ansible-vault encrypt ansible_collections/graphiant/naas/configs/vault_secrets.yml --vault-password-file configs/vault-password-file.sh
```

### Playbook

Tags: `configure` (YAML + vault for LWS), `configure_without_vault` (YAML only, no vault load), `configure_params_examples`, `configure_params_lws`, `info`.

**With vault** (`configure`) — **required** for LWS passwords supplied via Ansible Vault. Loads `vault_secrets.yml`, passes `vault_devices_lws_password` to the module, and requires `--vault-password-file` (e.g. when YAML sets `localWebServerPasswordForce: true` and the password is in vault, not in the config file):

```bash
ansible-playbook playbooks/edge_services_management.yml --tags configure -e config_file=sample_edge_services.yaml --check --diff --vault-password-file configs/vault-password-file.sh
ansible-playbook playbooks/edge_services_management.yml --tags configure -e config_file=sample_edge_services.yaml --vault-password-file configs/vault-password-file.sh
```

**Without vault** (`configure_without_vault`) — use when LWS is **not** sourced from Ansible Vault. Skips vault `include_vars`; `vault_devices_lws_password` stays empty. Suitable for DNS, LLDP, and DHCP only. For LWS without vault, set `localWebServerPassword` literally in YAML or pass it as a module parameter; omit `localWebServerPasswordForce` or set it to `false` (force without YAML, vault, or module params **fails**):

```bash
ansible-playbook playbooks/edge_services_management.yml --tags configure_without_vault -e config_file=sample_edge_services.yaml --check --diff
ansible-playbook playbooks/edge_services_management.yml --tags configure_without_vault -e config_file=sample_edge_services.yaml
```

**Module-parameter examples** (`configure_params_lws` requires vault when the password comes from `vault_devices_lws_password`):

```bash
ansible-playbook playbooks/edge_services_management.yml --tags configure_params_examples
ansible-playbook playbooks/edge_services_management.yml --tags configure_params_lws -e edge_lws_device=edge-3-sdktest --vault-password-file configs/vault-password-file.sh
```

### Module task

From YAML **with vault** (`configure` tag — vault loaded by playbook):

```yaml
- name: Configure edge services from YAML
  graphiant.naas.graphiant_edge_services:
    <<: *graphiant_client_params
    operation: configure
    edge_services_config_file: "{{ config_file }}"
    vault_devices_lws_password: "{{ vault_devices_lws_password | default({}) }}"
    detailed_logs: true
    state: present
  register: configure_result
  tags: ['configure']

- name: Display configure result (from YAML)
  ansible.builtin.debug:
    msg: |
      {{ configure_result.msg | trim }}
      configured_devices={{ configure_result.configured_devices | default([]) }}
      skipped_devices={{ configure_result.skipped_devices | default([]) }}
  when: configure_result is defined and configure_result.msg is defined
  tags: ['configure']
```

From YAML **without vault** (`configure_without_vault` tag — omit `vault_devices_lws_password` or pass `{}`; LWS only via `localWebServerPassword` in the config file):

```yaml
- name: Configure edge services from YAML (no vault)
  graphiant.naas.graphiant_edge_services:
    <<: *graphiant_client_params
    operation: configure
    edge_services_config_file: "{{ config_file }}"
    detailed_logs: true
    state: present
  register: configure_result
  tags: ['configure_without_vault']
```

For a **single device**, use module parameters (camelCase API names; snake_case aliases such as `dhcp_subnets` accepted):

```yaml
- name: Apply edge services from module parameters
  graphiant.naas.graphiant_edge_services:
    <<: *graphiant_client_params
    operation: configure
    device: "edge-2-sdktest"
    dns:
      mode: DNSModeStatic
      static:
        primaryIpv4: "8.8.8.8"
        secondaryIpv4: "8.8.4.4"
    lldp:
      GigabitEthernet4/0/0: true
      GigabitEthernet8/0/0: true
    dhcpSubnets:
      - segment: lan-1-test
        interface: GigabitEthernet8/0/0
        ipPrefix: "10.2.11.0/24"
        state: present
        subnet:
          name: Edge-2-lan-1-test-DHCP
          ipGateway: "10.2.11.1"
          ipRangesV2:
            ipRange:
              - start: "10.2.11.100"
                end: "10.2.11.200"
          domainName: example.com
          domainNameServer:
            primary: "8.8.8.8"
            secondary: "8.8.4.4"
    detailed_logs: true
    state: present
```

#### DHCP subnets (`dhcpSubnets`)

Each entry targets one pool on a LAN segment. `segment` must match the device LAN segment name; `interface` and `ipPrefix` must match an existing LAN interface/subinterface and its prefix (from `interface_management.yml --tags lan`). The API key is `{interface}-{ipPrefix}`. Use `state: absent` to remove a pool.

**Mutual exclusion:** An interface supports either a DHCP subnet (server) or DHCP relay, not both. Configure fails if the target interface already has DHCP relay configured. Deconfigure the relay first (`graphiant_dhcp_relay` with `operation: deconfigure`) before adding a DHCP subnet.

**YAML** (`configs/sample_edge_services.yaml`):

```yaml
edge_services:
  - edge-1-sdktest:
      dhcpSubnets:
        - segment: lan-1-test
          interface: GigabitEthernet7/0/0
          ipPrefix: "10.1.11.0/24"
          state: present
          subnet:
            name: Edge-1-lan-1-test-DHCP
            ipGateway: "10.1.11.1"
            ipRangesV2:
              ipRange:
                - start: "10.1.11.100"
                  end: "10.1.11.200"
            domainName: example.com
            domainNameServer:
              primary: "8.8.8.8"
              secondary: "8.8.4.4"
        - segment: lan-7-test
          interface: GigabitEthernet7/0/0.18
          ipPrefix: "10.1.17.0/24"
          state: present
          subnet:
            name: Edge-1-lan-7-test-DHCP
            ipGateway: "10.1.17.1"
            ipRangesV2:
              ipRange:
                - start: "10.1.17.100"
                  end: "10.1.17.200"
  - edge-3-sdktest:
      dhcpSubnets:
        - segment: lan-7-test
          interface: GigabitEthernet8/0/0.28
          ipPrefix: "10.3.177.0/24"
          state: absent   # removes GigabitEthernet8/0/0.28-10.3.177.0/24
```

**Module params** — add a pool:

```yaml
- name: Add DHCP pool on edge-2
  graphiant.naas.graphiant_edge_services:
    <<: *graphiant_client_params
    operation: configure
    device: "edge-2-sdktest"
    dhcpSubnets:
      - segment: lan-1-test
        interface: GigabitEthernet8/0/0
        ipPrefix: "10.2.11.0/24"
        state: present
        subnet:
          name: Edge-2-lan-1-test-DHCP
          ipGateway: "10.2.11.1"
          ipRangesV2:
            ipRange:
              - start: "10.2.11.100"
                end: "10.2.11.200"
    state: present
```

**Module params** — remove a pool (`state: absent`; `subnet` not required):

```yaml
- name: Remove DHCP pool on edge-3
  graphiant.naas.graphiant_edge_services:
    <<: *graphiant_client_params
    operation: configure
    device: "edge-3-sdktest"
    dhcpSubnets:
      - segment: lan-7-test
        interface: GigabitEthernet8/0/0.28
        ipPrefix: "10.3.177.0/24"
        state: absent
    state: present
```

LWS via module params or vault (omit `localWebServerPasswordForce` for first-time set; use `true` only to rotate):

```yaml
- name: Set local web server password (single device)
  graphiant.naas.graphiant_edge_services:
    <<: *graphiant_client_params
    operation: configure
    device: "edge-3-sdktest"
    localWebServerPasswordForce: true  # remove or set false after successful rotate
    vault_devices_lws_password: "{{ vault_devices_lws_password | default({}) }}"
    state: present
```

There is no `deconfigure` operation for the module as a whole. To revert settings, use module parameters per device: set `dns.mode` to `DNSModeDynamic`, set listed `lldp` interfaces to `false`, use `dhcpSubnets` with `state: absent` for each pool, and set each `dpiApplications` map key you want removed to `state: absent` (sends `application: null`). See `tests/test.py` `_edge_services_deconfigure_module_params` and `test_deconfigure_edge_services`.

## Interface Management

**Prerequisite:** LAN segments referenced by `lan:` (on an interface or subinterface) must exist first — create them with `lan_segments_management.yml --tag configure`. Configure operations validate referenced segment names against live portal state and fail fast (listing the available segments) if one is missing.

Check mode (`--check`) and diff mode (`--diff`) are supported for all interface operations: no configuration is pushed, the payloads that would be pushed are logged with a `[check_mode]` prefix, and `--diff` shows the per-device `before`/`after` (also returned as `details.diff_plan`). Both configure and deconfigure operations are field-level idempotent — they read live device state and skip devices already in the desired state (`skipped_devices`), so `changed` is accurate. The comparison covers functional fields (lan/circuit, ipv4/ipv6 static-vs-DHCP, adminStatus, MTU, TCP MSS, loopback, circuit parameters, static routes); `description`/`alias` are compared only when you set them in the config. Preview any operation with `--check --diff`.

### Module: graphiant.naas.graphiant_interfaces

#### Configure WAN interfaces and circuits (including WAN static routes)

```bash
ansible-playbook playbooks/interface_management.yml --tag wan --check
ansible-playbook playbooks/interface_management.yml --tag wan
```

```yaml
- name: Configure WAN circuits and interfaces
  graphiant.naas.graphiant_interfaces:
    <<: *graphiant_client_params
    interface_config_file: "sample_interface_config.yaml"
    circuit_config_file: "sample_circuit_config.yaml"
    operation: "configure_wan_circuits_interfaces"
    detailed_logs: true
    state: present
  tags: ['interfaces', 'wan', 'circuits']
  register: configure_result

- name: Display WAN Interface Configuration Results
  ansible.builtin.debug:
    msg: "{{ configure_result.msg }}"
  when: configure_result is defined and configure_result.msg is defined
  tags: ['interfaces', 'wan', 'circuits']
```

#### Update circuit configuration and add WAN circuit static routes

**Prerequisite:** Configure WAN circuits/interfaces first.

```bash
ansible-playbook playbooks/circuit_management.yml --tag static_routes --check
ansible-playbook playbooks/circuit_management.yml --tag static_routes
```

```yaml
- name: Configure circuits only (Circuit configuration and static routes)
  graphiant.naas.graphiant_interfaces:
    <<: *graphiant_client_params
    interface_config_file: "sample_interface_config.yaml"
    circuit_config_file: "sample_circuit_config.yaml"
    operation: "configure_circuits"
    detailed_logs: true
    state: present
  register: configure_result
  tags: ['configure', 'static_routes']

- name: Display circuits configuration results
  ansible.builtin.debug:
    msg: "{{ configure_result.msg }}"
  when: configure_result is defined and configure_result.msg is defined
  tags: ['configure', 'static_routes']
```

#### Deconfigure WAN circuit static routes

```bash
ansible-playbook playbooks/circuit_management.yml --tag deconfigure --check
ansible-playbook playbooks/circuit_management.yml --tag deconfigure
```

```yaml
- name: Deconfigure circuits (i.e removes static routes only)
  graphiant.naas.graphiant_interfaces:
    <<: *graphiant_client_params
    interface_config_file: "sample_interface_config.yaml"
    circuit_config_file: "sample_circuit_config.yaml"
    operation: "deconfigure_circuits"
    detailed_logs: true
    state: absent
  register: deconfigure_result
  tags: ['deconfigure']

- name: Display circuits static routes deconfiguration results
  ansible.builtin.debug:
    msg: "{{ deconfigure_result.msg }}"
  when: deconfigure_result is defined and deconfigure_result.msg is defined
  tags: ['deconfigure']
```

**Note:** Circuits cannot be deleted by this operation. A circuit is removed only when its WAN interface is deconfigured (i.e. set to default LAN).

#### Deconfigure WAN interfaces

The operation `deconfigure_wan_circuits_interfaces` is a two-step process:

1. **Stage 1:** Static routes (if any) on the circuit are removed.
2. **Stage 2:** WAN interfaces are deconfigured (set to default LAN). When a WAN interface is deconfigured, the associated circuit is automatically removed.

```bash
ansible-playbook playbooks/circuit_management.yml --tag deconfigure
ansible-playbook playbooks/interface_management.yml --tag deconfigure_wan --check
ansible-playbook playbooks/interface_management.yml --tag deconfigure_wan
ansible-playbook playbooks/interface_management.yml --tag deconfigure_wan --check
```

```yaml
- name: Deconfigure WAN circuits and interfaces
  graphiant.naas.graphiant_interfaces:
    <<: *graphiant_client_params
    interface_config_file: "sample_interface_config.yaml"
    circuit_config_file: "sample_circuit_config.yaml"
    operation: "deconfigure_wan_circuits_interfaces"
    detailed_logs: true
    state: absent
  tags: ['deconfigure_wan']
  register: deconfigure_wan_result

- name: Display WAN Deconfiguration Results
  ansible.builtin.debug:
    msg: "{{ deconfigure_wan_result.msg }}"
  when: deconfigure_wan_result is defined and deconfigure_wan_result.msg is defined
  tags: ['deconfigure_wan']
```

#### Configure LAN interfaces

```bash
ansible-playbook playbooks/interface_management.yml --tag lan --check
ansible-playbook playbooks/interface_management.yml --tag lan
```

```yaml
- name: Configure LAN interfaces only
  graphiant.naas.graphiant_interfaces:
    <<: *graphiant_client_params
    interface_config_file: "sample_interface_config.yaml"
    operation: "configure_lan_interfaces"
    detailed_logs: true
    state: present
  tags: ['interfaces', 'lan']
  register: configure_result

- name: Display LAN Interface Configuration Results
  ansible.builtin.debug:
    msg: "{{ configure_result.msg }}"
  when: configure_result is defined and configure_result.msg is defined
  tags: ['interfaces', 'lan']
```

#### Deconfigure LAN interfaces

```bash
ansible-playbook playbooks/interface_management.yml --tag deconfigure_lan --check
ansible-playbook playbooks/interface_management.yml --tag deconfigure_lan
ansible-playbook playbooks/interface_management.yml --tag deconfigure_lan --check
```

```yaml
- name: Deconfigure LAN interfaces only
  graphiant.naas.graphiant_interfaces:
    <<: *graphiant_client_params
    interface_config_file: "sample_interface_config.yaml"
    operation: "deconfigure_lan_interfaces"
    detailed_logs: true
    state: absent
  tags: ['deconfigure_lan']
  register: deconfigure_lan_result

- name: Display LAN Interface Deconfiguration Results
  ansible.builtin.debug:
    msg: "{{ deconfigure_lan_result.msg }}"
  when: deconfigure_lan_result is defined and deconfigure_lan_result.msg is defined
  tags: ['deconfigure_lan']
```

#### Configure LAN and WAN interfaces together

```bash
ansible-playbook playbooks/interface_management.yml --tag configure --check
ansible-playbook playbooks/interface_management.yml --tag configure
```

```yaml
- name: Configure all interfaces (combined operation)
  graphiant.naas.graphiant_interfaces:
    <<: *graphiant_client_params
    interface_config_file: "sample_interface_config.yaml"
    circuit_config_file: "sample_circuit_config.yaml"
    operation: "configure_interfaces"
    detailed_logs: true
    state: present
  tags: ['interfaces', 'configure']
  register: configure_result

- name: Display All Interfaces Configuration Results
  ansible.builtin.debug:
    msg: "{{ configure_result.msg }}"
  when: configure_result is defined and configure_result.msg is defined
  tags: ['interfaces', 'configure']
```

#### Remove a specific interface or subinterface (per-entry `state: absent`)

Add `state: absent` to a single interface or subinterface entry to remove it inline within a configure run — all other entries in the same config file are configured normally. Both levels are idempotent: if the item is already absent (or already at the enterprise default state) the device is skipped and `changed` stays `false`. This is LAN-only — it works within `configure_interfaces` and `configure_lan_interfaces`; WAN interfaces, WAN subinterfaces, and circuits are never affected by `state: absent`, including within `configure_wan_circuits_interfaces`.

**Remove a subinterface** — only `vlan` is required alongside `state: absent`; the parent interface and all other subinterfaces are configured normally:

```yaml
# sample_interface_config.yaml (excerpt)
interfaces:
  - edge-1-sdktest:
    - name: GigabitEthernet7/0/0
      lan: lan-1-test
      ipv4: 10.1.11.1/24
      subinterfaces:
        - vlan: 18
          lan: lan-7-test        # kept — configured normally
          ipv4: 10.1.17.1/24
        - vlan: 19
          state: absent           # removed from device (sends interface: null)
```

**Remove a main interface** — only `name` is required alongside `state: absent`; a non-default LAN attachment is reset to the enterprise default LAN. Subinterfaces are left untouched — remove them individually with per-sub `state: absent`. Other interfaces in the same file are configured normally:

```yaml
# sample_interface_config.yaml (excerpt)
interfaces:
  - edge-1-sdktest:
    - name: GigabitEthernet5/0/0
      state: absent              # resets LAN attachment to enterprise default; subinterfaces untouched
    - name: GigabitEthernet7/0/0
      lan: lan-1-test            # configured normally
      ipv4: 10.1.11.1/24
```

```bash
ansible-playbook playbooks/interface_management.yml --tag configure --check --diff
ansible-playbook playbooks/interface_management.yml --tag configure
```

```yaml
- name: Configure interfaces — remove GigabitEthernet5/0/0, keep GigabitEthernet7/0/0
  graphiant.naas.graphiant_interfaces:
    <<: *graphiant_client_params
    interface_config_file: "sample_interface_config.yaml"
    operation: "configure_interfaces"
    detailed_logs: true
    state: present
  tags: ['interfaces', 'configure']
  register: configure_result
```

## Core (Backbone) Management

Check mode (`--check`) is supported for all backbone operations: no configuration is pushed, and the payloads that would be pushed are logged with a `[check_mode]` prefix so you can see exactly what would be applied.

### Module: graphiant.naas.graphiant_backbone

`graphiant_backbone` manages Graphiant Core (backbone) device configuration via `PUT /v1/devices/{id}/config` on the `core` branch (counterpart to `graphiant_interfaces` on the `edge` branch). A single `config_yaml_file` holds the full Core configuration; each operation slices the appropriate section (interfaces filtered by type / circuit prefix, site block, `vrfs.syslogTargets`, …) and pushes only that slice.

Deconfigure operations are idempotent: parent and VLAN sub-interface existence is checked via `gsdk.get_device_info` before delete payloads are built, and per-VRF `syslogTargets` are checked against `device.segments[*].syslog_targets[*].name`.

| Operation | Purpose |
|---|---|
| `configure` / `deconfigure` | Full Core push or orchestrated teardown (WAN circuits → direct-peer → core-to-core tunnels → core-to-core ifaces → syslog targets) |
| `configure_core_to_core_interfaces` / `deconfigure_core_to_core_interfaces` | Core-to-core links (`loopback`, `core_to_core_link` with optional VLAN sub-interfaces, `disabled`) |
| `configure_core_to_core_tunnel_interfaces` / `deconfigure_core_to_core_tunnel_interfaces` | Core-to-core IPsec tunnels (`core_to_core_ipsec_tunnel`) |
| `configure_wan_circuits` / `deconfigure_wan_circuits` | ISP transit interfaces (circuit prefix `isp-`, plus paired `p2mp_tunnel` entries) |
| `configure_direct_peer_interfaces` / `deconfigure_direct_peer_interfaces` | Direct-peer interfaces (circuit prefix `direct-peer-`) |
| `configure_syslog_targets` / `deconfigure_syslog_targets` | Per-VRF `syslogTargets` under `core.vrfs.<vrf>` |

Sample configs: `configs/sample_backbone_config.yaml` (full Core config covering all interface flavors + sites + syslog) and `configs/sample_backbone_direct_peer_config.yaml` (direct-peer focused).

#### Full Core configure / deconfigure (orchestrated)

```bash
ansible-playbook playbooks/backbone_management.yml --tag configure --check
ansible-playbook playbooks/backbone_management.yml --tag configure
ansible-playbook playbooks/backbone_management.yml --tag deconfigure
```

```yaml
- name: Push full Core (backbone) configuration
  graphiant.naas.graphiant_backbone:
    <<: *graphiant_client_params
    config_yaml_file: "sample_backbone_config.yaml"
    operation: "configure"
    detailed_logs: true
    state: present
  register: configure_result
  tags: ['backbone', 'configure']

- name: Deconfigure all backbone resources (orchestrated teardown)
  graphiant.naas.graphiant_backbone:
    <<: *graphiant_client_params
    config_yaml_file: "sample_backbone_config.yaml"
    operation: "deconfigure"
    detailed_logs: true
    state: absent
  register: deconfigure_result
  tags: ['backbone', 'deconfigure']
```

#### Core-to-core interfaces (loopback + core_to_core_link with optional VLANs)

```bash
ansible-playbook playbooks/backbone_management.yml --tag configure_core_to_core_interfaces
ansible-playbook playbooks/backbone_management.yml --tag deconfigure_core_to_core_interfaces
```

```yaml
- name: Configure core-to-core interfaces
  graphiant.naas.graphiant_backbone:
    <<: *graphiant_client_params
    config_yaml_file: "sample_backbone_config.yaml"
    operation: "configure_core_to_core_interfaces"
    detailed_logs: true
    state: present
  register: configure_result
  tags: ['backbone', 'configure_core_to_core_interfaces']

- name: Deconfigure core-to-core interfaces (reset to enterprise default LAN)
  graphiant.naas.graphiant_backbone:
    <<: *graphiant_client_params
    config_yaml_file: "sample_backbone_config.yaml"
    operation: "deconfigure_core_to_core_interfaces"
    detailed_logs: true
    state: absent
  tags: ['backbone', 'deconfigure_core_to_core_interfaces']
```

#### Core-to-core IPsec tunnels

```bash
ansible-playbook playbooks/backbone_management.yml --tag configure_core_to_core_tunnel_interfaces
ansible-playbook playbooks/backbone_management.yml --tag deconfigure_core_to_core_tunnel_interfaces
```

```yaml
- name: Configure core-to-core IPsec tunnel interfaces
  graphiant.naas.graphiant_backbone:
    <<: *graphiant_client_params
    config_yaml_file: "sample_backbone_config.yaml"
    operation: "configure_core_to_core_tunnel_interfaces"
    detailed_logs: true
    state: present
  tags: ['backbone', 'configure_core_to_core_tunnel_interfaces']

- name: Deconfigure core-to-core IPsec tunnel interfaces
  graphiant.naas.graphiant_backbone:
    <<: *graphiant_client_params
    config_yaml_file: "sample_backbone_config.yaml"
    operation: "deconfigure_core_to_core_tunnel_interfaces"
    detailed_logs: true
    state: absent
  tags: ['backbone', 'deconfigure_core_to_core_tunnel_interfaces']
```

The `tunnel_underlay` interface is pre-pushed into an ISP VRF before the tunnel is inserted; without this the SDK rejects the request with `interface_tunnel: provided local interface is the incorrect type or not in an ISP VRF`.

#### WAN ISP circuits

```bash
ansible-playbook playbooks/backbone_management.yml --tag configure_wan_circuits
ansible-playbook playbooks/backbone_management.yml --tag deconfigure_wan_circuits
```

```yaml
- name: Configure backbone WAN ISP circuit interfaces
  graphiant.naas.graphiant_backbone:
    <<: *graphiant_client_params
    config_yaml_file: "sample_backbone_config.yaml"
    operation: "configure_wan_circuits"
    detailed_logs: true
    state: present
  tags: ['backbone', 'configure_wan_circuits']

- name: Deconfigure backbone WAN ISP circuit interfaces
  graphiant.naas.graphiant_backbone:
    <<: *graphiant_client_params
    config_yaml_file: "sample_backbone_config.yaml"
    operation: "deconfigure_wan_circuits"
    detailed_logs: true
    state: absent
  tags: ['backbone', 'deconfigure_wan_circuits']
```

`p2mp_tunnel` interfaces paired with an ISP circuit are lifecycle-coupled to the circuit: the SDK auto-deletes the tunnel when the circuit is deconfigured, so p2mp tunnels are configured alongside the WAN circuit and never explicitly deconfigured.

#### Direct-peer interfaces

```bash
ansible-playbook playbooks/backbone_management.yml --tag configure_direct_peer_interfaces
ansible-playbook playbooks/backbone_management.yml --tag deconfigure_direct_peer_interfaces
```

```yaml
- name: Configure backbone direct-peer interfaces
  graphiant.naas.graphiant_backbone:
    <<: *graphiant_client_params
    config_yaml_file: "sample_backbone_direct_peer_config.yaml"
    operation: "configure_direct_peer_interfaces"
    detailed_logs: true
    state: present
  tags: ['backbone', 'configure_direct_peer_interfaces']

- name: Deconfigure backbone direct-peer interfaces
  graphiant.naas.graphiant_backbone:
    <<: *graphiant_client_params
    config_yaml_file: "sample_backbone_direct_peer_config.yaml"
    operation: "deconfigure_direct_peer_interfaces"
    detailed_logs: true
    state: absent
  tags: ['backbone', 'deconfigure_direct_peer_interfaces']
```

#### Per-VRF syslog targets

```bash
ansible-playbook playbooks/backbone_management.yml --tag configure_syslog_targets
ansible-playbook playbooks/backbone_management.yml --tag deconfigure_syslog_targets
```

```yaml
- name: Configure per-VRF backbone syslog targets
  graphiant.naas.graphiant_backbone:
    <<: *graphiant_client_params
    config_yaml_file: "sample_backbone_config.yaml"
    operation: "configure_syslog_targets"
    detailed_logs: true
    state: present
  tags: ['backbone', 'configure_syslog_targets']

- name: Deconfigure per-VRF backbone syslog targets
  graphiant.naas.graphiant_backbone:
    <<: *graphiant_client_params
    config_yaml_file: "sample_backbone_config.yaml"
    operation: "deconfigure_syslog_targets"
    detailed_logs: true
    state: absent
  tags: ['backbone', 'deconfigure_syslog_targets']
```

### Module: graphiant.naas.graphiant_vrrp

#### Configure VRRP on interfaces

Field-level idempotent: `configure` reads live VRRP state and pushes only the interfaces whose VRRP groups differ (a merge PUT), leaving unchanged interfaces and devices untouched (`skipped_interfaces`/`skipped_devices`) and reporting `changed: false` when everything already matches. `enable` and `deconfigure` (below) likewise check existing state and skip already-matching interfaces. Check mode (`--check`) and diff mode (`--diff`) are supported — no config is pushed in check mode, and `--diff` shows per-interface `before`/`after` (also returned in `details.diff_plan`), keyed by interface name (`GigabitEthernet8/0/0.28` for a subinterface) then `ipv4`/`ipv6`. The `configure` comparison covers `enabled`, `priority`, `virtualIp`, `preempt`, `allowInterOperability`, and `trackedInterfaces`; `description` is compared only when set in the config, and `virtualRouterId` is excluded because the device GET model does not expose it. To remove all tracked interfaces, set `trackedInterfaces: []` (or leave the key empty, `trackedInterfaces:`) — the module pushes the portal's clear sentinel (`[{}]`) to remove them; omitting the key entirely leaves any existing tracked interfaces on the device unchanged.

```bash
ansible-playbook playbooks/vrrp_interface_management.yml --tag configure --check --diff
ansible-playbook playbooks/vrrp_interface_management.yml --tag configure
```

```yaml
- name: Configure VRRP on interfaces
  graphiant.naas.graphiant_vrrp:
    <<: *graphiant_client_params
    operation: configure
    vrrp_config_file: "sample_vrrp_config.yaml"
    detailed_logs: true
    state: present
  register: configure_result
  tags: ['vrrp_interfaces', 'configure']

- name: Display VRRP Configuration Results
  ansible.builtin.debug:
    msg: "{{ configure_result.msg }}"
  when: configure_result is defined and configure_result.msg is defined
  tags: ['vrrp_interfaces', 'configure']
```

#### Disable VRRP on interfaces

Idempotent: `deconfigure` reads live VRRP state and disables only interfaces where VRRP is currently enabled, reporting `changed: false` when everything is already disabled. Check mode (`--check`) and diff mode (`--diff`) are supported — `--diff` shows the per-interface `enabled` toggle (`true` → `false`) under `edge.interfaces`, keyed by interface name then `ipv4`/`ipv6` (also returned in `details.diff_plan`).

```bash
ansible-playbook playbooks/vrrp_interface_management.yml --tag deconfigure --check --diff
ansible-playbook playbooks/vrrp_interface_management.yml --tag deconfigure
```

```yaml
- name: Deconfigure VRRP from interfaces (disable)
  graphiant.naas.graphiant_vrrp:
    <<: *graphiant_client_params
    operation: deconfigure
    vrrp_config_file: "sample_vrrp_config.yaml"
    detailed_logs: true
    state: absent
  register: deconfigure_result
  tags: ['vrrp_interfaces', 'deconfigure']

- name: Display VRRP Deconfiguration Results
  ansible.builtin.debug:
    msg: "{{ deconfigure_result.msg }}"
  when: deconfigure_result is defined and deconfigure_result.msg is defined
  tags: ['vrrp_interfaces', 'deconfigure']
```

#### Enable existing VRRP configuration on interfaces

Idempotent: `enable` only turns on VRRP that already exists (it fails if the VRRP group is not configured) and skips interfaces already enabled, reporting `changed: false` when nothing needs enabling. Check mode (`--check`) and diff mode (`--diff`) are supported — `--diff` shows the per-interface `enabled` toggle (`false` → `true`) under `edge.interfaces`, keyed by interface name then `ipv4`/`ipv6` (also returned in `details.diff_plan`).

```bash
ansible-playbook playbooks/vrrp_interface_management.yml --tag enable --check --diff
ansible-playbook playbooks/vrrp_interface_management.yml --tag enable
```

```yaml
- name: Enable existing VRRP configurations
  graphiant.naas.graphiant_vrrp:
    <<: *graphiant_client_params
    operation: enable
    vrrp_config_file: "sample_vrrp_config.yaml"
    detailed_logs: true
  register: enable_result
  tags: ['vrrp_interfaces', 'enable']

- name: Display VRRP Enable Results
  ansible.builtin.debug:
    msg: "{{ enable_result.msg }}"
  when: enable_result is defined and enable_result.msg is defined
  tags: ['vrrp_interfaces', 'enable']
```

### Module: graphiant.naas.graphiant_dhcp_relay

Configure DHCP relay (IPv4 and/or IPv6) on main interfaces and subinterfaces under `edge.interfaces.{name}.interface.ipv4.dhcp.dhcpRelay` (and the IPv6 equivalent). Payloads are built in Python (no Jinja2 template). See `configs/sample_dhcp_relay_config.yaml`.

**Prerequisite:** Configure LAN/WAN interfaces first (`interface_management.yml --tag lan` or `--tag configure`).

**YAML keys:**

| Key | Description                                                                                  |
|-----|----------------------------------------------------------------------------------------------|
| `dhcp_relay_config` | List of `{device_name: {interfaces: [...]}}` blocks                                          |
| `interfaces` | List of interface entries for the device                                                     |
| `name` | Parent interface name (e.g. `GigabitEthernet4/0/0`)                                          |
| `vlan` | Optional VLAN ID for subinterface relay; omit for main interface                             |
| `dhcpRelayIpv4` | List of IPv4 relay server addresses ` dict, or `{state: absent}` to remove                   |
| `dhcpRelayIpv6` | List of IPv6 relay server addresses (same format)                                            |
| `state` | Per-interface: `absent` removes all relay on that entry regardless of module-level operation |

**Idempotency:** Configure compares desired relay servers to live device state per interface and address family; deconfigure skips when relay is already removed for the families listed in YAML.

**Validation:** Each entry is checked against interfaces on the device (main interface or subinterface). The task fails with a clear error if `name`/`vlan` does not exist — configure LAN/WAN interfaces first.

**Mutual exclusion:** An interface supports either DHCP relay or a DHCP subnet (server), not both. Configure fails immediately if the target interface already has a DHCP subnet configured. Remove the DHCP subnet first (`graphiant_edge_services` with `state: absent`) before enabling DHCP relay on that interface.

With `--check`, nothing is pushed; would-be payloads are logged with a `[check_mode]` prefix and `changed` reflects whether an apply would be needed. With `--diff`, pending changes appear in Ansible `diff` (`before` / `after`) and `details.diff_plan` (per-device relay server lists under `edge.interfaces`).

#### Configure DHCP relay

```bash
ansible-playbook playbooks/dhcp_relay_interface_management.yml --tag configure --check
ansible-playbook playbooks/dhcp_relay_interface_management.yml --tag configure --check --diff
ansible-playbook playbooks/dhcp_relay_interface_management.yml --tag configure
```

```yaml
- name: Configure DHCP relay on interfaces
  graphiant.naas.graphiant_dhcp_relay:
    <<: *graphiant_client_params
    operation: configure
    dhcp_relay_config_file: "sample_dhcp_relay_config.yaml"
    detailed_logs: true
    state: present
  register: configure_result
  tags: ['dhcp_relay_interfaces', 'configure']

- name: Display DHCP relay configuration results
  ansible.builtin.debug:
    msg: "{{ configure_result.msg }}"
  when: configure_result is defined and configure_result.msg is defined
  tags: ['dhcp_relay_interfaces', 'configure']
```

#### Deconfigure DHCP relay

Deconfigure sets `relayServers: []` for each address family listed in the YAML entry (IPv4 and/or IPv6).

```bash
ansible-playbook playbooks/dhcp_relay_interface_management.yml --tag deconfigure --check
ansible-playbook playbooks/dhcp_relay_interface_management.yml --tag deconfigure --check --diff
ansible-playbook playbooks/dhcp_relay_interface_management.yml --tag deconfigure
```

```yaml
- name: Deconfigure DHCP relay from interfaces
  graphiant.naas.graphiant_dhcp_relay:
    <<: *graphiant_client_params
    operation: deconfigure
    dhcp_relay_config_file: "sample_dhcp_relay_config.yaml"
    detailed_logs: true
    state: absent
  register: deconfigure_result
  tags: ['dhcp_relay_interfaces', 'deconfigure']

- name: Display DHCP relay deconfiguration results
  ansible.builtin.debug:
    msg: "{{ deconfigure_result.msg }}"
  when: deconfigure_result is defined and deconfigure_result.msg is defined
  tags: ['dhcp_relay_interfaces', 'deconfigure']
```

### Module task

From YAML (configure tag — YAML drives all devices):

```yaml
- name: Configure DHCP relay on interfaces (from YAML)
  graphiant.naas.graphiant_dhcp_relay:
    <<: *graphiant_client_params
    operation: configure
    dhcp_relay_config_file: "{{ config_file }}"
    detailed_logs: true
    state: present
  register: configure_result
  tags: ['configure']

- name: Display DHCP relay configuration results
  ansible.builtin.debug:
    msg: |
      {{ configure_result.msg | trim }}
      configured_devices={{ configure_result.configured_devices | default([]) }}
      skipped_devices={{ configure_result.skipped_devices | default([]) }}
  when: configure_result is defined and configure_result.msg is defined
  tags: ['configure']
```

For a **single device, single interface**, use module parameters directly:

```yaml
- name: Configure DHCP relay on a single interface (module params)
  graphiant.naas.graphiant_dhcp_relay:
    <<: *graphiant_client_params
    operation: configure
    device: "edge-1-sdktest"
    name: "GigabitEthernet4/0/0"
    vlan: 1
    dhcpRelayIpv4:
      - 10.1.1.1
      - 10.2.1.1
    dhcpRelayIpv6:
      - 2001:10:1:1::1
    detailed_logs: true
    state: present
```

For a **single device, multiple interfaces**, use the `interfaces` list:

```yaml
- name: Configure DHCP relay on multiple interfaces (module params)
  graphiant.naas.graphiant_dhcp_relay:
    <<: *graphiant_client_params
    operation: configure
    device: "edge-1-sdktest"
    interfaces:
      - name: GigabitEthernet4/0/0
        vlan: 1
        dhcpRelayIpv4:
          - 10.1.1.1
          - 10.2.1.1
        dhcpRelayIpv6:
          - 2001:10:1:1::1
      - name: GigabitEthernet8/0/0
        dhcpRelayIpv4:
          - 10.1.11.1
          - 10.2.11.1
    detailed_logs: true
    state: present
```

For **multiple devices without a config file**, loop over a list (one interface per iteration):

```yaml
- name: Configure DHCP relay on multiple devices (loop)
  graphiant.naas.graphiant_dhcp_relay:
    <<: *graphiant_client_params
    operation: configure
    device: "{{ item.device }}"
    name: "{{ item.name }}"
    vlan: "{{ item.vlan | default(omit) }}"
    dhcpRelayIpv4: "{{ item.dhcpRelayIpv4 | default(omit) }}"
    dhcpRelayIpv6: "{{ item.dhcpRelayIpv6 | default(omit) }}"
  loop:
    - device: edge-1-sdktest
      name: GigabitEthernet4/0/0
      vlan: 1
      dhcpRelayIpv4:
        - 10.1.1.1
        - 10.2.1.1
      dhcpRelayIpv6:
        - 2001:10:1:1::1
    - device: edge-2-sdktest
      name: GigabitEthernet8/0/0
      dhcpRelayIpv4: 
        - 10.1.11.1
```

To **override one device** from a YAML file (module params take precedence for that device):

```yaml
- name: Override DHCP relay for one device from file
  graphiant.naas.graphiant_dhcp_relay:
    <<: *graphiant_client_params
    operation: configure
    dhcp_relay_config_file: "sample_dhcp_relay_config.yaml"
    device: "edge-1-sdktest"
    name: "GigabitEthernet4/0/0"
    dhcpRelayIpv4:
      - 192.168.1.1
```

To **remove relay from a specific interface** while configuring others in the same run, use `state: absent` on that interface entry. The module-level `operation: configure` still applies to all other entries.

```yaml
- name: Configure relay on most interfaces, remove from one
  graphiant.naas.graphiant_dhcp_relay:
    <<: *graphiant_client_params
    operation: configure
    device: "edge-3-sdktest"
    interfaces:
      - name: GigabitEthernet7/0/0         # configure as normal
        dhcpRelayIpv4:
          - 10.2.1.2
      - name: GigabitEthernet8/0/0
        vlan: 30
        state: absent                       # remove all relay on this subinterface
```

YAML equivalent (inside `sample_dhcp_relay_config.yaml`):

```yaml
dhcp_relay_config:
  - edge-3-sdktest:
      interfaces:
        - name: GigabitEthernet7/0/0
          dhcpRelayIpv4:
            - 10.2.1.2
        - name: GigabitEthernet8/0/0
          vlan: 30
          state: absent                     # remove all relay on this subinterface
```

To **remove only one address family** while keeping the other, use `state: absent` on the individual `dhcpRelayIpv4` or `dhcpRelayIpv6` field:

```yaml
- name: Remove IPv4 relay only, keep IPv6
  graphiant.naas.graphiant_dhcp_relay:
    <<: *graphiant_client_params
    operation: configure
    device: "edge-3-sdktest"
    interfaces:
      - name: GigabitEthernet8/0/0
        vlan: 30
        dhcpRelayIpv4:
          state: absent                     # removes IPv4 relay servers
        dhcpRelayIpv6:
          relayServers:
            - 2001:10:2:1::2               # keeps / updates IPv6
```

YAML equivalent:

```yaml
dhcp_relay_config:
  - edge-3-sdktest:
      interfaces:
        - name: GigabitEthernet8/0/0
          vlan: 30
          dhcpRelayIpv4:
            state: absent
          dhcpRelayIpv6:
            relayServers:
              - 2001:10:2:1::2
```

#### Sample YAML excerpt

Each device entry uses an `interfaces:` list. The `vlan` key is optional (omit for main interface).

```yaml
dhcp_relay_config:
  - edge-1-sdktest:
      interfaces:
        - name: GigabitEthernet4/0/0
          vlan: 1
          dhcpRelayIpv4:
            - 10.1.1.1
            - 10.2.1.1
          dhcpRelayIpv6:
            - 2001:10:1:1::1
  - edge-2-sdktest:
      interfaces:
        - name: GigabitEthernet8/0/0
          dhcpRelayIpv4:
            - 10.1.11.1
            - 10.2.11.1
```

### Module: graphiant.naas.graphiant_lag_interfaces

#### Configure LAG interfaces and subinterfaces

Field-level idempotent: `configure` reads each LAG's live state via `gsdk.get_device_info` and pushes only LAGs that are absent or drifted (a merge PUT); unchanged LAGs and devices are skipped (`skipped_lags` / `skipped_devices`) and `changed` stays `false`. The desired-vs-current comparison covers `segment` (device GET `lan`), `adminStatus`, `mtu`, `ipv4` / `ipv6` (static address vs DHCP-disabled — an omitted LAG address means `dhcpClient: false`, not DHCP on), LACP `mode` / `timer` (case-insensitive), `members`, and `subinterfaces`; it is biased toward pushing, so any field that cannot be read back from the device is treated as changed and a real change is never silently dropped. `add_lag_members` / `remove_lag_members` / `update_lacp_configs` / `delete_lag_subinterfaces` (below) likewise compare and skip no-ops.

Check mode (`--check`) and diff mode (`--diff`) are supported across all operations: `--check` pushes nothing (would-be payloads logged under `[check_mode]`), and `--diff` shows a per-device `before` / `after` keyed by LAG name (branch `edge`, also returned in `details.diff_plan`).

```bash
ansible-playbook playbooks/lag_interface_management.yml --tag configure --check --diff
ansible-playbook playbooks/lag_interface_management.yml --tag configure
```

```yaml
- name: Configure LAG interfaces (LAG + optional subinterfaces)
  graphiant.naas.graphiant_lag_interfaces:
    <<: *graphiant_client_params
    operation: configure
    lag_config_file: "sample_lag_interface_config.yaml"
    detailed_logs: true
    state: present
  register: configure_result
  tags: ['configure']

- name: Display LAG Configuration Results
  ansible.builtin.debug:
    msg: "{{ configure_result.msg }}"
  when: configure_result is defined and configure_result.msg is defined
  tags: ['configure']
```

#### Add LAG members

Idempotent: skips members already present in the LAG.

```bash
ansible-playbook playbooks/lag_interface_management.yml --tag add_lag_members --check --diff
ansible-playbook playbooks/lag_interface_management.yml --tag add_lag_members
```

```yaml
- name: Add LAG members
  graphiant.naas.graphiant_lag_interfaces:
    <<: *graphiant_client_params
    operation: add_lag_members
    lag_config_file: "sample_lag_interface_config.yaml"
    detailed_logs: true
  register: add_members_result
  tags: ['add_lag_members']

- name: Display Add LAG Members Results
  ansible.builtin.debug:
    msg: "{{ add_members_result.msg }}"
  when: add_members_result is defined and add_members_result.msg is defined
  tags: ['add_lag_members']
```

#### Remove LAG members

Idempotent: skips members already removed from the LAG.

```bash
ansible-playbook playbooks/lag_interface_management.yml --tag remove_lag_members --check --diff
ansible-playbook playbooks/lag_interface_management.yml --tag remove_lag_members
```

```yaml
- name: Remove LAG members
  graphiant.naas.graphiant_lag_interfaces:
    <<: *graphiant_client_params
    operation: remove_lag_members
    lag_config_file: "sample_lag_interface_config.yaml"
    detailed_logs: true
  register: remove_members_result
  tags: ['remove_lag_members']

- name: Display Remove LAG Members Results
  ansible.builtin.debug:
    msg: "{{ remove_members_result.msg }}"
  when: remove_members_result is defined and remove_members_result.msg is defined
  tags: ['remove_lag_members']
```

#### Update LACP configuration on LAG interfaces

Idempotent: skips if LACP mode/timer already match desired state (case-insensitive).

```bash
ansible-playbook playbooks/lag_interface_management.yml --tag update_lacp_configs --check --diff
ansible-playbook playbooks/lag_interface_management.yml --tag update_lacp_configs
```

```yaml
- name: Update LACP settings (mode/timer)
  graphiant.naas.graphiant_lag_interfaces:
    <<: *graphiant_client_params
    operation: update_lacp_configs
    lag_config_file: "sample_lag_interface_config.yaml"
    detailed_logs: true
  register: update_lacp_result
  tags: ['update_lacp_configs']

- name: Display Update LACP Results
  ansible.builtin.debug:
    msg: "{{ update_lacp_result.msg }}"
  when: update_lacp_result is defined and update_lacp_result.msg is defined
  tags: ['update_lacp_configs']
```

#### Delete LAG subinterfaces

Idempotent: skips if LAG or subinterface does not exist.

```bash
ansible-playbook playbooks/lag_interface_management.yml --tag delete_lag_subinterfaces --check --diff
ansible-playbook playbooks/lag_interface_management.yml --tag delete_lag_subinterfaces
```

```yaml
- name: Delete LAG subinterfaces (VLANs)
  graphiant.naas.graphiant_lag_interfaces:
    <<: *graphiant_client_params
    operation: delete_lag_subinterfaces
    lag_config_file: "sample_lag_interface_config.yaml"
    detailed_logs: true
  register: delete_subif_result
  tags: ['delete_lag_subinterfaces']

- name: Display Delete LAG Subinterfaces Results
  ansible.builtin.debug:
    msg: "{{ delete_subif_result.msg }}"
  when: delete_subif_result is defined and delete_subif_result.msg is defined
  tags: ['delete_lag_subinterfaces']
```

#### Deconfigure LAG interfaces (delete subinterfaces, then delete LAG)

Idempotent: skips LAGs that don't exist. `--diff` shows the whole LAG being removed (`interface: present` -> `null`) keyed by LAG name.

```bash
ansible-playbook playbooks/lag_interface_management.yml --tag deconfigure --check --diff
ansible-playbook playbooks/lag_interface_management.yml --tag deconfigure
```

```yaml
- name: Deconfigure LAG interfaces (delete subinterfaces + delete LAG)
  graphiant.naas.graphiant_lag_interfaces:
    <<: *graphiant_client_params
    operation: deconfigure
    lag_config_file: "sample_lag_interface_config.yaml"
    detailed_logs: true
    state: absent
  register: deconfigure_result
  tags: ['deconfigure']

- name: Display LAG Deconfiguration Results
  ansible.builtin.debug:
    msg: "{{ deconfigure_result.msg }}"
  when: deconfigure_result is defined and deconfigure_result.msg is defined
  tags: ['deconfigure']
```

## MACsec (802.1AE)

### Module: graphiant.naas.graphiant_macsec

`graphiant_macsec` configures interface MACsec on Edge/Gateway devices using `PUT /v1/devices/{id}/config`:

- **Ethernet or LAG main interfaces** — `edge.interfaces.{name}.interface.macsec.macsec` or `edge.lagInterfaces.{name}.interface.macsec.macsec` (not subinterfaces)
- **Enable/disable**, encryption enforcement mode, key server priority
- **Pre-shared keys (PSK)** — up to 3 per interface; rotate with `state: absent` on a key entry (at least one must remain when enabled)
- **SAK profile** — replay protection window and rekey interval

Configure-only (`state: present` at module level). Requires a **software image with MACsec support** on the target device.

**Prerequisites:** main LAN interfaces must exist (`interface_management.yml --tags lan`). For MACsec on a LAG, configure the LAG first (`lag_interface_management.yml --tags configure`).

**CAK (recommended):** omit `cak` from YAML; set `ckn` on each key and pass `vault_devices_macsec_psk` (device → interface → ckn → cak) via Ansible Vault. Plaintext `cak` in YAML or module params is for dev/local only. Diffs redact CAK and show `cakConfigured` booleans. Sensitive arguments (`vault_devices_macsec_psk`) are declared `no_log=True` in the module and masked in library logs.

Partial updates merge with portal state (disable with `enabled: false`, priority-only, PSK rotation, SAK-only). With `--check`, nothing is pushed; use `--diff` for `details.diff_plan` and Ansible `diff`.

Use `configs/sample_macsec.yaml` (top-level `macsec` list, same pattern as `edge_services`).

Query operational status with `graphiant_macsec_info` (`GET /v2/monitoring/macsec/{device_id}/status`).

#### Vault setup

Required when CAK is supplied via Ansible Vault (`vault_devices_macsec_psk` in `vault_secrets.yml`). Use the `configure` tag and pass `--vault-password-file` on every run (including `--check`). For dev-only plaintext `cak` in the config YAML, use `configure_without_vault` instead.

```bash
cp ansible_collections/graphiant/naas/configs/vault_secrets.yml.example ansible_collections/graphiant/naas/configs/vault_secrets.yml
# Edit vault_devices_macsec_psk (device → interface → ckn → cak), then:
export ANSIBLE_VAULT_PASSPHRASE="*************"
ansible-vault encrypt ansible_collections/graphiant/naas/configs/vault_secrets.yml --vault-password-file configs/vault-password-file.sh
```

### Playbook

Tags: `configure` (YAML + vault for CAK), `configure_without_vault` (YAML only, no vault load), `configure_params_examples`, `status`, `info`.

**With vault** (`configure`):

```bash
ansible-playbook playbooks/macsec_management.yml --tags configure -e config_file=sample_macsec.yaml --check --diff --vault-password-file configs/vault-password-file.sh
ansible-playbook playbooks/macsec_management.yml --tags configure -e config_file=sample_macsec.yaml --vault-password-file configs/vault-password-file.sh
```

**Without vault** (`configure_without_vault`) — only when each key has plaintext `cak` in the config YAML (dev/local):

```bash
ansible-playbook playbooks/macsec_management.yml --tags configure_without_vault -e config_file=sample_macsec.yaml --check --diff
ansible-playbook playbooks/macsec_management.yml --tags configure_without_vault -e config_file=sample_macsec.yaml
```

**Module-parameter examples** and **monitoring status**:

```bash
ansible-playbook playbooks/macsec_management.yml --tags configure_params_examples --vault-password-file configs/vault-password-file.sh
ansible-playbook playbooks/macsec_management.yml --tags status -e macsec_device=edge-1-sdktest
```

### Module task

From YAML **with vault**:

```yaml
- name: Load vault secrets for MACsec
  ansible.builtin.include_vars:
    file: vault_secrets.yml
  no_log: true

- name: Configure MACsec from YAML
  graphiant.naas.graphiant_macsec:
    <<: *graphiant_client_params
    operation: configure
    macsec_config_file: "{{ config_file }}"
    vault_devices_macsec_psk: "{{ vault_devices_macsec_psk | default({}) }}"
    detailed_logs: true
    state: present
  register: configure_result

- name: Display configure result
  ansible.builtin.debug:
    msg: |
      {{ configure_result.msg | trim }}
      configured_devices={{ configure_result.configured_devices | default([]) }}
      skipped_devices={{ configure_result.skipped_devices | default([]) }}
  when: configure_result is defined and configure_result.msg is defined
```

**Single device** via module parameters (LAG example):

```yaml
- name: Enable MACsec on LAG1
  graphiant.naas.graphiant_macsec:
    <<: *graphiant_client_params
    operation: configure
    device: "edge-1-sdktest"
    vault_devices_macsec_psk: "{{ vault_devices_macsec_psk | default({}) }}"
    interfaces:
      LAG1:
        enabled: true
        encryptionEnforcementMode: MACSEC_ENFORCEMENT_MODE_MUST_ENCRYPT
        keyServerPriority: 200
        presharedKeys:
          - nickname: macsec-key-1
            startTime: "2029-12-11 11:12:13"
            ckn: "853c6a4eb4f21c58a5bfeb9600dd26e8e045ded866b02a45f5f52cebadcd5956"
            cipherSuite: AES_256_CMAC
            useXpnForCipherSuite: true
        sakConfiguration:
          replayProtectionWindowSize: 64
          rekeyInterval: 3600
    state: present
```

**Disable**, **rotate keys**, and **SAK-only** updates:

```yaml
- name: Disable MACsec on an interface
  graphiant.naas.graphiant_macsec:
    <<: *graphiant_client_params
    operation: configure
    device: "edge-1-sdktest"
    interfaces:
      LAG1:
        enabled: false
    state: present

- name: Rotate MACsec keys (remove key1, keep key2)
  graphiant.naas.graphiant_macsec:
    <<: *graphiant_client_params
    operation: configure
    device: "edge-1-sdktest"
    vault_devices_macsec_psk: "{{ vault_devices_macsec_psk | default({}) }}"
    interfaces:
      GigabitEthernet7/0/0:
        presharedKeys:
          - nickname: key1
            state: absent
    state: present

- name: Update SAK replay window only
  graphiant.naas.graphiant_macsec:
    <<: *graphiant_client_params
    operation: configure
    device: "edge-1-sdktest"
    interfaces:
      LAG1:
        sakConfiguration:
          replayProtectionWindowSize: 62
    state: present
```

There is no module-level `deconfigure` or `state: absent`. To turn off MACsec, set `enabled: false` on the interface. To remove a PSK, use `state: absent` on that key entry (see `tests/test.py` MACsec tests).

**PSK rotation:** the API does not allow updating an existing nickname in place (same behavior as the portal UI). Add a new `presharedKeys` entry with a **unique nickname**, then delete the old key with `state: absent`. Listing an unchanged existing key in YAML is idempotent and does not re-push CAK. SAK-only or `enabled` changes push without touching existing PSKs. CAK is omitted from Ansible `--diff` output (`cakConfigured` is shown instead).

### Module: graphiant.naas.graphiant_macsec_info

Read-only monitoring status per interface (`MACSEC_STATUS_SECURE`, `MACSEC_STATUS_UNSECURE`).

```yaml
- name: Get MACsec status for all interfaces
  graphiant.naas.graphiant_macsec_info:
    <<: *graphiant_client_params
    device: "edge-1-sdktest"
    detailed_logs: true
  register: macsec_status

- name: Display MACsec statuses
  ansible.builtin.debug:
    var: macsec_status.macsec_statuses

- name: Get MACsec status for one interface
  graphiant.naas.graphiant_macsec_info:
    <<: *graphiant_client_params
    device: "edge-1-sdktest"
    interface: LAG1
  register: lag_macsec_status
```

## Prefix and Port Lists

### Module: graphiant.naas.graphiant_prefix_port_list

`graphiant_prefix_port_list` manages device-level prefix and port lists via `PUT /v1/devices/{id}/config`:

- **Prefix lists** — `edge.trafficPolicy.networkLists` (named CIDR collections)
- **Port lists** — `edge.trafficPolicy.portLists` (named port number collections)

Create operations compare intended lists to live device state and skip the push when already matched. Delete operations remove only the list names listed in the YAML for each device. Check mode (`--check`) and diff mode (`--diff`) are supported — use `--check --diff` to preview `details.diff_plan` and Ansible `diff`.

Use `configs/sample_prefix_and_port_list.yaml`. Top-level keys are `networkLists` and `portLists` (each a list of device entries). Under each device name, list entries use `name`, `networks` or `ports`, and optional `state: absent` on create operations to delete a single list (`list: null`) without removing other entries in the same file.

**Prerequisite for:** traffic policy and security policy rules that reference custom applications often depend on edge services (DPI); prefix/port lists are used directly in policy match criteria and edge services where network/port list objects are required. Configure prefix/port lists before traffic or security policy when your design references those names.

### Playbook

Playbook file: `playbooks/prefix_port_list_mangement.yml` (note spelling).

Tags: `create_prefix_port_lists`, `delete_prefix_port_lists`, `create_prefix_lists`, `delete_prefix_lists`, `create_port_lists`, `delete_port_lists`.

```bash
# Create prefix and port lists (dry run, then apply)
ansible-playbook playbooks/prefix_port_list_mangement.yml --tags create_prefix_port_lists --check
ansible-playbook playbooks/prefix_port_list_mangement.yml --tags create_prefix_port_lists --check --diff
ansible-playbook playbooks/prefix_port_list_mangement.yml --tags create_prefix_port_lists

# Delete prefix and port lists listed in the YAML
ansible-playbook playbooks/prefix_port_list_mangement.yml --tags delete_prefix_port_lists --check
ansible-playbook playbooks/prefix_port_list_mangement.yml --tags delete_prefix_port_lists

# Prefix lists or port lists only
ansible-playbook playbooks/prefix_port_list_mangement.yml --tags create_prefix_lists
ansible-playbook playbooks/prefix_port_list_mangement.yml --tags delete_prefix_lists
ansible-playbook playbooks/prefix_port_list_mangement.yml --tags create_port_lists
ansible-playbook playbooks/prefix_port_list_mangement.yml --tags delete_port_lists
```

### Module task

**Create prefix and port lists:**

```yaml
- name: Create prefix and port lists
  graphiant.naas.graphiant_prefix_port_list:
    <<: *graphiant_client_params
    operation: create_prefix_port_lists
    prefix_port_list_config_file: "sample_prefix_and_port_list.yaml"
    detailed_logs: true
    state: present
  register: create_result
  tags: ['create_prefix_port_lists']

- name: Display create result
  ansible.builtin.debug:
    msg: |
      {{ create_result.msg | trim }}
      configured_devices={{ create_result.configured_devices | default([]) }}
      skipped_devices={{ create_result.skipped_devices | default([]) }}
  when: create_result is defined and create_result.msg is defined
  tags: ['create_prefix_port_lists']
```

**Delete prefix and port lists** (removes every list name listed under each device in the YAML):

```yaml
- name: Delete prefix and port lists
  graphiant.naas.graphiant_prefix_port_list:
    <<: *graphiant_client_params
    operation: delete_prefix_port_lists
    prefix_port_list_config_file: "sample_prefix_and_port_list.yaml"
    detailed_logs: true
    state: absent
  register: delete_result
  tags: ['delete_prefix_port_lists']

- name: Display delete result
  ansible.builtin.debug:
    msg: |
      {{ delete_result.msg | trim }}
      configured_devices={{ delete_result.configured_devices | default([]) }}
      skipped_devices={{ delete_result.skipped_devices | default([]) }}
  when: delete_result is defined and delete_result.msg is defined
  tags: ['delete_prefix_port_lists']
```

**Create or delete prefix lists only** (`create_prefix_lists` / `delete_prefix_lists`) or **port lists only** (`create_port_lists` / `delete_port_lists`) — same YAML file; set `operation` accordingly and omit the other list type from the payload.

### Config YAML (`configs/sample_prefix_and_port_list.yaml`)

```yaml
networkLists:
  - edge-1-sdktest:
    - name: graphiant_dia_prefix
      networks:
        - 1.1.1.1/32
        - 8.8.8.8/32
    - name: testing_prefix_list
      networks:
        - 10.1.1.0/24
        - 10.1.2.0/24
      state: absent          # on create_*: delete this list only (list: null)

portLists:
  - edge-1-sdktest:
    - name: web_ports
      ports:
        - 80
        - 443
    - name: testing_port_list
      ports:
        - 123
```

**Per-list deletion on create** (under `create_*` operations; default is present):

```yaml
- name: old_prefix_list
  networks:
    - 10.0.0.0/8
  state: absent
```

**Operations:**

| Operation | Description |
|-----------|-------------|
| `create_prefix_port_lists` | Create or update both prefix and port lists in the YAML |
| `delete_prefix_port_lists` | Delete all prefix and port list names listed per device |
| `create_prefix_lists` | Create or update prefix lists only (`networkLists`) |
| `delete_prefix_lists` | Delete listed prefix lists only |
| `create_port_lists` | Create or update port lists only (`portLists`) |
| `delete_port_lists` | Delete listed port lists only |

When `operation` is omitted, `state: present` maps to `create_prefix_port_lists` and `state: absent` maps to `delete_prefix_port_lists`.

## Traffic Policies

### Module: graphiant.naas.graphiant_traffic_policy

`graphiant_traffic_policy` manages device-level traffic policy rulesets and LAN segment attachments via `PUT /v1/devices/{id}/config` (`edge.trafficPolicy.trafficRulesets` and `edge.segments.<segment>.trafficRuleset`).

- **Traffic rulesets** — named collections of rules with sequence numbers, match criteria (application, network/L4, DSCP), SLA class, and egress action (overlay, DIA, or IPsec circuit selection)
- **LAN segment attachments** — map each segment name to a ruleset reference under `segments` in the YAML
- **Rule shorthand** — match fields (`applicationBuiltin`, `ipProtocol`, `destinationNetwork`, and so on) may be listed at rule top level; the manager normalizes them to API shape on push
- **Per-rule action** — optional `remarkCodePoint`, `primaryCircuitLabel`, and `backupCircuitLabel` (required for `dia` / `ipsec` egress when circuit labels apply)

Configure-only operations require LAN segments to be attached separately (or use the `configure` tag, which runs both steps). Check mode (`--check`) and diff mode (`--diff`) are supported — the module reads live device state, skips writes in check mode, and sets `changed` from whether an apply would update at least one device. Use `--check --diff` to preview `details.diff_plan` and Ansible `diff`. Ruleset diffs list only changed rules under `rules` (plus `_meta` when ruleset metadata changes); segment attach/detach diffs show per-segment ruleset references.

Use `configs/sample_device_traffic_policies.yaml`. Top-level key is `trafficPolicyObject` (list of devices). Each device entry contains `trafficRulesets` (list of rulesets) and `segments` (map of segment name to ruleset name).

**Prerequisites:** Configure prefix/port lists (`graphiant_prefix_port_list`) and edge services (DPI applications) before rules that reference `applicationCustom`. WAN circuits must exist before rules with `egress: dia` or `egress: ipsec` and circuit labels. Integration tests in `tests/test.py` run `test_configure_prefix_and_port_list` and `test_configure_edge_services` before traffic policy tests.

### Playbook

Tags: `configure` (configure rulesets + attach to LAN segments), `deconfigure` (detach from segments + delete rulesets), `attach_to_lan_segments`, `detach_from_lan_segments`.

```bash
# Configure (dry run, then apply)
ansible-playbook playbooks/traffic_policies_management.yml --tags configure --check
ansible-playbook playbooks/traffic_policies_management.yml --tags configure --check --diff
ansible-playbook playbooks/traffic_policies_management.yml --tags configure

# Deconfigure (dry run, then apply)
ansible-playbook playbooks/traffic_policies_management.yml --tags deconfigure --check
ansible-playbook playbooks/traffic_policies_management.yml --tags deconfigure --check --diff
ansible-playbook playbooks/traffic_policies_management.yml --tags deconfigure

# Attach / detach LAN segments only
ansible-playbook playbooks/traffic_policies_management.yml --tags attach_to_lan_segments
ansible-playbook playbooks/traffic_policies_management.yml --tags detach_from_lan_segments
```

### Module task

**Configure rulesets** (`configure` tag — runs configure then attach_to_lan_segments):

```yaml
- name: Configure device-level traffic policy rulesets
  graphiant.naas.graphiant_traffic_policy:
    <<: *graphiant_client_params
    operation: configure
    traffic_policy_config_file: "sample_device_traffic_policies.yaml"
    detailed_logs: true
    state: present
  register: configure_result
  tags: ['configure']

- name: Display configure result
  ansible.builtin.debug:
    msg: |
      {{ configure_result.msg | trim }}
      configured_devices={{ configure_result.configured_devices | default([]) }}
      skipped_devices={{ configure_result.skipped_devices | default([]) }}
  when: configure_result is defined and configure_result.msg is defined
  tags: ['configure']
```

**Attach rulesets to LAN segments** (run after `configure`, or standalone to update segment assignments):

```yaml
- name: Attach traffic ruleset to LAN segments
  graphiant.naas.graphiant_traffic_policy:
    <<: *graphiant_client_params
    operation: attach_to_lan_segments
    traffic_policy_config_file: "sample_device_traffic_policies.yaml"
    detailed_logs: true
  register: attach_result
  tags: ['configure', 'attach_to_lan_segments']

- name: Display attach-to-segments result
  ansible.builtin.debug:
    msg: |
      {{ attach_result.msg | trim }}
      configured_devices={{ attach_result.configured_devices | default([]) }}
      skipped_devices={{ attach_result.skipped_devices | default([]) }}
  when: attach_result is defined and attach_result.msg is defined
  tags: ['configure', 'attach_to_lan_segments']
```

**Detach rulesets from LAN segments** (run before `deconfigure` to clear segment references first):

```yaml
- name: Detach traffic ruleset from LAN segments
  graphiant.naas.graphiant_traffic_policy:
    <<: *graphiant_client_params
    operation: detach_from_lan_segments
    traffic_policy_config_file: "sample_device_traffic_policies.yaml"
    detailed_logs: true
  register: detach_result
  tags: ['deconfigure', 'detach_from_lan_segments']

- name: Display detach-from-segments result
  ansible.builtin.debug:
    msg: |
      {{ detach_result.msg | trim }}
      configured_devices={{ detach_result.configured_devices | default([]) }}
      skipped_devices={{ detach_result.skipped_devices | default([]) }}
  when: detach_result is defined and detach_result.msg is defined
  tags: ['deconfigure', 'detach_from_lan_segments']
```

**Deconfigure rulesets** (run after `detach_from_lan_segments` — removes rulesets listed in the YAML):

```yaml
- name: Deconfigure device-level traffic policy rulesets
  graphiant.naas.graphiant_traffic_policy:
    <<: *graphiant_client_params
    operation: deconfigure
    traffic_policy_config_file: "sample_device_traffic_policies.yaml"
    detailed_logs: true
    state: absent
  register: deconfigure_result
  tags: ['deconfigure']

- name: Display deconfigure result
  ansible.builtin.debug:
    msg: |
      {{ deconfigure_result.msg | trim }}
      configured_devices={{ deconfigure_result.configured_devices | default([]) }}
      skipped_devices={{ deconfigure_result.skipped_devices | default([]) }}
  when: deconfigure_result is defined and deconfigure_result.msg is defined
  tags: ['deconfigure']
```

### Config YAML (`configs/sample_device_traffic_policies.yaml`)

```yaml
trafficPolicyObject:
  - edge-1-sdktest:
      trafficRulesets:
        - name: Edge-1-Traffic-Policy
          description: Application and network steering
          rules:
            - seq: 1
              applicationBuiltin: Office 365
              logging: true
              slaClass: Gold                    # Default | Bronze | Silver | Gold
              egress: overlay                   # overlay | dia | ipsec

            - seq: 200
              ipProtocol: udp                   # any | icmp | igmp | tcp | udp | esp | ah
              destinationPort: 53
              destinationNetwork: 0.0.0.0/0
              logging: true
              slaClass: Silver
              egress: dia
              primaryCircuitLabel: internet_dia_2   # required for dia egress

            - seq: 300
              applicationCustom: graphiant_dia_ping   # requires DPI app from edge_services
              logging: true
              slaClass: Gold
              egress: ipsec
              primaryCircuitLabel:
                ipsecLabel: ipsec_label_1
              backupCircuitLabel:
                ipsecLabel: ipsec_label_2

        - name: Edge-2-Traffic-Policy
          description: Catch-all and remark example
          rules:
            - seq: 2000
              sourceNetwork: 10.10.10.0/24
              destinationNetwork: 20.20.20.0/24
              dscpCodePoint: 1                      # match DSCP 0-63
              logging: true
              slaClass: Default
              remarkCodePoint: 3                    # remark DSCP 0-63
              egress: dia
              primaryCircuitLabel: internet_dia_2

      segments:
        lan-1-test: Edge-2-Traffic-Policy          # segment name -> ruleset name
```

**Per-object deletion** (under `configure`; `state: absent` targets individual objects):

```yaml
# Delete one ruleset by name
- name: My-Ruleset
  state: absent

# Delete one rule by seq (only seq required)
- seq: 500
  state: absent
```

**Required rule fields:**

| Field | Description |
|-------|-------------|
| `seq` | Rule sequence number (unique within the ruleset) |
| `logging` | `true` or `false` |
| `slaClass` | `Default`, `Bronze`, `Silver`, or `Gold` |
| `egress` | `overlay`, `dia`, or `ipsec` |

**Optional match fields** (rule shorthand — may appear at rule top level):

| Key | Description |
|-----|-------------|
| `applicationBuiltin` | Portal built-in application name |
| `applicationCustom` | Custom DPI application name (configure via `graphiant_edge_services` first) |
| `ipProtocol` | `any`, `icmp`, `igmp`, `tcp`, `udp`, `esp`, `ah` |
| `sourceNetwork` / `destinationNetwork` | CIDR string |
| `sourcePort` / `destinationPort` | Port number 1–65535 (meaningful for `tcp` / `udp`) |
| `dscpCodePoint` | DSCP match value 0–63 |
| `icmpType` | ICMP type when `ipProtocol` is `icmp` (see sample YAML comments for values) |

**Optional action / egress fields:**

| Key | Description |
|-----|-------------|
| `primaryCircuitLabel` | DIA circuit label string, or `{ipsecLabel: ...}` for IPsec |
| `backupCircuitLabel` | Optional backup circuit (same shapes as primary) |
| `remarkCodePoint` | DSCP remark value 0–63 |

For `egress: overlay`, circuit labels are usually omitted. For `egress: dia`, set `primaryCircuitLabel` to an existing WAN circuit label. For `egress: ipsec`, use `ipsecLabel` objects under the circuit label fields.

**Check and diff mode**

With `--check`, nothing is pushed; the module reads live device state and sets `changed` from whether an apply would update at least one device. Would-be payloads are logged with a `[check_mode]` prefix when `detailed_logs: true`.

With `--diff`, pending changes appear in Ansible `diff` (`before` / `after`) and `details.diff_plan`. Each `diff_plan` entry includes `device`, `branch`, and normalized snapshots:

| Branch | Diff shape |
|--------|------------|
| `edge.trafficPolicy.trafficRulesets` | Per ruleset: changed rules only under `rules.<seq>`; metadata under `_meta` |
| `edge.segments` | Per segment: `ruleset` reference before and after |

Example `details.diff_plan` entry for a single rule update:

```yaml
- device: edge-1-sdktest
  branch: edge.trafficPolicy.trafficRulesets
  before:
    trafficRulesets:
      Edge-1-Traffic-Policy:
        rules:
          "200":
            seq: 200
            action:
              primaryCircuitLabel:
                label: internet_dia_1
  after:
    trafficRulesets:
      Edge-1-Traffic-Policy:
        rules:
          "200":
            seq: 200
            action:
              primaryCircuitLabel:
                label: internet_dia_2
```

Unchanged rules are omitted from the diff. Rule deletions show the existing rule in `before` and `null` in `after` for that sequence key.

## Security Policies

### Module: graphiant.naas.graphiant_security_policy

`graphiant_security_policy` manages device-level security policy rulesets and zone pair attachments via `PUT /v1/devices/{id}/config` (`edge.trafficPolicy.securityRulesets` and `edge.trafficPolicy.zones`).

- **Security rulesets** — named collections of rules with sequence numbers, actions (`accept`, `reject`, `inspect`, `drop`), and match criteria (application, network/L4, content filter, domain list)
- **Zone pair attachments** — directional pairs (fromZone → toZone) that reference a named ruleset; optional `tcpProtection` flag per pair
- **Meter rates** — per-rule uplink/downlink policing rates (`uplinkPolicerRate`, `uplinkBurstRate`, `downlinkPolicerRate`, `downlinkBurstRate`)
- **Implicit rule action** — `implicitRuleAction` on the ruleset controls the default action for unmatched traffic (`accept` or `reject`)

Configure-only operations require zone pairs to be attached separately (or use the `configure` tag which runs both steps). Check mode (`--check`) and diff mode (`--diff`) are supported — the module reads live device state, skips writes in check mode, and sets `changed` from whether an apply would update at least one device. Use `--check --diff` to preview `details.diff_plan` and Ansible `diff`. Ruleset diffs list only changed rules under `rules` (plus `_meta` when ruleset metadata changes); zone pair attach/detach diffs show `ruleset` and `tcpProtection` per pair.

**Match type constraint:** Each rule uses one primary match type — application **or** network/L4, not both. Combining `applicationBuiltin` / `applicationCustom` with `ipProtocol`, `sourceNetwork`, `destinationNetwork`, or ports in the same rule is rejected at validation. You also cannot switch match type on an existing rule; delete it (`state: absent`) and add a new rule with the desired match type.

Use `configs/sample_device_security_policies.yaml`. Top-level key is `SecurityPolicyObject` (list of devices). Each device entry contains `securityRulesets` (list of rulesets) and `zones` (list of zone pairs).

**Prerequisites:** Configure prefix/port lists (`graphiant_prefix_port_list`) and edge services (DPI applications) before rules that reference `applicationCustom`. Integration tests in `tests/test.py` run `test_configure_prefix_and_port_list` and `test_configure_edge_services` before security policy tests.

### Playbook

Tags: `configure` (configure rulesets + attach zone pairs), `deconfigure` (detach zone pairs + delete rulesets), `attach_to_zone_pairs`, `detach_from_zone_pairs`.

```bash
# Configure (dry run, then apply)
ansible-playbook playbooks/security_policies_management.yml --tags configure --check
ansible-playbook playbooks/security_policies_management.yml --tags configure --check --diff
ansible-playbook playbooks/security_policies_management.yml --tags configure

# Deconfigure (dry run, then apply)
ansible-playbook playbooks/security_policies_management.yml --tags deconfigure --check
ansible-playbook playbooks/security_policies_management.yml --tags deconfigure --check --diff
ansible-playbook playbooks/security_policies_management.yml --tags deconfigure

# Attach / detach zone pairs only
ansible-playbook playbooks/security_policies_management.yml --tags attach_to_zone_pairs
ansible-playbook playbooks/security_policies_management.yml --tags detach_from_zone_pairs
```

### Module task

**Configure rulesets** (`configure` tag — runs configure then attach_to_zone_pairs):

```yaml
- name: Configure device-level security policy rulesets
  graphiant.naas.graphiant_security_policy:
    <<: *graphiant_client_params
    operation: configure
    security_policy_config_file: "sample_device_security_policies.yaml"
    detailed_logs: true
    state: present
  register: configure_result
  tags: ['configure']

- name: Display configure result
  ansible.builtin.debug:
    msg: |
      {{ configure_result.msg | trim }}
      configured_devices={{ configure_result.configured_devices | default([]) }}
      skipped_devices={{ configure_result.skipped_devices | default([]) }}
  when: configure_result is defined and configure_result.msg is defined
  tags: ['configure']
```

**Attach rulesets to zone pairs** (run after `configure`, or standalone to update zone assignments):

```yaml
- name: Attach security ruleset to zone pairs
  graphiant.naas.graphiant_security_policy:
    <<: *graphiant_client_params
    operation: attach_to_zone_pairs
    security_policy_config_file: "sample_device_security_policies.yaml"
    detailed_logs: true
  register: attach_result
  tags: ['configure', 'attach_to_zone_pairs']

- name: Display attach-to-zone-pairs result
  ansible.builtin.debug:
    msg: |
      {{ attach_result.msg | trim }}
      configured_devices={{ attach_result.configured_devices | default([]) }}
      skipped_devices={{ attach_result.skipped_devices | default([]) }}
  when: attach_result is defined and attach_result.msg is defined
  tags: ['configure', 'attach_to_zone_pairs']
```

**Detach rulesets from zone pairs** (run before `deconfigure` to clear zone references first):

```yaml
- name: Detach security ruleset from zone pairs
  graphiant.naas.graphiant_security_policy:
    <<: *graphiant_client_params
    operation: detach_from_zone_pairs
    security_policy_config_file: "sample_device_security_policies.yaml"
    detailed_logs: true
  register: detach_result
  tags: ['deconfigure', 'detach_from_zone_pairs']

- name: Display detach-from-zone-pairs result
  ansible.builtin.debug:
    msg: |
      {{ detach_result.msg | trim }}
      configured_devices={{ detach_result.configured_devices | default([]) }}
      skipped_devices={{ detach_result.skipped_devices | default([]) }}
  when: detach_result is defined and detach_result.msg is defined
  tags: ['deconfigure', 'detach_from_zone_pairs']
```

**Deconfigure rulesets** (run after `detach_from_zone_pairs` — removes rulesets listed in the YAML):

```yaml
- name: Deconfigure device-level security policy rulesets
  graphiant.naas.graphiant_security_policy:
    <<: *graphiant_client_params
    operation: deconfigure
    security_policy_config_file: "sample_device_security_policies.yaml"
    detailed_logs: true
    state: absent
  register: deconfigure_result
  tags: ['deconfigure']

- name: Display deconfigure result
  ansible.builtin.debug:
    msg: |
      {{ deconfigure_result.msg | trim }}
      configured_devices={{ deconfigure_result.configured_devices | default([]) }}
      skipped_devices={{ deconfigure_result.skipped_devices | default([]) }}
  when: deconfigure_result is defined and deconfigure_result.msg is defined
  tags: ['deconfigure']
```

**Check and diff mode**

With `--check`, nothing is pushed; the module reads live device state and sets `changed` from whether an apply would update at least one device. Would-be payloads are logged with a `[check_mode]` prefix when `detailed_logs: true`.

With `--diff`, pending changes appear in Ansible `diff` and `details.diff_plan`:

| Branch | Diff shape |
|--------|------------|
| `edge.trafficPolicy.securityRulesets` | Per ruleset: changed rules only under `rules.<seq>`; metadata under `_meta` |
| `edge.trafficPolicy.zones` | Per zone pair (`inside->outside`): `ruleset` and `tcpProtection` before and after |

Example per-rule diff when changing a rule action:

```yaml
- device: edge-1-sdktest
  branch: edge.trafficPolicy.securityRulesets
  before:
    securityRulesets:
      Edge-1-Security-Policy-DIA-LAN-1:
        rules:
          "150":
            seq: 150
            action: reject
  after:
    securityRulesets:
      Edge-1-Security-Policy-DIA-LAN-1:
        rules:
          "150":
            seq: 150
            action: accept
```

### Config YAML (`configs/sample_device_security_policies.yaml`)

```yaml
SecurityPolicyObject:
  - edge-1-sdktest:
      securityRulesets:
        - name: Edge-1-Security-Policy-DIA-LAN-1
          description: Security policy for DIA to LAN-1 traffic
          implicitRuleAction: reject     # accept | reject (default for unmatched traffic)
          rules:
            - seq: 150
              logging: true
              match:
                applicationBuiltin: WhatsApp    # built-in application match
              action: accept                    # accept | reject | inspect | drop
              uplinkPolicerRate: 5000           # kbps; optional meter rates
              uplinkBurstRate: 10000

        - name: Edge-1-Security-Policy-LAN-1-DIA
          description: Security policy for LAN-1 to DIA traffic
          implicitRuleAction: reject
          rules:
            - seq: 150
              logging: true
              match:
                applicationCustom: graphiant_dia_ping   # custom application
              action: reject
            - seq: 160
              logging: true
              match:
                ipProtocol: tcp                          # any | icmp | igmp | tcp | udp | esp | ah
                destinationNetwork: 10.2.1.101/32        # CIDR string
              action: reject
              uplinkPolicerRate: 5000
              uplinkBurstRate: 10000
            - seq: 170
              logging: true
              match:
                applicationBuiltin: Facebook
              action: inspect                            # DPI / threat inspection
              uplinkPolicerRate: 5000
              uplinkBurstRate: 10000
              downlinkPolicerRate: 5000
              downlinkBurstRate: 10000

      zones:
        - fromZone: zone-DIA
          toZone: zone-lan-1
          ruleset: Edge-1-Security-Policy-DIA-LAN-1
          tcpProtection: false          # optional; defaults to false
        - fromZone: zone-lan-1
          toZone: zone-DIA
          ruleset: Edge-1-Security-Policy-LAN-1-DIA
          tcpProtection: false
```

**Per-object deletion** (under `configure`; `state: absent` targets individual objects):

```yaml
# Delete one ruleset by name
- name: My-Ruleset
  state: absent

# Delete one rule by seq
- seq: 500
  state: absent
```

**Rule actions** (per rule; normalized to lowercase on push):

| Value | Description |
|-------|-------------|
| `accept` | Allow matching traffic |
| `reject` | Deny matching traffic |
| `inspect` | Allow and inspect matching traffic (DPI / threat inspection) |
| `drop` | Silently deny matching traffic |

`implicitRuleAction` on the ruleset (catch-all for unmatched traffic) accepts only `accept` or `reject`.

**Match type reference:**

| Key | Description |
|-----|-------------|
| `applicationBuiltin` | Portal built-in application name |
| `applicationCustom` | Custom application name |
| `ipProtocol` | `any`, `icmp`, `igmp`, `tcp`, `udp`, `esp`, `ah` |
| `sourceNetwork` | CIDR string (e.g. `10.0.0.0/8`) |
| `destinationNetwork` | CIDR string |
| `sourcePort` | Port number 1–65535 |
| `destinationPort` | Port number 1–65535 |
| `contentFilter` | `domainCategoryIds` shorthand or full API shape |
| `domainList` | `domainWildcards` shorthand or full API shape |

Use exactly one primary match type per rule: **application** (`applicationBuiltin` / `applicationCustom`) **or** **network/L4** (`ipProtocol`, `sourceNetwork`, `destinationNetwork`, ports). Do not combine both in the same rule. You cannot switch match type on an existing rule — delete it (`state: absent`) and create a new rule with the desired type.

## NAT Policies

### Module: graphiant.naas.graphiant_nat_policy

`graphiant_nat_policy` manages device-level NAT policy rulesets and LAN segment attachments via `PUT /v1/devices/{id}/config` (`edge.natPolicy.natRulesets` and `edge.segments.<name>.natRuleset`).

- **NAT rulesets** — named collections of rules with sequence numbers; each rule defines address mapping (`OneToOne`) or port address translation (`PAT`)
- **LAN segment attachments** — map each segment name to a ruleset reference under `segments` in the YAML
- **Idempotent** — compares intended rulesets and segment references to live device state; skips the push when already matched
- **`state: absent` on ruleset entries** (under `configure`) — deletes that ruleset without a full deconfigure; sends `ruleset: null`
- **`state: absent` on rule entries** (under `configure`) — deletes that individual rule; sends `rule: null`
- **`state: absent` on segment entries** (under `attach_to_lan_segments`) — detaches that segment from its current ruleset; equivalent to `detach_from_lan_segments` for only that segment
- **Safety check** — deleting a ruleset still referenced by LAN segments raises an error; detach the segments first

Configure workflow: `configure` (create/update rulesets) → `attach_to_lan_segments`. Deconfigure workflow: `detach_from_lan_segments` → `deconfigure`. Use `--check --diff` to preview changes without pushing; the segment safety check and absent no-op pruning are skipped in check mode.

Use `configs/sample_device_nat_policies.yaml`. Top-level key is `natPolicyObject` (list of devices). Each device entry contains `natRulesets` (list of rulesets) and `segments` (map of segment name to ruleset name).

### Playbook

Tags: `configure` (configure rulesets + attach to LAN segments), `deconfigure` (detach from segments + delete rulesets), `attach_to_lan_segments`, `detach_from_lan_segments`.

```bash
# Configure (dry run, then apply)
ansible-playbook playbooks/nat_policy_management.yml --tags configure --check
ansible-playbook playbooks/nat_policy_management.yml --tags configure --check --diff
ansible-playbook playbooks/nat_policy_management.yml --tags configure

# Deconfigure (dry run, then apply)
# Order matters: detach from segments first, then delete rulesets.
ansible-playbook playbooks/nat_policy_management.yml --tags deconfigure --check
ansible-playbook playbooks/nat_policy_management.yml --tags deconfigure --check --diff
ansible-playbook playbooks/nat_policy_management.yml --tags deconfigure

# Attach / detach LAN segments only
ansible-playbook playbooks/nat_policy_management.yml --tags attach_to_lan_segments
ansible-playbook playbooks/nat_policy_management.yml --tags detach_from_lan_segments
```

### Module task

**Configure rulesets** (`configure` tag — runs configure then attach_to_lan_segments):

```yaml
- name: Configure device-level NAT policy rulesets
  graphiant.naas.graphiant_nat_policy:
    <<: *graphiant_client_params
    operation: configure
    nat_policy_config_file: "sample_device_nat_policies.yaml"
    detailed_logs: true
    state: present
  register: configure_result
  tags: ['configure']

- name: Display configure result
  ansible.builtin.debug:
    msg: |
      {{ configure_result.msg | trim }}
      configured_devices={{ configure_result.configured_devices | default([]) }}
      skipped_devices={{ configure_result.skipped_devices | default([]) }}
  when: configure_result is defined and configure_result.msg is defined
  tags: ['configure']
```

**Attach rulesets to LAN segments** (run after `configure`, or standalone to update segment assignments):

```yaml
- name: Attach NAT ruleset to LAN segments
  graphiant.naas.graphiant_nat_policy:
    <<: *graphiant_client_params
    operation: attach_to_lan_segments
    nat_policy_config_file: "sample_device_nat_policies.yaml"
    detailed_logs: true
  register: attach_result
  tags: ['configure', 'attach_to_lan_segments']

- name: Display attach-to-segments result
  ansible.builtin.debug:
    msg: |
      {{ attach_result.msg | trim }}
      configured_devices={{ attach_result.configured_devices | default([]) }}
      skipped_devices={{ attach_result.skipped_devices | default([]) }}
  when: attach_result is defined and attach_result.msg is defined
  tags: ['configure', 'attach_to_lan_segments']
```

**Detach rulesets from LAN segments** (run before `deconfigure` to clear segment references first):

```yaml
- name: Detach NAT ruleset from LAN segments
  graphiant.naas.graphiant_nat_policy:
    <<: *graphiant_client_params
    operation: detach_from_lan_segments
    nat_policy_config_file: "sample_device_nat_policies.yaml"
    detailed_logs: true
  register: detach_result
  tags: ['deconfigure', 'detach_from_lan_segments']

- name: Display detach-from-segments result
  ansible.builtin.debug:
    msg: |
      {{ detach_result.msg | trim }}
      configured_devices={{ detach_result.configured_devices | default([]) }}
      skipped_devices={{ detach_result.skipped_devices | default([]) }}
  when: detach_result is defined and detach_result.msg is defined
  tags: ['deconfigure', 'detach_from_lan_segments']
```

**Deconfigure rulesets** (run after `detach_from_lan_segments` — deletes rulesets listed in the YAML; raises an error if any ruleset is still attached to a LAN segment):

```yaml
- name: Deconfigure device-level NAT policy rulesets
  graphiant.naas.graphiant_nat_policy:
    <<: *graphiant_client_params
    operation: deconfigure
    nat_policy_config_file: "sample_device_nat_policies.yaml"
    detailed_logs: true
    state: absent
  register: deconfigure_result
  tags: ['deconfigure']

- name: Display deconfigure result
  ansible.builtin.debug:
    msg: |
      {{ deconfigure_result.msg | trim }}
      configured_devices={{ deconfigure_result.configured_devices | default([]) }}
      skipped_devices={{ deconfigure_result.skipped_devices | default([]) }}
  when: deconfigure_result is defined and deconfigure_result.msg is defined
  tags: ['deconfigure']
```

**Single device via module params** (no YAML file required):

```yaml
- name: Configure NAT rulesets on a single device
  graphiant.naas.graphiant_nat_policy:
    <<: *graphiant_client_params
    operation: configure
    device: "edge-1-sdktest"
    natRulesets:
      NAT-Ruleset-1:
        rules:
          - seq: 10
            type: OneToOne
            name: host-mapping
            originalSrcIpPrefix: 192.168.1.0/24
            translatedSrcIpPrefix: 10.0.1.0/24
          - seq: 20
            type: PAT
            originalSrcIpPrefix: 10.1.0.0/16
            translatedSrcIpPrefix: 203.0.113.1/32
            advertisePreNatPrefixes: true
    detailed_logs: true
    state: present

- name: Attach NAT ruleset to LAN segments (module params)
  graphiant.naas.graphiant_nat_policy:
    <<: *graphiant_client_params
    operation: attach_to_lan_segments
    device: "edge-1-sdktest"
    segments:
      LAN-Segment-1: NAT-Ruleset-1
```

**Delete a single ruleset** using `state: absent` on the ruleset entry (detach segments first):

```yaml
- name: Delete one NAT ruleset via state absent
  graphiant.naas.graphiant_nat_policy:
    <<: *graphiant_client_params
    operation: configure
    device: "edge-1-sdktest"
    natRulesets:
      NAT-Ruleset-1:
        state: absent
```

**Delete a single rule** within a ruleset (only `seq` and `state: absent` required):

```yaml
- name: Delete rule seq 20 from NAT-Ruleset-1
  graphiant.naas.graphiant_nat_policy:
    <<: *graphiant_client_params
    operation: configure
    device: "edge-1-sdktest"
    natRulesets:
      NAT-Ruleset-1:
        rules:
          - seq: 20
            state: absent
```

**Detach a segment via `state: absent`** on the segment entry (mix detach and attach in one call):

```yaml
- name: Detach LAN-Segment-1 from its ruleset, attach LAN-Segment-2 to another
  graphiant.naas.graphiant_nat_policy:
    <<: *graphiant_client_params
    operation: attach_to_lan_segments
    device: "edge-1-sdktest"
    segments:
      LAN-Segment-1:
        state: absent      # detaches this segment from its current ruleset
      LAN-Segment-2: NAT-Ruleset-2   # attach/update another segment in the same call
```

**Check and diff mode**

With `--check`, nothing is pushed; the module reads live device state and sets `changed` from whether an apply would update at least one device. The segment attachment safety check and absent no-op pruning are skipped in check mode so that a full deconfigure workflow can be previewed with `--check --diff` without running the real detach step first.

With `--diff`, pending changes appear in Ansible `diff` and `details.diff_plan`:

| Branch | Diff shape |
|--------|------------|
| `edge.natPolicy.natRulesets` | Per ruleset: changed rules only under `rules.<seq>`; metadata under `_meta` |
| `edge.segments` | Per segment: ruleset reference before and after |

Example `details.diff_plan` entry for a rule update:

```yaml
- device: edge-1-sdktest
  branch: edge.natPolicy.natRulesets
  before:
    natRulesets:
      NAT-Ruleset-1:
        rules:
          "10":
            seq: 10
            originalSrcIpPrefix: 192.168.0.0/24
  after:
    natRulesets:
      NAT-Ruleset-1:
        rules:
          "10":
            seq: 10
            originalSrcIpPrefix: 192.168.1.0/24
```

### Config YAML (`configs/sample_device_nat_policies.yaml`)

```yaml
natPolicyObject:
  - edge-1-sdktest:
      natRulesets:
        - name: NatPolicyRuleSet1
          rules:
            - seq: 10
              type: OneToOne          # OneToOne or PAT
              name: Testing
              originalSrcIpPrefix: 1.1.1.1/32
              originalDstIpPrefix: 2.2.2.2/32
              translatedSrcIpPrefix: 3.3.3.3/32
              advertisePreNatPrefixes: true

            - seq: 20
              type: PAT
              name: testingPAT
              originalSrcIpPrefix: 4.4.4.4/32
              originalDstIpPrefix: 5.5.5.5/32
              translatedSrcIpPrefix: 6.6.6.6/32
              advertisePreNatPrefixes: true

      # LAN segment attachments (used by attach_to_lan_segments / detach_from_lan_segments)
      segments:
        lan-segment-3: NatPolicyRuleSet1
```

**Per-object deletion** (under `configure`; `state: absent` targets individual objects):

```yaml
# Delete one ruleset by name (detach from segments first)
- name: My-Ruleset
  state: absent

# Delete one rule by seq (only seq required for absent)
- seq: 20
  state: absent
```

**Per-segment detach** (under `attach_to_lan_segments`; mixed with attach in the same call):

```yaml
segments:
  lan-segment-1:
    state: absent   # detach this segment from its current ruleset
  lan-segment-2: NatPolicyRuleSet2   # attach/update this segment
```

**Required rule fields:**

| Field | Description |
|-------|-------------|
| `seq` | Rule sequence number (unique within the ruleset) |
| `type` | `OneToOne` (bidirectional address mapping) or `PAT` (port address translation) |
| `originalSrcIpPrefix` | Source IP prefix before NAT (CIDR) |
| `translatedSrcIpPrefix` | Translated source IP prefix (CIDR) |

**Optional rule fields:**

| Field | Description |
|-------|-------------|
| `name` | Human-readable rule label |
| `originalDstIpPrefix` | Destination IP prefix before NAT (CIDR) |
| `translatedDstIpPrefix` | Translated destination IP prefix (CIDR) |
| `advertisePreNatPrefixes` | `true` / `false` (default `false`) — advertise pre-NAT source prefix into overlay routing |

## BGP Configuration

**Vault (MD5 passwords):** leave a neighbor's `md5Password` null/omitted in the config and pass `vault_bgp_peering_md5_passwords` (configure only, `no_log: true`) keyed by device name → neighbor `remoteIpv4Address`; the vault value fills it in memory, a non-null config value always wins, and the password is redacted in logs and `--diff`. See `configs/vault_secrets.yml.example`.

**Idempotency:** All operations read each device's live BGP state via `get_device_info` and compare it — per LAN segment — against the desired neighbors, `bgpAggregations`, and device-level `routePolicies`. Devices already in the desired state are skipped (reported under `skipped_devices`); only devices that differ are pushed (reported under `configured_devices`), and `changed` reflects whether any device was actually pushed. For a neighbor or aggregation that already exists on the device, only the fields set in the config are compared and pushed — a partial update never resets unspecified fields (timers, BFD, communities, or an aggregation's other flag), and the built-in defaults are applied only when the entry is new. `deconfigure` reports a change only when a listed neighbor/aggregation still exists; `detach_policies` touches only routing-policy attachments and reports a change only when a policy is still attached — it nulls the named filter fields (or all four IPv4/IPv6 inbound/outbound policies for a neighbor that lists no filter fields) and leaves timers, BFD and other settings alone, and detaching or deleting a neighbor that is not present on the device is a no-op. A neighbor's BGP MD5 password is part of the comparison — the device GET returns the configured value, so it is pushed only when it changes (and is redacted in logs and `--diff`); set `md5Password: absent` to remove an existing password (omitting the field leaves it unchanged).

With `--check`, nothing is pushed; state is still read and would-be payloads are logged under `[check_mode]`, with `changed` reflecting whether an apply would be needed. With `--diff`, pending changes appear in Ansible `diff` (`before` / `after`) and `details.diff_plan` (per-device neighbor/aggregation state under `edge.segments`).

**Validation:** before anything is applied, the module validates references that would otherwise only fail on a real push, so they fail fast with a clear message — including under `--check`. On `configure`, each segment's `lanSegment` must be configured on this edge, each neighbor's routing-policy filters must exist as global BGP filters, and its `localInterface` must exist on the device and be attached to that LAN segment (as a main interface or a `Name.vlan` subinterface). A LAN segment that is no longer on the edge is skipped as a no-op (with a warning) when nothing is being added to it — on `deconfigure`/`detach_policies`, or on `configure` when every neighbor and aggregation in that segment entry is `state: absent` — so teardown order doesn't matter. Adding to a segment that isn't on the edge fails; attach it first by assigning a LAN interface to it (`interface_management.yml --tags lan`).

### Configure BGP peering and/or route aggregations

```yaml
- name: Configure BGP peering and route aggregations
  graphiant.naas.graphiant_bgp:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    bgp_config_file: "sample_bgp_peering.yaml"
    operation: configure
    detailed_logs: true
```

With neighbor MD5 passwords from Ansible Vault (leave `md5Password` null/omitted in the config; the vault fills it in memory only):

```yaml
- name: Load BGP MD5 passwords from Ansible Vault
  ansible.builtin.include_vars:
    file: "configs/vault_secrets.yml"
  no_log: true

- name: Configure BGP peering with vault MD5 passwords
  graphiant.naas.graphiant_bgp:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    bgp_config_file: "sample_bgp_peering.yaml"
    operation: configure
    # keyed by device name -> neighbor remoteIpv4Address; see configs/vault_secrets.yml.example
    vault_bgp_peering_md5_passwords: "{{ vault_bgp_peering_md5_passwords | default({}) }}"
```

Run:
```bash
ansible-playbook playbooks/complete_network_setup.yml --tags bgp,peering --check --diff
ansible-playbook playbooks/complete_network_setup.yml --tags bgp,peering
# with vault MD5 passwords (the playbook loads configs/vault_secrets.yml when present):
ansible-playbook playbooks/complete_network_setup.yml --tags bgp,peering --vault-password-file configs/vault-password-file.sh
```

### Deconfigure BGP peering and route aggregations

Removes all neighbors and aggregations listed in the config file.

```yaml
- name: Deconfigure BGP peering and route aggregations
  graphiant.naas.graphiant_bgp:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    bgp_config_file: "sample_bgp_peering.yaml"
    operation: deconfigure
```

Run:
```bash
ansible-playbook playbooks/complete_network_setup.yml --tags deconfigure_bgp_peering --check --diff
ansible-playbook playbooks/complete_network_setup.yml --tags deconfigure_bgp_peering
```

### Remove a single neighbor or aggregation (per-entry `state: absent`)

Under `operation: configure`, mark an individual neighbor or aggregation with `state: absent` to remove just that entry while everything else is configured normally — no full deconfigure needed. Idempotent: the removal reports a change only if the target still exists on the device.

```yaml
bgpPeering:
  - <device_name>:
      segments:
        - lanSegment: <name>
          neighbors:
            - remoteIpv4Address: 10.1.17.11   # kept, configured normally
              peerAs: 60011
            - remoteIpv4Address: 10.1.17.12   # removed
              peerAs: 60012
              state: absent
          bgpAggregations:
            - prefix: 1.1.1.0/27                 # kept
              asSet: true
            - prefix: 2.2.2.0/27                 # removed
              state: absent
```

### Detach a policy from a neighbor you want to keep (`<filter>: absent`)

Under `operation: configure`, set a neighbor filter field to `absent` to detach just that routing policy while keeping the neighbor and its other settings. Omitting a filter field instead leaves the currently attached policy unchanged. Idempotent: reports a change only if that policy is still attached on the device.

```yaml
bgpPeering:
  - <device_name>:
      segments:
        - lanSegment: <name>
          neighbors:
            - remoteIpv4Address: 10.1.17.11
              peerAs: 60011
              ipv4InboundFilter: absent          # detach the inbound policy
              ipv4OutboundFilter: demo_outbound  # keep/attach this one
              # ipv6 filters omitted -> left unchanged
```

This differs from `operation: detach_policies`, which detaches policies from every neighbor listed in the file; `<filter>: absent` is a per-neighbor, per-direction detach done inline during `configure`.

### Detach routing policies (leaves neighbors and aggregations intact)

```yaml
- name: Detach BGP routing policies
  graphiant.naas.graphiant_bgp:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    bgp_config_file: "sample_bgp_peering.yaml"
    operation: detach_policies
```

### Config file structure — `sample_bgp_peering.yaml`

Each device entry supports `routePolicies` (device-level policy attachment), `neighbors` (BGP peers), and `bgpAggregations` per segment. Neighbors and aggregations are independent — a segment may define either or both.

```yaml
bgpPeering:
  - <device_name>:
      routePolicies:           # [OPTIONAL] Attach global BGP routing policies at device level
        - <policy_name>
      segments:
        - lanSegment: <name>
          ebgpMultipath: true    # [OPTIONAL] enable eBGP multipath on this segment (default: off)
          neighbors:            # [OPTIONAL] BGP neighbor peers
            - remoteIpv4Address: <ip>   # [REQUIRED]
              peerAs: <asn>              # [REQUIRED]
              localInterface: <iface>    # [OPTIONAL]
              ipv4InboundFilter: <policy_name>   # [OPTIONAL]
              ipv4OutboundFilter: <policy_name>  # [OPTIONAL]
              ipv6InboundFilter: <policy_name>   # [OPTIONAL]
              ipv6OutboundFilter: <policy_name>  # [OPTIONAL]
              holdTimer: 90              # [OPTIONAL] seconds (default: 90)
              keepaliveTimer: 30         # [OPTIONAL] seconds (default: 30)
              ebgpMultiHop: 1           # [OPTIONAL] TTL (default: 1)
              asOverride: false          # [OPTIONAL] default: false
              remotePrivateAs: false    # [OPTIONAL] default: false
              allowAsIn: 1             # [OPTIONAL] local AS repeat count
              sendCommunity: true        # [OPTIONAL] default: true
              md5Password: "secret"      # [OPTIONAL]
              bfd: false                  # [OPTIONAL] default: false
              minimumInterval: 1000      # [OPTIONAL] BFD ms, Range: 250-30000 (default: 1000)
              localMultiplier: 3         # [OPTIONAL] BFD multiplier, Range: 1-255 (default: 3)
          bgpAggregations:     # [OPTIONAL] Route aggregations for this segment
            - prefix: 1.1.1.0/27          # [REQUIRED] Prefix to aggregate (CIDR)
              asSet: false               # [OPTIONAL] Include AS set info (default: false)
              summaryOnly: false         # [OPTIONAL] Suppress more-specific routes (default: false)
```

## Global Configuration Objects

When both `operation` and `state` are provided, `operation` takes precedence.

### Module: graphiant.naas.graphiant_global_config

**Idempotency:** All `deconfigure`/`deconfigure_*` operations are idempotent (skip objects that don't exist), as are `configure_lan_segments` and `configure_site_lists` (skip objects that already exist). The other 8 configure operations below — prefix sets, BGP filters, Graphiant filters, SNMP, syslog, NTP, IPFIX, and VPN profiles — are **not** idempotent: they push unconditionally whenever their object type is present in the file and report `changed: true`, even if the portal already matches.

#### Configure / deconfigure prefix lists

```bash
ansible-playbook playbooks/complete_network_setup.yml --tag prefix_sets --check
ansible-playbook playbooks/complete_network_setup.yml --tag prefix_sets
```

```yaml
- name: Configure global prefix sets
  graphiant.naas.graphiant_global_config:
    <<: *graphiant_client_params
    config_file: "sample_global_prefix_lists.yaml"
    operation: "configure"
    detailed_logs: true
    state: present
  register: prefix_sets_result
  tags: ['global_config', 'prefix_sets']

- name: Display prefix sets result
  ansible.builtin.debug:
    msg: "{{ prefix_sets_result.msg }}"
  tags: ['global_config', 'prefix_sets']
```

Deconfigure:

```bash
ansible-playbook playbooks/complete_network_setup.yml --tag deconfigure_prefix_sets --check
ansible-playbook playbooks/complete_network_setup.yml --tag deconfigure_prefix_sets
ansible-playbook playbooks/complete_network_setup.yml --tag deconfigure_prefix_sets --check
```

```yaml
- name: Deconfigure global prefix sets
  graphiant.naas.graphiant_global_config:
    <<: *graphiant_client_params
    config_file: "sample_global_prefix_lists.yaml"
    operation: "deconfigure"
    detailed_logs: true
    state: present
  register: deconfigure_prefix_sets_result
  tags: ['deconfigure_prefix_sets']

- name: Display deconfigure prefix sets result
  ansible.builtin.debug:
    msg: "{{ deconfigure_prefix_sets_result.msg }}"
  tags: ['deconfigure_prefix_sets']
```

#### Configure BGP filters

```bash
ansible-playbook playbooks/complete_network_setup.yml --tag bgp_filters --check
ansible-playbook playbooks/complete_network_setup.yml --tag bgp_filters
```

```yaml
- name: Configure global BGP filters
  graphiant.naas.graphiant_global_config:
    <<: *graphiant_client_params
    config_file: "sample_global_bgp_filters.yaml"
    operation: "configure"
    detailed_logs: true
    state: present
  register: bgp_filters_result
  tags: ['global_config', 'bgp_filters']

- name: Display BGP filters result
  ansible.builtin.debug:
    msg: "{{ bgp_filters_result.msg }}"
  tags: ['global_config', 'bgp_filters']
```

#### Configure / deconfigure Graphiant filters

Graphiant filters use attach points GraphiantIn / GraphiantOut. Use `sample_global_graphiant_filters.yaml` with `graphiant_routing_policies` key.

```bash
ansible-playbook playbooks/complete_network_setup.yml --tag graphiant_filters --check
ansible-playbook playbooks/complete_network_setup.yml --tag graphiant_filters
```

```yaml
- name: Configure global Graphiant filters
  graphiant.naas.graphiant_global_config:
    <<: *graphiant_client_params
    config_file: "sample_global_graphiant_filters.yaml"
    operation: "configure_graphiant_filters"
    detailed_logs: true
    state: present
  register: graphiant_filters_result
  tags: ['global_config', 'graphiant_filters']

- name: Display Graphiant filters result
  ansible.builtin.debug:
    msg: "{{ graphiant_filters_result.msg }}"
  tags: ['global_config', 'graphiant_filters']
```

Deconfigure:

```bash
ansible-playbook playbooks/complete_network_setup.yml --tag deconfigure_graphiant_filters --check
ansible-playbook playbooks/complete_network_setup.yml --tag deconfigure_graphiant_filters
```

```yaml
- name: Deconfigure global Graphiant filters
  graphiant.naas.graphiant_global_config:
    <<: *graphiant_client_params
    config_file: "sample_global_graphiant_filters.yaml"
    operation: "deconfigure_graphiant_filters"
    detailed_logs: true
    state: absent
  register: deconfigure_graphiant_filters_result
  tags: ['deconfigure_graphiant_filters']

- name: Display deconfigure Graphiant filters result
  ansible.builtin.debug:
    msg: "{{ deconfigure_graphiant_filters_result.msg }}"
  tags: ['deconfigure_graphiant_filters']
```

#### Configure / deconfigure LAN segments

```bash
ansible-playbook playbooks/lan_segments_management.yml --tag configure --check
ansible-playbook playbooks/lan_segments_management.yml --tag configure
```

```yaml
- name: Configure Global LAN Segments
  graphiant.naas.graphiant_global_config:
    <<: *graphiant_client_params
    config_file: "sample_global_lan_segments.yaml"
    operation: "configure_lan_segments"
    detailed_logs: true
    state: present
  register: configure_result
  tags: ['configure']

- name: Display Configuration Results
  ansible.builtin.debug:
    msg: "{{ configure_result.msg }}"
  when: configure_result is defined and configure_result.msg is defined
  tags: ['configure']
```

Deconfigure:

```bash
ansible-playbook playbooks/lan_segments_management.yml --tag deconfigure --check
ansible-playbook playbooks/lan_segments_management.yml --tag deconfigure
```

```yaml
- name: Deconfigure Global LAN Segments
  graphiant.naas.graphiant_global_config:
    <<: *graphiant_client_params
    config_file: "sample_global_lan_segments.yaml"
    operation: "deconfigure_lan_segments"
    detailed_logs: true
    state: absent
  register: deconfigure_result
  tags: ['deconfigure']

- name: Display Deconfiguration Results
  ansible.builtin.debug:
    msg: "{{ deconfigure_result.msg }}"
  when: deconfigure_result is defined and deconfigure_result.msg is defined
  tags: ['deconfigure']
```

#### Configure SNMP system objects

```bash
ansible-playbook playbooks/complete_network_setup.yml --tag snmp --check
ansible-playbook playbooks/complete_network_setup.yml --tag snmp
```

```yaml
- name: Configure global SNMP system objects
  graphiant.naas.graphiant_global_config:
    <<: *graphiant_client_params
    config_file: "sample_global_snmp_services.yaml"
    operation: "configure"
    detailed_logs: true
    state: present
  register: snmp_result
  tags: ['global_config', 'snmp']

- name: Display SNMP result
  ansible.builtin.debug:
    msg: "{{ snmp_result.msg }}"
  tags: ['global_config', 'snmp']
```

#### Configure syslog servers

```bash
ansible-playbook playbooks/complete_network_setup.yml --tag syslog --check
ansible-playbook playbooks/complete_network_setup.yml --tag syslog
```

```yaml
- name: Configure global syslog servers
  graphiant.naas.graphiant_global_config:
    <<: *graphiant_client_params
    config_file: "sample_global_syslog_servers.yaml"
    operation: "configure"
    detailed_logs: true
    state: present
  register: syslog_result
  tags: ['global_config', 'syslog']

- name: Display syslog result
  ansible.builtin.debug:
    msg: "{{ syslog_result.msg }}"
  tags: ['global_config', 'syslog']
```

#### Configure / deconfigure NTP objects

```bash
ansible-playbook playbooks/complete_network_setup.yml --tag ntp --check
ansible-playbook playbooks/complete_network_setup.yml --tag ntp
```

```yaml
- name: Configure global NTP objects
  graphiant.naas.graphiant_global_config:
    <<: *graphiant_client_params
    config_file: "sample_global_ntp.yaml"
    operation: "configure_ntps"
    detailed_logs: true
    state: present
  register: ntp_result
  tags: ['global_config', 'ntp']

- name: Display NTP result
  ansible.builtin.debug:
    msg: "{{ ntp_result.msg }}"
  tags: ['global_config', 'ntp']
```

#### Configure IPFIX collectors

```bash
ansible-playbook playbooks/complete_network_setup.yml --tag ipfix --check
ansible-playbook playbooks/complete_network_setup.yml --tag ipfix
```

```yaml
- name: Configure global IPFIX collectors
  graphiant.naas.graphiant_global_config:
    <<: *graphiant_client_params
    config_file: "sample_global_ipfix_exporters.yaml"
    operation: "configure"
    detailed_logs: true
    state: present
  register: ipfix_result
  tags: ['global_config', 'ipfix']

- name: Display IPFIX result
  ansible.builtin.debug:
    msg: "{{ ipfix_result.msg }}"
  tags: ['global_config', 'ipfix']
```

#### Configure / deconfigure VPN profiles (3rd party IPsec)

```bash
ansible-playbook playbooks/complete_network_setup.yml --tag vpn_profiles --check
ansible-playbook playbooks/complete_network_setup.yml --tag vpn_profiles
```

```yaml
- name: Configure global VPN profiles
  graphiant.naas.graphiant_global_config:
    <<: *graphiant_client_params
    config_file: "sample_global_vpn_profiles.yaml"
    operation: "configure"
    detailed_logs: true
    state: present
  register: vpn_result
  tags: ['global_config', 'vpn_profiles']

- name: Display configure VPN profiles result
  ansible.builtin.debug:
    msg: "{{ vpn_result.msg }}"
  tags: ['global_config', 'vpn_profiles']
```

Deconfigure:

```bash
ansible-playbook playbooks/complete_network_setup.yml --tag deconfigure_vpn_profiles --check
ansible-playbook playbooks/complete_network_setup.yml --tag deconfigure_vpn_profiles
ansible-playbook playbooks/complete_network_setup.yml --tag deconfigure_vpn_profiles --check
```

```yaml
- name: Deconfigure global VPN profiles
  graphiant.naas.graphiant_global_config:
    <<: *graphiant_client_params
    config_file: "sample_global_vpn_profiles.yaml"
    detailed_logs: true
    state: absent
  register: deconfigure_vpn_profiles_result
  tags: ['deconfigure_vpn_profiles']

- name: Display deconfigure VPN profiles result
  ansible.builtin.debug:
    msg: "{{ deconfigure_vpn_profiles_result.msg }}"
  tags: ['deconfigure_vpn_profiles']
```

### Site lists


```bash
# Configure (dry run, then apply)
ansible-playbook playbooks/site_lists_management.yml --tag configure --check
ansible-playbook playbooks/site_lists_management.yml --tag configure
ansible-playbook playbooks/site_lists_management.yml --tag configure --check

# Deconfigure (dry run, then apply)
ansible-playbook playbooks/site_lists_management.yml --tag deconfigure --check
ansible-playbook playbooks/site_lists_management.yml --tag deconfigure
ansible-playbook playbooks/site_lists_management.yml --tag deconfigure --check
```

**Configure site lists** (`playbooks/site_lists_management.yml`):

```yaml
- name: Configure Global Site Lists
  graphiant.naas.graphiant_global_config:
    <<: *graphiant_client_params
    config_file: "sample_global_site_lists.yaml"
    operation: "configure_site_lists"
    detailed_logs: true
    state: present
  register: configure_result
  tags: ['configure']

- name: Display Configuration Results
  ansible.builtin.debug:
    msg: "{{ configure_result.msg }}"
  when: configure_result is defined and configure_result.msg is defined
  tags: ['configure']
```

**Deconfigure site lists**:

```yaml
- name: Deconfigure Global Site Lists
  graphiant.naas.graphiant_global_config:
    <<: *graphiant_client_params
    config_file: "sample_global_site_lists.yaml"
    operation: "deconfigure_site_lists"
    detailed_logs: true
    state: absent
  register: deconfigure_result
  tags: ['deconfigure']

- name: Display Deconfiguration Results
  ansible.builtin.debug:
    msg: "{{ deconfigure_result.msg }}"
  when: deconfigure_result is defined and deconfigure_result.msg is defined
  tags: ['deconfigure']
```

## Site Management

**Module:** `graphiant.naas.graphiant_sites`

Create sites, delete sites, attach or detach global system objects (LAN segments, site lists, etc.) to/from sites. Check mode is supported. Use the site management playbook with the tags below.

### Create sites

```bash
ansible-playbook playbooks/site_management.yml --tag configure_sites --check
ansible-playbook playbooks/site_management.yml --tag configure_sites
ansible-playbook playbooks/site_management.yml --tag configure_sites --check
```

```yaml
- name: Configure Sites (Create Sites)
  graphiant.naas.graphiant_sites:
    <<: *graphiant_client_params
    site_config_file: "sample_sites.yaml"
    operation: "configure_sites"
    detailed_logs: true
    state: present
  register: configure_sites_result
  tags: ['configure_sites']

- name: Display Configure Sites Result
  ansible.builtin.debug:
    msg: "{{ configure_sites_result.msg }}"
  when: configure_sites_result is defined and configure_sites_result.msg is defined
  tags: ['configure_sites']
```

### Delete sites

```bash
ansible-playbook playbooks/site_management.yml --tag deconfigure_sites --check
ansible-playbook playbooks/site_management.yml --tag deconfigure_sites
ansible-playbook playbooks/site_management.yml --tag deconfigure_sites --check
```

```yaml
- name: Deconfigure Sites (Delete Sites Only)
  graphiant.naas.graphiant_sites:
    <<: *graphiant_client_params
    site_config_file: "sample_sites.yaml"
    operation: "deconfigure_sites"
    detailed_logs: true
    state: absent
  register: deconfigure_sites_result
  tags: ['deconfigure_sites']

- name: Display Deconfigure Sites Result
  ansible.builtin.debug:
    msg: "{{ deconfigure_sites_result.msg }}"
  when: deconfigure_sites_result is defined and deconfigure_sites_result.msg is defined
  tags: ['deconfigure_sites']
```

### Attach system objects to sites

Prerequisite: global objects (e.g. LAN segments, site lists) are already created.

```bash
ansible-playbook playbooks/site_management.yml --tag attach_objects --check
ansible-playbook playbooks/site_management.yml --tag attach_objects
```

```yaml
- name: Attach Objects to Sites
  graphiant.naas.graphiant_sites:
    <<: *graphiant_client_params
    site_config_file: "sample_sites.yaml"
    operation: "attach_objects"
    detailed_logs: true
    state: present
  register: attach_result
  tags: ['attach_objects']

- name: Display Attach Result
  ansible.builtin.debug:
    msg: "{{ attach_result.msg }}"
  when: attach_result is defined and attach_result.msg is defined
  tags: ['attach_objects']
```

### Detach system objects from sites

```bash
ansible-playbook playbooks/site_management.yml --tag detach_objects --check
ansible-playbook playbooks/site_management.yml --tag detach_objects
```

```yaml
- name: Detach Objects from Sites
  graphiant.naas.graphiant_sites:
    <<: *graphiant_client_params
    site_config_file: "sample_sites.yaml"
    operation: "detach_objects"
    detailed_logs: true
    state: present
  register: detach_result
  tags: ['detach_objects']

- name: Display Detach Result
  ansible.builtin.debug:
    msg: "{{ detach_result.msg }}"
  when: detach_result is defined and detach_result.msg is defined
  tags: ['detach_objects']
```

### Create sites and attach objects

```bash
ansible-playbook playbooks/site_management.yml --tag configure --check
ansible-playbook playbooks/site_management.yml --tag configure
```

```yaml
- name: Configure Sites (Create Sites + Attach Objects)
  graphiant.naas.graphiant_sites:
    <<: *graphiant_client_params
    site_config_file: "sample_sites.yaml"
    operation: "configure"
    detailed_logs: true
    state: present
  register: configure_result
  tags: ['configure']

- name: Display Configure Result
  ansible.builtin.debug:
    msg: "{{ configure_result.msg }}"
  when: configure_result is defined and configure_result.msg is defined
  tags: ['configure']
```

### Detach objects and delete sites

```bash
ansible-playbook playbooks/site_management.yml --tag deconfigure --check
ansible-playbook playbooks/site_management.yml --tag deconfigure
ansible-playbook playbooks/site_management.yml --tag deconfigure --check
```

```yaml
- name: Deconfigure Sites (Detach Objects + Delete Sites)
  graphiant.naas.graphiant_sites:
    <<: *graphiant_client_params
    site_config_file: "sample_sites.yaml"
    operation: "deconfigure"
    detailed_logs: true
    state: absent
  register: deconfigure_result
  tags: ['deconfigure']

- name: Display Deconfigure Result
  ansible.builtin.debug:
    msg: "{{ deconfigure_result.msg }}"
  when: deconfigure_result is defined and deconfigure_result.msg is defined
  tags: ['deconfigure']
```

## Site-to-Site VPN

### Module: graphiant.naas.graphiant_site_to_site_vpn

Site-to-Site VPN supports static and BGP routing. Preshared keys and BGP MD5 passwords follow a unified vault precedence: **YAML non-null wins; vault fills `null`/absent fields**.

| Source | `presharedKey` | `md5Password` |
|---|---|---|
| YAML non-null | Used as-is (dev/local only; do not commit) | Used as-is |
| YAML `null` or absent + vault key found | Injected from vault | Injected from vault |
| YAML `null` or absent + no vault key | **ConfigurationError** (required) | `None` (no MD5 auth) |

**Validation (create):** before anything is applied, so also under `--check`, each VPN's references are checked: `localCircuit` must exist on the edge (`interface_management.yml --tags wan`), `lan` must be a LAN segment in the enterprise (`lan_segments_management.yml --tags configure`), and `vpnProfile`, when set, must be a global VPN profile (`site_to_site_vpn.yml --tags vpn_profiles`). A bad reference fails with a message that says how to create it and lists the valid names. Field formats and fixed value sets (for example `destinationAddress`, `ipsecLabel`) are validated by the SDK.

**Static `destinationPrefix`:** prefixes are only ever added. The device merges the pushed list into the tunnel's existing prefixes, and a static route that uses the tunnel as its next hop (`thirdPartyIpsecTunnel`) also shows up in that list. Create therefore treats the tunnel as unchanged when every prefix in the config is already on the device, in any order (a `/32` or `/128` host prefix matches the bare address the device returns), and `--diff` does not show the device's extra prefixes as removals. Removing a prefix from the config does **not** remove it from the device: deconfigure it with the static routes playbook (`static_routes_management.yml --tags deconfigure`, listing the prefix under the tunnel's LAN segment), or delete the VPN.

Vault keys match the VPN `name` field. Set `presharedKey: null` and `md5Password: null` in the YAML for production configs. See `configs/vault_secrets.yml.example` and `configs/sample_site_to_site_vpn.yaml`.

#### Vault setup

```bash
cp ansible_collections/graphiant/naas/configs/vault_secrets.yml.example ansible_collections/graphiant/naas/configs/vault_secrets.yml
export ANSIBLE_VAULT_PASSPHRASE="*************"
ansible-vault encrypt ansible_collections/graphiant/naas/configs/vault_secrets.yml --vault-password-file configs/vault-password-file.sh
```

#### Create Site-to-Site VPN

```bash
ansible-playbook playbooks/site_to_site_vpn.yml --tag create --check --vault-password-file configs/vault-password-file.sh
ansible-playbook playbooks/site_to_site_vpn.yml --tag create --check --diff --vault-password-file configs/vault-password-file.sh
ansible-playbook playbooks/site_to_site_vpn.yml --tag create --vault-password-file configs/vault-password-file.sh
```

The playbook configures VPN profiles, then creates the Site-to-Site VPN (see `site_to_site_vpn.yml`). Use `vault_site_to_site_vpn_keys` and `vault_bgp_md5_passwords` from vars loaded via `include_vars` from the encrypted `vault_secrets.yml`.

#### Delete Site-to-Site VPN

```bash
ansible-playbook playbooks/site_to_site_vpn.yml --tag delete --check --vault-password-file configs/vault-password-file.sh
ansible-playbook playbooks/site_to_site_vpn.yml --tag delete --check --diff --vault-password-file configs/vault-password-file.sh
ansible-playbook playbooks/site_to_site_vpn.yml --tag delete --vault-password-file configs/vault-password-file.sh
```

```yaml
- name: Delete Site-to-Site VPN
  graphiant.naas.graphiant_site_to_site_vpn:
    <<: *graphiant_client_params
    operation: delete
    site_to_site_vpn_config_file: "sample_site_to_site_vpn.yaml"
    detailed_logs: true
    state: absent
```

## Edge NTP Configuration

NTP configuration is pushed directly to devices using the device config API (similar to static routes).
This is **different from** global NTP objects
managed by `graphiant_global_config` (portal-wide objects under `/v1/global/config`).

See `configs/sample_device_ntp.yaml`.

### Playbook

You can also use the bundled playbook:

```bash
ansible-playbook playbooks/ntp_management.yml --tags configure --check
ansible-playbook playbooks/ntp_management.yml --tags configure --check --diff
ansible-playbook playbooks/ntp_management.yml --tags configure
ansible-playbook playbooks/ntp_management.yml --tags deconfigure --check
ansible-playbook playbooks/ntp_management.yml --tags deconfigure --check --diff
ansible-playbook playbooks/ntp_management.yml --tags deconfigure
```

### Configure NTP Module task

```yaml
- name: Configure device-level NTP objects
  graphiant.naas.graphiant_ntp:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: configure
    ntp_config_file: "sample_device_ntp.yaml"
    detailed_logs: true
  register: ntp_configure_result

- name: Display result message (includes detailed logs)
  ansible.builtin.debug:
    msg: "{{ ntp_configure_result.msg }}"
```

### Deconfigure NTP objects

Deconfigure deletes only the objects listed in the YAML (per device) by setting `config: null`.

```yaml
- name: Deconfigure device-level NTP objects
  graphiant.naas.graphiant_ntp:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: deconfigure
    ntp_config_file: "sample_device_ntp.yaml"
    detailed_logs: true
  register: ntp_deconfigure_result

- name: Display result message (includes detailed logs)
  ansible.builtin.debug:
    msg: "{{ ntp_deconfigure_result.msg }}"
```

## OSPFv2 Configuration

### Module: graphiant.naas.graphiant_ospfv2

`graphiant_ospfv2` manages OSPFv2 processes under `edge.segments.<segment>.ospfv2` (areas, per-area interfaces, redistribution). Reads `configs/sample_ospfv2.yaml`; **configure** builds the full area/interface/redistribution payload, **deconfigure** removes only the areas (by `name`) and redistribution entries (by `protocol`) listed in the YAML — other areas/redistribution on the same segment are left untouched.

**Prerequisites:** The following must be configured before running `ospfv2_management.yml`:

- **LAN segments** — run `lan_segments_management.yml --tag configure` first; each entry's `lanSegment` must match an existing segment name.
- **LAN interfaces** — run `interface_management.yml --tag lan` first; every `areas[].interfaces[].interfaceName` must already exist on that segment. The module does not pre-validate interface names against live device state (unlike `graphiant_edge_services`/`graphiant_dhcp_relay`) — an unknown interface name fails at the API, not in Ansible.
- **BGP peering** (only needed if you set `redistribution: - protocol: bgp`) — configure BGP first (`graphiant_bgp` / `bgp_peering_management.yml`); OSPF will accept the redistribution config regardless, but nothing is actually redistributed until BGP has routes to offer.

Idempotent: configure compares the desired process to existing device state per segment and skips the push when already matched (`changed: false`).

With `--check`, nothing is pushed; would-be payloads are logged with a `[check_mode]` prefix. With `--diff`, pending changes appear in Ansible `diff` (`before` / `after`) and `details.diff_plan`.

### Playbook

```bash
ansible-playbook playbooks/ospfv2_management.yml --tags configure --check
ansible-playbook playbooks/ospfv2_management.yml --tags configure --check --diff
ansible-playbook playbooks/ospfv2_management.yml --tags configure
ansible-playbook playbooks/ospfv2_management.yml --tags deconfigure --check
ansible-playbook playbooks/ospfv2_management.yml --tags deconfigure --check --diff
ansible-playbook playbooks/ospfv2_management.yml --tags deconfigure
```

### Configure OSPFv2

```yaml
- name: Configure OSPFv2
  graphiant.naas.graphiant_ospfv2:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: configure
    ospfv2_config_file: "sample_ospfv2.yaml"
    detailed_logs: true
    state: present
  register: ospfv2_configure_result

- name: Display result message (includes detailed logs)
  ansible.builtin.debug:
    msg: "{{ ospfv2_configure_result.msg }}"
```

### Deconfigure OSPFv2

Deconfigure removes only the areas (by `name`) and redistribution entries (by `protocol`) listed in the YAML — other OSPF config on the same segment is left in place.

```yaml
- name: Deconfigure OSPFv2
  graphiant.naas.graphiant_ospfv2:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: deconfigure
    ospfv2_config_file: "sample_ospfv2.yaml"
    detailed_logs: true
    state: absent
  register: ospfv2_deconfigure_result

- name: Display result message (includes detailed logs)
  ansible.builtin.debug:
    msg: "{{ ospfv2_deconfigure_result.msg }}"
```

## Static Routes

Static routes are managed under `edge.segments.<segment>.staticRoutes`.
See `configs/sample_static_route.yaml`.

**Prerequisites:** The following must be configured before running `static_routes_management.yml`:

- **LAN segments** — run `lan_segments_management.yml --tag configure` first; static routes are attached to named LAN segments.
- **LAN interfaces** — run `interface_management.yml --tag lan` first; LAN interfaces must exist on the segments before routes can be pushed.
- **WAN circuits/interfaces** (for `circuit` next hops) — run `interface_management.yml --tag wan` first; the API rejects routes that reference a circuit that does not exist on the device.
- **Site-to-Site VPN tunnels** (for `thirdPartyIpsecTunnel` next hops) — run `site_to_site_vpn.yml --tag create` first; tunnel interfaces must exist before routes that use them as the outgoing interface.

**Validation:** before anything is applied, so also under `--check`, each `lanSegment` must be configured on the edge (a segment exists on an edge once a LAN interface there is assigned to it). On `configure`, each next hop must reference something on that edge: an `interface` on the route's LAN segment together with a `nextHopAddress`, a `circuit`, or a `thirdPartyIpsecTunnel`; `interface: null0` (blackhole) needs neither. A bad reference fails with a message that says how to configure it (`interface_management.yml --tags lan` / `--tags wan`, `site_to_site_vpn.yml --tags create`) and lists the valid names. On `deconfigure`, a segment no longer on the edge is skipped as a no-op with a warning. Prefix, address and administrative-distance formats and ranges are validated by the SDK.

**Scope of deconfigure:** The `deconfigure` operation removes only the prefixes explicitly listed in the YAML file (per LAN segment). Routes added to the same segments by other modules (for example, `0.0.0.0/0` routes injected by the Site-to-Site VPN module's static routing config) are **not** touched. To remove those, list them in this playbook's `deconfigure` config (removing a prefix from the Site-to-Site VPN config does not remove it), delete the VPN (`site_to_site_vpn.yml --tag delete`), or remove them manually via the portal.

With `--check`, nothing is pushed; would-be payloads are logged with a `[check_mode]` prefix. With `--diff`, pending changes appear in Ansible `diff` (`before` / `after`) and `details.diff_plan`.

### Playbook

```bash
ansible-playbook playbooks/static_routes_management.yml --tags configure --check
ansible-playbook playbooks/static_routes_management.yml --tags configure --check --diff
ansible-playbook playbooks/static_routes_management.yml --tags configure
ansible-playbook playbooks/static_routes_management.yml --tags deconfigure --check
ansible-playbook playbooks/static_routes_management.yml --tags deconfigure --check --diff
ansible-playbook playbooks/static_routes_management.yml --tags deconfigure
```

### Configure static routes

```yaml
- name: Configure static routes
  graphiant.naas.graphiant_static_routes:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: configure
    static_routes_config_file: "sample_static_route.yaml"
    detailed_logs: true
  register: static_routes_configure_result

- name: Display result message (includes detailed logs)
  ansible.builtin.debug:
    msg: "{{ static_routes_configure_result.msg }}"
```

### Deconfigure static routes

Deconfigure deletes only the prefixes listed in the YAML (per segment).

```yaml
- name: Deconfigure static routes
  graphiant.naas.graphiant_static_routes:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: deconfigure
    static_routes_config_file: "sample_static_route.yaml"
    detailed_logs: true
  register: static_routes_deconfigure_result

- name: Display result message (includes detailed logs)
  ansible.builtin.debug:
    msg: "{{ static_routes_deconfigure_result.msg }}"
```

## Data Assurance Policies

### Module: graphiant.naas.graphiant_data_assurance

`graphiant_data_assurance` manages Data Assurance policies via the portal API. Policies can be supplied through a YAML config file (`configs/sample_data_assurance_policies.yaml`), directly through module parameters, or both. Two top-level lists, both optional and managed together:

- **`DataAssurancePolicies`** — assurance policies (include `flexAlgo`) and block-by-URL/app policies (omit `flexAlgo`), sent to `/v1/data/assurance/assurances/global`.
- **`ContentFilterPolicies`** — block-by-category policies, sent to `/v1/global/content-filters`; each blocks one or more domain `categories` with an optional `allowedUrlList`.

**Config sources:** provide the policies via the config file (`data_assurance_config_file`) and/or directly as the `DataAssurancePolicies` / `ContentFilterPolicies` module parameters — at least one source is required. The parameters mirror (and use the same names as) the config file's `DataAssurancePolicies` / `ContentFilterPolicies` entries. When both are given, the parameters are overlaid on the config file per policy `name`: a field set in the parameters overrides the config-file value, and a policy not present in the file is added. The same validation and idempotency apply regardless of source.

**configure** creates policies that don't exist and updates those that do; **deconfigure** deletes listed policies (the portal requires a policy to be unassigned from all sites before deletion, so the module first updates it to a detached config, then deletes it).

**Validation before push:** name-based fields are resolved and validated against live portal state, and the run fails with an error listing the available values when a name is not found:

- `flexAlgo` — validated against the enterprise flex-algos (`/v1/data/assurance/flex-algos`); omit for block/protection policies.
- `siteListName` — resolved to a site list ID.
- `lanNames` — each LAN segment name is validated against the enterprise's global LAN segments; omit or leave empty to apply to all segments.

App names under `apps` are also validated against the profile's bucket, and `isDomain` / `builtinAppId` / `customAppId` / `servers` are auto-filled from bucket telemetry when not provided.

Idempotent: configure compares the desired config against live portal state and skips the update when already matched (`changed: false`); deconfigure silently skips policies not found. With `--check`, nothing is pushed but `changed` reflects whether an apply would modify at least one policy. With `--diff`, pending per-policy changes appear in Ansible `diff` (`before` / `after`) and `details.diff_plan`.

### Playbook

```bash
ansible-playbook playbooks/data_assurance_management.yml --tags configure --check
ansible-playbook playbooks/data_assurance_management.yml --tags configure --check --diff
ansible-playbook playbooks/data_assurance_management.yml --tags configure
ansible-playbook playbooks/data_assurance_management.yml --tags deconfigure --check
ansible-playbook playbooks/data_assurance_management.yml --tags deconfigure --check --diff
ansible-playbook playbooks/data_assurance_management.yml --tags deconfigure
```

Pass the config file with `-e config_file=<file>`, or set the `DataAssurancePolicies` / `ContentFilterPolicies` vars to configure inline (at least one source is required).

### Configure Data Assurance policies (config file)

```yaml
- name: Configure Data Assurance policies
  graphiant.naas.graphiant_data_assurance:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: configure
    data_assurance_config_file: "sample_data_assurance_policies.yaml"
    detailed_logs: true
    state: present
  register: da_configure_result
  no_log: true

- name: Display result message (includes detailed logs)
  ansible.builtin.debug:
    msg: "{{ da_configure_result.msg }}"
```

### Configure Data Assurance policies (inline module parameters)

No config file — the policies are passed directly as module parameters:

```yaml
- name: Configure Data Assurance policies inline
  graphiant.naas.graphiant_data_assurance:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: configure
    DataAssurancePolicies:
      # Assurance policy — optimize path selection using a flex-algo.
      - name: assurance-policy-1
        useAllSites: true
        flexAlgo: test-all-cores
        apps:
          - name: tcp
            profileName: General_Assured
            useAllServers: true
      # Protection policy (By URL) — no flexAlgo; the app name is a domain.
      - name: block-policy-1
        useAllSites: true
        apps:
          - name: www.17ebook.com
            profileName: Unsecured_DIA_Risky
            useAllServers: true
    ContentFilterPolicies:
      # Protection policy (By category) — block domain categories by name.
      - name: block-gambling-and-malicious
        useAllSites: true
        categories:
          - Gambling
          - Malicious
        allowedUrlList:
          - "*.trusted-partner.com"
    detailed_logs: true
  register: da_configure_result
  no_log: true
```

> A config file and inline parameters can also be combined — the parameters override matching policies by `name` and add any policy not in the file (see the intro above).

### Deconfigure Data Assurance policies

```yaml
- name: Deconfigure Data Assurance policies
  graphiant.naas.graphiant_data_assurance:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: deconfigure
    data_assurance_config_file: "sample_data_assurance_policies.yaml"
    detailed_logs: true
    state: absent
  register: da_deconfigure_result
  no_log: true

- name: Display result message (includes detailed logs)
  ansible.builtin.debug:
    msg: "{{ da_deconfigure_result.msg }}"
```

## Device Lifecycle Management

### Module: graphiant.naas.graphiant_device_lifecycle

Matches the portal's **Maintain > Device Lifecycle** page: changes lifecycle state (`PUT /v1/devices/bringup`) and schedules/rolls back software upgrades (`PUT /v1/devices/upgrade/schedule`). Use `graphiant.naas.graphiant_device_lifecycle_info` (read-only) to just query status.

Three operations, selected with `operation` (always a module parameter — never settable in the config file, since one task run is always exactly one operation for the whole device list):

| Operation | Does | Idempotent skip |
|-----------|------|------------------|
| `change_state` | Sets `lifecycle_state`: `activated`/`staging`/`maintenance`/`deactivated`/`decommissioned` | Device already in that state is skipped. `decommissioned` is rejected unless the device is currently `deactivated` (matches the portal UI). |
| `schedule_upgrade` | Schedules a release channel (`release`: `Stable`/`Recommended`/`Latest`/`Custom`) via `upgrade_action` (`InstallActivate`/`Install`/`Activate`) | Device already resolved to be running the requested `release` is skipped; a device with no portal connectivity AND no schedule already in progress isn't scheduled either, but that one fails the task (see below). |
| `rollback` | Schedules `action: Activate` back to `upgradeSummary.lastRunningVersion` — always, there is no override | Device with no `lastRunningVersion` is skipped (nothing to roll back to) — the *only* skip; `lastRunningVersion` always differs from what's currently running, so there's no "already on this version" case, and `changed: true` on every device actually rolled back. |

All three read/write the same `device_lifecycle` config-file list (`configs/sample_device_lifecycle.yaml`) — one device entry can carry `lifecycle_state` **and** `release` at once, since each operation only looks at the field(s) it needs. `release` matches the portal's own "Change Release" dropdown exactly; `Custom` only resolves to anything for an enterprise that has a custom image enabled, and there is no way to target an arbitrary exact build string instead of a channel for either `schedule_upgrade` or `rollback`.

**Schedule-in-progress guard (`schedule_upgrade` and `rollback`):** a device whose existing `upgradeSummary.schedule.state` hasn't reached `Success`/`Failed` yet — including `Idle` — isn't (re-)scheduled, and lands in `schedule_in_progress_devices`. Submitting a new schedule while a prior one is still in progress can race the upgrade backend's own duplicate-request guard. This is a soft skip like the already-on-release/no-`lastRunningVersion` skips — it doesn't fail the task, since the device's prior schedule is itself still making progress toward the same goal. Checked **before** the connectivity guard below, since a device rebooting to activate its own in-flight upgrade always reads as disconnected during that window and must be reported as busy, not as a connectivity failure.

**`schedule_upgrade`'s connectivity guard:** a device whose portal Connectivity Status is Down (`ttConnCount` below 1/Impaired) and has no schedule already in progress isn't scheduled — there's no tunnel-terminator connection to deliver the upgrade over — and lands in `not_connected_devices`. Unlike the already-on-release skip above, this one fails the task even when other devices in the same batch were scheduled successfully; `msg` reads "Upgrade scheduled, but ..." when something else did go through, or "No devices were scheduled; ..." when this was the only device in the batch.

**Schedule completion poll timeout:** after a successful `schedule_upgrade`/`rollback`, the module polls every scheduled device's `upgradeSummary.schedule.state` in one shared loop for up to `schedule_completion_timeout` minutes (module-param only, whole batch) before reporting any still-in-progress device in `in_progress_devices` — a timeout, not a failure: `changed` and task success are unaffected. The outcome is genuinely unknown at that point (it could still reach `Success` or `Failed` after this task exits), so `msg` says so plainly instead of implying success (e.g. "Upgrade scheduled (action=...); outcome not yet confirmed for 1 device(s), still in progress: edge-1 — re-check later via graphiant_device_lifecycle_info").

Defaults to 15 minutes, since most upgrades complete within that window. Max 40, matching the upgrade backend's own worst-case ceiling for a single device's activation — raise it toward that ceiling for a large batch where devices may queue behind each other at the same site.

**Unknown devices:** a `device`/`config_file` entry naming a device not found via the portal fails the task before any `PUT` is sent — every unresolved device in the batch is collected and named together in one failure, not just the first one hit, so a config file with several bad names surfaces all of them in a single run.

**Unavailable release:** a `schedule_upgrade` `release` with no build in the enterprise's release catalog (typically `Custom` with no custom image enabled) fails the task before any `PUT` is sent, including under `--check` — every affected device is named together with the available releases. If the catalog can't be fetched or is empty, a `Custom` request fails (it can't be verified); the other releases are not checked.

**Whole-run settings vs. per-device settings:**
- `operation`, `upgrade_action`, `ts`, `schedule_completion_timeout` apply to the entire call (one `PUT` batches every device under a single action/time, and one poll loop waits for all of them) — module parameters only, not settable in the config file.
- `verify_for_insync` and `wait_for_completion` default from the module parameter (`true` unless set) but can be overridden per device in that device's own `device_lifecycle` entry — see `edge-2-sdktest` below.

**Polling:** `change_state` polls `portalStatus=Ready` after a mutation (`verify_for_insync`). `schedule_upgrade`/`rollback` first poll `upgradeSummary.schedule.state` to `Success`/`Failed` (`wait_for_completion`), then also poll `portalStatus=Ready` once a device's own schedule reaches `Success` — a `Success` schedule doesn't mean the portal has settled back to `Ready` yet. All polls and PUTs run concurrently across every targeted device, sharing one `GET /v1/edges-summary` per round regardless of device count. A device that fails any of these checks (`not_insync_devices`/`failed_devices`) fails the task even though the underlying change was already applied — see `configured_devices`/`completed_devices` for what went through.

**Release catalog and `--diff` (`schedule_upgrade`/`rollback`):** both operations resolve the requested `release` channel against `GET /v1/software/releases/summary` to find its current build, compared against each device's own `swVersion` to decide skip-vs-schedule. With `detailed_logs: true`, this catalog (`Release`/`Version`/`Name`) is logged as its own table right before the devices table, so the decision for every device is auditable without a separate manual query. `--check --diff` shows this resolved `before`/`after` build per device for both operations (falling back to just the release channel name when the catalog can't resolve a build for it).

### Playbook

```bash
# Change lifecycle state for devices listed in sample_device_lifecycle.yaml
ansible-playbook playbooks/device_lifecycle_management.yml --tags change_state --check --diff
ansible-playbook playbooks/device_lifecycle_management.yml --tags change_state

# Change lifecycle state for one device via module parameters (no config file)
ansible-playbook playbooks/device_lifecycle_management.yml --tags change_state_single \
  -e "portal_device_hostname=edge-1-sdktest" -e "lifecycle_state=staging"

# Schedule/roll back upgrades from the config file (add -e wait_for_completion=false to
# fire-and-forget instead of polling for completion)
ansible-playbook playbooks/device_lifecycle_management.yml --tags schedule_upgrade_config_file
ansible-playbook playbooks/device_lifecycle_management.yml --tags rollback_config_file

# Read-only status query
ansible-playbook playbooks/device_lifecycle_management.yml --tags get_summary_config_file
```

### Config file (`configs/sample_device_lifecycle.yaml`)

```yaml
device_lifecycle:
  - edge-1-sdktest:
      lifecycle_state: activated    # change_state
      release: "Latest"             # schedule_upgrade

  - edge-2-sdktest:
      lifecycle_state: staging
      verify_for_insync: false      # per-device override: skip the Ready poll for this one
      release: "Recommended"
      wait_for_completion: false    # per-device override: fire-and-forget this one's schedule

  - edge-3-sdktest:
      lifecycle_state: maintenance
      release: "Stable"
```

### Module task — change_state

```yaml
- name: Change device lifecycle state
  graphiant.naas.graphiant_device_lifecycle:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: change_state
    config_file: "sample_device_lifecycle.yaml"
    detailed_logs: true
  register: change_state_result

- name: Display result
  ansible.builtin.debug:
    msg: |
      {{ change_state_result.msg }}
      insync_devices={{ change_state_result.insync_devices }}
      not_insync_devices={{ change_state_result.not_insync_devices }}
```

### Module task — schedule_upgrade / rollback

```yaml
- name: Schedule an upgrade for devices from the config file
  graphiant.naas.graphiant_device_lifecycle:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: schedule_upgrade
    config_file: "sample_device_lifecycle.yaml"
    upgrade_action: "InstallActivate"   # whole-batch setting; module parameter only
    detailed_logs: true
  register: schedule_upgrade_result

- name: Display schedule_upgrade result
  ansible.builtin.debug:
    msg: |
      {{ schedule_upgrade_result.msg }}
      completed_devices={{ schedule_upgrade_result.completed_devices }}
      insync_devices={{ schedule_upgrade_result.insync_devices }}
      not_insync_devices={{ schedule_upgrade_result.not_insync_devices }}

- name: Roll back a single device to its previous running version
  graphiant.naas.graphiant_device_lifecycle:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: rollback
    device: "edge-1-sdktest"
  register: rollback_result
```

### Module: graphiant.naas.graphiant_device_lifecycle_info (read-only)

```yaml
- name: Get lifecycle/upgrade status for devices in the config file
  graphiant.naas.graphiant_device_lifecycle_info:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    config_file: "sample_device_lifecycle.yaml"
    detailed_logs: true
  register: status_result

- name: Show status
  ansible.builtin.debug:
    var: status_result.devices
```

> Named devices (via `device` or the config file) fail the task if not found; querying by `role` (or with no filter) just returns whatever exists.

## Data Exchange Workflows

### Step 1: Prerequisites

Data Exchange distinguishes two kinds of end customer (see
[docs.graphiant.com/docs/data-exchange](https://docs.graphiant.com/docs/data-exchange)):

- A **Graphiant customer** — a business that is also on the Graphiant network and can access the
  Graphiant Portal directly.
- A **Non-Graphiant customer** — a business with an unmanaged or third-party edge device. It
  connects via a Site-to-Site VPN Connection, with a separate tenant acting as **proxy tenant** on
  its behalf: the location where the service lands for any end customer using a third-party edge
  device.

Because of this, prerequisites are split across two tenants. Run the first block below in your
main tenant (the producer of the Data Exchange service); switch credentials and run the second
block in the proxy tenant that will host Non-Graphiant customers' Site-to-Site VPN Connections.

```bash
# ---- In the main tenant (producer) ----

# Create the LAN segments referenced by Data Exchange services (e.g. policy.serviceLanSegment)
ansible-playbook playbooks/de_workflows/00_dataex_lan_segments_prerequisites.yml -e config_file=sample_global_lan_segments.yaml --check
ansible-playbook playbooks/de_workflows/00_dataex_lan_segments_prerequisites.yml -e config_file=sample_global_lan_segments.yaml

# Configure LAN interfaces for producer edge devices
ansible-playbook playbooks/de_workflows/00_dataex_lan_interface_prerequisites.yml --check
ansible-playbook playbooks/de_workflows/00_dataex_lan_interface_prerequisites.yml

# Create Prefix Lists
ansible-playbook playbooks/complete_network_setup.yml --tag prefix_sets --check
ansible-playbook playbooks/complete_network_setup.yml --tag prefix_sets

# Create Graphiant filters to be used in Data Exchange Services
ansible-playbook playbooks/complete_network_setup.yml --tag graphiant_filters --check
ansible-playbook playbooks/complete_network_setup.yml --tag graphiant_filters
```

```bash
# ---- In the proxy tenant ----
export GRAPHIANT_USERNAME="proxy-tenant-username"

# Create the LAN segment(s) that consumer prefixes are advertised into on acceptance
# (policy.consumerLanSegments in the Step 5 acceptance config)
ansible-playbook playbooks/de_workflows/00_dataex_lan_segments_prerequisites.yml -e config_file=de_workflows_configs/sample_global_lan_segments.yaml --check
ansible-playbook playbooks/de_workflows/00_dataex_lan_segments_prerequisites.yml -e config_file=de_workflows_configs/sample_global_lan_segments.yaml

# Create the VPN profiles used for a Non-Graphiant customer's Site-to-Site VPN Connection
ansible-playbook playbooks/de_workflows/00_dataex_vpn_profile_prerequisites.yml --check
ansible-playbook playbooks/de_workflows/00_dataex_vpn_profile_prerequisites.yml
```

`config_file` is optional on all three `00_dataex_*` playbooks above — each falls back to its own
default sample file when omitted (see the playbook's header comment). Note that
`configs/sample_global_lan_segments.yaml` (producer-side: `lan-segment-1/2/3`, referenced by the
sample service configs in Step 2) and `configs/de_workflows_configs/sample_global_lan_segments.yaml`
(consumer-side: `customer-1-segment`, referenced by the sample acceptance config in Step 5) are
different files despite the similar name — pass whichever one matches what you're configuring in
each tenant.

### Step 2: Create Data Exchange Services

Data Exchange "Partner Services" come in two types, set via `serviceType` on each entry in
`data_exchange_services` (`type` is accepted as a legacy alias):

- `peering_service` (Peer to Peer): full network-level routing/segmentation with a partner — the
  default type.
- `client_to_server` (Client to Server): for providing partners with access to your organization's
  services. Requires a NAT pool per edge device of the selected site(s), configured under
  `policy.natTranslationMode`. **Requires edge devices on a software release greater than 2603** —
  creating a `client_to_server` service against an older edge fails server-side with
  `client_to_server requires a release greater than 2603`; upgrade the edge first.

```bash
# peering_service (default sample config)
ansible-playbook playbooks/de_workflows/01_dataex_create_services.yml -e config_file=de_workflows_configs/sample_data_exchange_services.yaml --check
ansible-playbook playbooks/de_workflows/01_dataex_create_services.yml -e config_file=de_workflows_configs/sample_data_exchange_services.yaml

# client_to_server
ansible-playbook playbooks/de_workflows/01_dataex_create_services.yml -e config_file=de_workflows_configs/sample_data_exchange_services_client_to_server.yaml --check
ansible-playbook playbooks/de_workflows/01_dataex_create_services.yml -e config_file=de_workflows_configs/sample_data_exchange_services_client_to_server.yaml
```

To create `peering_service` Data Exchange services

```yaml
- name: Create Data Exchange Services
  graphiant.naas.graphiant_data_exchange:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: create_services
    config_file: "de_workflows_configs/sample_data_exchange_services.yaml"
    # config_file: "de_workflows_configs/sample_data_exchange_services_scale.yaml" # Scale testing
    # config_file: "de_workflows_configs/sample_data_exchange_services_scale2.yaml" # Scale testing2
    detailed_logs: true
  register: create_services_result

- name: Display services creation detailed result
  ansible.builtin.debug:
    msg: "{{ create_services_result.msg }}"
```

To create a `client_to_server` Data Exchange service (NAT pools)

```yaml
- name: Create a client_to_server Data Exchange service
  graphiant.naas.graphiant_data_exchange:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: create_services
    config_file: "de_workflows_configs/sample_data_exchange_services_client_to_server.yaml"
    detailed_logs: true
  register: create_c2s_result
```

See `de_workflows_configs/sample_data_exchange_services_client_to_server.yaml` for the full
`natTranslationMode.centralized.prefixes` shape — keys are edge device names (resolved to device
IDs), values are the NAT pool prefixes for that edge. Before creating, the module validates:

- A NAT pool prefix is provided for every edge device of the selected site(s), and each site
  actually belongs to `serviceLanSegment`, and each NAT device actually belongs to one of the
  selected sites (checked via the portal's site/device topology).
- Every prefix (`prefixTags` and NAT pool prefixes) is a properly-aligned CIDR network address —
  e.g. `162.131.7.68/31` is valid, `162.131.7.69/31` is not (host bits set), matching the same
  check the portal UI applies.
- NAT pool prefixes are unique across devices — reusing the same prefix on two edges is rejected
  with a clear per-device error instead of the API's generic "Duplicate entry" message.

Any failure raises a `ConfigurationError` naming the site/device/LAN-segment involved, before any
API call is made.

To list Data Exchange services (both types)

```yaml
- name: Get Data Exchange services summary
  graphiant.naas.graphiant_data_exchange_info:
    <<: *graphiant_client_params
    query: services_summary
    detailed_logs: true
  register: services_summary

- name: Display services summary
  ansible.builtin.debug:
    msg: "{{ services_summary.msg }}"
```

The summary table includes a `Type` column (`peering_service` or `client_to_server`) alongside ID,
Service Name, Status, Role, and Customers.

### Step 2b: Update Data Exchange Services

`update_services` changes an **existing** service in place; use `create_services` for new
services. What can be changed depends on the service's `serviceType`:

- `peering_service`: only `policy.prefixTags` — at least one prefix must remain.
- `client_to_server`: `policy.prefixTags` and/or `policy.natTranslationMode` — at least one of the
  two must be provided. Any field left out is read from the existing service and preserved as-is.
  The same NAT pool validations from `create_services` (CIDR alignment, per-device uniqueness,
  site/LAN-segment/device membership) apply here too.

```bash
# peering_service prefixTags
ansible-playbook playbooks/de_workflows/01b_dataex_update_services.yml -e config_file=de_workflows_configs/sample_data_exchange_services_update.yaml --check --diff
ansible-playbook playbooks/de_workflows/01b_dataex_update_services.yml -e config_file=de_workflows_configs/sample_data_exchange_services_update.yaml

# client_to_server prefixTags/natTranslationMode
ansible-playbook playbooks/de_workflows/01b_dataex_update_services.yml -e config_file=de_workflows_configs/sample_data_exchange_services_client_to_server_update.yaml --check --diff
ansible-playbook playbooks/de_workflows/01b_dataex_update_services.yml -e config_file=de_workflows_configs/sample_data_exchange_services_client_to_server_update.yaml
```

To update a `peering_service`'s prefixTags

```yaml
- name: Update Data Exchange Services (peering_service prefixTags)
  graphiant.naas.graphiant_data_exchange:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: update_services
    config_file: "de_workflows_configs/sample_data_exchange_services_update.yaml"
    detailed_logs: true
  register: update_services_result

- name: Display update result
  ansible.builtin.debug:
    msg: "{{ update_services_result.msg }}"
```

To update a `client_to_server` service's prefixTags and/or NAT pools

```yaml
- name: Update Data Exchange Services (client_to_server prefixTags/natTranslationMode)
  graphiant.naas.graphiant_data_exchange:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: update_services
    config_file: "de_workflows_configs/sample_data_exchange_services_client_to_server_update.yaml"
    detailed_logs: true
  register: update_c2s_result
```

Both operations are idempotent: re-running with the same config reports `changed: false` and skips.

**Detecting drift without `update_services`:** running `create_services` with `--check --diff`
against an already-existing service compares its current `prefixTags` (and, for
`client_to_server`, `natTranslationMode`) against the config file and reports drift instead of
silently skipping:

```
Drift detected in 1 service(s): de-service-1. prefixTags differ from current state. Use
update_services to apply changes.
```

This is a preview only — no changes are made by `create_services` in this case; use
`update_services` (as above) to actually apply them.

### Step 3: Create Data Exchange Customers

Each customer's `type` is `non_graphiant_peer` (default; connects via a Site-to-Site VPN
Connection on acceptance — see `sample_data_exchange_customers.yaml`) or `graphiant_peer` (already
on the Graphiant network, no VPN needed — see `sample_data_exchange_customers_graphiant_peer.yaml`
and Step 5's Graphiant-customer note below).

```bash
# Dry-run (validates config)
ansible-playbook playbooks/de_workflows/02_dataex_create_customers.yml --check

# Dry-run with diff: shows which customers would be created, and detects adminEmails drift on existing customers
ansible-playbook playbooks/de_workflows/02_dataex_create_customers.yml --check --diff

# Apply
ansible-playbook playbooks/de_workflows/02_dataex_create_customers.yml

# Custom config file
ansible-playbook playbooks/de_workflows/02_dataex_create_customers.yml \
  -e config_file=de_workflows_configs/sample_data_exchange_customers.yaml
```

> **Drift detection**: running with `--check --diff` compares the desired `invite.adminEmails` list (`invite.adminEmail`, singular, is also accepted) against the current portal state for existing customers. If they differ, a diff is shown with a note to use `update_customers` to apply the change.

To create Data Exchange Customers

```yaml
- name: Create Data Exchange customers
  graphiant.naas.graphiant_data_exchange:
    <<: *graphiant_client_params
    operation: create_customers
    config_file: "de_workflows_configs/sample_data_exchange_customers.yaml"
    # config_file: "de_workflows_configs/sample_data_exchange_customers_scale.yaml" # Scale testing
    # config_file: "de_workflows_configs/sample_data_exchange_customers_scale2.yaml" # Scale testing2
    detailed_logs: true
  register: create_customers_result

- name: Display customers creation result
  ansible.builtin.debug:
    msg: "{{ create_customers_result.msg }}"
```

To list Data Exchange Customers

```yaml
- name: Get Data Exchange customers summary
  graphiant.naas.graphiant_data_exchange_info:
    <<: *graphiant_client_params
    query: customers_summary
    detailed_logs: true
  register: customers_summary

- name: Display customers summary
  ansible.builtin.debug:
    msg: "{{ customers_summary.msg }}"
```

### Step 3b: Update Data Exchange Customers

`update_customers` changes `invite.adminEmails` on an **existing** customer; use `create_customers`
for new customers. Idempotent: re-running with the same emails reports `changed: false`.

```bash
# Preview changes before applying
ansible-playbook playbooks/de_workflows/02b_dataex_update_customers.yml --check --diff
# Apply
ansible-playbook playbooks/de_workflows/02b_dataex_update_customers.yml
```

```yaml
- name: Update Data Exchange customers
  graphiant.naas.graphiant_data_exchange:
    <<: *graphiant_client_params
    operation: update_customers
    config_file: "de_workflows_configs/sample_data_exchange_customers_update.yaml"
    detailed_logs: true
  register: update_customers_result

- name: Display update result
  ansible.builtin.debug:
    msg: "{{ update_customers_result.msg }}"
```

### Step 4: Match Services to Customers

```bash
export GRAPHIANT_CONFIGS_PATH=$(pwd)/ansible_collections/graphiant/naas/configs/
ansible-playbook playbooks/de_workflows/03_dataex_match_services_to_customers.yml --check
ansible-playbook playbooks/de_workflows/03_dataex_match_services_to_customers.yml

# Custom config file
ansible-playbook playbooks/de_workflows/03_dataex_match_services_to_customers.yml \
  -e config_file=de_workflows_configs/sample_data_exchange_matches.yaml
```

> Match responses (including `match_id`) are automatically saved to `de_workflows_configs/output/sample_data_exchange_matches_responses_latest.json`. This file is used in Step 5 when the service is not yet visible via API in the consumer tenant.

```yaml
- name: Match Data Exchange services to customers
  graphiant.naas.graphiant_data_exchange:
    <<: *graphiant_client_params
    operation: match_service_to_customers
    config_file: "de_workflows_configs/sample_data_exchange_matches.yaml"
    # config_file: "de_workflows_configs/sample_data_exchange_matches_scale.yaml" # Scale testing
    # config_file: "de_workflows_configs/sample_data_exchange_matches_scale2.yaml" # Scale testing2
    # config_file: "de_workflows_configs/sample_data_exchange_matches_client_to_server.yaml" # client_to_server
    detailed_logs: true
  register: match_result

- name: Display match result
  ansible.builtin.debug:
    msg: "{{ match_result.msg }}"
```

For `peering_service`, each entry needs `natTranslationMode.peerToPeer.prefixes` (a flat `nat` list
is also accepted as a legacy alias). For `client_to_server`, use `consumerPrefixes` instead — no NAT
translation is configured at match time (see `sample_data_exchange_matches_client_to_server.yaml`).

### Step 5: Accept Invitations (in the proxy/consumer tenant)

> **Recommended shape**: the config file structure mirrors the API payload directly — everything
> nests under a top-level `policy` key. The old flat structure (top-level `siteInformation`, `nat`,
> `policy` as a list, `siteToSiteVpn`) is still accepted — auto-detected and translated internally,
> the same backward-compatible alias pattern used elsewhere in this module (not a breaking change).
> See `sample_data_exchange_acceptance.yaml` for the recommended shape and
> `sample_data_exchange_acceptance_legacy.yaml` for the old shape and key mapping.

`matches_file` is **optional**:
- **Omit it** when the service is already visible in the consumer tenant via API (e.g. after a previous acceptance or if the producer has already shared it). This is the common case for idempotent re-runs.
- **Provide it** when the service is not yet visible via API — typically during a `--check` dry-run before the first acceptance, or in environments where the producer has not yet shared the service. The file is saved by Workflow 3 (Step 4) at `de_workflows_configs/output/<matches>_responses_latest.json`.

**Secrets setup** (for BGP MD5 password and custom PSKs):

Secrets are passed to the module in memory only — never written to disk. Sensitive arguments are declared `no_log=True` in the module and masked in library logs.
Use any secrets store: fetch the values and pass them as module params. See
`configs/vault_secrets.yml.example` for the expected dict structure.

Vault is **optional** — if the vault file is absent the task is skipped gracefully:
`md5Password` stays `null` (no BGP MD5 auth); PSKs are auto-filled by the API.

**Ansible Vault** (built-in option):

```bash
# The playbook looks for the vault file at configs/de_workflows_configs/vault_secrets.yml by default.
# Override with: -e vault_secrets_file=/path/to/your/vault_secrets.yml
cp ansible_collections/graphiant/naas/configs/vault_secrets.yml.example \
   ansible_collections/graphiant/naas/configs/de_workflows_configs/vault_secrets.yml
# Edit vault_secrets.yml: set vault_data_exchange_bgp_md5_passwords and vault_data_exchange_psk
export ANSIBLE_VAULT_PASSPHRASE="your-passphrase"
ansible-vault encrypt ansible_collections/graphiant/naas/configs/de_workflows_configs/vault_secrets.yml \
  --vault-password-file configs/vault-password-file.sh
```

**Other secrets stores** (HashiCorp Vault, AWS Secrets Manager, etc.): pre-fetch secrets and pass
`vault_data_exchange_bgp_md5_passwords` / `vault_data_exchange_psk` as extra vars to the playbook.

Secrets precedence: **YAML non-null wins; secrets store fills `null`/absent fields**:

| Field | YAML non-null | YAML `null` + vault key found | YAML `null` + no vault key |
|---|---|---|---|
| `md5Password` | Used as-is | Injected from vault | `None` (no MD5 auth) |
| `psk` (per tunnel) | Used as-is | Injected from vault | API auto-fills |

```bash
export GRAPHIANT_USERNAME="proxy-tenant-username"

# Dry-run without matches_file (works if service is already visible via API)
ansible-playbook playbooks/de_workflows/07_dataex_accept_invitation.yml --check

# Dry-run with matches_file (required when service is not yet visible via API)
ansible-playbook playbooks/de_workflows/07_dataex_accept_invitation.yml --check \
  -e matches_file=de_workflows_configs/output/sample_data_exchange_matches_responses_latest.json

# Apply (matches_file optional; omit to use API lookup, or provide explicitly)
ansible-playbook playbooks/de_workflows/07_dataex_accept_invitation.yml \
  -e matches_file=de_workflows_configs/output/sample_data_exchange_matches_responses_latest.json

# Apply with vault secrets (BGP MD5, custom PSKs)
ansible-playbook playbooks/de_workflows/07_dataex_accept_invitation.yml \
  -e matches_file=de_workflows_configs/output/sample_data_exchange_matches_responses_latest.json \
  --vault-password-file configs/vault-password-file.sh

# Custom config file
ansible-playbook playbooks/de_workflows/07_dataex_accept_invitation.yml \
  -e config_file=de_workflows_configs/sample_data_exchange_acceptance.yaml \
  -e matches_file=de_workflows_configs/output/sample_data_exchange_matches_responses_latest.json
```

> **Tip**: if the `--check` run fails with "Service not found via API", the error message shows the exact `-e matches_file=...` path to pass. The matches file is saved by Step 4 in the `output/` subdirectory next to your config file.

```yaml
- name: Accept Data Exchange service invitation
  graphiant.naas.graphiant_data_exchange:
    <<: *graphiant_client_params
    operation: accept_invitation
    config_file: "de_workflows_configs/sample_data_exchange_acceptance.yaml"
    # matches_file is optional. When provided, match_id is resolved from the file (with API
    # fallback if the entry is missing). When omitted, match_id is resolved entirely via API
    # (works as long as the service is visible to the consumer tenant).
    # Pass via: -e matches_file=de_workflows_configs/output/sample_data_exchange_matches_responses_latest.json
    matches_file: "{{ matches_file | default(omit) }}"
    # Scale testing
    # config_file: "de_workflows_configs/sample_data_exchange_acceptance_scale.yaml"
    # matches_file: "de_workflows_configs/output/sample_data_exchange_matches_scale_responses_latest.json"
    # Scale testing2
    # config_file: "de_workflows_configs/sample_data_exchange_acceptance_scale2.yaml"
    # matches_file: "de_workflows_configs/output/sample_data_exchange_matches_scale2_responses_latest.json"
    # client_to_server (same shape, but omits policy.natTranslationMode)
    # config_file: "de_workflows_configs/sample_data_exchange_acceptance_client_to_server.yaml"
    # matches_file: "de_workflows_configs/output/sample_data_exchange_matches_client_to_server_responses_latest.json"
    # Legacy flat shape (still supported; auto-translated internally — see that file's header)
    # config_file: "de_workflows_configs/sample_data_exchange_acceptance_legacy.yaml"
    # matches_file: "de_workflows_configs/output/sample_data_exchange_matches_responses_latest.json"
    detailed_logs: true
  register: accept_result

- name: Display acceptance result
  ansible.builtin.debug:
    msg: "{{ accept_result.result_msg }}"
```

> **After acceptance**: Graphiant automatically emails the non-Graphiant end customer with a temporary password and a security profile download (their VPN tunnel credentials). No further action is needed from the proxy tenant.

> **Graphiant customer** (`type: graphiant_peer`, Step 3): omit `policy.siteToSiteVpn` entirely
> from the acceptance config — no Site-to-Site VPN Connection is needed, so a `vpnProfile` isn't
> required either. The module confirms this from the customer's `type` before proceeding without
> one; accepting for a `non_graphiant_peer` customer with `siteToSiteVpn` missing fails instead. See
> `sample_data_exchange_acceptance_graphiant_peer_client_to_server.yaml`,
> `sample_data_exchange_customers_graphiant_peer.yaml`, and
> `sample_data_exchange_services_graphiant_peer_client_to_server.yaml` for a full worked example
> (service created in the proxy tenant, accepted in the main tenant).

#### Config file: Site-to-Site VPN with `ipsecGatewayPeers`

Use `ipsecGatewayPeers` for all new configs (requires `graphiant_sdk >= 26.6.0`); the legacy `ipsecGatewayDetails` key is still accepted for single-peer backward compatibility.

Each `remotePeers` entry is one customer VPN device. Graphiant provisions one IPSec interface per peer on **every** gateway device at the site (`tunnel1` → gw-device-1, `tunnel2` → gw-device-2). Interface naming: `{ipsecGatewayPeers.name}-{peer.name}`. Leave `insideIpv4Cidr`, `psk`, and `localIkePeerIdentity` as `null` — the playbook auto-fills them from the portal APIs.

```yaml
policy:                        # everything nests under "policy" (matches the API payload)
  # ... sites, natTranslationMode, consumerLanSegments — see sample_data_exchange_acceptance.yaml
  siteToSiteVpn:
    ipsecGatewayPeers:
      name: "s2s-FinanceInc"      # prefix for interface names: s2s-FinanceInc-peer-1, ...
      routing:
        bgp:                       # shared across all peers
          peerAsn: 65501
          # ... see sample_data_exchange_acceptance.yaml for full BGP config
      remotePeers:
        - name: "peer-1"
          destinationAddress: "0.0.0.0"   # customer WAN IP; 0.0.0.0 = wildcard
          mtu: 1400
          tcpMss: 1360
          remoteIkePeerIdentity: "0.0.0.0"
          ikeInitiator: false
          tunnel1: { insideIpv4Cidr: null, insideIpv6Cidr: null, psk: null, localIkePeerIdentity: null }
          tunnel2: { insideIpv4Cidr: null, insideIpv6Cidr: null, psk: null, localIkePeerIdentity: null }
          vpnProfile: "vpnprofile-global-test"
        - name: "peer-2"           # add peer-3, peer-4, ... as needed
          # ... same structure as peer-1
    region: "us-central-1 (Chicago)"
    emails: ["finance@financeinc.com"]
```

> **HTTP 500 "must include IPSec gateway details"** — two causes: (1) **Old SDK** (`<= 26.5.0`): `ipsecGatewayPeers` is silently dropped by `.to_dict()` — upgrade to `graphiant_sdk >= 26.6.0` and check the `SDK-serialized payload` log to confirm. (2) **Config missing both keys**: add `ipsecGatewayPeers` or `ipsecGatewayDetails` under `siteToSiteVpn`.

### Cleanup - Delete Data Exchange Customers

```bash
# Dry-run (validates config)
ansible-playbook playbooks/de_workflows/04_dataex_delete_customers.yml --check

# Apply
ansible-playbook playbooks/de_workflows/04_dataex_delete_customers.yml

# Custom config file
ansible-playbook playbooks/de_workflows/04_dataex_delete_customers.yml \
  -e config_file=de_workflows_configs/sample_data_exchange_customers.yaml
```

```yaml
- name: Delete Data Exchange customers
  graphiant.naas.graphiant_data_exchange:
    <<: *graphiant_client_params
    operation: delete_customers
    config_file: "{{ config_file | default('de_workflows_configs/sample_data_exchange_customers.yaml') }}"
    detailed_logs: true
  register: delete_customers_result

- name: Display delete customers result
  ansible.builtin.debug:
    msg: "{{ delete_customers_result.msg }}"
```

### Cleanup - Delete Data Exchange Services

```bash
ansible-playbook playbooks/de_workflows/05_dataex_delete_services.yml --check
ansible-playbook playbooks/de_workflows/05_dataex_delete_services.yml
```

```yaml
- name: Delete Data Exchange services
  graphiant.naas.graphiant_data_exchange:
    <<: *graphiant_client_params
    operation: delete_services
    config_file: "de_workflows_configs/sample_data_exchange_services.yaml"
    # config_file: "de_workflows_configs/sample_data_exchange_services_scale.yaml" # Scale testing
    # config_file: "de_workflows_configs/sample_data_exchange_services_scale2.yaml" # Scale testing2
    detailed_logs: true
  register: delete_services_result

- name: Display delete services result
  ansible.builtin.debug:
    msg: "{{ delete_services_result.msg }}"
```

## Local Extranet Workflows

Local Extranet shares a LAN segment (VRF) with other LAN segments across sites/branches within the
**same** enterprise — unlike [Data Exchange Workflows](#data-exchange-workflows) (cross-enterprise
B2B peering with producer/customer/match/invitation entities), it is a flat, single-resource policy
CRUD with no counterpart enterprise involved. After a successful create or update, the policy is
automatically pushed to devices (equivalent to the `/v1/extranets/{id}/apply` API) — there is no
separate "apply" operation to run.

### Step 1: Create Local Extranet policies

```bash
ansible-playbook playbooks/local_extranet_management.yml --tags create --check --diff
ansible-playbook playbooks/local_extranet_management.yml --tags create
```

```yaml
- name: Create Local Extranet policies
  graphiant.naas.graphiant_local_extranet:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: create_policies
    config_file: "sample_local_extranet_policies.yaml"
    detailed_logs: true
  register: create_policies_result

- name: Display policy creation result
  ansible.builtin.debug:
    msg: "{{ create_policies_result.msg }}"
```

Each policy entry requires `name`, `sharedSegment` (LAN segment name shared with other
segments), and `targetSegments` (list of LAN segment names allowed to consume it). Optional
`source` and `branches` blocks scope the shared-segment side and consuming side, respectively.
Optional `source.sites`/`branches.sites` scope which
sites participate, resolved from names to IDs automatically; `excludedDevices` is optional and
defaults to an empty list when omitted. `type` is not
configurable and is not exposed in the portal UI either. Its required wire
value differs by operation, confirmed against live captures: `create_policies` sends the string
`"enterprise"` (a numeric string like `"2"`, matching the portal's own create request, also lets
create succeed but produces a policy the list endpoint's `?type=enterprise` filter — what the
portal UI's own list view queries — can't find); `update_policies` sends the raw JSON integer `2`
via a direct API call, since the same string value (or omitting `type` entirely) fails update with
a backend foreign-key constraint violation, and only a genuine integer (confirmed via the portal
UI's own successful update request) satisfies it.

Existence checks for `create_policies`/`update_policies`/`delete_policies` and the info module's
`policies_summary`/`policy_device_status` never filter by `type` — only the portal UI's own list
view does. A policy with an unexpected `type` (e.g. one left over from before this was fixed)
would otherwise be invisible to a type-filtered lookup while still blocking a fresh create under
the same name via the backend's (enterpriseId, name) uniqueness constraint — an unrecoverable
deadlock. This module avoids that by always seeing every policy regardless of `type`.

Optional `source.prefixSet`/`branches.prefixSet` restricts which prefixes from the shared segment
are advertised (omit entirely to share all prefixes). Each `entries` item needs `ipPrefix`;
`maskLower`/`maskUpper` are optional and further restrict `ipPrefix` to only the subnets within
that mask-length range (matches the portal UI's Exact/Range/Less & Equal/Greater & Equal rule
dropdown). Defaults depend on which are given: neither given → both default to `ipPrefix`'s own
mask length (exact match); only `maskUpper` given → `maskLower` defaults to `ipPrefix`'s own mask
length; only `maskLower` given → `maskUpper` defaults to 32; both given → used as-is. `ipPrefix`
(and `manual.prefixes`, if used) are validated as properly-aligned CIDR network addresses, the
same check used by Data Exchange's `prefixTags`.

On `update_policies`, the existing prefix-set object's `id` is automatically carried over from the
current policy so the update modifies it in place — omitting it causes the backend to treat the
request as creating a new prefix-set with the same name, which fails with "Prefix-set already
exists" (confirmed via a live update).

An existing policy (matched by `name`) is skipped (idempotent). Optional `targetDevices` (device
names) controls which devices the policy is pushed to on apply; when omitted, the API applies the
policy to all applicable devices.

### Step 2: Update Local Extranet policies

Unlike Data Exchange (where only a single field is mutable per service type), the full policy is
mutable here. The policy must already exist; use `create_policies` for new policies.

`sample_local_extranet_policies_update.yaml` has the same policy `name` as
`sample_local_extranet_policies.yaml`, with a `maskLower`/`maskUpper` range restriction added to
the `source.prefixSet` entry:

```bash
ansible-playbook playbooks/local_extranet_management.yml --tags update --check --diff
ansible-playbook playbooks/local_extranet_management.yml --tags update
```

```yaml
- name: Update Local Extranet policies
  graphiant.naas.graphiant_local_extranet:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: update_policies
    config_file: "sample_local_extranet_policies_update.yaml"
    detailed_logs: true
  register: update_policies_result
```

### Step 3: Query policies and device status

```bash
ansible-playbook playbooks/local_extranet_management.yml --tags query
```

```yaml
- name: Get Local Extranet policies summary
  graphiant.naas.graphiant_local_extranet_info:
    <<: *graphiant_client_params
    query: policies_summary
    detailed_logs: true
  register: policies_summary

- name: Get device rollout status for a policy
  graphiant.naas.graphiant_local_extranet_info:
    <<: *graphiant_client_params
    query: policy_device_status
    policy_name: "local-extranet-policy-1"
    detailed_logs: true
  register: device_status
```

`lan_segments_usage` and `nat_usage` queries are also available for monitoring LAN segment and NAT
pool consumption — see `graphiant_local_extranet_info` module docs (`ansible-doc
graphiant.naas.graphiant_local_extranet_info`) for details.

### Step 4: Delete Local Extranet policies

```bash
ansible-playbook playbooks/local_extranet_management.yml --tags delete
```

```yaml
- name: Delete Local Extranet policies
  graphiant.naas.graphiant_local_extranet:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: delete_policies
    config_file: "sample_local_extranet_policies.yaml"
  register: delete_policies_result
```

A policy not found by `name` is skipped (idempotent).

## Public VIF Workflows

Public VIF ("local data exchange") exposes a producer LAN segment (VRF) on Graphiant-managed
gateway appliances, in a chosen region/storage provider, to one or more consumer LAN segments.
Unlike [Local Extranet Workflows](#local-extranet-workflows) and Data Exchange, there is no
separate apply/rollout step — the gateway appliances host the service directly once created. Also
unlike Local Extranet, `update_services` is a full PUT replace, not a merge: any field,
`gatewayBgpNeighbors` entry, `consumerLanSegments` entry, or `natPrefixStrategy` entry omitted from
the update config is removed from the live service, and every update reports `changed: true`
unconditionally — there is no live-state comparison before the push.

### Step 1: Create Public VIF services

```bash
ansible-playbook playbooks/public_vif_management.yml --tags create --check --diff
ansible-playbook playbooks/public_vif_management.yml --tags create
```

```yaml
- name: Create Public VIF services
  graphiant.naas.graphiant_public_vif:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: create_services
    config_file: "sample_public_vif_services.yaml"
    vault_public_vif_bgp_md5_passwords: "{{ vault_public_vif_bgp_md5_passwords | default({}) }}"
    detailed_logs: true
  register: create_services_result

- name: Display service creation result
  ansible.builtin.debug:
    msg: "{{ create_services_result.msg }}"
```

Each service entry requires `serviceName`, `lanSegment` (producer LAN segment name, resolved to
ID), `region` (name, resolved to ID), and `storageProvider`; at least one `gatewayBgpNeighbors`
entry (keyed by gateway device name or raw device ID); a matching `natPrefixStrategy` entry for
every `gatewayBgpNeighbors` key (device name/ID → advertised public CIDR — always sent as
centralized NAT); and at least one `consumerLanSegments` entry (keyed by consumer LAN segment
name). Optional `coveringPrefixes` restricts which prefixes are advertised over the Public VIF
(validated as proper CIDR network addresses); optional `advertisement.sites`/
`advertisement.siteLists` scopes which sites may consume the service — omitting `advertisement`
entirely allows advertisement to all symmetric sites.

Before a service is created (or updated), three checks run against live device state so a bad
reference fails fast instead of silently targeting the wrong gateway/VRF: every
`gatewayBgpNeighbors` key must be a gateway appliance actually provisioned for the resolved
region/storageProvider; each neighbor's `localInterface` must be a real subinterface already
configured on that device (a main interface, e.g. `GigabitEthernet6/0/0` without a VLAN suffix, is
not valid here); and the resolved `lanSegment` must already be configured on those same gateway
devices.

A neighbor's `md5Password` can be a plain string in the YAML, or left `null`/omitted so it's filled
from `vault_public_vif_bgp_md5_passwords` (keyed by service name, then by the same device
name/ID used as the `gatewayBgpNeighbors` key) — the YAML value always wins over the vault when
both are present. Regardless of source, `md5Password` is redacted as `********` in logs and
`--diff` output.

An existing service (matched by `serviceName`) is skipped (idempotent).

### Step 2: Update Public VIF services

`sample_public_vif_services_update.yaml` carries `gateway-1` over unchanged from the create sample
and adds a second, fully-configured `gatewayBgpNeighbors` entry (`gateway-2`) — since this is a
full replace, omitting an existing neighbor (or a `consumerLanSegments`/`natPrefixStrategy` entry)
from the update payload would remove it from the live service.

```bash
ansible-playbook playbooks/public_vif_management.yml --tags update --check --diff
ansible-playbook playbooks/public_vif_management.yml --tags update
```

```yaml
- name: Update Public VIF services
  graphiant.naas.graphiant_public_vif:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: update_services
    config_file: "sample_public_vif_services_update.yaml"
    vault_public_vif_bgp_md5_passwords: "{{ vault_public_vif_bgp_md5_passwords | default({}) }}"
    detailed_logs: true
  register: update_services_result
```

The service must already exist; use `create_services` for new services. Unlike Local Extranet's
update, there is no live-state comparison here — the full resolved payload is always pushed and
`changed: true` is always reported, so `--diff` shows an empty `before` and the full payload as
`after`.

### Step 3: Query services

```bash
ansible-playbook playbooks/public_vif_management.yml --tags query
```

```yaml
- name: Get Public VIF services summary
  graphiant.naas.graphiant_public_vif_info:
    <<: *graphiant_client_params
    query: services_summary
    detailed_logs: true
  register: services_summary_result

- name: Get details for a Public VIF service
  graphiant.naas.graphiant_public_vif_info:
    <<: *graphiant_client_params
    query: service_details
    service_name: "pvif-service-1"
    detailed_logs: true
  register: service_details_result
```

### Step 4: Delete Public VIF services

```bash
ansible-playbook playbooks/public_vif_management.yml --tags delete
```

```yaml
- name: Delete Public VIF services
  graphiant.naas.graphiant_public_vif:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: delete_services
    config_file: "sample_public_vif_services.yaml"
  register: delete_services_result
```

A service not found by `serviceName` is skipped (idempotent).

## Gateway Services

`graphiant_gateway_services` manages Graphiant Gateway Services via `POST/PUT/DELETE /v1/gateways`.
A single YAML config file (`sample_gateway_services_config.yaml`) drives two service types under the
top-level `gatewayServices` key:

- **`cloudGateway`** — cloud peering for `aws`, `azure`, `gcp`, and `oci` (supply exactly one
  provider block per entry).
- **`connectivity`** — a site-to-site IPSec VPN gateway (`ipsecGatewayPeers`) with either `static`
  or `bgp` routing.

Region names, LAN segment names, and speeds in the config are resolved to the API `regionId`,
`vrfId`, and the `S`-prefixed speed enum (e.g. `1Gbps` → `S1Gbps`) before the request is sent.

### Step 1: Create (or update) gateway services

`create` is an idempotent **create-or-update**: services that do not exist are created; an existing
**connectivity** service is updated in place (PUT) when its config differs and skipped when it
already matches. **Cloud gateways cannot be updated** — an existing match is skipped (change one via
delete + create). The result reports `created`, `updated`, `skipped_services`, and `deleted`.

```bash
ansible-playbook playbooks/gateway_services_management.yml --tags create --check --diff \
  -e "config_file=sample_gateway_services_config.yaml"
ansible-playbook playbooks/gateway_services_management.yml --tags create \
  -e "config_file=sample_gateway_services_config.yaml"
```

```yaml
- name: Create or update gateway services
  graphiant.naas.graphiant_gateway_services:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: create
    gateway_services_config_file: "sample_gateway_services_config.yaml"
    vault_gateway_ipsec_psks: "{{ vault_gateway_ipsec_psks | default({}) }}"
    vault_gateway_bgp_md5_passwords: "{{ vault_gateway_bgp_md5_passwords | default({}) }}"
    detailed_logs: true
  register: gateway_services_create_result

- name: Display gateway services result
  ansible.builtin.debug:
    msg: >-
      {{ gateway_services_create_result.msg }}
      created={{ gateway_services_create_result.created | default([]) }}
      updated={{ gateway_services_create_result.updated | default([]) }}
      skipped={{ gateway_services_create_result.skipped_services | default([]) }}
```

For a **connectivity** gateway, the tunnel inside subnets (`insideIpv4Cidr`/`insideIpv6Cidr`) are
optional — leave them `null` to let the portal auto-allocate (the same behavior as Data Exchange),
or pin them with an explicit `/30` (IPv4) or `/126` (IPv6) network address. A tunnel `psk` supports
three sourcing modes, in precedence order:

1. **Direct input** — an inline `psk` in the config is used as-is (wins over everything).
2. **Vault** — leave `psk: null` and provide it via `vault_gateway_ipsec_psks`, keyed
   `gateway name → peer-N → tunnel1/tunnel2` (`peer-N` is the 1-based index over `remotePeers`).
3. **API auto-fill** — leave `psk: null` with no vault entry, and the portal generates one.

For a **BGP** connectivity gateway (`routing.bgp`), `md5Password` is filled from
`vault_gateway_bgp_md5_passwords` (keyed by gateway name) when left `null`; a non-null value in the
config wins, and omitting it entirely runs BGP without MD5. Both vault variables are typically
loaded from Ansible Vault via `include_vars` (see `configs/vault_secrets.yml.example`) and are
marked `no_log`.

With `--check`, no writes are made, but `changed` still reflects whether an apply would create,
update, or delete at least one service; `--diff` previews the pending changes. Secret values
(`psk`, BGP `md5Password`) are redacted as `********` in `--diff` output regardless of source.

**Rotating a PSK or MD5 password.** Tunnel `psk`, inside CIDRs, and BGP `md5Password` are excluded
from the idempotency comparison (they're auto-generated/auto-allocated per apply when left `null`),
so simply editing a secret value is *not* detected — the gateway looks unchanged and is skipped.
To apply a rotated secret, set `force_update: true`, which re-pushes every matching **connectivity**
gateway (cloud gateways are never updated — recreate them via delete + create):

```bash
ansible-playbook playbooks/gateway_services_management.yml --tags create \
  -e "config_file=sample_gateway_services_config.yaml force_update=true"
```

### Step 2: Delete gateway services

`delete` removes the services defined in the config file, resolved by identity (provider/region/VRF
for cloud, `ipsecGatewayPeers.name`/region/VRF for connectivity). A service with no matching
existing gateway is skipped (idempotent).

```bash
ansible-playbook playbooks/gateway_services_management.yml --tags delete \
  -e "config_file=sample_gateway_services_config.yaml"
```

```yaml
- name: Delete gateway services
  graphiant.naas.graphiant_gateway_services:
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"
    operation: delete
    gateway_services_config_file: "sample_gateway_services_config.yaml"
  register: gateway_services_delete_result
```

## Raw Device Configuration (graphiant_device_config)

`graphiant_device_config` is a **generic, low-level module** that pushes any JSON payload directly to the Graphiant device config API (`PUT /v1/devices/{id}/config`). Use it as an escape hatch when the structured modules (`graphiant_interfaces`, `graphiant_ntp`, etc.) do not yet cover a specific configuration field — anything the Portal UI can configure can be pushed with this module.

- **Edge and Gateway devices** use the `"edge"` top-level key in the payload.
- **Core (backbone) devices** use the `"core"` top-level key.
- Payloads can be captured directly from the Graphiant Portal UI browser developer tools (Network tab → `PUT /v1/devices/{id}/config`).
- The module is **not idempotent by design** — it always pushes and reports `changed: true` for `configure`. Use `show_validated_payload` to inspect what would be sent before applying.

### Operations

| Operation | Description |
|-----------|-------------|
| `show_validated_payload` | Dry-run: validates and prints the payload that would be pushed, without making any changes |
| `configure` | Pushes the payload to the device config API |

### Playbook

```bash
# Dry-run: inspect payload before pushing
ansible-playbook playbooks/device_config_management.yml --tags validate

# Apply configuration
ansible-playbook playbooks/device_config_management.yml --tags configure
```

### Without Template (inline JSON payload)

Use `sample_device_config_payload.yaml` when each device needs its own hand-crafted payload. The payload is a raw JSON string conforming to the API schema:

```yaml
# configs/sample_device_config_payload.yaml
device_config:
  - edge-1-sdktest:
      payload: |
        {
          "edge": {
            "dns": {
              "dns": {
                "static": {
                  "primaryIpv4V2": { "address": "8.8.8.8" },
                  "secondaryIpv4V2": { "address": "8.8.4.4" }
                }
              }
            },
            "regionName": "us-west-2 (San Jose)"
          },
          "description": "Configure custom DNS and region",
          "configurationMetadata": { "name": "dns_config_v1" }
        }

  - edge-2-sdktest:
      payload: |
        {
          "edge": {
            "dns": {
              "dns": {
                "static": {
                  "primaryIpv4V2": { "address": "8.8.8.8" },
                  "secondaryIpv4V2": { "address": "8.8.4.4" }
                }
              }
            }
          },
          "description": "Configure custom DNS servers."
        }
```

Run with:

```bash
ansible-playbook playbooks/device_config_management.yml --tags configure
# or override the default config file:
ansible-playbook playbooks/device_config_management.yml --tags configure \
  -e config_file=sample_device_config_payload.yaml
```

### With Template (user-defined Jinja2 template)

When multiple devices share the same structure, use a simplified config file (`sample_device_config_with_template.yaml`) paired with a Jinja2 template (`device_config_template.yaml`). The config file declares common values and per-device overrides; the template expands them into the full API payload. This eliminates repetition and makes bulk updates a single-line change.

```yaml
# configs/sample_device_config_with_template.yaml
common:
  primary_dns: "8.8.8.8"
  secondary_dns: "8.8.4.4"
  region: "us-west-2 (San Jose)"
  config_ver_name: "dns_config_v1"

devices:
  - name: "edge-1-sdktest"
    config_ver_desc: "Configure DNS and region for edge-1"
  - name: "edge-2-sdktest"
    config_ver_desc: "Configure DNS and region for edge-2"
  - name: "edge-3-sdktest"
    region: "us-east-1 (N. Virginia)"   # per-device override
    config_ver_desc: "Configure DNS and region for edge-3"
```

Run with:

```bash
ansible-playbook playbooks/device_config_management.yml --tags configure \
  -e config_file=sample_device_config_with_template.yaml \
  -e template_file=device_config_template.yaml
```

### Core Device Payload

For Core (backbone) devices, replace the `"edge"` key with `"core"` in the payload. The config file structure is identical:

```yaml
# configs/sample_device_config_core_device_payload.yaml
device_config:
  - core-api-test-core-01:
      payload: |
        {
          "core": {
            "name": "core-api-test-core-01",
            "regionName": "us-east-1 (N. Virginia)"
          },
          "description": "Override region for core device"
        }
```

```bash
ansible-playbook playbooks/device_config_management.yml --tags configure \
  -e config_file=sample_device_config_core_device_payload.yaml
```

### When to Use

Use `graphiant_device_config` when:
- A configuration field is not yet exposed by any structured module
- You need to push a payload captured from the Portal UI directly
- You are prototyping a new configuration before a structured module is built

For production use, prefer structured modules (`graphiant_interfaces`, `graphiant_ntp`, `graphiant_static_routes`, etc.) where available — they support idempotency, check mode, and diff mode.

## Complete Network Setup

The `complete_network_setup.yml` playbook demonstrates a full configuration workflow:

```bash
ansible-playbook playbooks/complete_network_setup.yml
```

This playbook:
1. Configures global prefix sets
2. Configures BGP filters
3. Sets up BGP peering
4. Configures interfaces and circuits
5. Attaches objects to sites

## Using YAML Anchors

See `playbooks/credential_examples.yml` for credential management patterns:

```yaml
vars:
  graphiant_client_params: &graphiant_client_params
    host: "{{ graphiant_host }}"
    username: "{{ graphiant_username }}"
    password: "{{ graphiant_password }}"

tasks:
  - name: Task 1
    graphiant.naas.graphiant_interfaces:
      <<: *graphiant_client_params
      interface_config_file: "config.yaml"
      operation: "configure_lan_interfaces"
      detailed_logs: true

  - name: Task 2
    graphiant.naas.graphiant_bgp:
      <<: *graphiant_client_params
      bgp_config_file: "bgp.yaml"
      operation: "configure"
      detailed_logs: true
```

## Configuration File Examples

Sample configuration files are in the `configs/` directory:

| File | Description                                                                                        |
|------|----------------------------------------------------------------------------------------------------|
| `sample_device_system.yaml` | Device system configuration (hostname, region and site name)                                       |
| `sample_interface_config.yaml` | Interface configurations                                                                           |
| `sample_circuit_config.yaml` | Circuit configurations                                                                             |
| `sample_bgp_peering.yaml` | BGP peering settings                                                                               |
| `sample_global_prefix_lists.yaml` | Prefix set definitions                                                                             |
| `sample_global_bgp_filters.yaml` | BGP filter definitions                                                                             |
| `sample_global_graphiant_filters.yaml` | Graphiant filter definitions (GraphiantIn / GraphiantOut)                                          |
| `sample_global_lan_segments.yaml` | LAN segment definitions                                                                            |
| `sample_global_ntp.yaml` | NTP object definitions                                                                             |
| `sample_global_vpn_profiles.yaml` | VPN profile definitions                                                                            |
| `sample_sites.yaml` | Site definitions                                                                                   |
| `sample_site_attachments.yaml` | Site attachment configurations                                                                     |
| `sample_device_ntp.yaml` | Device NTP configuration                                                                           |
| `sample_static_route.yaml` | Static routes under edge segments                                                                  |
| `sample_dhcp_relay_config.yaml` | DHCP relay on main interfaces and subinterfaces                                                    |
| `sample_macsec.yaml` | Interface MACsec (802.1AE) on ethernet or LAG main interfaces                                      |
| `sample_edge_services.yaml` | Edge services (DHCP, DNS, LLDP, LWS password)                                                      |
| `sample_prefix_and_port_list.yaml` | Device-level prefix lists (`networkLists`) and port lists (`portLists`) under `edge.trafficPolicy` |
| `sample_device_traffic_policies.yaml` | Device-level traffic policy rulesets and LAN segment attachments                                   |
| `sample_device_security_policies.yaml` | Device-level security policy rulesets and zone pair attachments                                    |
| `sample_device_nat_policies.yaml` | Device-level NAT policy rulesets (`edge.natPolicy.natRulesets`) and LAN segment attachments        |

Data Exchange configs are in `configs/de_workflows_configs/`.

## Python Library Examples

For Python library usage, see `tests/test.py` which demonstrates:
- GraphiantConfig initialization
- Interface management
- BGP configuration
- Global object management
- Site operations
- Device system settings
- Edge services and MACsec configuration
- DHCP relay on interfaces
- Data Exchange workflows

```python
from libs.graphiant_config import GraphiantConfig

config = GraphiantConfig(
    base_url="https://api.graphiant.com",
    username="user",
    password="pass"
)

# Configure interfaces
config.interfaces.configure_lan_interfaces("interface_config.yaml")

# Configure BGP
config.bgp.configure("bgp_config.yaml")

# Configure DHCP relay on interfaces
config.dhcp_relay_interfaces.configure("sample_dhcp_relay_config.yaml")

# Configure global objects
config.global_config.configure("global_prefix_lists.yaml")
```

## Troubleshooting

Enable detailed logging:

```yaml
- name: Debug task
  graphiant.naas.graphiant_interfaces:
    <<: *graphiant_client_params
    interface_config_file: "config.yaml"
    operation: "configure_lan_interfaces"
    detailed_logs: true
```

Use debug callback for clean output:

```bash
export ANSIBLE_STDOUT_CALLBACK=debug
ansible-playbook playbook.yml -vvv
```

