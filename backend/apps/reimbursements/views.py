import logging
from urllib.parse import urlparse

from django.http import HttpResponse
from rest_framework import permissions, status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.models import Circle, District, Block
from apps.common.ttl_cache import ttl_get, ttl_set
from apps.integrations.exceptions import IlyncAPIException
from apps.integrations.ilync_client import IlyncClient
from .client import NetInfraBillingClient

logger = logging.getLogger(__name__)

VALID_MASTER_SLUGS = frozenset({
    'categories',
    'sub-categories',
    'doc-types',
    'qa-products',
    'beneficiaries',
    'parties',
    'bank-accounts',
    'items',
    'state-settings',
    'work-orders',
    'purchase-orders',
    'terms',
    'po-letterheads',
    'tenders',
    'tender-documents',
})

PAID_EARLIER_QUERY_KEYS = (
    'category',
    'categoryCode',
    'subCategory',
    'subCategoryCode',
    'circleId',
    'blockId',
    'claimPeriodFrom',
    'claimPeriodTo',
    'excludeId',
)


def _extract_query_pairs(request):
    """Preserves repeated/bracketed query parameters such as filters[categoryCode] verbatim."""
    pairs = []
    for key, values in request.query_params.lists():
        for val in values:
            pairs.append((key, val))
    return pairs


def _forward_json_response(upstream_resp):
    """Returns exact upstream JSON payload and status code (including 400/403/404/409)."""
    try:
        payload = upstream_resp.json()
    except ValueError:
        payload = {
            'success': 200 <= upstream_resp.status_code < 300,
            'statusCode': upstream_resp.status_code,
            'message': upstream_resp.text or f'HTTP {upstream_resp.status_code}',
            'data': None,
        }
    return Response(payload, status=upstream_resp.status_code)


def _forward_binary_response(upstream_resp, fallback_filename='download.bin'):
    """Streams binary responses (.xlsx, .pdf) or returns JSON error if upstream failed."""
    content_type = upstream_resp.headers.get('Content-Type', '')
    if upstream_resp.status_code >= 400 or 'application/json' in content_type.lower():
        return _forward_json_response(upstream_resp)

    response = HttpResponse(
        upstream_resp.content,
        status=upstream_resp.status_code,
        content_type=content_type or 'application/octet-stream',
    )
    disposition = upstream_resp.headers.get('Content-Disposition')
    if disposition:
        response['Content-Disposition'] = disposition
    else:
        response['Content-Disposition'] = f'attachment; filename="{fallback_filename}"'
    return response


class NetInfraBillingBaseView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get_client(self, request) -> NetInfraBillingClient:
        return NetInfraBillingClient.from_request(request)

    def handle_exception(self, exc):
        if isinstance(exc, IlyncAPIException):
            resp_status = (
                exc.status_code
                if exc.status_code in (400, 401, 403, 404, 409, 422, 429, 500, 502, 503, 504)
                else status.HTTP_502_BAD_GATEWAY
            )
            return Response(
                {
                    'success': False,
                    'statusCode': resp_status,
                    'message': exc.message,
                    'data': exc.payload,
                },
                status=resp_status,
            )
        return super().handle_exception(exc)


