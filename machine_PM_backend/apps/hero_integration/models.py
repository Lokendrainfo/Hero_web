from django.conf import settings
from django.db import models

from config.db_router import HeroReadOnlyDatabaseError


class _HeroReadOnlyModelMixin(models.Model):
    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not getattr(settings, 'TESTING', False):
            raise HeroReadOnlyDatabaseError(
                f"Cannot write to read-only HERO table '{self._meta.db_table}'."
            )
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if not getattr(settings, 'TESTING', False):
            raise HeroReadOnlyDatabaseError(
                f"Cannot delete from read-only HERO table '{self._meta.db_table}'."
            )
        return super().delete(*args, **kwargs)


class HeroVendor(_HeroReadOnlyModelMixin):
    external_vendor_id = models.CharField(max_length=100, unique=True, null=True, blank=True)
    name = models.CharField(max_length=255, unique=True)
    code = models.CharField(max_length=50, blank=True, null=True)
    vendor_code = models.CharField(max_length=50, blank=True, null=True)
    vendor_type = models.CharField(max_length=50, default='CONTRACTOR')
    contact_person = models.CharField(max_length=255, blank=True, null=True)
    email = models.EmailField(blank=True, null=True)
    phone = models.CharField(max_length=20, blank=True, null=True)
    address = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=50, default='ACTIVE')
    hdd_hero = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = False
        db_table = 'vendors_vendor'

    def __str__(self):
        return f"{self.name} ({self.code or self.external_vendor_id})"


class HeroUser(_HeroReadOnlyModelMixin):
    password = models.CharField(max_length=128)
    last_login = models.DateTimeField(null=True, blank=True)
    is_superuser = models.BooleanField(default=False)
    username = models.CharField(max_length=150, unique=True)
    first_name = models.CharField(max_length=150, blank=True)
    last_name = models.CharField(max_length=150, blank=True)
    email = models.EmailField(blank=True)
    is_staff = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    date_joined = models.DateTimeField(null=True, blank=True)
    external_user_id = models.CharField(max_length=100, unique=True, null=True, blank=True)
    employee_id = models.CharField(max_length=50, null=True, blank=True)
    phone_number = models.CharField(max_length=30, blank=True, null=True)
    vendor = models.ForeignKey(HeroVendor, on_delete=models.SET_NULL, null=True, blank=True, related_name='users')
    reporting_manager = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True)
    role = models.CharField(max_length=100, default='VIEWER', blank=True)
    user_type = models.CharField(max_length=20, default='NORMAL')
    advance_scope_type = models.CharField(max_length=20, blank=True, null=True)
    avatar = models.URLField(blank=True, null=True)
    created_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'authentication_user'

    @property
    def is_authenticated(self):
        return True

    @property
    def is_anonymous(self):
        return False

    def get_full_name(self):
        full = f"{self.first_name or ''} {self.last_name or ''}".strip()
        return full

    def get_display_name(self):
        return self.get_full_name() or self.username

    def __str__(self):
        return f"{self.get_display_name()} ({self.username})"


