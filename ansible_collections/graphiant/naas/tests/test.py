"""
Integration tests for the Graphiant NaaS collection.

Runs against a live Graphiant portal. Requires GRAPHIANT_HOST. Authentication:
GRAPHIANT_ACCESS_TOKEN, GRAPHIANT_API_KEY and/or GRAPHIANT_USERNAME+GRAPHIANT_PASSWORD (when
several are set they are tried in that order, and a rejected one falls back to the next,
matching Ansible). Tests that need a successful
password login require a real ``GRAPHIANT_PASSWORD`` (unset any placeholder you used for
manual negative tests).

Run from repo root with PYTHONPATH including the collection module_utils:
  export PYTHONPATH=$PYTHONPATH:$(pwd)/ansible_collections/graphiant/naas/plugins/module_utils
  python ansible_collections/graphiant/naas/tests/test.py
"""
import os
import shutil
import subprocess  # nosec B404 — used only to invoke ansible-vault CLI in test setup
import tempfile
import unittest
import yaml
from libs.graphiant_config import GraphiantConfig
from libs.exceptions import ConfigurationError, GraphiantPlaybookError
from libs.logger import setup_logger

LOG = setup_logger()


def read_config():
    """
    Read configuration from environment variables.

    Required:
        - GRAPHIANT_HOST: Graphiant API endpoint (e.g., https://api.graphiant.com)

    Authentication:
        - GRAPHIANT_HOST is always required.
        - GRAPHIANT_ACCESS_TOKEN is used first, then GRAPHIANT_API_KEY. GRAPHIANT_USERNAME and
          GRAPHIANT_PASSWORD are still read when present so a rejected token or key can fall
          back to password login (same behavior as Ansible module params + env).
        - If neither GRAPHIANT_ACCESS_TOKEN nor GRAPHIANT_API_KEY is set, GRAPHIANT_USERNAME and
          GRAPHIANT_PASSWORD are required.

    Returns:
        tuple: (host, username, password, access_token, api_key)
            access_token and api_key are None when unset; username/password may be None
            when a token or key is set.

    Raises:
        ValueError: If required variables are not set
    """
    host = os.getenv('GRAPHIANT_HOST')
    username = os.getenv('GRAPHIANT_USERNAME')
    password = os.getenv('GRAPHIANT_PASSWORD')
    access_token = os.getenv('GRAPHIANT_ACCESS_TOKEN')
    if access_token is not None:
        access_token = access_token.strip() or None
    api_key = os.getenv('GRAPHIANT_API_KEY')
    if api_key is not None:
        api_key = api_key.strip() or None

    if not host:
        raise ValueError("GRAPHIANT_HOST environment variable is required")
    if access_token or api_key:
        return host, username, password, access_token, api_key
    if not username:
        raise ValueError(
            "GRAPHIANT_USERNAME is required when neither GRAPHIANT_ACCESS_TOKEN nor GRAPHIANT_API_KEY is set"
        )
    if not password:
        raise ValueError(
            "GRAPHIANT_PASSWORD is required when neither GRAPHIANT_ACCESS_TOKEN nor GRAPHIANT_API_KEY is set"
        )

    return host, username, password, None, None


def graphiant_config_from_read_config(proxy_tenant=False, **kwargs):
    """
    Build GraphiantConfig from read_config() with optional extra constructor kwargs.

    proxy_tenant=True substitutes GRAPHIANT_PROXY_TENANT_USERNAME for GRAPHIANT_USERNAME (same
    GRAPHIANT_PASSWORD/GRAPHIANT_ACCESS_TOKEN) — lets Data Exchange tests that need a second,
    independent tenant (e.g. accept_invitation's consumer/proxy side) run in the same test
    invocation as the main-tenant tests, without manually re-exporting GRAPHIANT_USERNAME between
    runs. Assumes both tenants authenticate with the same password/token — e.g. two test admin
    accounts sharing one password, or a token that already carries the exact identity needed for
    each side. Global objects each tenant needs on its own (e.g. VPN profiles, LAN segments) are
    configured by their own proxy_tenant=True test methods (e.g. test_configure_vpn_profiles_proxy_tenant,
    test_configure_data_exchange_global_lan_segments) rather than requiring a separate manual
    playbook run per tenant.

    GRAPHIANT_API_KEY is not used with proxy_tenant=True: a key always acts as its own user, so it
    would run the proxy side against the main tenant.
    """
    base_url, username, password, access_token, api_key = read_config()
    if proxy_tenant:
        proxy_username = os.getenv("GRAPHIANT_PROXY_TENANT_USERNAME")
        if not proxy_username:
            raise ValueError(
                "GRAPHIANT_PROXY_TENANT_USERNAME environment variable is required for proxy_tenant=True"
            )
        username = proxy_username
        api_key = None
        if not access_token and not password:
            raise ValueError(
                "proxy_tenant=True requires GRAPHIANT_PASSWORD or GRAPHIANT_ACCESS_TOKEN; "
                "GRAPHIANT_API_KEY cannot be used for the proxy tenant"
            )
    return GraphiantConfig(
        base_url=base_url,
        username=username,
        password=password,
        access_token=access_token,
        api_key=api_key,
        **kwargs,
    )


_vault_secrets_cache = {}


def load_vault_secrets_from_example(config_path):
    """
    Copy vault_secrets.yml.example to vault_secrets.yml, encrypt with ansible-vault,
    and return decrypted contents (same pattern as collection playbooks with include_vars).

    Uses ANSIBLE_VAULT_PASSPHRASE or 'test-vault-pass' when unset. Results are cached
    per config directory for the process lifetime.
    """
    config_path = os.path.abspath(config_path)
    if config_path in _vault_secrets_cache:
        return _vault_secrets_cache[config_path]

    if not os.environ.get("ANSIBLE_VAULT_PASSPHRASE"):
        os.environ["ANSIBLE_VAULT_PASSPHRASE"] = "test-vault-pass"  # nosec B105 - test-only default

    vault_secrets_path = os.path.join(config_path, "vault_secrets.yml")
    example_path = os.path.join(config_path, "vault_secrets.yml.example")
    if not os.path.isfile(example_path):
        raise FileNotFoundError(f"Vault example not found: {example_path}")
    shutil.copy(example_path, vault_secrets_path)
    vault_pass_file = os.path.join(config_path, "vault-password-file.sh")
    if not os.path.isfile(vault_pass_file):
        raise FileNotFoundError(f"Vault password script not found: {vault_pass_file}")
    env = os.environ.copy()
    env["ANSIBLE_VAULT_PASSWORD_FILE"] = os.path.abspath(vault_pass_file)
    enc = subprocess.run(  # nosec B603 B607 — fixed args; ansible-vault is a known test dependency
        ["ansible-vault", "encrypt", vault_secrets_path],
        capture_output=True,
        text=True,
        env=env,
        cwd=config_path,
        check=False,
    )
    if enc.returncode != 0:
        err = (enc.stderr and enc.stderr.strip()) or "unknown"
        raise RuntimeError(f"ansible-vault encrypt failed: {err}")

    view = subprocess.run(  # nosec B603 B607 — fixed args; ansible-vault is a known test dependency
        ["ansible-vault", "view", vault_secrets_path],
        capture_output=True,
        text=True,
        env=env,
        cwd=config_path,
        check=False,
    )
    if view.returncode != 0:
        err = (view.stderr and view.stderr.strip()) or "unknown"
        raise RuntimeError(f"ansible-vault view failed: {err}")
    data = yaml.safe_load(view.stdout) or {}
    if not isinstance(data, dict):
        data = {}
    _vault_secrets_cache[config_path] = data
    return data


def vault_dict_from_example(config_path, key):
    """Return a dict section from load_vault_secrets_from_example (empty dict if missing)."""
    value = load_vault_secrets_from_example(config_path).get(key) or {}
    return value if isinstance(value, dict) else {}


def device_lifecycle_names(graphiant_config, config_file="sample_device_lifecycle.yaml"):
    """Device names (list keys), in file order, from a device_lifecycle sample config."""
    config = graphiant_config.device_lifecycle.render_config_file(config_file)
    return [name for entry in config.get("device_lifecycle", []) for name in entry]


