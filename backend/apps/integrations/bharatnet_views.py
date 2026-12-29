import re
import logging
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta

from django.conf import settings
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.renderers import JSONRenderer
from rest_framework_simplejwt.authentication import JWTAuthentication

from apps.common.task_scope import get_user_authorized_tasks, has_reflected_execution_data
from apps.common.ttl_cache import (
    shared_ttl_get,
    shared_ttl_set,
    ttl_get,
    ttl_set,
)
from .bharatnet_auth import BharatNetBasicAuthentication
from .bharatnet_token import generate_bharatnet_live_token, verify_bharatnet_live_token
from .exceptions import IlyncNotFoundException, IlyncRateLimitException
from .ilync_client import IlyncClient
from .views import prune_execution_telemetry

logger = logging.getLogger(__name__)

TD_HIERARCHY_CACHE_KEY = "bharatnet_td_hierarchy_tasks_v1"
TD_HIERARCHY_STALE_KEY = f"{TD_HIERARCHY_CACHE_KEY}:stale"
TD_HIERARCHY_TTL = 300
TD_RESPONSE_TTL = 180

# Indian Standard Time (UTC+05:30)
IST = timezone(timedelta(hours=5, minutes=30))

CIRCLE_ALIASES = {
    'AS': 'ASSAM',
    'ASSAM': 'ASSAM',
    'RJ': 'RAJASTHAN',
    'RAJASTHAN': 'RAJASTHAN',
    'HR': 'HARYANA',
    'HARYANA': 'HARYANA',
    'PB': 'PUNJAB',
    'PUNJAB': 'PUNJAB',
    'UPW': 'UPW',
    'UP WEST': 'UPW',
    'UP-WEST': 'UPW',
    'UP_WEST': 'UPW',
    'DL': 'DELHI',
    'DELHI': 'DELHI',
}


def parse_capture_timestamp_to_ist(c_at):
    """
    Authoritative timestamp parsing for depth capture.
    Parses hardware depthometer capture epoch timestamp (ms) or formatted string to an IST datetime object.
    Never uses ingestion or server processing time.
    """
    if not c_at:
        return None
    try:
        # Numeric epoch timestamp in milliseconds or seconds
        if isinstance(c_at, (int, float)):
            sec = float(c_at / 1000.0 if c_at > 1e11 else c_at)
            return datetime.fromtimestamp(sec, tz=IST)

        val_str = str(c_at).strip()
        if not val_str or val_str in ['N/A', '—']:
            return None

        if val_str.isdigit():
            sec = float(float(val_str) / 1000.0 if float(val_str) > 1e11 else float(val_str))
            return datetime.fromtimestamp(sec, tz=IST)

        # DD-MM-YYYY HH:MM:SS format
        m = re.match(r'^(\d{2})[-/](\d{2})[-/](\d{4})(?:\s+(\d{1,2}):(\d{2})(?::(\d{2}))?)?', val_str)
        if m:
            dd, mm, yyyy, h, mnt, sec = m.groups()
            return datetime(int(yyyy), int(mm), int(dd), int(h or 0), int(mnt or 0), int(sec or 0), tzinfo=IST)

        # Standard ISO 8601 string
        clean_iso = val_str.replace('Z', '+00:00')
        dt = datetime.fromisoformat(clean_iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=IST)
        else:
            dt = dt.astimezone(IST)
        return dt
    except Exception:
        return None


