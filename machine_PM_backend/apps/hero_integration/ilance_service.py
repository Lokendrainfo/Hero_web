import json
import logging
import os
import re
import threading
import time
from typing import Any

import jwt
import requests
from django.conf import settings
from rest_framework.exceptions import AuthenticationFailed, NotFound, PermissionDenied, ValidationError

from .models import HeroAPIKey, HeroUser, HeroVendor, ILanceUser
from .permissions import get_primary_pm_role, is_pm_admin, normalize_role_code

logger = logging.getLogger(__name__)


def normalize_user_source(raw_source: str | None, default: str = 'HERO') -> str:
    val = str(raw_source or '').strip().upper()
    if not val:
        return default
    if val in ('HERO', 'HERO_PORTAL', 'HERO_WEB'):
        return 'HERO'
    if val in ('ILANCE', 'ILYNC', 'ILANCE_PORTAL', 'ILYNC_PORTAL'):
        return 'ILANCE'
    raise ValidationError({"user_source": f"Unsupported user_source '{raw_source}'. Must be 'HERO' or 'ILANCE'."})


def get_user_source(user) -> str:
    if not user:
        return 'HERO'
    src = getattr(user, 'user_source', None)
    if str(src or '').upper() == 'ILANCE':
        return 'ILANCE'
    return 'HERO'


def is_ilance_user(user) -> bool:
    return get_user_source(user) == 'ILANCE'


_SAFE_USER_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._:@-]{0,127}$')


def validate_user_id_value(raw_val) -> str:
    """
    Validates that a client-supplied user_id is either a positive integer ID (HERO)
    or a valid non-empty identifier string such as a 24-character hex iLance ObjectId.
    Rejects empty, whitespace, null literals, negative numbers, or malformed values.
    """
    if raw_val is None or isinstance(raw_val, bool):
        raise ValidationError({"user_id": "user_id cannot be empty."})
    val = str(raw_val).strip()
    if not val or val.lower() in ('none', 'null', 'undefined', 'nan'):
        raise ValidationError({"user_id": "user_id cannot be empty."})
    if not _SAFE_USER_ID_RE.fullmatch(val):
        raise ValidationError(
            {"user_id": "Invalid user_id format. Expected an integer HERO ID or valid string iLance ID."}
        )
    if val.isdigit() and int(val) <= 0:
        raise ValidationError({"user_id": "user_id must be a positive ID."})
    return val


def parse_optional_bigint(raw_val) -> int | None:
    if raw_val in (None, ''):
        return None
    s = str(raw_val).strip()
    if s.isdigit():
        val = int(s)
        if 0 <= val <= 9223372036854775807:
            return val
    return None


def extract_user_identity(user) -> dict[str, Any]:
    if not user:
        return {
            'int_id': None,
            'user_id': '',
            'user_source': 'HERO',
            'username': '',
            'display_name': '',
        }
    src = get_user_source(user)
    raw_id = getattr(user, 'id', None)
    str_id = '' if raw_id is None else str(raw_id).strip()
    int_id = parse_optional_bigint(raw_id)
    username = str(getattr(user, 'username', '') or '').strip()
    display_name = user.get_display_name() if hasattr(user, 'get_display_name') else (username or str_id)
    return {
        'int_id': int_id,
        'user_id': str_id,
        'user_source': src,
        'username': username,
        'display_name': display_name,
    }


