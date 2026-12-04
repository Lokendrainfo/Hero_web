from datetime import date, datetime, time
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.core import mail
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from apps.authentication.models import User
from apps.breakdown.models import BreakdownReport
from apps.expenses.models import Expense, ExpenseCategory
from apps.fuel.models import FuelLog
from apps.machines.models import Machine
from apps.report_scheduler.models import (
    EmailDeliveryAttachment,
    EmailDeliveryHistory,
    EmailSchedule,
    ReportRegistry,
    ReportScheduleAuditLog,
)
from apps.report_scheduler.services.schedule_service import compute_next_run_at
from apps.roles.models import Permission, Role, RolePermission, UserRole
from apps.vendors.models import Vendor


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class TestReportEmailSchedulerModule(APITestCase):
    def setUp(self):
        self.vendor_a = Vendor.objects.create(name='Scheduler Vendor A', code='SVA', vendor_code='SVA')
        self.vendor_b = Vendor.objects.create(name='Scheduler Vendor B', code='SVB', vendor_code='SVB')

        self.admin = User.objects.create_user(
            username='sched_admin',
            email='admin@hero.local',
            password='Password@123',
            role='ADMIN',
            is_staff=True,
            is_superuser=True,
        )
        self.limited_user = User.objects.create_user(
            username='sched_viewer',
            email='viewer@hero.local',
            password='Password@123',
            role='VIEWER',
        )
        self.vendor_user = User.objects.create_user(
            username='sched_vendor_a',
            email='vendora@hero.local',
            password='Password@123',
            role='VENDOR_ADMIN',
            vendor=self.vendor_a,
        )
        perm_rep, _ = Permission.objects.get_or_create(code='reports.view', defaults={'name': 'View Reports', 'category': 'Reports'})
        perm_mach, _ = Permission.objects.get_or_create(code='machines.view', defaults={'name': 'View Machines', 'category': 'Machines'})
        role_v, _ = Role.objects.get_or_create(name='Vendor Report Role', defaults={'code': 'VENDOR_ADMIN', 'data_scope': 'OWN_VENDOR'})
        RolePermission.objects.get_or_create(role=role_v, permission=perm_rep)
        RolePermission.objects.get_or_create(role=role_v, permission=perm_mach)
        UserRole.objects.get_or_create(user=self.vendor_user, role=role_v)

        self.m1 = Machine.objects.create(
            name='A600 Alpha',
            code='MAC-901',
            machine_chassis_no='600202609901',
            vendor=self.vendor_a,
            status='RUNNING',
        )
        self.cat_fuel, _ = ExpenseCategory.objects.get_or_create(code='DIESEL', defaults={'name': 'Diesel Expense'})
        Expense.objects.create(
            expense_id='EXP-901',
            vendor=self.vendor_a,
            machine=self.m1,
            category='DIESEL',
            category_ref=self.cat_fuel,
            title='Site Diesel',
            expense_date=date(2026, 11, 29),
            total_amount='4500.00',
            amount='4500.00',
            status='APPROVED',
        )
        FuelLog.objects.create(machine=self.m1, liters='120.00', cost='10800.00', fuel_date=date(2026, 11, 29))
        BreakdownReport.objects.create(machine=self.m1, reported_by=self.admin, severity='HIGH', issue_description='Hose leak')

        self.admin_client = APIClient()
        self.admin_client.force_authenticate(user=self.admin)

    def test_registry_rbac_and_dynamic_registration(self):
        # Unauthenticated rejected
        anon = APIClient()
        self.assertIn(anon.get('/api/v1/report-scheduler/registry/').status_code, (401, 403))

        # Limited user without permissions gets 403
        viewer_client = APIClient()
        viewer_client.force_authenticate(user=self.limited_user)
        self.assertEqual(viewer_client.get('/api/v1/report-scheduler/registry/').status_code, 403)

        # Admin gets grouped reports across categories without hardcoded UI
        res = self.admin_client.get('/api/v1/report-scheduler/registry/')
        self.assertEqual(res.status_code, 200)
        data = res.json()['data']
        report_ids = {r['report_id'] for r in data['reports']}
        self.assertIn('execution_hdd_shots', report_ids)
        self.assertIn('finance_expenses', report_ids)
        self.assertIn('inventory_stock', report_ids)

        # Registering a new report dynamically in DB makes it immediately available
        ReportRegistry.objects.create(
            report_id='custom_telemetry_audit',
            name='Custom Telemetry Audit',
            category='OTHER',
            generator_path='apps.report_scheduler.services.generation_service.generate_operations_machines',
            supported_formats=['CSV', 'PDF'],
            available_filters=[],
            date_range_options=['TODAY'],
            required_permission='reports.view',
        )
        res2 = self.admin_client.get('/api/v1/report-scheduler/registry/')
        self.assertIn('custom_telemetry_audit', {r['report_id'] for r in res2.json()['data']['reports']})

    def test_frequency_calculations_including_month_end_and_asia_kolkata(self):
        ist = ZoneInfo('Asia/Kolkata')
        # Monthly day 31 in Feb 2026 -> clamps cleanly to Feb 28
        sched = EmailSchedule(
            name='Month End Schedule',
            email_subject='Month End',
            frequency_type='MONTHLY',
            frequency_config={'day_of_month': 31},
            start_date=date(2026, 2, 1),
            execution_time=time(9, 30),
            timezone='Asia/Kolkata',
            status='ACTIVE',
        )
        nxt = compute_next_run_at(sched, after_dt=datetime(2026, 2, 10, 8, 0, tzinfo=ist))
        self.assertEqual(nxt.astimezone(ist).date(), date(2026, 2, 28))

        # Weekly Mon + Wed
        sched_w = EmailSchedule(
            name='Weekly Schedule',
            email_subject='Weekly',
            frequency_type='WEEKLY',
            frequency_config={'weekdays': ['WEDNESDAY', 'MONDAY']},
            start_date=date(2026, 11, 30),  # Monday
            execution_time=time(10, 0),
            timezone='Asia/Kolkata',
            status='ACTIVE',
        )
        nxt_w = compute_next_run_at(sched_w, after_dt=datetime(2026, 11, 30, 11, 0, tzinfo=ist))
        self.assertEqual(nxt_w.astimezone(ist).date(), date(2026, 12, 2))  # Wednesday

        # Custom every 2 weeks
        sched_c = EmailSchedule(
            name='Custom 2 Weeks',
            email_subject='Biweekly',
            frequency_type='CUSTOM',
            frequency_config={'interval': 2, 'unit': 'WEEKS'},
            start_date=date(2026, 11, 1),
            execution_time=time(7, 0),
            timezone='Asia/Kolkata',
            status='ACTIVE',
        )
        nxt_c = compute_next_run_at(sched_c, after_dt=datetime(2026, 11, 1, 8, 0, tzinfo=ist))
        self.assertEqual(nxt_c.astimezone(ist).date(), date(2026, 11, 15))

    def test_recipient_allows_active_users_without_reports_view_and_enforces_vendor_isolation(self):
        # 1. Active HERO user WITHOUT 'reports.view' or 'expenses.view' (e.g. VIEWER) + external email
        #    MUST be allowed when scheduled by an authorized Admin, and must NOT gain reports.view
        ok_res = self.admin_client.post(
            '/api/v1/report-scheduler/schedules/',
            {
                'name': 'Viewer & External Recipient Test',
                'email_subject': 'Execution & Finance Pack',
                'frequency_type': 'DAILY',
                'start_date': '2026-11-30',
                'execution_time': '08:00',
                'status': 'ACTIVE',
                'reports': [
                    {
                        'report_id': 'execution_hdd_shots',
                        'export_format': 'XLSX',
                        'date_range_preset': 'LAST_7_DAYS',
                    },
                    {
                        'report_id': 'finance_expenses',
                        'export_format': 'CSV',
                        'date_range_preset': 'LAST_7_DAYS',
                    },
                ],
                'recipients': [
                    {'recipient_type': 'TO', 'user_id': self.limited_user.id},
                    {'recipient_type': 'CC', 'email': 'someone@example.com', 'full_name': 'External Stakeholder'},
                    {'recipient_type': 'BCC', 'email': 'audit@example.com'},
                ],
            },
            format='json',
        )
        self.assertEqual(ok_res.status_code, 201, ok_res.content)
        sched_id = ok_res.json()['data']['id']

        send_res = self.admin_client.post(f'/api/v1/report-scheduler/schedules/{sched_id}/send-now/?sync=true', {}, format='json')
        self.assertEqual(send_res.status_code, 200, send_res.content)
        self.assertEqual(send_res.json()['data']['status'], 'SENT')
        self.assertEqual(send_res.json()['data']['failed_count'], 0)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('viewer@hero.local', mail.outbox[0].to)
        self.assertIn('someone@example.com', mail.outbox[0].cc)
        self.assertIn('audit@example.com', mail.outbox[0].bcc)

        # Limited recipient did NOT acquire reports.view permission or interactive scheduler access
        self.assertNotIn('reports.view', self.limited_user.get_permission_codes())
        viewer_client = APIClient()
        viewer_client.force_authenticate(user=self.limited_user)
        self.assertEqual(viewer_client.get('/api/v1/report-scheduler/registry/').status_code, 403)

        # 2. Inactive HERO user and invalid external emails are still rejected (400)
        inactive_user = User.objects.create_user(
            username='inactive_u',
            email='inactive@hero.local',
            password='Password@123',
            role='VIEWER',
            is_active=False,
        )
        bad_user_res = self.admin_client.post(
            '/api/v1/report-scheduler/schedules/',
            {
                'name': 'Inactive Recipient Test',
                'email_subject': 'Test',
                'frequency_type': 'DAILY',
                'start_date': '2026-11-30',
                'execution_time': '08:00',
                'status': 'ACTIVE',
                'reports': [{'report_id': 'execution_hdd_shots', 'export_format': 'XLSX', 'date_range_preset': 'TODAY'}],
                'recipients': [{'recipient_type': 'TO', 'user_id': inactive_user.id}],
            },
            format='json',
        )
        self.assertEqual(bad_user_res.status_code, 400)

        bad_email_res = self.admin_client.post(
            '/api/v1/report-scheduler/schedules/',
            {
                'name': 'Bad Email Test',
                'email_subject': 'Test',
                'frequency_type': 'DAILY',
                'start_date': '2026-11-30',
                'execution_time': '08:00',
                'status': 'ACTIVE',
                'reports': [{'report_id': 'execution_hdd_shots', 'export_format': 'XLSX', 'date_range_preset': 'TODAY'}],
                'recipients': [{'recipient_type': 'TO', 'email': 'not-an-email'}],
            },
            format='json',
        )
        self.assertEqual(bad_email_res.status_code, 400)

        # 3. Vendor A user targeting Vendor B machines is still blocked (403) to preserve data scope isolation
        res2 = self.admin_client.post(
            '/api/v1/report-scheduler/schedules/',
            {
                'name': 'Cross Vendor Fleet Test',
                'email_subject': 'Fleet',
                'frequency_type': 'DAILY',
                'start_date': '2026-11-30',
                'execution_time': '08:00',
                'status': 'ACTIVE',
                'reports': [
                    {
                        'report_id': 'operations_machines',
                        'export_format': 'CSV',
                        'filter_config': {'vendor_id': str(self.vendor_b.id)},
                        'date_range_preset': 'ALL_TIME',
                    }
                ],
                'recipients': [
                    {'recipient_type': 'TO', 'user_id': self.vendor_user.id},
                ],
            },
            format='json',
        )
        self.assertEqual(res2.status_code, 403)

    def test_end_to_end_wizard_send_now_preview_test_cron_dedup_retry_and_download(self):
        # 1. Create Draft first, then activate with multiple reports (different formats & independent filters)
        draft_res = self.admin_client.post(
            '/api/v1/report-scheduler/schedules/',
            {
                'name': 'Daily Operations & Finance Pack',
                'description': 'Automated morning briefing',
                'email_subject': 'HERO Daily Briefing',
                'email_message': 'Attached are today\'s reports.',
                'frequency_type': 'DAILY',
                'frequency_config': {'interval': 1},
                'start_date': '2026-11-30',
                'execution_time': '08:30',
                'timezone': 'Asia/Kolkata',
                'status': 'DRAFT',
                'reports': [],
                'recipients': [],
            },
            format='json',
        )
        self.assertEqual(draft_res.status_code, 201, draft_res.json())
        sched_id = draft_res.json()['data']['id']

        # 2. Preview API works before activation
        prev_res = self.admin_client.post(
            '/api/v1/report-scheduler/schedules/preview/',
            {
                'name': 'Daily Operations & Finance Pack',
                'email_subject': 'HERO Daily Briefing',
                'email_message': 'Attached are today reports.',
                'frequency_type': 'DAILY',
                'start_date': '2026-11-30',
                'execution_time': '08:30',
                'reports': [
                    {'report_id': 'finance_expenses', 'export_format': 'PDF', 'date_range_preset': 'LAST_7_DAYS'},
                    {'report_id': 'operations_fuel', 'export_format': 'CSV', 'date_range_preset': 'LAST_7_DAYS'},
                ],
            },
            format='json',
        )
        self.assertEqual(prev_res.status_code, 200)
        self.assertIn('HERO Portal Automated Reports', prev_res.json()['data']['html_body'])

        # 3. Update & Activate schedule with To + CC + external BCC + multiple reports/formats
        upd_res = self.admin_client.put(
            f'/api/v1/report-scheduler/schedules/{sched_id}/',
            {
                'status': 'ACTIVE',
                'reports': [
                    {
                        'report_id': 'finance_expenses',
                        'export_format': 'PDF',
                        'filter_config': {'vendor_id': str(self.vendor_a.id)},
                        'date_range_preset': 'CUSTOM',
                        'custom_start_date': '2026-11-01',
                        'custom_end_date': '2026-11-30',
                    },
                    {
                        'report_id': 'operations_fuel',
                        'export_format': 'CSV',
                        'filter_config': {'machine_id': str(self.m1.id)},
                        'date_range_preset': 'LAST_7_DAYS',
                    },
                    {
                        'report_id': 'operations_machines',
                        'export_format': 'XLSX',
                        'filter_config': {'status': 'RUNNING'},
                        'date_range_preset': 'ALL_TIME',
                    },
                ],
                'recipients': [
                    {'recipient_type': 'TO', 'user_id': self.admin.id},
                    {'recipient_type': 'CC', 'email': 'ops-lead@external.example', 'full_name': 'Ops Lead'},
                    {'recipient_type': 'BCC', 'email': 'audit@external.example', 'full_name': 'Audit Copy'},
                ],
            },
            format='json',
        )
        self.assertEqual(upd_res.status_code, 200, upd_res.json())
        self.assertEqual(upd_res.json()['data']['status'], 'ACTIVE')

        # 4. Send Test Email
        test_res = self.admin_client.post(
            f'/api/v1/report-scheduler/schedules/{sched_id}/send-test/',
            {'test_email': 'tester@hero.local'},
            format='json',
        )
        self.assertEqual(test_res.status_code, 200, test_res.json())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('[TEST]', mail.outbox[0].subject)
        self.assertEqual(len(mail.outbox[0].attachments), 3)

        # 5. Send Now (sync=true) -> delivers all 3 reports cleanly & logs history per (report x recipient)
        mail.outbox.clear()
        send_res = self.admin_client.post(
            f'/api/v1/report-scheduler/schedules/{sched_id}/send-now/?sync=true',
            {},
            format='json',
        )
        self.assertEqual(send_res.status_code, 200, send_res.json())
        self.assertEqual(send_res.json()['data']['sent_count'], 9)  # 3 reports x 3 recipients
        self.assertEqual(len(mail.outbox), 1)
        att_names = [a[0] for a in mail.outbox[0].attachments]
        self.assertTrue(any(n.endswith('.pdf') for n in att_names))
        self.assertTrue(any(n.endswith('.csv') for n in att_names))
        self.assertTrue(any(n.endswith('.xlsx') for n in att_names))

        # 6. Automated due execution + duplicate scheduled slot protection
        mail.outbox.clear()
        sched_obj = EmailSchedule.objects.get(id=sched_id)
        due_time = timezone.now() - timezone.timedelta(minutes=5)
        sched_obj.next_run_at = due_time
        sched_obj.save(update_fields=['next_run_at'])
        call_command('run_due_report_schedules')
        self.assertEqual(len(mail.outbox), 1)

        # Force same slot timestamp again -> duplicate protection skips re-sending!
        sched_obj.next_run_at = due_time
        sched_obj.save(update_fields=['next_run_at'])
        from apps.report_scheduler.services.execution_service import ScheduleExecutionService
        res_dup = ScheduleExecutionService.run_due_schedules()
        self.assertEqual(res_dup[0]['status'], 'SKIPPED_DUPLICATE_SLOT')
        self.assertEqual(len(mail.outbox), 1)

        # 7. Pause / Resume / Duplicate lifecycle
        self.assertEqual(self.admin_client.post(f'/api/v1/report-scheduler/schedules/{sched_id}/pause/').json()['data']['status'], 'PAUSED')
        self.assertEqual(self.admin_client.post(f'/api/v1/report-scheduler/schedules/{sched_id}/resume/').json()['data']['status'], 'ACTIVE')
        dup_res = self.admin_client.post(f'/api/v1/report-scheduler/schedules/{sched_id}/duplicate/')
        self.assertEqual(dup_res.status_code, 201)
        self.assertEqual(dup_res.json()['data']['status'], 'DRAFT')

        # 8. Delivery History, Retry Failed Email & Authenticated Attachment Download
        hist_res = self.admin_client.get(f'/api/v1/report-scheduler/history/?schedule_id={sched_id}')
        self.assertEqual(hist_res.status_code, 200)
        results = hist_res.json()['data']['results']
        self.assertGreaterEqual(len(results), 9)
        att_token = results[0]['attachments'][0]['download_token']

        # Anonymous download blocked (401/403)
        self.assertIn(APIClient().get(f'/api/v1/report-scheduler/attachments/{att_token}/download/').status_code, (401, 403))
        # Authenticated download succeeds (200 + Content-Disposition)
        dl_res = self.admin_client.get(f'/api/v1/report-scheduler/attachments/{att_token}/download/')
        self.assertEqual(dl_res.status_code, 200)
        self.assertIn('attachment;', dl_res['Content-Disposition'])

        # Simulate failed delivery -> Retry Failed Email succeeds
        first_log = EmailDeliveryHistory.objects.filter(schedule_id=sched_id).first()
        first_log.delivery_status = EmailDeliveryHistory.STATUS_FAILED
        first_log.error_message = 'Temporary SMTP timeout'
        first_log.save()
        retry_res = self.admin_client.post(f'/api/v1/report-scheduler/history/{first_log.id}/retry/')
        self.assertEqual(retry_res.status_code, 200)
        self.assertEqual(retry_res.json()['data']['delivery_status'], 'SENT')
        self.assertEqual(retry_res.json()['data']['retry_count'], 1)

        # Audit logs recorded
        self.assertTrue(ReportScheduleAuditLog.objects.filter(schedule_id=sched_id, action='RETRY').exists())

    def test_smtp_configuration_crud_encryption_permissions_and_test(self):
        from apps.report_scheduler.models import SMTPConfiguration
        from apps.report_scheduler.services.email_service import EmailDeliveryService

        # Non-admin / vendor without settings.manage cannot read or update SMTP settings
        vendor_client = APIClient()
        vendor_client.force_authenticate(user=self.vendor_user)
        viewer_client = APIClient()
        viewer_client.force_authenticate(user=self.limited_user)
        self.assertEqual(vendor_client.get('/api/v1/report-scheduler/smtp-config/').status_code, 403)
        self.assertEqual(viewer_client.put('/api/v1/report-scheduler/smtp-config/', {}, format='json').status_code, 403)

        # Admin GET returns defaults cleanly
        get_init = self.admin_client.get('/api/v1/report-scheduler/smtp-config/')
        self.assertEqual(get_init.status_code, 200)
        self.assertFalse(get_init.json()['data']['config']['is_active'])

        # Validation rejects invalid port / missing host when enabled
        bad_port = self.admin_client.put(
            '/api/v1/report-scheduler/smtp-config/',
            {'is_active': True, 'smtp_host': 'smtp.gmail.com', 'smtp_port': 70000, 'encryption': 'TLS', 'from_email': 'alerts@hero.local'},
            format='json',
        )
        self.assertEqual(bad_port.status_code, 400)

        missing_host = self.admin_client.put(
            '/api/v1/report-scheduler/smtp-config/',
            {'is_active': True, 'smtp_host': '', 'smtp_port': 587, 'encryption': 'TLS', 'from_email': 'alerts@hero.local'},
            format='json',
        )
        self.assertEqual(missing_host.status_code, 400)

        # Admin saves valid SMTP config -> password stored encrypted, response masks it
        save_res = self.admin_client.put(
            '/api/v1/report-scheduler/smtp-config/',
            {
                'name': 'Primary Corporate SMTP',
                'is_active': True,
                'smtp_host': 'smtp.gmail.com',
                'smtp_port': 587,
                'encryption': 'TLS',
                'username': 'reports@hero.pramaanu.co.in',
                'password': 'SuperSecretAppPassword!123',
                'from_email': 'reports@hero.pramaanu.co.in',
                'from_name': 'HERO Automated Reports',
                'reply_to_email': 'support@hero.pramaanu.co.in',
                'timeout_seconds': 20,
            },
            format='json',
        )
        self.assertEqual(save_res.status_code, 200, save_res.content)
        cfg_json = save_res.json()['data']['config']
        self.assertTrue(cfg_json['is_active'])
        self.assertTrue(cfg_json['has_password'])
        self.assertEqual(cfg_json['password_masked'], '••••••••')
        self.assertNotIn('SuperSecretAppPassword!123', save_res.content.decode('utf-8'))

        db_cfg = SMTPConfiguration.objects.first()
        self.assertIsNotNone(db_cfg)
        self.assertTrue(db_cfg.password.startswith('enc::'))
        self.assertEqual(db_cfg.get_password(), 'SuperSecretAppPassword!123')
        self.assertTrue(db_cfg.use_tls)
        self.assertFalse(db_cfg.use_ssl)

        # Re-saving without password preserves encrypted password
        resave = self.admin_client.put(
            '/api/v1/report-scheduler/smtp-config/',
            {
                'is_active': True,
                'smtp_host': 'smtp.gmail.com',
                'smtp_port': 465,
                'encryption': 'SSL',
                'username': 'reports@hero.pramaanu.co.in',
                'password': '',
                'from_email': 'reports@hero.pramaanu.co.in',
                'from_name': 'HERO Automated Reports',
            },
            format='json',
        )
        self.assertEqual(resave.status_code, 200)
        db_cfg.refresh_from_db()
        self.assertEqual(db_cfg.get_password(), 'SuperSecretAppPassword!123')
        self.assertTrue(db_cfg.use_ssl)
        self.assertFalse(db_cfg.use_tls)

        # Resolve transport from DB SMTP settings cleanly
        with patch('apps.report_scheduler.services.email_service.get_connection') as mock_get_conn:
            conn, sender, reply_to, src = EmailDeliveryService.resolve_mail_transport(force_db_smtp=True)
            self.assertEqual(src, 'DATABASE')
            self.assertEqual(sender, 'HERO Automated Reports <reports@hero.pramaanu.co.in>')
            self.assertEqual(reply_to, ['support@hero.pramaanu.co.in'])
            mock_get_conn.assert_called_once()

        # Test connection + test email delivery endpoint (success & failure)
        class _FakeSmtpConn:
            def open(self):
                return True
            def send_messages(self, msgs):
                return len(msgs)
            def close(self):
                return None

        with patch('apps.report_scheduler.services.email_service.get_connection', return_value=_FakeSmtpConn()):
            test_ok = self.admin_client.post(
                '/api/v1/report-scheduler/smtp-config/test/',
                {'test_email': 'admin@hero.local'},
                format='json',
            )
        self.assertEqual(test_ok.status_code, 200, test_ok.content)
        self.assertTrue(test_ok.json()['data']['test_result']['email_sent'])
        db_cfg.refresh_from_db()
        self.assertEqual(db_cfg.last_test_status, SMTPConfiguration.TEST_SUCCESS)

        class _FailSmtpConn:
            def open(self):
                raise RuntimeError('535 Authentication credentials invalid')
            def close(self):
                return None

        with patch('apps.report_scheduler.services.email_service.get_connection', return_value=_FailSmtpConn()):
            test_fail = self.admin_client.post(
                '/api/v1/report-scheduler/smtp-config/test/',
                {'test_email': 'admin@hero.local'},
                format='json',
            )
        self.assertEqual(test_fail.status_code, 400)
        db_cfg.refresh_from_db()
        self.assertEqual(db_cfg.last_test_status, SMTPConfiguration.TEST_FAILED)
        self.assertIn('535', db_cfg.last_test_error)
        self.assertTrue(ReportScheduleAuditLog.objects.filter(action='SMTP_CONFIG_UPDATED').exists())
        self.assertTrue(ReportScheduleAuditLog.objects.filter(action='SMTP_CONFIG_TESTED').exists())
