from django.urls import path
from .views import (
    AttachmentDownloadView,
    EmailDeliveryHistoryDetailView,
    EmailDeliveryHistoryListView,
    EmailDeliveryRetryView,
    EmailScheduleActionView,
    EmailScheduleDetailView,
    EmailScheduleListCreateView,
    EmailSchedulePreviewView,
    ReportRegistryListView,
    SMTPConfigurationTestView,
    SMTPConfigurationView,
    ScheduleAuditLogListView,
)

urlpatterns = [
    path('registry/', ReportRegistryListView.as_view(), name='report_scheduler_registry'),
    path('smtp-config/', SMTPConfigurationView.as_view(), name='report_scheduler_smtp_config'),
    path('smtp-config/test/', SMTPConfigurationTestView.as_view(), name='report_scheduler_smtp_config_test'),
    path('schedules/', EmailScheduleListCreateView.as_view(), name='report_scheduler_schedules'),
    path('schedules/preview/', EmailSchedulePreviewView.as_view(), name='report_scheduler_preview'),
    path('schedules/<int:schedule_id>/', EmailScheduleDetailView.as_view(), name='report_scheduler_schedule_detail'),
    path('schedules/<int:schedule_id>/<str:action>/', EmailScheduleActionView.as_view(), name='report_scheduler_schedule_action'),
    path('history/', EmailDeliveryHistoryListView.as_view(), name='report_scheduler_history'),
    path('history/<int:history_id>/', EmailDeliveryHistoryDetailView.as_view(), name='report_scheduler_history_detail'),
    path('history/<int:history_id>/retry/', EmailDeliveryRetryView.as_view(), name='report_scheduler_history_retry'),
    path('attachments/<str:token_or_id>/download/', AttachmentDownloadView.as_view(), name='report_scheduler_attachment_download'),
    path('audit-logs/', ScheduleAuditLogListView.as_view(), name='report_scheduler_audit_logs'),
]
