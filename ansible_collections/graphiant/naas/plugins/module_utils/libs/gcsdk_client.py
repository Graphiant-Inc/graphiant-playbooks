import json
import time
from types import SimpleNamespace
from typing import Optional, Tuple, Type


def _gcsdk_exception_types() -> Tuple[
    Type[Exception],
    Type[Exception],
    Type[Exception],
    Type[Exception],
    Type[Exception],
    Type[Exception],
]:
    """Load SDK exception classes without reassigning imported class names in try/except (mypy)."""
    try:
        from graphiant_sdk.exceptions import (
            ApiException,
            BadRequestException,
            ForbiddenException,
            NotFoundException,
            ServiceException,
            UnauthorizedException,
        )

        return (
            ApiException,
            BadRequestException,
            UnauthorizedException,
            ForbiddenException,
            NotFoundException,
            ServiceException,
        )
    except ImportError:
        return (
            type("ApiException", (Exception,), {}),
            type("BadRequestException", (Exception,), {}),
            type("UnauthorizedException", (Exception,), {}),
            type("ForbiddenException", (Exception,), {}),
            type("NotFoundException", (Exception,), {}),
            type("ServiceException", (Exception,), {}),
        )


try:
    import graphiant_sdk

    HAS_GRAPHIANT_SDK = True
except ImportError:
    HAS_GRAPHIANT_SDK = False

(
    ApiException,
    BadRequestException,
    UnauthorizedException,
    ForbiddenException,
    NotFoundException,
    ServiceException,
) = _gcsdk_exception_types()


def _pydantic_validation_error_type() -> Type[Exception]:
    try:
        from pydantic import ValidationError

        return ValidationError
    except ImportError:
        return type("PydanticValidationError", (Exception,), {})


PydanticValidationError = _pydantic_validation_error_type()

# Required dependencies - checked when class is instantiated
# Don't raise at module level to allow import test to pass

from .logger import setup_logger  # noqa: E402
from .poller import poller  # noqa: E402
from .exceptions import APIError, ValidationError  # noqa: E402
from .device_config_common import format_config_payload_for_log  # noqa: E402

LOG = setup_logger()

# Required dependencies - checked when methods are called
# Don't raise at module level to allow import test to pass


def _normalize_raw_access_token(value):
    """Return the token string without a ``Bearer `` prefix, or None if unset/empty."""
    if value is None:
        return None
    t = str(value).strip()
    if not t:
        return None
    if t.lower().startswith("bearer "):
        t = t[7:].strip()
    return t or None


def _api_error_title(exc: Exception) -> str:
    """
    Condense an SDK ``ApiException`` into ``"<status> <reason>: <displayError>"`` instead of its
    own ``str()``, which dumps the full response (headers included) — notably ``Set-Cookie``
    session tokens, which must never land in a log line or a playbook's failure output.
    """
    title = f"{getattr(exc, 'status', None)} {getattr(exc, 'reason', None)}".strip()
    detail = None
    body = getattr(exc, "body", None)
    if body:
        try:
            parsed = json.loads(body)
            detail = parsed.get("displayError") or parsed.get("detailedError")
        except (ValueError, TypeError, AttributeError):
            detail = None
    return f"{title}: {detail}" if detail else title or str(exc)


