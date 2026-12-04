import os
from collections import defaultdict
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db.models import Q
from django.http import FileResponse
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.views import APIView

from apps.authentication.models import User
from apps.common.permissions import HasRBACPermission
from apps.common.responses import error_response, success_response
from apps.report_scheduler.models import (
    EmailDeliveryHistory,
    EmailSchedule,
    ReportRegistry,
    ReportScheduleAuditLog,
    SMTPConfiguration,
)
from apps.report_scheduler.serializers import (
    EmailDeliveryHistorySerializer,
    EmailScheduleSerializer,
    ReportRegistrySerializer,
    ReportScheduleAuditLogSerializer,
    SMTPConfigurationSerializer,
)
from apps.report_scheduler.services.email_service import EmailDeliveryService
from apps.report_scheduler.services.execution_service import ScheduleExecutionService
from apps.report_scheduler.services.generation_service import resolve_date_range
from apps.report_scheduler.services.history_service import EmailHistoryService
from apps.report_scheduler.services.registry_service import ReportRegistryService
from apps.report_scheduler.services.schedule_service import (
    ReportScheduleService,
    compute_next_run_at,
    log_schedule_audit,
)


def _client_ip(request) -> str:
    xff = request.META.get('HTTP_X_FORWARDED_FOR')
    if xff:
        return xff.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR', '')


class SchedulerAccessPermission(HasRBACPermission):
    """
    Requires authenticated user with `reports.view` or ADMIN / SUPER_ADMIN role.
    Schedule creation/editing is restricted to authorized managers/administrators.
    """
    required_permission = 'reports.view'

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        roles = [str(r).upper() for r in (request.user.get_role_list() if hasattr(request.user, 'get_role_list') else [])]
        if any(r in ('ADMIN', 'SUPER_ADMIN') for r in roles):
            return True
        if request.method in permissions.SAFE_METHODS:
            return super().has_permission(request, view)
        return any(r in ('CORPORATE_MANAGER', 'REGIONAL_MANAGER', 'MANAGER') for r in roles) or super().has_permission(request, view)


class ReportRegistryListView(APIView):
    permission_classes = [SchedulerAccessPermission]

    def get(self, request):
        reports = ReportRegistryService.get_available_reports(user=request.user)
        serialized = ReportRegistrySerializer(reports, many=True).data

        grouped = defaultdict(list)
        for item in serialized:
            grouped[item['category']].append(item)

        category_order = ['EXECUTION', 'OPERATIONS', 'MAINTENANCE', 'INVENTORY', 'FINANCE', 'OTHER']
        categories = [
            {'category': cat, 'reports': grouped[cat]}
            for cat in category_order
            if grouped.get(cat)
        ]

        users_qs = User.objects.filter(is_active=True).exclude(email='').order_by('first_name', 'username')
        user_directory = [
            {
                'id': u.id,
                'username': u.username,
                'full_name': u.get_display_name() if hasattr(u, 'get_display_name') else (u.get_full_name() or u.username),
                'email': u.email,
                'role': u.role,
                'vendor_id': u.vendor_id,
            }
            for u in users_qs
            if u.email
        ]

        return success_response(
            data={
                'reports': serialized,
                'grouped_reports': categories,
                'filter_options': ReportRegistryService.get_filter_options(user=request.user),
                'recipient_users': user_directory,
            },
            message='Report registry loaded successfully',
        )


class EmailScheduleListCreateView(APIView):
    permission_classes = [SchedulerAccessPermission]

    def get(self, request):
        qs = EmailSchedule.objects.prefetch_related(
            'schedule_reports__report', 'recipients__user'
        ).select_related('created_by')

        status_filter = str(request.query_params.get('status') or '').strip().upper()
        freq_filter = str(request.query_params.get('frequency_type') or '').strip().upper()
        search = str(request.query_params.get('search') or '').strip()

        if status_filter and status_filter != 'ALL':
            qs = qs.filter(status=status_filter)
        if freq_filter and freq_filter != 'ALL':
            qs = qs.filter(frequency_type=freq_filter)
        if search:
            qs = qs.filter(
                Q(name__icontains=search)
                | Q(description__icontains=search)
                | Q(email_subject__icontains=search)
                | Q(recipients__email__icontains=search)
            ).distinct()

        return success_response(
            data={
                'stats': ReportScheduleService.get_dashboard_stats(),
                'schedules': EmailScheduleSerializer(qs, many=True).data,
            },
            message='Email schedules retrieved successfully',
        )

    def post(self, request):
        schedule = ReportScheduleService.create_schedule(
            request.data,
            actor=request.user,
            ip_address=_client_ip(request),
        )
        return success_response(
            data=EmailScheduleSerializer(schedule).data,
            message=f"Schedule '{schedule.name}' saved successfully",
            status_code=status.HTTP_201_CREATED,
        )


