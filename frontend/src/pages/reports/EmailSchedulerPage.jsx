import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  LucideCalendar,
  LucideCheckCircle2,
  LucideClock,
  LucideCopy,
  LucideEdit3,
  LucideEye,
  LucideFilter,
  LucideMail,
  LucidePause,
  LucidePlay,
  LucidePlus,
  LucideRefreshCw,
  LucideSend,
  LucideTrash2,
  LucideUsers,
  LucideAlertCircle,
  LucideX,
  LucideChevronRight,
  LucideChevronLeft,
} from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { reportSchedulerService } from '../../services/reportSchedulerService';
import { extractErrorMessage } from '../../services/api';
import { useAuth } from '../../hooks/useAuth';

const WEEKDAYS = ['MONDAY', 'TUESDAY', 'WEDNESDAY', 'THURSDAY', 'FRIDAY', 'SATURDAY', 'SUNDAY'];
const TIMEZONES = ['Asia/Kolkata', 'UTC', 'Asia/Dubai', 'Europe/London'];
const DATE_PRESETS = [
  { value: 'TODAY', label: 'Today' },
  { value: 'YESTERDAY', label: 'Yesterday' },
  { value: 'LAST_7_DAYS', label: 'Last 7 Days' },
  { value: 'CURRENT_MONTH', label: 'Current Month (MTD)' },
  { value: 'PREVIOUS_MONTH', label: 'Previous Month' },
  { value: 'ALL_TIME', label: 'All Time' },
  { value: 'CUSTOM', label: 'Custom Date Range' },
];

const WIZARD_STEPS = [
  { id: 1, label: 'Basic Details' },
  { id: 2, label: 'Select Reports' },
  { id: 3, label: 'Report Filters' },
  { id: 4, label: 'Recipients' },
  { id: 5, label: 'Frequency & Timing' },
  { id: 6, label: 'Preview & Test' },
  { id: 7, label: 'Activate' },
];

const STATUS_BADGE_MAP = {
  ACTIVE: { bg: '#dcfce7', color: '#166534', label: 'Active' },
  DRAFT: { bg: '#e2e8f0', color: '#334155', label: 'Draft' },
  PAUSED: { bg: '#fef3c7', color: '#92400e', label: 'Paused' },
  FAILED: { bg: '#fee2e2', color: '#991b1b', label: 'Failed' },
};

const emptyFormState = () => {
  const todayStr = new Date().toISOString().split('T')[0];
  return {
    name: '',
    description: '',
    email_subject: '',
    email_message: 'Please find attached the scheduled HERO Portal operational reports.',
    frequency_type: 'DAILY',
    frequency_config: { interval: 1, weekdays: ['MONDAY'], day_of_month: 1, unit: 'DAYS' },
    start_date: todayStr,
    end_date: '',
    execution_time: '08:00',
    timezone: 'Asia/Kolkata',
    default_export_format: 'XLSX',
    status: 'DRAFT',
    reports: [],
    recipients: [],
  };
};

