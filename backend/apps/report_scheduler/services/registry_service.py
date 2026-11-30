from apps.report_scheduler.models import ReportRegistry


DEFAULT_REPORT_DEFINITIONS = [
    {
        'report_id': 'execution_hdd_shots',
        'name': 'Execution Report (HDD Shots & PTD/MTD)',
        'category': 'EXECUTION',
        'description': 'Machine-wise & shot-wise HDD output (PTD, MTD, Weekly, Daily Summary & Shot Ledger).',
        'generator_path': 'apps.report_scheduler.services.generation_service.generate_execution_hdd_shots',
        'supported_formats': ['XLSX', 'PDF', 'CSV'],
        'available_filters': [
            {'key': 'circle', 'label': 'Circle', 'type': 'select', 'options_source': 'circles'},
            {'key': 'district', 'label': 'District', 'type': 'select', 'options_source': 'districts'},
            {'key': 'block', 'label': 'Block', 'type': 'select', 'options_source': 'blocks'},
            {'key': 'vendor_id', 'label': 'Partner / Vendor', 'type': 'select', 'options_source': 'vendors'},
            {'key': 'machine_id', 'label': 'Machine', 'type': 'select', 'options_source': 'machines'},
            {'key': 'chassis_number', 'label': 'Chassis Number', 'type': 'text'},
        ],
        'date_range_options': ['TODAY', 'YESTERDAY', 'LAST_7_DAYS', 'CURRENT_MONTH', 'PREVIOUS_MONTH', 'ALL_TIME', 'CUSTOM'],
        'required_permission': 'reports.view',
        'supports_attachment': True,
        'supports_download_link': True,
        'allow_external_recipients': True,
        'sort_order': 1,
    },
    {
        'report_id': 'operations_machines',
        'name': 'Machine Fleet Report',
        'category': 'OPERATIONS',
        'description': 'Fleet status, chassis numbers, models, operating state, and vendor assignments.',
        'generator_path': 'apps.report_scheduler.services.generation_service.generate_operations_machines',
        'supported_formats': ['XLSX', 'PDF', 'CSV'],
        'available_filters': [
            {'key': 'vendor_id', 'label': 'Partner / Vendor', 'type': 'select', 'options_source': 'vendors'},
            {
                'key': 'status',
                'label': 'Machine Status',
                'type': 'static_select',
                'options': ['RUNNING', 'IDLE', 'MAINTENANCE', 'BREAKDOWN', 'OFFLINE'],
            },
        ],
        'date_range_options': ['ALL_TIME', 'TODAY', 'LAST_7_DAYS', 'CURRENT_MONTH', 'CUSTOM'],
        'required_permission': 'machines.view',
        'supports_attachment': True,
        'supports_download_link': True,
        'allow_external_recipients': True,
        'sort_order': 2,
    },
    {
        'report_id': 'operations_fuel',
        'name': 'Fuel Consumption Report',
        'category': 'OPERATIONS',
        'description': 'Machine-wise diesel/fuel filling logs, litres consumed, and fuel cost.',
        'generator_path': 'apps.report_scheduler.services.generation_service.generate_operations_fuel',
        'supported_formats': ['XLSX', 'PDF', 'CSV'],
        'available_filters': [
            {'key': 'vendor_id', 'label': 'Partner / Vendor', 'type': 'select', 'options_source': 'vendors'},
            {'key': 'machine_id', 'label': 'Machine', 'type': 'select', 'options_source': 'machines'},
        ],
        'date_range_options': ['TODAY', 'YESTERDAY', 'LAST_7_DAYS', 'CURRENT_MONTH', 'PREVIOUS_MONTH', 'ALL_TIME', 'CUSTOM'],
        'required_permission': 'fuel.view',
        'supports_attachment': True,
        'supports_download_link': True,
        'allow_external_recipients': True,
        'sort_order': 3,
    },
    {
        'report_id': 'operations_attendance',
        'name': 'Team & Machine Attendance Report',
        'category': 'OPERATIONS',
        'description': 'Daily attendance logs, check-in/out times, approval state, and site presence.',
        'generator_path': 'apps.report_scheduler.services.generation_service.generate_operations_attendance',
        'supported_formats': ['XLSX', 'PDF', 'CSV'],
        'available_filters': [
            {'key': 'vendor_id', 'label': 'Partner / Vendor', 'type': 'select', 'options_source': 'vendors'},
            {
                'key': 'attendance_type',
                'label': 'Attendance Type',
                'type': 'static_select',
                'options': ['TEAM', 'MACHINE', 'SELF'],
            },
            {
                'key': 'status',
                'label': 'Status',
                'type': 'static_select',
                'options': ['PRESENT', 'CHECKED_IN', 'CHECKED_OUT', 'ABSENT', 'HALF_DAY', 'LEAVE'],
            },
        ],
        'date_range_options': ['TODAY', 'YESTERDAY', 'LAST_7_DAYS', 'CURRENT_MONTH', 'PREVIOUS_MONTH', 'CUSTOM'],
        'required_permission': 'attendance.view',
        'supports_attachment': True,
        'supports_download_link': True,
        'allow_external_recipients': True,
        'sort_order': 4,
    },
    {
        'report_id': 'operations_breakdowns',
        'name': 'Breakdown & Downtime Report',
        'category': 'OPERATIONS',
        'description': 'Machine breakdown tickets, severity levels, resolution state, and timestamps.',
        'generator_path': 'apps.report_scheduler.services.generation_service.generate_operations_breakdowns',
        'supported_formats': ['XLSX', 'PDF', 'CSV'],
        'available_filters': [
            {'key': 'vendor_id', 'label': 'Partner / Vendor', 'type': 'select', 'options_source': 'vendors'},
            {'key': 'machine_id', 'label': 'Machine', 'type': 'select', 'options_source': 'machines'},
            {
                'key': 'severity',
                'label': 'Severity',
                'type': 'static_select',
                'options': ['HIGH', 'MEDIUM', 'LOW'],
            },
            {
                'key': 'status',
                'label': 'Ticket Status',
                'type': 'static_select',
                'options': ['OPEN', 'IN_PROGRESS', 'RESOLVED', 'CLOSED'],
            },
        ],
        'date_range_options': ['TODAY', 'YESTERDAY', 'LAST_7_DAYS', 'CURRENT_MONTH', 'PREVIOUS_MONTH', 'ALL_TIME', 'CUSTOM'],
        'required_permission': 'breakdowns.view',
        'supports_attachment': True,
        'supports_download_link': True,
        'allow_external_recipients': True,
        'sort_order': 5,
    },
    {
        'report_id': 'maintenance_pm_dashboard',
        'name': 'Preventive Maintenance (PM) Report',
        'category': 'MAINTENANCE',
        'description': 'Machine PM schedules, completion submissions, compliance metrics, and pending/overdue logs.',
        'generator_path': 'apps.report_scheduler.services.generation_service.generate_maintenance_pm_dashboard',
        'supported_formats': ['XLSX', 'PDF', 'CSV'],
        'available_filters': [
            {'key': 'vendor_id', 'label': 'Partner / Vendor', 'type': 'select', 'options_source': 'vendors'},
            {'key': 'machine_id', 'label': 'Machine', 'type': 'select', 'options_source': 'machines'},
            {
                'key': 'frequency',
                'label': 'PM Frequency',
                'type': 'static_select',
                'options': ['DAILY', 'WEEKLY', 'EVERY_15_DAYS', 'MONTHLY', 'QUARTERLY', 'YEARLY'],
            },
            {
                'key': 'status',
                'label': 'Completion Status',
                'type': 'static_select',
                'options': ['COMPLETED', 'PENDING', 'OVERDUE', 'DUE'],
            },
        ],
        'date_range_options': ['TODAY', 'YESTERDAY', 'LAST_7_DAYS', 'CURRENT_MONTH', 'PREVIOUS_MONTH', 'CUSTOM'],
        'required_permission': 'maintenance.view',
        'supports_attachment': True,
        'supports_download_link': True,
        'allow_external_recipients': True,
        'sort_order': 6,
    },
    {
        'report_id': 'inventory_stock',
        'name': 'Inventory & Material Stock Report',
        'category': 'INVENTORY',
        'description': 'Warehouse stock balances, material issues, serial inventory, and spares levels.',
        'generator_path': 'apps.report_scheduler.services.generation_service.generate_inventory_stock',
        'supported_formats': ['XLSX', 'PDF', 'CSV'],
        'available_filters': [
            {'key': 'vendor_id', 'label': 'Partner / Vendor', 'type': 'select', 'options_source': 'vendors'},
            {'key': 'warehouse', 'label': 'Warehouse / Location', 'type': 'select', 'options_source': 'warehouses'},
            {'key': 'material', 'label': 'Material / Part', 'type': 'text'},
        ],
        'date_range_options': ['ALL_TIME', 'TODAY', 'LAST_7_DAYS', 'CURRENT_MONTH', 'CUSTOM'],
        'required_permission': 'stock.view',
        'supports_attachment': True,
        'supports_download_link': True,
        'allow_external_recipients': True,
        'sort_order': 7,
    },
    {
        'report_id': 'finance_expenses',
        'name': 'Finance & Expense Summary Report',
        'category': 'FINANCE',
        'description': 'Expense submissions, categories, GST/taxable totals, approval workflow, and vendor totals.',
        'generator_path': 'apps.report_scheduler.services.generation_service.generate_finance_expenses',
        'supported_formats': ['XLSX', 'PDF', 'CSV'],
        'available_filters': [
            {'key': 'vendor_id', 'label': 'Partner / Vendor', 'type': 'select', 'options_source': 'vendors'},
            {'key': 'expense_category', 'label': 'Expense Category', 'type': 'select', 'options_source': 'expense_categories'},
            {
                'key': 'status',
                'label': 'Approval Status',
                'type': 'static_select',
                'options': ['DRAFT', 'SUBMITTED', 'APPROVED', 'REJECTED', 'PAID'],
            },
        ],
        'date_range_options': ['TODAY', 'YESTERDAY', 'LAST_7_DAYS', 'CURRENT_MONTH', 'PREVIOUS_MONTH', 'ALL_TIME', 'CUSTOM'],
        'required_permission': 'expenses.view',
        'supports_attachment': True,
        'supports_download_link': True,
        'allow_external_recipients': True,
        'sort_order': 8,
    },
]


