import calendar
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.authentication.models import User
from apps.report_scheduler.models import (
    EmailDeliveryHistory,
    EmailSchedule,
    EmailScheduleRecipient,
    EmailScheduleReport,
    ReportRegistry,
    ReportScheduleAuditLog,
)
from apps.report_scheduler.services.generation_service import ReportGenerationService
from apps.report_scheduler.services.registry_service import ReportRegistryService


WEEKDAY_INDEX = {
    'MONDAY': 0,
    'TUESDAY': 1,
    'WEDNESDAY': 2,
    'THURSDAY': 3,
    'FRIDAY': 4,
    'SATURDAY': 5,
    'SUNDAY': 6,
}


def compute_next_run_at(schedule: EmailSchedule, after_dt: datetime | None = None):
    if schedule.status != EmailSchedule.STATUS_ACTIVE:
        return None
    try:
        tz = ZoneInfo(schedule.timezone or 'Asia/Kolkata')
    except Exception:
        tz = ZoneInfo('Asia/Kolkata')

    now_local = (after_dt or timezone.now()).astimezone(tz)
    start_d = schedule.start_date
    end_d = schedule.end_date
    exec_t = schedule.execution_time or time(8, 0)
    cfg = schedule.frequency_config or {}
    ftype = schedule.frequency_type

    def _candidate_dt(d: date) -> datetime:
        return datetime.combine(d, exec_t).replace(tzinfo=tz)

    if ftype == EmailSchedule.FREQUENCY_DAILY:
        interval = max(1, int(cfg.get('interval') or 1))
        cur = max(start_d, now_local.date())
        # Align to interval steps starting from start_date
        offset = (cur - start_d).days
        rem = offset % interval
        if rem != 0:
            cur = cur + timedelta(days=(interval - rem))
        cand = _candidate_dt(cur)
        if cand <= now_local:
            cand = _candidate_dt(cur + timedelta(days=interval))
        if end_d and cand.date() > end_d:
            return None
        return cand

    if ftype == EmailSchedule.FREQUENCY_WEEKLY:
        raw_days = cfg.get('weekdays') or ['MONDAY']
        target_indices = sorted({WEEKDAY_INDEX[str(d).strip().upper()] for d in raw_days if str(d).strip().upper() in WEEKDAY_INDEX})
        if not target_indices:
            target_indices = [start_d.weekday()]
        cur = max(start_d, now_local.date())
        for _ in range(400):
            if cur.weekday() in target_indices:
                cand = _candidate_dt(cur)
                if cand > now_local:
                    if end_d and cand.date() > end_d:
                        return None
                    return cand
            cur += timedelta(days=1)
        return None

    if ftype == EmailSchedule.FREQUENCY_MONTHLY:
        target_dom = max(1, min(31, int(cfg.get('day_of_month') or start_d.day or 1)))
        base_d = max(start_d, now_local.date())
        year, month = base_d.year, base_d.month
        for _ in range(24):
            last_dom = calendar.monthrange(year, month)[1]
            actual_dom = min(target_dom, last_dom)
            cur = date(year, month, actual_dom)
            if cur >= start_d:
                cand = _candidate_dt(cur)
                if cand > now_local:
                    if end_d and cand.date() > end_d:
                        return None
                    return cand
            if month == 12:
                year += 1
                month = 1
            else:
                month += 1
        return None

    if ftype == EmailSchedule.FREQUENCY_CUSTOM:
        interval = max(1, int(cfg.get('interval') or 1))
        unit = str(cfg.get('unit') or 'DAYS').strip().upper()
        step_days = interval * (7 if unit == 'WEEKS' else 1)
        cur = max(start_d, now_local.date())
        offset = (cur - start_d).days
        rem = offset % step_days
        if rem != 0:
            cur = cur + timedelta(days=(step_days - rem))
        cand = _candidate_dt(cur)
        if cand <= now_local:
            cand = _candidate_dt(cur + timedelta(days=step_days))
        if end_d and cand.date() > end_d:
            return None
        return cand

    return None


def log_schedule_audit(schedule, actor, action: str, details: dict | None = None, ip_address: str = ''):
    ReportScheduleAuditLog.objects.create(
        schedule=schedule,
        actor=actor if (actor and getattr(actor, 'is_authenticated', False)) else None,
        action=action,
        details=details or {},
        ip_address=ip_address or '',
    )