class EmailScheduleDetailView(APIView):
    permission_classes = [SchedulerAccessPermission]

    def _get_schedule(self, schedule_id):
        sched = EmailSchedule.objects.prefetch_related(
            'schedule_reports__report', 'recipients__user'
        ).select_related('created_by').filter(id=schedule_id).first()
        if not sched:
            return None
        return sched

    def get(self, request, schedule_id):
        sched = self._get_schedule(schedule_id)
        if not sched:
            return error_response('Schedule not found.', status_code=status.HTTP_404_NOT_FOUND)
        return success_response(data=EmailScheduleSerializer(sched).data)

    def put(self, request, schedule_id):
        return self._update(request, schedule_id)

    def patch(self, request, schedule_id):
        return self._update(request, schedule_id)

    def _update(self, request, schedule_id):
        sched = self._get_schedule(schedule_id)
        if not sched:
            return error_response('Schedule not found.', status_code=status.HTTP_404_NOT_FOUND)
        updated = ReportScheduleService.update_schedule(
            sched,
            request.data,
            actor=request.user,
            ip_address=_client_ip(request),
        )
        return success_response(
            data=EmailScheduleSerializer(updated).data,
            message=f"Schedule '{updated.name}' updated successfully",
        )

    def delete(self, request, schedule_id):
        sched = self._get_schedule(schedule_id)
        if not sched:
            return error_response('Schedule not found.', status_code=status.HTTP_404_NOT_FOUND)
        name = sched.name
        ReportScheduleService.delete_schedule(sched, actor=request.user, ip_address=_client_ip(request))
        return success_response(data={'deleted_id': schedule_id}, message=f"Schedule '{name}' deleted.")


class EmailScheduleActionView(APIView):
    permission_classes = [SchedulerAccessPermission]

    def post(self, request, schedule_id, action):
        sched = EmailSchedule.objects.prefetch_related('schedule_reports__report', 'recipients__user').filter(id=schedule_id).first()
        if not sched:
            return error_response('Schedule not found.', status_code=status.HTTP_404_NOT_FOUND)

        ip = _client_ip(request)
        if action == 'pause':
            updated = ReportScheduleService.pause_schedule(sched, request.user, ip_address=ip)
            return success_response(data=EmailScheduleSerializer(updated).data, message='Schedule paused.')
        if action == 'resume':
            updated = ReportScheduleService.resume_schedule(sched, request.user, ip_address=ip)
            return success_response(data=EmailScheduleSerializer(updated).data, message='Schedule resumed.')
        if action == 'duplicate':
            clone = ReportScheduleService.duplicate_schedule(sched, request.user, ip_address=ip)
            return success_response(
                data=EmailScheduleSerializer(clone).data,
                message='Schedule duplicated as Draft.',
                status_code=status.HTTP_201_CREATED,
            )
        if action == 'send-now':
            run_sync = str(request.query_params.get('sync') or request.data.get('sync') or '').lower() in ('1', 'true', 'yes')
            if run_sync:
                res = ScheduleExecutionService.execute_schedule(
                    sched, triggered_by=request.user, is_manual=True, ip_address=ip
                )
                return success_response(data=res, message='Schedule executed successfully.')
            ScheduleExecutionService.dispatch_schedule_async(
                sched.id, triggered_by_id=request.user.id, is_manual=True, ip_address=ip
            )
            return success_response(
                data={'schedule_id': sched.id, 'queued': True},
                message=f"Manual execution queued for '{sched.name}'.",
                status_code=status.HTTP_202_ACCEPTED,
            )
        if action == 'send-test':
            test_email = request.data.get('test_email') or request.user.email
            if not test_email:
                return error_response('Provide a valid test_email address.', status_code=status.HTTP_400_BAD_REQUEST)
            res = ScheduleExecutionService.execute_schedule(
                sched,
                triggered_by=request.user,
                is_manual=True,
                is_test=True,
                test_recipient_email=test_email,
                ip_address=ip,
            )
            return success_response(data=res, message=f"Test email dispatched to {test_email}.")

        return error_response(f"Unknown action '{action}'.", status_code=status.HTTP_400_BAD_REQUEST)


