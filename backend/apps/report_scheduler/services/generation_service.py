import calendar
import csv
import hashlib
import importlib
import io
import os
import re
import secrets
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import openpyxl
from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from apps.common.vendor_scope import get_user_vendor_ids
from apps.report_scheduler.models import EmailDeliveryAttachment, ReportRegistry


CONTENT_TYPES = {
    'XLSX': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'PDF': 'application/pdf',
    'CSV': 'text/csv; charset=utf-8',
}


def resolve_date_range(preset: str, custom_start=None, custom_end=None, tz_name: str = 'Asia/Kolkata'):
    try:
        tz = ZoneInfo(tz_name or 'Asia/Kolkata')
    except Exception:
        tz = ZoneInfo('Asia/Kolkata')
    today = timezone.now().astimezone(tz).date()
    p = str(preset or 'YESTERDAY').strip().upper()

    if p == 'TODAY':
        return today, today, f"Today ({today.isoformat()})"
    if p == 'YESTERDAY':
        y = today - timedelta(days=1)
        return y, y, f"Yesterday ({y.isoformat()})"
    if p == 'LAST_7_DAYS':
        s = today - timedelta(days=6)
        return s, today, f"{s.isoformat()} to {today.isoformat()}"
    if p == 'LAST_30_DAYS':
        s = today - timedelta(days=29)
        return s, today, f"{s.isoformat()} to {today.isoformat()}"
    if p == 'CURRENT_MONTH':
        s = today.replace(day=1)
        return s, today, f"{s.isoformat()} to {today.isoformat()}"
    if p == 'PREVIOUS_MONTH':
        first_this = today.replace(day=1)
        last_prev = first_this - timedelta(days=1)
        first_prev = last_prev.replace(day=1)
        return first_prev, last_prev, f"{first_prev.isoformat()} to {last_prev.isoformat()}"
    if p == 'CUSTOM':
        s = custom_start
        e = custom_end or custom_start
        if isinstance(s, str) and s:
            s = date.fromisoformat(s[:10])
        if isinstance(e, str) and e:
            e = date.fromisoformat(e[:10])
        if s and e:
            return s, e, f"{s.isoformat()} to {e.isoformat()}"
        if s:
            return s, s, s.isoformat()
        if e:
            return e, e, e.isoformat()
    return None, None, 'All Time'


def build_meaningful_filename(report_name: str, report_date: date, export_format: str) -> str:
    clean = re.sub(r'\([^)]*\)', '', report_name or 'Report')
    clean = re.sub(r'[^A-Za-z0-9]+', '_', clean).strip('_') or 'HERO_Report'
    ext = str(export_format or 'XLSX').strip().lower()
    date_part = (report_date or timezone.localdate()).isoformat()
    return f"{clean}_{date_part}.{ext}"


def _render_csv_bytes(headers: list[str], rows: list[list]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    for row in rows:
        writer.writerow(['' if v is None else v for v in row])
    return buf.getvalue().encode('utf-8-sig')


def _render_xlsx_bytes(sheet_title: str, report_title: str, subtitle: str, headers: list[str], rows: list[list]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = (sheet_title or 'Report')[:31]

    navy_fill = PatternFill(start_color='0F2C59', end_color='0F2C59', fill_type='solid')
    sub_fill = PatternFill(start_color='F1F5F9', end_color='F1F5F9', fill_type='solid')
    zebra_fill = PatternFill(start_color='F8FAFC', end_color='F8FAFC', fill_type='solid')
    thin = Border(
        left=Side(style='thin', color='CBD5E1'),
        right=Side(style='thin', color='CBD5E1'),
        top=Side(style='thin', color='CBD5E1'),
        bottom=Side(style='thin', color='CBD5E1'),
    )

    col_count = max(len(headers), 1)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=col_count)
    c1 = ws.cell(row=1, column=1, value=f"HERO Portal — {report_title}")
    c1.font = Font(name='Calibri', size=13, bold=True, color='0F2C59')

    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=col_count)
    c2 = ws.cell(row=2, column=1, value=subtitle)
    c2.font = Font(name='Calibri', size=10, color='475569')
    c2.fill = sub_fill

    header_row = 4
    for idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=header_row, column=idx, value=h)
        cell.font = Font(name='Calibri', size=10, bold=True, color='FFFFFF')
        cell.fill = navy_fill
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        cell.border = thin
    ws.row_dimensions[header_row].height = 24

    for r_offset, row in enumerate(rows, start=1):
        r_idx = header_row + r_offset
        for c_idx in range(1, col_count + 1):
            val = row[c_idx - 1] if c_idx - 1 < len(row) else ''
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            cell.font = Font(name='Calibri', size=10, color='0F172A')
            cell.border = thin
            if r_offset % 2 == 0:
                cell.fill = zebra_fill

    for c_idx in range(1, col_count + 1):
        col_letter = get_column_letter(c_idx)
        max_len = len(str(headers[c_idx - 1])) if c_idx - 1 < len(headers) else 10
        for row in rows[:200]:
            if c_idx - 1 < len(row) and row[c_idx - 1] is not None:
                max_len = max(max_len, len(str(row[c_idx - 1])))
        ws.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 42)

    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return out.getvalue()