class ReportScheduleService:
    @classmethod
    def _validate_frequency(cls, frequency_type: str, frequency_config: dict):
        if frequency_type not in dict(EmailSchedule.FREQUENCY_CHOICES):
            raise ValidationError({'frequency_type': f"Unsupported frequency '{frequency_type}'."})
        cfg = dict(frequency_config or {})
        if frequency_type == EmailSchedule.FREQUENCY_DAILY:
            interval = int(cfg.get('interval') or 1)
            if interval < 1 or interval > 365:
                raise ValidationError({'frequency_config': 'Daily interval must be between 1 and 365 days.'})
            cfg['interval'] = interval
        elif frequency_type == EmailSchedule.FREQUENCY_WEEKLY:
            raw_days = cfg.get('weekdays') or []
            norm_days = []
            for d in raw_days:
                up = str(d).strip().upper()
                if up not in WEEKDAY_INDEX:
                    raise ValidationError({'frequency_config': f"Invalid weekday '{d}'."})
                if up not in norm_days:
                    norm_days.append(up)
            if not norm_days:
                raise ValidationError({'frequency_config': 'Select at least one weekday for Weekly schedules.'})
            cfg['weekdays'] = norm_days
        elif frequency_type == EmailSchedule.FREQUENCY_MONTHLY:
            dom = int(cfg.get('day_of_month') or 1)
            if dom < 1 or dom > 31:
                raise ValidationError({'frequency_config': 'Day of month must be between 1 and 31.'})
            cfg['day_of_month'] = dom
        elif frequency_type == EmailSchedule.FREQUENCY_CUSTOM:
            interval = int(cfg.get('interval') or 1)
            unit = str(cfg.get('unit') or 'DAYS').strip().upper()
            if interval < 1 or interval > 365:
                raise ValidationError({'frequency_config': 'Custom interval must be >= 1.'})
            if unit not in ('DAYS', 'WEEKS'):
                raise ValidationError({'frequency_config': "Custom unit must be 'DAYS' or 'WEEKS'."})
            cfg['interval'] = interval
            cfg['unit'] = unit
        return cfg

    @classmethod
    def _validate_timezone(cls, tz_name: str) -> str:
        val = str(tz_name or 'Asia/Kolkata').strip()
        try:
            ZoneInfo(val)
        except Exception:
            raise ValidationError({'timezone': f"Unknown timezone '{val}'."})
        return val

    @classmethod
    def _sync_reports_and_recipients(cls, schedule: EmailSchedule, reports_data: list, recipients_data: list, actor: User, is_draft: bool):
        ReportRegistryService.ensure_default_reports()

        if not is_draft and not reports_data:
            raise ValidationError({'reports': 'At least one report must be selected before activating a schedule.'})
        if not is_draft and not recipients_data:
            raise ValidationError({'recipients': 'At least one recipient must be selected before activating a schedule.'})

        selected_reports = []
        schedule.schedule_reports.all().delete()
        seen_report_ids = set()
        for idx, item in enumerate(reports_data or []):
            rid = str(item.get('report_id') or '').strip()
            if not rid or rid in seen_report_ids:
                continue
            seen_report_ids.add(rid)
            report = ReportRegistry.objects.filter(report_id=rid, is_active=True).first()
            if not report:
                raise ValidationError({'reports': f"Report '{rid}' is not registered or active."})
            if not ReportRegistryService.user_has_report_permission(actor, report):
                raise PermissionDenied(f"You do not have permission to schedule '{report.name}'.")

            from apps.common.vendor_scope import get_user_vendor_ids
            fcfg = dict(item.get('filter_config') or {})
            actor_vendors = get_user_vendor_ids(actor)
            if actor_vendors is not None:
                req_vendor = fcfg.get('vendor_id')
                if req_vendor:
                    try:
                        if int(req_vendor) not in [int(x) for x in actor_vendors]:
                            raise PermissionDenied("You are not authorized to schedule reports for another vendor.")
                    except (TypeError, ValueError):
                        raise PermissionDenied("Invalid vendor filter scope.")
                else:
                    fcfg['vendor_id'] = str(actor_vendors[0]) if actor_vendors else '-1'

            fmt = str(item.get('export_format') or schedule.default_export_format or 'XLSX').strip().upper()
            if fmt not in [str(x).upper() for x in (report.supported_formats or ['XLSX'])]:
                raise ValidationError({'reports': f"Format '{fmt}' is not supported for '{report.name}'."})

            preset = str(item.get('date_range_preset') or 'YESTERDAY').strip().upper()
            c_start = item.get('custom_start_date') or None
            c_end = item.get('custom_end_date') or None
            if preset == 'CUSTOM' and c_start and c_end and str(c_start) > str(c_end):
                raise ValidationError({'reports': f"Custom start date cannot exceed end date for '{report.name}'."})

            sr = EmailScheduleReport.objects.create(
                schedule=schedule,
                report=report,
                export_format=fmt,
                filter_config=fcfg,
                date_range_preset=preset,
                custom_start_date=c_start,
                custom_end_date=c_end,
                delivery_mode=str(item.get('delivery_mode') or 'AUTO').upper(),
                sort_order=idx + 1,
                is_active=True,
            )
            selected_reports.append(sr)

        schedule.recipients.all().delete()
        seen_rec = set()
        for item in recipients_data or []:
            rtype = str(item.get('recipient_type') or 'TO').strip().upper()
            if rtype not in ('TO', 'CC', 'BCC'):
                rtype = 'TO'
            user_obj = None
            email = str(item.get('email') or '').strip().lower()
            full_name = str(item.get('full_name') or '').strip()
            user_id = item.get('user_id')
            username_val = str(item.get('username') or '').strip()

            if user_id:
                user_obj = User.objects.filter(id=user_id, is_active=True).first()
                if not user_obj:
                    raise ValidationError({'recipients': f"User ID {user_id} was not found or is inactive."})
            elif username_val:
                user_obj = User.objects.filter(username=username_val, is_active=True).first()
                if not user_obj:
                    raise ValidationError({'recipients': f"User '{username_val}' was not found or is inactive."})

            if user_obj is not None:
                email = (user_obj.email or email or '').strip().lower()
                if not full_name:
                    full_name = user_obj.get_display_name() if hasattr(user_obj, 'get_display_name') else user_obj.username

            if not email:
                raise ValidationError({'recipients': f"Recipient '{full_name or user_id or username_val}' does not have an email address."})
            try:
                validate_email(email)
            except DjangoValidationError:
                raise ValidationError({'recipients': f"Invalid email address '{email}'."})

            is_external = user_obj is None
            actor_roles = [str(r).upper() for r in (actor.get_role_list() if hasattr(actor, 'get_role_list') else [])]
            is_actor_admin = bool(actor and (actor.is_superuser or any(r in ('ADMIN', 'SUPER_ADMIN') for r in actor_roles)))
            if is_external:
                if not is_actor_admin:
                    disallowed = [sr.report.name for sr in selected_reports if not sr.report.allow_external_recipients]
                    if disallowed:
                        raise PermissionDenied(
                            f"External email recipients are restricted for: {', '.join(disallowed)}."
                        )
            else:
                for sr in selected_reports:
                    allowed, reason = ReportGenerationService.check_user_can_access_report(
                        user_obj, sr.report, sr.filter_config
                    )
                    if not allowed:
                        raise PermissionDenied(
                            f"Recipient '{user_obj.username}' cannot be assigned to '{sr.report.name}': {reason}"
                        )

            dedup_key = (rtype, email)
            if dedup_key in seen_rec:
                continue
            seen_rec.add(dedup_key)
            EmailScheduleRecipient.objects.create(
                schedule=schedule,
                recipient_type=rtype,
                user=user_obj,
                email=email,
                full_name=full_name,
                is_external=is_external,
                is_active=True,
            )

    @classmethod
    @transaction.atomic
    def create_schedule(cls, data: dict, actor: User, ip_address: str = '') -> EmailSchedule:
        status_val = str(data.get('status') or EmailSchedule.STATUS_DRAFT).strip().upper()
        if status_val not in dict(EmailSchedule.STATUS_CHOICES):
            raise ValidationError({'status': f"Invalid status '{status_val}'."})
        is_draft = status_val == EmailSchedule.STATUS_DRAFT

        start_d = data.get('start_date') or timezone.localdate()
        if isinstance(start_d, str):
            start_d = date.fromisoformat(start_d[:10])
        end_d = data.get('end_date') or None
        if isinstance(end_d, str) and end_d:
            end_d = date.fromisoformat(end_d[:10])
        if end_d and start_d > end_d:
            raise ValidationError({'end_date': 'End Date cannot be before Start Date.'})

        exec_time = data.get('execution_time') or '08:00'
        if isinstance(exec_time, str):
            parts = [int(x) for x in exec_time.strip().split(':')[:2]]
            exec_time = time(parts[0], parts[1])

        ftype = str(data.get('frequency_type') or EmailSchedule.FREQUENCY_DAILY).strip().upper()
        fcfg = cls._validate_frequency(ftype, data.get('frequency_config') or {})
        tz_name = cls._validate_timezone(data.get('timezone') or 'Asia/Kolkata')

        name = str(data.get('name') or '').strip()
        if not name:
            raise ValidationError({'name': 'Schedule Name is required.'})
        subject = str(data.get('email_subject') or f"HERO Report: {name}").strip()

        schedule = EmailSchedule.objects.create(
            name=name,
            description=str(data.get('description') or '').strip(),
            email_subject=subject,
            email_message=str(data.get('email_message') or '').strip(),
            frequency_type=ftype,
            frequency_config=fcfg,
            start_date=start_d,
            end_date=end_d,
            execution_time=exec_time,
            timezone=tz_name,
            default_export_format=str(data.get('default_export_format') or 'XLSX').strip().upper(),
            status=status_val,
            created_by=actor,
            updated_by=actor,
        )

        cls._sync_reports_and_recipients(
            schedule,
            data.get('reports') or [],
            data.get('recipients') or [],
            actor,
            is_draft=is_draft,
        )

        schedule.next_run_at = compute_next_run_at(schedule)
        schedule.save(update_fields=['next_run_at', 'updated_at'])

        log_schedule_audit(
            schedule,
            actor,
            'ACTIVATED' if schedule.status == EmailSchedule.STATUS_ACTIVE else 'CREATED',
            {'name': schedule.name, 'status': schedule.status},
            ip_address=ip_address,
        )
        return schedule

    @classmethod
    @transaction.atomic
    def update_schedule(cls, schedule: EmailSchedule, data: dict, actor: User, ip_address: str = '') -> EmailSchedule:
        status_val = str(data.get('status') or schedule.status).strip().upper()
        if status_val not in dict(EmailSchedule.STATUS_CHOICES):
            raise ValidationError({'status': f"Invalid status '{status_val}'."})
        is_draft = status_val == EmailSchedule.STATUS_DRAFT

        start_d = data.get('start_date', schedule.start_date)
        if isinstance(start_d, str):
            start_d = date.fromisoformat(start_d[:10])
        end_d = data.get('end_date', schedule.end_date)
        if isinstance(end_d, str):
            end_d = date.fromisoformat(end_d[:10]) if end_d else None
        if end_d and start_d > end_d:
            raise ValidationError({'end_date': 'End Date cannot be before Start Date.'})

        exec_time = data.get('execution_time', schedule.execution_time)
        if isinstance(exec_time, str):
            parts = [int(x) for x in exec_time.strip().split(':')[:2]]
            exec_time = time(parts[0], parts[1])

        ftype = str(data.get('frequency_type', schedule.frequency_type)).strip().upper()
        fcfg = cls._validate_frequency(ftype, data.get('frequency_config', schedule.frequency_config))
        tz_name = cls._validate_timezone(data.get('timezone', schedule.timezone))

        name = str(data.get('name', schedule.name)).strip()
        if not name:
            raise ValidationError({'name': 'Schedule Name is required.'})

        schedule.name = name
        schedule.description = str(data.get('description', schedule.description)).strip()
        schedule.email_subject = str(data.get('email_subject', schedule.email_subject)).strip() or f"HERO Report: {name}"
        schedule.email_message = str(data.get('email_message', schedule.email_message)).strip()
        schedule.frequency_type = ftype
        schedule.frequency_config = fcfg
        schedule.start_date = start_d
        schedule.end_date = end_d
        schedule.execution_time = exec_time
        schedule.timezone = tz_name
        schedule.default_export_format = str(data.get('default_export_format', schedule.default_export_format)).strip().upper()
        schedule.status = status_val
        schedule.updated_by = actor
        schedule.save()

        if 'reports' in data or 'recipients' in data:
            reports_payload = data.get('reports')
            if reports_payload is None:
                reports_payload = [
                    {
                        'report_id': sr.report.report_id,
                        'export_format': sr.export_format,
                        'filter_config': sr.filter_config,
                        'date_range_preset': sr.date_range_preset,
                        'custom_start_date': sr.custom_start_date,
                        'custom_end_date': sr.custom_end_date,
                        'delivery_mode': sr.delivery_mode,
                    }
                    for sr in schedule.schedule_reports.select_related('report')
                ]
            recipients_payload = data.get('recipients')
            if recipients_payload is None:
                recipients_payload = [
                    {
                        'recipient_type': rec.recipient_type,
                        'user_id': rec.user_id,
                        'email': rec.email,
                        'full_name': rec.full_name,
                    }
                    for rec in schedule.recipients.all()
                ]
            cls._sync_reports_and_recipients(
                schedule,
                reports_payload,
                recipients_payload,
                actor,
                is_draft=is_draft,
            )

        schedule.next_run_at = compute_next_run_at(schedule)
        schedule.save(update_fields=['next_run_at', 'updated_at'])

        log_schedule_audit(schedule, actor, 'UPDATED', {'status': schedule.status}, ip_address=ip_address)
        return schedule

    @classmethod
    @transaction.atomic
    def pause_schedule(cls, schedule: EmailSchedule, actor: User, ip_address: str = '') -> EmailSchedule:
        schedule.status = EmailSchedule.STATUS_PAUSED
        schedule.next_run_at = None
        schedule.updated_by = actor
        schedule.save(update_fields=['status', 'next_run_at', 'updated_by', 'updated_at'])
        log_schedule_audit(schedule, actor, 'PAUSED', {'name': schedule.name}, ip_address=ip_address)
        return schedule

    @classmethod
    @transaction.atomic
    def resume_schedule(cls, schedule: EmailSchedule, actor: User, ip_address: str = '') -> EmailSchedule:
        if not schedule.schedule_reports.filter(is_active=True).exists():
            raise ValidationError({'reports': 'Cannot activate/resume a schedule with no reports selected.'})
        if not schedule.recipients.filter(is_active=True).exists():
            raise ValidationError({'recipients': 'Cannot activate/resume a schedule with no recipients.'})
        schedule.status = EmailSchedule.STATUS_ACTIVE
        schedule.next_run_at = compute_next_run_at(schedule)
        schedule.updated_by = actor
        schedule.save(update_fields=['status', 'next_run_at', 'updated_by', 'updated_at'])
        log_schedule_audit(schedule, actor, 'RESUMED', {'name': schedule.name}, ip_address=ip_address)
        return schedule

    @classmethod
    @transaction.atomic
    def duplicate_schedule(cls, schedule: EmailSchedule, actor: User, ip_address: str = '') -> EmailSchedule:
        clone = EmailSchedule.objects.create(
            name=f"{schedule.name} (Copy)",
            description=schedule.description,
            email_subject=schedule.email_subject,
            email_message=schedule.email_message,
            frequency_type=schedule.frequency_type,
            frequency_config=dict(schedule.frequency_config or {}),
            start_date=schedule.start_date,
            end_date=schedule.end_date,
            execution_time=schedule.execution_time,
            timezone=schedule.timezone,
            default_export_format=schedule.default_export_format,
            status=EmailSchedule.STATUS_DRAFT,
            next_run_at=None,
            created_by=actor,
            updated_by=actor,
        )
        for sr in schedule.schedule_reports.all():
            EmailScheduleReport.objects.create(
                schedule=clone,
                report=sr.report,
                export_format=sr.export_format,
                filter_config=dict(sr.filter_config or {}),
                date_range_preset=sr.date_range_preset,
                custom_start_date=sr.custom_start_date,
                custom_end_date=sr.custom_end_date,
                delivery_mode=sr.delivery_mode,
                sort_order=sr.sort_order,
                is_active=sr.is_active,
            )
        for rec in schedule.recipients.all():
            EmailScheduleRecipient.objects.create(
                schedule=clone,
                recipient_type=rec.recipient_type,
                user=rec.user,
                email=rec.email,
                full_name=rec.full_name,
                is_external=rec.is_external,
                is_active=rec.is_active,
            )
        log_schedule_audit(clone, actor, 'DUPLICATED', {'source_schedule_id': schedule.id}, ip_address=ip_address)
        return clone

    @classmethod
    @transaction.atomic
    def delete_schedule(cls, schedule: EmailSchedule, actor: User, ip_address: str = ''):
        snap = {'schedule_id': schedule.id, 'name': schedule.name}
        log_schedule_audit(None, actor, 'DELETED', snap, ip_address=ip_address)
        schedule.delete()

    @classmethod
    def get_dashboard_stats(cls) -> dict:
        return {
            'total_schedules': EmailSchedule.objects.count(),
            'active_schedules': EmailSchedule.objects.filter(status=EmailSchedule.STATUS_ACTIVE).count(),
            'paused_schedules': EmailSchedule.objects.filter(status=EmailSchedule.STATUS_PAUSED).count(),
            'failed_schedules': EmailSchedule.objects.filter(status=EmailSchedule.STATUS_FAILED).count(),
            'draft_schedules': EmailSchedule.objects.filter(status=EmailSchedule.STATUS_DRAFT).count(),
            'sent_deliveries': EmailDeliveryHistory.objects.filter(delivery_status=EmailDeliveryHistory.STATUS_SENT).count(),
            'failed_deliveries': EmailDeliveryHistory.objects.filter(delivery_status=EmailDeliveryHistory.STATUS_FAILED).count(),
        }