class ILanceUser:
    """
    In-memory authenticated principal representing an iLance / iLync portal user.
    Avoids duplicating iLance accounts into HERO's `authentication_user` table while
    exposing a consistent identity, role, and hierarchy interface to PM services.
    """

    user_source = 'ILANCE'

    def __init__(
        self,
        user_id: str,
        username: str = '',
        full_name: str = '',
        email: str = '',
        phone_number: str = '',
        employee_id: str = '',
        role: str = 'OPERATOR',
        role_codes: list[str] | None = None,
        is_active: bool = True,
        is_superuser: bool = False,
        vendor_id: int | None = None,
        vendor_ids: list[int] | None = None,
        vendor_external_ids: list[str] | None = None,
        assigned_machine_ids: list[str] | None = None,
        explicit_frequencies: list[str] | None = None,
        explicit_activities: list[str] | None = None,
        can_submit_maintenance: bool = True,
        hierarchy: dict | None = None,
    ):
        self.id = str(user_id).strip()
        self.external_user_id = self.id
        self.username = (username or employee_id or phone_number or email or self.id).strip()
        self.first_name = ''
        self.last_name = ''
        self.full_name = (full_name or self.username).strip()
        if ' ' in self.full_name:
            parts = self.full_name.split(' ', 1)
            self.first_name, self.last_name = parts[0], parts[1]
        else:
            self.first_name = self.full_name
        self.email = (email or '').strip()
        self.phone_number = (phone_number or '').strip()
        self.employee_id = (employee_id or '').strip()
        self.role = (role or 'VIEWER').strip()
        self.role_codes = list(role_codes) if role_codes is not None else [self.role.upper()]
        self.is_active = bool(is_active)
        self.is_superuser = bool(is_superuser)
        self.vendor_id = vendor_id
        self.vendor_ids = vendor_ids  # None = unrestricted/enterprise; list = scoped vendor IDs
        self.vendor_external_ids = list(vendor_external_ids) if vendor_external_ids else []
        self.assigned_machine_ids = (
            [str(m).strip() for m in assigned_machine_ids if str(m).strip()]
            if assigned_machine_ids is not None
            else None
        )
        self.explicit_frequencies = (
            [str(f).strip().upper() for f in explicit_frequencies if str(f).strip()]
            if explicit_frequencies is not None
            else None
        )
        self.explicit_activities = (
            [str(a).strip() for a in explicit_activities if str(a).strip()]
            if explicit_activities is not None
            else None
        )
        self.can_submit_maintenance = bool(can_submit_maintenance)
        self.hierarchy = dict(hierarchy or {})

    @property
    def is_authenticated(self):
        return True

    @property
    def is_anonymous(self):
        return False

    def get_full_name(self):
        return self.full_name

    def get_display_name(self):
        return self.full_name or self.username or self.id

    def __str__(self):
        return f"{self.get_display_name()} (ILANCE:{self.id})"


class HeroAPIKey(_HeroReadOnlyModelMixin):
    user = models.ForeignKey(HeroUser, on_delete=models.CASCADE, related_name='api_keys', null=True, blank=True)
    name = models.CharField(max_length=100)
    key = models.CharField(max_length=128, unique=True)
    prefix = models.CharField(max_length=16, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'authentication_apikey'


class HeroRole(_HeroReadOnlyModelMixin):
    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=50, unique=True)
    description = models.TextField(blank=True, null=True)
    is_system = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    data_scope = models.CharField(max_length=50, default='ALL_DATA')
    module_scopes = models.JSONField(default=dict, blank=True)

    class Meta:
        managed = False
        db_table = 'roles_role'

    def __str__(self):
        return f"{self.name} ({self.code})"


class HeroUserRole(_HeroReadOnlyModelMixin):
    user = models.ForeignKey(HeroUser, on_delete=models.CASCADE, related_name='user_roles')
    role = models.ForeignKey(HeroRole, on_delete=models.CASCADE, related_name='user_roles')
    assigned_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'roles_userrole'
        unique_together = ('user', 'role')


class HeroVendorAssignment(_HeroReadOnlyModelMixin):
    user = models.ForeignKey(HeroUser, on_delete=models.CASCADE, related_name='hero_vendor_assignments')
    vendor = models.ForeignKey(HeroVendor, on_delete=models.CASCADE, related_name='user_assignments')
    assigned_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        managed = False
        db_table = 'vendors_herovendorassignment'
        unique_together = ('user', 'vendor')


