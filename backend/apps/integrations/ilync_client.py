import sys
import threading
import time
import logging
import requests
from django.conf import settings
from requests.adapters import HTTPAdapter
from .ilync_auth import IlyncAuthManager
from .exceptions import (
    IlyncAPIException,
    IlyncAuthException,
    IlyncTimeoutException,
    IlyncNotFoundException,
    IlyncRateLimitException
)

logger = logging.getLogger(__name__)

_CONCURRENCY_LOCK = threading.Lock()
_CONCURRENCY_SEMAPHORE = None
_CONCURRENCY_LIMIT = None


def _get_concurrency_semaphore():
    global _CONCURRENCY_SEMAPHORE, _CONCURRENCY_LIMIT
    target = max(1, int(getattr(settings, 'ILYNC_MAX_CONCURRENT_REQUESTS', 8) or 8))
    if _CONCURRENCY_SEMAPHORE is None or _CONCURRENCY_LIMIT != target:
        with _CONCURRENCY_LOCK:
            if _CONCURRENCY_SEMAPHORE is None or _CONCURRENCY_LIMIT != target:
                _CONCURRENCY_SEMAPHORE = threading.BoundedSemaphore(target)
                _CONCURRENCY_LIMIT = target
    return _CONCURRENCY_SEMAPHORE


def _classify_endpoint_bucket(endpoint):
    ep = str(endpoint or '').strip().lstrip('/').lower()
    if ep.startswith('api/users'):
        val = getattr(settings, 'ILYNC_MAX_USER_CALLS_PER_MINUTE', 30)
        return 'users', int(30 if val is None else val)
    if ep.startswith('api/vendor'):
        val = getattr(settings, 'ILYNC_MAX_VENDOR_CALLS_PER_MINUTE', 30)
        return 'vendor', int(30 if val is None else val)
    if ep.startswith('api/task-executions'):
        val = getattr(settings, 'ILYNC_MAX_EXECUTION_CALLS_PER_MINUTE', 0)
        return 'task_exec', int(0 if val is None else val)
    return None, 0


def _rate_limits_enabled():
    is_testing = 'test' in sys.argv or bool(getattr(settings, 'TESTING', False))
    if is_testing and not getattr(settings, 'ILYNC_RATE_LIMIT_IN_TESTS', False):
        return False
    return True


def enforce_ilync_call_limit(endpoint):
    """
    Enforces global per-minute / per-hour / per-day caps, per-endpoint minute caps,
    and upstream 429 cooldown backoff before making any NetInfra HTTP request.
    """
    if not _rate_limits_enabled():
        return

    from apps.common.ttl_cache import shared_rate_limit_consume, shared_ttl_get, ttl_get

    if shared_ttl_get('ilync:rl:backoff') or ttl_get('ilync:rl:backoff'):
        logger.warning("[ILYNC_CALL_LIMIT] Blocked %s: upstream 429 cooldown active", endpoint)
        raise IlyncRateLimitException(message="NetInfra API cooldown active after rate limit")

    cat_name, cat_limit = _classify_endpoint_bucket(endpoint)
    if cat_name == 'task_exec' and cat_limit <= 0:
        return

    checks = [
        ('global_min', int(getattr(settings, 'ILYNC_MAX_CALLS_PER_MINUTE', 600) or 600), 60),
        ('global_hour', int(getattr(settings, 'ILYNC_MAX_CALLS_PER_HOUR', 10000) or 10000), 3600),
        ('global_day', int(getattr(settings, 'ILYNC_MAX_CALLS_PER_DAY', 100000) or 100000), 86400),
    ]
    if cat_name and cat_limit > 0:
        checks.append((f'ep_{cat_name}_min', cat_limit, 60))

    now_ts = time.time()
    for bucket_name, cap, window in checks:
        allowed, cur, limit = shared_rate_limit_consume(bucket_name, cap, window, now_ts=now_ts)
        if not allowed:
            logger.warning(
                "[ILYNC_CALL_LIMIT] Blocked %s: bucket=%s count=%s limit=%s window=%ss",
                endpoint,
                bucket_name,
                cur,
                limit,
                window,
            )
            raise IlyncRateLimitException(
                message=f"NetInfra API call limit reached ({bucket_name}: {limit}/{window}s)"
            )


def is_valid_ilync_object_id(value):
    """
    Returns True if value looks like a genuine remote iLync / NetInfra ID
    (never empty, sentinel string, or short local integer DB PK like '17' or '22').
    """
    if value is None:
        return False
    text = str(value).strip()
    if not text or text.lower() in ('none', 'null', 'undefined', 'all'):
        return False
    if text.isdigit() and len(text) < 12:
        return False
    return True


