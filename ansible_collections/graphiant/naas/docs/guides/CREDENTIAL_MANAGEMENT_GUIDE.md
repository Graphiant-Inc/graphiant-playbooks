# Credential Management Guide

This guide covers various approaches for managing Graphiant credentials in Ansible playbooks.

## Recommended: YAML Anchors

Use YAML anchors to define credentials once and reuse them:

```yaml
---
- name: Graphiant Configuration
  hosts: localhost
  gather_facts: false
  vars:
    graphiant_host: "https://api.graphiant.com"
    graphiant_username: "{{ vault_graphiant_username }}"
    graphiant_password: "{{ vault_graphiant_password }}"
    
    graphiant_client_params: &graphiant_client_params
      host: "{{ graphiant_host }}"
      username: "{{ graphiant_username }}"
      password: "{{ graphiant_password }}"
  
  tasks:
    - name: Configure interfaces
      graphiant.naas.graphiant_interfaces:
        <<: *graphiant_client_params
        interface_config_file: "interface_config.yaml"
        operation: "configure_lan_interfaces"
    
    - name: Configure BGP
      graphiant.naas.graphiant_bgp:
        <<: *graphiant_client_params
        bgp_config_file: "bgp_config.yaml"
        operation: "configure"
```

## Other Options

### Environment Variables

Password login:

```bash
export GRAPHIANT_HOST="https://api.graphiant.com"
export GRAPHIANT_USERNAME="myuser"
export GRAPHIANT_PASSWORD="mypass"
```

**Bearer token (SSO, Graphiant CLI):** Run `graphiant login`, then `source ~/.graphiant/env.sh` to export `GRAPHIANT_ACCESS_TOKEN`. The bearer token is used when no API key is set, and takes precedence over username and password.

**API key:** Export a long-lived API key (`gr-api.…`, created in the Graphiant portal) as `GRAPHIANT_API_KEY`, or pass the `api_key` module option. Unlike the bearer token from `graphiant login`, it doesn't expire after a few hours, so it suits scheduled and CI runs. Store it in Ansible Vault or your CI secret store, never in plain text in a playbook.

```bash
export GRAPHIANT_API_KEY="gr-api.…"
```

**Order:** the API key is the default. The collection tries the API key, then the access token, then username and password, using whichever are supplied. A credential the API rejects (invalid, expired, or revoked) falls back to the next one, so a revoked `GRAPHIANT_API_KEY` doesn't block an access token or password login.

```yaml
vars:
  graphiant_host: "{{ ansible_env.GRAPHIANT_HOST }}"
  graphiant_username: "{{ ansible_env.GRAPHIANT_USERNAME }}"
  graphiant_password: "{{ ansible_env.GRAPHIANT_PASSWORD }}"
  graphiant_access_token: "{{ ansible_env.GRAPHIANT_ACCESS_TOKEN }}"
  graphiant_api_key: "{{ ansible_env.GRAPHIANT_API_KEY }}"
```

### Variable Files

```yaml
# vars/credentials.yml
graphiant_host: "https://api.graphiant.com"
graphiant_username: "{{ vault_graphiant_username }}"
graphiant_password: "{{ vault_graphiant_password }}"
```

```yaml
# playbook.yml
- name: Configuration
  hosts: localhost
  vars_files:
    - vars/credentials.yml
```

### Runtime Variables

```bash
ansible-playbook playbook.yml -e "graphiant_username=user" -e "graphiant_password=pass"
ansible-playbook playbook.yml -e "@vars/credentials.yml"
```

## Security Best Practices

### Ansible Vault

Encrypt sensitive credentials like preshared keys, passwords, and API keys:

#### Creating and Managing Vault Files

```bash
# Create encrypted file (interactive)
ansible-vault create ansible_collections/graphiant/naas/configs/vault_secrets.yml

# Encrypt an existing file
ansible-vault encrypt ansible_collections/graphiant/naas/configs/vault_secrets.yml

# Edit encrypted file
ansible-vault edit ansible_collections/graphiant/naas/configs/vault_secrets.yml

# View encrypted file
ansible-vault view ansible_collections/graphiant/naas/configs/vault_secrets.yml

# Decrypt file (use with caution)
ansible-vault decrypt ansible_collections/graphiant/naas/configs/vault_secrets.yml
```

#### Running Playbooks with Vault

