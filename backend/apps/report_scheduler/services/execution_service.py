from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import logging
import uuid
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone

from apps.common.vendor_scope import get_user_vendor_ids
from apps.report_scheduler.models import (
    EmailDeliveryAttachment,
    EmailDeliveryHistory,
    EmailSchedule,
)
from apps.report_scheduler.services.email_service import EmailDeliveryService
from apps.report_scheduler.services.generation_service import ReportGenerationService
from apps.report_scheduler.services.schedule_service import compute_next_run_at, log_schedule_audit

logger = logging.getLogger(__name__)
_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix='report_scheduler')


class ScheduleExecutionService:
    """
    Executes scheduled, manual (`Send Now`), and test report deliveries with:
    - Database-level locking & slot deduplication
    - Per-recipient permission & vendor isolation
    - Atomic `EmailDeliveryHistory` & `EmailDeliveryAttachment` tracking
    """

    @classmethod
    def dispatch_schedule_async(cls, schedule_id: int, triggered_by_id: int | None = None, is_manual: bool = True, ip_address: str = ''):
        try:
            from apps.report_scheduler.tasks import execute_report_schedule_task
            from django.conf import settings
            if getattr(settings, 'CELERY_ALWAYS_USE_WORKER', False):
                execute_report_schedule_task.delay(schedule_id, triggered_by_id, is_manual, ip_address)
                return
        except Exception:
            pass

        _EXECUTOR.submit(cls.execute_schedule_by_id, schedule_id, triggered_by_id, is_manual, ip_address)

    @classmethod
    def execute_schedule_by_id(cls, schedule_id: int, triggered_by_id: int | None = None, is_manual: bool = False, ip_address: str = ''):
        from apps.authentication.models import User

        schedule = EmailSchedule.objects.filter(id=schedule_id).first()
        if not schedule:
            return {'status': 'NOT_FOUND'}
        actor = User.objects.filter(id=triggered_by_id).first() if triggered_by_id else None
        return cls.execute_schedule(schedule, triggered_by=actor, is_manual=is_manual, ip_address=ip_address)

    @classmethod
    def execute_schedule(
        cls,
        schedule: EmailSchedule,
        triggered_by=None,
        is_manual: bool = False,
        is_test: bool = False,
        test_recipient_email: str | None = None,
        execution_slot_key: str | None = None,
        ip_address: str = '',
    ) -> dict:
        try:
            tz = ZoneInfo(schedule.timezone or 'Asia/Kolkata')
        except Exception:
            tz = ZoneInfo('Asia/Kolkata')

        now_utc = timezone.now()
        if execution_slot_key is None:
            if is_test:
                execution_slot_key = f"test:{uuid.uuid4().hex[:12]}"
            elif is_manual:
                execution_slot_key = f"manual:{uuid.uuid4().hex[:12]}"
            else:
                slot_dt = (schedule.next_run_at or now_utc).astimezone(tz)
                execution_slot_key = f"scheduled:{slot_dt.strftime('%Y-%m-%dT%H:%M')}"

        # Claim lock atomically to avoid duplicate concurrent scheduled executions
        with transaction.atomic():
            locked = EmailSchedule.objects.select_for_update().get(pk=schedule.pk)
            if not is_manual and not is_test:
                if locked.is_locked and locked.locked_at and (now_utc - locked.locked_at) < timedelta(minutes=15):
                    return {'status': 'SKIPPED_LOCKED'}
                if EmailDeliveryHistory.objects.filter(
                    schedule=locked,
                    execution_slot_key=execution_slot_key,
                    delivery_status__in=[EmailDeliveryHistory.STATUS_SENT, EmailDeliveryHistory.STATUS_PENDING],
                ).exists():
                    return {'status': 'SKIPPED_DUPLICATE_SLOT', 'slot': execution_slot_key}

            locked.is_locked = True
            locked.locked_at = now_utc
            locked.last_status = 'RUNNING'
            locked.save(update_fields=['is_locked', 'locked_at', 'last_status'])

        sent_count = 0
        failed_count = 0
        errors = []
        created_histories = []

        try:
            s_reports = list(schedule.schedule_reports.select_related('report').filter(is_active=True).order_by('sort_order', 'id'))
            if not s_reports:
                raise ValueError('No active reports configured on schedule.')

            if is_test:
                target_email = str(test_recipient_email or getattr(triggered_by, 'email', '') or '').strip().lower()
                if not target_email:
                    raise ValueError('A valid test email recipient address is required.')
                recipients = [
                    type(
                        'TestRec',
                        (),
                        {
                            'id': None,
                            'recipient_type': 'TO',
                            'user': triggered_by,
                            'email': target_email,
                            'full_name': getattr(triggered_by, 'username', 'Tester') if triggered_by else 'Tester',
                            'is_external': False,
                        },
                    )()
                ]
            else:
                recipients = list(schedule.recipients.select_related('user').filter(is_active=True))
                if not recipients:
                    raise ValueError('No active recipients configured on schedule.')

            # Group recipients by effective data scope so restricted vendor users never receive cross-vendor reports
            scope_groups = defaultdict(list)
            for rec in recipients:
                if rec.user is not None:
                    vids = get_user_vendor_ids(rec.user)
                    scope_key = ('VENDOR', tuple(sorted(int(x) for x in vids))) if vids is not None else 'FULL_SCOPE'
                else:
                    scope_key = 'FULL_SCOPE'
                scope_groups[scope_key].append(rec)

            service_identity = schedule.created_by or triggered_by
            service_roles = [str(r).upper() for r in (service_identity.get_role_list() if service_identity and hasattr(service_identity, 'get_role_list') else [])]
            is_creator_admin = bool(
                service_identity
                and (service_identity.is_superuser or any(r in ('ADMIN', 'SUPER_ADMIN') for r in service_roles))
            )

            for _, grp_recipients in scope_groups.items():
                rec_user = grp_recipients[0].user if grp_recipients[0].user else service_identity

                authorized_reports = []
                group_failed_histories = []
                for sr in s_reports:
                    creator_scoped_filters = ReportGenerationService.scope_filters_for_recipient(
                        service_identity, sr.filter_config or {}
                    )
                    # Check recipient active state & vendor/external policy per recipient (no UI page-view check)
                    eligible_recs = []
                    for rec in grp_recipients:
                        if rec.is_external and not is_creator_admin and not sr.report.allow_external_recipients:
                            h = EmailDeliveryHistory.objects.create(
                                schedule=schedule,
                                schedule_report=sr,
                                report=sr.report,
                                recipient=rec if getattr(rec, 'id', None) else None,
                                recipient_email=rec.email,
                                recipient_type=rec.recipient_type,
                                execution_slot_key=execution_slot_key,
                                file_format=sr.export_format,
                                email_subject=schedule.email_subject,
                                delivery_status=EmailDeliveryHistory.STATUS_FAILED,
                                error_message=f"External recipient disallowed for '{sr.report.name}'.",
                                is_manual=is_manual,
                                is_test=is_test,
                                triggered_by=triggered_by,
                            )
                            failed_count += 1
                            errors.append(h.error_message)
                            group_failed_histories.append(h)
                            continue

                        if rec.user is not None:
                            ok, reason = ReportGenerationService.check_user_can_access_report(
                                rec.user, sr.report, creator_scoped_filters
                            )
                            if not ok:
                                h = EmailDeliveryHistory.objects.create(
                                    schedule=schedule,
                                    schedule_report=sr,
                                    report=sr.report,
                                    recipient=rec if getattr(rec, 'id', None) else None,
                                    recipient_email=rec.email,
                                    recipient_type=rec.recipient_type,
                                    execution_slot_key=execution_slot_key,
                                    file_format=sr.export_format,
                                    email_subject=schedule.email_subject,
                                    delivery_status=EmailDeliveryHistory.STATUS_FAILED,
                                    error_message=reason,
                                    is_manual=is_manual,
                                    is_test=is_test,
                                    triggered_by=triggered_by,
                                )
                                failed_count += 1
                                errors.append(reason)
                                group_failed_histories.append(h)
                                continue
                        eligible_recs.append(rec)

                    if not eligible_recs:
                        continue

                    eff_filters = ReportGenerationService.scope_filters_for_recipient(rec_user, creator_scoped_filters)
                    att, p_start, p_end, p_label, _, _ = ReportGenerationService.generate_and_store_report(
                        sr, schedule, effective_filters=eff_filters
                    )
                    authorized_reports.append({
                        'sr': sr,
                        'report_name': sr.report.name,
                        'attachment': att,
                        'start_date': p_start,
                        'end_date': p_end,
                        'period_label': p_label,
                        'recipients': eligible_recs,
                    })

                if not authorized_reports:
                    continue

                rendered = EmailDeliveryService.render_email_payload(
                    schedule,
                    authorized_reports,
                    generated_at=now_utc,
                    is_test=is_test,
                )

                # Create pending history entries per (report, recipient)
                pending_entries = []
                all_to, all_cc, all_bcc = [], [], []
                seen_addr = set()
                for item in authorized_reports:
                    sr = item['sr']
                    att = item['attachment']
                    for rec in item['recipients']:
                        addr_key = (rec.recipient_type, rec.email)
                        if addr_key not in seen_addr:
                            seen_addr.add(addr_key)
                            if rec.recipient_type == 'CC':
                                all_cc.append(rec.email)
                            elif rec.recipient_type == 'BCC':
                                all_bcc.append(rec.email)
                            else:
                                all_to.append(rec.email)

                        h = EmailDeliveryHistory.objects.create(
                            schedule=schedule,
                            schedule_report=sr,
                            report=sr.report,
                            recipient=rec if getattr(rec, 'id', None) else None,
                            recipient_email=rec.email,
                            recipient_type=rec.recipient_type,
                            execution_slot_key=execution_slot_key,
                            report_period_start=item['start_date'],
                            report_period_end=item['end_date'],
                            report_period_label=item['period_label'],
                            file_format=att.file_format,
                            email_subject=rendered['subject'],
                            delivery_status=EmailDeliveryHistory.STATUS_PENDING,
                            delivery_method=(
                                EmailDeliveryHistory.METHOD_LINK
                                if att.is_link_only
                                else EmailDeliveryHistory.METHOD_ATTACHMENT
                            ),
                            is_manual=is_manual,
                            is_test=is_test,
                            triggered_by=triggered_by,
                        )
                        # Clone attachment reference row per delivery history record so each log downloads cleanly
                        EmailDeliveryAttachment.objects.create(
                            delivery_history=h,
                            schedule=schedule,
                            report=sr.report,
                            file_name=att.file_name,
                            file_format=att.file_format,
                            content_type=att.content_type,
                            file_path=att.file_path,
                            file_size_bytes=att.file_size_bytes,
                            sha256_hash=att.sha256_hash,
                            download_token=f"{att.download_token[:24]}_{h.id}",
                            is_link_only=att.is_link_only,
                            expires_at=att.expires_at,
                        )
                        pending_entries.append(h)
                        created_histories.append(h)

                if not all_to and (all_cc or all_bcc):
                    # Ensure Django email has at least one primary recipient if only CC/BCC provided
                    if all_cc:
                        all_to = [all_cc.pop(0)]
                    else:
                        all_to = [all_bcc.pop(0)]

                try:
                    EmailDeliveryService.send_email(
                        subject=rendered['subject'],
                        text_body=rendered['text_body'],
                        html_body=rendered['html_body'],
                        to_emails=all_to,
                        cc_emails=all_cc,
                        bcc_emails=all_bcc,
                        attachments=[item['attachment'] for item in authorized_reports],
                    )
                    for h in pending_entries:
                        h.delivery_status = EmailDeliveryHistory.STATUS_SENT
                        h.save(update_fields=['delivery_status', 'updated_at'])
                        sent_count += 1
                except Exception as mail_exc:
                    err_msg = str(mail_exc)
                    logger.exception("[ScheduleExecutionService] Email send failed for schedule %s: %s", schedule.id, mail_exc)
                    errors.append(err_msg)
                    for h in pending_entries:
                        h.delivery_status = EmailDeliveryHistory.STATUS_FAILED
                        h.error_message = err_msg
                        h.save(update_fields=['delivery_status', 'error_message', 'updated_at'])
                        failed_count += 1

            log_action = 'TEST_EMAIL' if is_test else ('SEND_NOW' if is_manual else 'SCHEDULED_RUN')
            log_schedule_audit(
                schedule,
                triggered_by,
                log_action,
                {'slot': execution_slot_key, 'sent': sent_count, 'failed': failed_count},
                ip_address=ip_address,
            )

        except Exception as exc:
            logger.exception("[ScheduleExecutionService] Schedule %s execution failed: %s", schedule.id, exc)
            errors.append(str(exc))
            failed_count += 1
            EmailDeliveryHistory.objects.create(
                schedule=schedule,
                recipient_email=test_recipient_email or 'schedule-error@hero.local',
                recipient_type='TO',
                execution_slot_key=execution_slot_key,
                email_subject=schedule.email_subject,
                delivery_status=EmailDeliveryHistory.STATUS_FAILED,
                error_message=str(exc),
                is_manual=is_manual,
                is_test=is_test,
                triggered_by=triggered_by,
            )

        finally:
            refreshed = EmailSchedule.objects.filter(pk=schedule.pk).first()
            if refreshed:
                refreshed.is_locked = False
                refreshed.locked_at = None
                if not is_test:
                    refreshed.last_run_at = timezone.now()
                    if failed_count == 0 and sent_count > 0:
                        refreshed.last_status = 'SENT'
                        refreshed.last_error = ''
                    elif sent_count > 0 and failed_count > 0:
                        refreshed.last_status = 'PARTIAL'
                        refreshed.last_error = '; '.join(errors[:3])
                    else:
                        refreshed.last_status = 'FAILED'
                        refreshed.last_error = '; '.join(errors[:3])
                        if not is_manual and refreshed.status == EmailSchedule.STATUS_ACTIVE:
                            refreshed.status = EmailSchedule.STATUS_FAILED
                    if refreshed.status == EmailSchedule.STATUS_ACTIVE and not is_manual:
                        refreshed.next_run_at = compute_next_run_at(refreshed, after_dt=timezone.now())
                refreshed.save(
                    update_fields=[
                        'is_locked',
                        'locked_at',
                        'last_run_at',
                        'last_status',
                        'last_error',
                        'status',
                        'next_run_at',
                        'updated_at',
                    ]
                )

        return {
            'status': 'SENT' if failed_count == 0 and sent_count > 0 else ('PARTIAL' if sent_count > 0 else 'FAILED'),
            'slot': execution_slot_key,
            'sent_count': sent_count,
            'failed_count': failed_count,
            'errors': errors,
            'history_ids': [h.id for h in created_histories],
        }

    @classmethod
    def run_due_schedules(cls) -> list[dict]:
        now = timezone.now()
        due_ids = list(
            EmailSchedule.objects.filter(
                status=EmailSchedule.STATUS_ACTIVE,
                next_run_at__isnull=False,
                next_run_at__lte=now,
            ).values_list('id', flat=True)
        )
        results = []
        for sid in due_ids:
            sched = EmailSchedule.objects.filter(id=sid, status=EmailSchedule.STATUS_ACTIVE).first()
            if not sched:
                continue
            results.append({'schedule_id': sid, **cls.execute_schedule(sched, is_manual=False)})
        return results