class ILanceService:
    """
    Verifies iLance / iLync JWT Bearer tokens and resolves iLance user identities + roles/hierarchy
    without creating duplicate accounts in HERO's `authentication_user` table.
    """

    _lock = threading.RLock()
    _cached_service_token: str | None = None

    @staticmethod
    def get_base_url() -> str:
        base = (
            getattr(settings, 'ILANCE_BASE_URL', None)
            or getattr(settings, 'ILYNC_BASE_URL', None)
            or os.getenv('ILANCE_BASE_URL')
            or os.getenv('ILYNC_BASE_URL')
            or 'https://ilync.tech'
        )
        base = str(base).strip().rstrip('/')
        if base.endswith('/api'):
            base = base[:-4]
        return base

    @staticmethod
    def _decode_unverified(raw_token: str) -> tuple[dict[str, Any], dict[str, Any]]:
        try:
            header = jwt.get_unverified_header(raw_token) or {}
            claims = jwt.decode(raw_token, options={'verify_signature': False}) or {}
            return header, claims
        except Exception as exc:
            raise AuthenticationFailed(f"Invalid JWT format: {exc}")

    @classmethod
    def detect_jwt_source(cls, raw_token: str) -> str:
        header, claims = cls._decode_unverified(raw_token)
        src = str(
            claims.get('user_source')
            or claims.get('source')
            or claims.get('portal')
            or ''
        ).strip().upper()
        if src in ('ILANCE', 'ILYNC'):
            return 'ILANCE'
        if src == 'HERO':
            return 'HERO'

        iss = str(claims.get('iss') or '').strip().lower()
        if 'ilance' in iss or 'ilync' in iss:
            return 'ILANCE'
        if 'hero' in iss:
            return 'HERO'

        # Django SimpleJWT access tokens carry `token_type` and integer `user_id`
        if claims.get('token_type') and claims.get('user_id') is not None:
            if str(claims.get('user_id')).strip().isdigit():
                return 'HERO'
            return 'ILANCE'

        # iLance tokens carry `sub` (often non-integer ObjectId/UUID) + `entId` or HS384/HS512 without `token_type`
        alg = str(header.get('alg') or '').upper()
        if claims.get('entId') is not None or (claims.get('sub') and not claims.get('token_type') and alg in ('HS384', 'HS512', 'RS256')):
            return 'ILANCE'
        if claims.get('sub') and claims.get('user_id') is None:
            return 'ILANCE'

        return 'HERO'

    @classmethod
    def _fetch_upstream_user(cls, user_id: str, bearer_token: str, timeout: float = 8.0) -> tuple[int, dict[str, Any] | None]:
        base = cls.get_base_url()
        url = f"{base}/api/users/id/{user_id}"
        headers = {
            'Authorization': f'Bearer {bearer_token}',
            'Accept': 'application/json',
        }
        try:
            resp = requests.get(url, headers=headers, timeout=timeout)
        except requests.RequestException as exc:
            logger.warning("[ILanceService] Failed contacting upstream user endpoint: %s", type(exc).__name__)
            return 503, None

        if resp.status_code == 200:
            try:
                body = resp.json()
            except ValueError:
                return 502, None
            data = body.get('data') if isinstance(body, dict) and isinstance(body.get('data'), dict) else body
            return 200, data if isinstance(data, dict) else None
        return resp.status_code, None

    @classmethod
    def _get_service_token(cls) -> str:
        static_tok = (
            getattr(settings, 'ILANCE_API_TOKEN', None)
            or getattr(settings, 'ILYNC_API_TOKEN', None)
            or os.getenv('ILANCE_API_TOKEN')
            or os.getenv('ILYNC_API_TOKEN')
            or ''
        ).strip()
        if static_tok:
            try:
                _, claims = cls._decode_unverified(static_tok)
                exp = claims.get('exp')
                if exp is None or int(exp) > int(time.time()) + 60:
                    return static_tok
            except Exception:
                pass

        with cls._lock:
            if cls._cached_service_token:
                try:
                    _, claims = cls._decode_unverified(cls._cached_service_token)
                    exp = claims.get('exp')
                    if exp is None or int(exp) > int(time.time()) + 60:
                        return cls._cached_service_token
                except Exception:
                    cls._cached_service_token = None

            phone = (
                getattr(settings, 'ILYNC_PHONE_NUMBER', None)
                or os.getenv('ILYNC_PHONE_NUMBER')
                or getattr(settings, 'ILANCE_PHONE_NUMBER', None)
                or os.getenv('ILANCE_PHONE_NUMBER')
                or ''
            ).strip()
            password = (
                getattr(settings, 'ILYNC_PASSWORD', None)
                or os.getenv('ILYNC_PASSWORD')
                or getattr(settings, 'ILANCE_PASSWORD', None)
                or os.getenv('ILANCE_PASSWORD')
                or ''
            ).strip()
            if not phone or not password:
                if static_tok:
                    return static_tok
                raise AuthenticationFailed("iLance service authentication is not configured.")

            base = cls.get_base_url()
            try:
                resp = requests.post(
                    f"{base}/api/auth/login",
                    json={'phoneNumber': phone, 'password': password},
                    headers={'Accept': 'application/json', 'Content-Type': 'application/json'},
                    timeout=8.0,
                )
            except requests.RequestException as exc:
                raise AuthenticationFailed(f"Unable to reach iLance auth service: {type(exc).__name__}")

            if resp.status_code not in (200, 201):
                raise AuthenticationFailed("Unable to authenticate iLance service client.")

            data = resp.json()
            payload = data.get('data') if isinstance(data.get('data'), dict) else data
            token = (
                payload.get('accessToken')
                or payload.get('token')
                or payload.get('access_token')
                or ''
            ).strip()
            if not token:
                raise AuthenticationFailed("iLance service login did not return a token.")
            cls._cached_service_token = token
            return token

    @classmethod
    def verify_ilance_jwt(cls, raw_token: str) -> ILanceUser:
        header, unverified = cls._decode_unverified(raw_token)
        ilance_uid = str(
            unverified.get('sub')
            or unverified.get('user_id')
            or unverified.get('id')
            or ''
        ).strip()
        if not ilance_uid:
            raise AuthenticationFailed("iLance token missing subject/user identifier.")

        jwt_secret = (
            getattr(settings, 'ILANCE_JWT_SECRET', None)
            or getattr(settings, 'ILYNC_JWT_SECRET', None)
            or os.getenv('ILANCE_JWT_SECRET')
            or os.getenv('ILYNC_JWT_SECRET')
            or ''
        ).strip()

        verified_claims = None
        if jwt_secret:
            alg = str(header.get('alg') or 'HS256').upper()
            allowed_algs = getattr(settings, 'ILANCE_JWT_ALGORITHMS', ['HS256', 'HS384', 'HS512'])
            if alg not in allowed_algs:
                raise AuthenticationFailed(f"Unsupported iLance JWT algorithm '{alg}'.")
            try:
                verified_claims = jwt.decode(
                    raw_token,
                    jwt_secret,
                    algorithms=allowed_algs,
                    options={'verify_exp': True, 'verify_aud': False},
                )
            except jwt.ExpiredSignatureError:
                raise AuthenticationFailed("iLance authentication token has expired.")
            except jwt.InvalidTokenError as exc:
                raise AuthenticationFailed(f"Invalid iLance authentication token: {exc}")

            # When upstream verification is also desired, fetch if configured, otherwise trust verified claims
            if getattr(settings, 'ILANCE_FETCH_PROFILE_ON_VERIFIED_JWT', False):
                code, profile = cls._fetch_upstream_user(ilance_uid, raw_token)
                if code == 200 and profile:
                    return cls.build_principal_from_profile(profile, claims=verified_claims)
                if code in (401, 403, 404):
                    raise AuthenticationFailed("iLance user verification failed.")
            return cls.build_principal_from_profile(verified_claims, claims=verified_claims)

        # No local shared secret: verify directly against upstream iLance API using the caller's token
        exp = unverified.get('exp')
        if exp is not None and int(exp) <= int(time.time()):
            raise AuthenticationFailed("iLance authentication token has expired.")

        code, profile = cls._fetch_upstream_user(ilance_uid, raw_token)
        if code in (401, 403):
            raise AuthenticationFailed("Invalid or expired iLance token.")
        if code == 404:
            raise AuthenticationFailed("Authenticated iLance user not found.")
        if code != 200 or not profile:
            raise AuthenticationFailed("Unable to verify iLance authentication token.")

        returned_id = str(profile.get('id') or profile.get('userId') or ilance_uid).strip()
        if returned_id != ilance_uid:
            raise AuthenticationFailed("iLance token subject mismatch.")

        principal = cls.build_principal_from_profile(profile, claims=unverified)
        if not principal.is_active:
            raise AuthenticationFailed("iLance user account is inactive.")
        return principal

    @classmethod
    def fetch_ilance_user_by_id(cls, user_id: str) -> ILanceUser:
        uid = str(user_id or '').strip()
        if not uid:
            raise ValidationError({"user_id": "user_id is required for iLance user lookup."})

        service_token = cls._get_service_token()
        code, profile = cls._fetch_upstream_user(uid, service_token)
        if code == 401:
            # Force re-login once
            with cls._lock:
                cls._cached_service_token = None
            service_token = cls._get_service_token()
            code, profile = cls._fetch_upstream_user(uid, service_token)

        if code == 404:
            raise NotFound(f"User with id '{uid}' not found in iLance User Master.")
        if code != 200 or not profile:
            raise AuthenticationFailed(f"Unable to validate iLance user '{uid}'.")

        principal = cls.build_principal_from_profile(profile, claims=profile)
        if not principal.is_active:
            raise ValidationError({"user_id": f"iLance user '{principal.username}' is inactive."})
        return principal

    @classmethod
    def build_principal_from_profile(cls, profile: dict[str, Any], claims: dict[str, Any] | None = None) -> ILanceUser:
        merged = {**(claims or {}), **(profile or {})}
        uid = str(
            merged.get('id')
            or merged.get('userId')
            or merged.get('user_id')
            or merged.get('sub')
            or ''
        ).strip()
        if not uid:
            raise AuthenticationFailed("iLance profile missing user ID.")

        status_str = str(merged.get('status') or '').strip().upper()
        active_flag = merged.get('active')
        if active_flag is None:
            active_flag = merged.get('is_active')
        if active_flag is None:
            is_active = status_str not in ('INACTIVE', 'DISABLED', 'SUSPENDED', 'DELETED')
        else:
            is_active = bool(active_flag) and (status_str not in ('INACTIVE', 'DISABLED', 'SUSPENDED', 'DELETED'))

        raw_roles: list[str] = []
        for field_name in ('role', 'roleKey', 'roleName', 'designation', 'userLevel'):
            v = merged.get(field_name)
            if v and str(v).strip():
                raw_roles.append(str(v).strip())
        for list_field in ('roles', 'roleKeys', 'roleNames'):
            vals = merged.get(list_field)
            if isinstance(vals, (list, tuple, set)):
                for item in vals:
                    if item and str(item).strip():
                        raw_roles.append(str(item).strip())

        role_codes: list[str] = []
        for r in raw_roles:
            norm = normalize_role_code(r)
            if norm and norm not in role_codes:
                role_codes.append(norm)
        if not role_codes:
            role_codes = ['VIEWER']

        is_admin = 'ADMIN' in role_codes or 'SUPER_ADMIN' in role_codes

        # Check explicit permission / feature overrides
        can_submit = True
        if 'can_submit_maintenance' in merged and merged.get('can_submit_maintenance') is not None:
            can_submit = bool(merged.get('can_submit_maintenance'))
        elif 'can_submit' in merged and merged.get('can_submit') is not None:
            can_submit = bool(merged.get('can_submit'))

        perms = merged.get('permissions') or merged.get('features')
        if isinstance(perms, (list, tuple, set)):
            perm_set = {str(p).strip().lower() for p in perms if str(p).strip()}
            if 'maintenance.deny' in perm_set or 'pm.deny' in perm_set or 'no_maintenance' in perm_set:
                can_submit = False
        elif isinstance(perms, dict):
            if perms.get('maintenance') is False or perms.get('can_submit_maintenance') is False:
                can_submit = False

        # Resolve vendor/company hierarchy bindings against HeroVendor master
        vendor_ext_ids: list[str] = []
        raw_vendor_pks: list[int] = []
        vendor_scoped = False

        for key in ('vendorId', 'vendor_id', 'partnerId', 'partner_id', 'vendorExternalId', 'vendor_external_id'):
            val = merged.get(key)
            if val not in (None, ''):
                vendor_scoped = True
                if str(val).isdigit() and key in ('vendor_id', 'vendorId'):
                    raw_vendor_pks.append(int(val))
                else:
                    vendor_ext_ids.append(str(val).strip())

        for list_key in ('vendorIds', 'vendor_ids', 'vendor_external_ids', 'vendors'):
            items = merged.get(list_key)
            if isinstance(items, (list, tuple)):
                vendor_scoped = True
                for item in items:
                    if isinstance(item, dict):
                        cid = item.get('id') or item.get('vendorId') or item.get('externalVendorId') or item.get('external_vendor_id')
                        if cid not in (None, ''):
                            if str(cid).isdigit():
                                raw_vendor_pks.append(int(cid))
                            else:
                                vendor_ext_ids.append(str(cid).strip())
                    elif item not in (None, ''):
                        if str(item).isdigit():
                            raw_vendor_pks.append(int(item))
                        else:
                            vendor_ext_ids.append(str(item).strip())

        resolved_vendor_ids: list[int] | None = None
        primary_vendor_id: int | None = None
        if not is_admin and vendor_scoped:
            resolved_vendor_ids = list(dict.fromkeys(raw_vendor_pks))
            if vendor_ext_ids:
                matched_pks = list(
                    HeroVendor.objects.filter(
                        external_vendor_id__in=vendor_ext_ids,
                        is_active=True,
                    ).values_list('id', flat=True)
                )
                for pk in matched_pks:
                    if pk not in resolved_vendor_ids:
                        resolved_vendor_ids.append(pk)
            if resolved_vendor_ids:
                primary_vendor_id = resolved_vendor_ids[0]

        assigned_machines_raw = merged.get('assigned_machines') or merged.get('assignedMachines') or merged.get('machine_ids')
        assigned_machine_ids = None
        if isinstance(assigned_machines_raw, (list, tuple)):
            assigned_machine_ids = []
            for m in assigned_machines_raw:
                if isinstance(m, dict):
                    mid = m.get('id') or m.get('machine_id') or m.get('code') or m.get('chassisNo')
                    if mid is not None:
                        assigned_machine_ids.append(str(mid))
                elif m is not None:
                    assigned_machine_ids.append(str(m))

        explicit_freqs = merged.get('allowed_frequencies') or merged.get('frequencies')
        if not isinstance(explicit_freqs, (list, tuple)):
            explicit_freqs = None
        explicit_acts = merged.get('allowed_activities') or merged.get('activity_ids')
        if not isinstance(explicit_acts, (list, tuple)):
            explicit_acts = None

        username = str(
            merged.get('username')
            or merged.get('empId')
            or merged.get('employeeId')
            or merged.get('phoneNumber')
            or merged.get('email')
            or uid
        ).strip()
        full_name = str(
            merged.get('name')
            or merged.get('fullName')
            or (f"{merged.get('firstName', '')} {merged.get('lastName', '')}".strip())
            or username
        ).strip()

        primary_role = 'ADMIN' if is_admin else next(
            (r for r in ('AREA_MANAGER', 'FIELD_ENGINEER', 'OPERATOR') if r in role_codes),
            role_codes[0],
        )

        return ILanceUser(
            user_id=uid,
            username=username,
            full_name=full_name,
            email=str(merged.get('email') or '').strip(),
            phone_number=str(merged.get('phoneNumber') or merged.get('phone') or '').strip(),
            employee_id=str(merged.get('empId') or merged.get('employeeId') or '').strip(),
            role=primary_role,
            role_codes=role_codes,
            is_active=is_active,
            is_superuser=is_admin,
            vendor_id=primary_vendor_id,
            vendor_ids=resolved_vendor_ids,
            vendor_external_ids=vendor_ext_ids,
            assigned_machine_ids=assigned_machine_ids,
            explicit_frequencies=explicit_freqs,
            explicit_activities=explicit_acts,
            can_submit_maintenance=can_submit,
            hierarchy={
                'enterpriseId': merged.get('entId') or merged.get('enterpriseId'),
                'userLevel': merged.get('userLevel'),
                'companies': merged.get('companies') or [],
                'circles': merged.get('circles') or [],
                'districts': merged.get('districts') or [],
                'blockIds': merged.get('blockIds') or [],
                'designation': merged.get('designation'),
            },
        )


