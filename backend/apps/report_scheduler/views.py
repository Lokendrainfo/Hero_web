import os
from collections import defaultdict
from zoneinfo import ZoneInfo

from django.conf import settings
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
)
from apps.report_scheduler.serializers import (
    EmailDeliveryHistorySerializer,
    EmailScheduleSerializer,
    ReportRegistrySerializer,
    ReportScheduleAuditLogSerializer,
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