def _render_pdf_bytes(title: str, subtitle: str, headers: list[str], rows: list[list]) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=24,
        rightMargin=24,
        topMargin=24,
        bottomMargin=24,
    )
    styles = getSampleStyleSheet()
    elements = [
        Paragraph(f"<b>HERO Portal — {title}</b>", styles['Title']),
        Paragraph(subtitle, styles['Normal']),
        Spacer(1, 10),
    ]

    max_cols = 10
    trimmed_headers = headers[:max_cols]
    cell_style = styles['BodyText']
    cell_style.fontSize = 7.5
    cell_style.leading = 9

    table_data = [[Paragraph(f"<b>{h}</b>", cell_style) for h in trimmed_headers]]
    for row in rows[:400]:
        table_data.append([Paragraph(str(v if v is not None else ''), cell_style) for v in row[:max_cols]])
    if len(table_data) == 1:
        table_data.append([Paragraph("No matching records for the selected filters and period.", cell_style)] + [''] * (len(trimmed_headers) - 1))

    avail_w = landscape(A4)[0] - 48
    col_w = avail_w / max(len(trimmed_headers), 1)
    tbl = Table(table_data, colWidths=[col_w] * len(trimmed_headers), repeatRows=1)
    tbl.setStyle(
        TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0F2C59')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#CBD5E1')),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ])
    )
    elements.append(tbl)
    doc.build(elements)
    buf.seek(0)
    return buf.getvalue()


def _render_tabular_output(report_title: str, subtitle: str, headers: list[str], rows: list[list], export_format: str) -> bytes:
    fmt = str(export_format or 'XLSX').strip().upper()
    if fmt == 'CSV':
        return _render_csv_bytes(headers, rows)
    if fmt == 'PDF':
        return _render_pdf_bytes(report_title, subtitle, headers, rows)
    return _render_xlsx_bytes(report_title, report_title, subtitle, headers, rows)


# ---------------------------------------------------------------------------
# Registered Report Adapters (reuse existing HERO report logic directly)
# ---------------------------------------------------------------------------

