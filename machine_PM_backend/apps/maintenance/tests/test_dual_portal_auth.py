import json
import time
from types import SimpleNamespace
from unittest.mock import patch

import jwt
import pytest
from django.test import override_settings
from rest_framework.test import APIClient

from apps.hero_integration.models import HeroAPIKey, HeroUser, HeroUserRole, HeroVendorAssignment
from apps.maintenance.models import (
    MaintenanceChecklistMaster,
    MaintenanceSubmission,
)
from .conftest import make_test_image


TEST_ILANCE_SECRET = 'ilance-test-hs384-secret-key-for-unit-tests-2026-secure-64-bytes-len'


def _make_ilance_jwt(payload: dict, secret: str = TEST_ILANCE_SECRET, algorithm: str = 'HS384') -> str:
    return jwt.encode(payload, secret, algorithm=algorithm)


def _daily_payload_for_items(machine_id, items, extra=None, seed_offset=0):
    responses = [
        {'checklist_item_id': it.id, 'status': 'COMPLETED', 'remarks': 'All OK'}
        for it in items
    ]
    data = {
        'machine_id': str(machine_id),
        'frequency': 'DAILY',
        'hour_meter_reading': '310.5',
        'capture_source': 'CAMERA',
        'responses': json.dumps(responses),
    }
    for idx, it in enumerate(items):
        r = (seed_offset * 37 + idx * 17) % 255
        g = (seed_offset * 53 + idx * 29) % 255
        b = (seed_offset * 71 + idx * 43) % 255
        data[f'photo_{it.id}'] = make_test_image(color=(r, g, b), filename=f'p_{seed_offset}_{idx}.png')
    if extra:
        data.update(extra)
    return data