UNTRUSTED_IDENTITY_PAYLOAD_FIELDS = (
    'submitted_by_id',
    'submitted_by_user_id',
    'submitted_by_source',
    'submitted_by_username',
    'submitted_by_name',
    'submitted_by_role',
    'operator_name',
    'assigned_operator',
    'user_role',
    'role',
    'vendor_name',
    'vendor_id',
)


def _resolve_hero_user_by_int_id(raw_id, error_label: str | None = None) -> HeroUser:
    """Resolves an active HERO user strictly from an integer PK without querying HeroUser for string IDs."""
    id_str = str(raw_id).strip()
    if not id_str.isdigit():
        raise ValidationError({"user_id": "HERO user_id must be a valid positive integer ID."})
    target_user = HeroUser.objects.select_related('vendor').filter(id=int(id_str)).first()
    if not target_user:
        raise NotFound(error_label or f"User with id '{raw_id}' not found in HERO User Master.")
    if not target_user.is_active:
        raise ValidationError({"user_id": f"User '{target_user.username}' is inactive."})
    return target_user


def _resolve_user_by_source(uid_str: str, source: str, raw_display_id=None):
    """Dispatches identity lookup strictly to HERO (`HeroUser`) or iLance (`ILanceService`)."""
    if source == 'ILANCE':
        return ILanceService.fetch_ilance_user_by_id(uid_str)
    return _resolve_hero_user_by_int_id(uid_str, error_label=f"User with id '{raw_display_id or uid_str}' not found in HERO User Master.")