class TestGraphiantPlaybooks(unittest.TestCase):

    def test_get_login_token(self):
        """
        Test login and fetch token.
        """
        graphiant_config_from_read_config()

    def test_get_enterprise_id(self):
        """
        Test login and fetch enterprise id.
        """
        graphiant_config = graphiant_config_from_read_config()
        enterprise_id = graphiant_config.config_utils.gsdk.get_enterprise_id()
        LOG.info("Enterprise ID: %s", enterprise_id)

    def test_auth_double_failure_access_token_then_password(self):
        """
        Invalid access token, then invalid password: expect combined GraphiantPlaybookError.

        Uses live API (same as other tests). Requires GRAPHIANT_HOST and GRAPHIANT_USERNAME.
        Does not use read_config(): when only GRAPHIANT_ACCESS_TOKEN is set, read_config omits
        username/password; Ansible playbooks pass both explicitly.
        """
        host = os.getenv('GRAPHIANT_HOST')
        username = os.getenv('GRAPHIANT_USERNAME')
        if not host or not username:
            self.skipTest('GRAPHIANT_HOST and GRAPHIANT_USERNAME are required for this test')
        bad_token = '__invalid_access_token_for_double_failure_test__'  # nosec B105 - invalid test cred
        bad_password = '__invalid_password_for_double_failure_test__'  # nosec B105 - invalid test cred
        with self.assertRaises(GraphiantPlaybookError) as ctx:
            GraphiantConfig(
                base_url=host,
                username=username,
                password=bad_password,
                access_token=bad_token,
            )
        msg = str(ctx.exception)
        self.assertIn('was not accepted by the API', msg)
        self.assertIn('username/password login also failed', msg)
        self.assertIn('Login error:', msg)
        self.assertIn('UnauthorizedException', msg)

    def test_auth_invalid_token_fallback_to_valid_password(self):
        """
        Invalid access token, then valid username/password: session succeeds (live API).

        Mirrors Ansible when GRAPHIANT_ACCESS_TOKEN is wrong but playbook/env supplies valid
        GRAPHIANT_USERNAME and GRAPHIANT_PASSWORD.

        Requires GRAPHIANT_HOST, GRAPHIANT_USERNAME, and a real GRAPHIANT_PASSWORD (not a
        placeholder used for negative testing).

        A valid GRAPHIANT_ACCESS_TOKEN in the environment does not affect this test (the
        constructor passes a fixed invalid access_token).
        """
        host = os.getenv('GRAPHIANT_HOST')
        username = os.getenv('GRAPHIANT_USERNAME')
        password = os.getenv('GRAPHIANT_PASSWORD')
        if not host or not username or not password:
            self.skipTest(
                'GRAPHIANT_HOST, GRAPHIANT_USERNAME, and GRAPHIANT_PASSWORD are required'
            )
        bad_token = '__invalid_access_token_for_fallback_success_test__'  # nosec B105 - invalid test cred
        graphiant_config = GraphiantConfig(
            base_url=host,
            username=username,
            password=password,
            access_token=bad_token,
        )
        enterprise_id = graphiant_config.config_utils.gsdk.get_enterprise_id()
        self.assertIsNotNone(enterprise_id)
        LOG.info(
            "After invalid token + password fallback, enterprise_id=%s",
            enterprise_id,
        )

    def test_configure_global_config_prefix_lists(self):
        """
        Configure Global Config Prefix Lists.
        """
        graphiant_config = graphiant_config_from_read_config()
        # graphiant_config.global_config.configure_prefix_sets("sample_global_prefix_lists.yaml")
        result = graphiant_config.global_config.configure("sample_global_prefix_lists.yaml")
        LOG.info("Configure prefix lists result: %s", result)
        result = graphiant_config.global_config.configure("sample_global_prefix_lists.yaml")
        LOG.info("Configure prefix lists result (rerun check): %s", result)

    def test_deconfigure_global_config_prefix_lists(self):
        """
        Deconfigure Global Config Prefix Lists.
        """
        graphiant_config = graphiant_config_from_read_config()
        # graphiant_config.global_config.deconfigure_prefix_sets("sample_global_prefix_lists.yaml")
        result = graphiant_config.global_config.deconfigure("sample_global_prefix_lists.yaml")
        LOG.info("Deconfigure prefix lists result: %s", result)
        result = graphiant_config.global_config.deconfigure("sample_global_prefix_lists.yaml")
        LOG.info("Deconfigure prefix lists result (idempotency check): %s", result)
        assert result['changed'] is False, "Deconfigure prefix lists idempotency failed"
        assert 'failed' in result, "Deconfigure Global config result must include top-level 'failed' key"
        assert result['failed'] is False, f"Deconfigure Global prefix lists failed: {result}"

    def test_failure_deconfigure_global_config_prefix_lists(self):
        """
        Test failure to deconfigure Global Config Prefix Lists if objects are in use.
        """
        graphiant_config = graphiant_config_from_read_config()
        # graphiant_config.global_config.deconfigure_prefix_sets("sample_global_prefix_lists.yaml")
        result = graphiant_config.global_config.deconfigure("sample_global_prefix_lists.yaml")
        LOG.info("Deconfigure prefix lists result: %s", result)
        assert 'failed' in result, "Deconfigure Global config result must include top-level 'failed'"
        assert result['failed'] is True, "Deconfigure Global prefix lists not failed"
        if result['failed']:
            details = result.get('details', {})
            prefix_sets = details.get('prefix_sets', {})
            assert prefix_sets.get('failed_objects'), (
                "When failed is True, details.prefix_sets.failed_objects must be non-empty"
            )

    def test_configure_global_config_bgp_filters(self):
        """
        Configure Global BGP Filters.
        """
        graphiant_config = graphiant_config_from_read_config()
        # graphiant_config.global_config.configure_bgp_filters("sample_global_bgp_filters.yaml")
        result = graphiant_config.global_config.configure("sample_global_bgp_filters.yaml")
        LOG.info("Configure BGP filters result: %s", result)
        result = graphiant_config.global_config.configure("sample_global_bgp_filters.yaml")
        LOG.info("Configure BGP filters result (rerun check): %s", result)

    def test_deconfigure_global_config_bgp_filters(self):
        """
        Deconfigure Global Config BGP Filters.
        """
        graphiant_config = graphiant_config_from_read_config()
        # graphiant_config.global_config.deconfigure_bgp_filters("sample_global_bgp_filters.yaml")
        result = graphiant_config.global_config.deconfigure("sample_global_bgp_filters.yaml")
        LOG.info("Deconfigure BGP filters result: %s", result)
        result = graphiant_config.global_config.deconfigure("sample_global_bgp_filters.yaml")
        LOG.info("Deconfigure BGP filters result (idempotency check): %s", result)
        assert result['changed'] is False, "Deconfigure BGP filters idempotency failed"
        assert 'failed' in result, "Deconfigure Global config result must include top-level 'failed'"
        if result['failed']:
            details = result.get('details', {})
            bgp_filters = details.get('bgp_filters', {})
            assert bgp_filters.get('failed_objects'), (
                "When failed is True, details.bgp_filters.failed_objects must be non-empty"
            )
        assert result['failed'] is False, f"Deconfigure Global BGP filters failed: {result}"

    def test_configure_global_config_graphiant_filters(self):
        """
        Configure Global Graphiant filters (GraphiantIn / GraphiantOut).
        Used later by Data Exchange services via globalObjectOps.routingPolicyOps (e.g. Policy-DC1-Primary).
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.global_config.configure_graphiant_filters("sample_global_graphiant_filters.yaml")
        LOG.info("Configure Graphiant filters result: %s", result)
        result = graphiant_config.global_config.configure_graphiant_filters("sample_global_graphiant_filters.yaml")
        LOG.info("Configure Graphiant filters result (rerun check): %s", result)

    def test_deconfigure_global_config_graphiant_filters(self):
        """
        Deconfigure Global Graphiant filters.
        Run after Data Exchange services are deleted so policies are not in use.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.global_config.deconfigure_graphiant_filters(
            "sample_global_graphiant_filters.yaml"
        )
        LOG.info("Deconfigure Graphiant filters result: %s", result)
        result = graphiant_config.global_config.deconfigure_graphiant_filters(
            "sample_global_graphiant_filters.yaml"
        )
        LOG.info("Deconfigure Graphiant filters result (idempotency check): %s", result)
        assert result['changed'] is False, "Deconfigure Graphiant filters idempotency failed"
        assert 'failed' in result, "Deconfigure result must include top-level 'failed'"
        if result['failed']:
            assert result.get('failed_objects'), (
                "When failed is True, failed_objects must be non-empty"
            )
        assert result['failed'] is False, f"Deconfigure Graphiant filters failed: {result}"

    def test_configure_snmp_service(self):
        """
        Configure Global SNMP Objects.
        """
        graphiant_config = graphiant_config_from_read_config()
        # graphiant_config.global_config.configure_snmp_services("sample_global_snmp_services.yaml")
        result = graphiant_config.global_config.configure("sample_global_snmp_services.yaml")
        LOG.info("Configure SNMP service result: %s", result)
        result = graphiant_config.global_config.configure("sample_global_snmp_services.yaml")
        LOG.info("Configure SNMP service result (rerun check): %s", result)

    def test_deconfigure_snmp_service(self):
        """
        Deconfigure Global SNMP Objects.
        """
        graphiant_config = graphiant_config_from_read_config()
        # graphiant_config.global_config.deconfigure_snmp_services("sample_global_snmp_services.yaml")
        result = graphiant_config.global_config.deconfigure("sample_global_snmp_services.yaml")
        LOG.info("Deconfigure SNMP service result: %s", result)
        result = graphiant_config.global_config.deconfigure("sample_global_snmp_services.yaml")
        LOG.info("Deconfigure SNMP service result (idempotency check): %s", result)
        assert result['changed'] is False, "Deconfigure SNMP service idempotency failed"
        assert 'failed' in result, "Deconfigure Global config result must include top-level 'failed'"
        if result['failed']:
            details = result.get('details', {})
            snmp_services = details.get('snmps', {})
            assert snmp_services.get('failed_objects'), (
                "When failed is True, details.snmp_services.failed_objects must be non-empty"
            )
        assert result['failed'] is False, f"Deconfigure Global SNMP services failed: {result}"

    def test_failure_deconfigure_snmp_service(self):
        """
        Test failure to deconfigure Global SNMP Objects if objects are in use.
        """
        graphiant_config = graphiant_config_from_read_config()
        # graphiant_config.global_config.deconfigure_snmp_services("sample_global_snmp_services.yaml")
        result = graphiant_config.global_config.deconfigure("sample_global_snmp_services.yaml")
        LOG.info("Deconfigure SNMP service result: %s", result)
        assert 'failed' in result, "Deconfigure Global config result must include top-level 'failed'"
        assert result['failed'] is True, "Deconfigure Global SNMP objects not failed"
        if result['failed']:
            details = result.get('details', {})
            snmp_services = details.get('snmps', {})
            assert snmp_services.get('failed_objects'), (
                "When failed is True, details.snmp_services.failed_objects must be non-empty"
            )

    def test_configure_syslog_service(self):
        """
        Configure Global Syslog Objects.
        """
        graphiant_config = graphiant_config_from_read_config()
        # graphiant_config.global_config.configure_syslog_services("sample_global_syslog_servers.yaml")
        result = graphiant_config.global_config.configure("sample_global_syslog_servers.yaml")
        LOG.info("Configure syslog service result: %s", result)
        result = graphiant_config.global_config.configure("sample_global_syslog_servers.yaml")
        LOG.info("Configure syslog service result (rerun check): %s", result)

    def test_deconfigure_syslog_service(self):
        """
        Deconfigure Global Syslog Objects.
        """
        graphiant_config = graphiant_config_from_read_config()
        # graphiant_config.global_config.deconfigure_syslog_services(("sample_global_syslog_servers.yaml")
        result = graphiant_config.global_config.deconfigure("sample_global_syslog_servers.yaml")
        LOG.info("Deconfigure syslog service result: %s", result)
        result = graphiant_config.global_config.deconfigure("sample_global_syslog_servers.yaml")
        LOG.info("Deconfigure syslog service result (idempotency check): %s", result)
        assert result['changed'] is False, "Deconfigure syslog service idempotency failed"
        assert 'failed' in result, "Deconfigure Global config result must include top-level 'failed'"
        if result['failed']:
            details = result.get('details', {})
            syslog_services = details.get('syslog_services', {})
            assert syslog_services.get('failed_objects'), (
                "When failed is True, details.syslog_services.failed_objects must be non-empty"
            )
        assert result['failed'] is False, f"Deconfigure Global syslog services failed: {result}"

    def test_configure_ipfix_service(self):
        """
        Configure Global IPFIX Objects.
        """
        graphiant_config = graphiant_config_from_read_config()
        # graphiant_config.global_config.configure_ipfix_services("sample_global_ipfix_exporters.yaml")
        result = graphiant_config.global_config.configure("sample_global_ipfix_exporters.yaml")
        LOG.info("Configure IPFIX service result: %s", result)
        result = graphiant_config.global_config.configure("sample_global_ipfix_exporters.yaml")
        LOG.info("Configure IPFIX service result (rerun check): %s", result)

    def test_deconfigure_ipfix_service(self):
        """
        Deconfigure Global IPFIX Objects.
        """
        graphiant_config = graphiant_config_from_read_config()
        # graphiant_config.global_config.deconfigure_ipfix_services("sample_global_ipfix_exporters.yaml")
        result = graphiant_config.global_config.deconfigure("sample_global_ipfix_exporters.yaml")
        LOG.info("Deconfigure IPFIX service result: %s", result)
        result = graphiant_config.global_config.deconfigure("sample_global_ipfix_exporters.yaml")
        LOG.info("Deconfigure IPFIX service result (idempotency check): %s", result)
        assert result['changed'] is False, "Deconfigure IPFIX service idempotency failed"
        assert 'failed' in result, "Deconfigure Global config result must include top-level 'failed'"
        if result['failed']:
            details = result.get('details', {})
            ipfix_services = details.get('ipfix_services', {})
            assert ipfix_services.get('failed_objects'), (
                "When failed is True, details.ipfix_services.failed_objects must be non-empty"
            )
        assert result['failed'] is False, f"Deconfigure Global IPFIX services failed: {result}"

    def test_configure_vpn_profiles(self):
        """
        Configure Global VPN Profile Objects.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.global_config.configure("sample_global_vpn_profiles.yaml")
        LOG.info("Configure VPN profiles result: %s", result)
        result = graphiant_config.global_config.configure("sample_global_vpn_profiles.yaml")
        LOG.info("Configure VPN profiles result (rerun check): %s", result)

    def test_configure_vpn_profiles_proxy_tenant(self):
        """
        Configure Global VPN Profile Objects on the proxy tenant (requires
        GRAPHIANT_PROXY_TENANT_USERNAME) — needed by the Data Exchange accept_invitation tests,
        whose vpnProfile references (e.g. "vpnprofile-global-test") are resolved against the
        accepting tenant's own portal.
        """
        graphiant_config = graphiant_config_from_read_config(proxy_tenant=True)
        result = graphiant_config.global_config.configure("sample_global_vpn_profiles.yaml")
        LOG.info("Configure VPN profiles result (proxy tenant): %s", result)
        result = graphiant_config.global_config.configure("sample_global_vpn_profiles.yaml")
        LOG.info("Configure VPN profiles result (proxy tenant, rerun check): %s", result)

    def test_deconfigure_vpn_profiles(self):
        """
        Deconfigure Global VPN Profile Objects.
        """
        graphiant_config = graphiant_config_from_read_config()
        # graphiant_config.global_config.deconfigure_vpn_profiles("sample_global_vpn_profiles.yaml")
        result = graphiant_config.global_config.deconfigure("sample_global_vpn_profiles.yaml")
        LOG.info("Deconfigure VPN profiles result: %s", result)
        result = graphiant_config.global_config.deconfigure("sample_global_vpn_profiles.yaml")
        LOG.info("Deconfigure VPN profiles result (idempotency check): %s", result)
        assert result['changed'] is False, "Deconfigure VPN profiles idempotency failed"
        assert 'failed' in result, "Deconfigure Global config result must include top-level 'failed'"
        if result['failed']:
            details = result.get('details', {})
            vpn_profiles = details.get('vpn_profiles', {})
            assert vpn_profiles.get('failed_objects'), (
                "When failed is True, details.vpn_profiles.failed_objects must be non-empty"
            )
        assert result['failed'] is False, f"Deconfigure Global VPN profiles failed: {result}"

    def test_failure_deconfigure_vpn_profiles(self):
        """
        Test failure to deconfigure Global VPN Profiles if objects are in use.
        """
        graphiant_config = graphiant_config_from_read_config()
        # graphiant_config.global_config.deconfigure_vpn_profiles("sample_global_vpn_profiles.yaml")
        result = graphiant_config.global_config.deconfigure("sample_global_vpn_profiles.yaml")
        LOG.info("Deconfigure VPN profiles result: %s", result)
        assert 'failed' in result, "Deconfigure Global config result must include top-level 'failed'"
        assert result['failed'] is True, "Deconfigure Global VPN profiles not failed"
        if result['failed']:
            details = result.get('details', {})
            vpn_profiles = details.get('vpn_profiles', {})
            assert vpn_profiles.get('failed_objects'), (
                "When failed is True, details.vpn_profiles.failed_objects must be non-empty"
            )

    def test_configure_global_lan_segments(self):
        """
        Configure Global LAN Segments.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.global_config.configure("sample_global_lan_segments.yaml")
        LOG.info("Configure Global LAN segments result: %s", result)
        result = graphiant_config.global_config.configure("sample_global_lan_segments.yaml")
        LOG.info("Configure Global LAN segments result (rerun check): %s", result)

    def test_deconfigure_global_lan_segments(self):
        """
        Deconfigure Global LAN Segments.
        """
        graphiant_config = graphiant_config_from_read_config()
        # graphiant_config.global_config.deconfigure_lan_segments("sample_global_lan_segments.yaml")
        result = graphiant_config.global_config.deconfigure("sample_global_lan_segments.yaml")
        LOG.info("Deconfigure Global LAN segments result: %s", result)
        result = graphiant_config.global_config.deconfigure("sample_global_lan_segments.yaml")
        LOG.info("Deconfigure Global LAN segments result (idempotency check): %s", result)
        assert result['changed'] is False, "Deconfigure Global LAN segments idempotency failed"
        assert 'failed' in result, "Deconfigure Global config result must include top-level 'failed'"
        if result['failed']:
            details = result.get('details', {})
            lan = details.get('lan_segments', {})
            assert lan.get('failed_objects'), (
                "When failed is True, details.lan_segments.failed_objects must be non-empty"
            )
        assert result['failed'] is False, f"Deconfigure Global LAN segments failed: {result}"

    def test_get_lan_segments(self):
        """
        Test login and fetch Lan segments.
        """
        graphiant_config = graphiant_config_from_read_config()
        lan_segments = graphiant_config.config_utils.gsdk.get_lan_segments_dict()
        LOG.info("Lan Segments: %s", lan_segments)

    def test_failure_deconfigure_global_lan_segments(self):
        """
        Test failure to deconfigure Global LAN Segments if objects are in use.
        """
        graphiant_config = graphiant_config_from_read_config()
        # graphiant_config.global_config.deconfigure_lan_segments("sample_global_lan_segments.yaml")
        result = graphiant_config.global_config.deconfigure("sample_global_lan_segments.yaml")
        LOG.info("Deconfigure Global LAN segments result: %s", result)
        assert 'failed' in result, "Deconfigure Global config result must include top-level 'failed'"
        assert result['failed'] is True, "Deconfigure Global LAN segments not failed"
        if result['failed']:
            details = result.get('details', {})
            lan_segments = details.get('lan_segments', {})
            assert lan_segments.get('failed_objects'), (
                "When failed is True, details.lan_segments.failed_objects must be non-empty"
            )

    def test_configure_global_site_lists(self):
        """
        Configure Global Site Lists.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.global_config.configure_site_lists("sample_global_site_lists.yaml")
        LOG.info("Configure Global Site Lists result: %s", result)
        result = graphiant_config.global_config.configure_site_lists("sample_global_site_lists.yaml")
        LOG.info("Configure Global Site Lists result (idempotency check): %s", result)
        assert result['changed'] is False, "Configure Global Site Lists idempotency failed"

    def test_deconfigure_global_site_lists(self):
        """
        Deconfigure Global Site Lists.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.global_config.deconfigure_site_lists("sample_global_site_lists.yaml")
        LOG.info("Deconfigure Global Site Lists result: %s", result)
        result = graphiant_config.global_config.deconfigure_site_lists("sample_global_site_lists.yaml")
        LOG.info("Deconfigure Global Site Lists result (idempotency check): %s", result)
        assert result['changed'] is False, "Deconfigure Global Site Lists idempotency failed"
        assert 'failed' in result, "Deconfigure Global config result must include top-level 'failed'"
        if result['failed']:
            details = result.get('details', {})
            site_lists = details.get('site_lists', {})
            assert site_lists.get('failed_objects'), (
                "When failed is True, details.site_lists.failed_objects must be non-empty"
            )
        assert result['failed'] is False, f"Deconfigure Global Site Lists failed: {result}"

    def test_get_global_site_lists(self):
        """
        Test getting global site lists.
        """
        graphiant_config = graphiant_config_from_read_config()
        site_lists = graphiant_config.config_utils.gsdk.get_global_site_lists()
        LOG.info("Global Site Lists: %s found", len(site_lists))
        for site_list in site_lists:
            LOG.info("Site List: %s (ID: %s)", site_list.name, site_list.id)

    def test_configure_sites(self):
        """
        Create Sites (if site doesn't exist).
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.sites.configure_sites("sample_sites.yaml")
        LOG.info("Configure Sites result: %s", result)
        result = graphiant_config.sites.configure_sites("sample_sites.yaml")
        LOG.info("Configure Sites result (idempotency check): %s", result)
        assert result['changed'] is False, "Configure Sites idempotency failed"

    def test_deconfigure_sites(self):
        """
        Delete Sites (if site exists).
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.sites.deconfigure_sites("sample_sites.yaml")
        LOG.info("Deconfigure Sites result: %s", result)
        result = graphiant_config.sites.deconfigure_sites("sample_sites.yaml")
        LOG.info("Deconfigure Sites result (idempotency check): %s", result)
        assert result['changed'] is False, "Deconfigure Sites idempotency failed"

    def test_configure_sites_and_attach_objects(self):
        """
        Configure Sites: Create sites and attach global objects.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.sites.configure("sample_sites.yaml")
        LOG.info("Configure Sites and attach objects result: %s", result)
        result = graphiant_config.sites.configure("sample_sites.yaml")
        LOG.info("Configure Sites and attach objects result (idempotency check): %s", result)
        assert result['changed'] is False, "Configure Sites and attach objects idempotency failed"

    def test_get_sites_details(self):
        """
        Test getting detailed site information using v1/sites/details API.
        """
        graphiant_config = graphiant_config_from_read_config()
        sites_details = graphiant_config.config_utils.gsdk.get_sites_details()
        LOG.info("Sites Details: %s sites found", len(sites_details))
        for site in sites_details:
            LOG.info(
                "Site: %s (ID: %s, Edges: %s, Segments: %s)",
                site.name,
                site.id,
                site.edge_count,
                site.segment_count,
            )

    def test_detach_objects_and_deconfigure_sites(self):
        """
        Deconfigure Sites: Detach global objects and delete sites.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.sites.deconfigure("sample_sites.yaml")
        LOG.info("Detach objects and deconfigure sites result: %s", result)
        result = graphiant_config.sites.deconfigure("sample_sites.yaml")
        LOG.info("Detach objects and deconfigure sites result (idempotency check): %s", result)
        assert result['changed'] is False, "Detach objects and deconfigure sites idempotency failed"

    def test_attach_objects_to_sites(self):
        """
        Attach Objects: Attach global system objects to existing sites.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.sites.attach_objects("sample_sites.yaml")
        LOG.info("Attach objects to sites result: %s", result)
        result = graphiant_config.sites.attach_objects("sample_sites.yaml")
        LOG.info("Attach objects to sites result (idempotency check): %s", result)
        assert result['changed'] is False, "Attach objects to sites idempotency failed"

    def test_detach_objects_from_sites(self):
        """
        Detach Objects: Detach global system objects from sites.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.sites.detach_objects("sample_sites.yaml")
        LOG.info("Detach objects from sites result: %s", result)
        result = graphiant_config.sites.detach_objects("sample_sites.yaml")
        LOG.info("Detach objects from sites result (idempotency check): %s", result)
        assert result['changed'] is False, "Detach objects from sites idempotency failed"

    def test_attach_global_system_objects_to_site(self):
        """
        Attach Global System Objects (SNMP, Syslog, IPFIX etc) to Sites.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.sites.attach_objects("sample_site_attachments.yaml")
        LOG.info("Attach global system objects to site result: %s", result)
        result = graphiant_config.sites.attach_objects("sample_site_attachments.yaml")
        LOG.info("Attach global system objects to site result (idempotency check): %s", result)
        assert result['changed'] is False, "Attach global system objects to site idempotency failed"

    def test_detach_global_system_objects_from_site(self):
        """
        Detach Global System Objects (SNMP, Syslog, IPFIX etc) from Sites.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.sites.detach_objects("sample_site_attachments.yaml")
        LOG.info("Detach global system objects from site result: %s", result)
        result = graphiant_config.sites.detach_objects("sample_site_attachments.yaml")
        LOG.info("Detach global system objects from site result (idempotency check): %s", result)
        assert result['changed'] is False, "Detach global system objects from site idempotency failed"

    def test_configure_wan_circuits_interfaces(self):
        """
        Configure WAN circuits and wan interfaces for multiple devices in a single operation.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.interfaces.configure_wan_circuits_interfaces(
            circuit_config_file="sample_circuit_config.yaml",
            interface_config_file="sample_interface_config.yaml"
        )
        LOG.info("Configure WAN circuits and interfaces result: %s", result)
        result = graphiant_config.interfaces.configure_wan_circuits_interfaces(
            circuit_config_file="sample_circuit_config.yaml",
            interface_config_file="sample_interface_config.yaml"
        )
        LOG.info("Configure WAN circuits and interfaces result (rerun check): %s", result)
        assert result['changed'] is False, "Configure WAN circuits and interfaces idempotency failed"

    def test_configure_circuits(self):
        """
        Configure Circuits for multiple devices.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.interfaces.configure_circuits(
            circuit_config_file="sample_circuit_config.yaml",
            interface_config_file="sample_interface_config.yaml")
        LOG.info("Configure Circuits result: %s", result)
        result = graphiant_config.interfaces.configure_circuits(
            circuit_config_file="sample_circuit_config.yaml",
            interface_config_file="sample_interface_config.yaml")
        LOG.info("Configure Circuits result (rerun check): %s", result)
        assert result['changed'] is False, "Configure Circuit idempotency failed"

    def test_deconfigure_circuits(self):
        """
        Deconfigure Circuits staticRoutes for multiple devices.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.interfaces.deconfigure_circuits(
            interface_config_file="sample_interface_config.yaml",
            circuit_config_file="sample_circuit_config.yaml")
        LOG.info("Deconfigure Circuits result: %s", result)
        result = graphiant_config.interfaces.deconfigure_circuits(
            interface_config_file="sample_interface_config.yaml",
            circuit_config_file="sample_circuit_config.yaml")
        LOG.info("Deconfigure Circuits result (rerun check): %s", result)
        assert result['changed'] is False, "Deconfigure circuits idempotency failed"

    def test_deconfigure_wan_circuits_interfaces(self):
        """
        Deconfigure WAN circuits and interfaces for multiple devices in a single operation.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.interfaces.deconfigure_wan_circuits_interfaces(
            interface_config_file="sample_interface_config.yaml",
            circuit_config_file="sample_circuit_config.yaml"
        )
        LOG.info("Deconfigure WAN circuits and interfaces result: %s", result)
        result = graphiant_config.interfaces.deconfigure_wan_circuits_interfaces(
            interface_config_file="sample_interface_config.yaml",
            circuit_config_file="sample_circuit_config.yaml"
        )
        LOG.info("Deconfigure WAN circuits and interfaces result (idempotency check): %s", result)
        assert result['changed'] is False, "Deconfigure WAN circuits and interfaces idempotency failed"

    def test_configure_lan_interfaces(self):
        """
        Configure LAN interfaces for multiple devices.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.interfaces.configure_lan_interfaces("sample_interface_config.yaml")
        LOG.info("Configure LAN interfaces result: %s", result)
        result = graphiant_config.interfaces.configure_lan_interfaces("sample_interface_config.yaml")
        LOG.info("Configure LAN interfaces result (rerun check): %s", result)
        assert result['changed'] is False, "Configure LAN interfaces idempotency failed"

    def test_deconfigure_lan_interfaces(self):
        """
        Deconfigure LAN interfaces for multiple devices.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.interfaces.deconfigure_lan_interfaces("sample_interface_config.yaml")
        LOG.info("Deconfigure LAN interfaces result: %s", result)
        result = graphiant_config.interfaces.deconfigure_lan_interfaces("sample_interface_config.yaml")
        LOG.info("Deconfigure LAN interfaces result (rerun check): %s", result)
        assert result['changed'] is False, "Deconfigure LAN interfaces idempotency failed"

    def test_configure_interfaces(self):
        """
        Configure Interfaces of all types.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.interfaces.configure_interfaces(
            interface_config_file="sample_interface_config.yaml",
            circuit_config_file="sample_circuit_config.yaml")
        LOG.info("Configure Interfaces result: %s", result)
        result = graphiant_config.interfaces.configure_interfaces(
            interface_config_file="sample_interface_config.yaml",
            circuit_config_file="sample_circuit_config.yaml")
        LOG.info("Configure Interfaces result (rerun check): %s", result)
        assert result['changed'] is False, "Configure interfaces idempotency failed"

    def test_deconfigure_interfaces(self):
        """
        Deconfigure Interfaces (i.e Reset parent interface to default lan and delete subinterfaces)
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.interfaces.deconfigure_interfaces(
            interface_config_file="sample_interface_config.yaml",
            circuit_config_file="sample_circuit_config.yaml")
        LOG.info("Deconfigure Interfaces result: %s", result)
        result = graphiant_config.interfaces.deconfigure_interfaces(
            interface_config_file="sample_interface_config.yaml",
            circuit_config_file="sample_circuit_config.yaml")
        LOG.info("Deconfigure Interfaces result (idempotency check): %s", result)
        assert result['changed'] is False, "Deconfigure Interfaces idempotency failed"

    def test_configure_vrrp_interfaces(self):
        """
        Configure VRRP (Virtual Router Redundancy Protocol) on interfaces for multiple devices.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.vrrp_interfaces.configure("sample_vrrp_config.yaml")
        LOG.info("Configure VRRP interfaces result: %s", result)
        result = graphiant_config.vrrp_interfaces.configure("sample_vrrp_config.yaml")
        LOG.info("Configure VRRP interfaces result (idempotency check): %s", result)
        assert result['changed'] is False, "Configure VRRP interfaces idempotency failed"

    def test_deconfigure_vrrp_interfaces(self):
        """
        Deconfigure VRRP (Virtual Router Redundancy Protocol) from interfaces for multiple devices.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.vrrp_interfaces.deconfigure("sample_vrrp_config.yaml")
        LOG.info("Deconfigure VRRP interfaces result: %s", result)
        result = graphiant_config.vrrp_interfaces.deconfigure("sample_vrrp_config.yaml")
        LOG.info("Deconfigure VRRP interfaces result (idempotency check): %s", result)
        assert result['changed'] is False, "Deconfigure VRRP interfaces idempotency failed"

    def test_enable_vrrp_interfaces(self):
        """
        Enable existing VRRP (Virtual Router Redundancy Protocol) configurations on interfaces for multiple devices.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.vrrp_interfaces.enable_vrrp_interfaces("sample_vrrp_config.yaml")
        LOG.info("Enable VRRP interfaces result: %s", result)
        result = graphiant_config.vrrp_interfaces.enable_vrrp_interfaces("sample_vrrp_config.yaml")
        LOG.info("Enable VRRP interfaces result (idempotency check): %s", result)
        assert result['changed'] is False, "Enable VRRP interfaces idempotency failed"

    def test_configure_lag_interfaces(self):
        """
        Configure LAG (Link Aggregation Group) on interfaces for multiple devices.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.lag_interfaces.configure("sample_lag_interface_config.yaml")
        LOG.info("Configure LAG interfaces result: %s", result)
        result = graphiant_config.lag_interfaces.configure("sample_lag_interface_config.yaml")
        LOG.info("Configure LAG interfaces result (rerun check): %s", result)

    def test_update_lacp_configs(self):
        """
        Update LACP configurations for multiple devices.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.lag_interfaces.update_lacp_configs("sample_lag_interface_config.yaml")
        LOG.info("Update LACP configurations result: %s", result)
        result = graphiant_config.lag_interfaces.update_lacp_configs("sample_lag_interface_config.yaml")
        LOG.info("Update LACP configurations result (idempotency check): %s", result)
        assert result['changed'] is False, "Update LACP configurations idempotency failed"

    def test_add_lag_members(self):
        """
        Add LAG members to interfaces for multiple devices.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.lag_interfaces.add_lag_members("sample_lag_interface_config.yaml")
        LOG.info("Add LAG members result: %s", result)
        result = graphiant_config.lag_interfaces.add_lag_members("sample_lag_interface_config.yaml")
        LOG.info("Add LAG members result (idempotency check): %s", result)
        assert result['changed'] is False, "Add LAG members idempotency failed"

    def test_remove_lag_members(self):
        """
        Remove LAG members from interfaces for multiple devices.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.lag_interfaces.remove_lag_members("sample_lag_interface_config.yaml")
        LOG.info("Remove LAG members result: %s", result)
        result = graphiant_config.lag_interfaces.remove_lag_members("sample_lag_interface_config.yaml")
        LOG.info("Remove LAG members result (idempotency check): %s", result)
        assert result['changed'] is False, "Remove LAG members idempotency failed"

    def test_delete_lag_subinterfaces(self):
        """
        Delete LAG subinterfaces for multiple devices.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.lag_interfaces.delete_lag_subinterfaces("sample_lag_interface_config.yaml")
        LOG.info("Delete LAG subinterfaces result: %s", result)
        result = graphiant_config.lag_interfaces.delete_lag_subinterfaces("sample_lag_interface_config.yaml")
        LOG.info("Delete LAG subinterfaces result (idempotency check): %s", result)
        assert result['changed'] is False, "Delete LAG subinterfaces idempotency failed"

    def test_deconfigure_lag_interfaces(self):
        """
        Deconfigure LAG (Link Aggregation Group) from interfaces for multiple devices.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.lag_interfaces.deconfigure("sample_lag_interface_config.yaml")
        LOG.info("Deconfigure LAG interfaces result: %s", result)
        result = graphiant_config.lag_interfaces.deconfigure("sample_lag_interface_config.yaml")
        LOG.info("Deconfigure LAG interfaces result (idempotency check): %s", result)
        assert result['changed'] is False, "Deconfigure LAG interfaces idempotency failed"

    def test_configure_bgp_peering(self):
        """
        Configure BGP Peering (exercises camelCase and legacy snake_case fields, per-entry
        ``state: absent``, per-policy detach, and vault MD5 fill).

        ``sample_bgp_peering.yaml`` uses camelCase on edge-1/edge-3 and legacy snake_case
        on edge-2 (proving the aliases work); marks a neighbor and an aggregation
        ``state: absent`` (removed under configure); detaches one neighbor's inbound policy
        via ``ipv4_inbound_filter: absent``; and leaves a neighbor's ``md5Password`` unset so
        it is filled from ``vault_bgp_peering_md5_passwords`` in ``vault_secrets.yml.example``.
        Second run should be idempotent (changed=False) if desired state already matches.
        """
        graphiant_config = graphiant_config_from_read_config()
        config_path = graphiant_config.config_utils.config_path
        vault_md5 = vault_dict_from_example(config_path, "vault_bgp_peering_md5_passwords")

        result = graphiant_config.bgp.configure("sample_bgp_peering.yaml", vault_md5)
        LOG.info("Configure BGP peering result: %s", result)
        result = graphiant_config.bgp.configure("sample_bgp_peering.yaml", vault_md5)
        LOG.info("Configure BGP peering result (idempotency check): %s", result)
        assert result['changed'] is False, "Configure BGP peering idempotency failed"

    def test_deconfigure_bgp_peering(self):
        """
        Deconfigure BGP Peering.

        Second run should be idempotent (changed=False) when they are already absent.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.bgp.deconfigure("sample_bgp_peering.yaml")
        LOG.info("Deconfigure BGP peering result: %s", result)
        result = graphiant_config.bgp.deconfigure("sample_bgp_peering.yaml")
        LOG.info("Deconfigure BGP peering result (idempotency check): %s", result)
        assert result['changed'] is False, "Deconfigure BGP peering idempotency failed"

    def test_detach_policies_from_bgp_peers(self):
        """
        Detach policies from BGP peers.

        Configures first so routing policies are attached regardless of test order, then asserts
        the first detach reports a real change -- a regression guard for the case where detach
        falsely reported "already detached" while a policy was still attached (it compared only
        timers/BFD, which matched). The second detach must be idempotent (changed=False) once the
        policies are gone.
        """
        graphiant_config = graphiant_config_from_read_config()
        # Attach policies first so this test does not depend on test_configure_bgp_peering running first.
        graphiant_config.bgp.configure("sample_bgp_peering.yaml")
        result = graphiant_config.bgp.detach_policies("sample_bgp_peering.yaml")
        LOG.info("Detach BGP policies result: %s", result)
        assert result['changed'] is True, (
            "First detach must report a change when policies are still attached"
        )
        assert result.get('configured_devices'), (
            "First detach must list the device(s) whose policies were detached"
        )
        result = graphiant_config.bgp.detach_policies("sample_bgp_peering.yaml")
        LOG.info("Detach BGP policies result (idempotency check): %s", result)
        assert result['changed'] is False, "Detach BGP policies idempotency failed"

    def test_create_data_exchange_services(self):
        """
        Create Data Exchange Services.
        """
        graphiant_config = graphiant_config_from_read_config()
        graphiant_config.data_exchange.create_services("de_workflows_configs/sample_data_exchange_services.yaml")

    def test_create_data_exchange_services_idempotent(self):
        """
        Create Data Exchange Services again with same config — existing services must be skipped (no change).
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.data_exchange.create_services(
            "de_workflows_configs/sample_data_exchange_services.yaml"
        )
        self.assertFalse(result["changed"], f"Expected no change on idempotent create_services, got: {result}")
        self.assertTrue(result["skipped"], f"Expected services to be skipped, got: {result}")
        self.assertFalse(result["created"], f"Expected no new services to be created, got: {result}")

    def test_get_data_exchange_services_summary(self):
        """
        Get Data Exchange Services Summary.
        """
        graphiant_config = graphiant_config_from_read_config()
        graphiant_config.data_exchange.get_services_summary()

    def test_update_data_exchange_services(self):
        """
        Update Data Exchange Services prefixTags.
        """
        graphiant_config = graphiant_config_from_read_config()
        graphiant_config.data_exchange.update_services(
            "de_workflows_configs/sample_data_exchange_services_update.yaml"
        )

    def test_update_data_exchange_services_idempotent(self):
        """
        Update Data Exchange Services again with same config — should be skipped (no change).
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.data_exchange.update_services(
            "de_workflows_configs/sample_data_exchange_services_update.yaml"
        )
        self.assertFalse(result["changed"], f"Expected no change on idempotent update, got: {result}")
        self.assertTrue(result["skipped"], f"Expected services to be skipped, got: {result}")

    def test_update_data_exchange_services_restore(self):
        """
        Restore Data Exchange Services to original prefixTags after update test.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.data_exchange.update_services(
            "de_workflows_configs/sample_data_exchange_services.yaml"
        )
        self.assertTrue(result["changed"], f"Expected restore to change the service, got: {result}")

    def test_create_data_exchange_services_client_to_server(self):
        """
        Create a client_to_server Data Exchange service (NAT pools).
        """
        graphiant_config = graphiant_config_from_read_config()
        graphiant_config.data_exchange.create_services(
            "de_workflows_configs/sample_data_exchange_services_client_to_server.yaml"
        )

    def test_create_data_exchange_services_client_to_server_idempotent(self):
        """
        Create the client_to_server service again with the same config — must be skipped (no change).
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.data_exchange.create_services(
            "de_workflows_configs/sample_data_exchange_services_client_to_server.yaml"
        )
        self.assertFalse(result["changed"], f"Expected no change on idempotent create_services, got: {result}")
        self.assertTrue(result["skipped"], f"Expected service to be skipped, got: {result}")
        self.assertFalse(result["created"], f"Expected no new services to be created, got: {result}")

    def test_create_data_exchange_services_graphiant_peer_client_to_server(self):
        """
        Create the client_to_server service for the Graphiant-customer scenario (issue #154).
        Requires GRAPHIANT_PROXY_TENANT_USERNAME — this service is created there, matched to a
        "graphiant_peer" customer, and accepted from the main tenant with no policy.siteToSiteVpn
        at all (see test_accept_data_exchange_invitation_graphiant_peer_client_to_server).
        """
        graphiant_config = graphiant_config_from_read_config(proxy_tenant=True)
        graphiant_config.data_exchange.create_services(
            "de_workflows_configs/sample_data_exchange_services_graphiant_peer_client_to_server.yaml"
        )

    def test_create_data_exchange_services_graphiant_peer_client_to_server_idempotent(self):
        """
        Create the Graphiant-customer client_to_server service again — must be skipped (no change).
        """
        graphiant_config = graphiant_config_from_read_config(proxy_tenant=True)
        result = graphiant_config.data_exchange.create_services(
            "de_workflows_configs/sample_data_exchange_services_graphiant_peer_client_to_server.yaml"
        )
        self.assertFalse(result["changed"], f"Expected no change on idempotent create_services, got: {result}")
        self.assertTrue(result["skipped"], f"Expected service to be skipped, got: {result}")
        self.assertFalse(result["created"], f"Expected no new services to be created, got: {result}")

    def test_update_data_exchange_services_client_to_server(self):
        """
        Update the client_to_server service's prefixTags and NAT pools (natTranslationMode).
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.data_exchange.update_services(
            "de_workflows_configs/sample_data_exchange_services_client_to_server_update.yaml"
        )
        self.assertTrue(result["changed"], f"Expected update to change the service, got: {result}")

    def test_update_data_exchange_services_client_to_server_idempotent(self):
        """
        Update the client_to_server service again with the same config — must be skipped (no change).
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.data_exchange.update_services(
            "de_workflows_configs/sample_data_exchange_services_client_to_server_update.yaml"
        )
        self.assertFalse(result["changed"], f"Expected no change on idempotent update, got: {result}")
        self.assertTrue(result["skipped"], f"Expected service to be skipped, got: {result}")

    def test_update_data_exchange_services_client_to_server_restore(self):
        """
        Restore the client_to_server service's prefixTags/NAT pools to their original values.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.data_exchange.update_services(
            "de_workflows_configs/sample_data_exchange_services_client_to_server.yaml"
        )
        self.assertTrue(result["changed"], f"Expected restore to change the service, got: {result}")

    def test_delete_data_exchange_services(self):
        """
        Delete Data Exchange Services.
        """
        graphiant_config = graphiant_config_from_read_config()
        graphiant_config.data_exchange.delete_services("de_workflows_configs/sample_data_exchange_services.yaml")

    def test_delete_data_exchange_services_idempotent(self):
        """
        Delete Data Exchange Services again — already-deleted services must be skipped (no change).
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.data_exchange.delete_services(
            "de_workflows_configs/sample_data_exchange_services.yaml"
        )
        self.assertFalse(result["changed"], f"Expected no change on idempotent delete_services, got: {result}")
        self.assertTrue(result["skipped"], f"Expected services to be skipped, got: {result}")
        self.assertFalse(result["deleted"], f"Expected no services to be deleted, got: {result}")

    def test_delete_data_exchange_services_client_to_server(self):
        """
        Delete the client_to_server Data Exchange service.
        """
        graphiant_config = graphiant_config_from_read_config()
        graphiant_config.data_exchange.delete_services(
            "de_workflows_configs/sample_data_exchange_services_client_to_server.yaml"
        )

    def test_delete_data_exchange_services_client_to_server_idempotent(self):
        """
        Delete the client_to_server service again — already deleted, must be skipped (no change).
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.data_exchange.delete_services(
            "de_workflows_configs/sample_data_exchange_services_client_to_server.yaml"
        )
        self.assertFalse(result["changed"], f"Expected no change on idempotent delete_services, got: {result}")
        self.assertTrue(result["skipped"], f"Expected service to be skipped, got: {result}")
        self.assertFalse(result["deleted"], f"Expected no services to be deleted, got: {result}")

    def test_delete_data_exchange_services_graphiant_peer_client_to_server(self):
        """
        Delete the Graphiant-customer client_to_server service (issue #154 cleanup). Requires
        GRAPHIANT_PROXY_TENANT_USERNAME. Run after test_delete_data_exchange_customers_graphiant_peer
        — the customer must be deleted first (services can't be deleted while a customer is matched).
        """
        graphiant_config = graphiant_config_from_read_config(proxy_tenant=True)
        graphiant_config.data_exchange.delete_services(
            "de_workflows_configs/sample_data_exchange_services_graphiant_peer_client_to_server.yaml"
        )

    def test_delete_data_exchange_services_graphiant_peer_client_to_server_idempotent(self):
        """
        Delete the Graphiant-customer service again — already deleted, must be skipped (no change).
        """
        graphiant_config = graphiant_config_from_read_config(proxy_tenant=True)
        result = graphiant_config.data_exchange.delete_services(
            "de_workflows_configs/sample_data_exchange_services_graphiant_peer_client_to_server.yaml"
        )
        self.assertFalse(result["changed"], f"Expected no change on idempotent delete_services, got: {result}")
        self.assertTrue(result["skipped"], f"Expected service to be skipped, got: {result}")
        self.assertFalse(result["deleted"], f"Expected no services to be deleted, got: {result}")

    def test_create_data_exchange_customers(self):
        """
        Create Data Exchange Customers.
        """
        graphiant_config = graphiant_config_from_read_config()
        graphiant_config.data_exchange.create_customers("de_workflows_configs/sample_data_exchange_customers.yaml")

    def test_create_data_exchange_customers_idempotent(self):
        """
        Create Data Exchange Customers again with same config — existing customers must be skipped (no change).
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.data_exchange.create_customers(
            "de_workflows_configs/sample_data_exchange_customers.yaml"
        )
        self.assertFalse(result["changed"], f"Expected no change on idempotent create_customers, got: {result}")
        self.assertTrue(result["skipped"], f"Expected customers to be skipped, got: {result}")
        self.assertFalse(result["created"], f"Expected no new customers to be created, got: {result}")

    def test_create_data_exchange_customers_graphiant_peer(self):
        """
        Create a "graphiant_peer" Data Exchange customer (issue #154) — a business already on
        the Graphiant network, as opposed to "non_graphiant_peer" (see
        sample_data_exchange_customers.yaml). Requires GRAPHIANT_PROXY_TENANT_USERNAME — this
        customer is created there, matched to a client_to_server service, and accepted from the
        main tenant with no policy.siteToSiteVpn at all.
        """
        graphiant_config = graphiant_config_from_read_config(proxy_tenant=True)
        graphiant_config.data_exchange.create_customers(
            "de_workflows_configs/sample_data_exchange_customers_graphiant_peer.yaml"
        )

    def test_create_data_exchange_customers_graphiant_peer_idempotent(self):
        """
        Create the graphiant_peer customer again with same config — must be skipped (no change).
        """
        graphiant_config = graphiant_config_from_read_config(proxy_tenant=True)
        result = graphiant_config.data_exchange.create_customers(
            "de_workflows_configs/sample_data_exchange_customers_graphiant_peer.yaml"
        )
        self.assertFalse(result["changed"], f"Expected no change on idempotent create_customers, got: {result}")
        self.assertTrue(result["skipped"], f"Expected customer to be skipped, got: {result}")
        self.assertFalse(result["created"], f"Expected no new customers to be created, got: {result}")

    def test_update_data_exchange_customers(self):
        """
        Update Data Exchange Customer's invite.adminEmails (adds a second email).
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.data_exchange.update_customers(
            "de_workflows_configs/sample_data_exchange_customers_update.yaml"
        )
        self.assertTrue(result["changed"], f"Expected update to change the customer, got: {result}")

    def test_update_data_exchange_customers_idempotent(self):
        """
        Update Data Exchange Customer again with same config — should be skipped (no change).
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.data_exchange.update_customers(
            "de_workflows_configs/sample_data_exchange_customers_update.yaml"
        )
        self.assertFalse(result["changed"], f"Expected no change on idempotent update, got: {result}")
        self.assertTrue(result["skipped"], f"Expected customer to be skipped, got: {result}")

    def test_update_data_exchange_customers_restore(self):
        """
        Restore Data Exchange Customer's invite.adminEmails to its original single-email value.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.data_exchange.update_customers(
            "de_workflows_configs/sample_data_exchange_customers.yaml"
        )
        self.assertTrue(result["changed"], f"Expected restore to change the customer, got: {result}")

    def test_get_data_exchange_customers_summary(self):
        """
        Get Data Exchange Customers Summary.
        """
        graphiant_config = graphiant_config_from_read_config()
        graphiant_config.data_exchange.get_customers_summary()

    def test_match_data_exchange_service_to_customers(self):
        """
        Match Data Exchange Service to Customer.
        """
        graphiant_config = graphiant_config_from_read_config()
        graphiant_config.data_exchange.match_service_to_customers(
            "de_workflows_configs/sample_data_exchange_matches.yaml")

    def test_match_data_exchange_service_to_customers_idempotent(self):
        """
        Match Data Exchange Service to Customer again — already-matched pairs must be skipped (no change).
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.data_exchange.match_service_to_customers(
            "de_workflows_configs/sample_data_exchange_matches.yaml"
        )
        self.assertFalse(result["changed"], f"Expected no change on idempotent match, got: {result}")
        self.assertTrue(result["skipped"], f"Expected matches to be skipped, got: {result}")
        self.assertFalse(result["matched"], f"Expected no new matches to be created, got: {result}")
        self.assertFalse(result["failed"], f"Expected no match failures, got: {result}")

    def test_match_data_exchange_service_to_customers_client_to_server(self):
        """
        Match a client_to_server Data Exchange service to a customer via consumerPrefixes
        (no NAT translation at match time — that's producer-side, set at service creation).
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.data_exchange.match_service_to_customers(
            "de_workflows_configs/sample_data_exchange_matches_client_to_server.yaml"
        )
        LOG.info("Match client_to_server service to customer result: %s", result)
        self.assertTrue(result["matched"], f"Expected a new match to be created, got: {result}")
        self.assertFalse(result["failed"], f"Expected no match failures, got: {result}")

    def test_match_data_exchange_service_to_customers_client_to_server_idempotent(self):
        """
        Match the client_to_server service to the customer again — already-matched, must be skipped.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.data_exchange.match_service_to_customers(
            "de_workflows_configs/sample_data_exchange_matches_client_to_server.yaml"
        )
        self.assertFalse(result["changed"], f"Expected no change on idempotent match, got: {result}")
        self.assertTrue(result["skipped"], f"Expected match to be skipped, got: {result}")
        self.assertFalse(result["matched"], f"Expected no new matches to be created, got: {result}")
        self.assertFalse(result["failed"], f"Expected no match failures, got: {result}")

    def test_match_data_exchange_service_to_customers_graphiant_peer_client_to_server(self):
        """
        Match the Graphiant-customer client_to_server service to "graphiant-customer-1"
        (issue #154). Requires GRAPHIANT_PROXY_TENANT_USERNAME. Saves the matches_responses file
        consumed by test_accept_data_exchange_invitation_graphiant_peer_client_to_server (run
        from the main tenant).
        """
        graphiant_config = graphiant_config_from_read_config(proxy_tenant=True)
        result = graphiant_config.data_exchange.match_service_to_customers(
            "de_workflows_configs/sample_data_exchange_matches_graphiant_peer_client_to_server.yaml"
        )
        LOG.info("Match Graphiant-customer client_to_server service to customer result: %s", result)
        self.assertTrue(result["matched"], f"Expected a new match to be created, got: {result}")
        self.assertFalse(result["failed"], f"Expected no match failures, got: {result}")

    def test_match_data_exchange_service_to_customers_graphiant_peer_client_to_server_idempotent(self):
        """
        Match the Graphiant-customer service/customer pair again — already-matched, must be skipped.
        """
        graphiant_config = graphiant_config_from_read_config(proxy_tenant=True)
        result = graphiant_config.data_exchange.match_service_to_customers(
            "de_workflows_configs/sample_data_exchange_matches_graphiant_peer_client_to_server.yaml"
        )
        self.assertFalse(result["changed"], f"Expected no change on idempotent match, got: {result}")
        self.assertTrue(result["skipped"], f"Expected match to be skipped, got: {result}")
        self.assertFalse(result["matched"], f"Expected no new matches to be created, got: {result}")
        self.assertFalse(result["failed"], f"Expected no match failures, got: {result}")

    def test_delete_data_exchange_customers(self):
        """
        Delete Data Exchange Customers.
        """
        graphiant_config = graphiant_config_from_read_config()
        graphiant_config.data_exchange.delete_customers("de_workflows_configs/sample_data_exchange_customers.yaml")

    def test_delete_data_exchange_customers_idempotent(self):
        """
        Delete Data Exchange Customers again — already-deleted customers must be skipped (no change).
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.data_exchange.delete_customers(
            "de_workflows_configs/sample_data_exchange_customers.yaml"
        )
        self.assertFalse(result["changed"], f"Expected no change on idempotent delete_customers, got: {result}")
        self.assertTrue(result["skipped"], f"Expected customers to be skipped, got: {result}")
        self.assertFalse(result["deleted"], f"Expected no customers to be deleted, got: {result}")

    def test_delete_data_exchange_customers_graphiant_peer(self):
        """
        Delete the "graphiant_peer" Data Exchange customer (issue #154 cleanup). Requires
        GRAPHIANT_PROXY_TENANT_USERNAME. Run before
        test_delete_data_exchange_services_graphiant_peer_client_to_server — customers must be
        deleted before services they depend on.
        """
        graphiant_config = graphiant_config_from_read_config(proxy_tenant=True)
        graphiant_config.data_exchange.delete_customers(
            "de_workflows_configs/sample_data_exchange_customers_graphiant_peer.yaml"
        )

    def test_delete_data_exchange_customers_graphiant_peer_idempotent(self):
        """
        Delete the graphiant_peer customer again — already deleted, must be skipped (no change).
        """
        graphiant_config = graphiant_config_from_read_config(proxy_tenant=True)
        result = graphiant_config.data_exchange.delete_customers(
            "de_workflows_configs/sample_data_exchange_customers_graphiant_peer.yaml"
        )
        self.assertFalse(result["changed"], f"Expected no change on idempotent delete_customers, got: {result}")
        self.assertTrue(result["skipped"], f"Expected customer to be skipped, got: {result}")
        self.assertFalse(result["deleted"], f"Expected no customers to be deleted, got: {result}")

    def test_create_data_exchange_services_scale(self):
        """
        Create Data Exchange Services — scale config (24 services).
        Pre-req for scale acceptance tests.
        """
        graphiant_config = graphiant_config_from_read_config()
        graphiant_config.data_exchange.create_services(
            "de_workflows_configs/sample_data_exchange_services_scale.yaml"
        )

    def test_create_data_exchange_customers_scale(self):
        """
        Create Data Exchange Customers — scale config (50 customers).
        Pre-req for scale acceptance tests.
        """
        graphiant_config = graphiant_config_from_read_config()
        graphiant_config.data_exchange.create_customers(
            "de_workflows_configs/sample_data_exchange_customers_scale.yaml"
        )

    def test_match_data_exchange_service_to_customers_scale(self):
        """
        Match Data Exchange Services to Customers — scale config (100 matches).
        Saves match responses to sample_data_exchange_matches_scale_responses_latest.json.
        Pre-req for scale acceptance tests.
        """
        graphiant_config = graphiant_config_from_read_config()
        graphiant_config.data_exchange.match_service_to_customers(
            "de_workflows_configs/sample_data_exchange_matches_scale.yaml"
        )

    def test_delete_data_exchange_customers_scale(self):
        """
        Delete Data Exchange Customers — scale config (50 customers).
        Cleanup after scale acceptance tests.
        """
        graphiant_config = graphiant_config_from_read_config()
        graphiant_config.data_exchange.delete_customers(
            "de_workflows_configs/sample_data_exchange_customers_scale.yaml"
        )

    def test_delete_data_exchange_services_scale(self):
        """
        Delete Data Exchange Services — scale config (24 services).
        Cleanup after scale acceptance tests.
        """
        graphiant_config = graphiant_config_from_read_config()
        graphiant_config.data_exchange.delete_services(
            "de_workflows_configs/sample_data_exchange_services_scale.yaml"
        )

    def _acceptance_vault(self, graphiant_config):
        """Helper: load vault secrets for acceptance tests."""
        config_path = graphiant_config.config_utils.config_path
        return (
            vault_dict_from_example(config_path, "vault_data_exchange_bgp_md5_passwords"),
            vault_dict_from_example(config_path, "vault_data_exchange_psk"),
        )

    def test_configure_data_exchange_lan_interfaces(self):
        """
        Configure LAN interfaces on producer edge devices for Data Exchange (main tenant).
        Uses de_workflows_configs/sample_edge_lan_interfaces_config.yaml — attaches
        "lan-segment-3" to edge-1/2/3-sdktest, matching
        playbooks/de_workflows/00_dataex_lan_interface_prerequisites.yml's default config_file.
        Runs twice to verify idempotency.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.interfaces.configure_lan_interfaces(
            "de_workflows_configs/sample_edge_lan_interfaces_config.yaml")
        LOG.info("Configure DE LAN interfaces result: %s", result)
        result = graphiant_config.interfaces.configure_lan_interfaces(
            "de_workflows_configs/sample_edge_lan_interfaces_config.yaml")
        LOG.info("Configure DE LAN interfaces result (idempotency check): %s", result)

    def test_configure_data_exchange_global_lan_segments(self):
        """
        Configure global LAN segments required for Data Exchange acceptance tests (proxy tenant
        — requires GRAPHIANT_PROXY_TENANT_USERNAME).
        Uses de_workflows_configs/sample_global_lan_segments.yaml (includes customer-1-segment
        and FinanceBank-* segments used by acceptance and scale configs).
        Runs twice to verify idempotency.
        """
        graphiant_config = graphiant_config_from_read_config(proxy_tenant=True)
        result = graphiant_config.global_config.configure("de_workflows_configs/sample_global_lan_segments.yaml")
        LOG.info("Configure DE global LAN segments result: %s", result)
        result = graphiant_config.global_config.configure("de_workflows_configs/sample_global_lan_segments.yaml")
        LOG.info("Configure DE global LAN segments result (idempotency check): %s", result)
        self.assertFalse(result.get("failed"), f"Configure DE global LAN segments failed: {result}")

    def test_accept_data_exchange_invitation_check_mode(self):
        """
        Accept Data Exchange Service Invitation in check mode (requires GRAPHIANT_PROXY_TENANT_USERNAME).
        Validates the full payload construction and SDK schema validation without calling the API.
        Expected: changed=True (would accept), total_accepted=1, status="check_mode", no failures.
        """
        graphiant_config = graphiant_config_from_read_config(check_mode=True, proxy_tenant=True)
        vault_bgp_md5, vault_psk = self._acceptance_vault(graphiant_config)
        config_file = "de_workflows_configs/sample_data_exchange_acceptance.yaml"
        matches_file = "de_workflows_configs/output/sample_data_exchange_matches_responses_latest.json"

        result = graphiant_config.data_exchange.accept_invitation(
            config_file, matches_file, vault_bgp_md5=vault_bgp_md5, vault_psk=vault_psk
        )
        LOG.info("Accept invitation (check mode) result: %s", result)

        self.assertTrue(result["changed"], "check_mode: expected changed=True (would have accepted)")
        self.assertEqual(result["total_processed"], 1)
        self.assertEqual(result["total_accepted"], 1)
        self.assertEqual(result["total_skipped"], 0)
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["results"][0]["status"], "check_mode")

    def test_accept_data_exchange_invitation_legacy_shape_check_mode(self):
        """
        Accept Data Exchange Service Invitation using the legacy flat config shape (requires
        GRAPHIANT_PROXY_TENANT_USERNAME). Targets the exact same customer/service as
        sample_data_exchange_acceptance.yaml, just written in the old shape, to prove
        accept_invitation auto-translates it to the same resolved payload — not a breaking
        change. Check mode only: does not call the real API.
        Expected: changed=True (would accept), total_accepted=1, status="check_mode", no failures.
        """
        graphiant_config = graphiant_config_from_read_config(check_mode=True, proxy_tenant=True)
        vault_bgp_md5, vault_psk = self._acceptance_vault(graphiant_config)
        config_file = "de_workflows_configs/sample_data_exchange_acceptance_legacy.yaml"
        matches_file = "de_workflows_configs/output/sample_data_exchange_matches_responses_latest.json"

        result = graphiant_config.data_exchange.accept_invitation(
            config_file, matches_file, vault_bgp_md5=vault_bgp_md5, vault_psk=vault_psk
        )
        LOG.info("Accept invitation (legacy shape, check mode) result: %s", result)

        self.assertTrue(result["changed"], "check_mode: expected changed=True (would have accepted)")
        self.assertEqual(result["total_processed"], 1)
        self.assertEqual(result["total_accepted"], 1)
        self.assertEqual(result["total_skipped"], 0)
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["results"][0]["status"], "check_mode")

    def test_accept_data_exchange_invitation(self):
        """
        Accept Data Exchange Service Invitation — live mode (requires GRAPHIANT_PROXY_TENANT_USERNAME).
        Expected: changed=True, total_accepted=1, total_skipped=0, status="success".
        """
        graphiant_config = graphiant_config_from_read_config(proxy_tenant=True)
        vault_bgp_md5, vault_psk = self._acceptance_vault(graphiant_config)
        config_file = "de_workflows_configs/sample_data_exchange_acceptance.yaml"
        matches_file = "de_workflows_configs/output/sample_data_exchange_matches_responses_latest.json"

        result = graphiant_config.data_exchange.accept_invitation(
            config_file, matches_file, vault_bgp_md5=vault_bgp_md5, vault_psk=vault_psk
        )
        LOG.info("Accept invitation result: %s", result)

        self.assertTrue(result["changed"], "Expected changed=True on first acceptance")
        self.assertEqual(result["total_processed"], 1)
        self.assertEqual(result["total_accepted"], 1)
        self.assertEqual(result["total_skipped"], 0)
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["results"][0]["status"], "success")

    def test_accept_data_exchange_invitation_idempotent(self):
        """
        Accept Data Exchange Service Invitation again — already accepted (requires
        GRAPHIANT_PROXY_TENANT_USERNAME). Expected: changed=False, total_skipped=1, total_accepted=0
        (idempotent).
        """
        graphiant_config = graphiant_config_from_read_config(proxy_tenant=True)
        vault_bgp_md5, vault_psk = self._acceptance_vault(graphiant_config)
        config_file = "de_workflows_configs/sample_data_exchange_acceptance.yaml"
        matches_file = "de_workflows_configs/output/sample_data_exchange_matches_responses_latest.json"

        result = graphiant_config.data_exchange.accept_invitation(
            config_file, matches_file, vault_bgp_md5=vault_bgp_md5, vault_psk=vault_psk
        )
        LOG.info("Accept invitation (idempotent) result: %s", result)

        self.assertFalse(result["changed"], "Expected changed=False when already accepted")
        self.assertEqual(result["total_processed"], 1)
        self.assertEqual(result["total_accepted"], 0)
        self.assertEqual(result["total_skipped"], 1)
        self.assertEqual(result["results"][0]["status"], "skipped")

    def test_accept_data_exchange_invitation_client_to_server_check_mode(self):
        """
        Accept a client_to_server Data Exchange Service Invitation in check mode
        (requires GRAPHIANT_PROXY_TENANT_USERNAME). Same payload shape as peering_service,
        except policy.natTranslationMode is omitted (client_to_server NAT is producer-side).
        Expected: changed=True (would accept), total_accepted=1, status="check_mode", no failures.
        """
        graphiant_config = graphiant_config_from_read_config(check_mode=True, proxy_tenant=True)
        vault_bgp_md5, vault_psk = self._acceptance_vault(graphiant_config)
        config_file = "de_workflows_configs/sample_data_exchange_acceptance_client_to_server.yaml"
        matches_file = "de_workflows_configs/output/sample_data_exchange_matches_client_to_server_responses_latest.json"

        result = graphiant_config.data_exchange.accept_invitation(
            config_file, matches_file, vault_bgp_md5=vault_bgp_md5, vault_psk=vault_psk
        )
        LOG.info("Accept client_to_server invitation (check mode) result: %s", result)

        self.assertTrue(result["changed"], "check_mode: expected changed=True (would have accepted)")
        self.assertEqual(result["total_processed"], 1)
        self.assertEqual(result["total_accepted"], 1)
        self.assertEqual(result["total_skipped"], 0)
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["results"][0]["status"], "check_mode")

    def test_accept_data_exchange_invitation_client_to_server(self):
        """
        Accept a client_to_server Data Exchange Service Invitation — live mode
        (requires GRAPHIANT_PROXY_TENANT_USERNAME).
        Expected: changed=True, total_accepted=1, total_skipped=0, status="success".
        """
        graphiant_config = graphiant_config_from_read_config(proxy_tenant=True)
        vault_bgp_md5, vault_psk = self._acceptance_vault(graphiant_config)
        config_file = "de_workflows_configs/sample_data_exchange_acceptance_client_to_server.yaml"
        matches_file = "de_workflows_configs/output/sample_data_exchange_matches_client_to_server_responses_latest.json"

        result = graphiant_config.data_exchange.accept_invitation(
            config_file, matches_file, vault_bgp_md5=vault_bgp_md5, vault_psk=vault_psk
        )
        LOG.info("Accept client_to_server invitation result: %s", result)

        self.assertTrue(result["changed"], "Expected changed=True on first acceptance")
        self.assertEqual(result["total_processed"], 1)
        self.assertEqual(result["total_accepted"], 1)
        self.assertEqual(result["total_skipped"], 0)
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["results"][0]["status"], "success")

    def test_accept_data_exchange_invitation_client_to_server_idempotent(self):
        """
        Accept the client_to_server invitation again — already accepted (requires
        GRAPHIANT_PROXY_TENANT_USERNAME). Expected: changed=False, total_skipped=1 (idempotent).
        """
        graphiant_config = graphiant_config_from_read_config(proxy_tenant=True)
        vault_bgp_md5, vault_psk = self._acceptance_vault(graphiant_config)
        config_file = "de_workflows_configs/sample_data_exchange_acceptance_client_to_server.yaml"
        matches_file = "de_workflows_configs/output/sample_data_exchange_matches_client_to_server_responses_latest.json"

        result = graphiant_config.data_exchange.accept_invitation(
            config_file, matches_file, vault_bgp_md5=vault_bgp_md5, vault_psk=vault_psk
        )
        LOG.info("Accept client_to_server invitation (idempotent) result: %s", result)

        self.assertFalse(result["changed"], "Expected changed=False when already accepted")
        self.assertEqual(result["total_processed"], 1)
        self.assertEqual(result["total_accepted"], 0)
        self.assertEqual(result["total_skipped"], 1)
        self.assertEqual(result["results"][0]["status"], "skipped")

    def test_accept_data_exchange_invitation_graphiant_peer_client_to_server_check_mode(self):
        """
        Accept a client_to_server invitation for a Graphiant customer in check mode (issue #154;
        requires MAIN tenant creds — opposite of the other accept_invitation tests, since this
        scenario's service/customer/match are created in the proxy tenant and consumed back by
        the main tenant). policy.siteToSiteVpn is entirely absent from
        sample_data_exchange_acceptance_graphiant_peer_client_to_server.yaml — accept_invitation
        must confirm this via peer_type=graphiant_peer (from get_matching_customers_for_service)
        and proceed without requiring a vpnProfile.
        Expected: changed=True (would accept), total_accepted=1, status="check_mode", no failures.
        """
        graphiant_config = graphiant_config_from_read_config(check_mode=True)
        vault_bgp_md5, vault_psk = self._acceptance_vault(graphiant_config)
        config_file = "de_workflows_configs/sample_data_exchange_acceptance_graphiant_peer_client_to_server.yaml"
        matches_file = (
            "de_workflows_configs/output/"
            "sample_data_exchange_matches_graphiant_peer_client_to_server_responses_latest.json"
        )

        result = graphiant_config.data_exchange.accept_invitation(
            config_file, matches_file, vault_bgp_md5=vault_bgp_md5, vault_psk=vault_psk
        )
        LOG.info("Accept Graphiant-customer client_to_server invitation (check mode) result: %s", result)

        self.assertTrue(result["changed"], "check_mode: expected changed=True (would have accepted)")
        self.assertEqual(result["total_processed"], 1)
        self.assertEqual(result["total_accepted"], 1)
        self.assertEqual(result["total_skipped"], 0)
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["results"][0]["status"], "check_mode")

    def test_accept_data_exchange_invitation_graphiant_peer_client_to_server(self):
        """
        Accept a client_to_server invitation for a Graphiant customer — live mode (issue #154;
        requires MAIN tenant creds). No vpnProfile is provided or needed: the customer's
        peer_type is "graphiant_peer", so no Site-to-Site VPN Connection is established.
        Expected: changed=True, total_accepted=1, total_skipped=0, status="success".
        """
        graphiant_config = graphiant_config_from_read_config()
        vault_bgp_md5, vault_psk = self._acceptance_vault(graphiant_config)
        config_file = "de_workflows_configs/sample_data_exchange_acceptance_graphiant_peer_client_to_server.yaml"
        matches_file = (
            "de_workflows_configs/output/"
            "sample_data_exchange_matches_graphiant_peer_client_to_server_responses_latest.json"
        )

        result = graphiant_config.data_exchange.accept_invitation(
            config_file, matches_file, vault_bgp_md5=vault_bgp_md5, vault_psk=vault_psk
        )
        LOG.info("Accept Graphiant-customer client_to_server invitation result: %s", result)

        self.assertTrue(result["changed"], "Expected changed=True on first acceptance")
        self.assertEqual(result["total_processed"], 1)
        self.assertEqual(result["total_accepted"], 1)
        self.assertEqual(result["total_skipped"], 0)
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["results"][0]["status"], "success")

    def test_accept_data_exchange_invitation_graphiant_peer_client_to_server_idempotent(self):
        """
        Accept the Graphiant-customer invitation again — already accepted (requires MAIN tenant
        creds). Expected: changed=False, total_skipped=1 (idempotent).
        """
        graphiant_config = graphiant_config_from_read_config()
        vault_bgp_md5, vault_psk = self._acceptance_vault(graphiant_config)
        config_file = "de_workflows_configs/sample_data_exchange_acceptance_graphiant_peer_client_to_server.yaml"
        matches_file = (
            "de_workflows_configs/output/"
            "sample_data_exchange_matches_graphiant_peer_client_to_server_responses_latest.json"
        )

        result = graphiant_config.data_exchange.accept_invitation(
            config_file, matches_file, vault_bgp_md5=vault_bgp_md5, vault_psk=vault_psk
        )
        LOG.info("Accept Graphiant-customer client_to_server invitation (idempotent) result: %s", result)

        self.assertFalse(result["changed"], "Expected changed=False when already accepted")
        self.assertEqual(result["total_processed"], 1)
        self.assertEqual(result["total_accepted"], 0)
        self.assertEqual(result["total_skipped"], 1)
        self.assertEqual(result["results"][0]["status"], "skipped")

    def test_accept_data_exchange_invitation_scale_check_mode(self):
        """
        Accept multiple Data Exchange Service Invitations in check mode — scale config
        (requires GRAPHIANT_PROXY_TENANT_USERNAME).
        Validates payload construction and SDK schema validation for all acceptances without calling the API.
        Expected: no failures across all acceptances, all statuses="check_mode".
        """
        graphiant_config = graphiant_config_from_read_config(check_mode=True, proxy_tenant=True)
        vault_bgp_md5, vault_psk = self._acceptance_vault(graphiant_config)
        config_file = "de_workflows_configs/sample_data_exchange_acceptance_scale.yaml"
        matches_file = "de_workflows_configs/output/sample_data_exchange_matches_scale_responses_latest.json"

        result = graphiant_config.data_exchange.accept_invitation(
            config_file, matches_file, vault_bgp_md5=vault_bgp_md5, vault_psk=vault_psk
        )
        LOG.info("Accept invitation scale (check mode) result summary: processed=%s accepted=%s skipped=%s",
                 result["total_processed"], result["total_accepted"], result["total_skipped"])

        failed = [r for r in result["results"] if r["status"] == "failed"]
        self.assertFalse(failed, f"Expected no failures in scale check_mode, got: {failed}")
        self.assertEqual(result["total_processed"], result["total_successful"],
                         "Expected all acceptances to succeed or skip in check_mode")
        for r in result["results"]:
            self.assertIn(r["status"], ("check_mode", "skipped"),
                          f"Unexpected status '{r['status']}' for {r.get('customer_name')}")

    def test_create_local_extranet_policies(self):
        """
        Create Local Extranet policies.

        Second run should be idempotent (changed=False, skipped, nothing created).
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.local_extranet.create_policies("sample_local_extranet_policies.yaml")
        LOG.info("Create Local Extranet policies result: %s", result)

        result2 = graphiant_config.local_extranet.create_policies("sample_local_extranet_policies.yaml")
        LOG.info("Create Local Extranet policies result (idempotency check): %s", result2)
        self.assertFalse(result2["changed"], f"Expected no change on idempotent create_policies, got: {result2}")
        self.assertTrue(result2["skipped"], f"Expected policies to be skipped, got: {result2}")
        self.assertFalse(result2["created"], f"Expected no new policies to be created, got: {result2}")

    def test_get_local_extranet_policies_summary(self):
        """
        Get Local Extranet policies summary.
        """
        graphiant_config = graphiant_config_from_read_config()
        graphiant_config.local_extranet.get_policies_summary()

    def test_update_local_extranet_policies(self):
        """
        Update Local Extranet policies (adds a second sharedPrefixes entry).

        Second run should be idempotent (changed=False) since the desired state already matches.
        """
        graphiant_config = graphiant_config_from_read_config()
        updated_config_path = "sample_local_extranet_policies_update.yaml"

        result = graphiant_config.local_extranet.update_policies(updated_config_path)
        LOG.info("Update Local Extranet policies result: %s", result)
        self.assertTrue(result["changed"], f"Expected update to change the policy, got: {result}")

        result2 = graphiant_config.local_extranet.update_policies(updated_config_path)
        LOG.info("Update Local Extranet policies result (idempotency check): %s", result2)
        self.assertFalse(result2["changed"], f"Expected no change on idempotent update, got: {result2}")
        self.assertTrue(result2["skipped"], f"Expected policy to be skipped, got: {result2}")

    def test_update_local_extranet_policies_restore(self):
        """
        Restore Local Extranet policies to their original sharedPrefixes after the update test.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.local_extranet.update_policies(
            "sample_local_extranet_policies.yaml"
        )
        self.assertTrue(result["changed"], f"Expected restore to change the policy, got: {result}")

    def test_delete_local_extranet_policies(self):
        """
        Delete Local Extranet policies.

        Second run should be idempotent (changed=False, skipped, nothing deleted).
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.local_extranet.delete_policies("sample_local_extranet_policies.yaml")
        LOG.info("Delete Local Extranet policies result: %s", result)

        result2 = graphiant_config.local_extranet.delete_policies("sample_local_extranet_policies.yaml")
        LOG.info("Delete Local Extranet policies result (idempotency check): %s", result2)
        self.assertFalse(result2["changed"], f"Expected no change on idempotent delete_policies, got: {result2}")
        self.assertTrue(result2["skipped"], f"Expected policies to be skipped, got: {result2}")
        self.assertFalse(result2["deleted"], f"Expected no policies to be deleted, got: {result2}")

    def test_create_public_vif_services(self):
        """
        Create Public VIF services. Loads vault_public_vif_bgp_md5_passwords from
        vault_secrets.yml.example (same pattern as test_create_site_to_site_vpn).

        Second run should be idempotent (changed=False, skipped, nothing created) since
        create_services skips services that already exist by name.
        """
        graphiant_config = graphiant_config_from_read_config()
        config_path = graphiant_config.config_utils.config_path
        vault_md5 = vault_dict_from_example(config_path, "vault_public_vif_bgp_md5_passwords")

        result = graphiant_config.public_vif.create_services(
            "sample_public_vif_services.yaml",
            vault_public_vif_bgp_md5_passwords=vault_md5,
        )
        LOG.info("Create Public VIF services result: %s", result)

        result2 = graphiant_config.public_vif.create_services(
            "sample_public_vif_services.yaml",
            vault_public_vif_bgp_md5_passwords=vault_md5,
        )
        LOG.info("Create Public VIF services result (idempotency check): %s", result2)
        self.assertFalse(result2["changed"], f"Expected no change on idempotent create_services, got: {result2}")
        self.assertTrue(result2["skipped"], f"Expected services to be skipped, got: {result2}")
        self.assertFalse(result2["created"], f"Expected no new services to be created, got: {result2}")

    def test_get_public_vif_services_summary(self):
        """
        Get Public VIF services summary.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.public_vif.get_services_summary()
        LOG.info("Public VIF services summary: %s", result)

    def test_get_public_vif_service_details(self):
        """
        Get detailed configuration for the Public VIF service created above.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.public_vif.get_service_details("pvif-service-1")
        LOG.info("Public VIF service details: %s", result)

    def test_update_public_vif_services(self):
        """
        Update Public VIF services (adds a second gatewayBgpNeighbors entry for gateway-2).

        No live-state diff is performed for this operation (see public_vif_manager module
        docstring): every run pushes the full payload and reports changed=True, regardless
        of whether the desired state already matches — unlike create_services/delete_services.
        """
        graphiant_config = graphiant_config_from_read_config()
        config_path = graphiant_config.config_utils.config_path
        vault_md5 = vault_dict_from_example(config_path, "vault_public_vif_bgp_md5_passwords")

        result = graphiant_config.public_vif.update_services(
            "sample_public_vif_services_update.yaml",
            vault_public_vif_bgp_md5_passwords=vault_md5,
        )
        LOG.info("Update Public VIF services result: %s", result)
        self.assertTrue(result["changed"], f"Expected update to report changed, got: {result}")

        result2 = graphiant_config.public_vif.update_services(
            "sample_public_vif_services_update.yaml",
            vault_public_vif_bgp_md5_passwords=vault_md5,
        )
        LOG.info("Update Public VIF services result (rerun check): %s", result2)
        self.assertTrue(result2["changed"], f"Expected rerun to also report changed, got: {result2}")

    def test_update_public_vif_services_restore(self):
        """
        Restore Public VIF services to their original (pre-update) configuration.
        """
        graphiant_config = graphiant_config_from_read_config()
        config_path = graphiant_config.config_utils.config_path
        vault_md5 = vault_dict_from_example(config_path, "vault_public_vif_bgp_md5_passwords")

        result = graphiant_config.public_vif.update_services(
            "sample_public_vif_services.yaml",
            vault_public_vif_bgp_md5_passwords=vault_md5,
        )
        LOG.info("Restore Public VIF services result: %s", result)
        self.assertTrue(result["changed"], f"Expected restore to report changed, got: {result}")

    def test_delete_public_vif_services(self):
        """
        Delete Public VIF services.

        Second run should be idempotent (changed=False, skipped, nothing deleted) since
        delete_services skips services that are not found.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.public_vif.delete_services("sample_public_vif_services.yaml")
        LOG.info("Delete Public VIF services result: %s", result)

        result2 = graphiant_config.public_vif.delete_services("sample_public_vif_services.yaml")
        LOG.info("Delete Public VIF services result (idempotency check): %s", result2)
        self.assertFalse(result2["changed"], f"Expected no change on idempotent delete_services, got: {result2}")
        self.assertTrue(result2["skipped"], f"Expected services to be skipped, got: {result2}")
        self.assertFalse(result2["deleted"], f"Expected no services to be deleted, got: {result2}")

    def test_show_validated_payload_for_device_config(self):
        """
        Show validated payload for device configuration.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.device_config.show_validated_payload(
            config_yaml_file="sample_device_config_payload.yaml"
        )
        LOG.info("Show validated payload result: %s", result)

    def test_configure_device_config(self):
        """
        Configure device configuration.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.device_config.configure(
            config_yaml_file="sample_device_config_with_template.yaml",
            template_file="device_config_template.yaml")
        LOG.info("Configure device configuration result: %s", result)

    def test_create_site_to_site_vpn(self):
        """
        Create Site-to-Site VPN. Copies vault_secrets.yml.example to vault_secrets.yml,
        encrypts with vault-password-file.sh (uses ANSIBLE_VAULT_PASSPHRASE or 'test-vault-pass'
        if unset), then creates VPN.
        """
        graphiant_config = graphiant_config_from_read_config()
        config_path = graphiant_config.config_utils.config_path
        vault_keys = vault_dict_from_example(config_path, "vault_site_to_site_vpn_keys")
        vault_md5 = vault_dict_from_example(config_path, "vault_bgp_md5_passwords")

        result = graphiant_config.site_to_site_vpn.create_site_to_site_vpn(
            "sample_site_to_site_vpn.yaml",
            vault_site_to_site_vpn_keys=vault_keys,
            vault_bgp_md5_passwords=vault_md5,
        )
        LOG.info("Create Site-to-Site VPN result: %s", result)
        result = graphiant_config.site_to_site_vpn.create_site_to_site_vpn(
            "sample_site_to_site_vpn.yaml",
            vault_site_to_site_vpn_keys=vault_keys,
            vault_bgp_md5_passwords=vault_md5,
        )
        LOG.info("Create Site-to-Site VPN result (idempotency check): %s", result)
        assert result['changed'] is False, "Create Site-to-Site VPN idempotency failed"

    def _deconfigure_static_routes_for_site_to_site_vpn(self, graphiant_config):
        """
        Deconfigure static routes before deleting the Site-to-Site VPN.
        """
        vpn_config = graphiant_config.site_to_site_vpn.render_config_file("sample_site_to_site_vpn.yaml")
        static_routes_cfg = []
        for device_entry in vpn_config.get("siteToSiteVpn", []):
            for device_name, vpns in device_entry.items():
                routes_by_lan = {}
                for vpn in vpns or []:
                    static_routing = (vpn.get("routing") or {}).get("static")
                    if not static_routing:
                        continue
                    lan = vpn.get("lan")
                    for prefix in static_routing.get("destinationPrefix") or []:
                        routes_by_lan.setdefault(lan, []).append({"destinationPrefix": prefix})
                if routes_by_lan:
                    static_routes_cfg.append(
                        {
                            device_name: {
                                "segments": [
                                    {"lanSegment": lan, "staticRoutes": routes}
                                    for lan, routes in routes_by_lan.items()
                                ]
                            }
                        }
                    )
        if not static_routes_cfg:
            LOG.info("No routing.static Site-to-Site VPNs found in sample_site_to_site_vpn.yaml, nothing to clean up")
            return

        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as tmp:
            yaml.safe_dump({"staticRoutes": static_routes_cfg}, tmp)
            tmp_path = tmp.name
        try:
            result = graphiant_config.static_routes.deconfigure(tmp_path)
            LOG.info("Deconfigure static routes for Site-to-Site VPN result: %s", result)
        finally:
            os.remove(tmp_path)

    def test_delete_site_to_site_vpn(self):
        """
        Delete Site-to-Site VPN. Second run is idempotent: no VPNs to delete (already absent),
        so changed=False and no API push.

        A routing.static VPN auto-creates a matching staticRoute on its LAN segment, which is
        cleared first (see _deconfigure_static_routes_for_site_to_site_vpn) or the delete would
        be blocked by its own route.
        """
        graphiant_config = graphiant_config_from_read_config()
        self._deconfigure_static_routes_for_site_to_site_vpn(graphiant_config)
        result = graphiant_config.site_to_site_vpn.delete_site_to_site_vpn("sample_site_to_site_vpn.yaml")
        LOG.info("Delete Site-to-Site VPN result: %s", result)
        result2 = graphiant_config.site_to_site_vpn.delete_site_to_site_vpn("sample_site_to_site_vpn.yaml")
        LOG.info("Delete Site-to-Site VPN result (idempotency check): %s", result2)
        assert result2['changed'] is False, "Delete Site-to-Site VPN idempotency failed"

    def test_configure_static_routes(self):
        """
        Configure static routes.

        Second run should be idempotent (changed=False) if desired state already matches.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.static_routes.configure("sample_static_route.yaml")
        LOG.info("Configure static routes result: %s", result)
        result2 = graphiant_config.static_routes.configure("sample_static_route.yaml")
        LOG.info("Configure static routes result (idempotency check): %s", result2)
        assert result2['changed'] is False, "Configure static routes idempotency failed"

    def test_deconfigure_static_routes(self):
        """
        Deconfigure (delete) static routes listed in the YAML file.

        Second run should be idempotent (changed=False) when routes are already absent.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.static_routes.deconfigure("sample_static_route.yaml")
        LOG.info("Deconfigure static routes result: %s", result)
        result2 = graphiant_config.static_routes.deconfigure("sample_static_route.yaml")
        LOG.info("Deconfigure static routes result (idempotency check): %s", result2)
        assert result2['changed'] is False, "Deconfigure static routes idempotency failed"

    def test_configure_ospfv2(self):
        """
        Configure OSPFv2.

        Second run should be idempotent (changed=False) if desired state already matches.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.ospfv2.configure("sample_ospfv2.yaml")
        LOG.info("Configure OSPFv2 result: %s", result)
        result2 = graphiant_config.ospfv2.configure("sample_ospfv2.yaml")
        LOG.info("Configure OSPFv2 result (idempotency check): %s", result2)
        assert result2['changed'] is False, "Configure OSPFv2 idempotency failed"

    def test_deconfigure_ospfv2(self):
        """
        Deconfigure (delete) OSPFv2 listed in the YAML file.

        Second run should be idempotent (changed=False) when OSPFv2 is already absent.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.ospfv2.deconfigure("sample_ospfv2.yaml")
        LOG.info("Deconfigure OSPFv2 result: %s", result)
        result2 = graphiant_config.ospfv2.deconfigure("sample_ospfv2.yaml")
        LOG.info("Deconfigure OSPFv2 result (idempotency check): %s", result2)
        assert result2['changed'] is False, "Deconfigure OSPFv2 idempotency failed"

    def test_configure_data_assurance(self):
        """
        Configure Data Assurance policies (assurance, protection-by-URL, and protection-by-category
        content-filter policies) from the sample YAML.

        Second run should be idempotent (changed=False) if desired state already matches.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.data_assurance.configure("sample_data_assurance_policies.yaml")
        LOG.info("Configure Data Assurance result: %s", result)
        result2 = graphiant_config.data_assurance.configure("sample_data_assurance_policies.yaml")
        LOG.info("Configure Data Assurance result (idempotency check): %s", result2)
        assert result2['changed'] is False, "Configure Data Assurance idempotency failed"

    def test_deconfigure_data_assurance(self):
        """
        Deconfigure (delete) Data Assurance and content-filter policies listed in the sample YAML.

        Deletion detaches sites (and clears apps/rules) before removing each policy.
        Second run should be idempotent (changed=False) when the policies are already absent.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.data_assurance.deconfigure("sample_data_assurance_policies.yaml")
        LOG.info("Deconfigure Data Assurance result: %s", result)
        result2 = graphiant_config.data_assurance.deconfigure("sample_data_assurance_policies.yaml")
        LOG.info("Deconfigure Data Assurance result (idempotency check): %s", result2)
        assert result2['changed'] is False, "Deconfigure Data Assurance idempotency failed"

    def test_configure_data_assurance_inline(self):
        """
        Configure Data Assurance policies supplied directly as inline module parameters
        (data_assurance_policies / content_filter_policies) instead of a config file.

        Reuses the sample policy definitions (loaded from the sample YAML) so the same portal
        prerequisites apply, and verifies the inline path is idempotent on a second run.
        """
        graphiant_config = graphiant_config_from_read_config()

        config = graphiant_config.data_assurance.render_config_file("sample_data_assurance_policies.yaml")
        da_policies = config.get("DataAssurancePolicies")
        cf_policies = config.get("ContentFilterPolicies")

        result = graphiant_config.data_assurance.configure(
            data_assurance_policies=da_policies,
            content_filter_policies=cf_policies,
        )
        LOG.info("Configure Data Assurance (inline) result: %s", result)
        result2 = graphiant_config.data_assurance.configure(
            data_assurance_policies=da_policies,
            content_filter_policies=cf_policies,
        )
        LOG.info("Configure Data Assurance (inline) result (idempotency check): %s", result2)
        assert result2['changed'] is False, "Configure Data Assurance (inline) idempotency failed"

    def test_configure_data_assurance_file_with_inline_override(self):
        """
        Configure from the sample config file with an inline module-parameter override.

        The override supplies assurance-policy-1's flexAlgo again (same value) via
        data_assurance_policies; the parameters are merged onto the config file by policy
        name. Because the desired state already matches (the inline configure ran first),
        the combined config-file + override run must be idempotent (changed=False).
        """
        graphiant_config = graphiant_config_from_read_config()

        override = [{"name": "assurance-policy-1", "flexAlgo": "test-all-cores"}]
        result = graphiant_config.data_assurance.configure(
            "sample_data_assurance_policies.yaml",
            data_assurance_policies=override,
        )
        LOG.info("Configure Data Assurance (file + inline override) result: %s", result)
        assert result['changed'] is False, "Data Assurance config-file + inline override idempotency failed"

    def test_deconfigure_data_assurance_inline(self):
        """
        Deconfigure (delete) the Data Assurance and content-filter policies supplied inline as
        module parameters. Second run should be idempotent (changed=False) once absent.
        """
        graphiant_config = graphiant_config_from_read_config()

        config = graphiant_config.data_assurance.render_config_file("sample_data_assurance_policies.yaml")
        da_policies = config.get("DataAssurancePolicies")
        cf_policies = config.get("ContentFilterPolicies")

        result = graphiant_config.data_assurance.deconfigure(
            data_assurance_policies=da_policies,
            content_filter_policies=cf_policies,
        )
        LOG.info("Deconfigure Data Assurance (inline) result: %s", result)
        result2 = graphiant_config.data_assurance.deconfigure(
            data_assurance_policies=da_policies,
            content_filter_policies=cf_policies,
        )
        LOG.info("Deconfigure Data Assurance (inline) result (idempotency check): %s", result2)
        assert result2['changed'] is False, "Deconfigure Data Assurance (inline) idempotency failed"

    def test_configure_global_ntp(self):
        """
        Configure Global NTP objects.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.global_config.configure("sample_global_ntp.yaml")
        LOG.info("Configure global NTP result: %s", result)
        result2 = graphiant_config.global_config.configure("sample_global_ntp.yaml")
        LOG.info("Configure global NTP result (rerun check): %s", result2)

    def test_deconfigure_global_ntp(self):
        """
        Deconfigure Global NTP objects.

        Second run should be idempotent (changed=False) when objects are already absent.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.global_config.deconfigure("sample_global_ntp.yaml")
        LOG.info("Deconfigure global NTP result: %s", result)
        result2 = graphiant_config.global_config.deconfigure("sample_global_ntp.yaml")
        LOG.info("Deconfigure global NTP result (idempotency check): %s", result2)
        assert result2['changed'] is False, "Deconfigure global NTP idempotency failed"
        assert 'failed' in result2, "Deconfigure Global config result must include top-level 'failed'"
        assert result2['failed'] is False, f"Deconfigure Global NTP failed: {result2}"

    def test_configure_device_ntp(self):
        """
        Configure device-level NTP objects (edge.ntpGlobalObject).

        Second run should be idempotent (changed=False) if desired state already matches.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.ntp.configure("sample_device_ntp.yaml")
        LOG.info("Configure device-level NTP result: %s", result)
        result2 = graphiant_config.ntp.configure("sample_device_ntp.yaml")
        LOG.info("Configure device-level NTP result (idempotency check): %s", result2)
        assert result2['changed'] is False, "Configure device-level NTP idempotency failed"

    def test_deconfigure_device_ntp(self):
        """
        Deconfigure (delete) device-level NTP objects listed in the YAML file.

        Second run should be idempotent (changed=False) when objects are already absent.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.ntp.deconfigure("sample_device_ntp.yaml")
        LOG.info("Deconfigure device-level NTP result: %s", result)
        result2 = graphiant_config.ntp.deconfigure("sample_device_ntp.yaml")
        LOG.info("Deconfigure device-level NTP result (idempotency check): %s", result2)
        assert result2['changed'] is False, "Deconfigure device-level NTP idempotency failed"

    def test_configure_device_traffic_policy(self):
        """
        Configure device-level traffic policy rulesets (edge.trafficPolicy.trafficRulesets).

        Second run should be idempotent (changed=False) if desired state already matches.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.traffic_policy.configure("sample_device_traffic_policies.yaml")
        LOG.info("Configure device-level traffic policy result: %s", result)
        result2 = graphiant_config.traffic_policy.configure("sample_device_traffic_policies.yaml")
        LOG.info("Configure device-level traffic policy result (idempotency check): %s", result2)
        assert result2['changed'] is False, "Configure device-level traffic policy idempotency failed"

    def test_deconfigure_device_traffic_policy(self):
        """
        Deconfigure (delete) device-level traffic policy rulesets listed in the YAML file.

        Second run should be idempotent (changed=False) when rulesets are already absent.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.traffic_policy.deconfigure("sample_device_traffic_policies.yaml")
        LOG.info("Deconfigure device-level traffic policy result: %s", result)
        result2 = graphiant_config.traffic_policy.deconfigure("sample_device_traffic_policies.yaml")
        LOG.info("Deconfigure device-level traffic policy result (idempotency check): %s", result2)
        assert result2['changed'] is False, "Deconfigure device-level traffic policy idempotency failed"

    def test_attach_traffic_policy_lan_segments(self):
        """
        Attach traffic ruleset reference on LAN segments (edge.segments.*.trafficRuleset).

        Uses ``sample_device_traffic_policies.yaml``. Second run is idempotent when
        the portal already shows the same ruleset name on the segment.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.traffic_policy.attach_to_lan_segments("sample_device_traffic_policies.yaml")
        LOG.info("Attach traffic policy to LAN segments result: %s", result)
        result2 = graphiant_config.traffic_policy.attach_to_lan_segments("sample_device_traffic_policies.yaml")
        LOG.info("Attach traffic policy to LAN segments (idempotency check): %s", result2)
        assert result2['changed'] is False, "Attach LAN segment traffic policy idempotency failed"

    def test_detach_traffic_policy_lan_segments(self):
        """
        Clear traffic ruleset reference on LAN segments listed in the YAML file.

        Second run should be idempotent (changed=False) when references are already cleared.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.traffic_policy.detach_from_lan_segments("sample_device_traffic_policies.yaml")
        LOG.info("Detach traffic policy from LAN segments result: %s", result)
        result2 = graphiant_config.traffic_policy.detach_from_lan_segments("sample_device_traffic_policies.yaml")
        LOG.info("Detach traffic policy from LAN segments (idempotency check): %s", result2)
        assert result2['changed'] is False, "Detach LAN segment traffic policy idempotency failed"

    def test_configure_device_security_policy(self):
        """
        Configure device-level security policy rulesets (edge.trafficPolicy.securityRulesets).

        Second run should be idempotent (changed=False) if desired state already matches.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.security_policy.configure("sample_device_security_policies.yaml")
        LOG.info("Configure device-level security policy result: %s", result)
        result2 = graphiant_config.security_policy.configure("sample_device_security_policies.yaml")
        LOG.info("Configure device-level security policy result (idempotency check): %s", result2)
        assert result2['changed'] is False, "Configure device-level security policy idempotency failed"

    def test_deconfigure_device_security_policy(self):
        """
        Deconfigure (delete) device-level security policy rulesets listed in the YAML file.

        Second run should be idempotent (changed=False) when rulesets are already absent.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.security_policy.deconfigure("sample_device_security_policies.yaml")
        LOG.info("Deconfigure device-level security policy result: %s", result)
        result2 = graphiant_config.security_policy.deconfigure("sample_device_security_policies.yaml")
        LOG.info("Deconfigure device-level security policy result (idempotency check): %s", result2)
        assert result2['changed'] is False, "Deconfigure device-level security policy idempotency failed"

    def test_attach_device_security_policy_zone_pairs(self):
        """
        Attach security ruleset on zone pairs (edge.trafficPolicy.zones).

        Uses ``sample_device_security_policies.yaml``. Second run is idempotent when
        the portal already shows the same ruleset on the zone pair.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.security_policy.attach_to_zone_pairs("sample_device_security_policies.yaml")
        LOG.info("Attach security policy to zone pairs result: %s", result)
        result2 = graphiant_config.security_policy.attach_to_zone_pairs("sample_device_security_policies.yaml")
        LOG.info("Attach security policy to zone pairs (idempotency check): %s", result2)
        assert result2['changed'] is False, "Attach zone pair security policy idempotency failed"

    def test_detach_device_security_policy_zone_pairs(self):
        """
        Clear security ruleset reference on zone pairs listed in the YAML file.

        Second run should be idempotent (changed=False) when references are already cleared.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.security_policy.detach_from_zone_pairs("sample_device_security_policies.yaml")
        LOG.info("Detach security policy from zone pairs result: %s", result)
        result2 = graphiant_config.security_policy.detach_from_zone_pairs("sample_device_security_policies.yaml")
        LOG.info("Detach security policy from zone pairs (idempotency check): %s", result2)
        assert result2['changed'] is False, "Detach zone pair security policy idempotency failed"

    def test_configure_device_system(self):
        """
        Configure device system settings (edge/core name, regionName, site) from YAML.

        Uses ``sample_device_system.yaml`` for the device system settings and a separate
        ``sample_device_system_sites.yaml`` for the prerequisite ``sites`` list — split into two
        files rather than one file carrying both a top-level ``sites`` key and the device system
        keys, because the gas portal's drag-and-drop bundle upload complained of a duplicate
        ``sites`` key when another file in the same bundle also declared one. ``configure_sites``
        runs first against the sites file so referenced sites exist before device system updates.

        ``sample_device_system.yaml``'s list keys target the live devices by their current
        hostname (``edge-*-gsdktest``, as deployed by test automation) and set ``name:`` to rename
        each one to the ``edge-*-sdktest`` convention every other sample file in this suite uses.
        That's why this test runs FIRST in the suite (see ``__main__`` below), ahead of even
        ``test_change_state`` — every later test's config file assumes the ``sdktest`` names
        already exist.

        There is no deconfigure workflow for this feature—only apply desired values via
        ``configure``.

        Idempotency check: the YAML's list keys are devices' PRE-rename hostnames, which the
        first ``configure()`` call above just renamed away — re-running that same file would
        raise ``DeviceNotFoundError`` (the key no longer resolves to any device), not report
        ``changed=False``. So the idempotency check is done per device instead, keyed by its NEW
        hostname (read back from this run's own ``diff_plan`` ``after`` values) via
        ``module_params``, re-applying the same already-applied fields.

        If any device has no site in the portal and the YAML omits site for that device, the
        manager aborts the batch and raises; fix site in the portal or YAML before relying on
        this test against a live environment.
        """
        graphiant_config = graphiant_config_from_read_config()
        pre_req_result = graphiant_config.sites.configure_sites("sample_device_system_sites.yaml")
        LOG.info("Configure Sites pre-requisite result: %s", pre_req_result)
        result = graphiant_config.device_system.configure("sample_device_system.yaml")
        LOG.info("Configure device system settings result: %s", result)

        for entry in result.get("diff_plan", []):
            after = entry["after"]
            result2 = graphiant_config.device_system.configure(None, {"device": after["name"], **after})
            LOG.info("Configure device system settings (idempotency check) for %s: %s", after["name"], result2)
            assert result2.get("changed") is False, f"Configure device system idempotency failed for {after['name']}"

    def test_configure_backbone(self):
        """
        Configure full backbone (Core) settings for multiple devices.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.backbone.configure("sample_backbone_config.yaml")
        LOG.info("Configure backbone result: %s", result)
        result = graphiant_config.backbone.configure("sample_backbone_config.yaml")
        LOG.info("Configure backbone result (rerun check): %s", result)

    def test_deconfigure_backbone(self):
        """
        Orchestrated full deconfigure of backbone (Core) settings.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.backbone.deconfigure("sample_backbone_config.yaml")
        LOG.info("Full deconfigure backbone result: %s", result)
        result = graphiant_config.backbone.deconfigure("sample_backbone_config.yaml")
        LOG.info("Full deconfigure backbone result (idempotency check): %s", result)
        assert result['changed'] is False, "Full deconfigure backbone idempotency failed"

    def test_configure_backbone_core_to_core_interfaces(self):
        """
        Configure backbone core-to-core interfaces.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.backbone.configure_core_to_core_interfaces("sample_backbone_config.yaml")
        LOG.info("Configure core-to-core interfaces result: %s", result)
        result = graphiant_config.backbone.configure_core_to_core_interfaces("sample_backbone_config.yaml")
        LOG.info("Configure core-to-core interfaces result (rerun check): %s", result)

    def test_deconfigure_backbone_core_to_core_interfaces(self):
        """
        Deconfigure backbone core-to-core interfaces.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.backbone.deconfigure_core_to_core_interfaces("sample_backbone_config.yaml")
        LOG.info("Deconfigure core-to-core interfaces result: %s", result)
        result = graphiant_config.backbone.deconfigure_core_to_core_interfaces("sample_backbone_config.yaml")
        LOG.info("Deconfigure core-to-core interfaces result (idempotency check): %s", result)
        assert result['changed'] is False, "Deconfigure core-to-core interfaces idempotency failed"

    def test_configure_backbone_wan_circuits(self):
        """
        Configure backbone WAN ISP circuit interfaces.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.backbone.configure_wan_circuits("sample_backbone_config.yaml")
        LOG.info("Configure backbone WAN circuits result: %s", result)
        result = graphiant_config.backbone.configure_wan_circuits("sample_backbone_config.yaml")
        LOG.info("Configure backbone WAN circuits result (rerun check): %s", result)

    def test_configure_backbone_core_to_core_tunnels(self):
        """
        Configure backbone core-to-core tunnel interfaces.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.backbone.configure_core_to_core_tunnel_interfaces("sample_backbone_config.yaml")
        LOG.info("Configure core-to-core tunnels result: %s", result)
        result = graphiant_config.backbone.configure_core_to_core_tunnel_interfaces("sample_backbone_config.yaml")
        LOG.info("Configure core-to-core tunnels result (rerun check): %s", result)

    def test_deconfigure_backbone_core_to_core_tunnels(self):
        """
        Deconfigure backbone core-to-core tunnel interfaces.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.backbone.deconfigure_core_to_core_tunnel_interfaces("sample_backbone_config.yaml")
        LOG.info("Deconfigure core-to-core tunnels result: %s", result)
        result = graphiant_config.backbone.deconfigure_core_to_core_tunnel_interfaces("sample_backbone_config.yaml")
        LOG.info("Deconfigure core-to-core tunnels result (idempotency check): %s", result)
        assert result['changed'] is False, "Deconfigure core-to-core tunnels idempotency failed"

    def test_deconfigure_backbone_wan_circuits(self):
        """
        Deconfigure backbone WAN ISP circuit interfaces.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.backbone.deconfigure_wan_circuits("sample_backbone_config.yaml")
        LOG.info("Deconfigure backbone WAN circuits result: %s", result)
        result = graphiant_config.backbone.deconfigure_wan_circuits("sample_backbone_config.yaml")
        LOG.info("Deconfigure backbone WAN circuits result (idempotency check): %s", result)
        assert result['changed'] is False, "Deconfigure backbone WAN circuits idempotency failed"

    def test_configure_backbone_direct_peer_interfaces(self):
        """
        Configure backbone direct-peer interfaces.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.backbone.configure_direct_peer_interfaces("sample_backbone_direct_peer_config.yaml")
        LOG.info("Configure direct-peer interfaces result: %s", result)
        result = graphiant_config.backbone.configure_direct_peer_interfaces("sample_backbone_direct_peer_config.yaml")
        LOG.info("Configure direct-peer interfaces result (rerun check): %s", result)

    def test_deconfigure_backbone_direct_peer_interfaces(self):
        """
        Deconfigure backbone direct-peer interfaces.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.backbone.deconfigure_direct_peer_interfaces("sample_backbone_direct_peer_config.yaml")
        LOG.info("Deconfigure direct-peer interfaces result: %s", result)
        result = graphiant_config.backbone.deconfigure_direct_peer_interfaces("sample_backbone_direct_peer_config.yaml")
        LOG.info("Deconfigure direct-peer interfaces result (idempotency check): %s", result)
        assert result['changed'] is False, "Deconfigure direct-peer interfaces idempotency failed"

    def test_configure_backbone_syslog_targets(self):
        """
        Configure backbone per-VRF syslog targets.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.backbone.configure_syslog_targets("sample_backbone_config.yaml")
        LOG.info("Configure backbone syslog targets result: %s", result)
        result = graphiant_config.backbone.configure_syslog_targets("sample_backbone_config.yaml")
        LOG.info("Configure backbone syslog targets result (rerun check): %s", result)

    def test_deconfigure_backbone_syslog_targets(self):
        """
        Deconfigure backbone per-VRF syslog targets.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.backbone.deconfigure_syslog_targets("sample_backbone_config.yaml")
        LOG.info("Deconfigure backbone syslog targets result: %s", result)
        result = graphiant_config.backbone.deconfigure_syslog_targets("sample_backbone_config.yaml")
        LOG.info("Deconfigure backbone syslog targets result (idempotency check): %s", result)
        assert result['changed'] is False, "Deconfigure backbone syslog targets idempotency failed"

    @staticmethod
    def _load_edge_services_from_yaml(graphiant_config, config_yaml_file):
        """Return {device_name: config_dict} from edge_services YAML list (sample_edge_services.yaml)."""
        cfg = graphiant_config.config_utils.render_config_file(config_yaml_file) or {}
        raw = cfg.get("edge_services") or []
        by_name = {}
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            for device_name, device_cfg in entry.items():
                by_name[device_name] = device_cfg if isinstance(device_cfg, dict) else {}
        return by_name

    @staticmethod
    def _edge_services_deconfigure_module_params(device_name, cfg):
        """
        Build module_params to revert edge services (configure-only module; no deconfigure operation).

        Reverts DNS to dynamic, listed LLDP interfaces to false, DHCP pools to absent, and each
        dpiApplications map key from the device config to absent (application: null on PUT).
        """
        lldp_cfg = cfg.get("lldp") if isinstance(cfg.get("lldp"), dict) else {}
        dhcp_cfg = cfg.get("dhcpSubnets") if isinstance(cfg.get("dhcpSubnets"), list) else []
        dpi_cfg = cfg.get("dpiApplications") if isinstance(cfg.get("dpiApplications"), dict) else {}

        dhcp_absent = []
        for entry in dhcp_cfg:
            if not isinstance(entry, dict):
                continue
            segment = entry.get("segment")
            interface = entry.get("interface")
            ip_prefix = entry.get("ipPrefix")
            if not segment or not interface or not ip_prefix:
                continue
            dhcp_absent.append(
                {
                    "segment": segment,
                    "interface": interface,
                    "ipPrefix": ip_prefix,
                    "state": "absent",
                }
            )

        dpi_absent = {app_key: {"state": "absent"} for app_key in dpi_cfg if app_key}

        params = {
            "device": device_name,
            "dns": {"mode": "DNSModeDynamic"},
            "lldp": {if_name: False for if_name in lldp_cfg},
            "dhcpSubnets": dhcp_absent,
        }
        if dpi_absent:
            params["dpiApplications"] = dpi_absent
        return params

    def test_configure_edge_services(self):
        """
        Configure edge services using the YAML file as-is.
        edge-3 localWebServerPasswordForce requires vault_devices_lws_password for that device.
        """
        graphiant_config = graphiant_config_from_read_config()
        vault_lws = {"edge-3-sdktest": "ReplaceMe1"}
        result = graphiant_config.edge_services.configure(
            "sample_edge_services.yaml",
            vault_devices_lws_password=vault_lws,
        )
        LOG.info("Configure edge services result: %s", result)
        # edge-3 keeps localWebServerPasswordForce in YAML; clear it on repeat runs so LWS is
        # not re-pushed (portal stores a hash, so force=true is never idempotent by itself).
        result2 = graphiant_config.edge_services.configure(
            "sample_edge_services.yaml",
            module_params={
                "device": "edge-3-sdktest",
                "localWebServerPasswordForce": False,
            },
            vault_devices_lws_password=vault_lws,
        )
        LOG.info("Configure edge services result (idempotency check): %s", result2)
        assert result2.get("changed") is False, "Configure edge services idempotency failed"

    def test_configure_edge_services_lws_force_requires_password(self):
        """localWebServerPasswordForce without password or vault entry must fail."""
        graphiant_config = graphiant_config_from_read_config()
        with self.assertRaises(ConfigurationError) as ctx:
            graphiant_config.edge_services.configure("sample_edge_services.yaml")
        self.assertIn("localWebServerPasswordForce is true", str(ctx.exception))
        self.assertIn("edge-3-sdktest", str(ctx.exception))

    def test_deconfigure_edge_services(self):
        """
        Revert edge services via module_params (module has no deconfigure operation):
        dns.mode -> DNSModeDynamic, lldp -> false, dhcpSubnets -> state absent,
        and each dpiApplications map key from YAML -> state absent.
        """
        graphiant_config = graphiant_config_from_read_config()
        by_name = self._load_edge_services_from_yaml(graphiant_config, "sample_edge_services.yaml")
        self.assertTrue(by_name, "sample_edge_services.yaml contains no edge_services entries")

        last_result = None
        for device_name, cfg in by_name.items():
            module_params = self._edge_services_deconfigure_module_params(device_name, cfg)
            result = graphiant_config.edge_services.configure(module_params=module_params)
            LOG.info("Deconfigure edge services via module_params for %s: %s", device_name, result)
            last_result = result

        self.assertIsNotNone(last_result, "No edge services entries were processed")

        # Idempotency: rerun the same module_params deconfigure intent for each device.
        for device_name, cfg in by_name.items():
            module_params = self._edge_services_deconfigure_module_params(device_name, cfg)
            result2 = graphiant_config.edge_services.configure(module_params=module_params)
            LOG.info(
                "Deconfigure edge services via module_params (idempotency) for %s: %s",
                device_name,
                result2,
            )
            assert result2.get("changed") is False, (
                f"Deconfigure edge services idempotency failed for {device_name}"
            )

    def test_configure_edge_services_lws_vault(self):
        """
        Configure edge-3 LWS password via vault_devices_lws_password (Ansible Vault pattern).
        """
        graphiant_config = graphiant_config_from_read_config()
        config_path = graphiant_config.config_utils.config_path
        vault_lws = vault_dict_from_example(config_path, "vault_devices_lws_password")

        result = graphiant_config.edge_services.configure(
            "sample_edge_services.yaml",
            vault_devices_lws_password=vault_lws,
        )
        LOG.info("Configure edge services LWS vault result: %s", result)
        assert "edge-3-sdktest" in result.get("configured_devices", []), (
            "Expected edge-3-sdktest LWS update from vault"
        )
        result2 = graphiant_config.edge_services.configure(
            "sample_edge_services.yaml",
            module_params={
                "device": "edge-3-sdktest",
                "localWebServerPasswordForce": False,
            },
            vault_devices_lws_password=vault_lws,
        )
        LOG.info("Configure edge services LWS vault result (idempotency): %s", result2)
        assert result2.get("changed") is False, "Configure edge services LWS vault idempotency failed"

    _MACSEC_CONFIG_FILE = "sample_macsec.yaml"

    @staticmethod
    def _macsec_vault_psk(graphiant_config):
        """Load vault_devices_macsec_psk from encrypted vault_secrets.yml.example."""
        return vault_dict_from_example(
            graphiant_config.config_utils.config_path,
            "vault_devices_macsec_psk",
        )

    @staticmethod
    def _load_macsec_from_yaml(graphiant_config, config_yaml_file):
        """Return {device_name: config_dict} from macsec YAML list."""
        cfg = graphiant_config.config_utils.render_config_file(config_yaml_file) or {}
        raw = cfg.get("macsec") or []
        by_name = {}
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            for device_name, device_cfg in entry.items():
                by_name[device_name] = device_cfg if isinstance(device_cfg, dict) else {}
        return by_name

    def _macsec_context(self, graphiant_config):
        """Resolve device and key interface names from sample_macsec.yaml."""
        by_name = self._load_macsec_from_yaml(graphiant_config, self._MACSEC_CONFIG_FILE)
        if not by_name:
            raise KeyError(f"No macsec entries in {self._MACSEC_CONFIG_FILE}")
        device = next(iter(by_name))
        interfaces = by_name[device].get("interfaces") or {}
        if not interfaces:
            raise KeyError(f"No interfaces in macsec config for {device!r}")

        interface_names = list(interfaces.keys())
        primary_if = interface_names[0]
        lag_interfaces = [name for name in interface_names if str(name).startswith("LAG")]

        rotate_if = None
        rotate_nick = None
        for if_name, if_cfg in interfaces.items():
            if not isinstance(if_cfg, dict):
                continue
            keys = [
                psk
                for psk in (if_cfg.get("presharedKeys") or [])
                if isinstance(psk, dict) and str(psk.get("state") or "present").lower() != "absent"
            ]
            if len(keys) >= 2:
                rotate_if = if_name
                rotate_nick = keys[0].get("nickname")
                break

        return {
            "device": device,
            "device_cfg": by_name[device],
            "interfaces": interfaces,
            "primary_interface": primary_if,
            "lag_interfaces": lag_interfaces,
            "rotate_interface": rotate_if,
            "rotate_psk_nickname": rotate_nick,
        }

    def test_configure_macsec(self):
        """Configure MACsec from sample_macsec.yaml (PSK secrets from vault_devices_macsec_psk)."""
        graphiant_config = graphiant_config_from_read_config()
        vault_psk = self._macsec_vault_psk(graphiant_config)
        result = graphiant_config.macsec.configure(
            self._MACSEC_CONFIG_FILE,
            vault_devices_macsec_psk=vault_psk,
        )
        LOG.info("Configure MACsec result: %s", result)
        result = graphiant_config.macsec.configure(
            self._MACSEC_CONFIG_FILE,
            vault_devices_macsec_psk=vault_psk,
        )
        LOG.info("Configure MACsec result (idempotency check): %s", result)
        assert result.get("changed") is False, "Configure MACsec idempotency failed"

    def test_configure_macsec_yaml_module_params_override(self):
        """Configure MACsec from YAML with a module_params override on one interface."""
        graphiant_config = graphiant_config_from_read_config()
        ctx = self._macsec_context(graphiant_config)
        primary_if = ctx["primary_interface"]
        priority = (ctx["interfaces"][primary_if].get("keyServerPriority") or 200) + 1
        module_params = {
            "device": ctx["device"],
            "interfaces": {primary_if: {"keyServerPriority": priority}},
        }
        vault_psk = self._macsec_vault_psk(graphiant_config)
        result = graphiant_config.macsec.configure(
            self._MACSEC_CONFIG_FILE,
            module_params=module_params,
            vault_devices_macsec_psk=vault_psk,
        )
        LOG.info("Configure MACsec YAML + module_params override result: %s", result)
        result = graphiant_config.macsec.configure(
            self._MACSEC_CONFIG_FILE,
            module_params=module_params,
            vault_devices_macsec_psk=vault_psk,
        )
        LOG.info("Configure MACsec YAML + module_params override (idempotency check): %s", result)
        assert result.get("changed") is False, "Configure MACsec YAML + module_params override idempotency failed"

    def test_configure_macsec_module_params(self):
        """Configure MACsec using module_params only (PSK secrets from vault_devices_macsec_psk)."""
        graphiant_config = graphiant_config_from_read_config()
        ctx = self._macsec_context(graphiant_config)
        module_params = {
            "device": ctx["device"],
            "interfaces": ctx["device_cfg"].get("interfaces") or {},
        }
        vault_psk = self._macsec_vault_psk(graphiant_config)
        result = graphiant_config.macsec.configure(
            module_params=module_params,
            vault_devices_macsec_psk=vault_psk,
        )
        LOG.info("Configure MACsec via module_params result: %s", result)
        result = graphiant_config.macsec.configure(
            module_params=module_params,
            vault_devices_macsec_psk=vault_psk,
        )
        LOG.info("Configure MACsec via module_params (idempotency check): %s", result)
        assert result.get("changed") is False, "Configure MACsec module_params idempotency failed"

    def test_disable_macsec(self):
        """Disable MACsec on the primary interface from sample_macsec.yaml."""
        graphiant_config = graphiant_config_from_read_config()
        ctx = self._macsec_context(graphiant_config)
        module_params = {
            "device": ctx["device"],
            "interfaces": {ctx["primary_interface"]: {"enabled": False}},
        }
        result = graphiant_config.macsec.configure(module_params=module_params)
        LOG.info("Disable MACsec result: %s", result)
        result = graphiant_config.macsec.configure(module_params=module_params)
        LOG.info("Disable MACsec result (idempotency check): %s", result)
        assert result.get("changed") is False, "Disable MACsec idempotency failed"

    def test_enable_macsec(self):
        """Re-enable MACsec on the primary interface (run after test_disable_macsec)."""
        graphiant_config = graphiant_config_from_read_config()
        ctx = self._macsec_context(graphiant_config)
        module_params = {
            "device": ctx["device"],
            "interfaces": {ctx["primary_interface"]: {"enabled": True}},
        }
        result = graphiant_config.macsec.configure(module_params=module_params)
        LOG.info("Enable MACsec result: %s", result)
        result = graphiant_config.macsec.configure(module_params=module_params)
        LOG.info("Enable MACsec result (idempotency check): %s", result)
        assert result.get("changed") is False, "Enable MACsec idempotency failed"

    def test_rotate_macsec_keys(self):
        """Remove one PSK on an interface with two keys (at least one key must remain)."""
        graphiant_config = graphiant_config_from_read_config()
        ctx = self._macsec_context(graphiant_config)
        if not ctx["rotate_interface"] or not ctx["rotate_psk_nickname"]:
            self.skipTest("No interface with 2+ presharedKeys in sample_macsec.yaml")
        module_params = {
            "device": ctx["device"],
            "interfaces": {
                ctx["rotate_interface"]: {
                    "presharedKeys": [
                        {"nickname": ctx["rotate_psk_nickname"], "state": "absent"},
                    ],
                },
            },
        }
        result = graphiant_config.macsec.configure(module_params=module_params)
        LOG.info("Rotate MACsec keys result: %s", result)
        result = graphiant_config.macsec.configure(module_params=module_params)
        LOG.info("Rotate MACsec keys result (idempotency check): %s", result)
        assert result.get("changed") is False, "Rotate MACsec keys idempotency failed"

    def test_configure_prefix_and_port_list(self):
        """
        Configure prefix and port list.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.prefix_port_list.create_prefix_port_lists("sample_prefix_and_port_list.yaml")
        LOG.info("Configure prefix and port list result: %s", result)
        result = graphiant_config.prefix_port_list.create_prefix_port_lists("sample_prefix_and_port_list.yaml")
        LOG.info("Configure prefix and port list result (idempotency check): %s", result)

    def test_deconfigure_prefix_and_port_list(self):
        """
        Deconfigure prefix and port list.

        Second run should be idempotent (changed=False) when lists are already absent.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.prefix_port_list.delete_prefix_port_lists("sample_prefix_and_port_list.yaml")
        LOG.info("Deconfigure prefix and port list result: %s", result)
        result2 = graphiant_config.prefix_port_list.delete_prefix_port_lists("sample_prefix_and_port_list.yaml")
        LOG.info("Deconfigure prefix and port list result (idempotency check): %s", result2)
        assert result2["changed"] is False, "Deconfigure prefix and port list idempotency failed"

    def test_configure_prefix_lists(self):
        """
        Configure prefix lists.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.prefix_port_list.create_prefix_lists("sample_prefix_and_port_list.yaml")
        LOG.info("Configure prefix lists result: %s", result)
        result = graphiant_config.prefix_port_list.create_prefix_lists("sample_prefix_and_port_list.yaml")
        LOG.info("Configure prefix lists result (idempotency check): %s", result)

    def test_deconfigure_prefix_lists(self):
        """
        Deconfigure prefix lists.

        Second run should be idempotent (changed=False) when lists are already absent.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.prefix_port_list.delete_prefix_lists("sample_prefix_and_port_list.yaml")
        LOG.info("Deconfigure prefix lists result: %s", result)
        result2 = graphiant_config.prefix_port_list.delete_prefix_lists("sample_prefix_and_port_list.yaml")
        LOG.info("Deconfigure prefix lists result (idempotency check): %s", result2)
        assert result2["changed"] is False, "Deconfigure prefix lists idempotency failed"

    def test_configure_port_lists(self):
        """
        Configure port lists.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.prefix_port_list.create_port_lists("sample_prefix_and_port_list.yaml")
        LOG.info("Configure port lists result: %s", result)
        result = graphiant_config.prefix_port_list.create_port_lists("sample_prefix_and_port_list.yaml")
        LOG.info("Configure port lists result (idempotency check): %s", result)

    def test_deconfigure_port_lists(self):
        """
        Deconfigure port lists.

        Second run should be idempotent (changed=False) when lists are already absent.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.prefix_port_list.delete_port_lists("sample_prefix_and_port_list.yaml")
        LOG.info("Deconfigure port lists result: %s", result)
        result2 = graphiant_config.prefix_port_list.delete_port_lists("sample_prefix_and_port_list.yaml")
        LOG.info("Deconfigure port lists result (idempotency check): %s", result2)
        assert result2["changed"] is False, "Deconfigure port lists idempotency failed"

    def test_configure_dhcp_relay_interfaces(self):
        """
        Configure DHCP relay on main interfaces and subinterfaces for multiple devices.
        Prerequisite: interfaces configured via sample_interface_config.yaml.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.dhcp_relay_interfaces.configure("sample_dhcp_relay_config.yaml")
        LOG.info("Configure DHCP relay interfaces result: %s", result)
        result = graphiant_config.dhcp_relay_interfaces.configure("sample_dhcp_relay_config.yaml")
        LOG.info("Configure DHCP relay interfaces result (rerun check): %s", result)
        assert result['changed'] is False, "Configure DHCP relay interfaces idempotency failed"

    def test_deconfigure_dhcp_relay_interfaces(self):
        """
        Deconfigure DHCP relay from main interfaces and subinterfaces for multiple devices.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.dhcp_relay_interfaces.deconfigure("sample_dhcp_relay_config.yaml")
        LOG.info("Deconfigure DHCP relay interfaces result: %s", result)
        result = graphiant_config.dhcp_relay_interfaces.deconfigure("sample_dhcp_relay_config.yaml")
        LOG.info("Deconfigure DHCP relay interfaces result (idempotency check): %s", result)
        assert result['changed'] is False, "Deconfigure DHCP relay interfaces idempotency failed"

    @staticmethod
    def _load_dhcp_relay_from_yaml(graphiant_config, config_yaml_file):
        """Return {device_name: {"interfaces": [...]}} from dhcp_relay_config YAML list."""
        cfg = graphiant_config.config_utils.render_config_file(config_yaml_file) or {}
        raw = cfg.get("dhcp_relay_config") or []
        by_name = {}
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            for device_name, device_cfg in entry.items():
                by_name[device_name] = device_cfg if isinstance(device_cfg, dict) else {}
        return by_name

    def _dhcp_relay_context(self, graphiant_config):
        """Resolve device and interface list from sample_dhcp_relay_config.yaml."""
        by_name = self._load_dhcp_relay_from_yaml(graphiant_config, config_yaml_file="sample_dhcp_relay_config.yaml")
        if not by_name:
            raise KeyError("No dhcp_relay_config entries in sample_dhcp_relay_config.yaml")
        device = next(iter(by_name))
        interfaces = by_name[device].get("interfaces") or []
        if not interfaces:
            raise KeyError(f"No interfaces in dhcp_relay_config for {device!r}")
        return {
            "device": device,
            "interfaces": interfaces,
            "first_interface": interfaces[0],
        }

    def test_configure_dhcp_relay_interfaces_module_params(self):
        """Configure DHCP relay using module_params only (no YAML file)."""
        graphiant_config = graphiant_config_from_read_config()
        ctx = self._dhcp_relay_context(graphiant_config)
        module_params = {
            "device": ctx["device"],
            "interfaces": ctx["interfaces"],
        }
        result = graphiant_config.dhcp_relay_interfaces.configure(module_params=module_params)
        LOG.info("Configure DHCP relay via module_params result: %s", result)
        result = graphiant_config.dhcp_relay_interfaces.configure(module_params=module_params)
        LOG.info("Configure DHCP relay via module_params (idempotency check): %s", result)
        assert result["changed"] is False, "Configure DHCP relay module_params idempotency failed"

    def test_deconfigure_dhcp_relay_interfaces_module_params(self):
        """Deconfigure DHCP relay using module_params only (no YAML file)."""
        graphiant_config = graphiant_config_from_read_config()
        ctx = self._dhcp_relay_context(graphiant_config)
        module_params = {
            "device": ctx["device"],
            "interfaces": ctx["interfaces"],
        }
        result = graphiant_config.dhcp_relay_interfaces.deconfigure(module_params=module_params)
        LOG.info("Deconfigure DHCP relay via module_params result: %s", result)
        result = graphiant_config.dhcp_relay_interfaces.deconfigure(module_params=module_params)
        LOG.info("Deconfigure DHCP relay via module_params (idempotency check): %s", result)
        assert result["changed"] is False, "Deconfigure DHCP relay module_params idempotency failed"

    def test_configure_dhcp_relay_interfaces_module_params_override(self):
        """Configure DHCP relay from YAML with a module_params override for one device."""
        graphiant_config = graphiant_config_from_read_config()
        ctx = self._dhcp_relay_context(graphiant_config)
        first_iface = ctx["first_interface"]
        # Override: use only the first IPv4 relay server (subset of what the YAML specifies).
        override_servers = (first_iface.get("dhcpRelayIpv4") or [])[:1]
        module_params = {
            "device": ctx["device"],
            "interfaces": [{**first_iface, "dhcpRelayIpv4": override_servers}],
        }
        result = graphiant_config.dhcp_relay_interfaces.configure(
            "sample_dhcp_relay_config.yaml",
            module_params=module_params,
        )
        LOG.info("Configure DHCP relay YAML + module_params override result: %s", result)
        result = graphiant_config.dhcp_relay_interfaces.configure(
            "sample_dhcp_relay_config.yaml",
            module_params=module_params,
        )
        LOG.info("Configure DHCP relay YAML + module_params override (idempotency check): %s", result)
        assert result["changed"] is False, "Configure DHCP relay module_params override idempotency failed"

    def test_configure_dhcp_relay_per_interface_state_absent(self):
        """Per-interface state: absent removes relay from one entry while others are configured normally."""
        graphiant_config = graphiant_config_from_read_config()
        ctx = self._dhcp_relay_context(graphiant_config)
        interfaces = ctx["interfaces"]
        if len(interfaces) < 2:
            self.skipTest("Need at least 2 interface entries in sample_dhcp_relay_config.yaml for this test")
        # Configure the first interface normally, mark the second absent.
        module_params = {
            "device": ctx["device"],
            "interfaces": [
                interfaces[0],
                {**interfaces[1], "state": "absent"},
            ],
        }
        result = graphiant_config.dhcp_relay_interfaces.configure(module_params=module_params)
        LOG.info("Per-interface state: absent result: %s", result)
        # Idempotency: second run should report no changes.
        result = graphiant_config.dhcp_relay_interfaces.configure(module_params=module_params)
        LOG.info("Per-interface state: absent (idempotency check): %s", result)
        assert result["changed"] is False, "Per-interface state: absent idempotency failed"

    def test_configure_dhcp_relay_per_af_state_absent(self):
        """Per-AF state: absent removes only the specified address family, leaving the other intact."""
        graphiant_config = graphiant_config_from_read_config()
        ctx = self._dhcp_relay_context(graphiant_config)
        first_iface = ctx["first_interface"]
        if not first_iface.get("dhcpRelayIpv4"):
            self.skipTest("First interface in sample_dhcp_relay_config.yaml has no dhcpRelayIpv4")
        # Remove IPv4 relay only; leave IPv6 untouched.
        module_params = {
            "device": ctx["device"],
            "interfaces": [{
                "name": first_iface["name"],
                "vlan": first_iface.get("vlan"),
                "dhcpRelayIpv4": {"state": "absent"},
            }],
        }
        result = graphiant_config.dhcp_relay_interfaces.configure(module_params=module_params)
        LOG.info("Per-AF state: absent result: %s", result)
        # Idempotency: second run should report no changes.
        result = graphiant_config.dhcp_relay_interfaces.configure(module_params=module_params)
        LOG.info("Per-AF state: absent (idempotency check): %s", result)
        assert result["changed"] is False, "Per-AF state: absent idempotency failed"

    _NAT_POLICY_CONFIG_FILE = "sample_device_nat_policies.yaml"

    @staticmethod
    def _load_nat_policy_from_yaml(graphiant_config, config_yaml_file):
        """Return {device_name: config_dict} from natPolicyObject YAML list."""
        cfg = graphiant_config.config_utils.render_config_file(config_yaml_file) or {}
        raw = cfg.get("natPolicyObject") or []
        by_name = {}
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            for device_name, device_cfg in entry.items():
                by_name[device_name] = device_cfg if isinstance(device_cfg, dict) else {}
        return by_name

    def _nat_policy_context(self, graphiant_config):
        """Resolve device name and config from sample_device_nat_policies.yaml."""
        by_name = self._load_nat_policy_from_yaml(graphiant_config, self._NAT_POLICY_CONFIG_FILE)
        if not by_name:
            raise KeyError(f"No natPolicyObject entries in {self._NAT_POLICY_CONFIG_FILE}")
        device = next(iter(by_name))
        return {"device": device, "device_cfg": by_name[device]}

    def test_configure_device_nat_policy(self):
        """
        Configure device-level NAT policy rulesets (edge.natPolicy.natRulesets).

        Second run should be idempotent (changed=False) if desired state already matches.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.nat_policy.configure(self._NAT_POLICY_CONFIG_FILE)
        LOG.info("Configure device-level NAT policy result: %s", result)
        result2 = graphiant_config.nat_policy.configure(self._NAT_POLICY_CONFIG_FILE)
        LOG.info("Configure device-level NAT policy result (idempotency check): %s", result2)
        assert result2['changed'] is False, "Configure device-level NAT policy idempotency failed"

    def test_deconfigure_device_nat_policy(self):
        """
        Deconfigure (delete) device-level NAT policy rulesets listed in the YAML file.

        Second run should be idempotent (changed=False) when rulesets are already absent.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.nat_policy.deconfigure(self._NAT_POLICY_CONFIG_FILE)
        LOG.info("Deconfigure device-level NAT policy result: %s", result)
        result2 = graphiant_config.nat_policy.deconfigure(self._NAT_POLICY_CONFIG_FILE)
        LOG.info("Deconfigure device-level NAT policy result (idempotency check): %s", result2)
        assert result2['changed'] is False, "Deconfigure device-level NAT policy idempotency failed"

    def test_attach_nat_policy_lan_segments(self):
        """
        Attach NAT ruleset reference on LAN segments (edge.segments.*.natRuleset).

        Uses ``sample_device_nat_policies.yaml``. Second run is idempotent when
        the portal already shows the same ruleset name on the segment.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.nat_policy.attach_to_lan_segments(self._NAT_POLICY_CONFIG_FILE)
        LOG.info("Attach NAT policy to LAN segments result: %s", result)
        result2 = graphiant_config.nat_policy.attach_to_lan_segments(self._NAT_POLICY_CONFIG_FILE)
        LOG.info("Attach NAT policy to LAN segments (idempotency check): %s", result2)
        assert result2['changed'] is False, "Attach LAN segment NAT policy idempotency failed"

    def test_detach_nat_policy_lan_segments(self):
        """
        Clear NAT ruleset reference on LAN segments listed in the YAML file.

        Second run should be idempotent (changed=False) when references are already cleared.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.nat_policy.detach_from_lan_segments(self._NAT_POLICY_CONFIG_FILE)
        LOG.info("Detach NAT policy from LAN segments result: %s", result)
        result2 = graphiant_config.nat_policy.detach_from_lan_segments(self._NAT_POLICY_CONFIG_FILE)
        LOG.info("Detach NAT policy from LAN segments (idempotency check): %s", result2)
        assert result2['changed'] is False, "Detach LAN segment NAT policy idempotency failed"

    def test_configure_device_nat_policy_module_params(self):
        """Configure NAT policy rulesets using module_params only (no YAML file)."""
        graphiant_config = graphiant_config_from_read_config()
        ctx = self._nat_policy_context(graphiant_config)
        module_params = {
            "device": ctx["device"],
            "natRulesets": ctx["device_cfg"].get("natRulesets"),
        }
        result = graphiant_config.nat_policy.configure(module_params=module_params)
        LOG.info("Configure NAT policy via module_params result: %s", result)
        result2 = graphiant_config.nat_policy.configure(module_params=module_params)
        LOG.info("Configure NAT policy via module_params (idempotency check): %s", result2)
        assert result2['changed'] is False, "Configure NAT policy module_params idempotency failed"

    def test_deconfigure_device_nat_policy_module_params(self):
        """Deconfigure NAT policy rulesets using module_params only (no YAML file)."""
        graphiant_config = graphiant_config_from_read_config()
        ctx = self._nat_policy_context(graphiant_config)
        module_params = {
            "device": ctx["device"],
            "natRulesets": ctx["device_cfg"].get("natRulesets"),
        }
        result = graphiant_config.nat_policy.deconfigure(module_params=module_params)
        LOG.info("Deconfigure NAT policy via module_params result: %s", result)
        result2 = graphiant_config.nat_policy.deconfigure(module_params=module_params)
        LOG.info("Deconfigure NAT policy via module_params (idempotency check): %s", result2)
        assert result2['changed'] is False, "Deconfigure NAT policy module_params idempotency failed"

    def test_configure_device_nat_policy_module_params_override(self):
        """Configure NAT policy from YAML with a module_params override for one device."""
        graphiant_config = graphiant_config_from_read_config()
        ctx = self._nat_policy_context(graphiant_config)
        module_params = {
            "device": ctx["device"],
            "natRulesets": ctx["device_cfg"].get("natRulesets"),
        }
        result = graphiant_config.nat_policy.configure(
            self._NAT_POLICY_CONFIG_FILE,
            module_params=module_params,
        )
        LOG.info("Configure NAT policy YAML + module_params override result: %s", result)
        result2 = graphiant_config.nat_policy.configure(
            self._NAT_POLICY_CONFIG_FILE,
            module_params=module_params,
        )
        LOG.info("Configure NAT policy YAML + module_params override (idempotency check): %s", result2)
        assert result2['changed'] is False, "Configure NAT policy module_params override idempotency failed"

    _GATEWAY_SERVICES_CONFIG_FILE = "sample_gateway_services_config.yaml"

    def test_create_gateway_services(self):
        """
        Create Gateway Services (cloudGateway + connectivity) from the sample config.

        Create is create-or-update: the second run must be idempotent (changed=False) —
        existing cloud gateways are skipped and matching connectivity gateways are skipped.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.gateway_services.create(self._GATEWAY_SERVICES_CONFIG_FILE)
        LOG.info("Create gateway services result: %s", result)
        result2 = graphiant_config.gateway_services.create(self._GATEWAY_SERVICES_CONFIG_FILE)
        LOG.info("Create gateway services result (idempotency check): %s", result2)
        assert result2['changed'] is False, "Create gateway services idempotency failed"

    def test_force_update_gateway_services(self):
        """
        Re-push matching connectivity gateways with force_update=True.

        Secrets (psk / md5Password) and auto-allocated CIDRs are excluded from the idempotency
        comparison, so a rotated secret is not otherwise detected. force_update re-pushes every
        matching connectivity gateway (changed=True); cloud gateways are still skipped.
        Pre-req: run test_create_gateway_services first so the gateways exist.
        """
        graphiant_config = graphiant_config_from_read_config()

        # Without force: an unchanged connectivity gateway is skipped (idempotent).
        baseline = graphiant_config.gateway_services.create(self._GATEWAY_SERVICES_CONFIG_FILE)
        LOG.info("Force-update baseline (no force) result: %s", baseline)
        assert baseline['changed'] is False, "Baseline create should be idempotent before force_update"

        # With force_update: matching connectivity gateways are re-pushed.
        result = graphiant_config.gateway_services.create(
            self._GATEWAY_SERVICES_CONFIG_FILE, force_update=True
        )
        LOG.info("Force-update gateway services result: %s", result)
        assert result['changed'] is True, "force_update should re-push matching connectivity gateways"
        assert result['updated'], "force_update should report re-pushed connectivity gateways in 'updated'"

    def test_delete_gateway_services(self):
        """
        Delete the Gateway Services defined in the sample config.

        Second run must be idempotent (changed=False) when the gateways are already absent.
        """
        graphiant_config = graphiant_config_from_read_config()

        result = graphiant_config.gateway_services.delete(self._GATEWAY_SERVICES_CONFIG_FILE)
        LOG.info("Delete gateway services result: %s", result)
        result2 = graphiant_config.gateway_services.delete(self._GATEWAY_SERVICES_CONFIG_FILE)
        LOG.info("Delete gateway services result (idempotency check): %s", result2)
        assert result2['changed'] is False, "Delete gateway services idempotency failed"

    # ------------------------------------------------------------------
    # Device Lifecycle Management (graphiant_device_lifecycle / graphiant_device_lifecycle_info)
    # — change_state, schedule_upgrade, rollback, and the read-only status query, all driven
    # from the single sample_device_lifecycle.yaml device_lifecycle list.
    # ------------------------------------------------------------------

    def test_change_state(self):
        """
        Change device lifecycle state for the devices in sample_device_lifecycle.yaml.

        Second run must be idempotent (changed=False, every device skipped) once each device
        already matches its own lifecycle_state. The first run polls portalStatus=Ready for any
        device without its own verify_for_insync: false override (see the sample file) —
        concurrently across every device that actually changed, bounded by the manager's own
        poll timeout (180s) regardless of device count — so a device that genuinely doesn't
        settle in time (not_insync_devices) is a real failure here, not expected flakiness.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.device_lifecycle.change_state("sample_device_lifecycle.yaml")
        LOG.info("Change device lifecycle state result: %s", result)
        assert result.get("not_insync_devices", []) == [], (
            f"Device(s) did not reach Ready: {result.get('not_insync_devices')}"
        )
        result2 = graphiant_config.device_lifecycle.change_state("sample_device_lifecycle.yaml")
        LOG.info("Change device lifecycle state result (idempotency check): %s", result2)
        assert result2.get("changed") is False, "Change device lifecycle state idempotency failed"

    def test_change_state_module_params(self):
        """
        Change lifecycle state for a single device via module_params only (device +
        lifecycle_state, no config_file) — exercises the direct-device resolution path that
        bypasses the device_lifecycle YAML list entirely. Uses the first device from
        sample_device_lifecycle.yaml, which is already activated (see test_change_state), so
        this is expected to be a no-op skip, not a real change.
        """
        graphiant_config = graphiant_config_from_read_config()
        device_name = device_lifecycle_names(graphiant_config)[0]
        result = graphiant_config.device_lifecycle.change_state(
            None, {"device": device_name, "lifecycle_state": "activated"}
        )
        LOG.info("Change device lifecycle state via module_params result: %s", result)
        assert result.get("changed") is False, f"{device_name} should already be activated"
        assert result.get("skipped_devices", []) == [device_name]

    def test_schedule_upgrade(self):
        """
        Schedule a software upgrade for the devices in sample_device_lifecycle.yaml, waiting for
        each schedule to reach Success/Failed (and, for a Success, portalStatus=Ready) by
        default — SLOW (several minutes per device actually rescheduled; observed ~7 minutes for
        one device against the test portal), but needed to confirm the upgrade actually
        completed rather than just that it was accepted. edge-2-* sets its own
        wait_for_completion: false in the sample file (per-device override — see
        sample_device_lifecycle.yaml), so it's still scheduled but never waited on here
        regardless of this call's default; it won't appear in completed_devices/
        insync_devices/not_insync_devices. Each device's release channel
        (Stable/Recommended/Latest/Custom) is resolved dynamically against the release catalog —
        whether any particular device is already on it depends on live portal state, so no
        device here is assumed to be skipped. A device with no portal connectivity (ttConnCount
        below 1/Impaired) is not scheduled either (not_connected_devices) — confirmed live to
        actually occur (transient on this test portal), so this is a real failure here, not
        expected flakiness.
        """
        graphiant_config = graphiant_config_from_read_config()
        result = graphiant_config.device_lifecycle.schedule_upgrade("sample_device_lifecycle.yaml")
        LOG.info("Schedule upgrade result: %s", result)
        assert result.get("failed_devices", []) == [], f"Unexpected failed_devices: {result.get('failed_devices')}"
        assert result.get("not_connected_devices", []) == [], (
            f"Device(s) have no portal connectivity: {result.get('not_connected_devices')}"
        )
        assert result.get("not_insync_devices", []) == [], (
            f"Device(s) completed but did not reach Ready: {result.get('not_insync_devices')}"
        )

    def test_schedule_upgrade_module_params(self):
        """
        Schedule an upgrade for a single device via module_params only (device + release, no
        config_file) — exercises the direct-device resolution path. Waits for completion by
        default (same reasoning as test_schedule_upgrade); upgrade_action/ts
        (module-parameter-only, never settable per device in config_file — see the manager
        docstring) are covered thoroughly with mocks in the unit tests, so this just confirms the
        live module_params-only input path itself works end-to-end.
        """
        graphiant_config = graphiant_config_from_read_config()
        device_name = device_lifecycle_names(graphiant_config)[0]
        result = graphiant_config.device_lifecycle.schedule_upgrade(
            None, {"device": device_name, "release": "Latest"}
        )
        LOG.info("Schedule upgrade via module_params result: %s", result)
        assert result.get("failed_devices", []) == [], f"Unexpected failed_devices: {result.get('failed_devices')}"
        assert result.get("not_connected_devices", []) == [], (
            f"Device(s) have no portal connectivity: {result.get('not_connected_devices')}"
        )
        assert result.get("not_insync_devices", []) == [], (
            f"Device(s) completed but did not reach Ready: {result.get('not_insync_devices')}"
        )

    def test_rollback(self):
        """
        Roll back the devices in sample_device_lifecycle.yaml to their own
        upgradeSummary.lastRunningVersion (skipped if a device has none yet — there is no
        override), waiting for completion by default — SLOW (same cost as
        test_schedule_upgrade), but fire-and-forget can only confirm the rollback was accepted,
        not that it actually took effect. edge-2-*'s own wait_for_completion: false
        override (see sample_device_lifecycle.yaml) means it's still excluded from
        completed_devices here, same as in test_schedule_upgrade.

        Verifies the rollback actually took effect, not just that it was scheduled: for every
        device whose schedule reached Success (completed_devices), the device's swVersion
        afterward matches the lastRunningVersion recorded just before the call.

        rollback is an action rather than fully declarative state (see the module's notes) — a
        device's lastRunningVersion flips with each real rollback, so unlike change_state there's
        no general "idempotent second call" to assert. This test deliberately does NOT re-run
        rollback a second time back-to-back on the same devices: doing so (even fire-and-forget)
        raced a still-in-flight prior rollback's Activate-only schedule against a new one for the
        same device/version, confirmed live to fail with FailureReason "Internal error"
        ("expected image ... not installed during activation") — the manager now guards against
        exactly this (schedule_in_progress_devices, see device_lifecycle_manager.py), but there's
        no value in re-proving that race here now that it's structurally prevented.

        Pre-req: run test_schedule_upgrade first so the devices have a lastRunningVersion to
        roll back to.
        """
        graphiant_config = graphiant_config_from_read_config()
        pre_status = graphiant_config.device_lifecycle.get_status("sample_device_lifecycle.yaml")
        pre_last_running = {
            name: (info.get("last_running_version") or {}).get("version")
            for name, info in pre_status.get("devices", {}).items()
        }

        result = graphiant_config.device_lifecycle.rollback("sample_device_lifecycle.yaml")
        LOG.info("Rollback result: %s", result)
        assert result.get("failed_devices", []) == [], f"Unexpected failed_devices: {result.get('failed_devices')}"
        assert result.get("not_insync_devices", []) == [], (
            f"Device(s) completed but did not reach Ready: {result.get('not_insync_devices')}"
        )

        post_status = graphiant_config.device_lifecycle.get_status("sample_device_lifecycle.yaml")
        for name in result.get("completed_devices", []):
            expected = pre_last_running.get(name)
            actual = post_status.get("devices", {}).get(name, {}).get("sw_version")
            assert actual == expected, (
                f"{name} should now be running its pre-rollback lastRunningVersion "
                f"{expected!r}, but is on {actual!r}"
            )

    def test_rollback_module_params(self):
        """
        Roll back a single device via module_params only (device, no config_file) — exercises
        the direct-device resolution path. Waits for completion by default and verifies the
        rollback actually took effect (same reasoning/approach as test_rollback), for the first
        device from sample_device_lifecycle.yaml alone.

        Pre-req: run test_schedule_upgrade[_module_params] first so that device has a
        lastRunningVersion to roll back to. Also relies on test_rollback (same device) having
        already finished — not just started — since both target the same device; the manager's
        schedule_in_progress_devices guard means this call is simply skipped, not failed, if
        test_rollback's own schedule for it somehow hadn't reached Success/Failed yet by the time
        this runs (see device_lifecycle_manager.py and test_rollback's docstring).
        """
        graphiant_config = graphiant_config_from_read_config()
        device_name = device_lifecycle_names(graphiant_config)[0]
        pre_status = graphiant_config.device_lifecycle.get_status(None, {"device": device_name})
        pre_last_running = (
            pre_status.get("devices", {}).get(device_name, {}).get("last_running_version") or {}
        ).get("version")

        result = graphiant_config.device_lifecycle.rollback(None, {"device": device_name, "release": None})
        LOG.info("Rollback via module_params result: %s", result)
        assert result.get("failed_devices", []) == [], f"Unexpected failed_devices: {result.get('failed_devices')}"
        assert result.get("not_insync_devices", []) == [], (
            f"Device(s) completed but did not reach Ready: {result.get('not_insync_devices')}"
        )

        if device_name in result.get("completed_devices", []):
            post_status = graphiant_config.device_lifecycle.get_status(None, {"device": device_name})
            actual = post_status.get("devices", {}).get(device_name, {}).get("sw_version")
            assert actual == pre_last_running, (
                f"{device_name} should now be running its pre-rollback lastRunningVersion "
                f"{pre_last_running!r}, but is on {actual!r}"
            )

    def test_get_device_lifecycle_status(self):
        """
        Read-only lifecycle/upgrade status query for the devices in sample_device_lifecycle.yaml.
        """
        graphiant_config = graphiant_config_from_read_config()
        config = graphiant_config.device_lifecycle.render_config_file("sample_device_lifecycle.yaml")
        expected_devices = {name for entry in config.get("device_lifecycle", []) for name in entry}

        result = graphiant_config.device_lifecycle.get_status("sample_device_lifecycle.yaml")
        LOG.info("Device lifecycle status: %s", result)
        assert result.get("failed_devices", []) == [], f"Unexpected failed_devices: {result.get('failed_devices')}"
        assert set(result.get("devices", {})) == expected_devices

    def test_get_device_lifecycle_status_module_params(self):
        """Read-only lifecycle/upgrade status query for a single device via module_params
        (device), no config_file — exercises the direct-device resolution path."""
        graphiant_config = graphiant_config_from_read_config()
        device_name = device_lifecycle_names(graphiant_config)[0]
        result = graphiant_config.device_lifecycle.get_status(None, {"device": device_name})
        LOG.info("Device lifecycle status via module_params result: %s", result)
        assert result.get("failed_devices", []) == [], f"Unexpected failed_devices: {result.get('failed_devices')}"
        assert set(result.get("devices", {})) == {device_name}