const formatDateTimeIst = (val) => {
  if (!val) return '—';
  try {
    return new Date(val).toLocaleString('en-IN', {
      timeZone: 'Asia/Kolkata',
      day: '2-digit',
      month: 'short',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return val;
  }
};

export const EmailSchedulerPage = ({ embedded = false }) => {
  const { user: currentUser } = useAuth();

  const [stats, setStats] = useState({
    total_schedules: 0,
    active_schedules: 0,
    paused_schedules: 0,
    failed_schedules: 0,
  });
  const [schedules, setSchedules] = useState([]);
  const [groupedReports, setGroupedReports] = useState([]);
  const [filterOptions, setFilterOptions] = useState({});
  const [recipientUsers, setRecipientUsers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [registryLoading, setRegistryLoading] = useState(false);
  const [registryError, setRegistryError] = useState('');
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [toast, setToast] = useState(null);

  // Modal / Wizard state
  const [wizardOpen, setWizardOpen] = useState(false);
  const [wizardStep, setWizardStep] = useState(1);
  const [editingId, setEditingId] = useState(null);
  const [form, setForm] = useState(emptyFormState);
  const [saving, setSaving] = useState(false);

  // Step 4 recipient controls
  const [userSearch, setUserSearch] = useState('');
  const [selectedUserType, setSelectedUserType] = useState('TO');
  const [externalEmail, setExternalEmail] = useState('');
  const [externalName, setExternalName] = useState('');
  const [externalType, setExternalType] = useState('TO');

  // Step 6 preview & test
  const [previewData, setPreviewData] = useState(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [testEmailAddr, setTestEmailAddr] = useState(currentUser?.email || '');
  const [sendingTest, setSendingTest] = useState(false);

  // Detail modal
  const [detailSchedule, setDetailSchedule] = useState(null);

  const showNotice = (message, type = 'success') => {
    setToast({ message, type });
    setTimeout(() => setToast(null), 4000);
  };

  const loadRegistry = useCallback(async () => {
    setRegistryLoading(true);
    setRegistryError('');
    try {
      const regRes = await reportSchedulerService.getRegistry();
      const regData = regRes?.data || regRes || {};
      let groups = Array.isArray(regData.grouped_reports) ? regData.grouped_reports : [];
      if (groups.length === 0 && Array.isArray(regData.reports) && regData.reports.length > 0) {
        const byCat = new Map();
        regData.reports.forEach((rep) => {
          const cat = rep.category || 'OTHER';
          if (!byCat.has(cat)) byCat.set(cat, []);
          byCat.get(cat).push(rep);
        });
        groups = Array.from(byCat.entries()).map(([category, reports]) => ({ category, reports }));
      }
      setGroupedReports(groups);
      setFilterOptions(regData.filter_options || {});
      setRecipientUsers(regData.recipient_users || []);
    } catch (err) {
      const msg = extractErrorMessage(err);
      setRegistryError(msg);
      showNotice(msg, 'error');
    } finally {
      setRegistryLoading(false);
    }
  }, []);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      await loadRegistry();
      const schedRes = await reportSchedulerService.getSchedules({ status: statusFilter, search });
      const schedData = schedRes?.data || schedRes || {};
      setStats(schedData.stats || {});
      setSchedules(schedData.schedules || []);
    } catch (err) {
      showNotice(extractErrorMessage(err), 'error');
    } finally {
      setLoading(false);
    }
  }, [loadRegistry, statusFilter, search]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const flatReports = useMemo(
    () => groupedReports.flatMap((g) => g.reports || []),
    [groupedReports]
  );

  const reportById = useMemo(() => {
    const m = {};
    flatReports.forEach((r) => {
      m[r.report_id] = r;
    });
    return m;
  }, [flatReports]);

  const openCreateWizard = () => {
    setEditingId(null);
    setForm(emptyFormState());
    setPreviewData(null);
    setTestEmailAddr(currentUser?.email || '');
    setWizardStep(1);
    setWizardOpen(true);
    if (groupedReports.length === 0) {
      loadRegistry();
    }
  };

  const openEditWizard = (sched) => {
    if (groupedReports.length === 0) {
      loadRegistry();
    }
    setEditingId(sched.id);
    setForm({
      name: sched.name || '',
      description: sched.description || '',
      email_subject: sched.email_subject || '',
      email_message: sched.email_message || '',
      frequency_type: sched.frequency_type || 'DAILY',
      frequency_config: {
        interval: 1,
        weekdays: ['MONDAY'],
        day_of_month: 1,
        unit: 'DAYS',
        ...(sched.frequency_config || {}),
      },
      start_date: sched.start_date || new Date().toISOString().split('T')[0],
      end_date: sched.end_date || '',
      execution_time: String(sched.execution_time || '08:00').slice(0, 5),
      timezone: sched.timezone || 'Asia/Kolkata',
      default_export_format: sched.default_export_format || 'XLSX',
      status: sched.status || 'DRAFT',
      reports: (sched.reports || []).map((r) => ({
        report_id: r.report_id,
        export_format: r.export_format || 'XLSX',
        filter_config: { ...(r.filter_config || {}) },
        date_range_preset: r.date_range_preset || 'YESTERDAY',
        custom_start_date: r.custom_start_date || '',
        custom_end_date: r.custom_end_date || '',
        delivery_mode: r.delivery_mode || 'AUTO',
      })),
      recipients: (sched.recipients || []).map((rec) => ({
        recipient_type: rec.recipient_type || 'TO',
        user_id: rec.user_id || null,
        email: rec.email,
        full_name: rec.full_name || rec.username || rec.email,
        is_external: rec.is_external,
      })),
    });
    setPreviewData(null);
    setTestEmailAddr(currentUser?.email || '');
    setWizardStep(1);
    setWizardOpen(true);
  };

  const toggleReportSelection = (report) => {
    setForm((prev) => {
      const exists = prev.reports.some((r) => r.report_id === report.report_id);
      if (exists) {
        return { ...prev, reports: prev.reports.filter((r) => r.report_id !== report.report_id) };
      }
      const defFmt = report.supported_formats?.includes(prev.default_export_format)
        ? prev.default_export_format
        : (report.supported_formats?.[0] || 'XLSX');
      const defRange = report.date_range_options?.includes('YESTERDAY')
        ? 'YESTERDAY'
        : (report.date_range_options?.[0] || 'ALL_TIME');
      return {
        ...prev,
        reports: [
          ...prev.reports,
          {
            report_id: report.report_id,
            export_format: defFmt,
            filter_config: {},
            date_range_preset: defRange,
            custom_start_date: '',
            custom_end_date: '',
            delivery_mode: 'AUTO',
          },
        ],
      };
    });
  };

  const updateReportConfig = (reportId, patch) => {
    setForm((prev) => ({
      ...prev,
      reports: prev.reports.map((r) => (r.report_id === reportId ? { ...r, ...patch } : r)),
    }));
  };

  const updateReportFilter = (reportId, key, val) => {
    setForm((prev) => ({
      ...prev,
      reports: prev.reports.map((r) =>
        r.report_id === reportId
          ? { ...r, filter_config: { ...(r.filter_config || {}), [key]: val } }
          : r
      ),
    }));
  };

  const addHeroUserRecipient = (u) => {
    setForm((prev) => {
      const exists = prev.recipients.some(
        (rec) => rec.email.toLowerCase() === u.email.toLowerCase() && rec.recipient_type === selectedUserType
      );
      if (exists) return prev;
      return {
        ...prev,
        recipients: [
          ...prev.recipients,
          {
            recipient_type: selectedUserType,
            user_id: u.id,
            email: u.email,
            full_name: u.full_name,
            is_external: false,
          },
        ],
      };
    });
  };

  const addExternalRecipient = () => {
    const rawEntries = externalEmail
      .split(/[\s,;]+/)
      .map((s) => s.trim().toLowerCase())
      .filter(Boolean);
    if (rawEntries.length === 0) {
      showNotice('Enter at least one valid email address.', 'error');
      return;
    }
    const invalid = rawEntries.filter((e) => !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(e));
    if (invalid.length > 0) {
      showNotice(`Invalid email address: ${invalid.join(', ')}`, 'error');
      return;
    }
    setForm((prev) => {
      const nextRecipients = [...prev.recipients];
      rawEntries.forEach((email) => {
        const exists = nextRecipients.some(
          (rec) => rec.email.toLowerCase() === email && rec.recipient_type === externalType
        );
        if (!exists) {
          nextRecipients.push({
            recipient_type: externalType,
            user_id: null,
            email,
            full_name: rawEntries.length === 1 && externalName.trim() ? externalName.trim() : email,
            is_external: true,
          });
        }
      });
      return {
        ...prev,
        recipients: nextRecipients,
      };
    });
    setExternalEmail('');
    setExternalName('');
  };

  const removeRecipient = (idx) => {
    setForm((prev) => ({
      ...prev,
      recipients: prev.recipients.filter((_, i) => i !== idx),
    }));
  };

  const loadPreview = async () => {
    setPreviewLoading(true);
    try {
      const res = await reportSchedulerService.previewEmail(form);
      setPreviewData(res?.data || res);
    } catch (err) {
      showNotice(extractErrorMessage(err), 'error');
    } finally {
      setPreviewLoading(false);
    }
  };

  useEffect(() => {
    if (wizardOpen && (wizardStep === 5 || wizardStep === 6)) {
      loadPreview();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wizardOpen, wizardStep]);

  const handleSaveSchedule = async (targetStatus) => {
    setSaving(true);
    try {
      const payload = {
        ...form,
        end_date: form.end_date || null,
        status: targetStatus,
      };
      if (editingId) {
        await reportSchedulerService.updateSchedule(editingId, payload);
        showNotice(`Schedule "${form.name}" updated (${targetStatus}).`);
      } else {
        const res = await reportSchedulerService.createSchedule(payload);
        const created = res?.data || res;
        if (created?.id) setEditingId(created.id);
        showNotice(`Schedule "${form.name}" saved (${targetStatus}).`);
      }
      setWizardOpen(false);
      loadAll();
    } catch (err) {
      showNotice(extractErrorMessage(err), 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleSendTestEmail = async () => {
    if (!testEmailAddr.trim()) {
      showNotice('Enter a test email recipient.', 'error');
      return;
    }
    setSendingTest(true);
    try {
      let sid = editingId;
      if (!sid) {
        const savedRes = await reportSchedulerService.createSchedule({
          ...form,
          end_date: form.end_date || null,
          status: 'DRAFT',
        });
        sid = (savedRes?.data || savedRes)?.id;
        setEditingId(sid);
      } else {
        await reportSchedulerService.updateSchedule(sid, {
          ...form,
          end_date: form.end_date || null,
          status: form.status || 'DRAFT',
        });
      }
      await reportSchedulerService.sendTestEmail(sid, testEmailAddr.trim());
      showNotice(`Test email dispatched to ${testEmailAddr.trim()}.`);
    } catch (err) {
      showNotice(extractErrorMessage(err), 'error');
    } finally {
      setSendingTest(false);
    }
  };

  const handleRowAction = async (sched, action) => {
    try {
      if (action === 'pause') {
        await reportSchedulerService.pauseSchedule(sched.id);
        showNotice(`Paused "${sched.name}".`);
      } else if (action === 'resume') {
        await reportSchedulerService.resumeSchedule(sched.id);
        showNotice(`Resumed "${sched.name}".`);
      } else if (action === 'duplicate') {
        await reportSchedulerService.duplicateSchedule(sched.id);
        showNotice(`Duplicated "${sched.name}" as Draft.`);
      } else if (action === 'send-now') {
        await reportSchedulerService.sendNow(sched.id, false);
        showNotice(`Manual delivery queued for "${sched.name}".`);
      } else if (action === 'delete') {
        if (!window.confirm(`Delete schedule "${sched.name}"?`)) return;
        await reportSchedulerService.deleteSchedule(sched.id);
        showNotice(`Deleted "${sched.name}".`);
      }
      loadAll();
    } catch (err) {
      showNotice(extractErrorMessage(err), 'error');
    }
  };

  const filteredDirectoryUsers = useMemo(() => {
    const q = userSearch.trim().toLowerCase();
    return recipientUsers.filter((u) => {
      if (!q) return true;
      return (
        u.username?.toLowerCase().includes(q)
        || u.full_name?.toLowerCase().includes(q)
        || u.email?.toLowerCase().includes(q)
        || u.role?.toLowerCase().includes(q)
      );
    });
  }, [recipientUsers, userSearch]);

  const validateStep = (step) => {
    if (step === 1 && !form.name.trim()) {
      showNotice('Please enter a Schedule Name.', 'error');
      return false;
    }
    if (step === 2 && form.reports.length === 0) {
      showNotice('Select at least one report to continue.', 'error');
      return false;
    }
    if (step === 4 && form.recipients.length === 0) {
      showNotice('Select at least one recipient to continue.', 'error');
      return false;
    }
    return true;
  };

  const renderFilterInput = (sr, flt) => {
    const val = (sr.filter_config || {})[flt.key] || '';
    if (flt.type === 'text') {
      return (
        <input
          type="text"
          className="field-input"
          placeholder={`Filter by ${flt.label}`}
          value={val}
          onChange={(e) => updateReportFilter(sr.report_id, flt.key, e.target.value)}
        />
      );
    }
    if (flt.type === 'static_select') {
      return (
        <select
          className="field-input"
          value={val}
          onChange={(e) => updateReportFilter(sr.report_id, flt.key, e.target.value)}
        >
          <option value="">All</option>
          {(flt.options || []).map((opt) => (
            <option key={opt} value={opt}>{opt}</option>
          ))}
        </select>
      );
    }
    const opts = filterOptions[flt.options_source] || [];
    return (
      <select
        className="field-input"
        value={val}
        onChange={(e) => updateReportFilter(sr.report_id, flt.key, e.target.value)}
      >
        <option value="">All {flt.label}</option>
        {opts.map((opt) => (
          <option key={opt.value} value={opt.value}>{opt.label}</option>
        ))}
      </select>
    );
  };

  return (
    <div className={embedded ? '' : 'screen-container'}>
      {embedded ? (
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px', marginBottom: '16px' }}>
          <div>
            <h2 style={{ margin: 0, fontSize: '1.15rem', fontWeight: 700, color: '#0f172a' }}>Report Email Scheduler</h2>
            <p style={{ margin: '2px 0 0', fontSize: '0.84rem', color: 'var(--text-muted)' }}>
              Configure automated multi-report delivery schedules across HERO modules
            </p>
          </div>
          <div style={{ display: 'flex', gap: '8px' }}>
            <button type="button" className="btn-secondary" onClick={loadAll}>
              <LucideRefreshCw size={14} /> Refresh
            </button>
            <button type="button" className="btn-primary" onClick={openCreateWizard}>
              <LucidePlus size={14} /> Create Schedule
            </button>
          </div>
        </div>
      ) : (
        <PageHeader
          title="Report Email Scheduler"
          subtitle="Configure automated multi-report delivery schedules across HERO modules"
          actions={
            <div style={{ display: 'flex', gap: '8px' }}>
              <button type="button" className="btn-secondary" onClick={loadAll}>
                <LucideRefreshCw size={14} /> Refresh
              </button>
              <button type="button" className="btn-primary" onClick={openCreateWizard}>
                <LucidePlus size={14} /> Create Schedule
              </button>
            </div>
          }
        />
      )}

      {toast && (
        <div
          className="app-card"
          style={{
            position: 'fixed',
            top: '20px',
            right: '20px',
            zIndex: 1200,
            maxWidth: '460px',
            padding: '10px 14px',
            boxShadow: '0 10px 25px rgba(15, 23, 42, 0.18)',
            borderLeft: `4px solid ${toast.type === 'error' ? '#dc2626' : '#16a34a'}`,
            background: toast.type === 'error' ? '#fef2f2' : '#f0fdf4',
            color: toast.type === 'error' ? '#991b1b' : '#166534',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: '12px',
          }}
        >
          <span style={{ fontSize: '0.85rem', fontWeight: 500 }}>{toast.message}</span>
          <button type="button" onClick={() => setToast(null)} style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'inherit' }}>
            <LucideX size={14} />
          </button>
        </div>
      )}

      {/* KPI Cards */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))', gap: '12px', marginBottom: '16px' }}>
        <div className="app-card" style={{ padding: '14px 16px' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>TOTAL SCHEDULES</div>
          <div style={{ fontSize: '1.6rem', fontWeight: 800, color: '#0F2C59', marginTop: '4px' }}>{stats.total_schedules || 0}</div>
        </div>
        <div className="app-card" style={{ padding: '14px 16px' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>ACTIVE SCHEDULES</div>
          <div style={{ fontSize: '1.6rem', fontWeight: 800, color: '#16a34a', marginTop: '4px' }}>{stats.active_schedules || 0}</div>
        </div>
        <div className="app-card" style={{ padding: '14px 16px' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>PAUSED SCHEDULES</div>
          <div style={{ fontSize: '1.6rem', fontWeight: 800, color: '#d97706', marginTop: '4px' }}>{stats.paused_schedules || 0}</div>
        </div>
        <div className="app-card" style={{ padding: '14px 16px' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>FAILED SCHEDULES</div>
          <div style={{ fontSize: '1.6rem', fontWeight: 800, color: '#dc2626', marginTop: '4px' }}>{stats.failed_schedules || 0}</div>
        </div>
      </div>

      {/* Filter Bar */}
      <div className="app-card" style={{ padding: '12px 14px', marginBottom: '14px', display: 'flex', gap: '10px', flexWrap: 'wrap', alignItems: 'center' }}>
        <input
          type="text"
          className="field-input"
          placeholder="Search schedule name, subject, or recipient..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          style={{ maxWidth: '320px', flex: '1 1 220px' }}
        />
        <select
          className="field-input"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          style={{ maxWidth: '180px' }}
        >
          <option value="ALL">All Statuses</option>
          <option value="ACTIVE">Active</option>
          <option value="DRAFT">Draft</option>
          <option value="PAUSED">Paused</option>
          <option value="FAILED">Failed</option>
        </select>
      </div>

      {/* Schedule Table */}
      <div className="app-card" style={{ overflowX: 'auto' }}>
        <table className="data-table">
          <thead>
            <tr>
              <th>Schedule Name</th>
              <th>Selected Reports</th>
              <th>Recipients</th>
              <th>Frequency</th>
              <th>Next Run</th>
              <th>Last Run</th>
              <th>Status</th>
              <th>Created By</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td colSpan={9} style={{ textAlign: 'center', padding: '28px' }}>Loading schedules...</td></tr>
            ) : schedules.length === 0 ? (
              <tr>
                <td colSpan={9} style={{ textAlign: 'center', padding: '32px', color: 'var(--text-muted)' }}>
                  No report email schedules found. Click &ldquo;Create Schedule&rdquo; to set up your first automated report distribution.
                </td>
              </tr>
            ) : (
              schedules.map((s) => {
                const badge = STATUS_BADGE_MAP[s.status] || STATUS_BADGE_MAP.DRAFT;
                return (
                  <tr key={s.id}>
                    <td>
                      <div style={{ fontWeight: 700, color: '#0F2C59' }}>{s.name}</div>
                      <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>{s.email_subject}</div>
                    </td>
                    <td>
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '4px' }}>
                        {(s.reports || []).slice(0, 3).map((r) => (
                          <span key={r.id} style={{ fontSize: '0.72rem', background: '#eff6ff', color: '#1e40af', padding: '2px 6px', borderRadius: '4px' }}>
                            {r.report_name} ({r.export_format})
                          </span>
                        ))}
                        {(s.reports || []).length > 3 && (
                          <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>+{s.reports.length - 3} more</span>
                        )}
                      </div>
                    </td>
                    <td>
                      <div style={{ fontSize: '0.8rem' }}>{s.recipient_count} recipient{s.recipient_count === 1 ? '' : 's'}</div>
                      <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
                        {(s.recipients || []).slice(0, 2).map((r) => r.email).join(', ')}
                      </div>
                    </td>
                    <td>
                      <div style={{ fontWeight: 600, fontSize: '0.8rem' }}>{s.frequency_type}</div>
                      <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
                        {String(s.execution_time || '').slice(0, 5)} {s.timezone}
                      </div>
                    </td>
                    <td style={{ fontSize: '0.78rem' }}>{formatDateTimeIst(s.next_run_at)}</td>
                    <td style={{ fontSize: '0.78rem' }}>{formatDateTimeIst(s.last_run_at)}</td>
                    <td>
                      <span style={{ fontSize: '0.73rem', fontWeight: 700, padding: '3px 8px', borderRadius: '10px', background: badge.bg, color: badge.color }}>
                        {badge.label}
                      </span>
                    </td>
                    <td style={{ fontSize: '0.8rem' }}>{s.created_by_name}</td>
                    <td>
                      <div style={{ display: 'flex', gap: '4px', flexWrap: 'wrap' }}>
                        <button type="button" className="btn-secondary" style={{ padding: '4px 7px' }} title="View" onClick={() => setDetailSchedule(s)}>
                          <LucideEye size={13} />
                        </button>
                        <button type="button" className="btn-secondary" style={{ padding: '4px 7px' }} title="Edit" onClick={() => openEditWizard(s)}>
                          <LucideEdit3 size={13} />
                        </button>
                        <button type="button" className="btn-secondary" style={{ padding: '4px 7px' }} title="Duplicate" onClick={() => handleRowAction(s, 'duplicate')}>
                          <LucideCopy size={13} />
                        </button>
                        {s.status === 'ACTIVE' ? (
                          <button type="button" className="btn-secondary" style={{ padding: '4px 7px' }} title="Pause" onClick={() => handleRowAction(s, 'pause')}>
                            <LucidePause size={13} />
                          </button>
                        ) : (
                          <button type="button" className="btn-secondary" style={{ padding: '4px 7px' }} title="Resume / Activate" onClick={() => handleRowAction(s, 'resume')}>
                            <LucidePlay size={13} />
                          </button>
                        )}
                        <button type="button" className="btn-primary" style={{ padding: '4px 8px', fontSize: '0.75rem' }} title="Send Now" onClick={() => handleRowAction(s, 'send-now')}>
                          <LucideSend size={12} /> Send
                        </button>
                        <button type="button" className="btn-secondary" style={{ padding: '4px 7px', color: '#dc2626' }} title="Delete" onClick={() => handleRowAction(s, 'delete')}>
                          <LucideTrash2 size={13} />
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {/* View Detail Modal */}
      {detailSchedule && (
        <div
          style={{ position: 'fixed', inset: 0, background: 'rgba(15, 23, 42, 0.55)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000, padding: '16px' }}
          onClick={() => setDetailSchedule(null)}
        >
          <div className="app-card" style={{ maxWidth: '680px', width: '95%', maxHeight: '85vh', overflowY: 'auto', padding: '20px' }} onClick={(e) => e.stopPropagation()}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px' }}>
              <h3 style={{ margin: 0 }}>{detailSchedule.name}</h3>
              <button type="button" onClick={() => setDetailSchedule(null)} style={{ background: 'none', border: 'none', cursor: 'pointer' }}><LucideX size={18} /></button>
            </div>
            <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>{detailSchedule.description || 'No description'}</p>
            <div style={{ fontSize: '0.82rem', display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px', marginBottom: '14px' }}>
              <div><strong>Subject:</strong> {detailSchedule.email_subject}</div>
              <div><strong>Status:</strong> {detailSchedule.status}</div>
              <div><strong>Frequency:</strong> {detailSchedule.frequency_type} ({String(detailSchedule.execution_time || '').slice(0, 5)} {detailSchedule.timezone})</div>
              <div><strong>Next Run:</strong> {formatDateTimeIst(detailSchedule.next_run_at)}</div>
            </div>
            <h4 style={{ fontSize: '0.85rem', marginBottom: '6px' }}>Configured Reports ({detailSchedule.reports?.length || 0})</h4>
            <ul style={{ fontSize: '0.82rem', paddingLeft: '18px', marginBottom: '14px' }}>
              {(detailSchedule.reports || []).map((r) => (
                <li key={r.id}><strong>{r.report_name}</strong> — {r.export_format} | Period: {r.date_range_preset}</li>
              ))}
            </ul>
            <h4 style={{ fontSize: '0.85rem', marginBottom: '6px' }}>Recipients ({detailSchedule.recipients?.length || 0})</h4>
            <ul style={{ fontSize: '0.82rem', paddingLeft: '18px' }}>
              {(detailSchedule.recipients || []).map((r) => (
                <li key={r.id}>[{r.recipient_type}] {r.full_name ? `${r.full_name} — ` : ''}{r.email} {r.is_external ? '(External)' : ''}</li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {/* 7-Step Create / Edit Schedule Wizard */}
      {wizardOpen && (
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(15, 23, 42, 0.55)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000, padding: '16px' }}>
          <div className="app-card" style={{ maxWidth: '940px', width: '96%', maxHeight: '92vh', display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>
            {/* Wizard Header */}
            <div style={{ padding: '16px 20px', borderBottom: '1px solid var(--border)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <div>
                <h2 style={{ margin: 0, fontSize: '1.1rem', color: '#0F2C59' }}>
                  {editingId ? 'Edit Report Email Schedule' : 'Create Report Email Schedule'}
                </h2>
                <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                  Step {wizardStep} of 7 — {WIZARD_STEPS[wizardStep - 1]?.label}
                </div>
              </div>
              <button type="button" onClick={() => setWizardOpen(false)} style={{ background: 'none', border: 'none', cursor: 'pointer' }}>
                <LucideX size={18} />
              </button>
            </div>

            {/* Stepper Strip */}
            <div style={{ display: 'flex', gap: '4px', padding: '10px 20px', background: '#f8fafc', borderBottom: '1px solid var(--border)', overflowX: 'auto' }}>
              {WIZARD_STEPS.map((st) => {
                const active = wizardStep === st.id;
                const done = wizardStep > st.id;
                return (
                  <button
                    key={st.id}
                    type="button"
                    onClick={() => st.id < wizardStep && setWizardStep(st.id)}
                    style={{
                      padding: '6px 10px',
                      borderRadius: '6px',
                      border: active ? '1px solid #0F2C59' : '1px solid var(--border)',
                      background: active ? '#0F2C59' : done ? '#dbeafe' : '#ffffff',
                      color: active ? '#ffffff' : done ? '#1e40af' : '#475569',
                      fontSize: '0.74rem',
                      fontWeight: 600,
                      whiteSpace: 'nowrap',
                      cursor: st.id <= wizardStep ? 'pointer' : 'default',
                    }}
                  >
                    {st.id}. {st.label}
                  </button>
                );
              })}
            </div>

            {/* Step Body */}
            <div style={{ padding: '20px', overflowY: 'auto', flex: 1 }}>
              {wizardStep === 1 && (
                <div style={{ display: 'grid', gap: '14px' }}>
                  <div>
                    <label className="field-label">Schedule Name *</label>
                    <input
                      type="text"
                      className="field-input"
                      placeholder="e.g. Daily Morning Execution & Fuel Digest"
                      value={form.name}
                      onChange={(e) => setForm({ ...form, name: e.target.value })}
                    />
                  </div>
                  <div>
                    <label className="field-label">Description</label>
                    <input
                      type="text"
                      className="field-input"
                      placeholder="Short note on audience and purpose"
                      value={form.description}
                      onChange={(e) => setForm({ ...form, description: e.target.value })}
                    />
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: '2fr 1fr', gap: '12px' }}>
                    <div>
                      <label className="field-label">Email Subject *</label>
                      <input
                        type="text"
                        className="field-input"
                        placeholder="e.g. HERO Daily Execution Summary"
                        value={form.email_subject}
                        onChange={(e) => setForm({ ...form, email_subject: e.target.value })}
                      />
                    </div>
                    <div>
                      <label className="field-label">Default Export Format</label>
                      <select
                        className="field-input"
                        value={form.default_export_format}
                        onChange={(e) => setForm({ ...form, default_export_format: e.target.value })}
                      >
                        <option value="XLSX">Excel (.xlsx)</option>
                        <option value="PDF">PDF (.pdf)</option>
                        <option value="CSV">CSV (.csv)</option>
                      </select>
                    </div>
                  </div>
                  <div>
                    <label className="field-label">Email Message</label>
                    <textarea
                      className="field-input"
                      rows={4}
                      value={form.email_message}
                      onChange={(e) => setForm({ ...form, email_message: e.target.value })}
                    />
                  </div>
                </div>
              )}

              {wizardStep === 2 && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                    <div style={{ fontSize: '0.84rem', color: 'var(--text-muted)' }}>
                      Select one or more reports dynamically loaded from HERO Report Registry. Each report maintains independent filters and export format.
                    </div>
                    <button type="button" className="btn-secondary" style={{ padding: '4px 10px', fontSize: '0.75rem' }} onClick={loadRegistry}>
                      <LucideRefreshCw size={13} /> Reload Reports
                    </button>
                  </div>
                  {registryLoading ? (
                    <div style={{ padding: '24px', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.84rem' }}>
                      Loading available reports from HERO Report Registry...
                    </div>
                  ) : registryError ? (
                    <div style={{ padding: '14px', borderRadius: '8px', background: '#fef2f2', border: '1px solid #fecaca', color: '#991b1b', fontSize: '0.82rem' }}>
                      <strong>Could not load reports:</strong> {registryError}
                    </div>
                  ) : groupedReports.length === 0 ? (
                    <div style={{ padding: '24px', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.84rem', border: '1px dashed var(--border)', borderRadius: '8px' }}>
                      No reports available for your account permissions. Click &ldquo;Reload Reports&rdquo; after refreshing your session.
                    </div>
                  ) : null}
                  {groupedReports.map((grp) => (
                    <div key={grp.category}>
                      <h4 style={{ margin: '0 0 8px', fontSize: '0.82rem', textTransform: 'uppercase', color: '#0F2C59', letterSpacing: '0.5px' }}>
                        {grp.category}
                      </h4>
                      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: '10px' }}>
                        {(grp.reports || []).map((rep) => {
                          const selected = form.reports.some((r) => r.report_id === rep.report_id);
                          return (
                            <div
                              key={rep.report_id}
                              onClick={() => toggleReportSelection(rep)}
                              style={{
                                border: selected ? '2px solid #0F2C59' : '1px solid var(--border)',
                                background: selected ? '#f0f7ff' : '#ffffff',
                                borderRadius: '8px',
                                padding: '12px',
                                cursor: 'pointer',
                              }}
                            >
                              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '4px' }}>
                                <strong style={{ fontSize: '0.86rem', color: '#0F172A' }}>{rep.name}</strong>
                                <input type="checkbox" checked={selected} readOnly />
                              </div>
                              <div style={{ fontSize: '0.76rem', color: 'var(--text-muted)', marginBottom: '6px' }}>{rep.description}</div>
                              <div style={{ fontSize: '0.72rem', color: '#005C8A', fontWeight: 600 }}>
                                Formats: {(rep.supported_formats || []).join(', ')}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {wizardStep === 3 && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                  {form.reports.map((sr) => {
                    const meta = reportById[sr.report_id] || {};
                    const filters = meta.available_filters || [];
                    return (
                      <div key={sr.report_id} style={{ border: '1px solid var(--border)', borderRadius: '8px', padding: '14px', background: '#f8fafc' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px', flexWrap: 'wrap', gap: '8px' }}>
                          <div>
                            <strong style={{ color: '#0F2C59', fontSize: '0.9rem' }}>{meta.name || sr.report_id}</strong>
                            <span style={{ marginLeft: '8px', fontSize: '0.72rem', background: '#e2e8f0', padding: '2px 6px', borderRadius: '4px' }}>
                              {meta.category}
                            </span>
                          </div>
                          <div style={{ display: 'flex', gap: '8px' }}>
                            <select
                              className="field-input"
                              style={{ width: 'auto', fontSize: '0.78rem' }}
                              value={sr.export_format}
                              onChange={(e) => updateReportConfig(sr.report_id, { export_format: e.target.value })}
                            >
                              {(meta.supported_formats || ['XLSX', 'PDF', 'CSV']).map((fmt) => (
                                <option key={fmt} value={fmt}>{fmt}</option>
                              ))}
                            </select>
                            <select
                              className="field-input"
                              style={{ width: 'auto', fontSize: '0.78rem' }}
                              value={sr.delivery_mode}
                              onChange={(e) => updateReportConfig(sr.report_id, { delivery_mode: e.target.value })}
                            >
                              <option value="AUTO">Auto (Attachment / Link)</option>
                              <option value="ATTACHMENT">Email Attachment</option>
                              <option value="LINK">Secure Download Link</option>
                            </select>
                          </div>
                        </div>

                        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '10px' }}>
                          <div>
                            <label className="field-label" style={{ fontSize: '0.75rem' }}>Date Range</label>
                            <select
                              className="field-input"
                              value={sr.date_range_preset}
                              onChange={(e) => updateReportConfig(sr.report_id, { date_range_preset: e.target.value })}
                            >
                              {DATE_PRESETS.filter(
                                (p) => !(meta.date_range_options?.length) || meta.date_range_options.includes(p.value)
                              ).map((p) => (
                                <option key={p.value} value={p.value}>{p.label}</option>
                              ))}
                            </select>
                          </div>

                          {sr.date_range_preset === 'CUSTOM' && (
                            <>
                              <div>
                                <label className="field-label" style={{ fontSize: '0.75rem' }}>Custom Start</label>
                                <input
                                  type="date"
                                  className="field-input"
                                  value={sr.custom_start_date || ''}
                                  onChange={(e) => updateReportConfig(sr.report_id, { custom_start_date: e.target.value })}
                                />
                              </div>
                              <div>
                                <label className="field-label" style={{ fontSize: '0.75rem' }}>Custom End</label>
                                <input
                                  type="date"
                                  className="field-input"
                                  value={sr.custom_end_date || ''}
                                  onChange={(e) => updateReportConfig(sr.report_id, { custom_end_date: e.target.value })}
                                />
                              </div>
                            </>
                          )}

                          {filters.map((flt) => (
                            <div key={flt.key}>
                              <label className="field-label" style={{ fontSize: '0.75rem' }}>{flt.label}</label>
                              {renderFilterInput(sr, flt)}
                            </div>
                          ))}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}

              {wizardStep === 4 && (
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '16px' }}>
                  <div>
                    <h4 style={{ margin: '0 0 8px', fontSize: '0.86rem' }}>Add HERO Portal Users</h4>
                    <div style={{ display: 'flex', gap: '6px', marginBottom: '8px' }}>
                      <input
                        type="text"
                        className="field-input"
                        placeholder="Search HERO users by ID, name, email, role..."
                        value={userSearch}
                        onChange={(e) => setUserSearch(e.target.value)}
                      />
                      <select
                        className="field-input"
                        style={{ maxWidth: '90px' }}
                        value={selectedUserType}
                        onChange={(e) => setSelectedUserType(e.target.value)}
                      >
                        <option value="TO">To</option>
                        <option value="CC">CC</option>
                        <option value="BCC">BCC</option>
                      </select>
                    </div>
                    <div style={{ maxHeight: '220px', overflowY: 'auto', border: '1px solid var(--border)', borderRadius: '6px' }}>
                      {filteredDirectoryUsers.map((u) => (
                        <div
                          key={u.id}
                          style={{ padding: '7px 10px', borderBottom: '1px solid var(--border)', display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '0.78rem' }}
                        >
                          <div>
                            <div style={{ fontWeight: 600 }}>{u.full_name} <span style={{ color: '#64748b', fontWeight: 500 }}>({u.username})</span></div>
                            <div style={{ color: 'var(--text-muted)', fontSize: '0.72rem' }}>{u.email} • {u.role}</div>
                          </div>
                          <button type="button" className="btn-secondary" style={{ padding: '3px 8px', fontSize: '0.72rem' }} onClick={() => addHeroUserRecipient(u)}>
                            + Add
                          </button>
                        </div>
                      ))}
                    </div>

                    <h4 style={{ margin: '14px 0 8px', fontSize: '0.86rem' }}>Add External Email Recipient</h4>
                    <div style={{ display: 'grid', gap: '6px' }}>
                      <div style={{ display: 'flex', gap: '6px' }}>
                        <input
                          type="email"
                          className="field-input"
                          placeholder="external@company.com"
                          value={externalEmail}
                          onChange={(e) => setExternalEmail(e.target.value)}
                        />
                        <select
                          className="field-input"
                          style={{ maxWidth: '90px' }}
                          value={externalType}
                          onChange={(e) => setExternalType(e.target.value)}
                        >
                          <option value="TO">To</option>
                          <option value="CC">CC</option>
                          <option value="BCC">BCC</option>
                        </select>
                      </div>
                      <div style={{ display: 'flex', gap: '6px' }}>
                        <input
                          type="text"
                          className="field-input"
                          placeholder="Display name (optional)"
                          value={externalName}
                          onChange={(e) => setExternalName(e.target.value)}
                        />
                        <button type="button" className="btn-primary" onClick={addExternalRecipient}>Add External</button>
                      </div>
                    </div>
                  </div>

                  <div>
                    <h4 style={{ margin: '0 0 8px', fontSize: '0.86rem' }}>Selected Recipients ({form.recipients.length})</h4>
                    <div style={{ border: '1px solid var(--border)', borderRadius: '6px', maxHeight: '340px', overflowY: 'auto' }}>
                      {form.recipients.length === 0 ? (
                        <div style={{ padding: '20px', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.8rem' }}>
                          No recipients added yet.
                        </div>
                      ) : (
                        form.recipients.map((rec, idx) => (
                          <div key={`${rec.recipient_type}-${rec.email}-${idx}`} style={{ padding: '8px 10px', borderBottom: '1px solid var(--border)', display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '0.8rem' }}>
                            <div>
                              <span style={{ fontWeight: 700, fontSize: '0.7rem', padding: '2px 5px', borderRadius: '4px', background: '#e0f2fe', color: '#0369a1', marginRight: '6px' }}>
                                {rec.recipient_type}
                              </span>
                              <strong>{rec.full_name || rec.email}</strong>
                              <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
                                {rec.email} {rec.is_external ? '• External' : '• HERO User'}
                              </div>
                            </div>
                            <button type="button" onClick={() => removeRecipient(idx)} style={{ background: 'none', border: 'none', color: '#dc2626', cursor: 'pointer' }}>
                              <LucideTrash2 size={14} />
                            </button>
                          </div>
                        ))
                      )}
                    </div>
                  </div>
                </div>
              )}

              {wizardStep === 5 && (
                <div style={{ display: 'grid', gap: '14px' }}>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '12px' }}>
                    <div>
                      <label className="field-label">Frequency *</label>
                      <select
                        className="field-input"
                        value={form.frequency_type}
                        onChange={(e) => setForm({ ...form, frequency_type: e.target.value })}
                      >
                        <option value="DAILY">Daily</option>
                        <option value="WEEKLY">Weekly</option>
                        <option value="MONTHLY">Monthly</option>
                        <option value="CUSTOM">Custom Interval</option>
                      </select>
                    </div>
                    <div>
                      <label className="field-label">Execution Time *</label>
                      <input
                        type="time"
                        className="field-input"
                        value={form.execution_time}
                        onChange={(e) => setForm({ ...form, execution_time: e.target.value })}
                      />
                    </div>
                    <div>
                      <label className="field-label">Timezone *</label>
                      <select
                        className="field-input"
                        value={form.timezone}
                        onChange={(e) => setForm({ ...form, timezone: e.target.value })}
                      >
                        {TIMEZONES.map((tz) => (
                          <option key={tz} value={tz}>{tz}</option>
                        ))}
                      </select>
                    </div>
                  </div>

                  {form.frequency_type === 'DAILY' && (
                    <div style={{ maxWidth: '220px' }}>
                      <label className="field-label">Repeat Every (Days)</label>
                      <input
                        type="number"
                        min={1}
                        max={365}
                        className="field-input"
                        value={form.frequency_config.interval || 1}
                        onChange={(e) =>
                          setForm({
                            ...form,
                            frequency_config: { ...form.frequency_config, interval: Number(e.target.value || 1) },
                          })
                        }
                      />
                    </div>
                  )}

                  {form.frequency_type === 'WEEKLY' && (
                    <div>
                      <label className="field-label">Select Weekdays</label>
                      <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                        {WEEKDAYS.map((day) => {
                          const active = (form.frequency_config.weekdays || []).includes(day);
                          return (
                            <button
                              key={day}
                              type="button"
                              onClick={() => {
                                const cur = form.frequency_config.weekdays || [];
                                const next = active ? cur.filter((d) => d !== day) : [...cur, day];
                                setForm({
                                  ...form,
                                  frequency_config: { ...form.frequency_config, weekdays: next },
                                });
                              }}
                              style={{
                                padding: '6px 10px',
                                borderRadius: '6px',
                                border: active ? '1px solid #0F2C59' : '1px solid var(--border)',
                                background: active ? '#0F2C59' : '#ffffff',
                                color: active ? '#ffffff' : '#334155',
                                fontSize: '0.75rem',
                                fontWeight: 600,
                                cursor: 'pointer',
                              }}
                            >
                              {day.slice(0, 3)}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {form.frequency_type === 'MONTHLY' && (
                    <div style={{ maxWidth: '260px' }}>
                      <label className="field-label">Day of Month (1–31)</label>
                      <input
                        type="number"
                        min={1}
                        max={31}
                        className="field-input"
                        value={form.frequency_config.day_of_month || 1}
                        onChange={(e) =>
                          setForm({
                            ...form,
                            frequency_config: { ...form.frequency_config, day_of_month: Number(e.target.value || 1) },
                          })
                        }
                      />
                      <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)', marginTop: '4px' }}>
                        Shorter months automatically run on the last calendar day of the month.
                      </div>
                    </div>
                  )}

                  {form.frequency_type === 'CUSTOM' && (
                    <div style={{ display: 'flex', gap: '10px', maxWidth: '340px' }}>
                      <div style={{ flex: 1 }}>
                        <label className="field-label">Every</label>
                        <input
                          type="number"
                          min={1}
                          max={365}
                          className="field-input"
                          value={form.frequency_config.interval || 1}
                          onChange={(e) =>
                            setForm({
                              ...form,
                              frequency_config: { ...form.frequency_config, interval: Number(e.target.value || 1) },
                            })
                          }
                        />
                      </div>
                      <div style={{ flex: 1 }}>
                        <label className="field-label">Unit</label>
                        <select
                          className="field-input"
                          value={form.frequency_config.unit || 'DAYS'}
                          onChange={(e) =>
                            setForm({
                              ...form,
                              frequency_config: { ...form.frequency_config, unit: e.target.value },
                            })
                          }
                        >
                          <option value="DAYS">Days</option>
                          <option value="WEEKS">Weeks</option>
                        </select>
                      </div>
                    </div>
                  )}

                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px' }}>
                    <div>
                      <label className="field-label">Start Date *</label>
                      <input
                        type="date"
                        className="field-input"
                        value={form.start_date}
                        onChange={(e) => setForm({ ...form, start_date: e.target.value })}
                      />
                    </div>
                    <div>
                      <label className="field-label">End Date (optional)</label>
                      <input
                        type="date"
                        className="field-input"
                        value={form.end_date || ''}
                        onChange={(e) => setForm({ ...form, end_date: e.target.value })}
                      />
                    </div>
                  </div>

                  {previewData?.next_run_at && (
                    <div style={{ padding: '10px 12px', background: '#eff6ff', border: '1px solid #bfdbfe', borderRadius: '6px', fontSize: '0.82rem', color: '#1e3a8a' }}>
                      <LucideClock size={14} style={{ display: 'inline', marginRight: '6px' }} />
                      Next Scheduled Execution: <strong>{formatDateTimeIst(previewData.next_run_at)}</strong>
                    </div>
                  )}
                </div>
              )}

              {wizardStep === 6 && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                  <div style={{ display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap', padding: '12px', background: '#f8fafc', border: '1px solid var(--border)', borderRadius: '8px' }}>
                    <input
                      type="email"
                      className="field-input"
                      style={{ maxWidth: '300px', flex: '1 1 200px' }}
                      placeholder="Test recipient email..."
                      value={testEmailAddr}
                      onChange={(e) => setTestEmailAddr(e.target.value)}
                    />
                    <button type="button" className="btn-primary" disabled={sendingTest} onClick={handleSendTestEmail}>
                      <LucideMail size={14} /> {sendingTest ? 'Sending Test...' : 'Send Test Email'}
                    </button>
                    <button type="button" className="btn-secondary" onClick={loadPreview}>
                      <LucideRefreshCw size={14} /> Refresh Preview
                    </button>
                  </div>
                  {previewLoading ? (
                    <div style={{ padding: '24px', textAlign: 'center' }}>Rendering email template preview...</div>
                  ) : previewData?.html_body ? (
                    <div style={{ border: '1px solid var(--border)', borderRadius: '8px', overflow: 'hidden' }}>
                      <div style={{ padding: '8px 12px', background: '#f1f5f9', fontSize: '0.8rem', borderBottom: '1px solid var(--border)' }}>
                        <strong>Subject:</strong> {previewData.subject}
                      </div>
                      <iframe
                        title="Email Template Preview"
                        srcDoc={previewData.html_body}
                        style={{ width: '100%', height: '340px', border: 'none' }}
                      />
                    </div>
                  ) : null}
                </div>
              )}

              {wizardStep === 7 && (
                <div style={{ display: 'grid', gap: '12px', fontSize: '0.85rem' }}>
                  <div style={{ padding: '14px', background: '#f0fdf4', border: '1px solid #bbf7d0', borderRadius: '8px', color: '#166534' }}>
                    <LucideCheckCircle2 size={16} style={{ display: 'inline', marginRight: '6px' }} />
                    Ready to activate! Review your configuration below or save as Draft to activate later.
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px', padding: '14px', border: '1px solid var(--border)', borderRadius: '8px' }}>
                    <div><strong>Schedule:</strong> {form.name}</div>
                    <div><strong>Frequency:</strong> {form.frequency_type} at {form.execution_time} ({form.timezone})</div>
                    <div><strong>Reports:</strong> {form.reports.map((r) => `${reportById[r.report_id]?.name || r.report_id} (${r.export_format})`).join(', ')}</div>
                    <div><strong>Recipients:</strong> {form.recipients.length} configured</div>
                  </div>
                </div>
              )}
            </div>

            {/* Wizard Footer */}
            <div style={{ padding: '14px 20px', borderTop: '1px solid var(--border)', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '8px' }}>
              <div style={{ display: 'flex', gap: '8px' }}>
                {wizardStep > 1 && (
                  <button type="button" className="btn-secondary" onClick={() => setWizardStep((s) => s - 1)}>
                    <LucideChevronLeft size={14} /> Back
                  </button>
                )}
                <button type="button" className="btn-secondary" disabled={saving || !form.name.trim()} onClick={() => handleSaveSchedule('DRAFT')}>
                  Save as Draft
                </button>
              </div>
              <div style={{ display: 'flex', gap: '8px' }}>
                {wizardStep < 7 ? (
                  <button
                    type="button"
                    className="btn-primary"
                    onClick={() => validateStep(wizardStep) && setWizardStep((s) => s + 1)}
                  >
                    Next <LucideChevronRight size={14} />
                  </button>
                ) : (
                  <button type="button" className="btn-primary" disabled={saving} onClick={() => handleSaveSchedule('ACTIVE')}>
                    <LucideCheckCircle2 size={14} /> {saving ? 'Saving...' : 'Activate Schedule'}
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default EmailSchedulerPage;