class NetInfraBillingAuthView(NetInfraBillingBaseView):
    """POST /api/billing/auth/login -> upstream POST /api/auth/login."""

    def post(self, request):
        phone_number = (request.data.get('phoneNumber') or request.data.get('phone_number') or '').strip()
        password = request.data.get('password') or ''
        if not phone_number or not password:
            return Response(
                {'success': False, 'message': 'phoneNumber and password are required.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        client = self.get_client(request)
        resp = client.login(phone_number, password)
        return _forward_json_response(resp)


class NetInfraBillingAuthStatusView(NetInfraBillingBaseView):
    """GET /api/billing/auth/status -> reports whether managed or caller NetInfra session is active."""

    def get(self, request):
        has_user_token = bool(
            request.headers.get('X-NetInfra-Token') or request.META.get('HTTP_X_NETINFRA_TOKEN')
        )
        return Response(
            {
                'success': True,
                'data': {
                    'mode': 'user_session' if has_user_token else 'enterprise_managed',
                    'hasUserToken': has_user_token,
                },
            },
            status=status.HTTP_200_OK,
        )


class BillingLocationsHierarchyView(NetInfraBillingBaseView):
    """
    GET /api/billing/locations/hierarchy
    Combines local Circle/District/Block geography and cached NetInfra /api/locations
    so claim forms receive structured circle/district/block/GP choices.
    """

    CACHE_KEY = 'netinfra_billing_locations_hierarchy_v1'

    def get(self, request):
        force = str(request.query_params.get('refresh', '')).lower() in ('1', 'true', 'yes')
        cached = None if force else ttl_get(self.CACHE_KEY)
        if cached is not None:
            return Response({'success': True, 'data': cached}, status=status.HTTP_200_OK)

        circles_map = {}
        districts_map = {}
        blocks_map = {}
        gps_list = []

        # 1. Seed from local HERO geography tables first (always fast and reliable)
        for c in Circle.objects.all():
            key = c.name.strip().upper()
            if key:
                circles_map[key] = {'id': key, 'code': c.code or key, 'name': key}

        for d in District.objects.select_related('circle').all():
            c_key = d.circle.name.strip().upper()
            d_key = d.name.strip().upper()
            if c_key and d_key:
                districts_map[(c_key, d_key)] = {
                    'id': d_key,
                    'code': d.code or d_key,
                    'name': d_key,
                    'circleId': c_key,
                    'circleName': c_key,
                }

        for b in Block.objects.select_related('district', 'district__circle').all():
            c_key = b.district.circle.name.strip().upper()
            d_key = b.district.name.strip().upper()
            b_name = b.name.strip().upper()
            b_id = str(b.code or b_name).strip()
            if c_key and d_key and b_name:
                blocks_map[(c_key, d_key, b_id)] = {
                    'id': b_id,
                    'code': b.code or b_id,
                    'name': b_name,
                    'circleId': c_key,
                    'circleName': c_key,
                    'districtId': d_key,
                    'districtName': d_key,
                }

        # 2. Enrich with NetInfra live /api/locations (bounded page sample so response stays fast)
        try:
            ilync = IlyncClient(timeout=(3.0, 8.0), request=request)
            seen_gps = set()
            for page_idx in range(3):
                res = ilync.get_locations(page=page_idx, size=100)
                items = ((res or {}).get('data') or {}).get('content') or []
                if not items:
                    break
                for loc in items:
                    c_name = str(loc.get('circle') or '').strip().upper()
                    d_name = str(loc.get('district') or '').strip().upper()
                    b_name = str(loc.get('blockName') or '').strip().upper()
                    b_id = str(loc.get('blockId') or b_name).strip()
                    gp_id = str(loc.get('locationId') or loc.get('id') or '').strip()
                    gp_name = str(loc.get('locationName') or '').strip()

                    if c_name:
                        circles_map.setdefault(c_name, {'id': c_name, 'code': c_name, 'name': c_name})
                    if c_name and d_name:
                        districts_map.setdefault(
                            (c_name, d_name),
                            {'id': d_name, 'code': d_name, 'name': d_name, 'circleId': c_name, 'circleName': c_name},
                        )
                    if c_name and d_name and b_name:
                        blocks_map[(c_name, d_name, b_id)] = {
                            'id': b_id,
                            'code': b_id,
                            'name': b_name,
                            'circleId': c_name,
                            'circleName': c_name,
                            'districtId': d_name,
                            'districtName': d_name,
                        }
                    if gp_id and gp_name and (c_name, d_name, b_id, gp_id) not in seen_gps:
                        seen_gps.add((c_name, d_name, b_id, gp_id))
                        gps_list.append({
                            'id': gp_id,
                            'name': gp_name,
                            'code': loc.get('locationCode') or gp_id,
                            'circleId': c_name,
                            'districtId': d_name,
                            'blockId': b_id,
                        })
        except Exception as exc:
            logger.warning("[BillingLocationsHierarchyView] NetInfra location enrichment skipped: %s", exc)

        data = {
            'circles': sorted(circles_map.values(), key=lambda x: x['name']),
            'districts': sorted(districts_map.values(), key=lambda x: (x['circleName'], x['name'])),
            'blocks': sorted(blocks_map.values(), key=lambda x: (x['circleName'], x['districtName'], x['name'])),
            'gps': sorted(gps_list, key=lambda x: x['name'])[:500],
        }
        ttl_set(self.CACHE_KEY, data, ttl_seconds=600)
        return Response({'success': True, 'data': data}, status=status.HTTP_200_OK)


class BillingLocationMasterView(NetInfraBillingBaseView):
    """GET /api/billing/locations/master -> upstream GET /api/master/data?module=LOCATION"""

    def get(self, request):
        resp = self.get_client(request).request_raw(
            'GET',
            '/api/master/data',
            params={'module': 'LOCATION'},
        )
        return _forward_json_response(resp)


class BillingLocationSnapshotByBlockView(NetInfraBillingBaseView):
    """GET /api/billing/locations/snapshot/<block_id> -> upstream GET /api/locations/snapshots/by-block/<block_id>"""

    def get(self, request, block_id):
        resp = self.get_client(request).request_raw(
            'GET',
            f'/api/locations/snapshots/by-block/{block_id}',
        )
        return _forward_json_response(resp)


class BillingCatalogView(NetInfraBillingBaseView):
    """GET /api/billing/reimbursement/catalog"""

    def get(self, request):
        resp = self.get_client(request).request_raw('GET', '/api/billing/reimbursement/catalog')
        return _forward_json_response(resp)


class BillingGstStatesView(NetInfraBillingBaseView):
    """GET /api/billing/views/gst-states"""

    def get(self, request):
        resp = self.get_client(request).request_raw('GET', '/api/billing/views/gst-states')
        return _forward_json_response(resp)


class BillingItemCategoriesView(NetInfraBillingBaseView):
    """GET /api/billing/views/item-categories"""

    def get(self, request):
        resp = self.get_client(request).request_raw('GET', '/api/billing/views/item-categories')
        return _forward_json_response(resp)


class BillingMasterListCreateView(NetInfraBillingBaseView):
    """
    GET /api/billing/masters/<slug>?includeInactive=true&parentId=...
    POST /api/billing/masters/<slug>
    Note: Built-in categories and sub-categories return upstream 409 on POST.
    """

    def get(self, request, slug):
        if slug not in VALID_MASTER_SLUGS:
            return Response(
                {'success': False, 'message': f"Unsupported billing master slug '{slug}'."},
                status=status.HTTP_404_NOT_FOUND,
            )
        resp = self.get_client(request).request_raw(
            'GET',
            f'/api/billing/masters/{slug}',
            params=_extract_query_pairs(request),
        )
        return _forward_json_response(resp)

    def post(self, request, slug):
        if slug not in VALID_MASTER_SLUGS:
            return Response(
                {'success': False, 'message': f"Unsupported billing master slug '{slug}'."},
                status=status.HTTP_404_NOT_FOUND,
            )
        resp = self.get_client(request).request_raw(
            'POST',
            f'/api/billing/masters/{slug}',
            json_body=request.data,
        )
        return _forward_json_response(resp)


class BillingMasterDetailView(NetInfraBillingBaseView):
    """
    GET / PUT / DELETE /api/billing/masters/<slug>/<master_id>
    """

    def get(self, request, slug, master_id):
        if slug not in VALID_MASTER_SLUGS:
            return Response({'success': False, 'message': f"Unsupported master '{slug}'."}, status=status.HTTP_404_NOT_FOUND)
        resp = self.get_client(request).request_raw('GET', f'/api/billing/masters/{slug}/{master_id}')
        return _forward_json_response(resp)

    def put(self, request, slug, master_id):
        if slug not in VALID_MASTER_SLUGS:
            return Response({'success': False, 'message': f"Unsupported master '{slug}'."}, status=status.HTTP_404_NOT_FOUND)
        resp = self.get_client(request).request_raw(
            'PUT',
            f'/api/billing/masters/{slug}/{master_id}',
            json_body=request.data,
        )
        return _forward_json_response(resp)

    def delete(self, request, slug, master_id):
        if slug not in VALID_MASTER_SLUGS:
            return Response({'success': False, 'message': f"Unsupported master '{slug}'."}, status=status.HTTP_404_NOT_FOUND)
        resp = self.get_client(request).request_raw('DELETE', f'/api/billing/masters/{slug}/{master_id}')
        return _forward_json_response(resp)


class BillingMasterToggleStatusView(NetInfraBillingBaseView):
    """PATCH /api/billing/masters/<slug>/<master_id>/<activate|deactivate>"""

    def patch(self, request, slug, master_id, action_name):
        if slug not in VALID_MASTER_SLUGS or action_name not in ('activate', 'deactivate'):
            return Response({'success': False, 'message': 'Invalid master action.'}, status=status.HTTP_404_NOT_FOUND)
        resp = self.get_client(request).request_raw('PATCH', f'/api/billing/masters/{slug}/{master_id}/{action_name}')
        return _forward_json_response(resp)


class BillingBankAccountSetDefaultView(NetInfraBillingBaseView):
    """PATCH /api/billing/masters/bank-accounts/<master_id>/actions/set-default"""

    def patch(self, request, master_id):
        resp = self.get_client(request).request_raw(
            'PATCH',
            f'/api/billing/masters/bank-accounts/{master_id}/actions/set-default',
        )
        return _forward_json_response(resp)


class ReimbursementListCreateView(NetInfraBillingBaseView):
    """
    GET /api/reimbursements?page=0&size=20&filters[categoryCode]=&filters[status]=
    POST /api/reimbursements
    """

    def get(self, request):
        resp = self.get_client(request).request_raw(
            'GET',
            '/api/reimbursements',
            params=_extract_query_pairs(request),
        )
        return _forward_json_response(resp)

    def post(self, request):
        resp = self.get_client(request).request_raw(
            'POST',
            '/api/reimbursements',
            json_body=request.data,
        )
        return _forward_json_response(resp)


class ReimbursementExportView(NetInfraBillingBaseView):
    """GET /api/reimbursements/export?filters[categoryCode]=..."""

    def get(self, request):
        resp = self.get_client(request).request_raw(
            'GET',
            '/api/reimbursements/export',
            params=_extract_query_pairs(request),
            timeout=(5.0, 60.0),
        )
        return _forward_binary_response(resp, fallback_filename='reimbursement_claims.xlsx')


class ReimbursementPaidEarlierView(NetInfraBillingBaseView):
    """GET /api/reimbursements/paid-earlier?..."""

    def get(self, request):
        params = [
            (k, request.query_params.get(k, ''))
            for k in PAID_EARLIER_QUERY_KEYS
            if k in request.query_params
        ]
        resp = self.get_client(request).request_raw('GET', '/api/reimbursements/paid-earlier', params=params)
        return _forward_json_response(resp)


class ReimbursementUploadUrlView(NetInfraBillingBaseView):
    """POST /api/reimbursements/upload-url"""

    def post(self, request):
        resp = self.get_client(request).request_raw(
            'POST',
            '/api/reimbursements/upload-url',
            json_body=request.data,
        )
        return _forward_json_response(resp)


class ReimbursementUploadProxyView(NetInfraBillingBaseView):
    """
    POST /api/reimbursements/upload-proxy
    Accepts multipart form with `uploadUrl` and `file` and executes PUT to S3 server-side
    so browser CORS never blocks claim attachment uploads.
    """

    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def post(self, request):
        upload_url = (request.data.get('uploadUrl') or '').strip()
        uploaded_file = request.FILES.get('file')
        if not upload_url or not uploaded_file:
            return Response(
                {'success': False, 'message': 'uploadUrl and file are required.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        parsed = urlparse(upload_url)
        if parsed.scheme != 'https' or not parsed.netloc:
            return Response(
                {'success': False, 'message': 'Invalid uploadUrl scheme or host.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        content_type = getattr(uploaded_file, 'content_type', None) or 'application/octet-stream'
        put_resp = self.get_client(request).upload_to_presigned_url(
            upload_url=upload_url,
            content=uploaded_file.read(),
            content_type=content_type,
        )
        if 200 <= put_resp.status_code < 300:
            return Response({'success': True, 'statusCode': put_resp.status_code}, status=status.HTTP_200_OK)
        return Response(
            {
                'success': False,
                'statusCode': put_resp.status_code,
                'message': f'Storage upload failed (HTTP {put_resp.status_code}).',
            },
            status=status.HTTP_502_BAD_GATEWAY,
        )


class ReimbursementApprovalsView(NetInfraBillingBaseView):
    """GET /api/reimbursements/approvals"""

    def get(self, request):
        resp = self.get_client(request).request_raw('GET', '/api/reimbursements/approvals')
        return _forward_json_response(resp)


class ReimbursementDetailView(NetInfraBillingBaseView):
    """GET / PUT / DELETE /api/reimbursements/<claim_id>"""

    def get(self, request, claim_id):
        resp = self.get_client(request).request_raw('GET', f'/api/reimbursements/{claim_id}')
        return _forward_json_response(resp)

    def put(self, request, claim_id):
        resp = self.get_client(request).request_raw('PUT', f'/api/reimbursements/{claim_id}', json_body=request.data)
        return _forward_json_response(resp)

    def delete(self, request, claim_id):
        resp = self.get_client(request).request_raw('DELETE', f'/api/reimbursements/{claim_id}')
        return _forward_json_response(resp)


class ReimbursementApproveView(NetInfraBillingBaseView):
    """POST /api/reimbursements/<claim_id>/approve"""

    def post(self, request, claim_id):
        resp = self.get_client(request).request_raw(
            'POST',
            f'/api/reimbursements/{claim_id}/approve',
            json_body=request.data,
        )
        return _forward_json_response(resp)


class ReimbursementRejectView(NetInfraBillingBaseView):
    """POST /api/reimbursements/<claim_id>/reject"""

    def post(self, request, claim_id):
        resp = self.get_client(request).request_raw(
            'POST',
            f'/api/reimbursements/{claim_id}/reject',
            json_body=request.data,
        )
        return _forward_json_response(resp)


class ReimbursementDocumentUrlView(NetInfraBillingBaseView):
    """GET /api/reimbursements/<claim_id>/documents/<kind>/<index>"""

    def get(self, request, claim_id, kind, index):
        resp = self.get_client(request).request_raw(
            'GET',
            f'/api/reimbursements/{claim_id}/documents/{kind}/{index}',
        )
        return _forward_json_response(resp)


class ReimbursementCombinedDocumentsView(NetInfraBillingBaseView):
    """GET /api/reimbursements/<claim_id>/documents/combined"""

    def get(self, request, claim_id):
        resp = self.get_client(request).request_raw(
            'GET',
            f'/api/reimbursements/{claim_id}/documents/combined',
            timeout=(5.0, 60.0),
        )
        return _forward_binary_response(resp, fallback_filename=f'claim_{claim_id}_documents.pdf')


class ReimbursementBulkTemplateView(NetInfraBillingBaseView):
    """GET /api/reimbursements/bulk/template?category=..."""

    def get(self, request):
        resp = self.get_client(request).request_raw(
            'GET',
            '/api/reimbursements/bulk/template',
            params=_extract_query_pairs(request),
            timeout=(5.0, 45.0),
        )
        return _forward_binary_response(resp, fallback_filename='reimbursement_bulk_template.xlsx')


class ReimbursementBulkUploadView(NetInfraBillingBaseView):
    """POST /api/reimbursements/bulk?category=... (multipart form-data with file)"""

    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        uploaded_file = request.FILES.get('file')
        if not uploaded_file:
            return Response(
                {'success': False, 'message': 'Excel file is required under field "file".'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        files = {
            'file': (
                uploaded_file.name,
                uploaded_file.read(),
                getattr(uploaded_file, 'content_type', None)
                or 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            )
        }
        resp = self.get_client(request).request_raw(
            'POST',
            '/api/reimbursements/bulk',
            params=_extract_query_pairs(request),
            files=files,
            timeout=(5.0, 90.0),
        )
        return _forward_json_response(resp)


class InvoiceListCreateView(NetInfraBillingBaseView):
    """GET / POST /api/invoices"""

    def get(self, request):
        resp = self.get_client(request).request_raw(
            'GET',
            '/api/invoices',
            params=_extract_query_pairs(request),
        )
        return _forward_json_response(resp)

    def post(self, request):
        resp = self.get_client(request).request_raw(
            'POST',
            '/api/invoices',
            json_body=request.data,
        )
        return _forward_json_response(resp)


class InvoiceClaimsView(NetInfraBillingBaseView):
    """GET /api/invoices/claims?invoiceId=..."""

    def get(self, request):
        resp = self.get_client(request).request_raw(
            'GET',
            '/api/invoices/claims',
            params=_extract_query_pairs(request),
        )
        return _forward_json_response(resp)


class InvoiceDetailView(NetInfraBillingBaseView):
    """GET / PUT /api/invoices/<invoice_id>"""

    def get(self, request, invoice_id):
        resp = self.get_client(request).request_raw('GET', f'/api/invoices/{invoice_id}')
        return _forward_json_response(resp)

    def put(self, request, invoice_id):
        resp = self.get_client(request).request_raw('PUT', f'/api/invoices/{invoice_id}', json_body=request.data)
        return _forward_json_response(resp)


class InvoiceSubmitView(NetInfraBillingBaseView):
    """POST /api/invoices/<invoice_id>/submit"""

    def post(self, request, invoice_id):
        resp = self.get_client(request).request_raw('POST', f'/api/invoices/{invoice_id}/submit')
        return _forward_json_response(resp)