class ReportRegistryService:
    """
    Centralized dynamic report registry service.
    Ensures default HERO reporting modules exist in `ReportRegistry` and exposes
    user-scoped catalog entries plus live filter metadata without hardcoding report UI logic.
    """

    @classmethod
    def ensure_default_reports(cls):
        for entry in DEFAULT_REPORT_DEFINITIONS:
            ReportRegistry.objects.update_or_create(
                report_id=entry['report_id'],
                defaults={
                    'name': entry['name'],
                    'category': entry['category'],
                    'description': entry['description'],
                    'generator_path': entry['generator_path'],
                    'supported_formats': entry['supported_formats'],
                    'available_filters': entry['available_filters'],
                    'date_range_options': entry['date_range_options'],
                    'required_permission': entry['required_permission'],
                    'supports_attachment': entry['supports_attachment'],
                    'supports_download_link': entry['supports_download_link'],
                    'allow_external_recipients': entry['allow_external_recipients'],
                    'sort_order': entry['sort_order'],
                    'is_active': True,
                },
            )

    @classmethod
    def user_has_report_permission(cls, user, report: ReportRegistry) -> bool:
        if not user or not user.is_authenticated:
            return False
        if user.is_superuser:
            return True
        roles = [str(r).upper() for r in (user.get_role_list() if hasattr(user, 'get_role_list') else [])]
        if any(r in ('ADMIN', 'SUPER_ADMIN') for r in roles):
            return True
        perm_code = (report.required_permission or '').strip().lower()
        if not perm_code:
            return True
        user_perms = {str(p).lower() for p in (user.get_permission_codes() if hasattr(user, 'get_permission_codes') else [])}
        return (
            perm_code in user_perms
            or perm_code.replace('.', '_') in user_perms
            or 'reports.view' in user_perms and perm_code == 'reports.view'
        )

    @classmethod
    def get_available_reports(cls, user=None):
        cls.ensure_default_reports()
        qs = ReportRegistry.objects.filter(is_active=True).order_by('category', 'sort_order', 'name')
        if user is not None:
            return [r for r in qs if cls.user_has_report_permission(user, r)]
        return list(qs)

    @classmethod
    def get_filter_options(cls, user=None) -> dict:
        from apps.common.models import Circle, District, Block
        from apps.common.vendor_scope import get_user_vendor_ids
        from apps.expenses.models import ExpenseCategory
        from apps.machines.models import Machine
        from apps.stock.models import StockItem
        from apps.vendors.models import Vendor

        scoped_vendor_ids = get_user_vendor_ids(user) if user and user.is_authenticated else None

        vendors_qs = Vendor.objects.filter(is_active=True).order_by('name')
        machines_qs = Machine.objects.select_related('vendor').order_by('name')
        stock_qs = StockItem.objects.all()
        if scoped_vendor_ids is not None:
            vendors_qs = vendors_qs.filter(id__in=scoped_vendor_ids)
            machines_qs = machines_qs.filter(vendor_id__in=scoped_vendor_ids)
            stock_qs = stock_qs.filter(vendor_id__in=scoped_vendor_ids)

        circles = list(Circle.objects.order_by('name').values_list('name', flat=True))
        if not circles:
            circles = ['RAJASTHAN', 'HARYANA', 'ASSAM']

        districts = list(
            District.objects.select_related('circle')
            .order_by('name')
            .values('name', 'circle__name')
        )
        blocks = list(
            Block.objects.select_related('district', 'district__circle')
            .order_by('name')
            .values('name', 'district__name', 'district__circle__name')
        )
        warehouses = sorted(
            {str(loc).strip() for loc in stock_qs.values_list('location', flat=True) if loc}
        )
        expense_categories = list(
            ExpenseCategory.objects.filter(is_active=True).order_by('order', 'name').values('code', 'name')
        )

        return {
            'circles': [{'value': c, 'label': c} for c in circles],
            'districts': [
                {'value': d['name'], 'label': d['name'], 'circle': d['circle__name']}
                for d in districts
            ],
            'blocks': [
                {
                    'value': b['name'],
                    'label': b['name'],
                    'district': b['district__name'],
                    'circle': b['district__circle__name'],
                }
                for b in blocks
            ],
            'vendors': [{'value': str(v.id), 'label': v.name, 'id': v.id, 'name': v.name} for v in vendors_qs],
            'machines': [
                {
                    'value': str(m.id),
                    'label': f"{m.name} ({m.machine_chassis_no or m.code})",
                    'id': m.id,
                    'chassis_number': m.machine_chassis_no,
                    'vendor_id': m.vendor_id,
                }
                for m in machines_qs
            ],
            'warehouses': [{'value': w, 'label': w} for w in warehouses],
            'expense_categories': [{'value': c['code'], 'label': c['name']} for c in expense_categories],
        }
