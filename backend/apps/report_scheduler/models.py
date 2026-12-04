import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import models
from django.utils import timezone
from apps.authentication.models import User


def _get_smtp_cipher() -> Fernet:
    digest = hashlib.sha256(str(settings.SECRET_KEY).encode('utf-8')).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


class ReportRegistry(models.Model):
    CATEGORY_CHOICES = (
        ('EXECUTION', 'Execution'),
        ('OPERATIONS', 'Operations'),
        ('MAINTENANCE', 'Maintenance'),
        ('INVENTORY', 'Inventory'),
        ('FINANCE', 'Finance'),
        ('OTHER', 'Other'),
    )

    report_id = models.CharField(max_length=80, unique=True, db_index=True)
    name = models.CharField(max_length=200)
    category = models.CharField(max_length=40, choices=CATEGORY_CHOICES, default='OTHER', db_index=True)
    description = models.TextField(blank=True, default='')
    generator_path = models.CharField(max_length=255)
    supported_formats = models.JSONField(default=list)
    available_filters = models.JSONField(default=list)
    date_range_options = models.JSONField(default=list)
    required_permission = models.CharField(max_length=100, default='reports.view')
    supports_attachment = models.BooleanField(default=True)
    supports_download_link = models.BooleanField(default=True)
    allow_external_recipients = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'hero_report_registry'
        ordering = ['category', 'sort_order', 'name']

    def __str__(self):
        return f"{self.report_id} ({self.name})"


class EmailSchedule(models.Model):
    FREQUENCY_DAILY = 'DAILY'
    FREQUENCY_WEEKLY = 'WEEKLY'
    FREQUENCY_MONTHLY = 'MONTHLY'
    FREQUENCY_CUSTOM = 'CUSTOM'
    FREQUENCY_CHOICES = (
        (FREQUENCY_DAILY, 'Daily'),
        (FREQUENCY_WEEKLY, 'Weekly'),
        (FREQUENCY_MONTHLY, 'Monthly'),
        (FREQUENCY_CUSTOM, 'Custom'),
    )

    STATUS_DRAFT = 'DRAFT'
    STATUS_ACTIVE = 'ACTIVE'
    STATUS_PAUSED = 'PAUSED'
    STATUS_FAILED = 'FAILED'
    STATUS_CHOICES = (
        (STATUS_DRAFT, 'Draft'),
        (STATUS_ACTIVE, 'Active'),
        (STATUS_PAUSED, 'Paused'),
        (STATUS_FAILED, 'Failed'),
    )

    FORMAT_CHOICES = (
        ('XLSX', 'Excel (.xlsx)'),
        ('PDF', 'PDF (.pdf)'),
        ('CSV', 'CSV (.csv)'),
    )

    name = models.CharField(max_length=200)
    description = models.TextField(blank=True, default='')
    email_subject = models.CharField(max_length=255)
    email_message = models.TextField(blank=True, default='')
    frequency_type = models.CharField(max_length=20, choices=FREQUENCY_CHOICES, default=FREQUENCY_DAILY)
    frequency_config = models.JSONField(default=dict, blank=True)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    execution_time = models.TimeField()
    timezone = models.CharField(max_length=64, default='Asia/Kolkata')
    default_export_format = models.CharField(max_length=10, choices=FORMAT_CHOICES, default='XLSX')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_DRAFT, db_index=True)

    next_run_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_run_at = models.DateTimeField(null=True, blank=True)
    last_status = models.CharField(max_length=20, blank=True, default='')
    last_error = models.TextField(blank=True, default='')
    is_locked = models.BooleanField(default=False)
    locked_at = models.DateTimeField(null=True, blank=True)

    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_report_schedules',
    )
    updated_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_report_schedules',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'hero_email_schedule'
        ordering = ['-updated_at', '-id']
        indexes = [
            models.Index(fields=['status', 'next_run_at']),
        ]

    def __str__(self):
        return f"{self.name} [{self.frequency_type} | {self.status}]"