@pytest.mark.django_db(databases=['default', 'hero'])
class TestDualPortalMachineMaintenanceAuth:
    def _daily_items(self):
        return list(
            MaintenanceChecklistMaster.objects.filter(
                is_active=True,
                is_archived=False,
                frequency_mappings__frequency__code='DAILY',
                frequency_mappings__is_active=True,
            )
            .order_by('id')
            .distinct()
        )

    def test_valid_hero_operator_and_operator_assignment_preserved(self, seeded_masters, users, machines, make_auth_client):
        m1, m2 = machines
        items = self._daily_items()
        assert len(items) > 0

        op_client = make_auth_client(users['operator'])
        res = op_client.post(
            '/api/v1/machine-maintenance/data',
            _daily_payload_for_items(m1.id, items, seed_offset=1),
            format='multipart',
        )
        assert res.status_code == 201, res.content
        body = res.json()['data']
        assert body['user_id'] == users['operator'].id
        assert body['user_source'] == 'HERO'
        assert body['authenticated_username'] == 'op_alpha'

        sub = MaintenanceSubmission.objects.get(id=body['submission_id'])
        assert sub.submitted_by_id == users['operator'].id
        assert sub.submitted_by_user_id == str(users['operator'].id)
        assert sub.submitted_by_source == 'HERO'
        assert sub.submitted_by_username == 'op_alpha'
        assert sub.submitted_at is not None

        # HERO operator assignment validation remains enforced: op_alpha cannot submit for Vendor Beta machine m2
        denied = op_client.post(
            '/api/v1/machine-maintenance/data',
            _daily_payload_for_items(m2.id, items, seed_offset=2),
            format='multipart',
        )
        assert denied.status_code == 403

    @override_settings(ILANCE_JWT_SECRET=TEST_ILANCE_SECRET)
    def test_valid_ilance_user_submits_via_jwt_and_apikey_without_hero_account(
        self, seeded_masters, vendors, machines
    ):
        m1, m2 = machines
        v1, _ = vendors
        items = self._daily_items()
        ilance_uid = '69ef99865983e6e230cde227'
        now_ts = int(time.time())

        # Verify no duplicate HeroUser exists or is created
        assert not HeroUser.objects.filter(external_user_id=ilance_uid).exists()
        hero_user_count_before = HeroUser.objects.count()

        ilance_token = _make_ilance_jwt(
            {
                'sub': ilance_uid,
                'entId': '69fe4930b71e67f9e629760f',
                'pv': 5,
                'role': 'OPERATOR',
                'designation': 'Vendor Operator',
                'username': 'ilance_vijay',
                'name': 'Vijay iLance',
                'vendor_external_ids': [v1.external_vendor_id],
                'active': True,
                'iat': now_ts,
                'exp': now_ts + 3600,
            }
        )
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f'Bearer {ilance_token}')

        # Check eligibility works
        chk = client.get(f'/api/v1/machine-maintenance/check?machine_id={m1.id}&frequency=DAILY')
        assert chk.status_code == 200, chk.content
        chk_data = chk.json()['data']
        assert chk_data['eligible'] is True
        assert chk_data['user']['id'] == ilance_uid
        assert chk_data['user']['user_source'] == 'ILANCE'

        # Submit maintenance data via iLance Bearer JWT (note: user_id omitted -> derived from JWT)
        res = client.post(
            '/api/v1/machine-maintenance/data',
            _daily_payload_for_items(m1.id, items, seed_offset=3),
            format='multipart',
        )
        assert res.status_code == 201, res.content
        body = res.json()['data']
        assert body['user_id'] == ilance_uid
        assert body['user_source'] == 'ILANCE'
        assert body['authenticated_username'] == 'ilance_vijay'
        assert body['submitted_by_name'] == 'Vijay iLance'
        assert HeroUser.objects.count() == hero_user_count_before

        sub = MaintenanceSubmission.objects.get(id=body['submission_id'])
        assert sub.submitted_by_id is None
        assert sub.submitted_by_user_id == ilance_uid
        assert sub.submitted_by_source == 'ILANCE'
        assert sub.submitted_by_username == 'ilance_vijay'
        assert sub.submission_metadata['authenticated_identity']['user_source'] == 'ILANCE'

        # Also test X-API-Key authentication with explicit user_id + user_source='ILANCE'
        admin_user = HeroUser.objects.create(
            username='pm_service_admin',
            role='ADMIN',
            is_superuser=True,
            is_active=True,
        )
        api_key = HeroAPIKey.objects.create(
            user=admin_user,
            name='Dual Portal Service Key',
            key='hero_live_dual_portal_service_key_001',
            prefix='hero_live_',
            is_active=True,
        )
        api_client = APIClient()
        api_client.credentials(HTTP_X_API_KEY=api_key.key)

        mocked_ilance_profile = {
            'id': '6b0d1e0956ace430d779b3d9',
            'empId': 'IL-OP-002',
            'name': 'Arjun iLance',
            'designation': 'Vendor Operator',
            'roleKey': 'OPERATOR',
            'active': True,
        }
        with patch(
            'apps.hero_integration.ilance_service.ILanceService._get_service_token',
            return_value='svc_tok',
        ), patch(
            'apps.hero_integration.ilance_service.ILanceService._fetch_upstream_user',
            return_value=(200, mocked_ilance_profile),
        ):
            res2 = api_client.post(
                '/api/v1/machine-maintenance/data',
                _daily_payload_for_items(
                    m2.id,
                    items,
                    extra={'user_id': '6b0d1e0956ace430d779b3d9', 'user_source': 'ILANCE'},
                    seed_offset=4,
                ),
                format='multipart',
            )
        assert res2.status_code == 201, res2.content
        body2 = res2.json()['data']
        assert body2['user_id'] == '6b0d1e0956ace430d779b3d9'
        assert body2['user_source'] == 'ILANCE'
        assert body2['authenticated_username'] == 'IL-OP-002'
        assert HeroUser.objects.count() == hero_user_count_before + 1  # Only admin_user created above

    @override_settings(ILANCE_JWT_SECRET=TEST_ILANCE_SECRET)
    def test_unauthorized_ilance_user_and_spoofing_rejected(self, seeded_masters, vendors, machines):
        m1, m2 = machines
        v1, _ = vendors
        items = self._daily_items()
        now_ts = int(time.time())

        # 1. Machine-restricted iLance user attempting an unassigned machine -> 403
        restricted_tok = _make_ilance_jwt(
            {
                'sub': '69ef00000000000000000001',
                'entId': '69fe4930b71e67f9e629760f',
                'role': 'SUPERVISOR',
                'username': 'ilance_restricted',
                'assigned_machines': [m2.id],
                'active': True,
                'iat': now_ts,
                'exp': now_ts + 3600,
            }
        )
        c_restricted = APIClient()
        c_restricted.credentials(HTTP_AUTHORIZATION=f'Bearer {restricted_tok}')
        r1 = c_restricted.post(
            '/api/v1/machine-maintenance/data',
            _daily_payload_for_items(m1.id, items, seed_offset=5),
            format='multipart',
        )
        assert r1.status_code == 403

        # 2. Vendor-scoped iLance operator assigned to v1 trying to submit for v2 machine m2 -> 403
        op_v1_tok = _make_ilance_jwt(
            {
                'sub': '69ef00000000000000000002',
                'entId': '69fe4930b71e67f9e629760f',
                'role': 'OPERATOR',
                'username': 'ilance_op_v1',
                'vendor_external_ids': [v1.external_vendor_id],
                'active': True,
                'iat': now_ts,
                'exp': now_ts + 3600,
            }
        )
        c_op1 = APIClient()
        c_op1.credentials(HTTP_AUTHORIZATION=f'Bearer {op_v1_tok}')
        r2 = c_op1.post(
            '/api/v1/machine-maintenance/data',
            _daily_payload_for_items(m2.id, items, seed_offset=6),
            format='multipart',
        )
        assert r2.status_code == 403

        # 3. Spoofing another user_id or user_source in body with Bearer token -> 403
        spoof_uid = c_op1.post(
            '/api/v1/machine-maintenance/data',
            _daily_payload_for_items(
                m1.id,
                items,
                extra={'user_id': 'different_ilance_id'},
                seed_offset=7,
            ),
            format='multipart',
        )
        assert spoof_uid.status_code == 403

        spoof_src = c_op1.post(
            '/api/v1/machine-maintenance/data',
            _daily_payload_for_items(
                m1.id,
                items,
                extra={'user_source': 'HERO'},
                seed_offset=8,
            ),
            format='multipart',
        )
        assert spoof_src.status_code == 403

        # 4. Inactive iLance user -> 401/403
        inactive_tok = _make_ilance_jwt(
            {
                'sub': '69ef00000000000000000003',
                'entId': '69fe4930b71e67f9e629760f',
                'role': 'OPERATOR',
                'username': 'ilance_inactive',
                'active': False,
                'iat': now_ts,
                'exp': now_ts + 3600,
            }
        )
        c_inact = APIClient()
        c_inact.credentials(HTTP_AUTHORIZATION=f'Bearer {inactive_tok}')
        r3 = c_inact.post(
            '/api/v1/machine-maintenance/data',
            _daily_payload_for_items(m1.id, items, seed_offset=9),
            format='multipart',
        )
        assert r3.status_code in (401, 403)

    @override_settings(ILANCE_JWT_SECRET=TEST_ILANCE_SECRET)
    def test_invalid_jwt_is_rejected(self, seeded_masters, machines):
        m1, _ = machines
        items = self._daily_items()
        now_ts = int(time.time())

        # Wrong secret
        forged_ilance = _make_ilance_jwt(
            {
                'sub': '69ef00000000000000000099',
                'entId': '69fe4930b71e67f9e629760f',
                'role': 'OPERATOR',
                'iat': now_ts,
                'exp': now_ts + 3600,
            },
            secret='wrong-secret-key-forged-token-123456-minimum-48-bytes-padded',
        )
        c1 = APIClient()
        c1.credentials(HTTP_AUTHORIZATION=f'Bearer {forged_ilance}')
        assert c1.post('/api/v1/machine-maintenance/data', _daily_payload_for_items(m1.id, items, seed_offset=10), format='multipart').status_code == 401

        # Expired iLance token
        expired_ilance = _make_ilance_jwt(
            {
                'sub': '69ef00000000000000000099',
                'entId': '69fe4930b71e67f9e629760f',
                'role': 'OPERATOR',
                'iat': now_ts - 7200,
                'exp': now_ts - 3600,
            }
        )
        c2 = APIClient()
        c2.credentials(HTTP_AUTHORIZATION=f'Bearer {expired_ilance}')
        assert c2.get(f'/api/v1/machine-maintenance/check?machine_id={m1.id}&frequency=DAILY').status_code == 401

        # Malformed token
        c3 = APIClient()
        c3.credentials(HTTP_AUTHORIZATION='Bearer not.a.valid.jwt')
        assert c3.get(f'/api/v1/machine-maintenance/check?machine_id={m1.id}&frequency=DAILY').status_code == 401

        # Upstream 401 verification when no local ILANCE_JWT_SECRET is set
        unsigned_like_token = _make_ilance_jwt(
            {
                'sub': '69ef99865983e6e230cde227',
                'entId': '69fe4930b71e67f9e629760f',
                'role': 'OPERATOR',
                'exp': now_ts + 3600,
            },
            secret='some-upstream-secret-key-at-least-48-bytes-long-for-hs384',
        )
        with override_settings(ILANCE_JWT_SECRET=''):
            with patch('apps.hero_integration.ilance_service.requests.get', return_value=SimpleNamespace(status_code=401)):
                c4 = APIClient()
                c4.credentials(HTTP_AUTHORIZATION=f'Bearer {unsigned_like_token}')
                assert c4.get(f'/api/v1/machine-maintenance/check?machine_id={m1.id}&frequency=DAILY').status_code == 401

    @override_settings(ILANCE_JWT_SECRET=TEST_ILANCE_SECRET)
    def test_user_id_collision_between_hero_and_ilance_stays_isolated(
        self, seeded_masters, vendors, roles, machines, make_auth_client
    ):
        v1, v2 = vendors
        m1, m2 = machines
        items = self._daily_items()
        colliding_id = 777

        # HERO user with PK = 777 (assigned to Vendor A / m1)
        hero_u = HeroUser.objects.create(
            id=colliding_id,
            username='hero_op_777',
            first_name='Hero',
            last_name='Colliding',
            role='OPERATOR',
            vendor=v1,
            is_active=True,
        )
        HeroUserRole.objects.create(user=hero_u, role=roles['OPERATOR'])
        HeroVendorAssignment.objects.create(user=hero_u, vendor=v1, is_active=True)

        # iLance user ALSO has ID = 777 (assigned to Vendor B / m2, different username)
        now_ts = int(time.time())
        ilance_tok = _make_ilance_jwt(
            {
                'sub': str(colliding_id),
                'entId': '69fe4930b71e67f9e629760f',
                'role': 'OPERATOR',
                'username': 'ilance_op_777',
                'name': 'iLance Colliding',
                'vendor_external_ids': [v2.external_vendor_id],
                'active': True,
                'iat': now_ts,
                'exp': now_ts + 3600,
            }
        )

        ilance_client = APIClient()
        ilance_client.credentials(HTTP_AUTHORIZATION=f'Bearer {ilance_tok}')
        hero_client = make_auth_client(hero_u)

        # iLance 777 submits for m2 (Vendor B) -> must record iLance identity, NOT HeroUser 777
        r_ilance = ilance_client.post(
            '/api/v1/machine-maintenance/data',
            _daily_payload_for_items(m2.id, items, seed_offset=11),
            format='multipart',
        )
        assert r_ilance.status_code == 201, r_ilance.content
        d_ilance = r_ilance.json()['data']
        assert str(d_ilance['user_id']) == str(colliding_id)
        assert d_ilance['user_source'] == 'ILANCE'
        assert d_ilance['authenticated_username'] == 'ilance_op_777'
        assert d_ilance['submitted_by_name'] == 'iLance Colliding'

        # HERO 777 submits for m1 (Vendor A) -> must record HERO identity
        r_hero = hero_client.post(
            '/api/v1/machine-maintenance/data',
            _daily_payload_for_items(m1.id, items, seed_offset=12),
            format='multipart',
        )
        assert r_hero.status_code == 201, r_hero.content
        d_hero = r_hero.json()['data']
        assert d_hero['user_id'] == colliding_id
        assert d_hero['user_source'] == 'HERO'
        assert d_hero['authenticated_username'] == 'hero_op_777'

        # iLance 777 cannot access Vendor A's photo uploaded by HERO 777 even though integer ID matches (777 == 777)
        hero_photo_id = d_hero['photos'][0]['photo_id']
        assert ilance_client.get(f'/api/v1/machine-maintenance/photos/{hero_photo_id}').status_code == 403

    def test_existing_hero_apk_submission_backward_compatible(self, seeded_masters, users, machines):
        m1, _ = machines
        items = self._daily_items()
        key_obj = HeroAPIKey.objects.create(
            user=users['admin'],
            name='Legacy APK Key',
            key='hero_live_legacy_apk_compat_key_999',
            prefix='hero_live_',
            is_active=True,
        )
        apk = APIClient()
        apk.credentials(HTTP_X_API_KEY=key_obj.key)

        # Omit user_source completely just like existing HERO APKs do -> defaults cleanly to HERO
        res = apk.post(
            '/api/v1/machine-maintenance/data',
            _daily_payload_for_items(
                m1.id,
                items,
                extra={'user_id': str(users['operator'].id)},
                seed_offset=13,
            ),
            format='multipart',
        )
        assert res.status_code == 201, res.content
        body = res.json()['data']
        assert body['user_id'] == users['operator'].id
        assert body['user_source'] == 'HERO'
        assert body['authenticated_username'] == users['operator'].username

    @override_settings(ILANCE_JWT_SECRET=TEST_ILANCE_SECRET)
    def test_daily_and_weekly_submit_without_role_mappings_and_resolve_account_role(
        self, seeded_masters, users, vendors, machines, make_auth_client
    ):
        from apps.maintenance.models import (
            ChecklistFrequencyMapping,
            MaintenanceCategoryMaster,
            MaintenanceFrequencyMaster,
            RoleFrequencyMapping,
        )

        m1, m2 = machines
        v1, v2 = vendors
        # Remove ALL manual RoleFrequencyMapping rows completely
        RoleFrequencyMapping.objects.all().delete()

        # Ensure WEEKLY frequency and an active WEEKLY checklist activity exist cleanly without any RoleFrequencyMapping
        weekly_freq, _ = MaintenanceFrequencyMaster.objects.update_or_create(
            code='WEEKLY',
            defaults={'name': 'Weekly', 'interval_days': 7, 'sort_order': 2, 'is_active': True},
        )
        cat = MaintenanceCategoryMaster.objects.filter(is_active=True, is_checkable=True).first()
        weekly_item = MaintenanceChecklistMaster.objects.create(
            item_code='PM-WK-TEST-01',
            category=cat,
            description='Weekly Swing Frame Check',
            requires_photo=True,
            is_active=True,
        )
        ChecklistFrequencyMapping.objects.create(checklist_item=weekly_item, frequency=weekly_freq, is_active=True)

        # 1. Field Engineer submits DAILY even with 0 RoleFrequencyMapping rows & spoofed role in payload -> resolves FE from account
        daily_items = self._daily_items()
        fe_client = make_auth_client(users['fe'])
        daily_payload = _daily_payload_for_items(
            m1.id,
            daily_items,
            extra={'submitted_by_role': 'ADMIN', 'role': 'ADMIN'},
            seed_offset=20,
        )
        r_daily = fe_client.post('/api/v1/machine-maintenance/data', daily_payload, format='multipart')
        assert r_daily.status_code == 201, r_daily.content
        assert r_daily.json()['data']['submitted_by_role'] == 'FIELD_ENGINEER'
        assert r_daily.json()['data']['user_source'] == 'HERO'

        # 2. iLance Field Engineer submits WEEKLY with 0 RoleFrequencyMapping rows -> resolves FE + ILANCE
        now_ts = int(time.time())
        ilance_tok = _make_ilance_jwt(
            {
                'sub': '69ef99999999999999990011',
                'entId': '69fe4930b71e67f9e629760f',
                'role': 'FIELD_ENGINEER',
                'username': 'ilance_fe_weekly',
                'name': 'Weekly iLance FE',
                'vendor_external_ids': [v2.external_vendor_id],
                'active': True,
                'iat': now_ts,
                'exp': now_ts + 3600,
            }
        )
        ilance_client = APIClient()
        ilance_client.credentials(HTTP_AUTHORIZATION=f'Bearer {ilance_tok}')
        weekly_res = ilance_client.post(
            '/api/v1/machine-maintenance/data',
            {
                'machine_id': str(m2.id),
                'frequency': 'WEEKLY',
                'hour_meter_reading': '420.0',
                'capture_source': 'CAMERA',
                'responses': json.dumps([
                    {'checklist_item_id': weekly_item.id, 'status': 'COMPLETED', 'remarks': 'Weekly OK'}
                ]),
                f'photo_{weekly_item.id}': make_test_image(color=(150, 75, 25), filename='weekly_fe.png'),
            },
            format='multipart',
        )
        assert weekly_res.status_code == 201, weekly_res.content
        w_data = weekly_res.json()['data']
        assert w_data['submitted_by_role'] == 'FIELD_ENGINEER'
        assert w_data['user_source'] == 'ILANCE'
        assert w_data['authenticated_username'] == 'ilance_fe_weekly'

    @override_settings(ILANCE_JWT_SECRET=TEST_ILANCE_SECRET)
    def test_all_roles_and_future_roles_submit_across_all_calendar_frequencies(
        self, seeded_masters, users, vendors, machines, make_auth_client
    ):
        from apps.hero_integration.models import HeroMachine
        from apps.maintenance.models import (
            ChecklistFrequencyMapping,
            MaintenanceCategoryMaster,
            MaintenanceFrequencyMaster,
        )

        v1, v2 = vendors
        m1, _ = machines
        cat = MaintenanceCategoryMaster.objects.filter(is_active=True, is_checkable=True).first()
        now_ts = int(time.time())

        # Create active items for all 6 calendar frequencies
        freq_items = {}
        for idx, (fcode, fname, idays) in enumerate([
            ('DAILY', 'Daily', 1),
            ('WEEKLY', 'Weekly', 7),
            ('EVERY_15_DAYS', 'Every 15 Days', 15),
            ('MONTHLY', 'Monthly', 30),
            ('QUARTERLY', 'Quarterly', 90),
            ('YEARLY', 'Yearly', 365),
        ]):
            f_obj, _ = MaintenanceFrequencyMaster.objects.update_or_create(
                code=fcode,
                defaults={'name': fname, 'interval_days': idays, 'sort_order': idx + 1, 'is_active': True},
            )
            if fcode == 'DAILY':
                freq_items[fcode] = self._daily_items()
            else:
                it = MaintenanceChecklistMaster.objects.create(
                    item_code=f'PM-ALL-{fcode}',
                    category=cat,
                    description=f'{fname} Universal Role Check',
                    requires_photo=True,
                    is_active=True,
                )
                ChecklistFrequencyMapping.objects.create(checklist_item=it, frequency=f_obj, is_active=True)
                freq_items[fcode] = [it]

        # Test all required roles + brand new future role (each on its own authorized machine so duplicate rules stay valid)
        hero_roles = [
            ('ADMIN', users['admin'], 'DAILY'),
            ('OPERATOR', users['operator'], 'WEEKLY'),
            ('FIELD_ENGINEER', users['fe'], 'EVERY_15_DAYS'),
            ('AREA_MANAGER', users['am'], 'MONTHLY'),
            ('VENDOR', HeroUser.objects.create(username='allrole_vendor', role='VENDOR', vendor=v1, is_active=True), 'QUARTERLY'),
            ('SUPERVISOR', HeroUser.objects.create(username='allrole_supervisor', role='SUPERVISOR', is_active=True), 'YEARLY'),
            ('VIEWER', HeroUser.objects.create(username='allrole_viewer', role='VIEWER', is_active=True), 'WEEKLY'),
            ('FUTURE_QUALITY_ENGINEER', HeroUser.objects.create(username='allrole_future', role='FUTURE_QUALITY_ENGINEER', is_active=True), 'MONTHLY'),
        ]

        for r_idx, (expected_role, hero_user, fcode) in enumerate(hero_roles):
            if expected_role == 'VENDOR':
                HeroVendorAssignment.objects.get_or_create(user=hero_user, vendor=v1, is_active=True)
            machine = m1 if expected_role in ('OPERATOR', 'VENDOR') else HeroMachine.objects.create(
                vendor=v2,
                serial_number=f'SN-ROLE-{r_idx}',
                machine_chassis_no=f'CH-ROLE-{r_idx}',
                code=f'MR-{r_idx:02d}',
                name=f'Role Machine {r_idx}',
                is_commissioned=True,
            )
            items = freq_items[fcode]
            c = make_auth_client(hero_user)
            payload = {
                'machine_id': str(machine.id),
                'frequency': fcode,
                'hour_meter_reading': f'{500 + r_idx}.0',
                'capture_source': 'CAMERA',
                'responses': json.dumps([
                    {'checklist_item_id': it.id, 'status': 'COMPLETED', 'remarks': 'OK'} for it in items
                ]),
                **{
                    f'photo_{it.id}': make_test_image(color=(r_idx * 25 + i * 11, 140, 200 - r_idx * 15), filename=f'ar_{r_idx}_{i}.png')
                    for i, it in enumerate(items)
                },
            }
            res = c.post('/api/v1/machine-maintenance/data', payload, format='multipart')
            assert res.status_code == 201, f"HERO role {expected_role} failed on {fcode}: {res.content}"
            d = res.json()['data']
            assert d['user_source'] == 'HERO'
            assert d['submitted_by_role'] == expected_role

        # Also verify iLance future/custom role submits cleanly on QUARTERLY
        future_ilance_tok = _make_ilance_jwt(
            {
                'sub': '69ef_future_role_001',
                'entId': '69fe4930b71e67f9e629760f',
                'role': 'NEW_REGION_COORDINATOR',
                'username': 'ilance_coordinator',
                'active': True,
                'iat': now_ts,
                'exp': now_ts + 3600,
            }
        )
        m_il = HeroMachine.objects.create(
            vendor=v1,
            serial_number='SN-IL-FUTURE',
            machine_chassis_no='CH-IL-FUTURE',
            code='MR-ILF',
            name='iLance Future Role Machine',
            is_commissioned=True,
        )
        ic = APIClient()
        ic.credentials(HTTP_AUTHORIZATION=f'Bearer {future_ilance_tok}')
        q_items = freq_items['QUARTERLY']
        res_il = ic.post(
            '/api/v1/machine-maintenance/data',
            {
                'machine_id': str(m_il.id),
                'frequency': 'QUARTERLY',
                'hour_meter_reading': '910.0',
                'capture_source': 'CAMERA',
                'responses': json.dumps([
                    {'checklist_item_id': it.id, 'status': 'COMPLETED', 'remarks': 'OK'} for it in q_items
                ]),
                **{
                    f'photo_{it.id}': make_test_image(color=(180, 90, 45), filename=f'il_fut_{i}.png')
                    for i, it in enumerate(q_items)
                },
            },
            format='multipart',
        )
        assert res_il.status_code == 201, res_il.content
        assert res_il.json()['data']['user_source'] == 'ILANCE'
        assert res_il.json()['data']['submitted_by_role'] == 'NEW_REGION_COORDINATOR'

    @override_settings(ILANCE_JWT_SECRET=TEST_ILANCE_SECRET)
    def test_hero_integer_and_ilance_24hex_string_user_ids_and_validation(
        self, seeded_masters, users, vendors, roles, machines, make_auth_client
    ):
        from apps.hero_integration.models import HeroMachine

        v1, v2 = vendors
        cat_item = self._daily_items()
        now_ts = int(time.time())

        # 1. Exact HERO integer user_id = 1025 accepted
        hero_1025 = HeroUser.objects.create(
            id=1025,
            username='hero_user_1025',
            first_name='Ramesh',
            last_name='Hero1025',
            external_user_id='6a95114cf475d920736bd827',
            role='OPERATOR',
            vendor=v1,
            is_active=True,
        )
        HeroUserRole.objects.create(user=hero_1025, role=roles['OPERATOR'])
        HeroVendorAssignment.objects.create(user=hero_1025, vendor=v1, is_active=True)

        m_h = HeroMachine.objects.create(
            vendor=v1,
            serial_number='SN-1025',
            machine_chassis_no='CH-1025',
            code='M-1025',
            name='Machine 1025',
            is_commissioned=True,
        )
        m_il_24 = HeroMachine.objects.create(
            vendor=v2,
            serial_number='SN-24HEX',
            machine_chassis_no='CH-24HEX',
            code='M-24HEX',
            name='Machine 24Hex',
            is_commissioned=True,
        )

        # APK with X-API-Key sending integer user_id = "1025" (HERO)
        key_obj = HeroAPIKey.objects.create(
            user=users['admin'],
            name='Dual ID Service Key',
            key='hero_live_dual_id_service_key_1025',
            prefix='hero_live_',
            is_active=True,
        )
        apk = APIClient()
        apk.credentials(HTTP_X_API_KEY=key_obj.key)

        res_1025 = apk.post(
            '/api/v1/machine-maintenance/data',
            _daily_payload_for_items(
                m_h.id,
                cat_item,
                extra={'user_id': '1025'},
                seed_offset=31,
            ),
            format='multipart',
        )
        assert res_1025.status_code == 201, res_1025.content
        assert res_1025.json()['data']['user_id'] == 1025
        assert res_1025.json()['data']['user_source'] == 'HERO'

        # 2. HERO Bearer JWT whose APK also passes its own external_user_id = "6a95114cf475d920736bd827" -> accepted (NOT 400 int error)
        m_h2 = HeroMachine.objects.create(
            vendor=v1,
            serial_number='SN-1025-B',
            machine_chassis_no='CH-1025-B',
            code='M-1025B',
            name='Machine 1025B',
            is_commissioned=True,
        )
        hero_jwt = make_auth_client(hero_1025)
        res_jwt_ext = hero_jwt.post(
            '/api/v1/machine-maintenance/data',
            _daily_payload_for_items(
                m_h2.id,
                cat_item,
                extra={'user_id': '6a95114cf475d920736bd827'},
                seed_offset=32,
            ),
            format='multipart',
        )
        assert res_jwt_ext.status_code == 201, res_jwt_ext.content
        assert res_jwt_ext.json()['data']['user_id'] == 1025
        assert res_jwt_ext.json()['data']['user_source'] == 'HERO'

        # 3. APK with X-API-Key sending 24-hex iLance string ID "6a95114cf475d920736bd827" WITHOUT user_source
        #    -> inferred ILANCE, resolved from iLance without querying HeroUser int table
        ilance_rakesh = {
            'id': '6a95114cf475d920736bd827',
            'empId': 'VND-9116485564',
            'name': 'Rakesh',
            'phoneNumber': '9116485564',
            'roleKey': 'VENDOR_OPERATOR',
            'designation': 'Vendor Operator',
            'vendor_external_ids': [v2.external_vendor_id],
            'active': True,
        }
        with patch(
            'apps.hero_integration.ilance_service.ILanceService._get_service_token',
            return_value='svc_tok',
        ), patch(
            'apps.hero_integration.ilance_service.ILanceService._fetch_upstream_user',
            return_value=(200, ilance_rakesh),
        ):
            chk_24 = apk.get(
                f'/api/v1/machine-maintenance/check?machine_id={m_il_24.id}&user_id=6a95114cf475d920736bd827&frequency=DAILY'
            )
            assert chk_24.status_code == 200, chk_24.content
            assert chk_24.json()['data']['eligible'] is True
            assert chk_24.json()['data']['user']['id'] == '6a95114cf475d920736bd827'
            assert chk_24.json()['data']['user']['user_source'] == 'ILANCE'

            res_24 = apk.post(
                '/api/v1/machine-maintenance/data',
                _daily_payload_for_items(
                    m_il_24.id,
                    cat_item,
                    extra={'user_id': '6a95114cf475d920736bd827'},
                    seed_offset=33,
                ),
                format='multipart',
            )
        assert res_24.status_code == 201, res_24.content
        d24 = res_24.json()['data']
        assert d24['user_id'] == '6a95114cf475d920736bd827'
        assert d24['user_source'] == 'ILANCE'
        assert d24['authenticated_username'] == 'VND-9116485564'
        assert d24['submitted_by_role'] == 'VENDOR_OPERATOR'

        # Photo serializer must return string user_id for iLance attachment instead of null
        photo_id_24 = d24['photos'][0]['photo_id']
        ilance_bearer = _make_ilance_jwt(
            {
                'sub': '6a95114cf475d920736bd827',
                'entId': '69fe4930b71e67f9e629760f',
                'role': 'OPERATOR',
                'username': 'VND-9116485564',
                'vendor_external_ids': [v2.external_vendor_id],
                'active': True,
                'iat': now_ts,
                'exp': now_ts + 3600,
            }
        )
        c_il24 = APIClient()
        c_il24.credentials(HTTP_AUTHORIZATION=f'Bearer {ilance_bearer}')
        pmeta = c_il24.get(f'/api/v1/machine-maintenance/photos/{photo_id_24}?metadata=true')
        assert pmeta.status_code == 200
        assert pmeta.json()['data']['user_id'] == '6a95114cf475d920736bd827'
        assert pmeta.json()['data']['user_source'] == 'ILANCE'

        # 4. Malformed / empty / negative IDs are rejected with 400
        for bad_uid in ('', '   ', '-5', '0', 'null', 'bad user id!'):
            bad_res = apk.get(
                f'/api/v1/machine-maintenance/check?machine_id={m_h.id}&user_id={bad_uid}&frequency=DAILY'
            )
            assert bad_res.status_code == 400, f"Expected 400 for bad user_id={bad_uid!r}, got {bad_res.status_code}"

        # Explicit user_source=HERO rejects non-integer iLance string (does not query HERO int table)
        bad_hero_src = apk.get(
            f'/api/v1/machine-maintenance/check?machine_id={m_h.id}&user_id=6a95114cf475d920736bd827&user_source=HERO&frequency=DAILY'
        )
        assert bad_hero_src.status_code == 400

        # JWT carrying token_type + 24-hex user_id is detected as ILANCE, not HERO
        from apps.hero_integration.ilance_service import ILanceService
        tok_with_type = _make_ilance_jwt(
            {
                'token_type': 'access',
                'user_id': '6a95114cf475d920736bd827',
                'role': 'OPERATOR',
                'iat': now_ts,
                'exp': now_ts + 3600,
            }
        )
        assert ILanceService.detect_jwt_source(tok_with_type) == 'ILANCE'

        # Web PM history & reports routes handle 24-hex string iLance user_id cleanly
        uh_res = c_il24.get('/api/v1/pm/history/user/6a95114cf475d920736bd827/')
        assert uh_res.status_code == 200, uh_res.content
        assert len(uh_res.json()['data']) == 1
        assert uh_res.json()['data'][0]['user_id'] == '6a95114cf475d920736bd827'

        rep_res = c_il24.get('/api/v1/pm/reports/?user_id=6a95114cf475d920736bd827')
        assert rep_res.status_code == 200, rep_res.content
        by_user = rep_res.json()['data']['by_user']
        assert len(by_user) == 1
        assert by_user[0]['user_id'] == '6a95114cf475d920736bd827'
        assert by_user[0]['user_source'] == 'ILANCE'

        # Photo binary stream returns string iLance X-Operator-Id header
        pbin = c_il24.get(f'/api/v1/machine-maintenance/photos/{photo_id_24}')
        assert pbin.status_code == 200
        assert pbin['X-Operator-Id'] == '6a95114cf475d920736bd827'

        # Client-supplied ID cannot impersonate another user over Bearer iLance auth
        spoof_post = c_il24.post(
            '/api/v1/machine-maintenance/data',
            _daily_payload_for_items(m_il_24.id, cat_item, extra={'user_id': '1025'}, seed_offset=41),
            format='multipart',
        )
        assert spoof_post.status_code == 403

        # Unknown iLance ID rejected cleanly without touching HeroUser integer PK
        with patch(
            'apps.hero_integration.ilance_service.ILanceService._get_service_token',
            return_value='svc_tok',
        ), patch(
            'apps.hero_integration.ilance_service.ILanceService._fetch_upstream_user',
            return_value=(404, None),
        ):
            unknown_res = apk.get(
                f'/api/v1/machine-maintenance/check?machine_id={m_il_24.id}&user_id=00000000000000000000dead&frequency=DAILY'
            )
            assert unknown_res.status_code == 404

        # SubmissionListCreateView.post() (/api/v1/pm/submissions/) reuses centralized identity resolver for iLance Bearer
        m_il_web = HeroMachine.objects.create(
            vendor=v2,
            serial_number='SN-24HEX-WEB',
            machine_chassis_no='CH-24HEX-WEB',
            code='M-24HEX-WEB',
            name='Machine 24Hex Web',
            is_commissioned=True,
        )
        web_sub_res = c_il24.post(
            '/api/v1/pm/submissions/',
            _daily_payload_for_items(m_il_web.id, cat_item, extra={'capture_source': 'CAMERA'}, seed_offset=42),
            format='multipart',
        )
        assert web_sub_res.status_code == 201, web_sub_res.content
        assert web_sub_res.json()['data']['user_id'] == '6a95114cf475d920736bd827'
        assert web_sub_res.json()['data']['user_source'] == 'ILANCE'
        assert web_sub_res.json()['data']['submitted_by_id'] is None
        assert web_sub_res.json()['data']['responses'][0]['user_id'] == '6a95114cf475d920736bd827'
        assert web_sub_res.json()['data']['responses'][0]['user_source'] == 'ILANCE'

        # Check endpoint with HERO JWT passing external_user_id and with iLance Bearer JWT
        hero_chk = hero_jwt.get(
            f'/api/v1/machine-maintenance/check?machine_id={m_h.id}&user_id=6a95114cf475d920736bd827&frequency=DAILY'
        )
        assert hero_chk.status_code == 200, hero_chk.content
        assert hero_chk.json()['data']['user']['id'] == 1025
        assert hero_chk.json()['data']['user']['external_user_id'] == '6a95114cf475d920736bd827'
        assert hero_chk.json()['data']['user']['user_source'] == 'HERO'

        il_chk = c_il24.get(
            f'/api/v1/machine-maintenance/check?machine_id={m_il_web.id}&user_id=6a95114cf475d920736bd827&frequency=DAILY'
        )
        assert il_chk.status_code == 200, il_chk.content
        assert il_chk.json()['data']['user']['id'] == '6a95114cf475d920736bd827'
        assert il_chk.json()['data']['user']['user_source'] == 'ILANCE'

        spoof_chk = c_il24.get(
            f'/api/v1/machine-maintenance/check?machine_id={m_il_24.id}&user_id=1025&frequency=DAILY'
        )
        assert spoof_chk.status_code == 403

        # Audit logs expose string iLance user_id and user_source without assuming int actor_id
        audit_res = c_il24.get(f'/api/v1/pm/audit-logs/?machine_id={m_il_web.id}')
        assert audit_res.status_code == 200, audit_res.content
        audit_rows = audit_res.json()['data']
        assert len(audit_rows) >= 1
        assert audit_rows[0]['user_id'] == '6a95114cf475d920736bd827'
        assert audit_rows[0]['user_source'] == 'ILANCE'