class EmailSchedulePreviewView(APIView):
    permission_classes = [SchedulerAccessPermission]

    def post(self, request):
        data = request.data or {}
        tz_name = data.get('timezone') or 'Asia/Kolkata'
        name = data.get('name') or 'Scheduled Report'
        subject = data.get('email_subject') or f"HERO Report: {name}"
        message = data.get('email_message') or ''

        reports_input = data.get('reports') or []
        mock_items = []
        for idx, item in enumerate(reports_input, start=1):
            rid = item.get('report_id')
            reg = ReportRegistry.objects.filter(report_id=rid).first()
            rname = reg.name if reg else (rid or f"Report #{idx}")
            fmt = str(item.get('export_format') or data.get('default_export_format') or 'XLSX').upper()
            _, end_d, p_label = resolve_date_range(
                item.get('date_range_preset') or 'YESTERDAY',
                item.get('custom_start_date'),
                item.get('custom_end_date'),
                tz_name,
            )
            dl_mode = str(item.get('delivery_mode') or 'AUTO').upper()
            att_stub = type(
                'PreviewAtt',
                (),
                {
                    'file_name': f"{rname.split('(')[0].strip().replace(' ', '_')}_{(end_d or timezone.localdate()).isoformat()}.{fmt.lower()}",
                    'file_format': fmt,
                    'file_size_bytes': 128 * 1024,
                    'download_token': 'preview-token',
                    'is_link_only': dl_mode == 'LINK',
                },
            )()
            mock_items.append({'report_name': rname, 'attachment': att_stub, 'period_label': p_label})

        sched_stub = type(
            'PreviewSchedule',
            (),
            {
                'name': name,
                'email_subject': subject,
                'email_message': message,
                'frequency_type': data.get('frequency_type') or 'DAILY',
                'frequency_config': data.get('frequency_config') or {},
                'timezone': tz_name,
                'start_date': data.get('start_date') or timezone.localdate(),
                'end_date': data.get('end_date') or None,
                'execution_time': data.get('execution_time') or '08:00',
                'status': EmailSchedule.STATUS_ACTIVE,
            },
        )()

        # Parse start_date/execution_time for accurate Next Run preview
        next_run_preview = None
        try:
            from datetime import date as d_cls, time as t_cls
            sd = sched_stub.start_date
            if isinstance(sd, str):
                sched_stub.start_date = d_cls.fromisoformat(sd[:10])
            ed = sched_stub.end_date
            if isinstance(ed, str) and ed:
                sched_stub.end_date = d_cls.fromisoformat(ed[:10])
            et = sched_stub.execution_time
            if isinstance(et, str):
                pts = [int(x) for x in et.split(':')[:2]]
                sched_stub.execution_time = t_cls(pts[0], pts[1])
            nxt = compute_next_run_at(sched_stub)
            if nxt:
                next_run_preview = nxt.astimezone(ZoneInfo(tz_name)).isoformat()
        except Exception:
            pass

        rendered = EmailDeliveryService.render_email_payload(sched_stub, mock_items, is_test=True)
        return success_response(
            data={
                'subject': rendered['subject'],
                'html_body': rendered['html_body'],
                'text_body': rendered['text_body'],
                'next_run_at': next_run_preview,
            },
            message='Email preview generated.',
        )