```bash
# Option 1: Prompt for vault password (interactive)
ansible-playbook ansible_collections/graphiant/naas/playbooks/site_to_site_vpn.yml --ask-vault-pass

# Option 2: Use a vault password file (recommended for automation)
ansible-playbook ansible_collections/graphiant/naas/playbooks/site_to_site_vpn.yml --vault-password-file ~/.vault_pass

# Option 3: Use environment variable for vault password file
export ANSIBLE_VAULT_PASSWORD_FILE=~/.vault_pass
ansible-playbook ansible_collections/graphiant/naas/playbooks/site_to_site_vpn.yml

# Option 4: Use a script to retrieve vault password (e.g., from a password manager)
ansible-playbook ansible_collections/graphiant/naas/playbooks/site_to_site_vpn.yml --vault-password-file ~/bin/get-vault-pass.sh
```

#### Example Vault File Structure

```yaml
# Site-to-Site VPN Preshared Keys
vault_site_to_site_vpn_keys:
  vpn-name-1: "your-preshared-key-1"
  vpn-name-2: "your-preshared-key-2"

# BGP MD5 Passwords (only for VPNs that use routing.bgp)
vault_bgp_md5_passwords:
  vpn-name-bgp: "your-bgp-md5-password"

# Edge local web server passwords (keys = portal device hostnames)
vault_devices_lws_password:
  edge-3-sdktest: "YourLwsPass1"
```

```bash
# Run with vault
ansible-playbook ansible_collections/graphiant/naas/playbooks/edge_services_management.yml --tags configure --ask-vault-pass
# Without vault (DNS/LLDP/DHCP only, or literal localWebServerPassword in YAML):
ansible-playbook ansible_collections/graphiant/naas/playbooks/edge_services_management.yml --tags configure_without_vault -e config_file=sample_edge_services.yaml
```

#### Edge services local web server passwords

Use `vault_devices_lws_password` in the same `vault_secrets.yml` as VPN keys. Playbook: `edge_services_management.yml`.

- **`configure` tag** — loads vault and passes `vault_devices_lws_password` (required when YAML has `localWebServerPasswordForce: true` without a plaintext password).
- **`configure_without_vault` tag** — skips vault load; use for DNS/LLDP/DHCP only, or set `localWebServerPassword` literally in YAML.

Keys must match portal hostnames in `sample_edge_services.yaml`. Without `localWebServerPasswordForce`, the password applies only on first set (skipped if already configured). Clear force after apply so later runs stay idempotent.

### Recommendations

1. **Never commit plaintext passwords** to version control
2. **Use Ansible Vault** for sensitive data
3. **Use service accounts** with minimal permissions
4. **Environment-specific credentials** for different environments

## Logging

Secrets are already masked in Ansible through two complementary mechanisms:

1. **Module-level argument masking** — sensitive parameters (`vault_site_to_site_vpn_keys`, `vault_bgp_md5_passwords`, `vault_devices_macsec_psk`, `vault_devices_lws_password`, `localWebServerPassword`, etc.) are declared with ``no_log=True`` in the module argument spec. Ansible censors their values in all task output automatically. Module tasks therefore do **not** need ``no_log: true`` at the task level — doing so would suppress useful output such as ``--diff`` before/after blocks.
2. **Library-level log masking** — the Python library redacts API field names listed in ``_SENSITIVE_LOG_KEYS`` (``localWebServerPassword``, ``presharedKey``, ``md5Password``) to ``********`` in ``detailed_logs`` output and in ``logs/log_<timestamp>.log``.

The only place ``no_log: true`` is kept in playbooks is on ``include_vars`` tasks that load raw Ansible Vault files — without it, running with ``-vvv`` would print the plaintext vault content before any module masking applies. Vault encrypts files at rest; ``include_vars`` with ``no_log: true`` protects the in-memory load step.

With ``detailed_logs: true``, the collection also writes device config payloads to ``logs/log_<timestamp>.log`` under the playbook working directory (for example ``playbooks/logs/``). That path is outside Ansible (library logging), so keep secrets out of those files by listing API field names in ``_SENSITIVE_LOG_KEYS`` in ``plugins/module_utils/libs/device_config_common.py``. ``gcsdk_client`` redacts those keys (currently ``localWebServerPassword``, ``presharedKey``, ``md5Password``) to ``********`` in log output only. Add new secret API keys there when you introduce sensitive config fields. Do not commit log files.

## Additional Resources

- [Ansible Vault Documentation](https://docs.ansible.com/ansible/latest/vault_guide/index.html)
- [Ansible Variable Precedence](https://docs.ansible.com/ansible/latest/playbook_guide/playbooks_variables.html)
