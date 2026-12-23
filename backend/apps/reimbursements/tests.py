from unittest.mock import MagicMock, patch
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from apps.authentication.models import User


class MockUpstreamResponse:
    def __init__(self, payload=None, status_code=200, content=b'', headers=None):
        self._payload = payload
        self.status_code = status_code
        self.content = content
        self.headers = headers or {'Content-Type': 'application/json'}
        self.text = '' if payload is not None else 'error'

    def json(self):
        if self._payload is None:
            raise ValueError('No JSON')
        return self._payload


class NetInfraReimbursementsAPITests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='finance_tester',
            password='Password@123',
            email='finance@hero.local',
            is_staff=True,
            is_superuser=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_requires_authentication(self):
        anon = APIClient()
        res = anon.get('/api/v1/reimbursements/')
        self.assertIn(res.status_code, (401, 403))

    @patch('apps.reimbursements.client.NetInfraBillingClient.request_raw')
    def test_masters_and_builtin_409_refusal(self, mock_req):
        mock_req.side_effect = [
            MockUpstreamResponse({'success': True, 'data': [{'id': 'cat1', 'name': 'QA Charges'}]}, 200),
            MockUpstreamResponse({'success': False, 'message': 'Categories are built in'}, 409),
            MockUpstreamResponse({'success': True, 'data': {'id': 'bank1'}}, 200),
        ]

        r_list = self.client.get('/api/v1/billing/masters/categories?includeInactive=true')
        self.assertEqual(r_list.status_code, 200)
        self.assertEqual(r_list.json()['data'][0]['id'], 'cat1')

        r_409 = self.client.post('/api/v1/billing/masters/categories', {'name': 'Travel'}, format='json')
        self.assertEqual(r_409.status_code, 409)

        r_bank = self.client.patch('/api/v1/billing/masters/bank-accounts/bank1/actions/set-default')
        self.assertEqual(r_bank.status_code, 200)

        self.assertEqual(mock_req.call_count, 3)

    @patch('apps.reimbursements.client.NetInfraBillingClient.request_raw')
    def test_catalog_and_views(self, mock_req):
        mock_req.side_effect = [
            MockUpstreamResponse({'success': True, 'data': {'items': [{'category': 'QA Charges'}]}}, 200),
            MockUpstreamResponse({'success': True, 'data': [{'code': '08', 'name': 'Rajasthan'}]}, 200),
            MockUpstreamResponse({'success': True, 'data': [{'id': 'ic1', 'name': 'Connectivity Charges'}]}, 200),
        ]

        self.assertEqual(self.client.get('/api/v1/billing/reimbursement/catalog').status_code, 200)
        self.assertEqual(self.client.get('/api/v1/billing/views/gst-states').status_code, 200)
        self.assertEqual(self.client.get('/api/v1/billing/views/item-categories').status_code, 200)

    @patch('apps.reimbursements.client.NetInfraBillingClient.request_raw')
    def test_claims_crud_paid_earlier_documents_export_and_approvals(self, mock_req):
        xlsx_headers = {
            'Content-Type': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            'Content-Disposition': 'attachment; filename="claims.xlsx"',
        }
        pdf_headers = {
            'Content-Type': 'application/pdf',
            'Content-Disposition': 'attachment; filename="combined.pdf"',
        }
        mock_req.side_effect = [
            MockUpstreamResponse({'success': True, 'data': {'content': [{'id': 'cl1'}], 'totalElements': 1}}, 200),
            MockUpstreamResponse({'success': True, 'data': {'id': 'cl1', 'status': 'DRAFT'}}, 201),
            MockUpstreamResponse({'success': True, 'data': []}, 200),
            MockUpstreamResponse({'success': True, 'data': {'uploadUrl': 'https://s3.example.com/put', 'path': 'k1'}}, 200),
            MockUpstreamResponse({'success': True, 'data': {'url': 'https://s3.example.com/signed'}}, 200),
            MockUpstreamResponse(payload=None, status_code=200, content=b'%PDF-1.4 mock', headers=pdf_headers),
            MockUpstreamResponse(payload=None, status_code=200, content=b'PK\x03\x04xlsx', headers=xlsx_headers),
            MockUpstreamResponse({'success': True, 'data': [{'id': 'cl1'}]}, 200),
            MockUpstreamResponse({'success': True, 'data': {'status': 'APPROVED'}}, 200),
            MockUpstreamResponse({'success': True, 'data': {'status': 'RETURNED'}}, 200),
        ]

        r_list = self.client.get('/api/v1/reimbursements/?page=0&size=20&filters[categoryCode]=RENT&filters[status]=DRAFT')
        self.assertEqual(r_list.status_code, 200)
        self.assertEqual(mock_req.call_args_list[0].kwargs['params'], [('page', '0'), ('size', '20'), ('filters[categoryCode]', 'RENT'), ('filters[status]', 'DRAFT')])

        r_create = self.client.post('/api/v1/reimbursements/', {'category': 'Rent', 'draft': True}, format='json')
        self.assertEqual(r_create.status_code, 201)

        self.assertEqual(self.client.get('/api/v1/reimbursements/paid-earlier?category=Rent&categoryCode=RENT').status_code, 200)
        self.assertEqual(self.client.post('/api/v1/reimbursements/upload-url', {'fileName': 'a.pdf', 'contentType': 'application/pdf', 'sizeBytes': 10}, format='json').status_code, 200)
        self.assertEqual(self.client.get('/api/v1/reimbursements/cl1/documents/CLAIM_DOCUMENT/0').status_code, 200)

        r_pdf = self.client.get('/api/v1/reimbursements/cl1/documents/combined')
        self.assertEqual(r_pdf.status_code, 200)
        self.assertEqual(r_pdf['Content-Type'], 'application/pdf')

        r_xlsx = self.client.get('/api/v1/reimbursements/export?filters[categoryCode]=RENT')
        self.assertEqual(r_xlsx.status_code, 200)
        self.assertIn('spreadsheetml', r_xlsx['Content-Type'])

        self.assertEqual(self.client.get('/api/v1/reimbursements/approvals').status_code, 200)
        self.assertEqual(self.client.post('/api/v1/reimbursements/cl1/approve', {'remark': 'Approved'}, format='json').status_code, 200)
        self.assertEqual(self.client.post('/api/v1/reimbursements/cl1/reject', {'remark': 'Missing doc'}, format='json').status_code, 200)

    @patch('apps.reimbursements.client.NetInfraBillingClient.request_raw')
    def test_bulk_upload_and_invoices(self, mock_req):
        xlsx_headers = {
            'Content-Type': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            'Content-Disposition': 'attachment; filename="template.xlsx"',
        }
        mock_req.side_effect = [
            MockUpstreamResponse(payload=None, status_code=200, content=b'PK\x03\x04tmpl', headers=xlsx_headers),
            MockUpstreamResponse({'success': True, 'data': {'created': 2}}, 200),
            MockUpstreamResponse({'success': True, 'data': {'total': 1, 'invoices': [{'id': 'inv1'}]}}, 200),
            MockUpstreamResponse({'success': True, 'data': [{'id': 'cl1'}]}, 200),
            MockUpstreamResponse({'success': True, 'data': {'id': 'inv1', 'status': 'DRAFT'}}, 201),
            MockUpstreamResponse({'success': True, 'data': {'id': 'inv1', 'status': 'SUBMITTED'}}, 200),
        ]

        r_tmpl = self.client.get('/api/v1/reimbursements/bulk/template?category=QA%20Charges')
        self.assertEqual(r_tmpl.status_code, 200)

        upload = SimpleUploadedFile('claims.xlsx', b'PK\x03\x04data', content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        r_bulk = self.client.post('/api/v1/reimbursements/bulk?category=QA%20Charges', {'file': upload}, format='multipart')
        self.assertEqual(r_bulk.status_code, 200)

        self.assertEqual(self.client.get('/api/v1/invoices/').status_code, 200)
        self.assertEqual(self.client.get('/api/v1/invoices/claims?invoiceId=').status_code, 200)
        self.assertEqual(self.client.post('/api/v1/invoices/', {'documentType': 'TAX_INVOICE'}, format='json').status_code, 201)
        self.assertEqual(self.client.post('/api/v1/invoices/inv1/submit', {}, format='json').status_code, 200)

    @patch('apps.integrations.ilync_client.IlyncClient.get_locations', return_value={'success': True, 'data': {'content': []}})
    def test_locations_hierarchy_endpoint(self, _mock_loc):
        res = self.client.get('/api/v1/billing/locations/hierarchy?refresh=true')
        self.assertEqual(res.status_code, 200)
        data = res.json()['data']
        self.assertIn('circles', data)
        self.assertIn('districts', data)
        self.assertIn('blocks', data)

    @patch('apps.reimbursements.client.NetInfraBillingClient.request_raw')
    def test_location_master_and_snapshot_endpoints(self, mock_req):
        mock_req.side_effect = [
            MockUpstreamResponse({'success': True, 'data': {'circles': [{'key': 'ASSAM', 'value': 'ASSAM'}], 'districts': {}, 'blocks': {}, 'locations': {}}}, 200),
            MockUpstreamResponse({'success': True, 'data': {'circle': 'ASSAM', 'district': 'BAJALI', 'blockId': '2489'}}, 200),
        ]
        r_master = self.client.get('/api/v1/billing/locations/master')
        self.assertEqual(r_master.status_code, 200)
        self.assertEqual(r_master.json()['data']['circles'][0]['key'], 'ASSAM')

        r_snap = self.client.get('/api/v1/billing/locations/snapshot/2489')
        self.assertEqual(r_snap.status_code, 200)
        self.assertEqual(r_snap.json()['data']['blockId'], '2489')