def _cache_enabled_for_request(request=None):
    is_testing = 'test' in sys.argv or bool(getattr(settings, 'TESTING', False))
    if is_testing and not getattr(settings, 'ILYNC_CLIENT_CACHE_IN_TESTS', False):
        return False
    if request is not None:
        q_params = getattr(request, 'query_params', getattr(request, 'GET', {}))
        if (
            str(q_params.get('refresh', '')).lower() in ('1', 'true')
            or str(q_params.get('nocache', '')).lower() in ('1', 'true')
        ):
            return False
    return True


class IlyncClient:
    def __init__(self, timeout=(5.0, 15.0), request=None):
        self.base_url = IlyncAuthManager.get_base_url().rstrip('/')
        self.timeout = timeout
        self.session = requests.Session()
        adapter = HTTPAdapter(pool_connections=25, pool_maxsize=25)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)
        self.request = request

    def _request(self, method, endpoint, params=None, data=None, json=None, headers=None, timeout=None, _is_retry=False):
        enforce_ilync_call_limit(endpoint)
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        req_headers = IlyncAuthManager.apply_auth_headers(headers)
        eff_timeout = timeout if timeout is not None else self.timeout
        sem = _get_concurrency_semaphore()

        start_time = time.time()
        try:
            with sem:
                response = self.session.request(
                    method=method.upper(),
                    url=url,
                    params=params,
                    data=data,
                    json=json,
                    headers=req_headers,
                    timeout=eff_timeout
                )
            duration = round((time.time() - start_time) * 1000, 2)
            
            # SAFE LOGGING: NEVER LOG AUTHORIZATION HEADERS OR TOKENS
            logger.info("ILYNC API request %s %s -> %s (%sms)", method.upper(), endpoint, response.status_code, duration)

            if response.status_code == 401 and not _is_retry:
                logger.warning("[ILYNC_AUTH] Received 401, refreshing token and retrying")
                IlyncAuthManager.invalidate()
                try:
                    IlyncAuthManager.get_valid_token(force_refresh=True)
                except Exception as auth_err:
                    logger.error("[ILYNC_AUTH] Authentication failed: %s", type(auth_err).__name__)
                    raise IlyncAuthException(message="Authentication token renewal failed after 401")

                return self._request(
                    method=method,
                    endpoint=endpoint,
                    params=params,
                    data=data,
                    json=json,
                    headers=headers,
                    timeout=timeout,
                    _is_retry=True
                )

            return self._handle_response(response, endpoint)

        except (requests.exceptions.ConnectTimeout, requests.exceptions.ReadTimeout) as e:
            logger.error("ILYNC request timeout for %s %s: %s", method.upper(), endpoint, str(e))
            raise IlyncTimeoutException()
        except requests.exceptions.RequestException as e:
            logger.error("ILYNC connection error for %s %s: %s", method.upper(), endpoint, str(e))
            raise IlyncAPIException(message="Connection error to ILYNC API", status_code=503)

    def _handle_response(self, response, endpoint):
        status_code = response.status_code

        if status_code in (200, 201):
            try:
                return response.json()
            except Exception:
                return {"success": True, "data": response.text}
        elif status_code == 204:
            return {"success": True, "data": None}
        elif status_code == 401:
            raise IlyncAuthException()
        elif status_code == 404:
            raise IlyncNotFoundException(message=f"ILYNC resource not found at {endpoint}")
        elif status_code == 429:
            retry_after_raw = None
            try:
                retry_after_raw = (getattr(response, 'headers', {}) or {}).get('Retry-After')
            except Exception:
                retry_after_raw = None
            try:
                cooldown = int(float(retry_after_raw)) if retry_after_raw else int(getattr(settings, 'ILYNC_429_COOLDOWN_SECONDS', 60) or 60)
            except (TypeError, ValueError):
                cooldown = int(getattr(settings, 'ILYNC_429_COOLDOWN_SECONDS', 60) or 60)
            cooldown = max(10, min(cooldown, 300))
            if _rate_limits_enabled():
                from apps.common.ttl_cache import shared_ttl_set, ttl_set
                ttl_set('ilync:rl:backoff', True, ttl_seconds=cooldown)
                shared_ttl_set('ilync:rl:backoff', True, ttl_seconds=cooldown)
            raise IlyncRateLimitException()
        else:
            try:
                err_payload = response.json()
            except Exception:
                err_payload = {"detail": response.text}
            raise IlyncAPIException(
                message=f"Upstream ILYNC HTTP {status_code}",
                status_code=status_code,
                payload=err_payload
            )

    def get(self, endpoint, params=None, headers=None, timeout=None):
        return self._request('GET', endpoint, params=params, headers=headers, timeout=timeout)

    def post(self, endpoint, json=None, params=None, headers=None, timeout=None):
        return self._request('POST', endpoint, json=json, params=params, headers=headers, timeout=timeout)

    def put(self, endpoint, json=None, params=None, headers=None, timeout=None):
        return self._request('PUT', endpoint, json=json, params=params, headers=headers, timeout=timeout)

    def patch(self, endpoint, json=None, params=None, headers=None, timeout=None):
        return self._request('PATCH', endpoint, json=json, params=params, headers=headers, timeout=timeout)

    def delete(self, endpoint, params=None, headers=None, timeout=None):
        return self._request('DELETE', endpoint, params=params, headers=headers, timeout=timeout)

    # Standard Upstream Endpoints
    def get_vendors(self, page=0, size=10, search=None):
        use_cache = _cache_enabled_for_request(self.request) and not search and page == 0
        if use_cache:
            from apps.common.ttl_cache import shared_ttl_get, shared_ttl_set
            cached_list = shared_ttl_get("ilync:vendor_list_raw")
            if cached_list is not None:
                return cached_list
        try:
            res = self.get("api/vendor/list")
            if isinstance(res, dict) and res.get('success'):
                if use_cache:
                    from apps.common.ttl_cache import shared_ttl_set
                    shared_ttl_set("ilync:vendor_list_raw", res, ttl_seconds=300)
                return res
        except Exception:
            pass
        params = {"page": page, "size": size}
        if search:
            params["search"] = search
        return self.get("api/vendor", params=params)

    def get_vendor_by_id(self, vendor_id):
        if not is_valid_ilync_object_id(vendor_id):
            logger.debug("Skipping invalid/local numeric vendor_id for iLync lookup: %r", vendor_id)
            raise IlyncNotFoundException(message=f"Invalid/local vendor id skipped: {vendor_id}")

        clean_vid = str(vendor_id).strip()
        use_cache = _cache_enabled_for_request(self.request)
        cache_key = f"ilync:vendor_detail:{clean_vid}"
        if use_cache:
            from apps.common.ttl_cache import shared_ttl_get, shared_ttl_set
            cached = shared_ttl_get(cache_key)
            if cached is not None:
                if isinstance(cached, dict) and cached.get('_not_found'):
                    raise IlyncNotFoundException(message=f"ILYNC resource not found at api/vendor/{clean_vid}")
                return cached

        try:
            res = self.get(f"api/vendor/{clean_vid}")
            if use_cache and isinstance(res, dict) and res.get('success'):
                from apps.common.ttl_cache import shared_ttl_set
                shared_ttl_set(cache_key, res, ttl_seconds=300)
            return res
        except IlyncNotFoundException:
            if use_cache:
                from apps.common.ttl_cache import shared_ttl_set
                shared_ttl_set(cache_key, {'_not_found': True}, ttl_seconds=3600)
            raise

    def get_vendor_by_user_id(self, user_id):
        return self.get(f"api/vendor/user/{user_id}")

    def get_task_by_id(self, task_id):
        if not is_valid_ilync_object_id(task_id):
            raise IlyncNotFoundException(message=f"Invalid/empty task id skipped: {task_id}")

        clean_tid = str(task_id).strip()
        use_cache = _cache_enabled_for_request(self.request)
        cache_key = f"ilync:task_detail:{clean_tid}"
        stale_key = f"{cache_key}:stale"
        if use_cache:
            from apps.common.ttl_cache import shared_ttl_get
            cached = shared_ttl_get(cache_key)
            if cached is not None:
                if isinstance(cached, dict) and cached.get('_not_found'):
                    raise IlyncNotFoundException(message=f"ILYNC resource not found at api/tasks/{clean_tid}")
                return cached

        try:
            res = self.get(f"api/tasks/{clean_tid}")
            if use_cache and isinstance(res, dict) and res.get('data'):
                from apps.common.ttl_cache import shared_ttl_set
                shared_ttl_set(cache_key, res, ttl_seconds=300)
                shared_ttl_set(stale_key, res, ttl_seconds=86400)
            return res
        except IlyncNotFoundException:
            if use_cache:
                from apps.common.ttl_cache import shared_ttl_set
                shared_ttl_set(cache_key, {'_not_found': True}, ttl_seconds=1800)
            raise
        except (IlyncRateLimitException, IlyncTimeoutException):
            if _cache_enabled_for_request(None):
                from apps.common.ttl_cache import shared_ttl_get
                stale = shared_ttl_get(stale_key)
                if isinstance(stale, dict) and stale.get('data'):
                    return stale
            raise

    def get_tasks_by_vendor(self, external_vendor_id):
        if not is_valid_ilync_object_id(external_vendor_id):
            raise IlyncNotFoundException(message=f"Invalid/local vendor id skipped: {external_vendor_id}")

        clean_vid = str(external_vendor_id).strip()
        use_cache = _cache_enabled_for_request(self.request)
        cache_key = f"ilync:vendor_tasks:{clean_vid}"
        stale_key = f"{cache_key}:stale"
        if use_cache:
            from apps.common.ttl_cache import shared_ttl_get
            cached = shared_ttl_get(cache_key)
            if cached is not None:
                return cached

        try:
            res = self.get(f"api/tasks/by-vendor/{clean_vid}")
            if use_cache and isinstance(res, dict):
                from apps.common.ttl_cache import shared_ttl_set
                has_data = bool(res.get('data'))
                shared_ttl_set(cache_key, res, ttl_seconds=300 if has_data else 1800)
                if has_data:
                    shared_ttl_set(stale_key, res, ttl_seconds=86400)
            return res
        except (IlyncRateLimitException, IlyncTimeoutException):
            if _cache_enabled_for_request(None):
                from apps.common.ttl_cache import shared_ttl_get
                stale = shared_ttl_get(stale_key)
                if isinstance(stale, dict):
                    return stale
            raise

    def get_task_detail(self, task_id):
        return self.get_task_by_id(task_id)

    def get_task_children(self, task_id):
        if not is_valid_ilync_object_id(task_id):
            raise IlyncNotFoundException(message=f"Invalid/empty task id skipped: {task_id}")

        clean_tid = str(task_id).strip()
        use_cache = _cache_enabled_for_request(self.request)
        cache_key = f"ilync:task_children:{clean_tid}"
        stale_key = f"{cache_key}:stale"
        if use_cache:
            from apps.common.ttl_cache import shared_ttl_get
            cached = shared_ttl_get(cache_key)
            if cached is not None:
                if isinstance(cached, dict) and cached.get('_not_found'):
                    raise IlyncNotFoundException(message=f"ILYNC resource not found at api/tasks/{clean_tid}/children")
                return cached

        try:
            res = self.get(f"api/tasks/{clean_tid}/children")
            if use_cache and isinstance(res, dict):
                from apps.common.ttl_cache import shared_ttl_set
                shared_ttl_set(cache_key, res, ttl_seconds=300)
                if res.get('data'):
                    shared_ttl_set(stale_key, res, ttl_seconds=86400)
            return res
        except IlyncNotFoundException:
            if use_cache:
                from apps.common.ttl_cache import shared_ttl_set
                shared_ttl_set(cache_key, {'_not_found': True}, ttl_seconds=1800)
            raise
        except (IlyncRateLimitException, IlyncTimeoutException):
            if _cache_enabled_for_request(None):
                from apps.common.ttl_cache import shared_ttl_get
                stale = shared_ttl_get(stale_key)
                if isinstance(stale, dict) and stale.get('data') is not None:
                    return stale
            raise

    def get_task_execution(self, task_id, timeout=None):
        if not is_valid_ilync_object_id(task_id):
            raise IlyncNotFoundException(message=f"Invalid/empty task id skipped: {task_id}")

        clean_tid = str(task_id).strip()
        use_cache = _cache_enabled_for_request(self.request)
        cache_key = f"ilync:task_exec:{clean_tid}"
        stale_key = f"{cache_key}:stale"
        if use_cache:
            from apps.common.ttl_cache import shared_ttl_get
            cached = shared_ttl_get(cache_key)
            if cached is not None:
                if isinstance(cached, dict) and cached.get('_not_found'):
                    raise IlyncNotFoundException(message=f"ILYNC resource not found at api/task-executions/{clean_tid}")
                return cached

        if timeout is None:
            timeout = getattr(settings, 'ILYNC_TASK_EXECUTION_TIMEOUT', (2.0, 4.0))
        try:
            res = self.get(f"api/task-executions/{clean_tid}", timeout=timeout)
            if use_cache and isinstance(res, dict):
                from apps.common.ttl_cache import shared_ttl_set
                has_data = bool(res.get('data'))
                shared_ttl_set(cache_key, res, ttl_seconds=300 if has_data else 1800)
                if has_data:
                    shared_ttl_set(stale_key, res, ttl_seconds=86400)
            return res
        except IlyncNotFoundException:
            if use_cache:
                from apps.common.ttl_cache import shared_ttl_set
                shared_ttl_set(cache_key, {'_not_found': True}, ttl_seconds=1800)
            raise
        except (IlyncRateLimitException, IlyncTimeoutException):
            if _cache_enabled_for_request(None):
                from apps.common.ttl_cache import shared_ttl_get
                stale = shared_ttl_get(stale_key)
                if isinstance(stale, dict) and stale.get('data'):
                    return stale
            raise


    def get_users(self, page=0, size=10):
        params = {"page": page, "size": size}
        return self.get("api/users", params=params)

    def get_user_by_id(self, user_id):
        return self.get(f"api/users/id/{user_id}")

    def get_locations(self, page=0, size=100, search=None):
        params = {"page": page, "size": size}
        if search:
            params["search"] = search
        return self.get("api/locations", params=params)

    def search_stock_issues(self, payload=None):
        return self.post("api/inventory/stock-issue/search", json=payload or {})

    def search_stock_balance(self, payload=None):
        return self.post("api/inventory/stock/balance/search", json=payload or {})

    def search_stock_items(self, payload=None):
        return self.post("api/inventory/stock/item/search", json=payload or {})

    def get_my_tasks(self, task_type=None, page=0, size=10, params=None):
        valid_types = {
            "GP_SURVEY", "OTDR_SURVEY", "FIBER_SURVEY", "BLOCK_SURVEY",
            "FIBER_TRENCHING_DUCTING_TASK", "LAND_BASED_SURVEY", "LAND_BASED_SURVEY_V2",
            "GREEN_SURVEY", "GREEN_SURVEY_V2", "BROWN_SURVEY", "ELECTRIC_METER_TASK",
            "DTP", "DTP_IMPORT", "GP_INFRA", "BLOCK_INFRA", "MANHOLE", "BLOWING",
            "SPLICING", "OTDR", "OTDR_TASK", "ROUTE_MARKER"
        }
        eff_size = min(int(size), 50) if (size and str(size).isdigit() and int(size) > 0) else 50
        req_params = {"page": page, "size": eff_size}
        if task_type:
            ttype_str = str(task_type).upper()
            if ttype_str in valid_types:
                req_params["taskType"] = ttype_str
            else:
                req_params["taskType"] = ttype_str
        
        allowed_keys = {'search', 'query', 'taskType'}
        if params and isinstance(params, dict):
            for k, v in params.items():
                if k in allowed_keys:
                    if k == 'taskType' and str(v).upper() in valid_types:
                        req_params['taskType'] = str(v).upper()
                    elif k != 'taskType':
                        req_params[k] = v

        try:
            return self.get("api/tasks/my-tasks", params=req_params)
        except IlyncAPIException as e:
            if e.status_code == 400 and "taskType" in req_params:
                req_params.pop("taskType", None)
                return self.get("api/tasks/my-tasks", params=req_params)
            raise e

    def get_task_type_counts(self):
        return self.get("api/tasks/my-tasks/type-counts")

    def get_enterprise_roles(self):
        return self.get("api/enterprise/roles")

    def get_survey_photo_urls(self, photo_keys):
        if not photo_keys or not isinstance(photo_keys, list):
            return {"success": True, "data": {}}

        merged = {}
        chunk_size = 40
        previous_timeout = self.timeout
        self.timeout = (5.0, 25.0)
        try:
            for i in range(0, len(photo_keys), chunk_size):
                chunk = photo_keys[i:i + chunk_size]
                try:
                    res = self.post("api/survey/photo-urls", json={"photoKeys": chunk})
                    data = res.get("data") if isinstance(res, dict) else None
                    if isinstance(data, dict):
                        merged.update(data)
                except IlyncAPIException as exc:
                    logger.warning(
                        "Photo URL chunk failed (%s keys at offset %s): %s",
                        len(chunk),
                        i,
                        exc,
                    )
        finally:
            self.timeout = previous_timeout
        return {"success": True, "data": merged}

    # Read-Only Attendance Endpoints (exact iLance / NetInfra APIs)
    def list_attendances(self, params=None):
        return self.get("api/attendance", params=params)

    def get_attendance_detail(self, attendance_id):
        return self.get(f"api/attendance/{attendance_id}")

    def get_attendance_photo_url(self, attendance_id, photo_key):
        return self.get(
            "api/attendance/photo-url",
            params={"attendanceId": attendance_id, "photoKey": photo_key},
        )

    def get_attendance_pending_approval(self):
        return self.get("api/attendance/pending-approval")

    def get_attendance_eligible_users(self):
        return self.get("api/attendance/eligible-users")

    def get_attendance_today(self, for_user_id=None):
        params = {"forUserId": for_user_id} if for_user_id else None
        return self.get("api/attendance/today", params=params)