class GraphiantPortalClient:
    def __init__(
        self, base_url=None, username=None, password=None, access_token=None, check_mode=False, api_key=None
    ):
        if not HAS_GRAPHIANT_SDK:
            raise ImportError("graphiant-sdk is required for this module. Install it with: pip install graphiant-sdk")
        self.config = graphiant_sdk.Configuration(host=base_url, username=username, password=password)
        self.api_client = graphiant_sdk.ApiClient(self.config)
        self.api = graphiant_sdk.DefaultApi(self.api_client)
        self.bearer_token = None
        self.enterprise_info = None
        self.check_mode = check_mode
        self._access_token = access_token
        self._api_key = api_key

    def _has_password_credentials(self):
        u = self.config.username
        p = self.config.password
        return bool(u is not None and str(u).strip()) and p is not None and str(p) != ""

    @staticmethod
    def _enterprise_session_ok(info):
        return bool(info and info.get("enterprise_id") is not None)

    def _use_api_key(self, api_key):
        """
        Send ``api_key`` in the ``X-API-Key`` header on every request, or stop sending it when
        ``api_key`` is None. The key is set as a raw default header on the SDK's ApiClient, so
        this works with any released graphiant-sdk. In API key mode ``bearer_token`` is an empty
        string, so every call passes ``authorization=""``; the API ignores the empty header.
        """
        headers = self.api_client.default_headers
        for name in [n for n in headers if n.lower() == "x-api-key"]:
            del headers[name]
        if api_key:
            headers["X-API-Key"] = api_key

    def _session_established(self, credential):
        """Validate the current credential by loading enterprise info; log the outcome."""
        self.enterprise_info = self.get_enterprise_info()
        if self._enterprise_session_ok(self.enterprise_info):
            LOG.info("Graphiant portal session established using %s", credential)
            LOG.info("GraphiantPortalClient Enterprise info: %s", self.enterprise_info)
            return True
        LOG.warning(
            "Could not establish a portal session with the %s; trying the next credential if provided",
            credential,
        )
        self.enterprise_info = None
        return False

    def set_bearer_token(self):
        """
        Establish a portal session. Credentials are tried in this order, each only when supplied:

        1. a long-lived API key (GRAPHIANT_API_KEY), sent in the ``X-API-Key`` header (default)
        2. a pre-provisioned access token (SSO / ``graphiant login`` / GRAPHIANT_ACCESS_TOKEN)
        3. username/password login

        A credential that is rejected (invalid, expired or revoked) falls back to the next one.
        """
        # Credentials the API rejected: (short name, name with its sources) for error messages.
        rejected = []

        api_key = _normalize_raw_access_token(self._api_key)
        if api_key:
            self._use_api_key(api_key)
            self.bearer_token = ""
            if self._session_established("API key (GRAPHIANT_API_KEY / api_key)"):
                return
            rejected.append(("API key", "API key (GRAPHIANT_API_KEY / api_key)"))
            self._use_api_key(None)
            self.bearer_token = None

        raw = _normalize_raw_access_token(self._access_token)
        if raw:
            self.bearer_token = f"Bearer {raw}"
            if self._session_established("access token (e.g. graphiant login / GRAPHIANT_ACCESS_TOKEN)"):
                return
            rejected.append(("Access token", "Access token (GRAPHIANT_ACCESS_TOKEN / access_token)"))
            self.bearer_token = None

        if not self._has_password_credentials():
            if rejected:
                short_names = " and ".join(entry[0] for entry in rejected)
                verb = "were" if len(rejected) > 1 else "was"
                raise APIError(
                    f"{short_names} {verb} invalid or expired, and username/password were not "
                    "provided for fallback login."
                )
            raise APIError(
                "Authentication requires GRAPHIANT_API_KEY or module option api_key, "
                "GRAPHIANT_ACCESS_TOKEN (e.g. run graphiant login and source ~/.graphiant/env.sh) "
                "or module option access_token, or username and password."
            )
        try:
            self._login_with_password()
        except APIError as err:
            if rejected:
                long_names = " and ".join(entry[1] for entry in rejected)
                verb = "were" if len(rejected) > 1 else "was"
                raise APIError(
                    f"{long_names} {verb} not accepted by the "
                    "API, then username/password login also failed. "
                    f"Login error: {err}"
                ) from err
            raise

    def _login_with_password(self):
        v1_auth_login_post_request = graphiant_sdk.V1AuthLoginPostRequest(
            username=self.config.username, password=self.config.password
        )
        v1_auth_login_post_response = None
        try:
            v1_auth_login_post_response = self.api.v1_auth_login_post(
                v1_auth_login_post_request=v1_auth_login_post_request
            )
        except BadRequestException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/auth/login"
            self._log_api_error(
                method_name="v1_auth_login_post",
                api_url=api_url,
                # request_body=v1_auth_login_post_request.to_dict(),
                exception=e,
            )
            raise APIError(
                f"v1_auth_login_post: Got BadRequestException. " f"Please verify payload is correct. {e.body}"
            )

        except (UnauthorizedException, ServiceException) as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/auth/login"
            self._log_api_error(method_name="v1_auth_login_post", api_url=api_url, exception=e)
            raise APIError(
                f"v1_auth_login_post: Got {type(e).__name__}. " f"Please verify credentials are correct. {e.body}"
            )

        if not v1_auth_login_post_response.token:
            raise APIError("bearer_token is not retrieved")
        # Security: Do not log the actual bearer token to prevent credential exposure
        LOG.debug("GraphiantPortalClient Bearer token retrieved successfully")
        LOG.info("Graphiant Portal Bearer token retrieved successfully !!! ")
        self.bearer_token = f"Bearer {v1_auth_login_post_response.token}"
        # Get and log enterprise information
        self.enterprise_info = self.get_enterprise_info()
        LOG.info("GraphiantPortalClient Enterprise info: %s", self.enterprise_info)

    def get_enterprise_info(self):
        """
        Get enterprise information for the authenticated user.

        Returns:
            dict: Enterprise information including name and ID, or None if failed
        """
        try:
            # First get the current user's enterprise ID
            current_enterprise_id = None
            try:
                user_response = self.api.v1_auth_user_get(authorization=self.bearer_token)
                if user_response and hasattr(user_response, "enterprise_id"):
                    current_enterprise_id = user_response.enterprise_id
            except Exception as e:
                # Check if it's a Pydantic validation error (enum mismatch)
                error_str = str(e)
                is_validation_error = (
                    isinstance(e, PydanticValidationError)
                    or "validation error" in error_str.lower()
                    or "must be one of enum values" in error_str
                )
                if is_validation_error:
                    # Try to get raw response data to bypass validation
                    try:
                        # Use without_preload_content to get raw response data
                        raw_response = self.api.v1_auth_user_get_without_preload_content(
                            authorization=self.bearer_token
                        )
                        # Parse JSON manually to extract enterprise_id
                        response_data = json.loads(raw_response.data.decode("utf-8"))
                        current_enterprise_id = response_data.get("enterpriseId")
                        if current_enterprise_id:
                            LOG.info(
                                "get_enterprise_info: Successfully extracted enterprise_id from raw response: %s",
                                current_enterprise_id,
                            )
                        else:
                            LOG.warning("get_enterprise_info: Could not extract enterprise_id from raw response")
                            return None
                    except Exception as raw_error:
                        LOG.error("get_enterprise_info: Failed to get raw response: %s", raw_error)
                        return None
                else:
                    # Re-raise if it's not a validation error we can handle
                    raise

            if not current_enterprise_id:
                LOG.warning("get_enterprise_info: Could not get enterprise ID from user info")
                return None

            # Now get all enterprises to find the one matching the current user's enterprise ID.
            # The credential is already valid at this point, so a failure here only loses the
            # company name (e.g. an API key whose groups cannot read /v1/enterprises).
            try:
                enterprises_response = self.api.v1_enterprises_get(authorization=self.bearer_token)
            except ApiException as e:
                LOG.warning(
                    "get_enterprise_info: could not read enterprise name (%s); continuing with ID %s",
                    _api_error_title(e),
                    current_enterprise_id,
                )
                return {"enterprise_id": current_enterprise_id, "company_name": None}
            if (
                enterprises_response
                and hasattr(enterprises_response, "enterprises")
                and enterprises_response.enterprises
            ):
                for enterprise in enterprises_response.enterprises:
                    if getattr(enterprise, "enterprise_id", None) == current_enterprise_id:
                        enterprise_name = getattr(enterprise, "company_name", None)
                        LOG.info("Connected to enterprise: '%s' (ID: %s)", enterprise_name, current_enterprise_id)
                        return {"enterprise_id": current_enterprise_id, "company_name": enterprise_name}

            # If we couldn't find the enterprise details, return just the ID
            return {"enterprise_id": current_enterprise_id, "company_name": None}

        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/auth/user"
            self._log_api_error(method_name="get_enterprise_info", api_url=api_url, exception=e)
            return None
        except Exception as e:
            LOG.error("get_enterprise_info: Unexpected error: %s", e)
            return None

    def _log_api_error(
        self,
        method_name: str,
        api_url: str,
        path_params: Optional[dict] = None,
        query_params: Optional[dict] = None,
        request_body: Optional[dict] = None,
        exception: Optional[Exception] = None,
    ) -> None:
        """
        Helper method to log API errors with comprehensive parameter information.

        Args:
            method_name (str): Name of the API method
            api_url (str): Full API URL
            path_params (dict): Path parameters
            query_params (dict): Query parameters
            request_body (dict): Request body for POST/PUT requests
            exception (Exception): The exception that occurred
        """
        LOG.error("%s: API Error - URL: %s", method_name, api_url)

        if path_params:
            LOG.error("%s: Path Parameters - %s", method_name, path_params)

        if query_params:
            query_string = "&".join([f"{k}={v}" for k, v in query_params.items()])
            LOG.error("%s: Query Parameters - %s", method_name, query_string)
        else:
            LOG.error("%s: Query Parameters - None", method_name)

        if request_body:
            LOG.error("%s: Request Body - %s", method_name, request_body)

        if exception:
            LOG.error("%s: Got Exception: %s", method_name, exception)

    @staticmethod
    def _raise_for_raw_status(response_data) -> None:
        """
        Raise ApiException if a raw ``api_client.call_api()`` response was not 2xx.

        Unlike the SDK's typed generated methods (e.g. ``v1_extranets_b2b_peering_producer_post``),
        the raw ``param_serialize()``/``call_api()`` pattern used for endpoints not yet bound in
        the SDK does *not* raise for HTTP error status codes on its own — ``call_api()`` returns
        whatever the server sent, success or not (confirmed: ``RESTClientObject.request()`` only
        raises for network-level failures, never based on ``response.status``). Every raw call
        site must call this right after ``response_data.read()`` and before treating the body as
        a success, or an error response (e.g. HTTP 500 with a JSON error body) gets parsed and
        returned as if it were the expected payload.

        Args:
            response_data: The RESTResponse returned by api_client.call_api(), already .read().

        Raises:
            ApiException: if response_data.status is not in the 2xx range. Constructed from the
                response itself so str(e) includes the same "HTTP response body: ..." detail the
                typed SDK methods already surface for errors.
        """
        status = getattr(response_data, "status", None)
        if status is not None and not 200 <= status < 300:
            # ApiException is resolved dynamically in _gcsdk_exception_types() above and typed
            # as the widened Type[Exception] there (to cover the no-SDK-installed fallback), so
            # mypy checks this call against plain Exception's signature rather than the real
            # graphiant_sdk.exceptions.ApiException, which does accept http_resp=.
            raise ApiException(http_resp=response_data)  # type: ignore[call-arg]

    def get_all_enterprises(self):
        """
        Get all enterprises on GCS.

        Returns:
            list: A list of enterprise information if successful, otherwise an empty list.
        """
        enterprises = self.api.v1_enterprises_get(authorization=self.bearer_token)
        LOG.debug("get_all_enterprises : %s", enterprises)
        return enterprises

    def get_edges_summary(self, device_id=None):
        """
        Get all edges summary from GCS.

        Args:
            device_id (int, optional): The device ID to filter edges.
            If not provided, returns all edges.

        Returns:
            list or dict: A list of all edges info if no device_id is provided,
            or a single edge's information if a device_id is provided.
        """
        response = self.api.v1_edges_summary_get(authorization=self.bearer_token)
        edges_summary = response.edges_summary or []
        if device_id:
            for edge_info in edges_summary:
                if edge_info.device_id == device_id:
                    return edge_info
        return edges_summary

    def get_device_id(self, device_name):
        """
        Retrieve the device ID based on exact device name match.

        Args:
            device_name (str): Exact device name to search for

        Returns:
            int or None: The device ID if exact match found, None otherwise
        """
        output = self.get_edges_summary()
        for device_info in output:
            if device_info.hostname == device_name:
                LOG.debug("get_device_id: Found exact match for '%s' -> %s", device_name, device_info.device_id)
                return device_info.device_id

        LOG.debug("get_device_id: No exact match found for '%s'", device_name)
        return None

    def get_enterprise_id(self):
        """
        Retrieve the enterprise ID from the first available device in the edges summary.

        Returns:
            str or None: The enterprise ID, or None if no devices are found.
        """
        output = self.get_edges_summary()
        if not output:
            return None
        device_info = output[0]
        LOG.debug("get_enterprise_id : %s", device_info.enterprise_id)
        return device_info.enterprise_id

    def get_edges_summary_filter(self, role="gateway", region="us-central-1 (Chicago)", status="active"):
        """
        Get edges summary filtered by role, region, and status.
        """
        response = self.api.v1_edges_summary_get(authorization=self.bearer_token)
        edges_summary = []
        LOG.info(
            "get_edges_summary_filter: Getting edges summary for role: %s, region: %s, status: %s", role, region, status
        )
        for edge_info in response.edges_summary:
            if edge_info.role == role and edge_info.status == status:
                if hasattr(edge_info, "override_region") and edge_info.override_region == region:
                    edges_summary.append(edge_info)
                elif edge_info.region == region:
                    edges_summary.append(edge_info)
                else:
                    continue
        if len(edges_summary) > 0:
            LOG.info(
                "get_edges_summary_filter: Found %s edges summary for role: %s, region: %s, status: %s",
                len(edges_summary),
                role,
                region,
                status,
            )
            return edges_summary
        else:
            LOG.warning(
                "get_edges_summary_filter: No edges summary found for role: %s, region: %s, status: %s",
                role,
                region,
                status,
            )
            return None

    @poller(timeout=180, wait=15)
    def verify_device_portal_status(self, device_id: int, device_name: Optional[str] = None):
        """
        Verifies device portal sync Ready status (InSync) and
         also verifies device connections to tunnel terminators status.

        ``device_name``, when given, is folded into the raised message — which ``@poller``'s
        retry log echoes verbatim on every attempt — so concurrent polls can be told apart by
        hostname, not just device ID. Optional; callers with no name handy simply omit it.
        """
        label = f"{device_id} ({device_name})" if device_name else str(device_id)
        edge_summary = self.get_edges_summary(device_id=device_id)
        if edge_summary.portal_status == "Ready":
            if edge_summary.tt_conn_count and edge_summary.tt_conn_count >= 2:
                return
            else:
                # No separate LOG.info here — @poller's own retry log already surfaces this
                # exception's message, so a duplicate line here would just repeat it.
                raise APIError(
                    f"verify_device_portal_status: {label} tunnel terminitor conn count: "
                    f"{edge_summary.tt_conn_count} Expected: tt_conn_count>=2"
                )

        else:
            raise APIError(
                f"verify_device_portal_status: {label} Portal Status: " f"{edge_summary.portal_status} Expected: Ready"
            )

    def put_device_config(self, device_id: int, core=None, edge=None):
        """
        Put Devices Config on GCS for Core or Edge

        Args:
            device_id (int): The device ID to push the config.
            core (dict, V1DevicesDeviceIdConfigPutRequestCore, optional): Core configuration data.
            edge (dict, V1DevicesDeviceIdConfigPutRequestEdge, optional): Edge configuration data.

        Returns:
            response (V1DevicesDeviceIdConfigPutResponse):
            The response from the API call to push the device config.

        Raises:
            AssertionError: If the device portal status is not 'Ready' after retries
            ApiException/AssertionError: If there is an API exception during the
            config push after retries
        """
        device_config_put_request = graphiant_sdk.V1DevicesDeviceIdConfigPutRequest(core=core, edge=edge)
        if getattr(self, "check_mode", False):
            LOG.info(
                "[check_mode] put_device_config would push config for device_id=%s: %s",
                device_id,
                format_config_payload_for_log(device_config_put_request.to_dict()),
            )
            return None
        try:
            # Verify device portal status and connection status.
            self.verify_device_portal_status(device_id=device_id)
            LOG.info(
                "put_device_config : config to be pushed for %s: \n%s",
                device_id,
                format_config_payload_for_log(device_config_put_request.to_dict()),
            )
            response = self.api.v1_devices_device_id_config_put(
                authorization=self.bearer_token,
                device_id=device_id,
                v1_devices_device_id_config_put_request=device_config_put_request,
            )
            # Verify device portal status and connection status.
            self.verify_device_portal_status(device_id=device_id)
            return response
        except ForbiddenException as e:
            LOG.error("put_device_config: Got ForbiddenException while config push %s", e)
            raise APIError(
                f"put_device_config : Retrying, Got ForbiddenException "
                f"while config push to {device_id}. "
                f"User {self.config.username} does not have permissions "
                f"to perform the requested operation "
                f"(v1_devices_device_id_config_put)."
            )
        except ApiException as e:
            LOG.warning("put_device_config : Exception while config push %s", e)
            raise APIError(
                f"put_device_config : Retrying, Exception while config push to {device_id}. " f"Exception: {e}"
            )

    def put_device_config_raw(self, device_id: int, payload: dict):
        """
        Put Devices Config on GCS using raw payload dictionary.

        This method accepts a raw payload dictionary that conforms to the
        /v1/devices/{device_id}/config API schema. It is designed for use cases
        where users want to provide the complete configuration payload directly.

        Args:
            device_id (int): The device ID to push the config.
            payload (dict): Raw configuration payload containing edge/core config.
                           Must conform to V1DevicesDeviceIdConfigPutRequest schema.

        Returns:
            response (V1DevicesDeviceIdConfigPutResponse):
            The response from the API call to push the device config.

        Raises:
            AssertionError: If the device portal status is not 'Ready' after retries
            ApiException/AssertionError: If there is an API exception during the
            config push after retries
        """
        # Extract edge and core from payload
        edge = payload.get("edge")
        core = payload.get("core")

        device_config_put_request = graphiant_sdk.V1DevicesDeviceIdConfigPutRequest(core=core, edge=edge)

        # Add optional fields if present in payload
        if "description" in payload:
            device_config_put_request.description = payload["description"]
        if "configurationMetadata" in payload:
            device_config_put_request.configuration_metadata = payload["configurationMetadata"]

        if getattr(self, "check_mode", False):
            LOG.info(
                "[check_mode] put_device_config_raw would push config for device_id=%s: %s",
                device_id,
                format_config_payload_for_log(device_config_put_request.to_dict()),
            )
            return None
        try:
            # Verify device portal status and connection status.
            self.verify_device_portal_status(device_id=device_id)
            LOG.info(
                "put_device_config_raw : config to be pushed for %s: \n%s",
                device_id,
                format_config_payload_for_log(device_config_put_request.to_dict()),
            )
            response = self.api.v1_devices_device_id_config_put(
                authorization=self.bearer_token,
                device_id=device_id,
                v1_devices_device_id_config_put_request=device_config_put_request,
            )
            # Verify device portal status and connection status.
            self.verify_device_portal_status(device_id=device_id)
            return response
        except ForbiddenException as e:
            LOG.error("put_device_config_raw: Got ForbiddenException while config push %s", e)
            raise AssertionError(
                f"put_device_config_raw : Retrying, Got ForbiddenException "
                f"while config push to {device_id}. "
                f"User {self.config.username} does not have permissions "
                f"to perform the requested operation "
                f"(v1_devices_device_id_config_put)."
            )
        except ApiException as e:
            LOG.warning("put_device_config_raw : Exception while config push %s", e)
            raise AssertionError(
                f"put_device_config_raw : Retrying, Exception while config push to {device_id}. " f"Exception: {e}"
            )

    def show_validated_payload(self, device_id: int, payload: dict):
        """
        Show validated device configuration payload using SDK models (dry-run mode).

        This method validates the payload structure by constructing the SDK request
        object and verifies the payload structure using SDK models without pushing the configuration.
        This returns the validated payload.

        Args:
            device_id (int): The device ID to validate the config for.
            payload (dict): Raw configuration payload containing edge/core config.
                           Must conform to V1DevicesDeviceIdConfigPutRequest schema.

        Returns:
            dict: Validation result containing the constructed request payload.

        Raises:
            Exception: If payload structure validation fails
        """
        # Extract edge and core from payload
        edge = payload.get("edge")
        core = payload.get("core")

        try:
            device_config_put_request = graphiant_sdk.V1DevicesDeviceIdConfigPutRequest(core=core, edge=edge)

            # Add optional fields if present in payload
            if "description" in payload:
                device_config_put_request.description = payload["description"]
            if "configurationMetadata" in payload:
                device_config_put_request.configuration_metadata = payload["configurationMetadata"]

            # Convert to dict to validate structure
            validated_payload_dict = device_config_put_request.to_dict()
        except Exception as sdk_e:
            raise ValidationError(
                f"show_validated_payload: Payload failed SDK schema validation for device_id={device_id}: {sdk_e}"
            ) from sdk_e

        LOG.info(
            "show_validated_payload : validated config for %s: \n%s",
            device_id,
            format_config_payload_for_log(validated_payload_dict),
        )

        LOG.info("show_validated_payload: Successfully showed validated payload for %s", device_id)
        return validated_payload_dict

    def post_devices_bringup(self, device_ids):
        """
        Post Devices Bringup On GCS

        Args:
            device_ids (list): List of device IDs to bring up.

        Returns:
            response: The response from the API call to bring up the devices.
        """
        data = {"deviceIds": device_ids}
        LOG.debug("post_devices_bringup : %s", data)
        response = self.api.v1_devices_bringup_post(
            authorization=self.bearer_token, v1_devices_bringup_post_request=data
        )
        return response

    def put_devices_bringup(self, device_ids, status):
        """
        Update the bringup status of the devices specified by their device IDs.

        Args:
            device_ids (list): A list of device IDs whose status needs to be updated.
            status (str): The desired status to be set for the devices:
                        - 'allowed', 'active', 'activate', 'activated' → 'Allowed'
                        - 'denied', 'deactivate', 'deactivated' → 'Denied'
                        - 'removed', 'decommission', 'decommissioned' → 'Removed'
                        - 'pending', 'staging', 'stage', 'staged' → 'Pending'
                        - 'maintenance' → 'Maintenance'

        Returns:
            bool: True if the status update was successful (or in check_mode).

        Raises:
            APIError: if the API call fails, with the underlying exception's detail included.
        """
        data = {"deviceIds": device_ids, "status": ""}
        data["status"] = status
        if status.lower() in ["allowed", "active", "activate", "activated"]:
            data["status"] = "Allowed"
        if status.lower() in ["denied", "deactivate", "deactivated"]:
            data["status"] = "Denied"
        if status.lower() in ["removed", "decommission", "decommissioned"]:
            data["status"] = "Removed"
        if status.lower() in ["pending", "staging", "stage", "staged"]:
            data["status"] = "Pending"
        if status.lower() == "maintenance":
            data["status"] = "Maintenance"
        if getattr(self, "check_mode", False):
            LOG.info("[check_mode] put_devices_bringup would set: %s", data)
            return True
        try:
            LOG.debug("put_devices_bringup : %s", data)
            self.api.v1_devices_bringup_put(authorization=self.bearer_token, v1_devices_bringup_put_request=data)
            time.sleep(15)
            return True
        except ApiException as e:
            title = _api_error_title(e)
            LOG.error("put_devices_bringup : %s failed for %s", title, data)
            raise APIError(f"put_devices_bringup failed for {data}: {title}") from e

    def get_edges_summary_with_upgrade(self, role=None, device_id=None):
        """
        Get edges summary including upgrade status (``upgradeSummary``) from GCS.

        Args:
            role (str, optional): When given, only edges with this exact ``role`` are returned
                (filtered client-side; the SDK/API has no ``filter[role]`` query param for this
                field). If not provided, edges for all roles are returned.
            device_id (int, optional): When given, returns just that one edge (or ``None`` if not
                found) instead of a list — filtered client-side the same way ``device_id`` is
                filtered in ``get_edges_summary``; the API has no per-device query param for this
                endpoint either, so every call still fetches the full enterprise edge list.

        Returns:
            list: Edge summary objects, each with an ``upgrade_summary`` attribute populated —
            unless ``device_id`` is given, in which case a single edge summary object (or
            ``None``) is returned instead.
        """
        response = self.api.v1_edges_summary_get(authorization=self.bearer_token, upgrade_summary=True)
        edges_summary = response.edges_summary or []
        if role:
            edges_summary = [edge_info for edge_info in edges_summary if edge_info.role == role]
        if device_id is not None:
            return next((edge_info for edge_info in edges_summary if edge_info.device_id == device_id), None)
        return edges_summary

    # schedule.state values observed on the live portal for an InstallActivate/Activate
    # schedule, in rough order: Idle -> ScheduledDownload -> Downloading -> Installing ->
    # ScheduledActivation -> InMaintenance -> Activating -> {Success, Failed}. Only the last two
    # are terminal; everything else (including any future/unlisted intermediate state) means
    # "still in progress" — deliberately not enumerated so an unrecognized new state name from
    # the API doesn't get misread as terminal. Public (no leading underscore): also consulted by
    # DeviceLifecycleManager before submitting a new schedule, to avoid racing a prior one that
    # hasn't finished yet (see its own-schedule-already-in-progress guard).
    UPGRADE_SCHEDULE_TERMINAL_STATES = frozenset({"Success", "Failed"})

    def poll_upgrade_schedule_completion_batch(self, device_ids, timeout=900, wait=20):
        """
        Poll ``GET /v1/edges-summary`` (``upgradeSummary=true``) for every device in
        ``device_ids`` until each one's ``upgradeSummary.schedule.state`` reaches a terminal
        value (``Success``/``Failed``) or ``timeout`` seconds elapse — download+install can take
        minutes, so this is a longer, more patient poll than ``verify_device_portal_status``.

        One shared ``GET`` per round covers every device at once (the endpoint already returns
        the full enterprise edge list regardless of how many devices you actually care about),
        instead of each device polling independently and redundantly re-fetching the same full
        list on its own schedule — device count no longer multiplies the number of API calls,
        just the per-round response size. A device that reaches a terminal state is removed from
        the next round's check (no point re-polling it), and the whole loop exits as soon as
        every device is done, without waiting out the rest of the timeout.

        Unlike ``verify_device_portal_status`` (``@poller``-decorated, which only ever waits for
        one terminal condition and keeps retrying on any failure until it does), this needs a
        three-way outcome per device — reached Success, reached Failed, or timed out mid-progress
        — so it's a plain loop rather than reusing that decorator: a poller built to "retry until
        no exception" has no clean way to stop early the moment a definitively terminal Failed is
        seen, short of waiting out the rest of the timeout regardless.

        Returns:
            dict: ``{device_id: (state, failure_reason)}`` for every device in ``device_ids``.
            ``state`` is ``"Success"``, ``"Failed"``, or ``None`` if the timeout was reached
            without a terminal state (still in progress). ``failure_reason`` is only ever set
            when ``state == "Failed"``.
        """
        start = time.time()
        pending = set(device_ids)
        outcomes = {}
        attempt = 0
        while pending:
            attempt += 1
            edges = self.get_edges_summary_with_upgrade()
            by_device_id = {edge.device_id: edge for edge in edges}
            states = {}
            for device_id in list(pending):
                edge = by_device_id.get(device_id)
                schedule = getattr(getattr(edge, "upgrade_summary", None), "schedule", None) if edge else None
                state = getattr(schedule, "state", None)
                states[device_id] = state
                if state in self.UPGRADE_SCHEDULE_TERMINAL_STATES:
                    outcomes[device_id] = (
                        state,
                        getattr(schedule, "failure_reason", None) if state == "Failed" else None,
                    )
                    pending.discard(device_id)

            remaining = timeout - (time.time() - start)
            LOG.info(
                "poll_upgrade_schedule_completion_batch(): round %s, time remaining %.2fs, pending=%s, states=%s",
                attempt,
                max(remaining, 0.0),
                len(pending),
                states,
            )
            if not pending or remaining <= 0:
                break
            time.sleep(min(wait, remaining))

        for device_id in pending:
            outcomes[device_id] = (None, None)
        return outcomes

    def get_software_releases_summary(self):
        """
        Get the catalog of named software releases (Stable/Recommended/Latest/etc.) from GCS.

        Returns:
            list: Summary objects, each with ``key.version``, ``release``, ``name``, ``release_ts``.
                Used to resolve a device's build version (``swVersion``) to its release channel,
                since a device's own ``upgradeSummary.runningVersion.release`` can be missing for
                older/superseded builds no longer tracked in this catalog.
        """
        response = self.api.v1_software_releases_summary_get(authorization=self.bearer_token)
        return response.summaries or []

    def put_devices_upgrade_schedule(self, device_versions, action, ts=None):
        """
        Schedule a software upgrade (or rollback) for one or more devices.

        Args:
            device_versions (list): List of dicts, one per device:
                ``{"deviceId": <int>, "version": {"release": "Stable"|"Recommended"|"Latest", ...}}``.
            action (str): 'InstallActivate' (download & install), 'Install' (download only),
                or 'Activate' (install a previously downloaded version, or roll back).
            ts (dict, optional): ``{"seconds": <int>, "nanos": <int>}``. Defaults to now.

        Returns:
            bool: True if the schedule request was accepted (or in check_mode).

        Raises:
            APIError: if the API call fails, with the underlying exception's detail included.
        """
        data = {
            "action": action,
            "deviceVersions": device_versions,
            "ts": ts or {"seconds": int(time.time()), "nanos": 0},
        }
        if getattr(self, "check_mode", False):
            LOG.info("[check_mode] put_devices_upgrade_schedule would set: %s", data)
            return True
        try:
            LOG.debug("put_devices_upgrade_schedule : %s", data)
            self.api.v1_devices_upgrade_schedule_put(
                authorization=self.bearer_token, v1_devices_upgrade_schedule_put_request=data
            )
            return True
        except ApiException as e:
            title = _api_error_title(e)
            LOG.error("put_devices_upgrade_schedule : %s failed for %s", title, data)
            raise APIError(f"put_devices_upgrade_schedule failed for {data}: {title}") from e

    def patch_global_config(self, **kwargs):
        """
        Patch the global configuration on the system.

        Args:
            **kwargs: The global configuration parameters to be patched.

        Returns:
            The response from the API

        Raises:
            ApiException: If the API call fails.

        """
        patch_global_config_request = graphiant_sdk.V1GlobalConfigPatchRequest(
            global_prefix_sets=kwargs.get("global_prefix_sets"),
            ipfix_exporters=kwargs.get("ipfix_exporters"),
            ntps=kwargs.get("ntps"),
            prefix_sets=kwargs.get("prefix_sets"),
            routing_policies=kwargs.get("routing_policies"),
            snmps=kwargs.get("snmps"),
            syslog_servers=kwargs.get("syslog_servers"),
            traffic_policies=kwargs.get("traffic_policies"),
            vpn_profiles=kwargs.get("vpn_profiles"),
        )
        if getattr(self, "check_mode", False):
            LOG.info(
                "[check_mode] patch_global_config would push: %s",
                json.dumps(patch_global_config_request.to_dict(), indent=2),
            )
            return None
        try:
            LOG.info(
                "patch_global_config : config to be pushed : \n%s",
                json.dumps(patch_global_config_request.to_dict(), indent=2),
            )
            response = self.api.v1_global_config_patch(
                authorization=self.bearer_token, v1_global_config_patch_request=patch_global_config_request
            )
            return response
        except ForbiddenException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/global/config"
            self._log_api_error(method_name="v1_global_config_patch", api_url=api_url, exception=e)
            error_msg = (
                f"patch_global_config: Got ForbiddenException (403). "
                f"This may indicate insufficient permissions or authentication issues. "
                f"Please verify that your account has the required permissions to modify global configuration. "
                f"Error details: {e.body if hasattr(e, 'body') else str(e)}"
            )
            LOG.error(error_msg)
            raise APIError(error_msg)
        except (NotFoundException, ServiceException) as e:
            LOG.error(
                "patch_global_config: Got Exception while v1_global_config_patch request. "
                "Global object(s) might not exist."
            )
            raise APIError(
                f"patch_global_config : Got Exception {e} while "
                f"v1_global_config_patch request. "
                f"Global object(s) in the request might not exist."
            )
        except ApiException as e:
            LOG.warning("patch_global_config : Exception While Global config patch %s", e)
            raise APIError("patch_global_config : Retrying, Exception while Global config patch")

    def post_global_summary(self, **kwargs):
        """
        Posts global summary configuration to the system.
        Args:
            **kwargs: The global summary configuration parameters to be posted.

        Returns:
            The response from the API

        Raises:
            ApiException: If the API call fails.
        """
        body = graphiant_sdk.V1GlobalSummaryPostRequest(**kwargs)
        try:
            LOG.info("post_global_summary: %s", body.to_dict())
            response = self.api.v1_global_summary_post(
                authorization=self.bearer_token, v1_global_summary_post_request=body
            )
            return response
        except ApiException as e:
            LOG.warning("post_global_summary : Exception While Global config patch %s", e)
            raise APIError("post_global_summary : Retrying, Exception while Global config patch")

    def _get_global_summaries(self, **summary_kwargs):
        """
        Call post_global_summary with the given kwargs and return the list of summary
        dicts. Each summary may include name, id, numAttachedDevices, numPolicies, etc.
        Used to list existing global config objects and check if they are in use.

        Returns:
            list: List of summary dicts (e.g. [{"name": "...", "numAttachedDevices": 1}]),
                  or empty list on failure. Handles both {"summaries": [...]} and legacy
                  response shapes.
        """
        try:
            result = self.post_global_summary(**summary_kwargs)
            data = result.to_dict() if hasattr(result, "to_dict") else result
            if not isinstance(data, dict):
                return []
            raw_list = None
            for key in ("summaries", "Summaries"):
                if key in data and isinstance(data[key], list):
                    raw_list = data[key]
                    break
            if raw_list is None:
                for key, value in data.items():
                    if isinstance(value, list) and value:
                        raw_list = value
                        break
            if not raw_list:
                return []
            # Normalize to list of dicts when possible (SDK may return model objects)
            out = []
            for item in raw_list:
                if isinstance(item, dict):
                    out.append(item)
                elif hasattr(item, "to_dict"):
                    out.append(item.to_dict())
                else:
                    out.append(item)  # keep as-is; is_global_object_in_use handles objects
            return out
        except Exception as e:
            LOG.warning("_get_global_summaries(%s): %s", summary_kwargs, e)
            return []

    def _summary_int(self, summary, *keys):
        """Get first present key from summary (dict or object); keys can be snake_case or camelCase."""
        for k in keys:
            v = summary.get(k) if isinstance(summary, dict) else getattr(summary, k, None)
            if v is not None:
                return int(v)
        return 0

    def is_global_object_in_use(self, summary, check_num_policies: bool = False) -> bool:
        """
        Return True if the global object is in use and cannot be deleted.

        Uses ManaV2GlobalObjectSummary fields: num_attached_devices, num_attached_sites,
        and optionally num_policies (for prefix sets). Accepts dict or SDK model object,
        and both snake_case and camelCase keys.

        Args:
            summary: One summary from get_global_*_summaries() (dict or model).
            check_num_policies: If True, also treat num_policies > 0 as in use (prefix sets).
        """
        num_devices = self._summary_int(
            summary,
            "num_attached_devices",
            "numAttachedDevices",
        )
        if num_devices > 0:
            return True
        num_sites = self._summary_int(
            summary,
            "num_attached_sites",
            "numAttachedSites",
        )
        if num_sites > 0:
            return True
        if check_num_policies:
            num_policies = self._summary_int(
                summary,
                "num_policies",
                "numPolicies",
            )
            if num_policies > 0:
                return True
        return False

    def _get_existing_global_names_from_summary(self, **summary_kwargs):
        """
        Call post_global_summary with the given kwargs and return a set of object names
        from the response. Used to list existing global config objects by type.

        Returns:
            set: Names from the summary response, or empty set on failure.
        """
        summaries = self._get_global_summaries(**summary_kwargs)
        return {s.get("name") for s in summaries if s.get("name")}

    def get_global_routing_policy_summaries(self):
        """Return list of routing policy (BGP filter) summary dicts from the portal."""
        return self._get_global_summaries(routing_policy_type=True)

    def get_global_prefix_set_summaries(self):
        """Return list of prefix set summary dicts from the portal."""
        return self._get_global_summaries(prefix_set_type=True)

    def get_global_snmp_summaries(self):
        """Return list of SNMP object summary dicts from the portal."""
        return self._get_global_summaries(snmp_type=True)

    def get_global_syslog_server_summaries(self):
        """Return list of syslog server summary dicts from the portal."""
        return self._get_global_summaries(syslog_server_type=True)

    def get_global_ipfix_exporter_summaries(self):
        """Return list of IPFIX exporter summary dicts from the portal."""
        return self._get_global_summaries(ipfix_exported_type=True)

    def get_global_ntp_summaries(self):
        """Return list of NTP object summary dicts from the portal."""
        return self._get_global_summaries(ntp_type=True)

    def get_existing_global_routing_policy_names(self):
        """
        Return the set of names of global routing policies (BGP filters) that exist on the portal.

        Returns:
            set: Names of existing routing policies, or empty set if the API call fails.
        """
        return self._get_existing_global_names_from_summary(routing_policy_type=True)

    def get_existing_global_prefix_set_names(self):
        """
        Return the set of names of global prefix sets that exist on the portal.

        Returns:
            set: Names of existing global prefix sets, or empty set if the API call fails.
        """
        return self._get_existing_global_names_from_summary(prefix_set_type=True)

    def get_existing_global_snmp_names(self):
        """
        Return the set of names of global SNMP objects that exist on the portal.

        Returns:
            set: Names of existing SNMP objects, or empty set if the API call fails.
        """
        return self._get_existing_global_names_from_summary(snmp_type=True)

    def get_existing_global_syslog_server_names(self):
        """
        Return the set of names of global syslog servers that exist on the portal.

        Returns:
            set: Names of existing syslog servers, or empty set if the API call fails.
        """
        return self._get_existing_global_names_from_summary(syslog_server_type=True)

    def get_existing_global_ipfix_exporter_names(self):
        """
        Return the set of names of global IPFIX exporters that exist on the portal.

        Returns:
            set: Names of existing IPFIX exporters, or empty set if the API call fails.
        """
        return self._get_existing_global_names_from_summary(ipfix_exported_type=True)

    def get_existing_global_ntp_names(self):
        """
        Return the set of names of global NTP objects that exist on the portal.

        Returns:
            set: Names of existing NTP objects, or empty set if the API call fails.
        """
        return self._get_existing_global_names_from_summary(ntp_type=True)

    def get_global_routing_policy_id(self, policy_name):
        """
        Retrieve the global routing policy ID based on the policy name.

        Args:
            policy_name (str): The name of the routing policy.

        Returns:
            str or None: The ID of the routing policy if found, otherwise None.
        """
        for summary in self.get_global_routing_policy_summaries():
            if summary.get("name") == policy_name:
                return summary.get("id")
        return None

    # Site API methods
    def create_site(self, site_data: dict):
        """
        Create a new site.

        Args:
            site_data (dict): The site data containing name, location, etc.

        Returns:
            dict: The created site information

        Raises:
            ApiException: If the API call fails.
        """
        if getattr(self, "check_mode", False):
            LOG.info("[check_mode] create_site would create: %s", json.dumps(site_data, indent=2))
            return type("MockSite", (), {"id": 0})()
        try:
            LOG.info("create_site: Creating site with data: %s", json.dumps(site_data, indent=2))
            response = self.api.v1_sites_post(authorization=self.bearer_token, v1_sites_post_request=site_data)
            LOG.info("create_site: Successfully created site with ID: %s", response.site.id)
            return response.site
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/sites"
            self._log_api_error(method_name="create_site", api_url=api_url, request_body=site_data, exception=e)
            raise e

    def delete_site(self, site_id: int):
        """
        Delete a site.

        Args:
            site_id (int): The ID of the site to delete

        Returns:
            bool: True if deletion was successful, False otherwise
        """
        if getattr(self, "check_mode", False):
            LOG.info("[check_mode] delete_site would delete site with ID: %s", site_id)
            return True
        try:
            LOG.info("delete_site: Deleting site with ID: %s", site_id)
            self.api.v1_sites_site_id_delete(authorization=self.bearer_token, site_id=site_id)
            LOG.info("delete_site: Successfully deleted site with ID: %s", site_id)
            return True
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/sites/{site_id}"
            self._log_api_error(
                method_name="delete_site", api_url=api_url, path_params={"site_id": site_id}, exception=e
            )
            return False

    def get_sites_details(self):
        """
        Get detailed information about all sites using v1/sites/details API.

        Returns:
            list: List of site details
        """
        try:
            response = self.api.v1_sites_details_get(authorization=self.bearer_token)
            LOG.debug("get_sites_details: Retrieved %s sites using v1/sites/details", len(response.sites))
            return response.sites
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/sites/details"
            self._log_api_error(method_name="get_sites_details", api_url=api_url, exception=e)
            return []

    def site_exists(self, site_name: str) -> bool:
        """
        Check if a site exists using v1/sites/details API.

        Args:
            site_name (str): The name of the site to check.

        Returns:
            bool: True if site exists, False otherwise.
        """
        try:
            site_id = self.get_site_id(site_name)
            return site_id is not None
        except Exception as e:
            LOG.error("site_exists: Got Exception while checking if site '%s' exists: %s", site_name, e)
            return False

    def post_site_config(self, site_id: int, site_config: dict):
        """
        Update site configuration for global system object attachments.

        Args:
            site_id (int): The site ID to update the configuration for.
            site_config (dict): The site configuration payload containing global object operations.

        Returns:
            The response from the API

        Raises:
            ApiException: If the API call fails.
        """
        if getattr(self, "check_mode", False):
            LOG.info(
                "[check_mode] post_site_config would push for site_id=%s: %s",
                site_id,
                json.dumps(site_config, indent=2),
            )
            return None
        try:
            LOG.info(
                "post_site_config : config to be pushed for site %s: \n%s", site_id, json.dumps(site_config, indent=2)
            )
            response = self.api.v1_sites_site_id_post(
                authorization=self.bearer_token, site_id=site_id, v1_sites_site_id_post_request=site_config
            )
            return response
        except ApiException as e:
            LOG.error("post_site_config: Got Exception while updating site %s config: %s", site_id, e)
            raise e

    def get_site_id(self, site_name: str):
        """
        Get site ID by site name using v1/sites/details API.

        Args:
            site_name (str): The name of the site.

        Returns:
            int or None: The site ID if found, None otherwise.
        """
        try:
            # Get detailed site information using v1/sites/details
            response = self.api.v1_sites_details_get(authorization=self.bearer_token)
            sites = response.sites
            LOG.info("get_site_id: Looking for site '%s' in %s sites using v1/sites/details", site_name, len(sites))

            for site in sites:
                if site.name == site_name:
                    LOG.info("get_site_id: Found site '%s' with ID %s", site_name, site.id)
                    return site.id

            # Log available sites for debugging
            available_sites = [site.name for site in sites]
            LOG.warning("get_site_id: Site '%s' not found. Available sites: %s", site_name, available_sites)
            return None
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/sites"
            self._log_api_error(
                method_name="get_site_id", api_url=api_url, query_params={"name": site_name}, exception=e
            )
            return None

    # Global LAN Segments API methods
    def post_global_lan_segments(self, name: str, description: str = ""):
        """
        Create a global LAN segment.

        Args:
            name (str): Name of the LAN segment
            description (str): Description of the LAN segment

        Returns:
            dict: Response containing the created LAN segment ID
        """
        post_lan_segments_request = graphiant_sdk.V1GlobalLanSegmentsPostRequest(name=name, description=description)
        if getattr(self, "check_mode", False):
            LOG.info("[check_mode] post_global_lan_segments would create: name=%s description=%s", name, description)
            return type("MockResponse", (), {"id": 0})()
        try:
            LOG.info("post_global_lan_segments: Creating LAN segment '%s' with description '%s'", name, description)
            response = self.api.v1_global_lan_segments_post(
                authorization=self.bearer_token, v1_global_lan_segments_post_request=post_lan_segments_request
            )
            LOG.info("post_global_lan_segments: Successfully created LAN segment '%s' with ID: %s", name, response.id)
            return response
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/global/lan-segments"
            self._log_api_error(
                method_name="post_global_lan_segments",
                api_url=api_url,
                request_body={"name": name, "description": description},
                exception=e,
            )
            raise

    def delete_global_lan_segments(self, lan_segment_id: int):
        """
        Delete a global LAN segment.

        Args:
            lan_segment_id (int): ID of the LAN segment to delete

        Returns:
            bool: True if deletion was successful, False otherwise
        """
        if getattr(self, "check_mode", False):
            LOG.info("[check_mode] delete_global_lan_segments would delete LAN segment with ID: %s", lan_segment_id)
            return True
        try:
            LOG.info("delete_global_lan_segments: Deleting LAN segment with ID: %s", lan_segment_id)
            # Use the correct method name from the SDK
            self.api.v1_global_lan_segments_id_delete(authorization=self.bearer_token, id=lan_segment_id)
            # DELETE operations typically return 204 (No Content) or empty response
            # We consider any successful call (no exception) as success
            LOG.info("delete_global_lan_segments: Successfully deleted LAN segment with ID: %s", lan_segment_id)
            return True
        except Exception as e:
            LOG.error("delete_global_lan_segments: Got Exception while deleting LAN segment %s: %s", lan_segment_id, e)
            return False

    def get_global_lan_segments(self):
        """
        Get all global LAN segments.

        Returns:
            list: List of global LAN segments
        """
        try:
            response = self.api.v1_global_lan_segments_get(authorization=self.bearer_token)
            LOG.debug("get_global_lan_segments: %s", response)
            # Ensure we always return a list, even if entries is None
            if hasattr(response, "entries") and response.entries is not None:
                return response.entries
            else:
                LOG.info("get_global_lan_segments: No LAN segments found or entries is None")
                return []
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/global/lan-segments"
            self._log_api_error(method_name="get_global_lan_segments", api_url=api_url, exception=e)
            return []

    def get_lan_segment_id(self, lan_segment_name):
        """
        Retrieve the lan segment ID based on the lan segment name.

        Args:
            lan_segment_name (str): The name of the lan segment (e.g., 'lan-7-test')

        Returns:
            int or None: The ID of the lan segment if found, None otherwise.
        """
        output = self.get_global_lan_segments()
        for lan_segment_obj in output:
            if lan_segment_obj.name == lan_segment_name:
                return lan_segment_obj.id
        return None

    def get_lan_segments_dict(self):
        """
        Retrieve all lan segments as a dictionary mapping names to IDs.

        Returns:
            dict: A dictionary mapping lan segment names to their IDs.
        """
        output = self.get_global_lan_segments()
        lan_segments = {}
        for lan_segment_obj in output:
            lan_segments[lan_segment_obj.name] = lan_segment_obj.id
        return lan_segments

    def get_lan_segment_site_device_map(self, lan_segment_id: int) -> dict:
        """
        Get the site/edge-device topology for a LAN segment.

        GET /v1/sites/map/details?lanSegmentIds[0]={lan_segment_id}

        Uses a raw API call rather than the SDK-bound v1_sites_map_details_get: that method
        serializes lan_segment_ids=[id] as the bare query key "lanSegmentIds=<id>" (collection
        format "multi"), which the live backend rejects with "array expected" — confirmed
        against a real tenant. The backend only accepts the indexed-bracket form
        "lanSegmentIds[0]=<id>" used here.

        Used to validate that configured sites actually belong to the LAN segment, and that
        configured edge devices (e.g. natTranslationMode NAT pool keys for client_to_server
        services) belong to one of the sites selected for the service.

        Args:
            lan_segment_id (int): LAN segment ID to look up.

        Returns:
            dict: {"lanSegmentIds": {"<id>": {"siteIds": {"<site_id>": {"lanSegmentExists":
                [{"deviceId":..., "hostname":..., "siteId":...}, ...]}}}}}
        """
        try:
            LOG.info("get_lan_segment_site_device_map: Retrieving site/device map for LAN segment %s", lan_segment_id)
            api_client = self.api.api_client
            method, url, header_params, body, post_params = api_client.param_serialize(
                "GET",
                "/v1/sites/map/details",
                query_params={"lanSegmentIds[0]": lan_segment_id},
                header_params={
                    "Authorization": self.bearer_token,
                    "Accept": "application/json",
                },
                body=None,
            )
            response_data = api_client.call_api(method, url, header_params, body, post_params)
            response_data.read()
            self._raise_for_raw_status(response_data)
            return json.loads(response_data.data)
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/sites/map/details"
            self._log_api_error(
                method_name="get_lan_segment_site_device_map",
                api_url=api_url,
                query_params={"lanSegmentIds[0]": lan_segment_id},
                exception=e,
            )
            raise e

    # Site Lists API methods

    def create_global_site_list(self, site_list_config: dict):
        """
        Create a global site list.
        """
        if getattr(self, "check_mode", False):
            LOG.info("[check_mode] create_global_site_list would create: %s", json.dumps(site_list_config, indent=2))
            return None
        try:
            LOG.info("create_global_site_list: Creating site list '%s'", site_list_config.get("name"))
            response = self.api.v1_global_site_lists_post(
                authorization=self.bearer_token, v1_global_site_lists_post_request=site_list_config
            )
            LOG.info("create_global_site_list: Successfully created site list with ID: %s", response.id)
            return response
        except ApiException as e:
            LOG.error("create_global_site_list: Got Exception while creating site list: %s", e)
            raise e

    def delete_global_site_list(self, site_list_id: int):
        """
        Delete a global site list.
        """
        if getattr(self, "check_mode", False):
            LOG.info("[check_mode] delete_global_site_list would delete site list with ID: %s", site_list_id)
            return True
        try:
            LOG.info("delete_global_site_list: Deleting site list with ID: %s", site_list_id)
            self.api.v1_global_site_lists_id_delete(authorization=self.bearer_token, id=site_list_id)
            LOG.info("delete_global_site_list: Successfully deleted site list with ID: %s", site_list_id)
            return True
        except Exception as e:
            # Handle validation errors for DELETE operations (often return empty responses)
            if "validation error" in str(e) and "V1GlobalSiteListsIdDeleteResponse" in str(e):
                LOG.info(
                    "delete_global_site_list: Delete operation completed (validation error can be ignored): %s",
                    site_list_id,
                )
                return True
            LOG.error("delete_global_site_list: Got Exception while deleting site list %s: %s", site_list_id, e)
            return False

    def get_global_site_lists(self):
        """
        Get all global site lists.
        """
        try:
            LOG.info("get_global_site_lists: Retrieving all global site lists")
            response = self.api.v1_global_site_lists_get(authorization=self.bearer_token)
            if response and hasattr(response, "entries") and response.entries:
                LOG.info("get_global_site_lists: Successfully retrieved %s site lists", len(response.entries))
                return response.entries
            else:
                LOG.info("get_global_site_lists: No site lists found")
                return []
        except ApiException as e:
            LOG.error("get_global_site_lists: Got Exception while retrieving site lists: %s", e)
            return []

    def get_global_site_list(self, site_list_id: int):
        """
        Get a specific global site list by ID.
        """
        try:
            LOG.info("get_global_site_list: Retrieving site list with ID: %s", site_list_id)
            response = self.api.v1_global_site_lists_id_get(authorization=self.bearer_token, id=site_list_id)
            LOG.info("get_global_site_list: Successfully retrieved site list")
            return response
        except ApiException as e:
            LOG.error("get_global_site_list: Got Exception while retrieving site list %s: %s", site_list_id, e)
            raise e

    def get_site_list_id(self, site_list_name: str):
        """
        Get site list ID by site list name using v1/global/site-lists API.

        Args:
            site_list_name (str): The name of the site list.

        Returns:
            int or None: The site list ID if found, None otherwise.
        """
        try:
            # Get all site lists using v1/global/site-lists API
            response = self.api.v1_global_site_lists_get(authorization=self.bearer_token)
            site_lists = response.entries
            if site_lists is None:
                LOG.info("get_site_list_id: No site lists found")
                return None
            LOG.info(
                "get_site_list_id: Looking for site_list '%s' in %s site_lists using v1/global/site-lists",
                site_list_name,
                len(site_lists),
            )

            # Log available site_lists for debugging
            available_site_lists = [site_list.name for site_list in site_lists]
            LOG.info("get_site_list_id: Available site_lists: %s", available_site_lists)

            for site_list in site_lists:
                if site_list.name == site_list_name:
                    LOG.info("get_site_list_id: Found site_list '%s' with ID %s", site_list_name, site_list.id)
                    return site_list.id
            LOG.warning(
                "get_site_list_id: Site_list '%s' not found. Available site_lists: %s",
                site_list_name,
                available_site_lists,
            )
            return None
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/global/site-lists"
            self._log_api_error(
                method_name="get_site_list_id", api_url=api_url, query_params={"name": site_list_name}, exception=e
            )
            return None

    # Data Exchange API Methods

    def create_data_exchange_services(self, service_config: dict) -> dict:
        """
        Create a new Data Exchange service via the generic extranet producer API.

        POST /v1/extranet/b2b/producer (bound in graphiant-sdk >= 26.7.0 as
        ``v1_extranet_b2b_producer_post``); used for both "peering_service" and
        "client_to_server" services — previously "peering_service" was created via the
        peering-specific ``v1_extranets_b2b_peering_producer_post``.

        Args:
            service_config (dict): Service configuration containing:
                - serviceName: Service name
                - serviceType: Service type ("peering_service" or "client_to_server") — matches
                  the API field name directly; "type" (legacy) is still accepted as an alias.
                - policy: Service policy configuration. "peering_service" configs carry
                  "site" (singular) and a "type" key inside policy; both are translated
                  here since the generic policy schema uses "sites" (plural, same inner
                  shape) and forbids a "type" key.

        Returns:
            dict: Created service response (contains "id"), camelCase keys to match the
                shape callers previously got from the raw/typed peering response.
        """
        service_type = service_config.get("serviceType") or service_config.get("type") or "peering_service"
        policy = dict(service_config.get("policy") or {})
        policy.pop("type", None)
        if "site" in policy:
            policy["sites"] = policy.pop("site")
        request_body = {
            "serviceName": service_config.get("serviceName"),
            "serviceType": service_type,
            "policy": policy,
        }
        if getattr(self, "check_mode", False):
            # Construct the real SDK request model (not just json.dumps the raw dict) so a
            # payload that wouldn't pass pydantic schema validation — or an installed
            # graphiant-sdk too old to even have this model (pre-26.7.0) — fails check mode
            # too, instead of only surfacing on the real (non-check) run.
            try:
                validated_payload_dict = graphiant_sdk.V1ExtranetB2bProducerPostRequest.model_validate(
                    request_body
                ).to_dict()
            except Exception as sdk_e:
                raise ValidationError(
                    f"create_data_exchange_services: Payload failed SDK schema validation: {sdk_e}"
                ) from sdk_e
            LOG.info(
                "[check_mode] create_data_exchange_services would create: %s",
                json.dumps(validated_payload_dict, indent=2),
            )
            return {"id": 0}
        try:
            LOG.info(
                "create_data_exchange_services: Creating %s service '%s'",
                service_type,
                service_config.get("serviceName"),
            )
            response = self.api.v1_extranet_b2b_producer_post(
                authorization=self.bearer_token, v1_extranet_b2b_producer_post_request=request_body
            )
            LOG.info("create_data_exchange_services: Successfully created service with ID: %s", response.id)
            return response.model_dump(by_alias=True, exclude_none=True)
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/extranet/b2b/producer"
            self._log_api_error(
                method_name="create_data_exchange_services",
                api_url=api_url,
                request_body=request_body,
                exception=e,
            )
            raise e

    def get_data_exchange_services_summary(self):
        """
        Get summary of all Data Exchange services, of any type (peering_service and
        client_to_server), via GET /v1/extranet/b2b/services/summary?serviceType=<type>,
        called once per type.

        Called via the raw API client, not the graphiant-sdk 26.7.0-bound
        ``v1_extranet_b2b_services_summary_get`` — that generated method takes no query
        parameters at all, and live testing confirmed the endpoint returns an empty
        ``services`` list without the ``serviceType`` filter. Confirmed (via live testing)
        that filtering by ``serviceType=peering_service`` returns peering_service entries
        the same way ``serviceType=client_to_server`` already did, so the old
        ``/v1/extranets-b2b-general/services-summary`` endpoint is no longer needed here.

        A failure fetching one service type is logged and swallowed rather than raised, so
        a tenant that doesn't yet support one type (or has none) doesn't break the summary
        for the other.

        Returns:
            SimpleNamespace with an ``.info`` list of SimpleNamespace service entries
            (id, name, type, status, is_publisher, matched_customers) and a ``.to_dict()``
            method, matching the shape callers previously got from the legacy SDK response.
        """
        info_by_id = {}
        for service_type in ("peering_service", "client_to_server"):
            try:
                LOG.info("get_data_exchange_services_summary: Retrieving services summary (%s)", service_type)
                api_client = self.api.api_client
                method, url, header_params, body, post_params = api_client.param_serialize(
                    "GET",
                    "/v1/extranet/b2b/services/summary",
                    query_params={"serviceType": service_type},
                    header_params={
                        "Authorization": self.bearer_token,
                        "Accept": "application/json",
                    },
                    body=None,
                )
                response_data = api_client.call_api(method, url, header_params, body, post_params)
                response_data.read()
                self._raise_for_raw_status(response_data)
                services = json.loads(response_data.data).get("services") or []
                for svc in services:
                    info_by_id[svc["id"]] = SimpleNamespace(
                        id=svc["id"],
                        name=svc.get("serviceName"),
                        type=svc.get("serviceType") or service_type,
                        status=svc.get("status"),
                        is_publisher=svc.get("isPublisher", False),
                        matched_customers=svc.get("totalCustomers", 0) or 0,
                    )
                LOG.info(
                    "get_data_exchange_services_summary: %s summary contributed %s service(s)",
                    service_type,
                    len(services),
                )
            except Exception as e:  # pylint: disable=broad-except
                LOG.warning(
                    "get_data_exchange_services_summary: %s summary unavailable "
                    "(tenant may not yet support this service type, or it has none): %s",
                    service_type,
                    e,
                )

        info = list(info_by_id.values())
        LOG.info("get_data_exchange_services_summary: Successfully retrieved %s services", len(info))
        return SimpleNamespace(info=info, to_dict=lambda: {"info": [vars(s) for s in info]})

    def get_data_exchange_service_by_name(self, service_name: str):
        """
        Get a specific Data Exchange service by name.

        Args:
            service_name (str): Name of the service to retrieve

        Returns:
            dict: Service details or None if not found
        """
        try:
            LOG.info("get_data_exchange_service_by_name: Looking for service '%s'", service_name)
            services_summary = self.get_data_exchange_services_summary()

            # Handle case where services list is None
            if not services_summary.info:
                LOG.info("get_data_exchange_service_by_name: No services found")
                return None

            for service in services_summary.info:
                if service.name == service_name:
                    LOG.info(
                        "get_data_exchange_service_by_name: Found service '%s' with ID: %s", service_name, service.id
                    )
                    return service

            LOG.info("get_data_exchange_service_by_name: Service '%s' not found", service_name)
            return None
        except Exception as e:
            LOG.error("get_data_exchange_service_by_name: Error finding service '%s': %s", service_name, e)
            return None

    def get_data_exchange_service_id_by_name(self, service_name: str):
        """
        Get a Data Exchange service ID by name.

        Args:
            service_name (str): Name of the service to retrieve

        Returns:
            int: Service ID or None if not found
        """
        try:
            LOG.info("get_data_exchange_service_id_by_name: Looking for service ID for '%s'", service_name)
            service = self.get_data_exchange_service_by_name(service_name)

            if service:
                LOG.info("get_data_exchange_service_id_by_name: Found service ID %s for '%s'", service.id, service_name)
                return service.id
            else:
                LOG.info("get_data_exchange_service_id_by_name: Service '%s' not found", service_name)
                return None
        except Exception as e:
            LOG.error("get_data_exchange_service_id_by_name: Error finding service ID for '%s': %s", service_name, e)
            return None

    def create_data_exchange_customers(self, customer_config: dict) -> dict:
        """
        Create a new Data Exchange customer via the generic extranet customers API.

        POST /v1/extranet/b2b/customers (bound in graphiant-sdk >= 26.7.0 as
        ``v1_extranet_b2b_customers_post``) — previously created via the peering-specific
        ``v1_extranets_b2b_peering_customer_post``.

        Args:
            customer_config (dict): Customer configuration containing:
                - name: Customer name
                - type: Customer type (e.g., "non_graphiant_peer")
                - invite: {"adminEmail": [...], "maximumNumberOfSites": N} — "adminEmail"
                  (singular) is the existing config key; translated to "adminEmails"
                  (plural) here since the generic invite schema renamed the field.

        Returns:
            dict: Created customer response (contains "id"), camelCase keys to match the
                shape callers previously got from the typed peering response.
        """
        invite = dict(customer_config.get("invite") or {})
        if "adminEmail" in invite:
            invite["adminEmails"] = invite.pop("adminEmail")
        request_body = {
            "name": customer_config.get("name"),
            "type": customer_config.get("type"),
            "invite": invite,
        }
        if getattr(self, "check_mode", False):
            # See create_data_exchange_services: validate against the real SDK request model
            # so schema mismatches / a too-old installed graphiant-sdk surface in check mode too.
            try:
                validated_payload_dict = graphiant_sdk.V1ExtranetB2bCustomersPostRequest.model_validate(
                    request_body
                ).to_dict()
            except Exception as sdk_e:
                raise ValidationError(
                    f"create_data_exchange_customers: Payload failed SDK schema validation: {sdk_e}"
                ) from sdk_e
            LOG.info(
                "[check_mode] create_data_exchange_customers would create: %s",
                json.dumps(validated_payload_dict, indent=2),
            )
            return {"id": 0}
        try:
            LOG.info("create_data_exchange_customers: Creating customer '%s'", customer_config.get("name"))
            response = self.api.v1_extranet_b2b_customers_post(
                authorization=self.bearer_token, v1_extranet_b2b_customers_post_request=request_body
            )
            LOG.info("create_data_exchange_customers: Successfully created customer with ID: %s", response.id)
            return response.model_dump(by_alias=True, exclude_none=True)
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/extranet/b2b/customers"
            self._log_api_error(
                method_name="create_data_exchange_customers",
                api_url=api_url,
                request_body=request_body,
                exception=e,
            )
            raise e

    def get_data_exchange_customers_summary(self):
        """
        Get summary of all Data Exchange customers via the generic extranet customers API.

        GET /v1/extranet/b2b/customers/summary (bound in graphiant-sdk >= 26.7.0 as
        ``v1_extranet_b2b_customers_summary_get``) — previously
        ``v1_extranets_b2b_general_customers_summary_get``. The response item shape
        (id, name, type, status, adminEmails, matchedServices, updatedAt) is identical
        between the two, so no field translation is needed here.

        Returns:
            dict: Customers summary response
        """
        try:
            LOG.info("get_data_exchange_customers_summary: Retrieving customers summary")
            response = self.api.v1_extranet_b2b_customers_summary_get(authorization=self.bearer_token)
            customers_count = len(response.customers) if response.customers else 0
            LOG.info("get_data_exchange_customers_summary: Successfully retrieved %s customers", customers_count)
            return response
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/extranet/b2b/customers/summary"
            self._log_api_error(method_name="get_data_exchange_customers_summary", api_url=api_url, exception=e)
            raise e

    def get_data_exchange_customer_by_name(self, customer_name: str):
        """
        Get a specific Data Exchange customer by name.

        Args:
            customer_name (str): Name of the customer to retrieve

        Returns:
            dict: Customer details or None if not found
        """
        try:
            LOG.info("get_data_exchange_customer_by_name: Looking for customer '%s'", customer_name)
            customers_summary = self.get_data_exchange_customers_summary()

            # Handle case where customers list is None
            if not customers_summary.customers:
                LOG.info("get_data_exchange_customer_by_name: No customers found")
                return None

            for customer in customers_summary.customers:
                if customer.name == customer_name:
                    LOG.info(
                        "get_data_exchange_customer_by_name: Found customer '%s' with ID: %s",
                        customer_name,
                        customer.id,
                    )
                    return customer

            LOG.info("get_data_exchange_customer_by_name: Customer '%s' not found", customer_name)
            return None
        except Exception as e:
            LOG.error("get_data_exchange_customer_by_name: Error finding customer '%s': %s", customer_name, e)
            return None

    def get_matched_services_for_customer(self, customer_id: int):
        """
        Get list of services already matched to a specific customer via the generic
        extranet customers API.

        GET /v1/extranet/b2b/customers/{id}/matches/summary (bound in graphiant-sdk
        >= 26.7.0 as ``v1_extranet_b2b_customers_id_matches_summary_get``) — previously
        the peering-specific ``v1_extranets_b2b_peering_match_services_summary_id_get``.

        The response wrapper field is renamed from "services" to "matches"; each item's
        shape is otherwise unchanged (callers only read ``.name`` off each item).

        Args:
            customer_id (int): ID of the customer

        Returns:
            list: List of matched services with their details, or None if failed
        """
        try:
            LOG.info("get_matched_services_for_customer: Retrieving matched services for customer ID: %s", customer_id)
            response = self.api.v1_extranet_b2b_customers_id_matches_summary_get(
                authorization=self.bearer_token, id=customer_id
            )

            matches = getattr(response, "matches", None) if response else None
            if matches:
                LOG.info(
                    "get_matched_services_for_customer: Found %s matched services for customer %s",
                    len(matches),
                    customer_id,
                )
                return matches
            else:
                LOG.info("get_matched_services_for_customer: No matched services found for customer %s", customer_id)
                return []

        except ApiException as e:
            host = self.api.api_client.configuration.host
            api_url = f"{host}/v1/extranet/b2b/customers/{customer_id}/matches/summary"
            self._log_api_error(
                method_name="get_matched_services_for_customer",
                api_url=api_url,
                query_params={"id": customer_id},
                exception=e,
            )
            return None
        except Exception as e:
            LOG.error("get_matched_services_for_customer: Unexpected error: %s", e)
            return None

    def get_matching_customers_for_service(self, service_id: int):
        """
        Get list of customers matched to a specific service (producer view), via the
        generic extranet producer API. This API returns match_id for each
        customer-service match.

        GET /v1/extranet/b2b/producer/{id}/customers (bound in graphiant-sdk >= 26.7.0
        as ``v1_extranet_b2b_producer_id_customers_get``) — previously the
        peering-specific ``v1_extranets_b2b_peering_producer_id_matching_customers_summary_get``.

        The response wrapper field is renamed from "info" to "customers"; each item is
        wrapped in a SimpleNamespace exposing "customer_name" (renamed from "name") and
        "emails"/"peer_type" (renamed from "adminEmails"/"type") to match the shape
        callers already read (data_exchange_manager.py); "customer_id", "match_id",
        "matched_services", "status", "updated_at" are unchanged.

        Args:
            service_id (int): ID of the service

        Returns:
            list: List of matched customers with match_id, or None if failed
        """
        try:
            LOG.info("get_matching_customers_for_service: Retrieving matching customers for service ID: %s", service_id)
            response = self.api.v1_extranet_b2b_producer_id_customers_get(
                authorization=self.bearer_token, id=service_id
            )

            customers = getattr(response, "customers", None) if response else None
            if customers is not None:
                LOG.info(
                    "get_matching_customers_for_service: Found %s matching customers for service %s",
                    len(customers),
                    service_id,
                )
                return [
                    SimpleNamespace(
                        customer_id=c.customer_id,
                        customer_name=c.name,
                        emails=c.admin_emails,
                        match_id=c.match_id,
                        matched_services=c.matched_services,
                        peer_type=c.type,
                        status=c.status,
                        updated_at=c.updated_at,
                    )
                    for c in customers
                ]
            else:
                LOG.info("get_matching_customers_for_service: No matching customers found for service %s", service_id)
                return []

        except ApiException as e:
            host = self.api.api_client.configuration.host
            api_url = f"{host}/v1/extranet/b2b/producer/{service_id}/customers"
            self._log_api_error(
                method_name="get_matching_customers_for_service",
                api_url=api_url,
                query_params={"id": service_id},
                exception=e,
            )
            return None
        except Exception as e:
            LOG.error("get_matching_customers_for_service: Unexpected error: %s", e)
            return None

    def delete_data_exchange_customer(self, customer_id: int):
        """
        Delete a Data Exchange customer via the generic extranet customers API.

        DELETE /v1/extranet/b2b/customers/{id} (bound in graphiant-sdk >= 26.7.0 as
        ``v1_extranet_b2b_customers_id_delete``) — previously deleted via the
        peering-specific ``v1_extranets_b2b_peering_customer_id_delete``.

        Args:
            customer_id (int): ID of the customer to delete

        Returns:
            dict: Delete response
        """
        if getattr(self, "check_mode", False):
            LOG.info("[check_mode] delete_data_exchange_customer would delete customer with ID: %s", customer_id)
            return type("MockResponse", (), {})()
        try:
            LOG.info("delete_data_exchange_customer: Deleting customer with ID: %s", customer_id)
            response = self.api.v1_extranet_b2b_customers_id_delete(authorization=self.bearer_token, id=customer_id)
            LOG.info("delete_data_exchange_customer: Successfully deleted customer with ID: %s", customer_id)
            return response
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/extranet/b2b/customers/{customer_id}"
            self._log_api_error(
                method_name="delete_data_exchange_customer",
                api_url=api_url,
                path_params={"customer_id": customer_id},
                exception=e,
            )
            raise e

    def get_data_exchange_customer_details(self, customer_id: int) -> dict:
        """
        Get detailed information about a specific Data Exchange customer via the generic
        extranet customers API.

        GET /v1/extranet/b2b/customers/{id}/details (bound in graphiant-sdk >= 26.7.0 as
        ``v1_extranet_b2b_customers_id_details_get``) — previously fetched via a raw call
        to the peering-specific /v1/extranets-b2b-peering/customer/{id}.

        Returns: {name, type, status, numSites, emails} — "emails" is translated back from
        the generic response's "adminEmails" since callers (data_exchange_manager.py) read
        "emails"/"numSites" from this dict unchanged from the old peering response shape.

        Args:
            customer_id (int): ID of the customer to retrieve

        Returns:
            dict: Customer details response
        """
        try:
            LOG.info("get_data_exchange_customer_details: Retrieving customer details for ID: %s", customer_id)
            response = self.api.v1_extranet_b2b_customers_id_details_get(
                authorization=self.bearer_token, id=customer_id
            )
            LOG.info(
                "get_data_exchange_customer_details: Successfully retrieved customer details for ID: %s", customer_id
            )
            details = response.model_dump(by_alias=True, exclude_none=True)
            details["emails"] = details.pop("adminEmails", [])
            return details
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/extranet/b2b/customers/{customer_id}/details"
            self._log_api_error(
                method_name="get_data_exchange_customer_details",
                api_url=api_url,
                path_params={"customer_id": customer_id},
                exception=e,
            )
            raise e

    def edit_data_exchange_customer(self, customer_id: int, update_payload: dict):
        """
        Edit an existing Data Exchange customer (update adminEmail list) via the generic
        extranet customers API.

        PUT /v1/extranet/b2b/customers/{id} (bound in graphiant-sdk >= 26.7.0 as
        ``v1_extranet_b2b_customers_id_put``) — previously called via a raw PUT to the
        peering-specific /v1/extranets-b2b-peering/customer/{id}.

        Body is {"invite": {...}} only — no "id" or "status" key (the generic schema
        forbids them); "invite.adminEmail" (singular, the existing config key) is
        translated to "adminEmails" (plural) since the generic invite schema renamed it.

        Args:
            customer_id (int): ID of the customer to update
            update_payload (dict): Payload: {"id": id, "status": "",
                "invite": {"adminEmail": [...], "maximumNumberOfSites": n}} — "id"/"status"
                are accepted for backward compatibility but ignored (not sent).

        Returns:
            V1ExtranetB2bCustomersIdPutResponse or MockResponse in check mode
        """
        invite = dict(update_payload.get("invite") or {})
        if "adminEmail" in invite:
            invite["adminEmails"] = invite.pop("adminEmail")
        body = {"invite": invite}
        if getattr(self, "check_mode", False):
            # See create_data_exchange_services: validate against the real SDK request model
            # so schema mismatches / a too-old installed graphiant-sdk surface in check mode too.
            try:
                validated_body = graphiant_sdk.V1ExtranetB2bCustomersIdPutRequest.model_validate(body).to_dict()
            except Exception as sdk_e:
                raise ValidationError(
                    f"edit_data_exchange_customer: Payload failed SDK schema validation for "
                    f"customer ID {customer_id}: {sdk_e}"
                ) from sdk_e
            LOG.info(
                "[check_mode] edit_data_exchange_customer would update customer ID %s: %s",
                customer_id,
                json.dumps(validated_body, indent=2),
            )
            return type("MockResponse", (), {"id": customer_id})()
        try:
            LOG.info("edit_data_exchange_customer: Updating customer ID: %s", customer_id)
            response = self.api.v1_extranet_b2b_customers_id_put(
                authorization=self.bearer_token, id=customer_id, v1_extranet_b2b_customers_id_put_request=body
            )
            LOG.info("edit_data_exchange_customer: Successfully updated customer ID: %s", customer_id)
            return response
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/extranet/b2b/customers/{customer_id}"
            self._log_api_error(
                method_name="edit_data_exchange_customer",
                api_url=api_url,
                path_params={"customer_id": customer_id},
                request_body=body,
                exception=e,
            )
            raise e

    def get_data_exchange_service_details(self, service_id: int, type: str = "peering_service") -> dict:
        """
        Get detailed information about a specific Data Exchange service.

        Uses a raw API call to avoid pydantic validation errors on optional fields
        (natPools, servicePrefixes) that the API may return as null.

        Args:
            service_id (int): ID of the service to retrieve
            type (str): Type of service to retrieve (default: "peering_service")

        Returns:
            dict: Service details response
        """
        if type == "client_to_server":
            return self._get_extranet_b2b_producer(service_id)
        try:
            LOG.info("get_data_exchange_service_details: Retrieving service details for ID: %s", service_id)
            api_client = self.api.api_client
            method, url, header_params, body, post_params = api_client.param_serialize(
                "GET",
                "/v1/extranets-b2b/{id}/producer",
                path_params={"id": service_id},
                query_params={"type": type},
                header_params={
                    "Authorization": self.bearer_token,
                    "Accept": "application/json",
                },
                body=None,
            )
            response_data = api_client.call_api(method, url, header_params, body, post_params)
            response_data.read()
            self._raise_for_raw_status(response_data)
            LOG.info("get_data_exchange_service_details: Successfully retrieved service details for ID: %s", service_id)
            return json.loads(response_data.data)
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/extranets-b2b/{service_id}/producer"
            self._log_api_error(
                method_name="get_data_exchange_service_details",
                api_url=api_url,
                path_params={"service_id": service_id},
                query_params={"type": type},
                exception=e,
            )
            raise e

    def _get_extranet_b2b_producer(self, service_id: int) -> dict:
        """
        Get a "client_to_server" Data Exchange service via the generic extranet producer API.

        GET /v1/extranet/b2b/producer/{id} (bound in graphiant-sdk >= 26.7.0 as
        ``v1_extranet_b2b_producer_id_get``).

        Returns: {id, policy: {serviceName, serviceType, policy: {...natTranslationMode, ...}}, status}
        (same policy.policy.* nesting as the legacy /v1/extranets-b2b/{id}/producer response).

        Args:
            service_id (int): ID of the service to retrieve

        Returns:
            dict: Service details response
        """
        try:
            LOG.info(
                "get_data_exchange_service_details: Retrieving client_to_server service details for ID: %s",
                service_id,
            )
            response = self.api.v1_extranet_b2b_producer_id_get(authorization=self.bearer_token, id=service_id)
            LOG.info(
                "get_data_exchange_service_details: Successfully retrieved client_to_server service details "
                "for ID: %s",
                service_id,
            )
            return response.model_dump(by_alias=True, exclude_none=True)
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/extranet/b2b/producer/{service_id}"
            self._log_api_error(
                method_name="get_data_exchange_service_details",
                api_url=api_url,
                path_params={"service_id": service_id},
                exception=e,
            )
            raise e

    def edit_data_exchange_service(self, service_id: int, update_payload: dict):
        """
        Edit an existing Data Exchange service (e.g., update prefixTags), via the
        generic extranet producer API.

        PUT /v1/extranet/b2b/producer/{id} (bound in graphiant-sdk >= 26.7.0 as
        ``v1_extranet_b2b_producer_id_put``); used for both "peering_service" and
        "client_to_server" services — previously "peering_service" was updated via a
        raw call to the peering-specific /v1/extranets-b2b-peering/producer/{id}.

        Translates the existing peering-shaped payload {"id", "policy": {"type",
        "site", ...}} the same way create_data_exchange_services does: drops the
        top-level "id" (the generic schema is {"policy": {...}} only) and, inside
        "policy", drops "type" and renames "site" (singular) to "sites" (plural, same
        inner shape) — the generic schema forbids "type" there.

        Args:
            service_id (int): ID of the service to update
            update_payload (dict): Update payload containing 'id' and 'policy' fields
                (or, for client_to_server, just 'policy' with no 'type' key inside it)

        Returns:
            V1ExtranetB2bProducerIdPutResponse or MockResponse in check mode
        """
        policy = dict(update_payload.get("policy") or {})
        policy.pop("type", None)
        if "site" in policy:
            policy["sites"] = policy.pop("site")
        body = {"policy": policy}

        if getattr(self, "check_mode", False):
            # See create_data_exchange_services: validate against the real SDK request model
            # so schema mismatches / a too-old installed graphiant-sdk surface in check mode too.
            try:
                validated_body = graphiant_sdk.V1ExtranetB2bProducerIdPutRequest.model_validate(body).to_dict()
            except Exception as sdk_e:
                raise ValidationError(
                    f"edit_data_exchange_service: Payload failed SDK schema validation for "
                    f"service ID {service_id}: {sdk_e}"
                ) from sdk_e
            LOG.info(
                "[check_mode] edit_data_exchange_service would update service ID %s: %s",
                service_id,
                json.dumps(validated_body, indent=2),
            )
            return type("MockResponse", (), {"id": service_id})()
        try:
            LOG.info("edit_data_exchange_service: Updating service ID: %s", service_id)
            response = self.api.v1_extranet_b2b_producer_id_put(
                authorization=self.bearer_token, id=service_id, v1_extranet_b2b_producer_id_put_request=body
            )
            LOG.info("edit_data_exchange_service: Successfully updated service ID: %s", service_id)
            return response
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/extranet/b2b/producer/{service_id}"
            self._log_api_error(
                method_name="edit_data_exchange_service",
                api_url=api_url,
                path_params={"service_id": service_id},
                request_body=body,
                exception=e,
            )
            raise e

    def match_service_to_customer(self, match_config: dict):
        """
        Match a service to a customer with specific prefix configurations, via the
        generic extranet matches API.

        POST /v1/extranet/b2b/matches (bound in graphiant-sdk >= 26.7.0 as
        ``v1_extranet_b2b_matches_post``) — previously the peering-specific
        ``v1_extranets_b2b_peering_match_service_to_customer_post``.

        Translates the existing peering-shaped payload {"id", "service": {"id",
        "servicePrefixes", "nat"}} to the generic shape {"customerId", "match":
        {"serviceId", "servicePrefixes", "natTranslationMode": {"peerToPeer":
        {"prefixes": [...]}}}} — the flat "nat" list (each {"prefix",
        "outsideNatPrefix"}) maps 1:1 onto "natTranslationMode.peerToPeer.prefixes"
        (identical item shape), just nested one level deeper under the same
        natTranslationMode wrapper client_to_server services use for their
        centralized/decentralized NAT pools. ``service.natTranslationMode`` is also
        accepted directly (the new-shape key, e.g. {"peerToPeer": {"prefixes": [...]}})
        as an alternative to "nat" for callers who'd rather write the API shape as-is;
        if both are given, "natTranslationMode" wins.

        For "client_to_server" services, ``service.consumerPrefixes`` (a flat list of
        the customer's own prefixes) is passed through as ``match.consumerPrefixes``
        unchanged — confirmed against the portal UI's own request for this case, which
        sends no "nat"/"natTranslationMode" at all, only "consumerPrefixes".

        Args:
            match_config (dict): Match configuration containing:
                - id: Customer ID
                - service: Service configuration with prefixes and either NAT settings
                  ("nat", or the new-shape "natTranslationMode" directly, for
                  peering_service) or "consumerPrefixes" (for client_to_server)

        Returns:
            dict: Match response with matchId
        """
        service_config = match_config.get("service") or {}
        match_body: dict = {
            "serviceId": service_config.get("id"),
            "servicePrefixes": service_config.get("servicePrefixes") or [],
        }
        nat_translation_mode = service_config.get("natTranslationMode")
        nat_entries = service_config.get("nat") or []
        if nat_translation_mode:
            match_body["natTranslationMode"] = nat_translation_mode
        elif nat_entries:
            match_body["natTranslationMode"] = {"peerToPeer": {"prefixes": nat_entries}}
        consumer_prefixes = service_config.get("consumerPrefixes") or []
        if consumer_prefixes:
            match_body["consumerPrefixes"] = consumer_prefixes
        request_body = {"customerId": match_config.get("id"), "match": match_body}

        if getattr(self, "check_mode", False):
            # See create_data_exchange_services: validate against the real SDK request model
            # so schema mismatches / a too-old installed graphiant-sdk surface in check mode too.
            try:
                validated_payload_dict = graphiant_sdk.V1ExtranetB2bMatchesPostRequest.model_validate(
                    request_body
                ).to_dict()
            except Exception as sdk_e:
                raise ValidationError(
                    f"match_service_to_customer: Payload failed SDK schema validation: {sdk_e}"
                ) from sdk_e
            LOG.info(
                "[check_mode] match_service_to_customer would match: %s",
                json.dumps(validated_payload_dict, indent=2),
            )
            return type("MockResponse", (), {"match_id": 0, "timestamp": None})()
        try:
            LOG.info("match_service_to_customer: Matching service to customer")
            response = self.api.v1_extranet_b2b_matches_post(
                authorization=self.bearer_token,
                v1_extranet_b2b_matches_post_request=request_body,
            )
            LOG.info(
                "match_service_to_customer: Successfully matched service to customer with matchId: %s",
                response.match_id,
            )
            return response
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/extranet/b2b/matches"
            self._log_api_error(
                method_name="match_service_to_customer", api_url=api_url, request_body=request_body, exception=e
            )
            raise e

    def delete_data_exchange_service(self, service_id: int):
        """
        Delete a Data Exchange service.

        Args:
            service_id (int): ID of the service to delete

        Returns:
            dict: Delete response
        """
        if getattr(self, "check_mode", False):
            LOG.info("[check_mode] delete_data_exchange_service would delete service with ID: %s", service_id)
            return type("MockResponse", (), {})()
        try:
            LOG.info("delete_data_exchange_service: Deleting service with ID: %s", service_id)
            response = self.api.v1_extranets_b2b_id_delete(authorization=self.bearer_token, id=service_id)
            LOG.info("delete_data_exchange_service: Successfully deleted service with ID: %s", service_id)
            return response
        except ApiException as e:
            # Log the actual API endpoint URL for debugging
            api_url = f"{self.api.api_client.configuration.host}/v1/extranets-b2b/{service_id}"
            self._log_api_error(
                method_name="delete_data_exchange_service",
                api_url=api_url,
                path_params={"service_id": service_id},
                exception=e,
            )
            raise e

    def accept_data_exchange_service(self, match_id, acceptance_payload):
        """
        Accept a Data Exchange service invitation, via the generic extranet matches API.

        POST /v1/extranet/b2b/matches/{matchId}/consumer (bound in graphiant-sdk >=
        26.7.0 as ``v1_extranet_b2b_matches_match_id_consumer_post``) — previously the
        peering-specific ``v1_extranets_b2b_peering_consumer_match_id_post``.

        ``acceptance_payload`` is already built in the generic API's own shape by
        ``DataExchangeManager._resolve_acceptance_names_to_ids`` — {"id", "policy":
        {"sites", "consumerLanSegments", "globalObjectOps", "siteToSiteVpn" (omitted
        entirely — not even as {} — for a Graphiant customer with no vpnProfile; the API
        rejects an empty siteToSiteVpn object), "natTranslationMode" (peering_service
        only)}}. The only rename left here is top-level "id" -> "serviceId" (not
        user-facing — computed internally, never read from a config file); "customerId"
        is never sent (the customer is already identified by match_id in the URL path).

        Args:
            match_id (int): The match ID to accept
            acceptance_payload (dict): The acceptance configuration payload

        Returns:
            API response object
        """
        request_body = {"serviceId": acceptance_payload.get("id"), "policy": acceptance_payload.get("policy") or {}}

        try:
            validated = graphiant_sdk.V1ExtranetB2bMatchesMatchIdConsumerPostRequest.model_validate(request_body)
            sdk_serialized = json.dumps(validated.to_dict(), indent=2)
        except Exception as sdk_e:
            if getattr(self, "check_mode", False):
                raise ValidationError(
                    f"accept_data_exchange_service: Payload failed SDK schema validation "
                    f"for match_id={match_id}: {sdk_e}"
                ) from sdk_e
            LOG.error("accept_data_exchange_service: Could not construct SDK model for logging: %s", sdk_e)
            sdk_serialized = None

        if getattr(self, "check_mode", False):
            LOG.info(
                "[check_mode] accept_data_exchange_service would accept match_id=%s: %s",
                match_id,
                (
                    format_config_payload_for_log(json.loads(sdk_serialized))
                    if sdk_serialized is not None
                    else format_config_payload_for_log(request_body)
                ),
            )
            return type("MockResponse", (), {})()
        try:
            LOG.info("accept_data_exchange_service: Accepting match %s", match_id)
            if sdk_serialized is not None:
                LOG.info(
                    "accept_data_exchange_service: SDK-serialized payload for match %s:\n%s",
                    match_id,
                    format_config_payload_for_log(json.loads(sdk_serialized)),
                )
            response = self.api.v1_extranet_b2b_matches_match_id_consumer_post(
                authorization=self.bearer_token,
                match_id=match_id,
                v1_extranet_b2b_matches_match_id_consumer_post_request=request_body,
            )
            LOG.info("accept_data_exchange_service: Successfully accepted match %s", match_id)
            return response
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/extranet/b2b/matches/{match_id}/consumer"
            self._log_api_error(
                method_name="accept_data_exchange_service",
                api_url=api_url,
                path_params={"match_id": match_id},
                request_body=request_body,
                exception=e,
            )
            raise e

    # Local Extranet API Methods

    def create_local_extranet_policy(self, policy_config: dict) -> dict:
        """
        Create a new Local Extranet policy.

        POST /v1/extranets (bound in graphiant-sdk >= 26.7.0 as ``v1_extranets_post``).
        Unlike Data Exchange, this is single-enterprise (no producer/consumer split): a
        LAN segment (``sharedSegment``) is shared with other LAN segments
        (``targetSegments``) across sites/branches within the same tenant.

        Args:
            policy_config (dict): Policy configuration (``ManaV2ExtranetPolicyInput`` shape:
                name, type, description, sharedSegment, targetSegments, source, branches,
                hostPrefixSet, sharedPrefixes, auto, manual) with names already resolved to IDs.

        Returns:
            dict: Created policy response (contains "id").
        """
        request_body = {"policy": policy_config}
        if getattr(self, "check_mode", False):
            # Validate against the real SDK request model so schema mismatches / a too-old
            # installed graphiant-sdk surface in check mode too (see create_data_exchange_services).
            try:
                validated_payload_dict = graphiant_sdk.V1ExtranetsPostRequest.model_validate(request_body).to_dict()
            except Exception as sdk_e:
                raise ValidationError(
                    f"create_local_extranet_policy: Payload failed SDK schema validation: {sdk_e}"
                ) from sdk_e
            LOG.info(
                "[check_mode] create_local_extranet_policy would create: %s",
                json.dumps(validated_payload_dict, indent=2),
            )
            return {"id": 0}
        try:
            LOG.info("create_local_extranet_policy: Creating policy '%s'", policy_config.get("name"))
            response = self.api.v1_extranets_post(
                authorization=self.bearer_token, v1_extranets_post_request=request_body
            )
            policy_id = getattr(response, "id", None) or getattr(getattr(response, "policy", None), "id", None)
            LOG.info("create_local_extranet_policy: Successfully created policy with ID: %s", policy_id)
            result = response.model_dump(by_alias=True, exclude_none=True)
            result["id"] = policy_id
            return result
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/extranets"
            self._log_api_error(
                method_name="create_local_extranet_policy", api_url=api_url, request_body=request_body, exception=e
            )
            raise e

    def get_local_extranet_policies(self, type_filter: Optional[str] = None) -> list:
        """
        Get Local Extranet policies.

        GET /v1/extranets(?type=<type_filter>) — called via a raw API request rather than the
        SDK-bound ``v1_extranets_get``, which takes no query parameters at all.

        Args:
            type_filter (str, optional): When given, passed through as the ``type`` query
                param (e.g. ``"enterprise"``, matching the portal UI's own "Local Services >
                Extranet" list view, confirmed via its browser network request). When None
                (the default), no filter is applied and every policy is returned regardless of
                its ``type`` value.

                Deliberately NOT the default for lookups used by create/update/delete's
                idempotency checks (get_local_extranet_policy_by_name): a policy created with
                an unexpected/legacy ``type`` value would be invisible to a filtered lookup,
                while still physically existing and blocking a fresh create on the same name
                via the backend's (enterpriseId, name) uniqueness constraint — an unrecoverable
                deadlock (can't create: name taken; can't find-to-delete: filtered out).
                Use type_filter="enterprise" only for display purposes (get_policies_summary),
                where matching the portal UI's own view is the actual goal.

        Returns:
            list: List of ManaV2ExtranetPolicy entries (empty list if none found).
        """
        api_url = f"{self.api.api_client.configuration.host}/v1/extranets"
        query_params = {"type": type_filter} if type_filter else {}
        try:
            LOG.info("get_local_extranet_policies: Retrieving Local Extranet policies (type_filter=%s)", type_filter)
            api_client = self.api.api_client
            method, url, header_params, body, post_params = api_client.param_serialize(
                "GET",
                "/v1/extranets",
                query_params=query_params,
                header_params={
                    "Authorization": self.bearer_token,
                    "Accept": "application/json",
                },
                body=None,
            )
            response_data = api_client.call_api(method, url, header_params, body, post_params)
            response_data.read()
            self._raise_for_raw_status(response_data)
            raw = json.loads(response_data.data)
            policies = [graphiant_sdk.ManaV2ExtranetPolicy.model_validate(item) for item in raw.get("policies") or []]
            LOG.info("get_local_extranet_policies: Successfully retrieved %s policies", len(policies))
            return policies
        except ApiException as e:
            self._log_api_error(method_name="get_local_extranet_policies", api_url=api_url, exception=e)
            return []

    def get_local_extranet_policy_by_name(self, policy_name: str):
        """
        Get a specific Local Extranet policy by name.

        Args:
            policy_name (str): Name of the policy to retrieve

        Returns:
            ManaV2ExtranetPolicy or None: Policy if found, None otherwise.
        """
        try:
            LOG.info("get_local_extranet_policy_by_name: Looking for policy '%s'", policy_name)
            policies = self.get_local_extranet_policies()
            for policy in policies:
                if policy.name == policy_name:
                    LOG.info("get_local_extranet_policy_by_name: Found policy '%s' with ID: %s", policy_name, policy.id)
                    return policy
            LOG.info("get_local_extranet_policy_by_name: Policy '%s' not found", policy_name)
            return None
        except Exception as e:
            LOG.error("get_local_extranet_policy_by_name: Error finding policy '%s': %s", policy_name, e)
            return None

    def get_local_extranet_policy_details(self, policy_id: int) -> dict:
        """
        Get detailed information about a specific Local Extranet policy.

        GET /v1/extranets/{id} (bound as ``v1_extranets_id_get``).

        Args:
            policy_id (int): ID of the policy to retrieve

        Returns:
            dict: Policy details (``policy`` object, e.g. sharedSegment/targetSegments
                expanded to full LAN segment objects rather than bare IDs).
        """
        try:
            LOG.info("get_local_extranet_policy_details: Retrieving policy ID %s", policy_id)
            response = self.api.v1_extranets_id_get(authorization=self.bearer_token, id=policy_id)
            policy = response.policy.to_dict() if response and response.policy else {}
            LOG.info("get_local_extranet_policy_details: Successfully retrieved policy ID %s", policy_id)
            return policy
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/extranets/{policy_id}"
            self._log_api_error(
                method_name="get_local_extranet_policy_details",
                api_url=api_url,
                path_params={"id": policy_id},
                exception=e,
            )
            raise e

    def edit_local_extranet_policy(self, policy_id: int, policy_config: dict) -> dict:
        """
        Update an existing Local Extranet policy.

        PUT /v1/extranets/{id} — called via a raw API request rather than the SDK-bound
        ``v1_extranets_id_put``. That method's ``ManaV2ExtranetPolicyInput.type`` field is
        typed ``StrictStr``, so the typed call can only ever send ``type`` as a JSON string
        (or omit it). A live capture of the portal UI's own successful update request showed
        ``"type": 2`` as a genuine JSON *integer* — sending the string ``"2"`` (or
        ``"enterprise"``) failed with a backend foreign-key constraint violation
        (``extranet_policy_type_fkey``), and omitting ``type`` entirely failed the exact same
        way. Only a real JSON int satisfies the backend's update path, which this raw call
        can send (the underlying ``ApiClient.rest_client.request`` does a plain
        ``json.dumps(body)`` when Content-Type is JSON, preserving a Python ``int`` as a JSON
        number) but the pydantic-typed SDK method cannot.

        Args:
            policy_id (int): ID of the policy to update
            policy_config (dict): Full desired policy configuration (names already resolved
                to IDs). ``type`` is expected to already be the Python int ``2``, not a
                string — see ``local_extranet_manager._resolve_policy_ids``.

        Returns:
            dict: Updated policy response (contains "id").
        """
        request_body = {"policy": policy_config}
        api_url = f"{self.api.api_client.configuration.host}/v1/extranets/{policy_id}"
        if getattr(self, "check_mode", False):
            LOG.info(
                "[check_mode] edit_local_extranet_policy would update policy ID %s: %s",
                policy_id,
                json.dumps(request_body, indent=2),
            )
            return {"id": policy_id}
        try:
            LOG.info("edit_local_extranet_policy: Updating policy ID %s", policy_id)
            api_client = self.api.api_client
            method, url, header_params, body, post_params = api_client.param_serialize(
                "PUT",
                "/v1/extranets/{id}",
                path_params={"id": policy_id},
                header_params={
                    "Authorization": self.bearer_token,
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
                body=request_body,
            )
            response_data = api_client.call_api(method, url, header_params, body, post_params)
            response_data.read()
            self._raise_for_raw_status(response_data)
            result = json.loads(response_data.data) if response_data.data else {}
            result["id"] = policy_id
            LOG.info("edit_local_extranet_policy: Successfully updated policy ID %s", policy_id)
            return result
        except ApiException as e:
            self._log_api_error(
                method_name="edit_local_extranet_policy",
                api_url=api_url,
                path_params={"id": policy_id},
                request_body=request_body,
                exception=e,
            )
            raise e

    def delete_local_extranet_policy(self, policy_id: int):
        """
        Delete a Local Extranet policy.

        DELETE /v1/extranets/{id} (bound as ``v1_extranets_id_delete``).

        Args:
            policy_id (int): ID of the policy to delete

        Returns:
            API response (contains affected device statuses).
        """
        if getattr(self, "check_mode", False):
            LOG.info("[check_mode] delete_local_extranet_policy would delete policy with ID: %s", policy_id)
            return type("MockResponse", (), {})()
        try:
            LOG.info("delete_local_extranet_policy: Deleting policy with ID: %s", policy_id)
            response = self.api.v1_extranets_id_delete(authorization=self.bearer_token, id=policy_id)
            LOG.info("delete_local_extranet_policy: Successfully deleted policy with ID: %s", policy_id)
            return response
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/extranets/{policy_id}"
            self._log_api_error(
                method_name="delete_local_extranet_policy",
                api_url=api_url,
                path_params={"id": policy_id},
                exception=e,
            )
            raise e

    def apply_local_extranet_policy(self, policy_id: int, target_device_ids: Optional[list] = None) -> dict:
        """
        Push a Local Extranet policy to devices.

        POST /v1/extranets/{id}/apply (bound as ``v1_extranets_id_apply_post``).

        Args:
            policy_id (int): ID of the policy to apply
            target_device_ids (list, optional): Device IDs to push to. When omitted/empty,
                ``targetDevices`` is left out of the request body and the API applies the
                policy to all applicable devices (source/branch sites) on its own.

        Returns:
            dict: Response containing per-device status and a jobId.
        """
        request_body = {"targetDevices": target_device_ids} if target_device_ids else {}
        if getattr(self, "check_mode", False):
            LOG.info(
                "[check_mode] apply_local_extranet_policy would apply policy ID %s: %s",
                policy_id,
                json.dumps(request_body, indent=2),
            )
            return {"devices": [], "jobId": 0}
        try:
            LOG.info("apply_local_extranet_policy: Applying policy ID %s", policy_id)
            response = self.api.v1_extranets_id_apply_post(
                authorization=self.bearer_token, id=policy_id, v1_extranets_id_apply_post_request=request_body
            )
            LOG.info("apply_local_extranet_policy: Successfully applied policy ID %s", policy_id)
            return response.model_dump(by_alias=True, exclude_none=True)
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/extranets/{policy_id}/apply"
            self._log_api_error(
                method_name="apply_local_extranet_policy",
                api_url=api_url,
                path_params={"id": policy_id},
                request_body=request_body,
                exception=e,
            )
            raise e

    def get_local_extranet_policy_device_status(self, policy_id: int) -> list:
        """
        Get per-device push/rollout status for a Local Extranet policy.

        GET /v1/extranets/{id}/status (bound as ``v1_extranets_id_status_get``).

        Args:
            policy_id (int): ID of the policy

        Returns:
            list: ManaV2ExtranetDeviceStatus entries (empty list if none found).
        """
        try:
            LOG.info("get_local_extranet_policy_device_status: Retrieving device status for policy ID %s", policy_id)
            response = self.api.v1_extranets_id_status_get(authorization=self.bearer_token, id=policy_id)
            devices = response.devices if response and response.devices else []
            LOG.info("get_local_extranet_policy_device_status: Retrieved status for %s device(s)", len(devices))
            return devices
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/extranets/{policy_id}/status"
            self._log_api_error(
                method_name="get_local_extranet_policy_device_status",
                api_url=api_url,
                path_params={"id": policy_id},
                exception=e,
            )
            raise e

    def get_local_extranet_lan_segments_usage(
        self, policy_id: Optional[int] = None, is_provider: Optional[bool] = None
    ):
        """
        Get LAN segment usage/monitoring info for Local Extranet.

        GET /v1/extranets/monitoring/lan-segments (bound as
        ``v1_extranets_monitoring_lan_segments_get``).

        Args:
            policy_id (int, optional): Extranet policy ID to filter by.
            is_provider (bool, optional): Provider vs consumer view.

        Returns:
            API response object with a ``vrfs`` list.
        """
        try:
            LOG.info("get_local_extranet_lan_segments_usage: Retrieving LAN segment usage (policy_id=%s)", policy_id)
            response = self.api.v1_extranets_monitoring_lan_segments_get(
                authorization=self.bearer_token, id=policy_id, is_provider=is_provider
            )
            LOG.info("get_local_extranet_lan_segments_usage: Successfully retrieved LAN segment usage")
            return response
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/extranets/monitoring/lan-segments"
            self._log_api_error(
                method_name="get_local_extranet_lan_segments_usage",
                api_url=api_url,
                query_params={"id": policy_id, "is_provider": is_provider},
                exception=e,
            )
            raise e

    def get_local_extranet_nat_usage(self, policy_id: int):
        """
        Get NAT pool usage/monitoring info for a Local Extranet policy.

        GET /v1/extranets/monitoring/nat-usage (bound as ``v1_extranets_monitoring_nat_usage_get``).

        Args:
            policy_id (int): Extranet policy ID.

        Returns:
            API response object with allocatedCount/usageCount/allocations.
        """
        try:
            LOG.info("get_local_extranet_nat_usage: Retrieving NAT usage for policy ID %s", policy_id)
            response = self.api.v1_extranets_monitoring_nat_usage_get(authorization=self.bearer_token, id=policy_id)
            LOG.info("get_local_extranet_nat_usage: Successfully retrieved NAT usage for policy ID %s", policy_id)
            return response
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/extranets/monitoring/nat-usage"
            self._log_api_error(
                method_name="get_local_extranet_nat_usage",
                api_url=api_url,
                path_params={"id": policy_id},
                exception=e,
            )
            raise e

    def create_public_vif_service(self, service_config: dict) -> dict:
        """
        Create a new gateway Public VIF service ("local data exchange service").

        POST /v1/pvif (bound in graphiant-sdk >= 26.7.0 as ``v1_pvif_post``). A Public VIF
        service is a flat, single-resource CRUD object (an ``id``) hosted entirely on
        Graphiant-managed gateway appliances in a chosen region/storage provider — unlike
        Local Extranet/Data Exchange there is no separate apply/rollout step.

        Args:
            service_config (dict): Service configuration (``ManaV2PublicVifGatewayWriteRequest``
                shape: serviceName, lanSegmentId, regionId, storageProvider,
                consumerLanSegments, gatewayBgpNeighbors, natPrefixStrategy, optional
                coveringPrefixes/advertisement) with names already resolved to IDs.

        Returns:
            dict: Created service response (contains "id").
        """
        api_url = f"{self.api.api_client.configuration.host}/v1/pvif"
        if getattr(self, "check_mode", False):
            # Validate against the real SDK request model so schema mismatches / a too-old
            # installed graphiant-sdk surface in check mode too (see create_local_extranet_policy).
            try:
                validated_payload_dict = graphiant_sdk.V1PvifPostRequest.model_validate(service_config).to_dict()
            except Exception as sdk_e:
                raise ValidationError(
                    f"create_public_vif_service: Payload failed SDK schema validation: {sdk_e}"
                ) from sdk_e
            LOG.info(
                "[check_mode] create_public_vif_service would create: %s",
                json.dumps(validated_payload_dict, indent=2),
            )
            return {"id": 0}
        try:
            LOG.info("create_public_vif_service: Creating service '%s'", service_config.get("serviceName"))
            response = self.api.v1_pvif_post(authorization=self.bearer_token, v1_pvif_post_request=service_config)
            result = response.model_dump(by_alias=True, exclude_none=True)
            LOG.info("create_public_vif_service: Successfully created service with ID: %s", result.get("id"))
            return result
        except ApiException as e:
            self._log_api_error(
                method_name="create_public_vif_service", api_url=api_url, request_body=service_config, exception=e
            )
            raise e

    def get_public_vif_services_summary(self) -> list:
        """
        Get summary of all gateway Public VIF services.

        GET /v1/pvif/summary (bound as ``v1_pvif_summary_get``).

        Returns:
            list: ManaV2PublicVifSummary entries (empty list if none found).
        """
        api_url = f"{self.api.api_client.configuration.host}/v1/pvif/summary"
        try:
            LOG.info("get_public_vif_services_summary: Retrieving Public VIF services summary")
            response = self.api.v1_pvif_summary_get(authorization=self.bearer_token)
            summary = response.summary if response and response.summary else []
            LOG.info("get_public_vif_services_summary: Successfully retrieved %s service(s)", len(summary))
            return summary
        except ApiException as e:
            self._log_api_error(method_name="get_public_vif_services_summary", api_url=api_url, exception=e)
            return []

    def get_public_vif_service_by_name(self, service_name: str):
        """
        Find a gateway Public VIF service by name via the summary list.

        Args:
            service_name (str): Name of the service to retrieve.

        Returns:
            ManaV2PublicVifSummary or None: Matching summary entry if found, None otherwise.
        """
        try:
            LOG.info("get_public_vif_service_by_name: Looking for service '%s'", service_name)
            for service in self.get_public_vif_services_summary():
                if service.service_name == service_name:
                    LOG.info("get_public_vif_service_by_name: Found service '%s' with ID: %s", service_name, service.id)
                    return service
            LOG.info("get_public_vif_service_by_name: Service '%s' not found", service_name)
            return None
        except Exception as e:
            LOG.error("get_public_vif_service_by_name: Error finding service '%s': %s", service_name, e)
            return None

    def get_public_vif_service_details(self, service_id: int) -> dict:
        """
        Get detailed configuration for a specific gateway Public VIF service.

        GET /v1/pvif/{id}/details (bound as ``v1_pvif_id_details_get``).

        Args:
            service_id (int): ID of the service to retrieve.

        Returns:
            dict: Service details.
        """
        try:
            LOG.info("get_public_vif_service_details: Retrieving service ID %s", service_id)
            response = self.api.v1_pvif_id_details_get(authorization=self.bearer_token, id=service_id)
            details = response.model_dump(by_alias=True, exclude_none=True) if response else {}
            LOG.info("get_public_vif_service_details: Successfully retrieved service ID %s", service_id)
            return details
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/pvif/{service_id}/details"
            self._log_api_error(
                method_name="get_public_vif_service_details",
                api_url=api_url,
                path_params={"id": service_id},
                exception=e,
            )
            raise e

    def edit_public_vif_service(self, service_id: int, service_config: dict) -> dict:
        """
        Update an existing gateway Public VIF service.

        PUT /v1/pvif/{id} (bound as ``v1_pvif_id_put``).

        Args:
            service_id (int): ID of the service to update.
            service_config (dict): Full desired service configuration (names already
                resolved to IDs) — becomes the ``configuration`` body of ``V1PvifIdPutRequest``.

        Returns:
            dict: Updated service response (contains "id").
        """
        request_body = {"configuration": service_config}
        api_url = f"{self.api.api_client.configuration.host}/v1/pvif/{service_id}"
        if getattr(self, "check_mode", False):
            try:
                validated_payload_dict = graphiant_sdk.V1PvifIdPutRequest.model_validate(request_body).to_dict()
            except Exception as sdk_e:
                raise ValidationError(
                    f"edit_public_vif_service: Payload failed SDK schema validation: {sdk_e}"
                ) from sdk_e
            LOG.info(
                "[check_mode] edit_public_vif_service would update service ID %s: %s",
                service_id,
                json.dumps(validated_payload_dict, indent=2),
            )
            return {"id": service_id}
        try:
            LOG.info("edit_public_vif_service: Updating service ID %s", service_id)
            response = self.api.v1_pvif_id_put(
                authorization=self.bearer_token, id=service_id, v1_pvif_id_put_request=request_body
            )
            result = response.model_dump(by_alias=True, exclude_none=True)
            result["id"] = service_id
            LOG.info("edit_public_vif_service: Successfully updated service ID %s", service_id)
            return result
        except ApiException as e:
            self._log_api_error(
                method_name="edit_public_vif_service",
                api_url=api_url,
                path_params={"id": service_id},
                request_body=request_body,
                exception=e,
            )
            raise e

    def delete_public_vif_service(self, service_id: int):
        """
        Delete a gateway Public VIF service.

        DELETE /v1/pvif/{id} (bound as ``v1_pvif_id_delete``).

        Args:
            service_id (int): ID of the service to delete.

        Returns:
            API response.
        """
        if getattr(self, "check_mode", False):
            LOG.info("[check_mode] delete_public_vif_service would delete service with ID: %s", service_id)
            return type("MockResponse", (), {})()
        try:
            LOG.info("delete_public_vif_service: Deleting service with ID: %s", service_id)
            response = self.api.v1_pvif_id_delete(authorization=self.bearer_token, id=service_id)
            LOG.info("delete_public_vif_service: Successfully deleted service with ID: %s", service_id)
            return response
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/pvif/{service_id}"
            self._log_api_error(
                method_name="delete_public_vif_service",
                api_url=api_url,
                path_params={"id": service_id},
                exception=e,
            )
            raise e

    def get_public_vif_gateways(self, region_id: int, storage_provider: str) -> list:
        """
        List Graphiant-managed gateway appliances provisioned for a region/storage provider.

        GET /v1/regions/{region_id}/gateways?regionId=<region_id>&storageProvider=<storage_provider>
        (bound as ``v1_regions_region_id_gateways_get``). Used to validate that a Public VIF
        service's ``gatewayBgpNeighbors`` device IDs are actual gateway appliances available
        for that service's region/storage provider, rather than failing confusingly at the API.

        Args:
            region_id (int): Graphiant region ID.
            storage_provider (str): Storage provider (e.g. "AWS").

        Returns:
            list: V1RegionsRegionIdGatewaysGetResponseGateway entries (``device_id``,
                ``hostname``); empty list if none are provisioned.
        """
        api_url = f"{self.api.api_client.configuration.host}/v1/regions/{region_id}/gateways"
        try:
            LOG.info(
                "get_public_vif_gateways: Retrieving gateway appliances for region %s / storage provider %s",
                region_id,
                storage_provider,
            )
            response = self.api.v1_regions_region_id_gateways_get(
                authorization=self.bearer_token, region_id=region_id, storage_provider=storage_provider
            )
            gateways = response.gateways if response and response.gateways else []
            LOG.info("get_public_vif_gateways: Found %s gateway appliance(s)", len(gateways))
            return gateways
        except ApiException as e:
            self._log_api_error(
                method_name="get_public_vif_gateways",
                api_url=api_url,
                query_params={"regionId": region_id, "storageProvider": storage_provider},
                exception=e,
            )
            raise e

    def get_lan_segments_for_gateways(self, device_ids: list, gateway_cloud_provider: str) -> list:
        """
        Get LAN segments (VRFs) configured on a specific set of gateway devices for a storage
        provider.

        GET /v1/lan-segments?deviceIds[0]=<id>&deviceIds[1]=<id>&...&gatewayCloudProvider=<provider>
        — called via a raw API request rather than the SDK-bound ``v1_lan_segments_get``: that
        method serializes ``device_ids=[...]`` using collection format ``"multi"`` (bare
        repeated ``deviceIds=<id>`` query keys), which the live backend rejects for this
        endpoint — the same ``"multi"`` vs indexed-bracket rejection already documented for
        ``get_lan_segment_site_device_map``. The backend only accepts the indexed-bracket form
        ``deviceIds[0]=<id>`` used here.

        Used to validate that a Public VIF service's producer ``lanSegment`` is actually
        configured on the ``gatewayBgpNeighbors`` devices for the service's storage provider,
        rather than merely existing somewhere else in the tenant.

        Args:
            device_ids (list): Gateway appliance device IDs.
            gateway_cloud_provider (str): Storage provider (e.g. "AWS").

        Returns:
            list: ManaV2Vrf entries (``id``, ``name``, ...); empty list if none found.
        """
        api_url = f"{self.api.api_client.configuration.host}/v1/lan-segments"
        query_params = {f"deviceIds[{i}]": device_id for i, device_id in enumerate(device_ids)}
        query_params["gatewayCloudProvider"] = gateway_cloud_provider
        try:
            LOG.info(
                "get_lan_segments_for_gateways: Retrieving LAN segments for devices %s / provider %s",
                device_ids,
                gateway_cloud_provider,
            )
            api_client = self.api.api_client
            method, url, header_params, body, post_params = api_client.param_serialize(
                "GET",
                "/v1/lan-segments",
                query_params=query_params,
                header_params={
                    "Authorization": self.bearer_token,
                    "Accept": "application/json",
                },
                body=None,
            )
            response_data = api_client.call_api(method, url, header_params, body, post_params)
            response_data.read()
            self._raise_for_raw_status(response_data)
            raw = json.loads(response_data.data)
            segments = [graphiant_sdk.ManaV2Vrf.model_validate(item) for item in raw.get("segments") or []]
            LOG.info("get_lan_segments_for_gateways: Found %s LAN segment(s)", len(segments))
            return segments
        except ApiException as e:
            self._log_api_error(
                method_name="get_lan_segments_for_gateways",
                api_url=api_url,
                query_params=query_params,
                exception=e,
            )
            raise e

    def get_ipsec_inside_subnet(self, region_id, lan_segment_id, address_family):
        """
        Get IPSec inside subnet for a specific region and LAN segment.

        Args:
            region_id (int): The region ID
            lan_segment_id (int): The LAN segment ID (VRF)
            address_family (str): Either 'ipv4' or 'ipv6'

        Returns:
            str or None: The inside subnet CIDR, or None if failed
        """
        try:
            LOG.info(
                "get_ipsec_inside_subnet: Getting %s subnet for region %s, LAN segment %s",
                address_family,
                region_id,
                lan_segment_id,
            )
            response = self.api.v1_gateways_ipsec_regions_region_id_vrfs_vrf_id_inside_subnet_get(
                authorization=self.bearer_token,
                region_id=region_id,
                vrf_id=lan_segment_id,
                address_family=address_family,
            )

            if address_family == "ipv4":
                subnet = getattr(response, "ipv4_subnet", None)
            else:  # ipv6
                subnet = getattr(response, "ipv6_subnet", None)

            LOG.info("get_ipsec_inside_subnet: Retrieved %s subnet: %s", address_family, subnet)
            return subnet
        except ApiException as e:
            api_url = (
                f"{self.api.api_client.configuration.host}/v1/gateways/ipsec/regions/"
                f"{region_id}/vrfs/{lan_segment_id}/inside-subnet"
            )
            self._log_api_error(
                method_name="get_ipsec_inside_subnet",
                api_url=api_url,
                query_params={"addressFamily": address_family},
                exception=e,
            )
            return None
        except Exception as e:
            LOG.error("get_ipsec_inside_subnet: Unexpected error: %s", e)
            return None

    def get_preshared_key(self):
        """
        Get a preshared key for IPSec tunnels.

        Returns:
            str or None: The preshared key, or None if failed
        """
        try:
            LOG.info("get_preshared_key: Getting preshared key")
            response = self.api.v1_presharedkey_get(authorization=self.bearer_token)
            psk = getattr(response, "presharedkey", None)
            LOG.info("get_preshared_key: Retrieved preshared key")
            return psk
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/presharedkey"
            self._log_api_error(method_name="get_preshared_key", api_url=api_url, exception=e)
            return None
        except Exception as e:
            LOG.error("get_preshared_key: Unexpected error: %s", e)
            return None

    def get_gateway_summary(self):
        """
        Get gateway summary information.

        Returns:
            API response object
        """
        try:
            LOG.info("get_gateway_summary: Retrieving gateway summary")
            response = self.api.v1_gateways_summary_get(authorization=self.bearer_token)
            LOG.info("get_gateway_summary: Successfully retrieved gateway summary")
            return response
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/gateways/summary"
            self._log_api_error(method_name="get_gateway_summary", api_url=api_url, exception=e)
            raise e

    def get_gateway_details(self, gateway_id):
        """
        Get detailed gateway information.

        Args:
            gateway_id (int): The gateway ID

        Returns:
            API response object
        """
        try:
            LOG.info("get_gateway_details: Retrieving details for gateway %s", gateway_id)
            response = self.api.v1_gateways_id_details_get(authorization=self.bearer_token, id=gateway_id)
            LOG.info("get_gateway_details: Successfully retrieved details for gateway %s", gateway_id)
            return response
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/gateways/{gateway_id}/details"
            self._log_api_error(
                method_name="get_gateway_details", api_url=api_url, path_params={"gateway_id": gateway_id}, exception=e
            )
            raise e

    def get_service_health(self, service_id, is_provider=False):
        """
        Get service health monitoring information.

        Args:
            service_id (int): The service ID
            is_provider (bool): Whether this is a provider view

        Returns:
            API response object
        """
        try:
            LOG.info("get_service_health: Retrieving health for service %s", service_id)
            # Create the proper request object
            health_request = graphiant_sdk.V1ExtranetB2bMonitoringPeeringServiceServiceHealthPostRequest(
                id=service_id, is_provider=is_provider
            )
            response = self.api.v1_extranet_b2b_monitoring_peering_service_service_health_post(
                authorization=self.bearer_token,
                v1_extranet_b2b_monitoring_peering_service_service_health_post_request=health_request,
            )
            LOG.info("get_service_health: Successfully retrieved health for service %s", service_id)
            return response
        except ApiException as e:
            api_url = (
                f"{self.api.api_client.configuration.host}/"
                f"v1/extranet-b2b-monitoring/peering-service/service-health"
            )
            self._log_api_error(
                method_name="get_service_health", api_url=api_url, path_params={"service_id": service_id}, exception=e
            )
            raise e

    def get_regions(self):
        """
        Get all available regions from the API.

        Returns:
            list: List of region objects with id and name
        """
        try:
            LOG.info("get_regions: Retrieving regions from API")
            response = self.api.v1_regions_get(authorization=self.bearer_token)
            LOG.info("get_regions: Successfully retrieved %s regions", len(response.regions))
            return response.regions
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/regions"
            self._log_api_error(method_name="get_regions", api_url=api_url, exception=e)
            return None

    def get_region_id_by_name(self, region_name):
        """
        Get region ID by region name using the API.

        Args:
            region_name (str): Region name to look up

        Returns:
            int: Region ID if found, None otherwise
        """
        try:
            regions = self.get_regions()
            if not regions:
                LOG.warning("get_region_id_by_name: No regions available")
                return None

            for region in regions:
                if region.name == region_name:
                    LOG.info("get_region_id_by_name: Found region '%s' with ID %s", region_name, region.id)
                    return region.id

            # Log available regions for debugging
            available_regions = [region.name for region in regions]
            LOG.warning(
                "get_region_id_by_name: Region '%s' not found. Available regions: %s", region_name, available_regions
            )
            return None
        except Exception as e:
            LOG.error("get_region_id_by_name: Failed to get region ID for '%s': %s", region_name, e)
            return None

    def get_global_ipsec_profiles(self):
        """
        Get all global IPsec (VPN) profiles from the portal.

        Returns:
            dict: Dictionary mapping VPN profile names to their configurations, or empty dict if failed
        """
        try:
            LOG.info("get_global_ipsec_profiles: Retrieving all global IPsec profiles")
            response = self.api.v1_global_ipsec_profile_get(authorization=self.bearer_token)
            profiles = {}
            ipsec_profiles = None
            if hasattr(response, "ipsec_profiles"):
                ipsec_profiles = response.ipsec_profiles

            if ipsec_profiles:
                for profile_entry in ipsec_profiles:
                    profile_name = None
                    if hasattr(profile_entry, "ipsec_profile_name"):
                        profile_name = profile_entry.ipsec_profile_name
                    if profile_name:
                        profiles[profile_name] = profile_entry
                        LOG.debug("get_global_ipsec_profiles: Found VPN profile '%s'", profile_name)

                LOG.info("get_global_ipsec_profiles: Successfully retrieved %s VPN profiles", len(profiles))
                return profiles
            else:
                LOG.info("get_global_ipsec_profiles: No VPN profiles found in response")
                return {}
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/global/ipsec-profile"
            self._log_api_error(method_name="get_global_ipsec_profiles", api_url=api_url, exception=e)
            return {}
        except Exception as e:
            LOG.error("get_global_ipsec_profiles: Unexpected error: %s", e)
            return {}

    def get_device_info(self, device_id: int):
        """
        Get device information.

        Args:
            device_id (int): The device ID

        Returns:
            API response object
        """
        try:
            LOG.info("get_device_info: Retrieving information for device ID %s", device_id)
            response = self.api.v1_devices_device_id_get(authorization=self.bearer_token, device_id=device_id)
            LOG.info("get_device_info: Successfully retrieved information for device ID %s", device_id)
            return response
        except ApiException as e:
            api_url = f"{self.api.api_client.configuration.host}/v1/devices/{device_id}"
            self._log_api_error(
                method_name="get_device_info", api_url=api_url, path_params={"device_id": device_id}, exception=e
            )
            return None

    def get_macsec_status(self, device_id: int):
        """
        Get MACsec monitoring status for a device.

        GET /v2/monitoring/macsec/{device_id}/status

        Args:
            device_id (int): The device ID

        Returns:
            dict or SDK response object with macsecStatuses list
        """
        api_url = f"{self.api.api_client.configuration.host}/v2/monitoring/macsec/{device_id}/status"
        try:
            LOG.info("get_macsec_status: Retrieving MACsec status for device ID %s", device_id)
            method = getattr(self.api, "v2_monitoring_macsec_device_id_status_get", None)
            if callable(method):
                response = method(authorization=self.bearer_token, device_id=device_id)
                LOG.info("get_macsec_status: Successfully retrieved MACsec status for device ID %s", device_id)
                return response
            response_data = self.api.api_client.call_api(
                resource_path="/v2/monitoring/macsec/{device_id}/status",
                method="GET",
                path_params={"device_id": device_id},
                header_params={"Authorization": self.bearer_token},
                response_types_map={200: "dict"},
                _request_timeout=None,
            )
            LOG.info("get_macsec_status: Successfully retrieved MACsec status for device ID %s", device_id)
            return response_data
        except ApiException as e:
            self._log_api_error(
                method_name="get_macsec_status",
                api_url=api_url,
                path_params={"device_id": device_id},
                exception=e,
            )
            raise APIError(
                f"get_macsec_status: Failed to retrieve MACsec status for device_id={device_id}. Exception: {e}"
            )

    # -------------------------------------------------------------------------
    # Data Assurance
    # -------------------------------------------------------------------------

    def get_data_assurance_flex_algos(self) -> list:
        """
        List all available Data Assurance flex-algo entries for the current enterprise.

        GET /v1/data/assurance/flex-algos

        Returns:
            list: V1DataAssuranceFlexAlgosGetResponseEntry entries (empty list on error).
        """
        api_url = f"{self.api.api_client.configuration.host}/v1/data/assurance/flex-algos"
        try:
            LOG.info("get_data_assurance_flex_algos: Retrieving available flex-algos")
            response = self.api.v1_data_assurance_flex_algos_get(authorization=self.bearer_token)
            entries = response.entries or [] if response else []
            LOG.info("get_data_assurance_flex_algos: Retrieved %s flex-algos", len(entries))
            return entries
        except ApiException as e:
            self._log_api_error(method_name="get_data_assurance_flex_algos", api_url=api_url, exception=e)
            return []

    def get_data_assurance_policies(self) -> list:
        """
        List all Data Assurance policies for the current enterprise.

        GET /v1/data/assurance/assurances/global

        Returns:
            list: V1DataAssuranceAssurancesGlobalGetResponseRow entries (empty list on error).
        """
        api_url = f"{self.api.api_client.configuration.host}/v1/data/assurance/assurances/global"
        try:
            LOG.info("get_data_assurance_policies: Retrieving all Data Assurance policies")
            response = self.api.v1_data_assurance_assurances_global_get(authorization=self.bearer_token)
            rows = response.rows or [] if response else []
            LOG.info("get_data_assurance_policies: Retrieved %s policies", len(rows))
            return rows
        except ApiException as e:
            self._log_api_error(method_name="get_data_assurance_policies", api_url=api_url, exception=e)
            return []

    def get_data_assurance_policy_config(self, assurance_id: int):
        """
        Get the full ManaV2AssuranceConfig for a specific Data Assurance policy.

        GET /v1/data/assurance/assurances/global/{id}

        Args:
            assurance_id (int): The assurance policy ID.

        Returns:
            ManaV2AssuranceConfig or None if not found.
        """
        api_url = f"{self.api.api_client.configuration.host}/v1/data/assurance/assurances/global/{assurance_id}"
        try:
            LOG.info("get_data_assurance_policy_config: Fetching config for assurance ID %s", assurance_id)
            response = self.api.v1_data_assurance_assurances_global_id_get(
                authorization=self.bearer_token, id=assurance_id
            )
            config = response.config if response else None
            LOG.info("get_data_assurance_policy_config: Retrieved config for assurance ID %s", assurance_id)
            return config
        except ApiException as e:
            self._log_api_error(
                method_name="get_data_assurance_policy_config",
                api_url=api_url,
                path_params={"id": assurance_id},
                exception=e,
            )
            return None

    def create_data_assurance_policy(self, config: dict) -> dict:
        """
        Create a new Data Assurance policy.

        POST /v1/data/assurance/assurances/global

        Args:
            config (dict): ManaV2AssuranceConfig fields (name, apps, flexAlgo,
                lanNames, siteListId, useAllSites).

        Returns:
            dict: Response containing ``assuranceId``.
        """
        request_body = {"config": config}
        api_url = f"{self.api.api_client.configuration.host}/v1/data/assurance/assurances/global"
        if getattr(self, "check_mode", False):
            try:
                validated = graphiant_sdk.V1DataAssuranceAssurancesGlobalPostRequest.model_validate(
                    request_body
                ).to_dict()
            except Exception as sdk_e:
                raise ValidationError(
                    f"create_data_assurance_policy: Payload failed SDK schema validation: {sdk_e}"
                ) from sdk_e
            LOG.info(
                "[check_mode] create_data_assurance_policy would create: %s",
                json.dumps(validated, indent=2),
            )
            return {"assuranceId": 0}
        try:
            LOG.info("create_data_assurance_policy: Creating policy '%s'", config.get("name"))
            response = self.api.v1_data_assurance_assurances_global_post(
                authorization=self.bearer_token,
                v1_data_assurance_assurances_global_post_request=request_body,
            )
            assurance_id = getattr(response, "assurance_id", None) or getattr(response, "assuranceId", None)
            LOG.info("create_data_assurance_policy: Created policy with ID %s", assurance_id)
            return response.to_dict() if hasattr(response, "to_dict") else {"assuranceId": assurance_id}
        except ApiException as e:
            self._log_api_error(
                method_name="create_data_assurance_policy",
                api_url=api_url,
                request_body=request_body,
                exception=e,
            )
            raise e

    def update_data_assurance_policy(self, assurance_id: int, config: dict) -> dict:
        """
        Overwrite an existing Data Assurance policy.

        PUT /v1/data/assurance/assurances/global/{id}

        Args:
            assurance_id (int): The assurance policy ID.
            config (dict): Full ManaV2AssuranceConfig replacement payload.

        Returns:
            dict: Response (may contain ``unsyncedDeviceNames``).
        """
        request_body = {"config": config}
        api_url = f"{self.api.api_client.configuration.host}/v1/data/assurance/assurances/global/{assurance_id}"
        if getattr(self, "check_mode", False):
            LOG.info(
                "[check_mode] update_data_assurance_policy would update ID %s: %s",
                assurance_id,
                json.dumps(request_body, indent=2),
            )
            return {}
        try:
            LOG.info("update_data_assurance_policy: Updating policy ID %s", assurance_id)
            response = self.api.v1_data_assurance_assurances_global_id_put(
                authorization=self.bearer_token,
                id=assurance_id,
                v1_data_assurance_assurances_global_id_put_request=request_body,
            )
            LOG.info("update_data_assurance_policy: Successfully updated policy ID %s", assurance_id)
            return response.to_dict() if hasattr(response, "to_dict") else {}
        except ApiException as e:
            self._log_api_error(
                method_name="update_data_assurance_policy",
                api_url=api_url,
                path_params={"id": assurance_id},
                request_body=request_body,
                exception=e,
            )
            raise e

    def delete_data_assurance_policy(self, assurance_id: int) -> None:
        """
        Delete a Data Assurance policy by ID.

        DELETE /v1/data/assurance/assurances/global/{id}

        Args:
            assurance_id (int): The assurance policy ID.
        """
        api_url = f"{self.api.api_client.configuration.host}/v1/data/assurance/assurances/global/{assurance_id}"
        if getattr(self, "check_mode", False):
            LOG.info("[check_mode] delete_data_assurance_policy would delete ID %s", assurance_id)
            return
        try:
            LOG.info("delete_data_assurance_policy: Deleting policy ID %s", assurance_id)
            self.api.v1_data_assurance_assurances_global_id_delete(authorization=self.bearer_token, id=assurance_id)
            LOG.info("delete_data_assurance_policy: Successfully deleted policy ID %s", assurance_id)
        except ApiException as e:
            self._log_api_error(
                method_name="delete_data_assurance_policy",
                api_url=api_url,
                path_params={"id": assurance_id},
                exception=e,
            )
            raise e

    def get_data_assurance_bucket_apps(self, bucket_id, time_window: dict) -> list:
        """
        List the applications observed/classified in a Data Assurance bucket (profile).

        POST /v2/assurance/bucket_apps

        This is telemetry: it returns the apps seen in the bucket over ``time_window``,
        not a static catalog. The ``bucket_id`` is the AssuranceBucket enum *name* string
        (e.g. ``"Graphiant_Assured"``) — i.e. the same value users pass as ``profileName``.

        Args:
            bucket_id: AssuranceBucket enum name (profileName), e.g. ``"General_Assured"``.
            time_window (dict): ``{recentTs, oldTs, bucketSizeSec}`` window to query.

        Returns:
            list: AssuranceBucketApp entries (each has app_name, builtin_app_id,
                custom_app_id, is_domain); empty list on error.
        """
        request_body = {"bucketId": bucket_id, "timeWindow": time_window}
        api_url = f"{self.api.api_client.configuration.host}/v2/assurance/bucket-apps"
        try:
            LOG.info("get_data_assurance_bucket_apps: Retrieving apps for bucket '%s'", bucket_id)
            response = self.api.v2_assurance_bucket_apps_post(
                authorization=self.bearer_token,
                v2_assurance_bucket_apps_post_request=request_body,
            )
            apps = (response.apps or []) if response else []
            LOG.info("get_data_assurance_bucket_apps: Retrieved %s apps for bucket '%s'", len(apps), bucket_id)
            return apps
        except ApiException as e:
            self._log_api_error(
                method_name="get_data_assurance_bucket_apps",
                api_url=api_url,
                request_body=request_body,
                exception=e,
            )
            return []

    def get_data_assurance_bucket_app_servers(self, bucket_id, app_name: str, time_window: dict) -> list:
        """
        List the back-end servers observed for an application within a Data Assurance bucket.

        POST /v2/assurance/bucket-app-servers

        Like the bucket-apps query, this is telemetry over ``time_window``. ``bucket_id`` is the
        AssuranceBucket enum *name* string (i.e. the ``profileName``).

        Args:
            bucket_id: AssuranceBucket enum name (profileName), e.g. ``"General_Assured"``.
            app_name (str): The application name to scope servers to.
            time_window (dict): ``{recentTs, oldTs, bucketSizeSec}`` window to query.

        Returns:
            list: AssuranceBucketAppServer entries (each has server_ip, server_port,
                server_protocol); empty list on error.
        """
        request_body = {"bucketId": bucket_id, "appName": app_name, "timeWindow": time_window}
        api_url = f"{self.api.api_client.configuration.host}/v2/assurance/bucket-app-servers"
        try:
            LOG.info(
                "get_data_assurance_bucket_app_servers: Retrieving servers for bucket '%s' app '%s'",
                bucket_id,
                app_name,
            )
            response = self.api.v2_assurance_bucket_app_servers_post(
                authorization=self.bearer_token,
                v2_assurance_bucket_app_servers_post_request=request_body,
            )
            servers = (response.app_servers or []) if response else []
            LOG.info(
                "get_data_assurance_bucket_app_servers: Retrieved %s servers for bucket '%s' app '%s'",
                len(servers),
                bucket_id,
                app_name,
            )
            return servers
        except ApiException as e:
            self._log_api_error(
                method_name="get_data_assurance_bucket_app_servers",
                api_url=api_url,
                request_body=request_body,
                exception=e,
            )
            return []

    # -------------------------------------------------------------------------
    # Content Filter (block-by-category)
    # -------------------------------------------------------------------------

    def get_domain_categories(self) -> list:
        """
        List the available domain categories for content-filter (block-by-category) rules.

        GET /v1/global/domain-categories

        Returns:
            list: ManaV2DomainCategory entries (each has id, name, description, type);
                empty list on error.
        """
        api_url = f"{self.api.api_client.configuration.host}/v1/global/domain-categories"
        try:
            LOG.info("get_domain_categories: Retrieving domain categories")
            response = self.api.v1_global_domain_categories_get(authorization=self.bearer_token)
            categories = (response.domain_categories or []) if response else []
            LOG.info("get_domain_categories: Retrieved %s categories", len(categories))
            return categories
        except ApiException as e:
            self._log_api_error(method_name="get_domain_categories", api_url=api_url, exception=e)
            return []

    def get_content_filters(self) -> list:
        """
        List all content-filter policies for the current enterprise.

        GET /v1/global/content-filters

        Returns:
            list: V1GlobalContentFiltersGetResponseRow entries (empty list on error).
        """
        api_url = f"{self.api.api_client.configuration.host}/v1/global/content-filters"
        try:
            LOG.info("get_content_filters: Retrieving all content-filter policies")
            response = self.api.v1_global_content_filters_get(authorization=self.bearer_token)
            rows = (response.rows or []) if response else []
            LOG.info("get_content_filters: Retrieved %s content-filter policies", len(rows))
            return rows
        except ApiException as e:
            self._log_api_error(method_name="get_content_filters", api_url=api_url, exception=e)
            return []

    def get_content_filter_config(self, content_filter_id: int):
        """
        Get the full ManaV2GlobalContentFilterConfig for a content-filter policy.

        GET /v1/global/content-filters/{id}

        Args:
            content_filter_id (int): The content-filter policy ID.

        Returns:
            ManaV2GlobalContentFilterConfig or None if not found.
        """
        api_url = f"{self.api.api_client.configuration.host}/v1/global/content-filters/{content_filter_id}"
        try:
            LOG.info("get_content_filter_config: Fetching config for content-filter ID %s", content_filter_id)
            response = self.api.v1_global_content_filters_global_content_filter_id_get(
                authorization=self.bearer_token, global_content_filter_id=content_filter_id
            )
            config = response.config if response else None
            LOG.info("get_content_filter_config: Retrieved config for content-filter ID %s", content_filter_id)
            return config
        except ApiException as e:
            self._log_api_error(
                method_name="get_content_filter_config",
                api_url=api_url,
                path_params={"id": content_filter_id},
                exception=e,
            )
            return None

    def create_content_filter(self, config: dict) -> dict:
        """
        Create a new content-filter (block-by-category) policy.

        POST /v1/global/content-filters

        Args:
            config (dict): ManaV2GlobalContentFilterConfig fields (name, rules,
                lanNames, siteListId, useAllSites).

        Returns:
            dict: Response containing the new content-filter ID.
        """
        request_body = {"config": config}
        api_url = f"{self.api.api_client.configuration.host}/v1/global/content-filters"
        if getattr(self, "check_mode", False):
            try:
                validated = graphiant_sdk.V1GlobalContentFiltersPostRequest.model_validate(request_body).to_dict()
            except Exception as sdk_e:
                raise ValidationError(
                    f"create_content_filter: Payload failed SDK schema validation: {sdk_e}"
                ) from sdk_e
            LOG.info("[check_mode] create_content_filter would create: %s", json.dumps(validated, indent=2))
            return {"globalContentFilterId": 0}
        try:
            LOG.info("create_content_filter: Creating content-filter '%s'", config.get("name"))
            response = self.api.v1_global_content_filters_post(
                authorization=self.bearer_token,
                v1_global_content_filters_post_request=request_body,
            )
            return response.to_dict() if hasattr(response, "to_dict") else {}
        except ApiException as e:
            self._log_api_error(
                method_name="create_content_filter",
                api_url=api_url,
                request_body=request_body,
                exception=e,
            )
            raise e

    def update_content_filter(self, content_filter_id: int, config: dict) -> dict:
        """
        Overwrite an existing content-filter policy.

        PUT /v1/global/content-filters/{id}

        Args:
            content_filter_id (int): The content-filter policy ID.
            config (dict): Full ManaV2GlobalContentFilterConfig replacement payload.

        Returns:
            dict: Response (may contain ``unsyncedDeviceNames``).
        """
        request_body = {"config": config}
        api_url = f"{self.api.api_client.configuration.host}/v1/global/content-filters/{content_filter_id}"
        if getattr(self, "check_mode", False):
            LOG.info(
                "[check_mode] update_content_filter would update ID %s: %s",
                content_filter_id,
                json.dumps(request_body, indent=2),
            )
            return {}
        try:
            LOG.info("update_content_filter: Updating content-filter ID %s", content_filter_id)
            response = self.api.v1_global_content_filters_global_content_filter_id_put(
                authorization=self.bearer_token,
                global_content_filter_id=content_filter_id,
                v1_global_content_filters_global_content_filter_id_put_request=request_body,
            )
            LOG.info("update_content_filter: Successfully updated content-filter ID %s", content_filter_id)
            return response.to_dict() if hasattr(response, "to_dict") else {}
        except ApiException as e:
            self._log_api_error(
                method_name="update_content_filter",
                api_url=api_url,
                path_params={"id": content_filter_id},
                request_body=request_body,
                exception=e,
            )
            raise e

    def delete_content_filter(self, content_filter_id: int) -> None:
        """
        Delete a content-filter policy by ID.

        DELETE /v1/global/content-filters/{id}

        Args:
            content_filter_id (int): The content-filter policy ID.
        """
        api_url = f"{self.api.api_client.configuration.host}/v1/global/content-filters/{content_filter_id}"
        if getattr(self, "check_mode", False):
            LOG.info("[check_mode] delete_content_filter would delete ID %s", content_filter_id)
            return
        try:
            LOG.info("delete_content_filter: Deleting content-filter ID %s", content_filter_id)
            self.api.v1_global_content_filters_global_content_filter_id_delete(
                authorization=self.bearer_token, global_content_filter_id=content_filter_id
            )
            LOG.info("delete_content_filter: Successfully deleted content-filter ID %s", content_filter_id)
        except ApiException as e:
            self._log_api_error(
                method_name="delete_content_filter",
                api_url=api_url,
                path_params={"id": content_filter_id},
                exception=e,
            )
            raise e

    # -------------------------------------------------------------------------
    # Gateway Services
    # -------------------------------------------------------------------------

    def create_gateway_services(self, config: dict) -> dict:
        """
        Create a new gateway services.

        POST /v1/gateways

        Args:
        config (dict): ManaV2GatewayDetails fields — regionId, speed, description,
            vrfId, and exactly one of aws/azure/gcp/oci/ipsecGatewayPeers.

        Returns:
            dict: Response containing the new gateway service ID and status.
        """
        request_body = {"details": config}
        api_url = f"{self.api.api_client.configuration.host}/v1/gateways"
        if getattr(self, "check_mode", False):
            # Best-effort schema check of known fields only. Do NOT log the validated/to_dict()
            # form: model_validate silently drops keys the installed SDK model doesn't know
            # (e.g. ipsecGatewayPeers on SDK < 26.6.0), which the real POST sends verbatim. Log
            # the raw request_body so the check-mode preview matches what would actually be sent.
            try:
                graphiant_sdk.V1GatewaysPostRequest.model_validate(request_body)
            except Exception as sdk_e:
                raise ValidationError(
                    f"create_gateway_services: Payload failed SDK schema validation: {sdk_e}"
                ) from sdk_e
            LOG.info("[check_mode] create_gateway_services would create: %s", json.dumps(request_body, indent=2))
            return {"id": 0}
        try:
            LOG.info("create_gateway_services: Creating Gateway Service")
            response = self.api.v1_gateways_post(
                authorization=self.bearer_token,
                v1_gateways_post_request=request_body,
            )
            return response.to_dict() if hasattr(response, "to_dict") else {}
        except ApiException as e:
            self._log_api_error(
                method_name="create_gateway_services",
                api_url=api_url,
                request_body=request_body,
                exception=e,
            )
            raise e

    def update_gateway_services(self, gateway_id: int, config: dict) -> dict:
        """
        Update an existing gateway service (connectivity only; cloud gateways cannot be updated).

        PUT /v1/gateways

        Args:
            gateway_id (int): The gateway id to update.
            config (dict): Full ManaV2GatewayDetails replacement payload — regionId, speed,
                vrfId, and the ipsecGatewayPeers block.

        Returns:
            dict: Response containing the gateway id and status.
        """
        request_body = {"id": gateway_id, "details": config}
        api_url = f"{self.api.api_client.configuration.host}/v1/gateways"
        if getattr(self, "check_mode", False):
            # Best-effort schema check of known fields only. Do NOT log the validated/to_dict()
            # form: model_validate silently drops keys the installed SDK model doesn't know
            # (e.g. ipsecGatewayPeers on SDK < 26.6.0), which the real PUT sends verbatim. Log
            # the raw request_body so the check-mode preview matches what would actually be sent.
            try:
                graphiant_sdk.V1GatewaysPutRequest.model_validate(request_body)
            except Exception as sdk_e:
                raise ValidationError(
                    f"update_gateway_services: Payload failed SDK schema validation: {sdk_e}"
                ) from sdk_e
            LOG.info(
                "[check_mode] update_gateway_services would update id %s: %s",
                gateway_id,
                json.dumps(request_body, indent=2),
            )
            return {"id": gateway_id}
        try:
            LOG.info("update_gateway_services: Updating Gateway Service id %s", gateway_id)
            response = self.api.v1_gateways_put(
                authorization=self.bearer_token,
                v1_gateways_put_request=request_body,
            )
            LOG.info("update_gateway_services: Successfully updated Gateway Service id %s", gateway_id)
            return response.to_dict() if hasattr(response, "to_dict") else {}
        except ApiException as e:
            self._log_api_error(
                method_name="update_gateway_services",
                api_url=api_url,
                path_params={"id": gateway_id},
                request_body=request_body,
                exception=e,
            )
            raise e

    def delete_gateway_services(self, gateway_id: int) -> None:
        """
        Delete a gateway service by id.

        DELETE /v1/gateways

        Args:
            gateway_id (int): The gateway id to delete.
        """
        api_url = f"{self.api.api_client.configuration.host}/v1/gateways"
        if getattr(self, "check_mode", False):
            LOG.info("[check_mode] delete_gateway_services would delete id %s", gateway_id)
            return
        try:
            LOG.info("delete_gateway_services: Deleting Gateway Service id %s", gateway_id)
            self.api.v1_gateways_delete(authorization=self.bearer_token, id=gateway_id)
            LOG.info("delete_gateway_services: Successfully deleted Gateway Service id %s", gateway_id)
        except ApiException as e:
            self._log_api_error(
                method_name="delete_gateway_services",
                api_url=api_url,
                path_params={"id": gateway_id},
                exception=e,
            )
            raise e
