from rest_framework import permissions

SUBMIT_CAPABLE_PM_ROLES = {
    'ADMIN',
    'SUPER_ADMIN',
    'AREA_MANAGER',
    'FIELD_ENGINEER',
    'OPERATOR',
    'VENDOR',
    'VENDOR_ADMIN',
}

ROLE_ALIASES = {
    'FE': 'FIELD_ENGINEER',
    'FIELD ENGINEER': 'FIELD_ENGINEER',
    'FIELD_ENGINEER': 'FIELD_ENGINEER',
    'FIELD_SUPERVISOR': 'FIELD_ENGINEER',
    'SUPERVISOR': 'FIELD_ENGINEER',
    'ENGINEER': 'FIELD_ENGINEER',
    'L2': 'FIELD_ENGINEER',
    'L2_USER': 'FIELD_ENGINEER',
    'AM': 'AREA_MANAGER',
    'AREA MANAGER': 'AREA_MANAGER',
    'AREA_MANAGER': 'AREA_MANAGER',
    'PROJECT_MANAGER': 'AREA_MANAGER',
    'MANAGER': 'AREA_MANAGER',
    'REGIONAL_MANAGER': 'AREA_MANAGER',
    'L4': 'AREA_MANAGER',
    'L4_USER': 'AREA_MANAGER',
    'OP': 'OPERATOR',
    'OPERATOR': 'OPERATOR',
    'MACHINE_OPERATOR': 'OPERATOR',
    'VENDOR_OPERATOR': 'OPERATOR',
    'VENDOR OPERATOR': 'OPERATOR',
    'VENDOR_TRACKER': 'OPERATOR',
    'VENDOR TRACKER': 'OPERATOR',
    'MAINTENANCE_ENGINEER': 'OPERATOR',
    'TECHNICIAN': 'OPERATOR',
    'SURVEYOR': 'OPERATOR',
    'L1': 'OPERATOR',
    'L1_USER': 'OPERATOR',
    'ADMIN': 'ADMIN',
    'SUPER_ADMIN': 'SUPER_ADMIN',
    'SUPER ADMIN': 'SUPER_ADMIN',
    'ENTERPRISE_ADMIN': 'ADMIN',
    'READ_ONLY': 'VIEWER',
    'READONLY': 'VIEWER',
    'AUDITOR': 'VIEWER',
    'GUEST': 'VIEWER',
    'UNAUTHORIZED': 'VIEWER',
}


def normalize_role_code(raw_role: str) -> str:
    if not raw_role:
        return ''
    cleaned = str(raw_role).strip().upper().replace('-', '_').replace(' ', '_')
    return ROLE_ALIASES.get(cleaned, ROLE_ALIASES.get(str(raw_role).strip().upper(), cleaned))


def get_user_role_codes(user) -> list[str]:
    if not user or not getattr(user, 'is_authenticated', False):
        return []

    codes = []
    if getattr(user, 'is_superuser', False):
        codes.append('ADMIN')

    if str(getattr(user, 'user_source', 'HERO')).upper() == 'ILANCE':
        for rc in (getattr(user, 'role_codes', None) or []):
            norm = normalize_role_code(rc)
            if norm and norm not in codes:
                codes.append(norm)
        raw_role = getattr(user, 'role', None)
        if raw_role:
            norm = normalize_role_code(raw_role)
            if norm and norm not in codes:
                codes.append(norm)
        return codes or ['VIEWER']

    try:
        user_roles = user.user_roles.select_related('role').filter(role__is_active=True)
        for ur in user_roles:
            if ur.role and ur.role.code:
                norm = normalize_role_code(ur.role.code)
                if norm and norm not in codes:
                    codes.append(norm)
            if ur.role and ur.role.name:
                norm_name = normalize_role_code(ur.role.name)
                if norm_name and norm_name not in codes:
                    codes.append(norm_name)
    except Exception:
        pass

    raw_role = getattr(user, 'role', None)
    if raw_role:
        norm = normalize_role_code(raw_role)
        if norm and norm not in codes:
            codes.append(norm)

    return codes or ['VIEWER']


def is_pm_admin(user) -> bool:
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False):
        return True
    role_codes = get_user_role_codes(user)
    return 'ADMIN' in role_codes or 'SUPER_ADMIN' in role_codes


def get_primary_pm_role(user) -> str:
    if is_pm_admin(user):
        return 'ADMIN'
    codes = get_user_role_codes(user)
    for priority in ('AREA_MANAGER', 'FIELD_ENGINEER', 'OPERATOR'):
        if priority in codes:
            return priority
    return codes[0] if codes else 'VIEWER'


def user_has_pm_submit_permission(user) -> bool:
    """
    Checks actual user account authorization to submit maintenance (independent of manual role-frequency tables).
    Read-only roles (e.g. VIEWER / AUDITOR / GUEST / UNAUTHORIZED) and accounts with explicit
    `can_submit_maintenance=False` are rejected.
    """
    if not user or not getattr(user, 'is_authenticated', False) or not getattr(user, 'is_active', False):
        return False
    if getattr(user, 'can_submit_maintenance', True) is False:
        return False
    if is_pm_admin(user):
        return True
    role_codes = set(get_user_role_codes(user))
    return bool(role_codes & SUBMIT_CAPABLE_PM_ROLES)


def get_user_allowed_frequencies(user, for_submit: bool = False) -> list[str]:
    from apps.maintenance.models import MaintenanceFrequencyMaster

    if not user or not getattr(user, 'is_authenticated', False) or not getattr(user, 'is_active', False):
        return []

    if for_submit and not user_has_pm_submit_permission(user):
        return []

    codes = list(
        MaintenanceFrequencyMaster.objects.filter(is_active=True)
        .order_by('sort_order', 'id')
        .values_list('code', flat=True)
    )
    explicit_freqs = getattr(user, 'explicit_frequencies', None)
    if for_submit and explicit_freqs is not None:
        allowed_set = {str(f).strip().upper() for f in explicit_freqs}
        codes = [c for c in codes if c.upper() in allowed_set]
    return codes


def user_can_access_frequency(user, frequency_code: str, for_submit: bool = False) -> bool:
    if not frequency_code:
        return False
    if not user or not getattr(user, 'is_authenticated', False) or not getattr(user, 'is_active', False):
        return False
    if for_submit and not user_has_pm_submit_permission(user):
        return False
    norm_freq = str(frequency_code).strip().upper()
    explicit_freqs = getattr(user, 'explicit_frequencies', None)
    if for_submit and explicit_freqs is not None:
        if norm_freq not in [str(f).strip().upper() for f in explicit_freqs]:
            return False
    return True


def can_review_submission(user) -> bool:
    if is_pm_admin(user):
        return True
    role_codes = get_user_role_codes(user)
    return 'AREA_MANAGER' in role_codes


class IsPMAdmin(permissions.BasePermission):
    message = "Admin role required to configure preventive maintenance masters."

    def has_permission(self, request, view):
        return is_pm_admin(request.user)


class IsPMReviewer(permissions.BasePermission):
    message = "Area Manager or Admin role required to review/approve maintenance submissions."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and can_review_submission(request.user))