def generate_execution_hdd_shots(filters: dict, start_date, end_date, export_format: str, period_label: str) -> tuple[bytes, dict]:
    from apps.reports.services import get_hdd_shot_report_data
    from apps.reports.excel_export import generate_hdd_shot_excel_report

    fmt = str(export_format or 'XLSX').upper()
    s_str = start_date.isoformat() if start_date else None
    e_str = end_date.isoformat() if end_date else None
    report_data = get_hdd_shot_report_data(
        start_date=s_str,
        end_date=e_str,
        chassis_number=filters.get('chassis_number'),
        machine_id=filters.get('machine_id'),
        vendor_id=filters.get('vendor_id'),
        circle=filters.get('circle'),
        district=filters.get('district'),
        block=filters.get('block'),
        page=1,
        page_size=0,
    )

    if fmt == 'XLSX':
        content = generate_hdd_shot_excel_report(
            shots=report_data.get('all_filtered_records', []),
            daily_summary=report_data.get('daily_summary', []),
            filters_applied={
                'start_date': s_str,
                'end_date': e_str,
                'circle': filters.get('circle'),
                'district': filters.get('district'),
                'block': filters.get('block'),
                'machine_id': filters.get('machine_id'),
                'chassis_number': filters.get('chassis_number'),
                'vendor_name': filters.get('vendor_id'),
            },
            today_records=report_data.get('today_records'),
            effective_today=report_data.get('effective_today'),
            execution_summary=report_data.get('execution_summary'),
        )
    else:
        exec_rows = (report_data.get('execution_summary') or {}).get('rows', [])
        headers = [
            'Block', 'Machine', 'Partner', 'PTD Total (m)', 'PTD/Day (m)',
            'Prev Month (m)', 'MTD (m)', 'Prev Week (m)', 'Current Week Avg (m/day)',
        ]
        rows = [
            [
                r.get('block', ''),
                r.get('machine', ''),
                r.get('partner', ''),
                r.get('ptd_total', 0),
                r.get('ptd_per_day', 0),
                r.get('prev_month_total', 0),
                r.get('mtd_total', 0),
                r.get('prev_week_total', 0),
                r.get('current_week_average', 0),
            ]
            for r in exec_rows
        ]
        content = _render_tabular_output('Execution Report', f"Period: {period_label}", headers, rows, fmt)

    meta = {
        'row_count': len((report_data.get('execution_summary') or {}).get('rows', [])),
        'shot_count': len(report_data.get('all_filtered_records', [])),
    }
    return content, meta


def generate_operations_machines(filters: dict, start_date, end_date, export_format: str, period_label: str) -> tuple[bytes, dict]:
    from apps.machines.models import Machine

    qs = Machine.objects.select_related('vendor').order_by('name')
    if filters.get('vendor_id'):
        qs = qs.filter(vendor_id=filters['vendor_id'])
    if filters.get('status'):
        qs = qs.filter(status__iexact=filters['status'])
    headers = ['Machine Code', 'Name', 'Chassis No', 'Model', 'Vendor', 'Status', 'Site / Location', 'Engine Hours']
    rows = [
        [
            m.code,
            m.name,
            m.machine_chassis_no or m.serial_number or '',
            m.model_name or m.model_code or '',
            m.vendor.name if m.vendor else 'Hero',
            m.status,
            m.site_name or m.location_name or '',
            float(m.engine_hours or 0),
        ]
        for m in qs
    ]
    return _render_tabular_output('Machine Fleet Report', f"Period: {period_label}", headers, rows, export_format), {'row_count': len(rows)}


def generate_operations_fuel(filters: dict, start_date, end_date, export_format: str, period_label: str) -> tuple[bytes, dict]:
    from apps.fuel.models import FuelLog

    qs = FuelLog.objects.select_related('machine', 'machine__vendor').order_by('-fuel_date', '-id')
    if filters.get('vendor_id'):
        qs = qs.filter(machine__vendor_id=filters['vendor_id'])
    if filters.get('machine_id'):
        qs = qs.filter(machine_id=filters['machine_id'])
    if start_date:
        qs = qs.filter(fuel_date__gte=start_date)
    if end_date:
        qs = qs.filter(fuel_date__lte=end_date)
    headers = ['Date', 'Machine', 'Chassis No', 'Vendor', 'Litres', 'Cost (INR)', 'Remarks']
    rows = [
        [
            f.fuel_date.isoformat() if f.fuel_date else '',
            f.machine.name if f.machine else '',
            f.machine.machine_chassis_no if f.machine else '',
            f.machine.vendor.name if f.machine and f.machine.vendor else '',
            float(f.liters or 0),
            float(f.cost or 0),
            f.remarks or '',
        ]
        for f in qs
    ]
    return _render_tabular_output('Fuel Consumption Report', f"Period: {period_label}", headers, rows, export_format), {'row_count': len(rows)}


