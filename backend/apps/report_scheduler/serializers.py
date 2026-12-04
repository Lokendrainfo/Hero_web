from rest_framework import serializers
from apps.report_scheduler.models import (
    EmailDeliveryAttachment,
    EmailDeliveryHistory,
    EmailSchedule,
    EmailScheduleRecipient,
    EmailScheduleReport,
    ReportRegistry,
    ReportScheduleAuditLog,
    SMTPConfiguration,
)


class ReportRegistrySerializer(serializers.ModelSerializer):
    class Meta:
        model = ReportRegistry
        fields = [
            'id',
            'report_id',
            'name',
            'category',
            'description',
            'supported_formats',
            'available_filters',
            'date_range_options',
            'required_permission',
            'supports_attachment',
            'supports_download_link',
            'allow_external_recipients',
            'sort_order',
            'is_active',
        ]


class EmailScheduleReportSerializer(serializers.ModelSerializer):
    report_id = serializers.CharField(source='report.report_id', read_only=True)
    report_name = serializers.CharField(source='report.name', read_only=True)
    report_category = serializers.CharField(source='report.category', read_only=True)
    supported_formats = serializers.JSONField(source='report.supported_formats', read_only=True)
    available_filters = serializers.JSONField(source='report.available_filters', read_only=True)

    class Meta:
        model = EmailScheduleReport
        fields = [
            'id',
            'report_id',
            'report_name',
            'report_category',
            'supported_formats',
            'available_filters',
            'export_format',
            'filter_config',
            'date_range_preset',
            'custom_start_date',
            'custom_end_date',
            'delivery_mode',
            'sort_order',
            'is_active',
        ]


class EmailScheduleRecipientSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source='user.username', read_only=True, default='')

    class Meta:
        model = EmailScheduleRecipient
        fields = [
            'id',
            'recipient_type',
            'user_id',
            'username',
            'email',
            'full_name',
            'is_external',
            'is_active',
        ]


class EmailScheduleSerializer(serializers.ModelSerializer):
    reports = EmailScheduleReportSerializer(source='schedule_reports', many=True, read_only=True)
    recipients = EmailScheduleRecipientSerializer(many=True, read_only=True)
    created_by_name = serializers.SerializerMethodField()
    report_count = serializers.SerializerMethodField()
    recipient_count = serializers.SerializerMethodField()

    class Meta:
        model = EmailSchedule
        fields = [
            'id',
            'name',
            'description',
            'email_subject',
            'email_message',
            'frequency_type',
            'frequency_config',
            'start_date',
            'end_date',
            'execution_time',
            'timezone',
            'default_export_format',
            'status',
            'next_run_at',
            'last_run_at',
            'last_status',
            'last_error',
            'created_by',
            'created_by_name',
            'report_count',
            'recipient_count',
            'reports',
            'recipients',
            'created_at',
            'updated_at',
        ]

    def get_created_by_name(self, obj):
        u = obj.created_by
        if not u:
            return 'System'
        if hasattr(u, 'get_display_name'):
            return u.get_display_name()
        return u.get_full_name() or u.username

    def get_report_count(self, obj):
        return obj.schedule_reports.count()

    def get_recipient_count(self, obj):
        return obj.recipients.count()


class EmailDeliveryAttachmentSerializer(serializers.ModelSerializer):
    download_url = serializers.SerializerMethodField()

    class Meta:
        model = EmailDeliveryAttachment
        fields = [
            'id',
            'file_name',
            'file_format',
            'content_type',
            'file_size_bytes',
            'download_token',
            'download_url',
            'is_link_only',
            'expires_at',
            'created_at',
        ]

    def get_download_url(self, obj):
        return f"/api/v1/report-scheduler/attachments/{obj.download_token}/download/"


class EmailDeliveryHistorySerializer(serializers.ModelSerializer):
    schedule_name = serializers.CharField(source='schedule.name', read_only=True)
    report_id_code = serializers.CharField(source='report.report_id', read_only=True, default='')
    report_name = serializers.CharField(source='report.name', read_only=True, default='General')
    report_category = serializers.CharField(source='report.category', read_only=True, default='')
    attachments = EmailDeliveryAttachmentSerializer(many=True, read_only=True)
    triggered_by_name = serializers.SerializerMethodField()

    class Meta:
        model = EmailDeliveryHistory
        fields = [
            'id',
            'schedule',
            'schedule_name',
            'schedule_report',
            'report',
            'report_id_code',
            'report_name',
            'report_category',
            'recipient_email',
            'recipient_type',
            'execution_slot_key',
            'execution_at',
            'report_period_start',
            'report_period_end',
            'report_period_label',
            'file_format',
            'email_subject',
            'delivery_status',
            'delivery_method',
            'error_message',
            'retry_count',
            'is_manual',
            'is_test',
            'triggered_by_name',
            'attachments',
        ]

    def get_triggered_by_name(self, obj):
        u = obj.triggered_by
        if not u:
            return 'Scheduler'
        if hasattr(u, 'get_display_name'):
            return u.get_display_name()
        return u.get_full_name() or u.username


class ReportScheduleAuditLogSerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField()
    schedule_name = serializers.CharField(source='schedule.name', read_only=True, default='')

    class Meta:
        model = ReportScheduleAuditLog
        fields = ['id', 'schedule', 'schedule_name', 'actor_name', 'action', 'details', 'ip_address', 'created_at']

    def get_actor_name(self, obj):
        u = obj.actor
        if not u:
            return 'System'
        return u.get_full_name() or u.username


class SMTPConfigurationSerializer(serializers.ModelSerializer):
    has_password = serializers.SerializerMethodField()
    password_masked = serializers.SerializerMethodField()
    updated_by_name = serializers.SerializerMethodField()

    class Meta:
        model = SMTPConfiguration
        fields = [
            'id',
            'name',
            'is_active',
            'smtp_host',
            'smtp_port',
            'encryption',
            'use_tls',
            'use_ssl',
            'username',
            'has_password',
            'password_masked',
            'from_email',
            'from_name',
            'reply_to_email',
            'timeout_seconds',
            'last_tested_at',
            'last_test_status',
            'last_test_error',
            'updated_by',
            'updated_by_name',
            'created_at',
            'updated_at',
        ]

    def get_has_password(self, obj):
        return bool(obj.password)

    def get_password_masked(self, obj):
        return '••••••••' if obj.password else ''

    def get_updated_by_name(self, obj):
        u = obj.updated_by
        if not u:
            return 'System'
        if hasattr(u, 'get_display_name'):
            return u.get_display_name()
        return u.get_full_name() or u.username