class EmailDeliveryHistoryListView(APIView):
    permission_classes = [SchedulerAccessPermission]

    def get(self, request):
        qs = EmailDeliveryHistory.objects.select_related(
            'schedule', 'report', 'triggered_by'
        ).prefetch_related('attachments')

        status_filter = str(request.query_params.get('status') or '').strip().upper()
        schedule_id = request.query_params.get('schedule_id')
        report_id = request.query_params.get('report_id')
        recipient = str(request.query_params.get('recipient') or '').strip()
        from_date = request.query_params.get('from_date')
        to_date = request.query_params.get('to_date')

        if status_filter and status_filter != 'ALL':
            qs = qs.filter(delivery_status=status_filter)
        if schedule_id:
            qs = qs.filter(schedule_id=schedule_id)
        if report_id:
            qs = qs.filter(report__report_id=report_id)
        if recipient:
            qs = qs.filter(recipient_email__icontains=recipient)
        if from_date:
            qs = qs.filter(execution_at__date__gte=from_date[:10])
        if to_date:
            qs = qs.filter(execution_at__date__lte=to_date[:10])

        total_qs = EmailDeliveryHistory.objects.all()
        summary = {
            'total': total_qs.count(),
            'sent': total_qs.filter(delivery_status=EmailDeliveryHistory.STATUS_SENT).count(),
            'failed': total_qs.filter(delivery_status=EmailDeliveryHistory.STATUS_FAILED).count(),
            'pending': total_qs.filter(delivery_status=EmailDeliveryHistory.STATUS_PENDING).count(),
        }

        return success_response(
            data={
                'summary': summary,
                'results': EmailDeliveryHistorySerializer(qs[:200], many=True).data,
            },
            message='Delivery history retrieved successfully',
        )


class EmailDeliveryHistoryDetailView(APIView):
    permission_classes = [SchedulerAccessPermission]

    def get(self, request, history_id):
        h = EmailDeliveryHistory.objects.select_related(
            'schedule', 'report', 'triggered_by'
        ).prefetch_related('attachments').filter(id=history_id).first()
        if not h:
            return error_response('Delivery log not found.', status_code=status.HTTP_404_NOT_FOUND)
        return success_response(data=EmailDeliveryHistorySerializer(h).data)


class EmailDeliveryRetryView(APIView):
    permission_classes = [SchedulerAccessPermission]

    def post(self, request, history_id):
        h = EmailDeliveryHistory.objects.select_related('schedule', 'schedule_report', 'report', 'recipient__user').filter(id=history_id).first()
        if not h:
            return error_response('Delivery log not found.', status_code=status.HTTP_404_NOT_FOUND)
        updated = EmailHistoryService.retry_failed_delivery(h, request.user, ip_address=_client_ip(request))
        return success_response(
            data=EmailDeliveryHistorySerializer(updated).data,
            message=f"Retry completed with status {updated.delivery_status}.",
        )


class AttachmentDownloadView(APIView):
    permission_classes = [SchedulerAccessPermission]

    def get(self, request, token_or_id):
        att = EmailHistoryService.get_authorized_attachment(token_or_id, request.user)
        abs_path = os.path.join(str(settings.REPORT_SCHEDULER_STORAGE_DIR), att.file_path)
        log_schedule_audit(
            att.schedule,
            request.user,
            'ATTACHMENT_DOWNLOADED',
            {'attachment_id': att.id, 'file_name': att.file_name},
            ip_address=_client_ip(request),
        )
        response = FileResponse(open(abs_path, 'rb'), content_type=att.content_type)
        response['Content-Disposition'] = f'attachment; filename="{att.file_name}"'
        response['Access-Control-Expose-Headers'] = 'Content-Disposition'
        return response


class ScheduleAuditLogListView(APIView):
    permission_classes = [SchedulerAccessPermission]

    def get(self, request):
        qs = ReportScheduleAuditLog.objects.select_related('schedule', 'actor')
        schedule_id = request.query_params.get('schedule_id')
        if schedule_id:
            qs = qs.filter(schedule_id=schedule_id)
        return success_response(
            data=ReportScheduleAuditLogSerializer(qs[:150], many=True).data,
            message='Audit logs retrieved.',
        )


class SMTPConfigPermission(permissions.BasePermission):
    """Restricts SMTP configuration & credentials management to Admins or `settings.manage`."""

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        roles = [str(r).upper() for r in (request.user.get_role_list() if hasattr(request.user, 'get_role_list') else [])]
        if any(r in ('ADMIN', 'SUPER_ADMIN') for r in roles):
            return True
        if not hasattr(request.user, 'has_perm_code'):
            return False
        if request.method in permissions.SAFE_METHODS:
            return request.user.has_perm_code('settings.manage') or request.user.has_perm_code('settings.view')
        return request.user.has_perm_code('settings.manage')


