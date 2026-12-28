from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response
from .models import Vendor
from .serializers import VendorSerializer
from apps.common.responses import success_response
from apps.common.vendor_scope import filter_queryset_by_vendor, check_vendor_access, get_user_vendor_ids
from apps.integrations.ilync_client import IlyncClient
from .services import fetch_and_sync_all_ilync_vendors

import re
from django.db.models import Q

def clean_vendor_name(name):
    if not name:
        return ''
    cleaned = re.sub(r'\s*[\(\[]?(?:vnd|vendor)[\)\]]?\s*$', '', str(name), flags=re.IGNORECASE).strip()
    return cleaned.lower()

class VendorViewSet(viewsets.ModelViewSet):
    queryset = Vendor.objects.all().order_by('id')
    serializer_class = VendorSerializer
    permission_classes = [permissions.AllowAny]

    def get_queryset(self):
        user = self.request.user
        qs = filter_queryset_by_vendor(Vendor.objects.all().order_by('id'), user, 'id', request=self.request)
        search = self.request.query_params.get('search', '').strip()
        if search:
            qs = qs.filter(
                Q(name__icontains=search) |
                Q(code__icontains=search) |
                Q(vendor_code__icontains=search) |
                Q(contact_person__icontains=search) |
                Q(email__icontains=search) |
                Q(phone__icontains=search)
            )
        return qs

    def list(self, request, *args, **kwargs):
        user = request.user
        search = request.query_params.get('search', '').strip().lower()
        page = int(request.query_params.get('page', 0))
        size = int(request.query_params.get('size', 100))

        client = IlyncClient()
        live_res = None
        try:
            live_res = client.get_vendors(page=page, size=size, search=search)
        except Exception as e:
            print(f"[VendorViewSet] Error fetching live vendors from iLync: {e}")

        raw_data = live_res.get('data') if (isinstance(live_res, dict) and 'data' in live_res) else (live_res if isinstance(live_res, dict) else [])
        if isinstance(raw_data, dict):
            raw_list = raw_data.get('results') or raw_data.get('content') or raw_data.get('vendors') or []
        elif isinstance(raw_data, list):
            raw_list = raw_data
        else:
            raw_list = []

        allowed_vendor_ids = get_user_vendor_ids(user)

        allowed_str_ids = set()
        allowed_ext_ids = set()
        allowed_names = set()
        allowed_codes = set()
        assigned_vendor_objs = []

        if allowed_vendor_ids is not None:
            assigned_vendor_objs = list(Vendor.objects.filter(id__in=allowed_vendor_ids))
            for v in assigned_vendor_objs:
                allowed_str_ids.add(str(v.id).lower())
                if v.external_vendor_id:
                    allowed_ext_ids.add(str(v.external_vendor_id).strip().lower())
                if v.name:
                    clean_n = clean_vendor_name(v.name)
                    if clean_n:
                        allowed_names.add(clean_n)
                if getattr(v, 'code', None):
                    allowed_codes.add(str(v.code).strip().lower())
                if getattr(v, 'vendor_code', None):
                    allowed_codes.add(str(v.vendor_code).strip().lower())

        vendors_list = []
        matched_vendor_db_ids = set()

        for item in raw_list:
            if not isinstance(item, dict):
                continue
            v_id = str(item.get('id') or item.get('external_vendor_id') or '').strip()
            v_name = str(item.get('partnerName') or item.get('name') or '').strip()
            v_code = str(item.get('code') or item.get('vendor_code') or '').strip()

            # Authorization Scope Filter - Strictly allow only assigned vendors
            matched_v_obj = None
            if allowed_vendor_ids is not None:
                v_id_lower = v_id.lower()
                v_name_clean = clean_vendor_name(v_name)
                v_code_lower = v_code.lower()

                # Find exact matching assigned vendor object
                for v_obj in assigned_vendor_objs:
                    v_obj_id = str(v_obj.id).lower()
                    v_obj_ext = str(v_obj.external_vendor_id or '').strip().lower()
                    v_obj_code = str(getattr(v_obj, 'code', '') or getattr(v_obj, 'vendor_code', '') or '').strip().lower()
                    v_obj_clean_name = clean_vendor_name(v_obj.name)

                    if (v_id_lower and (v_id_lower == v_obj_id or (v_obj_ext and v_id_lower == v_obj_ext))) or \
                       (v_obj_code and v_code_lower and v_code_lower == v_obj_code) or \
                       (v_obj_clean_name and v_name_clean and v_name_clean == v_obj_clean_name):
                        matched_v_obj = v_obj
                        break

                if not matched_v_obj:
                    continue

                if matched_v_obj.id in matched_vendor_db_ids:
                    continue

                matched_vendor_db_ids.add(matched_v_obj.id)

            # Search Filter
            if search:
                concat = f"{v_name} {item.get('contactName')} {item.get('contact_person')} {item.get('phoneNumber')} {item.get('phone')} {item.get('email')} {item.get('code')}".lower()
                if search not in concat:
                    continue

            norm_v = dict(item)
            norm_v['id'] = v_id
            norm_v['external_vendor_id'] = v_id
            if matched_v_obj:
                norm_v['db_id'] = matched_v_obj.id
                norm_v['name'] = matched_v_obj.name or v_name or 'Vendor'
            else:
                norm_v['name'] = v_name or item.get('name') or 'Vendor'
            norm_v['partnerName'] = norm_v['name']
            norm_v['contact_person'] = item.get('contactName') or item.get('contact_person') or ''
            norm_v['contactName'] = norm_v['contact_person']
            norm_v['phone'] = item.get('phoneNumber') or item.get('phone') or ''
            norm_v['phoneNumber'] = norm_v['phone']
            norm_v['email'] = item.get('email') or ''
            norm_v['vendor_type'] = item.get('legalEntityType') or item.get('vendor_type') or 'COMPANY'
            norm_v['legalEntityType'] = norm_v['vendor_type']
            norm_v['is_active'] = item.get('active') if 'active' in item else item.get('is_active', True)

            machines = item.get('machines') or item.get('assigned_machines') or []
            norm_v['machines'] = machines if isinstance(machines, list) else []
            norm_v['machines_count'] = len(norm_v['machines'])
            norm_v['users'] = item.get('users') or []

            vendors_list.append(norm_v)

        # Fallback: Ensure all assigned DB vendors are present in vendors_list
        if allowed_vendor_ids is not None:
            for v_obj in assigned_vendor_objs:
                if v_obj.id not in matched_vendor_db_ids:
                    v_ext = str(v_obj.external_vendor_id or v_obj.id)
                    v_name = v_obj.name or f"Vendor #{v_obj.id}"

                    if search and search not in v_name.lower():
                        continue

                    norm_v = {
                        'id': v_ext,
                        'external_vendor_id': v_ext,
                        'db_id': v_obj.id,
                        'name': v_name,
                        'partnerName': v_name,
                        'code': getattr(v_obj, 'code', '') or 'VND',
                        'contact_person': v_obj.contact_person or '',
                        'contactName': v_obj.contact_person or '',
                        'phone': v_obj.phone or '',
                        'phoneNumber': v_obj.phone or '',
                        'email': v_obj.email or '',
                        'vendor_type': getattr(v_obj, 'vendor_type', 'COMPANY') or 'COMPANY',
                        'legalEntityType': getattr(v_obj, 'vendor_type', 'COMPANY') or 'COMPANY',
                        'is_active': v_obj.is_active,
                        'machines': [],
                        'machines_count': 0,
                        'users': []
                    }
                    vendors_list.append(norm_v)
                    matched_vendor_db_ids.add(v_obj.id)

        is_admin = user.is_authenticated and (user.is_superuser or 'ADMIN' in user.get_role_list())

        return success_response(data={
            "is_admin": is_admin,
            "vendors": vendors_list,
            "results": vendors_list,
            "total": len(vendors_list)
        })

    @action(detail=False, methods=['get'], url_path='me')
    def my_vendor(self, request):
        user = request.user
        vendor_ids = get_user_vendor_ids(user)
        if vendor_ids is None or (isinstance(vendor_ids, list) and not vendor_ids):
            v_first = Vendor.objects.filter(is_active=True).first() or Vendor.objects.first()
            if not v_first:
                return error_response(message="No vendor available", status_code=status.HTTP_404_NOT_FOUND)
            target_pk = v_first.external_vendor_id or v_first.id
        else:
            target_pk = vendor_ids[0]
        return self.retrieve(request, pk=target_pk)

    def retrieve(self, request, pk=None, *args, **kwargs):
        user = request.user
        if str(pk).lower() == 'me':
            return self.my_vendor(request)

        # Direct object access authorization check
        check_vendor_access(user, pk)

        client = IlyncClient()
        instance = None
        try:
            if str(pk).isdigit():
                instance = Vendor.objects.filter(id=int(pk)).first()
            if not instance:
                instance = Vendor.objects.filter(external_vendor_id=str(pk)).first()
            if not instance:
                instance = Vendor.objects.filter(name=str(pk)).first()
        except Exception:
            pass

        ext_id = instance.external_vendor_id if (instance and instance.external_vendor_id) else pk

        # Fetch fresh vendor details from live ILYNC API (GET /api/vendor/<id>)
        from apps.integrations.ilync_client import is_valid_ilync_object_id
        external_res = None
        if is_valid_ilync_object_id(ext_id):
            try:
                external_res = client.get_vendor_by_id(ext_id)
            except Exception as exc:
                pass

        external_vendor = {}
        if isinstance(external_res, dict):
            external_vendor = external_res.get('data') if ('data' in external_res and isinstance(external_res.get('data'), dict)) else external_res

        # Read users and machines directly from live iLync API response
        raw_users = external_vendor.get('users') if isinstance(external_vendor, dict) else []
        if not isinstance(raw_users, list):
            raw_users = []

        raw_machines = external_vendor.get('machines') if isinstance(external_vendor, dict) else []
        if not isinstance(raw_machines, list):
            raw_machines = []

        res_data = dict(external_vendor) if isinstance(external_vendor, dict) else {}

        if instance:
            res_data.setdefault('id', instance.external_vendor_id or instance.id)
            res_data.setdefault('external_vendor_id', instance.external_vendor_id or str(instance.id))
            res_data.setdefault('name', instance.name)
            res_data.setdefault('partnerName', instance.name)
            res_data.setdefault('contact_person', instance.contact_person)
            res_data.setdefault('contactName', instance.contact_person)
            res_data.setdefault('phone', instance.phone)
            res_data.setdefault('phoneNumber', instance.phone)
            res_data.setdefault('email', instance.email)

        res_data['users'] = raw_users
        res_data['machines'] = raw_machines
        res_data['assigned_machines'] = raw_machines
        res_data['machines_count'] = len(raw_machines)

        return success_response(data=res_data)

    @action(detail=False, methods=['post'], url_path='sync')
    def sync_vendors(self, request):
        synced = fetch_and_sync_all_ilync_vendors()
        return success_response(
            data={"synced_count": len(synced)},
            message=f"Successfully synced {len(synced)} vendors from ILYNC API."
        )