class BharatNetTDMonitoringView(APIView):
    """
    BharatNet Phase-3 T&D Monitoring API Endpoint.
    Specification: T&D Monitoring API Integration Specification, Version 1.0, dated 7 June 2026.
    Endpoint: GET /api/v1/bharatnet/td-monitoring/?circle=UPW&date=2026-10-02
    """
    authentication_classes = [JWTAuthentication, BharatNetBasicAuthentication]
    renderer_classes = [JSONRenderer]

    def handle_exception(self, exc):
        if isinstance(exc, AuthenticationFailed):
            return Response(
                {
                    "status": "ERROR",
                    "message": "Invalid or missing Basic authentication credentials"
                },
                status=status.HTTP_401_UNAUTHORIZED,
                headers={"WWW-Authenticate": 'Basic realm="T&D Monitoring"'}
            )
        from rest_framework import exceptions
        if isinstance(exc, exceptions.MethodNotAllowed):
            return Response(
                {
                    "status": "ERROR",
                    "message": f"Method not allowed."
                },
                status=status.HTTP_405_METHOD_NOT_ALLOWED
            )
        if isinstance(exc, exceptions.APIException):
            return super().handle_exception(exc)
        logger.exception("[T&D API] Unexpected exception in td-monitoring")
        return Response(
            {
                "status": "ERROR",
                "message": "An error occurred while processing the T&D monitoring request."
            },
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )

    def get(self, request):
        import sys
        now_ist = datetime.now(IST)
        today_str = now_ist.strftime('%Y-%m-%d')

        # 1. Circle & State filter (case-insensitive with alias resolution)
        raw_circle = (
            request.query_params.get('circle')
            or request.query_params.get('state')
            or ''
        ).strip()

        circle_param_clean = raw_circle.upper()
        if circle_param_clean in ('ALL', '*', ''):
            req_circle_upper = None
        else:
            req_circle_upper = CIRCLE_ALIASES.get(circle_param_clean, circle_param_clean)

        # Optional district, block, and user filters
        district_param = (request.query_params.get('district') or '').strip().upper()
        block_param = (request.query_params.get('block') or '').strip().upper()
        user_param = (request.query_params.get('userId') or request.query_params.get('user_id') or '').strip().upper()

        # 2. Date parameter validation
        raw_date_param = (request.query_params.get('date') or '').strip()
        date_from_param = (request.query_params.get('date_from') or '').strip()
        date_to_param = (request.query_params.get('date_to') or '').strip()

        is_explicit_date = bool(raw_date_param) and raw_date_param.lower() not in ('latest', 'auto', 'recent', 'none')
        is_date_range = bool(date_from_param and date_to_param)

        target_date_dt = None
        if is_explicit_date:
            try:
                target_date_dt = datetime.strptime(raw_date_param, '%Y-%m-%d')
            except ValueError:
                return Response(
                    {
                        "status": "ERROR",
                        "message": f"Invalid date format: '{raw_date_param}'. Expected YYYY-MM-DD format."
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Do not return future timestamps if date is strictly in the future
            if target_date_dt.date() > now_ist.date():
                return Response(
                    {
                        "status": "OK",
                        "message": f"0 blocks reported captures on {raw_date_param}",
                        "results": {
                            "circles": []
                        }
                    },
                    status=status.HTTP_200_OK
                )

        # 3. Security: Check circle authorization for this service account
        service_user = request.user
        if hasattr(service_user, 'is_circle_allowed') and req_circle_upper:
            if not service_user.is_circle_allowed(req_circle_upper):
                return Response(
                    {
                        "status": "ERROR",
                        "message": f"Access denied for requested circle: '{raw_circle}'."
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

        # 4. TTL Cache check for ultra-fast response
        include_extra = (
            request.query_params.get('verbose') == 'true'
            or request.query_params.get('include_details') == 'true'
        )
        force_refresh = (
            request.query_params.get('refresh') == 'true'
            or request.query_params.get('nocache') == 'true'
        )
        is_testing = 'test' in sys.argv or getattr(settings, 'TESTING', False)
        if is_testing:
            force_refresh = True

        cache_key = f"bharatnet_td:{req_circle_upper}:{district_param}:{block_param}:{user_param}:{raw_date_param}:{date_from_param}:{date_to_param}:{include_extra}"
        stale_cache_key = f"{cache_key}:stale"
        if not force_refresh:
            cached_res = shared_ttl_get(cache_key) or ttl_get(cache_key)
            if cached_res is not None:
                return Response(cached_res, status=status.HTTP_200_OK)

        # 5. Fetch 10-task paginated hierarchy WITHOUT telemetry first, sharing cache across workers
        is_bharatnet_service = (
            getattr(request.user, 'role', '') == 'BHARATNET_SERVICE'
            or getattr(request.user, 'username', '') == 'bharatnet_service'
        )
        task_user_scope = None if is_bharatnet_service else request.user
        scope_tag = "bharatnet" if is_bharatnet_service else f"u_{getattr(request.user, 'id', 'anon')}"
        hierarchy_cache_key = f"{TD_HIERARCHY_CACHE_KEY}:{scope_tag}"
        hierarchy_stale_key = f"{TD_HIERARCHY_STALE_KEY}:{scope_tag}"

        tasks = None
        rate_limited = False
        had_hierarchy_error = False

        if not force_refresh and not is_testing:
            tasks = shared_ttl_get(hierarchy_cache_key) or ttl_get(hierarchy_cache_key)

        if tasks is None:
            collected = []
            seen_tids = set()
            page = 0
            max_pages = 15
            extra_params = {'live': 'true'}

            while page < max_pages:
                try:
                    scoped_tasks = get_user_authorized_tasks(
                        user=task_user_scope,
                        request=request,
                        task_type='FIBER_TRENCHING_DUCTING_TASK',
                        page=page,
                        size=10,
                        extra_params=extra_params,
                        expand_hierarchy=True,
                        include_telemetry=False,
                    )
                except IlyncRateLimitException as exc:
                    logger.warning("[T&D API] Rate limit reached fetching hierarchy page=%d: %s", page, exc)
                    rate_limited = True
                    had_hierarchy_error = True
                    break
                except Exception as exc:
                    logger.warning("[T&D API] Error fetching hierarchy page=%d: %s", page, exc)
                    had_hierarchy_error = True
                    break

                page_results = scoped_tasks.get('results', []) if isinstance(scoped_tasks, dict) else []
                total_pages = scoped_tasks.get('totalPages', scoped_tasks.get('total_pages')) if isinstance(scoped_tasks, dict) else None

                if not page_results:
                    break

                for item in page_results:
                    if not isinstance(item, dict):
                        continue
                    tid = str(item.get('id') or item.get('taskCode') or '')
                    if tid and tid in seen_tids:
                        continue
                    if tid:
                        seen_tids.add(tid)
                    collected.append(item)

                if total_pages is not None:
                    try:
                        if page + 1 >= int(total_pages):
                            break
                    except (TypeError, ValueError):
                        break
                else:
                    break

                page += 1

            if (rate_limited or had_hierarchy_error) and not collected:
                stale_res = shared_ttl_get(stale_cache_key) or ttl_get(stale_cache_key)
                if stale_res is not None:
                    return Response(stale_res, status=status.HTTP_200_OK)
                stale_tasks = shared_ttl_get(hierarchy_stale_key) or ttl_get(hierarchy_stale_key)
                if isinstance(stale_tasks, list) and stale_tasks:
                    collected = stale_tasks

            if collected and not rate_limited and not had_hierarchy_error and not is_testing:
                shared_ttl_set(hierarchy_cache_key, collected, ttl_seconds=TD_HIERARCHY_TTL)
                shared_ttl_set(hierarchy_stale_key, collected, ttl_seconds=86400)
                ttl_set(hierarchy_cache_key, collected, ttl_seconds=TD_HIERARCHY_TTL)
                ttl_set(hierarchy_stale_key, collected, ttl_seconds=86400)

            tasks = collected

        # Work on shallow copies so request-specific telemetry doesn't mutate shared cached lists unexpectedly
        tasks = [dict(t) for t in (tasks or []) if isinstance(t, dict)]

        # Track available circles before filtering by requested circle
        all_circles_from_tasks = set()
        scoped_leaf_candidates = []
        for t in tasks:
            loc = t.get('location') or t.get('locationSnapshot') or {}
            task_circle = str(loc.get('circle') or t.get('circle') or loc.get('state') or t.get('state') or 'RAJASTHAN').strip()
            if task_circle:
                all_circles_from_tasks.add(task_circle)
            task_circle_clean = task_circle.upper()
            task_circle_norm = CIRCLE_ALIASES.get(task_circle_clean, task_circle_clean)
            task_district = str(loc.get('district') or t.get('district') or 'OTHER').strip()
            task_block = str(loc.get('blockName') or loc.get('block') or t.get('block') or 'OTHER').strip()

            if req_circle_upper and task_circle_clean != req_circle_upper and task_circle_norm != req_circle_upper:
                continue
            if district_param and task_district.upper() != district_param:
                continue
            if block_param and task_block.upper() != block_param:
                continue

            # Only fetch telemetry for matching circle/district/block leaf tasks with reflected activity
            if isinstance(t.get('taskExecution'), dict) and t.get('taskExecution'):
                continue
            is_leaf = (
                str((t.get('routeSnapshot') if isinstance(t.get('routeSnapshot'), dict) else {}).get('level') or '').upper() == 'SEGMENT'
                or t.get('depth') == 2
                or (t.get('totalSegments') == 0)
                or not t.get('totalSegments')
            )
            if is_leaf and has_reflected_execution_data(t, require_explicit_activity=False):
                scoped_leaf_candidates.append(t)

        if scoped_leaf_candidates and not rate_limited:
            client = IlyncClient(request=request)
            rl_event = threading.Event()

            def _attach_exec(task_obj):
                tid = task_obj.get('id')
                if not tid:
                    return
                exec_key = f"task_exec:{tid}"
                if not is_testing:
                    cached_exec = shared_ttl_get(exec_key) or ttl_get(exec_key)
                    if cached_exec is not None:
                        if isinstance(cached_exec, dict) and not (cached_exec.get('_not_found') or cached_exec.get('_empty')):
                            task_obj['taskExecution'] = cached_exec
                        return
                if rl_event.is_set():
                    return
                try:
                    e_res = client.get_task_execution(tid, timeout=(2.0, 4.0))
                    raw_exec = e_res.get('data') if isinstance(e_res, dict) else None
                    if isinstance(raw_exec, dict) and raw_exec:
                        pruned = prune_execution_telemetry(raw_exec)
                        if not is_testing:
                            shared_ttl_set(exec_key, pruned, ttl_seconds=300)
                            ttl_set(exec_key, pruned, ttl_seconds=300)
                        task_obj['taskExecution'] = pruned
                    elif not is_testing:
                        shared_ttl_set(exec_key, {'_empty': True}, ttl_seconds=600)
                        ttl_set(exec_key, {'_empty': True}, ttl_seconds=600)
                except IlyncRateLimitException:
                    rl_event.set()
                except IlyncNotFoundException:
                    if not is_testing:
                        shared_ttl_set(exec_key, {'_not_found': True}, ttl_seconds=1800)
                        ttl_set(exec_key, {'_not_found': True}, ttl_seconds=1800)
                except Exception as exc:
                    logger.warning("[T&D API] Execution telemetry fetch error for %s: %s", tid, type(exc).__name__)

            workers = min(6, max(1, len(scoped_leaf_candidates)))
            with ThreadPoolExecutor(max_workers=workers) as executor:
                list(executor.map(_attach_exec, scoped_leaf_candidates))
            if rl_event.is_set():
                rate_limited = True

        # 6. Extract depth captures and track available dates per circle
        hero_base_url = getattr(settings, 'HERO_PUBLIC_URL', 'https://hero.pramaanu.co.in').rstrip('/')

        candidate_records = []
        available_dates_per_circle = defaultdict(set)
        all_available_dates = set()

        for t in tasks:
            loc = t.get('location') or t.get('locationSnapshot') or {}
            task_circle = str(loc.get('circle') or t.get('circle') or loc.get('state') or t.get('state') or 'RAJASTHAN').strip()
            task_circle_clean = task_circle.upper()
            task_circle_norm = CIRCLE_ALIASES.get(task_circle_clean, task_circle_clean)
            task_district = str(loc.get('district') or t.get('district') or 'OTHER').strip()
            task_block = str(loc.get('blockName') or loc.get('block') or t.get('block') or 'OTHER').strip()

            # Circle filtering (case-insensitive with alias resolution)
            if req_circle_upper:
                if task_circle_clean != req_circle_upper and task_circle_norm != req_circle_upper:
                    continue

            # District & Block filtering
            if district_param and task_district.upper() != district_param:
                continue
            if block_param and task_block.upper() != block_param:
                continue

            ex = t.get('taskExecution') if isinstance(t.get('taskExecution'), dict) else {}
            fd = ex.get('fieldData') if isinstance(ex.get('fieldData'), dict) else {}
            tr = fd.get('trenching') if isinstance(fd.get('trenching'), dict) else {}
            shots = tr.get('hddShot') if isinstance(tr.get('hddShot'), list) else []

            mach = tr.get('trenchingMachineDetails') if isinstance(tr.get('trenchingMachineDetails'), dict) else {}
            machine_id = str(mach.get('machineId') or t.get('machineId') or 'HDD-001').strip()

            op = tr.get('operatorDetails') if isinstance(tr.get('operatorDetails'), dict) else {}
            op_name = str(op.get('name') or t.get('assigneeName') or 'Operator').strip()
            op_id = str(t.get('assigneeUserId') or op.get('id') or op.get('userId') or t.get('taskCode') or 'OP-001').strip()
            task_id = str(t.get('id') or t.get('taskCode') or '')

            # User filter
            if user_param and op_id.upper() != user_param and op_name.upper() != user_param:
                continue

            group_key = f"{machine_id}_{op_id}"

            for s in shots:
                if not isinstance(s, dict):
                    continue
                dps = s.get('depthCapture') or []
                for dp in dps:
                    if not isinstance(dp, dict):
                        continue
                    depth_val = dp.get('depth')
                    if depth_val is None:
                        continue
                    try:
                        depth_meters = round(float(depth_val), 2)
                    except (ValueError, TypeError):
                        continue

                    # Authoritative device timestamp
                    img = dp.get('depthoMeterImage') if isinstance(dp.get('depthoMeterImage'), dict) else {}
                    c_at_raw = img.get('capturedAt') or dp.get('capturedAt') or dp.get('depthCaptureStartTime')
                    cap_dt = parse_capture_timestamp_to_ist(c_at_raw)
                    if not cap_dt or cap_dt > now_ist:
                        continue

                    cap_date_str = cap_dt.strftime('%Y-%m-%d')
                    available_dates_per_circle[task_circle_norm].add(cap_date_str)
                    available_dates_per_circle[task_circle].add(cap_date_str)
                    all_available_dates.add(cap_date_str)

                    dp_lat = (
                        dp.get('latitude')
                        or img.get('latitude')
                        or s.get('latitude')
                        or loc.get('latitude')
                    )
                    dp_lng = (
                        dp.get('longitude')
                        or img.get('longitude')
                        or s.get('longitude')
                        or loc.get('longitude')
                    )
                    try:
                        dp_lat = float(dp_lat) if dp_lat is not None else None
                        dp_lng = float(dp_lng) if dp_lng is not None else None
                    except (ValueError, TypeError):
                        dp_lat = None
                        dp_lng = None

                    if (dp_lat is None or dp_lat == 0) and tr.get('pitDetails'):
                        pits_list = tr.get('pitDetails')
                        if isinstance(pits_list, list) and len(pits_list) > 0 and isinstance(pits_list[0], dict):
                            try:
                                dp_lat = float(pits_list[0].get('latitude')) if pits_list[0].get('latitude') is not None else None
                                dp_lng = float(pits_list[0].get('longitude')) if pits_list[0].get('longitude') is not None else None
                            except (ValueError, TypeError):
                                pass

                    candidate_records.append({
                        'circle': task_circle,
                        'circle_norm': task_circle_norm,
                        'district': task_district,
                        'block': task_block,
                        'group_key': group_key,
                        'task_id': task_id,
                        'machine_id': machine_id,
                        'op_name': op_name,
                        'op_id': op_id,
                        'depth_meters': depth_meters,
                        'cap_dt': cap_dt,
                        'cap_date_str': cap_date_str,
                        'latitude': dp_lat,
                        'longitude': dp_lng,
                    })

        # 7. Filter captures by target date per circle
        hierarchy = defaultdict(lambda: defaultdict(lambda: defaultdict(dict)))

        for rec in candidate_records:
            c_norm = rec['circle_norm']
            c_raw = rec['circle']
            cap_date_str = rec['cap_date_str']

            if is_date_range:
                if cap_date_str < date_from_param or cap_date_str > date_to_param:
                    continue
            elif is_explicit_date and target_date_dt.date() != now_ist.date():
                # Strict historical date match (e.g. 2025-01-01, 2026-10-02, 2026-10-01)
                if cap_date_str != raw_date_param:
                    continue
            else:
                # Either no date passed, or date passed is today (or date=latest)
                # Find effective date for this circle
                c_dates = available_dates_per_circle.get(c_norm) or available_dates_per_circle.get(c_raw) or set()
                if today_str in c_dates:
                    effective_circle_date = today_str
                elif c_dates:
                    effective_circle_date = max(c_dates)
                else:
                    effective_circle_date = today_str

                if cap_date_str != effective_circle_date:
                    continue

            task_circle = rec['circle']
            task_district = rec['district']
            task_block = rec['block']
            group_key = rec['group_key']
            cap_dt = rec['cap_dt']

            existing = hierarchy[task_circle][task_district][task_block].get(group_key)
            if not existing or cap_dt > existing['_dt']:
                iso_time = cap_dt.strftime('%Y-%m-%dT%H:%M:%S+05:30')
                secure_token = generate_bharatnet_live_token(
                    task_id=rec['task_id'],
                    machine_id=rec['machine_id'],
                    user_id=rec['op_id'],
                    date_str=cap_date_str
                )
                from urllib.parse import quote_plus
                dynamic_map_url = (
                    f"{hero_base_url}/map-view/{rec['task_id']}?"
                    f"userName={quote_plus(str(rec['op_name'] or ''))}&"
                    f"block={quote_plus(str(task_block or ''))}&"
                    f"district={quote_plus(str(task_district or ''))}&"
                    f"state={quote_plus(str(task_circle or ''))}&"
                    f"date={quote_plus(str(cap_date_str or ''))}&"
                    f"mode=user&"
                    f"isBharatNet=true"
                )

                hierarchy[task_circle][task_district][task_block][group_key] = {
                    '_dt': cap_dt,
                    'url': f"{hero_base_url}/live-view/{secure_token}",
                    'map_url': dynamic_map_url,
                    'lastDepthCapturedAt': iso_time,
                    'userName': rec['op_name'],
                    'userId': rec['op_id'],
                    'machineId': rec['machine_id'],
                    'depthMeters': rec['depth_meters'],
                    'latitude': rec['latitude'],
                    'longitude': rec['longitude'],
                    'state': task_circle,
                    'district': task_district,
                    'block': task_block,
                }

        # 8. Build Schema A output
        circles_list = []
        total_blocks_count = 0

        for c_name in sorted(hierarchy.keys()):
            districts_list = []
            for d_name in sorted(hierarchy[c_name].keys()):
                blocks_list = []
                for b_name in sorted(hierarchy[c_name][d_name].keys()):
                    users_dict = hierarchy[c_name][d_name][b_name]
                    if not users_dict:
                        continue
                    total_blocks_count += 1
                    sorted_records = sorted(
                        users_dict.values(),
                        key=lambda x: x['_dt'],
                        reverse=True
                    )
                    user_urls = []
                    for r in sorted_records:
                        if include_extra:
                            clean_rec = dict(r)
                            clean_rec.pop('_dt', None)
                            clean_rec.pop('userId', None)
                            clean_rec.pop('machineId', None)
                        else:
                            clean_rec = {
                                'userName': r.get('userName'),
                                'lastDepthCapturedAt': r.get('lastDepthCapturedAt'),
                                'url': r.get('url'),
                                'map_url': r.get('map_url'),
                            }
                        user_urls.append(clean_rec)

                    blocks_list.append({
                        "block_name": b_name,
                        "user_urls": user_urls
                    })

                if blocks_list:
                    districts_list.append({
                        "district_name": d_name,
                        "blocks": blocks_list
                    })

            if districts_list:
                circles_list.append({
                    "circle_name": c_name,
                    "districts": districts_list
                })

        # 9. Format response metadata
        if req_circle_upper and (req_circle_upper in available_dates_per_circle):
            latest_scope_date = max(available_dates_per_circle[req_circle_upper])
        elif all_available_dates:
            latest_scope_date = max(all_available_dates)
        else:
            latest_scope_date = today_str

        if is_date_range:
            effective_date_str = f"{date_from_param} to {date_to_param}"
        elif is_explicit_date and target_date_dt.date() != now_ist.date():
            effective_date_str = raw_date_param
        else:
            effective_date_str = latest_scope_date

        if total_blocks_count == 0 and is_explicit_date and target_date_dt.date() != now_ist.date():
            message_str = f"0 blocks reported captures on {raw_date_param}"
        else:
            message_str = f"{total_blocks_count} blocks reported captures on {effective_date_str}"

        all_circles_set = set(all_circles_from_tasks)
        for k in available_dates_per_circle.keys():
            all_circles_set.add(k)

        response_payload = {
            "status": "OK",
            "message": message_str,
            "date": effective_date_str,
            "latest_available_date": latest_scope_date,
            "available_circles": sorted(list(all_circles_set)),
            "results": {
                "circles": circles_list
            }
        }

        if (rate_limited or had_hierarchy_error) and not circles_list:
            stale_res = shared_ttl_get(stale_cache_key) or ttl_get(stale_cache_key)
            if stale_res is not None:
                return Response(stale_res, status=status.HTTP_200_OK)

        if not force_refresh and not rate_limited and not had_hierarchy_error:
            shared_ttl_set(cache_key, response_payload, ttl_seconds=TD_RESPONSE_TTL)
            shared_ttl_set(stale_cache_key, response_payload, ttl_seconds=86400)
            ttl_set(cache_key, response_payload, ttl_seconds=TD_RESPONSE_TTL)
            ttl_set(stale_cache_key, response_payload, ttl_seconds=86400)

        return Response(response_payload, status=status.HTTP_200_OK)



class BharatNetLiveViewAPIView(APIView):
    """
    Secure Read-Only Live View Data API for BharatNet Phase-3 integration.
    Validates token and returns sanitized GIS execution data (paths, pits, depth graph)
    without exposing operator phone numbers, PII, or internal credentials.
    """
    authentication_classes = []
    permission_classes = []
    renderer_classes = [JSONRenderer]

    def get(self, request, token):
        token_data = verify_bharatnet_live_token(token)
        if not token_data:
            return Response(
                {"status": "ERROR", "message": "Invalid, expired, or tampered live-view token."},
                status=status.HTTP_403_FORBIDDEN
            )

        task_id = token_data.get('tid')
        date_str = token_data.get('d')
        machine_id = token_data.get('m')
        user_id = token_data.get('u')

        client = IlyncClient(request=request)
        exec_data = None
        try:
            res = client.get_task_execution(task_id)
            if res and isinstance(res, dict) and res.get('data'):
                exec_data = res.get('data')
        except Exception as e:
            logger.warning(f"[BharatNetLiveView] Task execution lookup failed for {task_id}: {e}")

        # Task detail snapshot
        task_detail = None
        try:
            td_res = client.get_task_by_id(task_id)
            if td_res and isinstance(td_res, dict) and td_res.get('data'):
                task_detail = td_res.get('data')
        except Exception:
            pass

        loc = (task_detail or {}).get('location') or (task_detail or {}).get('locationSnapshot') or {}
        fd = (exec_data or {}).get('fieldData') or {}
        tr = fd.get('trenching') or {}

        # Sanitize depth captures and pits
        sanitized_shots = []
        shots = tr.get('hddShot') if isinstance(tr.get('hddShot'), list) else []
        for s in shots:
            if not isinstance(s, dict):
                continue
            dps = s.get('depthCapture') or []
            sanitized_dps = []
            for dp in dps:
                if not isinstance(dp, dict):
                    continue
                img = dp.get('depthoMeterImage') if isinstance(dp.get('depthoMeterImage'), dict) else {}
                c_at = img.get('capturedAt') or dp.get('capturedAt')
                cap_dt = parse_capture_timestamp_to_ist(c_at)
                iso_str = cap_dt.strftime('%Y-%m-%dT%H:%M:%S+05:30') if cap_dt else None

                sanitized_dps.append({
                    'depth': dp.get('depth'),
                    'capturedAt': iso_str,
                    'latitude': dp.get('latitude') or img.get('latitude'),
                    'longitude': dp.get('longitude') or img.get('longitude'),
                    'offset': dp.get('offsetFromCenterOfRoad'),
                })
            sanitized_shots.append({
                'shotName': s.get('hddShotName'),
                'lengthMeters': s.get('tentativeShotLength') or s.get('lengthMeters'),
                'depthCaptures': sanitized_dps
            })

        sanitized_pits = []
        pits = tr.get('pitDetails') if isinstance(tr.get('pitDetails'), list) else []
        for p in pits:
            if not isinstance(p, dict):
                continue
            sanitized_pits.append({
                'pitName': p.get('pitName') or p.get('pitSerialNo'),
                'latitude': p.get('latitude'),
                'longitude': p.get('longitude'),
                'type': p.get('pitType'),
            })

        return Response({
            "status": "OK",
            "data": {
                "taskId": task_id,
                "taskCode": (task_detail or {}).get('taskCode'),
                "circle": loc.get('circle') or 'RAJASTHAN',
                "district": loc.get('district') or 'OTHER',
                "block": loc.get('blockName') or loc.get('block') or 'OTHER',
                "machineId": machine_id,
                "userId": user_id,
                "date": date_str,
                "shots": sanitized_shots,
                "pits": sanitized_pits,
            }
        }, status=status.HTTP_200_OK)