def resolve_authenticated_identity(
    request,
    raw_user_id=None,
    raw_user_source=None,
    allow_admin_delegation: bool = True,
):
    """
    Centralized HERO + iLance identity resolver across mobile and web PM endpoints.

    - Supports integer HERO user IDs (e.g. `1025`) and 24-character hex / string iLance IDs
      (e.g. `6a95114cf475d920736bd827`).
    - For Bearer JWT authentication: derives identity and portal source (`HERO` or `ILANCE`)
      from the verified token context, never queries `HeroUser` for iLance IDs, and rejects
      conflicting client-supplied `user_id`/`user_source` spoofing attempts.
    - For X-API-Key authentication: resolves explicitly supplied `(user_id, user_source)`
      against the appropriate identity provider (inferring `HERO` for digit IDs and `ILANCE`
      for non-integer string IDs when `user_source` is omitted), while keeping non-admin
      operator-bound keys locked to their owner.
    """
    is_api_key_auth = isinstance(getattr(request, 'auth', None), HeroAPIKey)
    header_source = request.META.get('HTTP_X_USER_SOURCE') if hasattr(request, 'META') else None
    supplied_source = raw_user_source if raw_user_source not in (None, '') else header_source

    if not is_api_key_auth:
        if not request.user or not getattr(request.user, 'is_authenticated', False):
            raise PermissionDenied("Authentication credentials were not provided.")

        auth_ident = extract_user_identity(request.user)
        auth_source = auth_ident['user_source']

        if supplied_source not in (None, ''):
            norm_supplied_src = normalize_user_source(supplied_source)
            if norm_supplied_src != auth_source and not (allow_admin_delegation and is_pm_admin(request.user)):
                raise PermissionDenied("Authenticated token source does not match supplied user_source.")

        if raw_user_id not in (None, ''):
            client_uid_str = validate_user_id_value(raw_user_id)
            if auth_source == 'ILANCE':
                ilance_ext_id = str(getattr(request.user, 'external_user_id', '') or auth_ident['user_id']).strip()
                is_same_user = client_uid_str == ilance_ext_id
            else:
                hero_ext_uid = str(getattr(request.user, 'external_user_id', '') or '').strip()
                is_same_user = (client_uid_str == auth_ident['user_id']) or (
                    bool(hero_ext_uid) and client_uid_str == hero_ext_uid
                )

            if not is_same_user:
                if not (allow_admin_delegation and is_pm_admin(request.user)):
                    raise PermissionDenied(
                        "You are not authorized to perform or check maintenance using another operator's identity."
                    )
                delegated_source = (
                    normalize_user_source(supplied_source)
                    if supplied_source not in (None, '')
                    else ('HERO' if client_uid_str.isdigit() else 'ILANCE')
                )
                return _resolve_user_by_source(client_uid_str, delegated_source, raw_display_id=raw_user_id)

        if auth_source == 'ILANCE':
            if not getattr(request.user, 'is_active', False):
                raise PermissionDenied("Authenticated iLance user account is inactive.")
            return request.user

        live_user = HeroUser.objects.select_related('vendor').filter(id=auth_ident['int_id'], is_active=True).first()
        if not live_user:
            raise PermissionDenied("Authenticated operator account is missing or inactive.")
        return live_user

    key_owner = getattr(request.auth, 'user', None)
    if key_owner is not None and not is_pm_admin(key_owner):
        if supplied_source not in (None, '') and normalize_user_source(supplied_source) != 'HERO':
            raise PermissionDenied("Operator-bound API key cannot authenticate external portal users.")
        if raw_user_id not in (None, ''):
            uid_str = validate_user_id_value(raw_user_id)
            owner_ext_uid = str(getattr(key_owner, 'external_user_id', '') or '').strip()
            is_owner_match = (uid_str == str(key_owner.id)) or (bool(owner_ext_uid) and uid_str == owner_ext_uid)
            if not is_owner_match:
                raise PermissionDenied(
                    "API key is bound to a specific operator and cannot select another operator identity."
                )
        live_owner = HeroUser.objects.select_related('vendor').filter(id=key_owner.id, is_active=True).first()
        if not live_owner:
            raise PermissionDenied("API key operator account is missing or inactive.")
        return live_owner

    uid_str = validate_user_id_value(raw_user_id)
    target_source = (
        normalize_user_source(supplied_source)
        if supplied_source not in (None, '')
        else ('HERO' if uid_str.isdigit() else 'ILANCE')
    )
    return _resolve_user_by_source(uid_str, target_source, raw_display_id=raw_user_id)


resolve_target_user = resolve_authenticated_identity


def resolve_submission_identity_and_sanitize_payload(
    request,
    payload: dict,
    allow_admin_delegation: bool = False,
) -> tuple[Any, dict]:
    """
    Resolves the submitting HERO or iLance principal and returns `(target_user, sanitized_payload)`
    with client-spoofable identity fields stripped.
    """
    raw_client_uid = payload.get('user_id') if payload.get('user_id') not in (None, '') else payload.get('operator_id')
    raw_client_src = (
        payload.get('user_source')
        or payload.get('source_system')
        or payload.get('source')
        or payload.get('portal')
    )
    target_user = resolve_authenticated_identity(
        request,
        raw_client_uid,
        raw_user_source=raw_client_src,
        allow_admin_delegation=allow_admin_delegation,
    )
    sanitized = dict(payload)
    for untrusted_key in UNTRUSTED_IDENTITY_PAYLOAD_FIELDS:
        sanitized.pop(untrusted_key, None)
    return target_user, sanitized
