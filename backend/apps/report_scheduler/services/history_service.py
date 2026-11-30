import os

from django.conf import settings
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.report_scheduler.models import (
    EmailDeliveryAttachment,
    EmailDeliveryHistory,
    EmailScheduleReport,
)
from apps.report_scheduler.services.email_service import EmailDeliveryService
from apps.report_scheduler.services.generation_service import ReportGenerationService
from apps.report_scheduler.services.schedule_service import log_schedule_audit


class EmailHistoryService:
    @classmethod
    def retry_failed_delivery(cls, history: EmailDeliveryHistory, actor, ip_address: str = '') -> EmailDeliveryHistory:
        if history.delivery_status == EmailDeliveryHistory.STATUS_SENT:
            raise ValidationError({'status': 'This email delivery was already sent successfully.'})

        schedule = history.schedule
        sr = history.schedule_report
        if not sr:
            sr = schedule.schedule_reports.filter(report=history.report).first()
        if not sr:
            raise ValidationError({'report': 'Associated report configuration no longer exists.'})

        eff_filters = ReportGenerationService.scope_filters_for_recipient(
            history.recipient.user if history.recipient and history.recipient.user else actor,
            sr.filter_config or {},
        )
        if history.recipient and history.recipient.user:
            ok, reason = ReportGenerationService.check_user_can_access_report(
                history.recipient.user, sr.report, eff_filters
            )
            if not ok:
                raise PermissionDenied(reason)

        att = history.attachments.first()
        storage_dir = str(settings.REPORT_SCHEDULER_STORAGE_DIR)
        if not att or not os.path.exists(os.path.join(storage_dir, att.file_path)):
            att, p_start, p_end, p_label, _, _ = ReportGenerationService.generate_and_store_report(
                sr, schedule, effective_filters=eff_filters, delivery_history=history
            )
            history.report_period_start = p_start
            history.report_period_end = p_end
            history.report_period_label = p_label

        rendered = EmailDeliveryService.render_email_payload(
            schedule,
            [
                {
                    'sr': sr,
                    'report_name': sr.report.name,
                    'attachment': att,
                    'period_label': history.report_period_label or 'Scheduled Period',
                }
            ],
            is_test=history.is_test,
        )

        history.retry_count += 1
        try:
            EmailDeliveryService.send_email(
                subject=rendered['subject'],
                text_body=rendered['text_body'],
                html_body=rendered['html_body'],
                to_emails=[history.recipient_email],
                attachments=[att],
            )
            history.delivery_status = EmailDeliveryHistory.STATUS_SENT
            history.error_message = ''
        except Exception as exc:
            history.delivery_status = EmailDeliveryHistory.STATUS_FAILED
            history.error_message = str(exc)

        history.triggered_by = actor
        history.save()
        log_schedule_audit(
            schedule,
            actor,
            'RETRY',
            {'history_id': history.id, 'status': history.delivery_status, 'retry_count': history.retry_count},
            ip_address=ip_address,
        )
        return history

    @classmethod
    def get_authorized_attachment(cls, token_or_id: str, user) -> EmailDeliveryAttachment:
        att = None
        if str(token_or_id).isdigit():
            att = EmailDeliveryAttachment.objects.select_related('report', 'delivery_history', 'schedule').filter(id=int(token_or_id)).first()
        if not att:
            att = EmailDeliveryAttachment.objects.select_related('report', 'delivery_history', 'schedule').filter(download_token=str(token_or_id)).first()
        if not att:
            raise ValidationError({'attachment': 'Generated report file not found.'})

        if att.expires_at and att.expires_at < timezone.now():
            raise ValidationError({'attachment': 'This report download link has expired.'})

        if att.report:
            from apps.report_scheduler.services.registry_service import ReportRegistryService
            has_perm = ReportRegistryService.user_has_report_permission(user, att.report)
            is_recipient = bool(
                att.schedule
                and att.schedule.recipients.filter(user=user, is_active=True).exists()
            )
            if not has_perm and not is_recipient:
                raise PermissionDenied(f"You are not authorized to download '{att.report.name}'.")
            sr_filters = (att.delivery_history.schedule_report.filter_config if att.delivery_history and att.delivery_history.schedule_report else {}) or {}
            ok, reason = ReportGenerationService.check_user_can_access_report(user, att.report, sr_filters)
            if not ok:
                raise PermissionDenied(reason)

        abs_path = os.path.join(str(settings.REPORT_SCHEDULER_STORAGE_DIR), att.file_path)
        if not os.path.exists(abs_path):
            raise ValidationError({'attachment': 'Report file is no longer available on storage.'})

        return att
