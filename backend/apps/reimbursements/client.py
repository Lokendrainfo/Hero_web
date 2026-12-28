import logging
import os
import time
from typing import Any, Dict, Optional, Tuple

import requests
from django.conf import settings
from requests.adapters import HTTPAdapter

from apps.integrations.exceptions import (
    IlyncAPIException,
    IlyncAuthException,
    IlyncTimeoutException,
)
from apps.integrations.ilync_auth import IlyncAuthManager
from apps.integrations.ilync_client import enforce_ilync_call_limit

logger = logging.getLogger(__name__)


class NetInfraBillingClient:
    """
    HTTP client for the NetInfra Billing Service (/api/auth/login, /api/billing, /api/reimbursements, /api/invoices).
    Uses caller-supplied X-NetInfra-Token when present, otherwise falls back to HERO's managed iLync enterprise token.
    """

    def __init__(self, timeout: Tuple[float, float] = (5.0, 25.0), user_token: Optional[str] = None):
        base = (
            getattr(settings, 'NETINFRA_BILLING_BASE_URL', None)
            or os.environ.get('NETINFRA_BILLING_BASE_URL')
            or IlyncAuthManager.get_base_url()
        ).rstrip('/')
        if base.endswith('/api'):
            base = base[:-4]
        self.base_url = base
        self.timeout = timeout
        self.user_token = (user_token or '').strip() or None
        self.session = requests.Session()
        adapter = HTTPAdapter(pool_connections=20, pool_maxsize=20)
        self.session.mount('https://', adapter)
        self.session.mount('http://', adapter)

    @classmethod
    def from_request(cls, request) -> 'NetInfraBillingClient':
        token = None
        if request is not None:
            token = request.headers.get('X-NetInfra-Token') or request.META.get('HTTP_X_NETINFRA_TOKEN')
            if token and str(token).lower().startswith('bearer '):
                token = str(token)[7:].strip()
        return cls(user_token=token)

    def _build_headers(self, is_multipart: bool = False, extra_headers: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        if self.user_token:
            headers = {
                'Authorization': f'Bearer {self.user_token}',
                'Accept': 'application/json',
            }
            if not is_multipart:
                headers['Content-Type'] = 'application/json'
        else:
            headers = IlyncAuthManager.apply_auth_headers()
            if is_multipart:
                headers.pop('Content-Type', None)
        if extra_headers:
            headers.update(extra_headers)
        return headers

    def request_raw(
        self,
        method: str,
        endpoint: str,
        params: Any = None,
        json_body: Any = None,
        files: Any = None,
        data: Any = None,
        timeout: Optional[Tuple[float, float]] = None,
        _is_retry: bool = False,
    ) -> requests.Response:
        """
        Executes an HTTP request against NetInfra and returns the raw requests.Response
        so upstream JSON envelopes, HTTP status codes (e.g. 409), and binary streams are preserved verbatim.
        """
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        is_multipart = files is not None
        enforce_ilync_call_limit(endpoint)
        headers = self._build_headers(is_multipart=is_multipart)
        eff_timeout = timeout or self.timeout

        start = time.time()
        try:
            resp = self.session.request(
                method=method.upper(),
                url=url,
                params=params,
                json=json_body,
                data=data,
                files=files,
                headers=headers,
                timeout=eff_timeout,
            )
            duration = round((time.time() - start) * 1000, 2)
            logger.info("NetInfra Billing %s %s -> %s (%sms)", method.upper(), endpoint, resp.status_code, duration)

            # Retry once via enterprise token renewal only when using the managed service token
            if resp.status_code == 401 and not _is_retry and not self.user_token:
                logger.warning("[NetInfraBilling] Received 401, renewing enterprise token and retrying")
                IlyncAuthManager.invalidate()
                IlyncAuthManager.get_valid_token(force_refresh=True)
                return self.request_raw(
                    method=method,
                    endpoint=endpoint,
                    params=params,
                    json_body=json_body,
                    files=files,
                    data=data,
                    timeout=timeout,
                    _is_retry=True,
                )
            return resp
        except (requests.exceptions.ConnectTimeout, requests.exceptions.ReadTimeout) as exc:
            logger.error("NetInfra Billing timeout for %s %s: %s", method.upper(), endpoint, exc)
            raise IlyncTimeoutException(message="NetInfra Billing service timed out")
        except IlyncAuthException:
            raise
        except requests.exceptions.RequestException as exc:
            logger.error("NetInfra Billing connection error for %s %s: %s", method.upper(), endpoint, exc)
            raise IlyncAPIException(message="Unable to connect to NetInfra Billing service", status_code=503)

    def login(self, phone_number: str, password: str) -> requests.Response:
        """Calls NetInfra POST /api/auth/login without managed auth headers."""
        url = f"{self.base_url}/api/auth/login"
        try:
            return self.session.post(
                url,
                json={'phoneNumber': str(phone_number).strip(), 'password': str(password)},
                headers={'Accept': 'application/json', 'Content-Type': 'application/json'},
                timeout=(5.0, 15.0),
            )
        except (requests.exceptions.ConnectTimeout, requests.exceptions.ReadTimeout):
            raise IlyncTimeoutException(message="NetInfra authentication timed out")
        except requests.exceptions.RequestException as exc:
            logger.error("NetInfra login error: %s", exc)
            raise IlyncAPIException(message="Unable to connect to NetInfra authentication service", status_code=503)

    def upload_to_presigned_url(self, upload_url: str, content: bytes, content_type: str = 'application/octet-stream') -> requests.Response:
        """Executes server-side S3 presigned PUT so browser uploads never fail on third-party CORS rules."""
        try:
            return self.session.put(
                upload_url,
                data=content,
                headers={'Content-Type': content_type or 'application/octet-stream'},
                timeout=(5.0, 60.0),
            )
        except (requests.exceptions.ConnectTimeout, requests.exceptions.ReadTimeout):
            raise IlyncTimeoutException(message="Document upload timed out")
        except requests.exceptions.RequestException as exc:
            logger.error("Presigned PUT upload error: %s", exc)
            raise IlyncAPIException(message="Document upload to storage failed", status_code=502)
