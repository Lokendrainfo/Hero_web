import pytest

from apps.hero_integration.models import HeroUser
from apps.maintenance.models import RoleFrequencyMapping


@pytest.mark.django_db(databases=['default', 'hero'])
class TestRoleBasedAccess:
    def test_unauthenticated_rejected(self, seeded_masters):
        from rest_framework.test import APIClient
        client = APIClient()
        res = client.get('/api/v1/pm/frequencies/')
        assert res.status_code in (401, 403)

    def test_operational_roles_access_all_configured_frequencies_without_role_mappings(
        self, seeded_masters, users, make_auth_client
    ):
        # Delete all manual RoleFrequencyMapping records to prove submissions/checklists no longer depend on them
        RoleFrequencyMapping.objects.all().delete()

        for role_key in ('operator', 'fe', 'am', 'admin'):
            client = make_auth_client(users[role_key])
            freq_res = client.get('/api/v1/pm/frequencies/')
            assert freq_res.status_code == 200
            data = freq_res.json()['data']
            allowed = data['role_info']['allowed_frequencies']
            assert set(['DAILY', '50_HOURS', '100_HOURS', '250_HOURS', '500_HOURS', '1000_HOURS']).issubset(set(allowed))
            # My Maintenance Checklist frequencies must not return manual role assignment lists
            for freq_entry in data['frequencies']:
                assert freq_entry.get('assigned_roles', []) == []

            for fcode in ('DAILY', '100_HOURS', '500_HOURS'):
                assert client.get(f'/api/v1/pm/checklist/?frequency={fcode}').status_code == 200

        # Non-admin accounts still cannot access Admin Configuration endpoints
        for non_admin in ('operator', 'fe', 'am'):
            assert make_auth_client(users[non_admin]).get('/api/v1/pm/admin/checklist-items/').status_code == 403
        assert make_auth_client(users['admin']).get('/api/v1/pm/admin/checklist-items/').status_code == 200

    def test_any_authenticated_role_including_viewer_and_future_role_can_access_frequencies(
        self, seeded_masters, users, machines, make_auth_client
    ):
        m1, _ = machines
        viewer = HeroUser.objects.create(username='pm_viewer_allowed', role='VIEWER', is_active=True)
        supervisor = HeroUser.objects.create(username='pm_supervisor_allowed', role='SUPERVISOR', is_active=True)
        future_role = HeroUser.objects.create(username='pm_future_role_user', role='FUTURE_INSPECTOR_X', is_active=True)

        for usr in (viewer, supervisor, future_role):
            c = make_auth_client(usr)
            freq_res = c.get('/api/v1/pm/frequencies/')
            assert freq_res.status_code == 200
            role_info = freq_res.json()['data']['role_info']
            assert 'DAILY' in role_info['submittable_frequencies']
            assert c.get('/api/v1/pm/checklist/?frequency=DAILY').status_code == 200
            assert c.get('/api/v1/pm/admin/checklist-items/').status_code == 403

    def test_vendor_isolation_blocks_other_vendor_machine(self, seeded_masters, users, machines, make_auth_client):
        m1, m2 = machines
        op_client = make_auth_client(users['operator'])  # belongs to Vendor Alpha (m1)
        list_res = op_client.get('/api/v1/pm/machines/')
        assert list_res.status_code == 200
        ids = [m['id'] for m in list_res.json()['data']]
        assert m1.id in ids
        assert m2.id not in ids

        # Attempting to validate m2 (Vendor Beta) returns 403
        val_res = op_client.get(f'/api/v1/pm/machines/{m2.id}/validate/')
        assert val_res.status_code == 403