def generate_operations_attendance(filters: dict, start_date, end_date, export_format: str, period_label: str) -> tuple[bytes, dict]:
    from apps.attendance.models import AttendanceRecord

    qs = AttendanceRecord.objects.select_related('user', 'vendor').order_by('-date', '-id')
    if filters.get('vendor_id'):
        qs = qs.filter(vendor_id=filters['vendor_id'])
    if filters.get('attendance_type'):
        qs = qs.filter(attendance_type__iexact=filters['attendance_type'])
    if filters.get('status'):
        qs = qs.filter(status__iexact=filters['status'])
    if start_date:
        qs = qs.filter(date__gte=start_date)
    if end_date:
        qs = qs.filter(date__lte=end_date)
    headers = ['Date', 'User', 'Vendor', 'Type', 'Status', 'Approval', 'Machine ID', 'Check In', 'Check Out']
    rows = [
        [
            a.date.isoformat() if a.date else '',
            a.user.get_display_name() if hasattr(a.user, 'get_display_name') else (a.user.username if a.user else ''),
            a.vendor.name if a.vendor else '',
            a.attendance_type,
            a.status,
            a.approval_status,
            a.machine_chassis_no or a.machine_id or '',
            a.check_in.isoformat() if a.check_in else '',
            a.check_out.isoformat() if a.check_out else '',
        ]
        for a in qs
    ]
    return _render_tabular_output('Attendance Report', f"Period: {period_label}", headers, rows, export_format), {'row_count': len(rows)}


def generate_operations_breakdowns(filters: dict, start_date, end_date, export_format: str, period_label: str) -> tuple[bytes, dict]:
    from apps.breakdown.models import BreakdownReport

    qs = BreakdownReport.objects.select_related('machine', 'machine__vendor', 'reported_by').order_by('-reported_at')
    if filters.get('vendor_id'):
        qs = qs.filter(machine__vendor_id=filters['vendor_id'])
    if filters.get('machine_id'):
        qs = qs.filter(machine_id=filters['machine_id'])
    if filters.get('severity'):
        qs = qs.filter(severity__iexact=filters['severity'])
    if filters.get('status'):
        qs = qs.filter(status__iexact=filters['status'])
    if start_date:
        qs = qs.filter(reported_at__date__gte=start_date)
    if end_date:
        qs = qs.filter(reported_at__date__lte=end_date)
    headers = ['Reported At', 'Machine', 'Vendor', 'Severity', 'Status', 'Issue Description', 'Resolved At']
    rows = [
        [
            b.reported_at.strftime('%Y-%m-%d %H:%M') if b.reported_at else '',
            b.machine.name if b.machine else '',
            b.machine.vendor.name if b.machine and b.machine.vendor else '',
            b.severity,
            b.status,
            b.issue_description,
            b.resolved_at.strftime('%Y-%m-%d %H:%M') if b.resolved_at else '',
        ]
        for b in qs
    ]
    return _render_tabular_output('Breakdown Report', f"Period: {period_label}", headers, rows, export_format), {'row_count': len(rows)}


def generate_finance_expenses(filters: dict, start_date, end_date, export_format: str, period_label: str) -> tuple[bytes, dict]:
    from apps.expenses.models import Expense

    qs = Expense.objects.select_related('vendor', 'machine', 'category_ref').order_by('-expense_date', '-id')
    if filters.get('vendor_id'):
        qs = qs.filter(vendor_id=filters['vendor_id'])
    if filters.get('expense_category'):
        cat = filters['expense_category']
        qs = qs.filter(Q(category__iexact=cat) | Q(category_ref__code__iexact=cat))
    if filters.get('status'):
        qs = qs.filter(status__iexact=filters['status'])
    if start_date:
        qs = qs.filter(expense_date__gte=start_date)
    if end_date:
        qs = qs.filter(expense_date__lte=end_date)
    headers = ['Expense ID', 'Date', 'Title', 'Category', 'Vendor', 'Machine', 'Taxable (INR)', 'GST (INR)', 'Total (INR)', 'Status']
    rows = [
        [
            e.expense_id or str(e.id),
            e.expense_date.isoformat() if e.expense_date else '',
            e.title,
            e.category_ref.name if e.category_ref else e.category,
            e.vendor.name if e.vendor else '',
            e.machine.name if e.machine else '',
            float(e.taxable_amount or 0),
            float(e.gst_amount or 0),
            float(e.total_amount or e.amount or 0),
            e.status,
        ]
        for e in qs
    ]
    return _render_tabular_output('Finance & Expense Report', f"Period: {period_label}", headers, rows, export_format), {'row_count': len(rows)}