class EmailScheduleReport(models.Model):
    FORMAT_CHOICES = (
        ('XLSX', 'Excel (.xlsx)'),
        ('PDF', 'PDF (.pdf)'),
        ('CSV', 'CSV (.csv)'),
    )

    DELIVERY_AUTO = 'AUTO'
    DELIVERY_ATTACHMENT = 'ATTACHMENT'
    DELIVERY_LINK = 'LINK'
    DELIVERY_MODE_CHOICES = (
        (DELIVERY_AUTO, 'Auto (Attachment or Link)'),
        (DELIVERY_ATTACHMENT, 'Email Attachment'),
        (DELIVERY_LINK, 'Secure Download Link'),
    )

    schedule = models.ForeignKey(EmailSchedule, on_delete=models.CASCADE, related_name='schedule_reports')
    report = models.ForeignKey(ReportRegistry, on_delete=models.PROTECT, related_name='scheduled_items')
    export_format = models.CharField(max_length=10, choices=FORMAT_CHOICES, default='XLSX')
    filter_config = models.JSONField(default=dict, blank=True)
    date_range_preset = models.CharField(max_length=30, default='YESTERDAY')
    custom_start_date = models.DateField(null=True, blank=True)
    custom_end_date = models.DateField(null=True, blank=True)
    delivery_mode = models.CharField(max_length=20, choices=DELIVERY_MODE_CHOICES, default=DELIVERY_AUTO)
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'hero_email_schedule_report'
        ordering = ['sort_order', 'id']
        unique_together = ('schedule', 'report')

    def __str__(self):
        return f"{self.schedule_id} -> {self.report.report_id} ({self.export_format})"


class EmailScheduleRecipient(models.Model):
    TYPE_TO = 'TO'
    TYPE_CC = 'CC'
    TYPE_BCC = 'BCC'
    TYPE_CHOICES = (
        (TYPE_TO, 'To'),
        (TYPE_CC, 'CC'),
        (TYPE_BCC, 'BCC'),
    )

    schedule = models.ForeignKey(EmailSchedule, on_delete=models.CASCADE, related_name='recipients')
    recipient_type = models.CharField(max_length=10, choices=TYPE_CHOICES, default=TYPE_TO)
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='report_subscriptions',
    )
    email = models.EmailField(max_length=254)
    full_name = models.CharField(max_length=200, blank=True, default='')
    is_external = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'hero_email_schedule_recipient'
        ordering = ['recipient_type', 'id']

    def __str__(self):
        return f"{self.recipient_type}: {self.email}"


class EmailDeliveryHistory(models.Model):
    STATUS_PENDING = 'PENDING'
    STATUS_SENT = 'SENT'
    STATUS_FAILED = 'FAILED'
    STATUS_CHOICES = (
        (STATUS_PENDING, 'Pending'),
        (STATUS_SENT, 'Sent'),
        (STATUS_FAILED, 'Failed'),
    )

    METHOD_ATTACHMENT = 'ATTACHMENT'
    METHOD_LINK = 'DOWNLOAD_LINK'
    METHOD_CHOICES = (
        (METHOD_ATTACHMENT, 'Attachment'),
        (METHOD_LINK, 'Secure Download Link'),
    )

    schedule = models.ForeignKey(EmailSchedule, on_delete=models.CASCADE, related_name='delivery_logs')
    schedule_report = models.ForeignKey(
        EmailScheduleReport,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='delivery_logs',
    )
    report = models.ForeignKey(
        ReportRegistry,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='delivery_logs',
    )
    recipient = models.ForeignKey(
        EmailScheduleRecipient,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='delivery_logs',
    )
    recipient_email = models.EmailField(max_length=254, db_index=True)
    recipient_type = models.CharField(max_length=10, default='TO')
    execution_slot_key = models.CharField(max_length=140, db_index=True)
    execution_at = models.DateTimeField(default=timezone.now, db_index=True)
    report_period_start = models.DateField(null=True, blank=True)
    report_period_end = models.DateField(null=True, blank=True)
    report_period_label = models.CharField(max_length=120, blank=True, default='')
    file_format = models.CharField(max_length=10, blank=True, default='XLSX')
    email_subject = models.CharField(max_length=255, blank=True, default='')
    delivery_status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True)
    delivery_method = models.CharField(max_length=20, choices=METHOD_CHOICES, default=METHOD_ATTACHMENT)
    error_message = models.TextField(blank=True, default='')
    retry_count = models.PositiveIntegerField(default=0)
    is_manual = models.BooleanField(default=False)
    is_test = models.BooleanField(default=False)
    triggered_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='triggered_report_deliveries',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'hero_email_delivery_history'
        ordering = ['-execution_at', '-id']
        indexes = [
            models.Index(fields=['schedule', 'execution_slot_key']),
            models.Index(fields=['delivery_status', 'execution_at']),
        ]

    def __str__(self):
        return f"{self.schedule_id} | {self.recipient_email} | {self.delivery_status}"