def _build_smtp_transport_status(cfg: SMTPConfiguration | None) -> dict:
    _, _, _, source_label = EmailDeliveryService.resolve_mail_transport()
    env_host = str(getattr(settings, 'EMAIL_HOST', '') or '').strip()
    env_port = int(getattr(settings, 'EMAIL_PORT', 587) or 587)
    return {
        'effective_source': source_label,
        'env_configured': bool(env_host),
        'env_host': env_host,
        'env_port': env_port,
        'env_from_email': getattr(settings, 'DEFAULT_FROM_EMAIL', ''),
        'db_active': bool(cfg and cfg.is_active and cfg.smtp_host),
    }


def _parse_and_validate_smtp_payload(data: dict, existing_cfg: SMTPConfiguration | None = None, require_host: bool = False):
    payload = data if isinstance(data, dict) else {}
    is_active = bool(payload.get('is_active', existing_cfg.is_active if existing_cfg else True))
    smtp_host = str(
        payload.get('smtp_host', existing_cfg.smtp_host if existing_cfg else getattr(settings, 'EMAIL_HOST', '')) or ''
    ).strip()
    if (is_active or require_host) and not smtp_host:
        return None, 'SMTP host is required when SMTP configuration is enabled.'

    raw_port = payload.get('smtp_port', existing_cfg.smtp_port if existing_cfg else getattr(settings, 'EMAIL_PORT', 587))
    try:
        smtp_port = int(raw_port)
        if smtp_port < 1 or smtp_port > 65535:
            raise ValueError('out of range')
    except (TypeError, ValueError):
        return None, 'SMTP port must be a valid integer between 1 and 65535.'

    raw_timeout = payload.get('timeout_seconds', existing_cfg.timeout_seconds if existing_cfg else 15)
    try:
        timeout_seconds = int(raw_timeout)
        if timeout_seconds < 3 or timeout_seconds > 120:
            raise ValueError('out of range')
    except (TypeError, ValueError):
        return None, 'Timeout must be between 3 and 120 seconds.'

    encryption = str(
        payload.get('encryption', existing_cfg.encryption if existing_cfg else SMTPConfiguration.ENCRYPTION_TLS) or 'TLS'
    ).strip().upper()
    if encryption not in (SMTPConfiguration.ENCRYPTION_TLS, SMTPConfiguration.ENCRYPTION_SSL, SMTPConfiguration.ENCRYPTION_NONE):
        return None, "Encryption must be 'TLS', 'SSL', or 'NONE'."
    use_tls = encryption == SMTPConfiguration.ENCRYPTION_TLS
    use_ssl = encryption == SMTPConfiguration.ENCRYPTION_SSL

    default_from = str(
        getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@hero.pramaanu.co.in')
    )
    if '<' in default_from and '>' in default_from:
        default_from_addr = default_from.split('<', 1)[1].split('>', 1)[0].strip()
    else:
        default_from_addr = default_from.strip()

    from_email = str(
        payload.get('from_email', existing_cfg.from_email if existing_cfg else default_from_addr) or ''
    ).strip()
    if from_email:
        try:
            validate_email(from_email)
        except DjangoValidationError:
            return None, f"Invalid Sender (From) email address '{from_email}'."
    elif is_active or require_host:
        return None, 'Sender (From) email address is required.'

    reply_to_email = str(
        payload.get('reply_to_email', existing_cfg.reply_to_email if existing_cfg else '') or ''
    ).strip()
    if reply_to_email:
        try:
            validate_email(reply_to_email)
        except DjangoValidationError:
            return None, f"Invalid Reply-To email address '{reply_to_email}'."

    from_name = str(
        payload.get('from_name', existing_cfg.from_name if existing_cfg else 'HERO Portal Reports') or ''
    ).strip()[:150]
    username = str(
        payload.get('username', existing_cfg.username if existing_cfg else getattr(settings, 'EMAIL_HOST_USER', '')) or ''
    ).strip()[:255]
    name = str(payload.get('name', existing_cfg.name if existing_cfg else 'Primary SMTP') or 'Primary SMTP').strip()[:120]

    clear_password = bool(payload.get('clear_password', False))
    new_password = payload.get('password')
    if clear_password:
        resolved_password = ''
        password_changed = True
    elif new_password not in (None, ''):
        resolved_password = str(new_password)
        password_changed = True
    else:
        resolved_password = existing_cfg.get_password() if existing_cfg else ''
        password_changed = False

    return {
        'name': name,
        'is_active': is_active,
        'smtp_host': smtp_host,
        'smtp_port': smtp_port,
        'encryption': encryption,
        'use_tls': use_tls,
        'use_ssl': use_ssl,
        'username': username,
        'password': resolved_password,
        'password_changed': password_changed,
        'from_email': from_email,
        'from_name': from_name or 'HERO Portal Reports',
        'reply_to_email': reply_to_email,
        'timeout_seconds': timeout_seconds,
    }, None