def generate_inventory_stock(filters: dict, start_date, end_date, export_format: str, period_label: str) -> tuple[bytes, dict]:
    from apps.stock.models import StockItem

    fmt = str(export_format or 'XLSX').upper()
    use_local_only = bool(filters.get('warehouse') or filters.get('material'))

    if fmt == 'XLSX' and not use_local_only:
        try:
            from apps.integrations.inventory_export_service import InventoryExportService
            svc = InventoryExportService(vendor_filter=filters.get('vendor_id'))
            content = svc.generate_excel_workbook()
            if content:
                return content, {'row_count': len(getattr(svc, 'balances', []) or [])}
        except Exception:
            pass

    qs = StockItem.objects.select_related('vendor').order_by('location', 'name')
    if filters.get('vendor_id'):
        qs = qs.filter(vendor_id=filters['vendor_id'])
    if filters.get('warehouse'):
        qs = qs.filter(location__icontains=filters['warehouse'])
    if filters.get('material'):
        mat = filters['material']
        qs = qs.filter(Q(name__icontains=mat) | Q(part_number__icontains=mat))
    headers = ['Part Number', 'Material Name', 'Category', 'Warehouse / Location', 'Vendor', 'Quantity', 'Min Qty', 'Unit Price (INR)']
    rows = [
        [
            s.part_number,
            s.name,
            s.category,
            s.location or '',
            s.vendor.name if s.vendor else '',
            s.quantity,
            s.min_quantity,
            float(s.unit_price or 0),
        ]
        for s in qs
    ]
    return _render_tabular_output('Inventory Stock Report', f"Period: {period_label}", headers, rows, fmt), {'row_count': len(rows)}


def generate_maintenance_pm_dashboard(filters: dict, start_date, end_date, export_format: str, period_label: str) -> tuple[bytes, dict]:
    import requests
    from rest_framework_simplejwt.tokens import AccessToken
    from apps.authentication.models import User

    headers = ['Submission No', 'Machine', 'Frequency', 'Scheduled Date', 'Status', 'Approval', 'Operator', 'Hour Meter']
    rows = []
    pm_base = getattr(settings, 'PM_BACKEND_INTERNAL_URL', 'http://127.0.0.1:8001/api/v1').rstrip('/')
    admin_user = User.objects.filter(Q(is_superuser=True) | Q(role__iexact='ADMIN')).first()

    if admin_user:
        try:
            token = str(AccessToken.for_user(admin_user))
            params = {'page_size': 200}
            if filters.get('vendor_id'):
                params['vendor_id'] = filters['vendor_id']
            if filters.get('machine_id'):
                params['machine_id'] = filters['machine_id']
            if filters.get('frequency'):
                params['frequency'] = filters['frequency']
            if filters.get('status'):
                params['status'] = filters['status']
            if start_date:
                params['from_date'] = start_date.isoformat()
            if end_date:
                params['to_date'] = end_date.isoformat()
            res = requests.get(
                f"{pm_base}/pm/submissions/",
                params=params,
                headers={'Authorization': f'Bearer {token}'},
                timeout=8,
            )
            if res.status_code == 200:
                payload = res.json().get('data') or {}
                items = payload if isinstance(payload, list) else (payload.get('results') or payload.get('submissions') or [])
                for item in items:
                    rows.append([
                        item.get('submission_number', ''),
                        item.get('machine_number') or item.get('machine_name', ''),
                        item.get('frequency', ''),
                        item.get('scheduled_due_date') or item.get('submission_date', ''),
                        item.get('status', ''),
                        item.get('approval_status', ''),
                        item.get('submitted_by_name', ''),
                        item.get('hour_meter_reading', ''),
                    ])
        except Exception:
            pass

    return _render_tabular_output('Preventive Maintenance Report', f"Period: {period_label}", headers, rows, export_format), {'row_count': len(rows)}


# ---------------------------------------------------------------------------
# Report Generation Service (Orchestrator + Secure Storage)
# ---------------------------------------------------------------------------