if __name__ == '__main__':
    suite = unittest.TestSuite()
    # Authentication Tests
    suite.addTest(TestGraphiantPlaybooks('test_get_login_token'))
    suite.addTest(TestGraphiantPlaybooks('test_get_enterprise_id'))
    suite.addTest(TestGraphiantPlaybooks('test_auth_double_failure_access_token_then_password'))
    suite.addTest(TestGraphiantPlaybooks('test_auth_invalid_token_fallback_to_valid_password'))

    # Device system settings (name, region, site)
    suite.addTest(TestGraphiantPlaybooks('test_configure_device_system'))

    # Device Lifecycle Tests (graphiant_device_lifecycle): change_state/get_status, run early
    # since other tests need devices already activated.
    suite.addTest(TestGraphiantPlaybooks('test_change_state'))
    suite.addTest(TestGraphiantPlaybooks('test_change_state_module_params'))
    suite.addTest(TestGraphiantPlaybooks('test_get_device_lifecycle_status'))
    suite.addTest(TestGraphiantPlaybooks('test_get_device_lifecycle_status_module_params'))

    # Cleanup - Deconfigure all interfaces and global lan segments
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_lag_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_global_lan_segments'))

    # Global Configuration Management (Prefix Lists and BGP / Graphiant Filters)
    suite.addTest(TestGraphiantPlaybooks('test_configure_global_config_prefix_lists'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_global_config_bgp_filters'))  # Pre-req: Configure prefix sets.
    suite.addTest(TestGraphiantPlaybooks('test_configure_global_config_graphiant_filters'))
    #   Failure is expected as prefix_sets are in use by BGP / Graphiant filters
    suite.addTest(TestGraphiantPlaybooks('test_failure_deconfigure_global_config_prefix_lists'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_global_config_bgp_filters'))
    #   Failure is expected as prefix_sets are in use by Graphiant filters
    suite.addTest(TestGraphiantPlaybooks('test_failure_deconfigure_global_config_prefix_lists'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_global_config_graphiant_filters'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_global_config_prefix_lists'))

    # LAN Segments Management Tests
    suite.addTest(TestGraphiantPlaybooks('test_get_lan_segments'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_global_lan_segments'))
    suite.addTest(TestGraphiantPlaybooks('test_get_lan_segments'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_global_lan_segments'))
    suite.addTest(TestGraphiantPlaybooks('test_get_lan_segments'))

    # Global Configuration Management (SNMP, Syslog, IPFIX, NTP)
    suite.addTest(TestGraphiantPlaybooks('test_configure_global_lan_segments'))  # Pre-req: Create Lan segments.
    suite.addTest(TestGraphiantPlaybooks('test_configure_snmp_service'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_syslog_service'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_global_ntp'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_ipfix_service'))
    #   Failure is expected as lan segments are in use by SNMP, Syslog, IPFIX.
    suite.addTest(TestGraphiantPlaybooks('test_failure_deconfigure_global_lan_segments'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_snmp_service'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_syslog_service'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_ipfix_service'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_global_ntp'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_global_lan_segments'))

    # Site Management Tests (sample_sites.yaml)
    suite.addTest(TestGraphiantPlaybooks('test_get_sites_details'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_sites'))
    suite.addTest(TestGraphiantPlaybooks('test_get_sites_details'))
    #    Create Lan segments and SNMP system object before attaching SNMP objects to sites.
    suite.addTest(TestGraphiantPlaybooks('test_configure_global_lan_segments'))  # Pre-req: Create Lan segments.
    suite.addTest(TestGraphiantPlaybooks('test_configure_snmp_service'))  # Pre-req: SNMP system object.
    suite.addTest(TestGraphiantPlaybooks('test_attach_objects_to_sites'))
    #   Failure is expected as SNMP objects are in use by sites.
    suite.addTest(TestGraphiantPlaybooks('test_failure_deconfigure_snmp_service'))
    suite.addTest(TestGraphiantPlaybooks('test_detach_objects_from_sites'))
    #   Failure is not expected as SNMP objects are not in use by sites.
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_snmp_service'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_sites'))
    suite.addTest(TestGraphiantPlaybooks('test_get_sites_details'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_snmp_service'))  # Pre-req: SNMP system object.
    suite.addTest(TestGraphiantPlaybooks('test_configure_sites_and_attach_objects'))
    suite.addTest(TestGraphiantPlaybooks('test_detach_objects_and_deconfigure_sites'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_snmp_service'))

    # # Global Configuration Management (Site Lists)
    suite.addTest(TestGraphiantPlaybooks('test_get_global_site_lists'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_sites'))  # Pre-req: Create sites.
    suite.addTest(TestGraphiantPlaybooks('test_configure_global_site_lists'))
    suite.addTest(TestGraphiantPlaybooks('test_get_global_site_lists'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_global_site_lists'))
    suite.addTest(TestGraphiantPlaybooks('test_get_global_site_lists'))

    # Global Configuration Management (VPN Profiles)
    suite.addTest(TestGraphiantPlaybooks('test_configure_vpn_profiles'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_vpn_profiles'))

    # To deconfigure all interfaces
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_interfaces'))

    # Device Interface Configuration Management
    suite.addTest(TestGraphiantPlaybooks('test_configure_lan_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_lan_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_wan_circuits_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_circuits'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_circuits'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_wan_circuits_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_interfaces'))
    # suite.addTest(TestGraphiantPlaybooks('test_deconfigure_interfaces'))

    # VRRP Interface Configuration Management
    suite.addTest(TestGraphiantPlaybooks('test_configure_vrrp_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_vrrp_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_enable_vrrp_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_vrrp_interfaces'))

    # DHCP Relay Interface Configuration Management
    suite.addTest(TestGraphiantPlaybooks('test_configure_dhcp_relay_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_dhcp_relay_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_dhcp_relay_interfaces_module_params'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_dhcp_relay_interfaces_module_params'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_dhcp_relay_interfaces_module_params_override'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_dhcp_relay_interfaces'))

    # LAG Interface Configuration Management
    suite.addTest(TestGraphiantPlaybooks('test_configure_lag_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_update_lacp_configs'))
    suite.addTest(TestGraphiantPlaybooks('test_remove_lag_members'))
    suite.addTest(TestGraphiantPlaybooks('test_add_lag_members'))
    suite.addTest(TestGraphiantPlaybooks('test_delete_lag_subinterfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_lag_interfaces'))

    # MACsec (graphiant_macsec) — after LAN/LAG interfaces; run in suite order
    suite.addTest(TestGraphiantPlaybooks('test_configure_lan_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_lag_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_macsec'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_macsec_yaml_module_params_override'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_macsec_module_params'))
    suite.addTest(TestGraphiantPlaybooks('test_disable_macsec'))
    suite.addTest(TestGraphiantPlaybooks('test_enable_macsec'))
    suite.addTest(TestGraphiantPlaybooks('test_rotate_macsec_keys'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_lag_interfaces'))

    # Prefix and Port List Management Tests
    # Configure and delete prefix lists
    suite.addTest(TestGraphiantPlaybooks('test_configure_prefix_lists'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_prefix_lists'))
    # Configure and delete port lists
    suite.addTest(TestGraphiantPlaybooks('test_configure_port_lists'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_port_lists'))
    # Configure and delete prefix and port lists
    suite.addTest(TestGraphiantPlaybooks('test_configure_prefix_and_port_list'))

    # Edge Services (graphiant_edge_services) — after LAN/WAN interfaces.
    # Prereq: interface_management and prefix/port lists for DPI applications.
    suite.addTest(TestGraphiantPlaybooks('test_configure_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_edge_services_lws_force_requires_password'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_edge_services'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_edge_services_lws_vault'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_edge_services'))

    # Deconfigure prefix and port list
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_prefix_and_port_list'))

    # Global Configuration Management, BGP Peering and BGP Aggregation
    suite.addTest(TestGraphiantPlaybooks('test_configure_global_config_prefix_lists'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_global_config_bgp_filters'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_bgp_peering'))
    suite.addTest(TestGraphiantPlaybooks('test_detach_policies_from_bgp_peers'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_bgp_peering'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_global_config_bgp_filters'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_global_config_prefix_lists'))

    # Site-to-Site VPN Management
    suite.addTest(TestGraphiantPlaybooks('test_configure_vpn_profiles'))
    suite.addTest(TestGraphiantPlaybooks('test_create_site_to_site_vpn'))  # Pre-req: interfaces, circuits, VPN profiles
    #    Failure is expected as VPN profiles are in use by Site-to-Site VPNs.
    suite.addTest(TestGraphiantPlaybooks('test_failure_deconfigure_vpn_profiles'))
    suite.addTest(TestGraphiantPlaybooks('test_delete_site_to_site_vpn'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_vpn_profiles'))

    # Site Management Tests (sample_site_attachments.yaml) Attach/Detatch Objects (SNMP, Syslog, IPFIX , NTP) to Sites.
    suite.addTest(TestGraphiantPlaybooks('test_configure_global_lan_segments'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_snmp_service'))  # Pre-req: SNMP system object.
    suite.addTest(TestGraphiantPlaybooks('test_configure_syslog_service'))  # Pre-req: Syslog system object.
    suite.addTest(TestGraphiantPlaybooks('test_configure_ipfix_service'))  # Pre-req: IPFIX system object.
    suite.addTest(TestGraphiantPlaybooks('test_configure_global_ntp'))  # Pre-req: NTP system object.
    suite.addTest(TestGraphiantPlaybooks('test_attach_global_system_objects_to_site'))
    suite.addTest(TestGraphiantPlaybooks('test_detach_global_system_objects_from_site'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_snmp_service'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_syslog_service'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_ipfix_service'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_global_ntp'))

    # Data Exchange Partner Services Tests
    # Cleanup
    suite.addTest(TestGraphiantPlaybooks('test_delete_data_exchange_customers_scale'))
    suite.addTest(TestGraphiantPlaybooks('test_delete_data_exchange_services_scale'))
    suite.addTest(TestGraphiantPlaybooks('test_delete_data_exchange_customers'))
    suite.addTest(TestGraphiantPlaybooks('test_delete_data_exchange_services'))
    suite.addTest(TestGraphiantPlaybooks('test_delete_data_exchange_services_client_to_server'))
    #   Pre-req: Prefix lists
    suite.addTest(TestGraphiantPlaybooks('test_configure_global_config_prefix_lists'))
    #   Pre-req: Graphiant filters
    suite.addTest(TestGraphiantPlaybooks('test_configure_global_config_graphiant_filters'))
    #   Pre-req (main tenant / producer): LAN segments referenced by services' policy.serviceLanSegment
    #   (e.g. "lan-segment-3"), and LAN interfaces configured on producer edge devices so those LAN
    #   segments are attached to a site — mirrors playbooks/de_workflows/00_dataex_lan_segments_prerequisites.yml
    #   and 00_dataex_lan_interface_prerequisites.yml.
    suite.addTest(TestGraphiantPlaybooks('test_configure_global_lan_segments'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_data_exchange_lan_interfaces'))
    #   peering_service service type
    suite.addTest(TestGraphiantPlaybooks('test_create_data_exchange_services'))
    suite.addTest(TestGraphiantPlaybooks('test_get_data_exchange_services_summary'))
    suite.addTest(TestGraphiantPlaybooks('test_update_data_exchange_services'))
    suite.addTest(TestGraphiantPlaybooks('test_update_data_exchange_services_idempotent'))
    suite.addTest(TestGraphiantPlaybooks('test_update_data_exchange_services_restore'))
    #   client_to_server service type
    suite.addTest(TestGraphiantPlaybooks('test_create_data_exchange_services_client_to_server'))
    suite.addTest(TestGraphiantPlaybooks('test_create_data_exchange_services_client_to_server_idempotent'))
    suite.addTest(TestGraphiantPlaybooks('test_get_data_exchange_services_summary'))
    suite.addTest(TestGraphiantPlaybooks('test_update_data_exchange_services_client_to_server'))
    suite.addTest(TestGraphiantPlaybooks('test_update_data_exchange_services_client_to_server_idempotent'))
    suite.addTest(TestGraphiantPlaybooks('test_update_data_exchange_services_client_to_server_restore'))
    #   non_graphiant_peer customers
    suite.addTest(TestGraphiantPlaybooks('test_create_data_exchange_customers'))
    suite.addTest(TestGraphiantPlaybooks('test_create_data_exchange_customers_idempotent'))
    suite.addTest(TestGraphiantPlaybooks('test_update_data_exchange_customers'))
    suite.addTest(TestGraphiantPlaybooks('test_update_data_exchange_customers_idempotent'))
    suite.addTest(TestGraphiantPlaybooks('test_update_data_exchange_customers_restore'))
    suite.addTest(TestGraphiantPlaybooks('test_get_data_exchange_customers_summary'))
    #   Match Peer to Peer Services to Non Graphiant Customers
    suite.addTest(TestGraphiantPlaybooks('test_match_data_exchange_service_to_customers'))
    suite.addTest(TestGraphiantPlaybooks('test_match_data_exchange_service_to_customers_idempotent'))
    #   Match Client to Server Services to Non Graphiant Customers
    suite.addTest(TestGraphiantPlaybooks('test_match_data_exchange_service_to_customers_client_to_server'))
    suite.addTest(TestGraphiantPlaybooks('test_match_data_exchange_service_to_customers_client_to_server_idempotent'))
    suite.addTest(TestGraphiantPlaybooks('test_get_data_exchange_customers_summary'))
    suite.addTest(TestGraphiantPlaybooks('test_get_data_exchange_services_summary'))

    #   Create 24 services (Scale config)
    suite.addTest(TestGraphiantPlaybooks('test_create_data_exchange_services_scale'))
    #   Create 50 customers (Scale config)
    suite.addTest(TestGraphiantPlaybooks('test_create_data_exchange_customers_scale'))
    #   Match 20 services (1 service to 5 customers); Total 100 matches; saves scale matches_responses file
    suite.addTest(TestGraphiantPlaybooks('test_match_data_exchange_service_to_customers_scale'))

    # -------------------------------------------------------------------------------------------- #
    # Data Exchange accept_invitation tests — consumer/proxy tenant side.
    #
    # Runs in the SAME invocation as the main-tenant suite above: proxy-tenant operations use
    # GRAPHIANT_PROXY_TENANT_USERNAME (same GRAPHIANT_PASSWORD/GRAPHIANT_ACCESS_TOKEN as the main
    # tenant — see graphiant_config_from_read_config's proxy_tenant kwarg), so no manual
    # re-exporting of GRAPHIANT_USERNAME is needed between phases anymore.
    #
    #   Pre-req: Create VPN profiles used in Accept Invitation Site-to-Site VPN configuration
    suite.addTest(TestGraphiantPlaybooks("test_configure_vpn_profiles_proxy_tenant"))
    #   Pre-req: Create Global object lan segments for each Non Graphiant Customers in the Gateway Devices
    suite.addTest(TestGraphiantPlaybooks("test_configure_data_exchange_global_lan_segments"))
    #   peering_service acceptance (requires the peering_service service/match from above)
    suite.addTest(TestGraphiantPlaybooks("test_accept_data_exchange_invitation_check_mode"))
    suite.addTest(TestGraphiantPlaybooks("test_accept_data_exchange_invitation_legacy_shape_check_mode"))
    suite.addTest(TestGraphiantPlaybooks("test_accept_data_exchange_invitation"))
    suite.addTest(TestGraphiantPlaybooks("test_accept_data_exchange_invitation_idempotent"))
    suite.addTest(TestGraphiantPlaybooks('test_accept_data_exchange_invitation_scale_check_mode'))
    #   client_to_server acceptance (requires the client_to_server service/match from above)
    suite.addTest(TestGraphiantPlaybooks("test_accept_data_exchange_invitation_client_to_server_check_mode"))
    suite.addTest(TestGraphiantPlaybooks("test_accept_data_exchange_invitation_client_to_server"))
    suite.addTest(TestGraphiantPlaybooks("test_accept_data_exchange_invitation_client_to_server_idempotent"))
    # -------------------------------------------------------------------------------------------- #

    # -------------------------------------------------------------------------------------------- #
    # Data Exchange service with existing Graphiant-customer example scenario
    #
    # Producer/customer roles are REVERSED here relative to the flows above: the PROXY tenant
    # creates the service AND the customer record (representing the MAIN tenant,
    # "graphiant-customer-1", type "graphiant_peer") and matches them; the MAIN tenant then
    # accepts the invitation with NO policy.siteToSiteVpn at all — accept_invitation confirms the
    # Graphiant customer via peer_type from get_matching_customers_for_service and proceeds
    # without a vpnProfile.
    #
    # All three phases run in ONE invocation, in order, as long as both GRAPHIANT_USERNAME (main
    # tenant) and GRAPHIANT_PROXY_TENANT_USERNAME (proxy tenant) are set.
    #
    # REQUIRES the accept_invitation block above to have already run in this same invocation (or
    # a prior one): accepting sample_data_exchange_acceptance.yaml /
    # sample_data_exchange_acceptance_client_to_server.yaml in the proxy tenant is what
    # associates LAN segment "customer-1-segment" with site "site-sjc-sdktest"'s gateway devices
    # there — a side effect of that acceptance, not something test_configure_data_exchange_
    # global_lan_segments (which only creates the LAN segment object) does on its own. Without
    # it, test_create_data_exchange_services_graphiant_peer_client_to_server fails with
    # "site(s) [...] are not part of LAN segment 'customer-1-segment'" — this service
    # uses that same site/LAN segment pairing (in the proxy tenant, reversed from the main-tenant
    # flows above).
    #
    # Phase 1 (proxy tenant): create service, customer, and match.
    suite.addTest(TestGraphiantPlaybooks('test_create_data_exchange_services_graphiant_peer_client_to_server'))
    suite.addTest(TestGraphiantPlaybooks(
        'test_create_data_exchange_services_graphiant_peer_client_to_server_idempotent'))
    suite.addTest(TestGraphiantPlaybooks('test_create_data_exchange_customers_graphiant_peer'))
    suite.addTest(TestGraphiantPlaybooks('test_create_data_exchange_customers_graphiant_peer_idempotent'))
    suite.addTest(TestGraphiantPlaybooks(
        'test_match_data_exchange_service_to_customers_graphiant_peer_client_to_server'))
    suite.addTest(TestGraphiantPlaybooks(
        'test_match_data_exchange_service_to_customers_graphiant_peer_client_to_server_idempotent'))

    # Phase 2 (main tenant): accept the invitation.
    suite.addTest(TestGraphiantPlaybooks(
        'test_accept_data_exchange_invitation_graphiant_peer_client_to_server_check_mode'))
    suite.addTest(TestGraphiantPlaybooks('test_accept_data_exchange_invitation_graphiant_peer_client_to_server'))
    suite.addTest(TestGraphiantPlaybooks(
        'test_accept_data_exchange_invitation_graphiant_peer_client_to_server_idempotent'))

    # Phase 3 (proxy tenant): cleanup.
    suite.addTest(TestGraphiantPlaybooks('test_delete_data_exchange_customers_graphiant_peer'))
    suite.addTest(TestGraphiantPlaybooks('test_delete_data_exchange_customers_graphiant_peer_idempotent'))
    suite.addTest(TestGraphiantPlaybooks('test_delete_data_exchange_services_graphiant_peer_client_to_server'))
    suite.addTest(TestGraphiantPlaybooks(
        'test_delete_data_exchange_services_graphiant_peer_client_to_server_idempotent'))
    # -------------------------------------------------------------------------------------------- #

    suite.addTest(TestGraphiantPlaybooks('test_delete_data_exchange_customers_scale'))
    suite.addTest(TestGraphiantPlaybooks('test_delete_data_exchange_services_scale'))
    suite.addTest(TestGraphiantPlaybooks('test_delete_data_exchange_customers'))
    suite.addTest(TestGraphiantPlaybooks('test_delete_data_exchange_services'))
    suite.addTest(TestGraphiantPlaybooks('test_delete_data_exchange_services_client_to_server'))
    suite.addTest(TestGraphiantPlaybooks('test_delete_data_exchange_services_client_to_server_idempotent'))

    # Local Extranet Tests (Pre-req: LAN segments, configured above for Data Exchange)
    suite.addTest(TestGraphiantPlaybooks('test_configure_global_lan_segments'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_create_local_extranet_policies'))
    suite.addTest(TestGraphiantPlaybooks('test_get_local_extranet_policies_summary'))
    suite.addTest(TestGraphiantPlaybooks('test_update_local_extranet_policies'))
    suite.addTest(TestGraphiantPlaybooks('test_update_local_extranet_policies_restore'))
    suite.addTest(TestGraphiantPlaybooks('test_delete_local_extranet_policies'))

    # Public VIF (gateway "local data exchange") Tests
    # Failure is expected unless the gateway devices referenced in
    # sample_public_vif_services.yaml (gatewayBgpNeighbors/natPrefixStrategy) already have the
    # Public VIF gateway service enabled, are already configured on the producer 'lanSegment',
    # and their referenced localInterface is already configured on that same LAN segment.
    # suite.addTest(TestGraphiantPlaybooks('test_create_public_vif_services'))
    suite.addTest(TestGraphiantPlaybooks('test_get_public_vif_services_summary'))
    # suite.addTest(TestGraphiantPlaybooks('test_get_public_vif_service_details'))
    # suite.addTest(TestGraphiantPlaybooks('test_update_public_vif_services'))
    # suite.addTest(TestGraphiantPlaybooks('test_update_public_vif_services_restore'))
    suite.addTest(TestGraphiantPlaybooks('test_delete_public_vif_services'))

    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_global_config_graphiant_filters'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_global_config_prefix_lists'))

    # Static Routes Management Tests
    suite.addTest(TestGraphiantPlaybooks('test_configure_global_lan_segments'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_vpn_profiles'))
    suite.addTest(TestGraphiantPlaybooks('test_create_site_to_site_vpn'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_static_routes'))  # Pre-req: LAN segments, interfaces, VPNs
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_static_routes'))
    suite.addTest(TestGraphiantPlaybooks('test_delete_site_to_site_vpn'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_vpn_profiles'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_global_lan_segments'))

    # Device-level NTP Management Tests
    suite.addTest(TestGraphiantPlaybooks('test_configure_device_ntp'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_device_ntp'))

    # Device-level traffic policy tests (attach/detach segments before ruleset deconfigure).
    # Prereq: prefix/port lists and edge services (DPI applications).
    suite.addTest(TestGraphiantPlaybooks('test_configure_global_lan_segments'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_vpn_profiles'))
    suite.addTest(TestGraphiantPlaybooks('test_create_site_to_site_vpn'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_prefix_and_port_list'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_edge_services'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_device_traffic_policy'))
    suite.addTest(TestGraphiantPlaybooks('test_attach_traffic_policy_lan_segments'))
    suite.addTest(TestGraphiantPlaybooks('test_detach_traffic_policy_lan_segments'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_device_traffic_policy'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_edge_services'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_prefix_and_port_list'))
    suite.addTest(TestGraphiantPlaybooks('test_delete_site_to_site_vpn'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_vpn_profiles'))

    # Device Security Policy Management Tests
    suite.addTest(TestGraphiantPlaybooks('test_configure_prefix_and_port_list'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_edge_services'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_device_security_policy'))
    suite.addTest(TestGraphiantPlaybooks('test_attach_device_security_policy_zone_pairs'))
    suite.addTest(TestGraphiantPlaybooks('test_detach_device_security_policy_zone_pairs'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_device_security_policy'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_edge_services'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_prefix_and_port_list'))

    # Device NAT Policy Management Tests
    suite.addTest(TestGraphiantPlaybooks('test_configure_device_nat_policy'))
    suite.addTest(TestGraphiantPlaybooks('test_attach_nat_policy_lan_segments'))
    suite.addTest(TestGraphiantPlaybooks('test_detach_nat_policy_lan_segments'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_device_nat_policy'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_device_nat_policy_module_params'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_device_nat_policy_module_params_override'))
    suite.addTest(TestGraphiantPlaybooks('test_attach_nat_policy_lan_segments'))
    suite.addTest(TestGraphiantPlaybooks('test_detach_nat_policy_lan_segments'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_device_nat_policy_module_params'))

    # Gateway Services Management Tests (cloudGateway + connectivity)
    # Pre-req: region and lan-1-test LAN segment referenced by the sample config exist
    # suite.addTest(TestGraphiantPlaybooks('test_create_gateway_services'))
    # suite.addTest(TestGraphiantPlaybooks('test_force_update_gateway_services'))
    suite.addTest(TestGraphiantPlaybooks('test_delete_gateway_services'))

    # OSPFv2 Management Tests
    # Pre-req: LAN segments referenced by OSPF
    suite.addTest(TestGraphiantPlaybooks('test_configure_global_lan_segments'))
    # Pre-req: creates lan-1-test/lan-7-test etc.
    suite.addTest(TestGraphiantPlaybooks('test_configure_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_ospfv2'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_ospfv2'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_global_lan_segments'))

    '''
    # Traffic is needed in order to configure.
    # Data Assurance & Content-Filter (protection) Policy Tests
    # Pre-req: site list referenced by assurance-policy-1 (siteListName) and flex-algos used
    # in the sample must exist in the target enterprise.
    suite.addTest(TestGraphiantPlaybooks('test_configure_data_assurance'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_data_assurance'))
    # Inline module-parameter path (policies passed directly instead of / on top of a config file)
    suite.addTest(TestGraphiantPlaybooks('test_configure_data_assurance_inline'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_data_assurance_file_with_inline_override'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_data_assurance_inline'))
    '''

    # To deconfigure all interfaces
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_interfaces'))

    # Device Configuration Management Tests
    suite.addTest(TestGraphiantPlaybooks('test_show_validated_payload_for_device_config'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_device_config'))

    '''
    # Backbone (Core) Configuration Management Tests
    suite.addTest(TestGraphiantPlaybooks('test_configure_backbone'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_backbone'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_backbone_core_to_core_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_backbone_core_to_core_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_backbone_core_to_core_tunnels'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_backbone_core_to_core_tunnels'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_backbone_wan_circuits'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_backbone_wan_circuits'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_backbone_direct_peer_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_backbone_direct_peer_interfaces'))
    suite.addTest(TestGraphiantPlaybooks('test_configure_backbone_syslog_targets'))
    suite.addTest(TestGraphiantPlaybooks('test_deconfigure_backbone_syslog_targets'))
    '''

    # Device Lifecycle Tests (graphiant_device_lifecycle): schedule_upgrade/rollback
    # SLOW: wait for completion is set to true by default
    suite.addTest(TestGraphiantPlaybooks('test_schedule_upgrade'))
    suite.addTest(TestGraphiantPlaybooks('test_schedule_upgrade_module_params'))
    suite.addTest(TestGraphiantPlaybooks('test_rollback'))  # Pre-req: schedule_upgrade, for lastRunningVersion
    suite.addTest(TestGraphiantPlaybooks('test_rollback_module_params'))  # Pre-req: schedule_upgrade_module_params

    unittest.TextTestRunner(verbosity=2).run(suite)