class HeroMachine(_HeroReadOnlyModelMixin):
    vendor = models.ForeignKey(HeroVendor, on_delete=models.CASCADE, related_name='machines', null=True, blank=True)
    serial_number = models.CharField(max_length=100, unique=True)
    name = models.CharField(max_length=255)
    code = models.CharField(max_length=50, default='MC-003')
    machine_chassis_no = models.CharField(max_length=100, unique=True, null=True, blank=True)
    engine_no = models.CharField(max_length=100, blank=True, default='')
    model_code = models.CharField(max_length=50, default='A600')
    model_name = models.CharField(max_length=100, default='APOLLO A600 V2')
    site_id = models.IntegerField(null=True, blank=True)
    site_name = models.CharField(max_length=255, null=True, blank=True)
    is_commissioned = models.BooleanField(default=False)
    vehicle_no = models.CharField(max_length=100, null=True, blank=True)
    fuel_card = models.JSONField(null=True, blank=True)
    operator = models.JSONField(null=True, blank=True)
    partners = models.JSONField(null=True, blank=True, default=list)
    category = models.CharField(max_length=100, default='HDD')
    status = models.CharField(max_length=50, default='RUNNING')
    is_online = models.BooleanField(default=True)
    location_name = models.CharField(max_length=255, null=True, blank=True)
    runtime_str = models.CharField(max_length=50, blank=True, default='')
    engine_hours = models.IntegerField(default=0)
    fuel_capacity = models.DecimalField(max_digits=10, decimal_places=2, default=500.0)
    current_fuel_level = models.DecimalField(max_digits=10, decimal_places=2, default=0.0)
    fuel_percentage = models.IntegerField(default=0)
    today_consumption = models.DecimalField(max_digits=10, decimal_places=2, default=0.0)
    last_filled_text = models.CharField(max_length=100, blank=True, default='')
    filled_by = models.CharField(max_length=100, blank=True, default='')
    current_latitude = models.FloatField(null=True, blank=True)
    current_longitude = models.FloatField(null=True, blank=True)
    engine_on = models.BooleanField(default=False)
    state_label = models.CharField(max_length=100, null=True, blank=True)
    rpm = models.IntegerField(default=0, null=True, blank=True)
    coolant_temp = models.FloatField(default=0.0, null=True, blank=True)
    oil_pressure = models.FloatField(default=0.0, null=True, blank=True)
    supply_voltage = models.FloatField(default=0.0, null=True, blank=True)
    internal_battery_v = models.FloatField(default=0.0, null=True, blank=True)
    today_refueled = models.FloatField(default=0.0, null=True, blank=True)
    engine_hours_today = models.FloatField(default=0.0, null=True, blank=True)
    created_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'machines_machine'

    def __str__(self):
        return f"{self.name} [{self.machine_chassis_no or self.serial_number}]"


class HeroMachineVendorAssignmentHistory(_HeroReadOnlyModelMixin):
    machine = models.ForeignKey(HeroMachine, on_delete=models.CASCADE, related_name='vendor_history')
    vendor = models.ForeignKey(HeroVendor, on_delete=models.SET_NULL, null=True, blank=True)
    assigned_at = models.DateTimeField(null=True, blank=True)
    source = models.CharField(max_length=100, default='ILYNC_SYNC')
    notes = models.TextField(blank=True, default='')

    class Meta:
        managed = False
        db_table = 'machines_machinevendorassignmenthistory'


class HeroMachineShiftRequest(_HeroReadOnlyModelMixin):
    request_id = models.CharField(max_length=64, unique=True)
    vendor = models.ForeignKey(HeroVendor, on_delete=models.PROTECT)
    machine = models.ForeignKey(HeroMachine, on_delete=models.PROTECT)
    a_point_name = models.CharField(max_length=255)
    b_point_name = models.CharField(max_length=255)
    required_date = models.DateField()
    status = models.CharField(max_length=50)
    assigned_shifter = models.ForeignKey(HeroUser, on_delete=models.SET_NULL, null=True, blank=True)
    is_deleted = models.BooleanField(default=False)
    created_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'machine_shift_machineshiftrequest'