class ReportGenerationService:
    @staticmethod
    def _load_generator(generator_path: str):
        module_path, attr_name = generator_path.rsplit('.', 1)
        module = importlib.import_module(module_path)
        return getattr(module, attr_name)

    @classmethod
    def check_user_can_access_report(cls, user, report: ReportRegistry, effective_filters: dict | None = None) -> tuple[bool, str]:
        """
        Validate that the recipient user is active and within allowed vendor data scope.
        Interactive UI page-view permissions (e.g. `reports.view`) are intentionally NOT
        required for scheduled email recipients.
        """
        if user is None:
            return False, "Missing recipient user context."
        if not getattr(user, 'is_active', False):
            return False, "Recipient user account is inactive."
        scoped_vendors = get_user_vendor_ids(user)
        req_vendor = (effective_filters or {}).get('vendor_id')
        if scoped_vendors is not None and req_vendor:
            try:
                if int(req_vendor) not in [int(x) for x in scoped_vendors]:
                    return False, f"Recipient is not authorized to access vendor ID {req_vendor}."
            except (TypeError, ValueError):
                return False, "Recipient vendor scope mismatch."
        return True, ""

    @classmethod
    def scope_filters_for_recipient(cls, user, base_filters: dict) -> dict:
        eff = dict(base_filters or {})
        if user and user.is_authenticated:
            scoped_vendors = get_user_vendor_ids(user)
            if scoped_vendors is not None and not eff.get('vendor_id'):
                eff['vendor_id'] = str(scoped_vendors[0]) if scoped_vendors else '-1'
        return eff

    @classmethod
    def generate_and_store_report(
        cls,
        schedule_report,
        schedule,
        effective_filters: dict | None = None,
        delivery_history=None,
    ) -> EmailDeliveryAttachment:
        report = schedule_report.report
        export_format = str(schedule_report.export_format or schedule.default_export_format or 'XLSX').upper()
        if export_format not in [str(x).upper() for x in (report.supported_formats or ['XLSX'])]:
            export_format = 'XLSX'

        start_dt, end_dt, period_label = resolve_date_range(
            schedule_report.date_range_preset,
            schedule_report.custom_start_date,
            schedule_report.custom_end_date,
            schedule.timezone,
        )
        filters = dict(effective_filters if effective_filters is not None else (schedule_report.filter_config or {}))

        gen_fn = cls._load_generator(report.generator_path)
        file_bytes, meta = gen_fn(filters, start_dt, end_dt, export_format, period_label)

        storage_dir = settings.REPORT_SCHEDULER_STORAGE_DIR
        os.makedirs(storage_dir, exist_ok=True)
        report_ref_date = end_dt or timezone.now().astimezone(ZoneInfo(schedule.timezone or 'Asia/Kolkata')).date()
        file_name = build_meaningful_filename(report.name, report_ref_date, export_format)
        token = secrets.token_urlsafe(32)
        disk_name = f"{token[:16]}_{file_name}"
        abs_path = os.path.join(str(storage_dir), disk_name)

        with open(abs_path, 'wb') as fh:
            fh.write(file_bytes)

        max_bytes = getattr(settings, 'EMAIL_MAX_ATTACHMENT_BYTES', 8 * 1024 * 1024)
        mode = schedule_report.delivery_mode or 'AUTO'
        is_link_only = (
            mode == 'LINK'
            or not report.supports_attachment
            or (mode == 'AUTO' and len(file_bytes) > max_bytes and report.supports_download_link)
        )

        attachment = EmailDeliveryAttachment.objects.create(
            delivery_history=delivery_history,
            schedule=schedule,
            report=report,
            file_name=file_name,
            file_format=export_format,
            content_type=CONTENT_TYPES.get(export_format, 'application/octet-stream'),
            file_path=disk_name,
            file_size_bytes=len(file_bytes),
            sha256_hash=hashlib.sha256(file_bytes).hexdigest(),
            download_token=token,
            is_link_only=is_link_only,
            expires_at=timezone.now() + timedelta(days=7),
        )
        return attachment, start_dt, end_dt, period_label, file_bytes, meta