class EmailDeliveryAttachment(models.Model):
    delivery_history = models.ForeignKey(
        EmailDeliveryHistory,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='attachments',
    )
    schedule = models.ForeignKey(
        EmailSchedule,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='attachments',
    )
    report = models.ForeignKey(
        ReportRegistry,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='generated_attachments',
    )
    file_name = models.CharField(max_length=255)
    file_format = models.CharField(max_length=10, default='XLSX')
    content_type = models.CharField(max_length=120, default='application/octet-stream')
    file_path = models.CharField(max_length=500)
    file_size_bytes = models.BigIntegerField(default=0)
    sha256_hash = models.CharField(max_length=64, blank=True, default='')
    download_token = models.CharField(max_length=120, unique=True, db_index=True)
    is_link_only = models.BooleanField(default=False)
    expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'hero_email_delivery_attachment'
        ordering = ['-created_at', '-id']

    def __str__(self):
        return f"{self.file_name} ({self.file_size_bytes} B)"


class ReportScheduleAuditLog(models.Model):
    schedule = models.ForeignKey(
        EmailSchedule,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='audit_logs',
    )
    actor = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='report_schedule_audit_logs',
    )
    action = models.CharField(max_length=60, db_index=True)
    details = models.JSONField(default=dict, blank=True)
    ip_address = models.CharField(max_length=64, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'hero_report_schedule_audit_log'
        ordering = ['-created_at', '-id']


class SMTPConfiguration(models.Model):
    """Stores platform-wide outgoing SMTP settings with encrypted credentials."""

    ENCRYPTION_TLS = 'TLS'
    ENCRYPTION_SSL = 'SSL'
    ENCRYPTION_NONE = 'NONE'
    ENCRYPTION_CHOICES = (
        (ENCRYPTION_TLS, 'STARTTLS (Port 587)'),
        (ENCRYPTION_SSL, 'SSL/TLS (Port 465)'),
        (ENCRYPTION_NONE, 'None / Unencrypted'),
    )

    TEST_UNTESTED = 'UNTESTED'
    TEST_SUCCESS = 'SUCCESS'
    TEST_FAILED = 'FAILED'
    TEST_STATUS_CHOICES = (
        (TEST_UNTESTED, 'Untested'),
        (TEST_SUCCESS, 'Success'),
        (TEST_FAILED, 'Failed'),
    )

    name = models.CharField(max_length=120, default='Primary SMTP')
    is_active = models.BooleanField(default=True, db_index=True)
    smtp_host = models.CharField(max_length=255, blank=True, default='')
    smtp_port = models.PositiveIntegerField(default=587)
    encryption = models.CharField(max_length=10, choices=ENCRYPTION_CHOICES, default=ENCRYPTION_TLS)
    use_tls = models.BooleanField(default=True)
    use_ssl = models.BooleanField(default=False)
    username = models.CharField(max_length=255, blank=True, default='')
    password = models.TextField(blank=True, default='')
    from_email = models.CharField(max_length=255, blank=True, default='noreply@hero.pramaanu.co.in')
    from_name = models.CharField(max_length=150, blank=True, default='HERO Portal Reports')
    reply_to_email = models.CharField(max_length=255, blank=True, default='')
    timeout_seconds = models.PositiveIntegerField(default=15)
    last_tested_at = models.DateTimeField(null=True, blank=True)
    last_test_status = models.CharField(max_length=20, choices=TEST_STATUS_CHOICES, default=TEST_UNTESTED)
    last_test_error = models.TextField(blank=True, default='')
    updated_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_smtp_configs',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'hero_smtp_configuration'
        ordering = ['-updated_at', '-id']

    def __str__(self):
        return f"{self.name} ({self.smtp_host or 'unconfigured'}:{self.smtp_port})"

    def set_password(self, raw_password: str) -> None:
        raw = raw_password or ''
        if not raw:
            self.password = ''
            return
        token = _get_smtp_cipher().encrypt(raw.encode('utf-8')).decode('utf-8')
        self.password = f'enc::{token}'

    def get_password(self) -> str:
        stored = self.password or ''
        if not stored:
            return ''
        if stored.startswith('enc::'):
            try:
                return _get_smtp_cipher().decrypt(stored[5:].encode('utf-8')).decode('utf-8')
            except (InvalidToken, ValueError):
                return ''
        return stored

    def formatted_from_email(self) -> str:
        addr = (self.from_email or '').strip()
        if not addr:
            return getattr(settings, 'DEFAULT_FROM_EMAIL', 'HERO Portal Reports <noreply@hero.pramaanu.co.in>')
        sender_name = (self.from_name or '').strip()
        return f'{sender_name} <{addr}>' if sender_name else addr