class SMTPConfigurationView(APIView):
    permission_classes = [SMTPConfigPermission]

    def get(self, request):
        cfg = SMTPConfiguration.objects.select_related('updated_by').order_by('-updated_at', '-id').first()
        if cfg:
            config_data = SMTPConfigurationSerializer(cfg).data
        else:
            default_from = str(getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@hero.pramaanu.co.in'))
            if '<' in default_from and '>' in default_from:
                from_name_def, from_addr_def = default_from.split('<', 1)
                from_name_def = from_name_def.strip()
                from_addr_def = from_addr_def.split('>', 1)[0].strip()
            else:
                from_name_def = 'HERO Portal Reports'
                from_addr_def = default_from.strip()

            env_host = str(getattr(settings, 'EMAIL_HOST', '') or '').strip()
            use_ssl = bool(getattr(settings, 'EMAIL_USE_SSL', False))
            use_tls = bool(getattr(settings, 'EMAIL_USE_TLS', True)) and not use_ssl
            config_data = {
                'id': None,
                'name': 'Primary SMTP',
                'is_active': False,
                'smtp_host': env_host,
                'smtp_port': int(getattr(settings, 'EMAIL_PORT', 587) or 587),
                'encryption': 'SSL' if use_ssl else ('TLS' if use_tls else 'NONE'),
                'use_tls': use_tls,
                'use_ssl': use_ssl,
                'username': str(getattr(settings, 'EMAIL_HOST_USER', '') or ''),
                'has_password': bool(getattr(settings, 'EMAIL_HOST_PASSWORD', '')),
                'password_masked': '••••••••' if getattr(settings, 'EMAIL_HOST_PASSWORD', '') else '',
                'from_email': from_addr_def,
                'from_name': from_name_def or 'HERO Portal Reports',
                'reply_to_email': '',
                'timeout_seconds': 15,
                'last_tested_at': None,
                'last_test_status': SMTPConfiguration.TEST_UNTESTED,
                'last_test_error': '',
                'updated_by': None,
                'updated_by_name': '',
                'created_at': None,
                'updated_at': None,
            }

        return success_response(
            data={
                'config': config_data,
                'transport_status': _build_smtp_transport_status(cfg),
            },
            message='SMTP configuration loaded successfully',
        )

    def put(self, request):
        cfg = SMTPConfiguration.objects.order_by('-updated_at', '-id').first()
        parsed, err = _parse_and_validate_smtp_payload(request.data, existing_cfg=cfg, require_host=False)
        if err:
            return error_response(err, status_code=status.HTTP_400_BAD_REQUEST)

        conn_changed = cfg is None or any([
            cfg.smtp_host != parsed['smtp_host'],
            cfg.smtp_port != parsed['smtp_port'],
            cfg.encryption != parsed['encryption'],
            cfg.username != parsed['username'],
            parsed['password_changed'],
        ])

        if cfg is None:
            cfg = SMTPConfiguration()

        cfg.name = parsed['name']
        cfg.is_active = parsed['is_active']
        cfg.smtp_host = parsed['smtp_host']
        cfg.smtp_port = parsed['smtp_port']
        cfg.encryption = parsed['encryption']
        cfg.use_tls = parsed['use_tls']
        cfg.use_ssl = parsed['use_ssl']
        cfg.username = parsed['username']
        if parsed['password_changed']:
            cfg.set_password(parsed['password'])
        cfg.from_email = parsed['from_email']
        cfg.from_name = parsed['from_name']
        cfg.reply_to_email = parsed['reply_to_email']
        cfg.timeout_seconds = parsed['timeout_seconds']
        cfg.updated_by = request.user
        if conn_changed:
            cfg.last_test_status = SMTPConfiguration.TEST_UNTESTED
            cfg.last_test_error = ''
        cfg.save()

        # Keep a single active configuration row cleanly
        if cfg.is_active:
            SMTPConfiguration.objects.exclude(id=cfg.id).filter(is_active=True).update(is_active=False)

        log_schedule_audit(
            None,
            request.user,
            'SMTP_CONFIG_UPDATED',
            {
                'smtp_host': cfg.smtp_host,
                'smtp_port': cfg.smtp_port,
                'encryption': cfg.encryption,
                'is_active': cfg.is_active,
                'from_email': cfg.from_email,
            },
            ip_address=_client_ip(request),
        )

        return success_response(
            data={
                'config': SMTPConfigurationSerializer(cfg).data,
                'transport_status': _build_smtp_transport_status(cfg),
            },
            message='SMTP configuration saved successfully',
        )


class SMTPConfigurationTestView(APIView):
    permission_classes = [SMTPConfigPermission]

    def post(self, request):
        cfg = SMTPConfiguration.objects.order_by('-updated_at', '-id').first()
        parsed, err = _parse_and_validate_smtp_payload(request.data, existing_cfg=cfg, require_host=True)
        if err:
            return error_response(err, status_code=status.HTTP_400_BAD_REQUEST)

        test_email = str(request.data.get('test_email') or '').strip()
        if test_email:
            try:
                validate_email(test_email)
            except DjangoValidationError:
                return error_response(f"Invalid test recipient email '{test_email}'.", status_code=status.HTTP_400_BAD_REQUEST)

        try:
            result = EmailDeliveryService.test_smtp_configuration(
                smtp_host=parsed['smtp_host'],
                smtp_port=parsed['smtp_port'],
                use_tls=parsed['use_tls'],
                use_ssl=parsed['use_ssl'],
                username=parsed['username'],
                password=parsed['password'],
                from_email=parsed['from_email'],
                from_name=parsed['from_name'],
                reply_to_email=parsed['reply_to_email'],
                timeout_seconds=parsed['timeout_seconds'],
                test_email=test_email,
            )
        except Exception as exc:
            err_msg = str(exc) or type(exc).__name__
            if cfg:
                cfg.last_tested_at = timezone.now()
                cfg.last_test_status = SMTPConfiguration.TEST_FAILED
                cfg.last_test_error = err_msg[:1000]
                cfg.save(update_fields=['last_tested_at', 'last_test_status', 'last_test_error', 'updated_at'])
            log_schedule_audit(
                None,
                request.user,
                'SMTP_CONFIG_TESTED',
                {'status': 'FAILED', 'error': err_msg[:500], 'smtp_host': parsed['smtp_host'], 'smtp_port': parsed['smtp_port']},
                ip_address=_client_ip(request),
            )
            return error_response(
                f"SMTP test failed: {err_msg}",
                errors={'detail': err_msg},
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        if cfg:
            cfg.last_tested_at = timezone.now()
            cfg.last_test_status = SMTPConfiguration.TEST_SUCCESS
            cfg.last_test_error = ''
            cfg.save(update_fields=['last_tested_at', 'last_test_status', 'last_test_error', 'updated_at'])

        log_schedule_audit(
            None,
            request.user,
            'SMTP_CONFIG_TESTED',
            {
                'status': 'SUCCESS',
                'smtp_host': parsed['smtp_host'],
                'smtp_port': parsed['smtp_port'],
                'test_email': test_email,
            },
            ip_address=_client_ip(request),
        )

        return success_response(
            data={
                'test_result': result,
                'config': SMTPConfigurationSerializer(cfg).data if cfg else None,
                'transport_status': _build_smtp_transport_status(cfg),
            },
            message=result['message'],
        )
