import React, { useCallback, useEffect, useState } from 'react';
import {
  LucideDownload,
  LucideEye,
  LucideRefreshCw,
  LucideRotateCcw,
  LucideX,
} from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { reportSchedulerService } from '../../services/reportSchedulerService';
import { extractErrorMessage } from '../../services/api';

const DELIVERY_BADGES = {
  SENT: { bg: '#dcfce7', color: '#166534', label: 'Sent' },
  FAILED: { bg: '#fee2e2', color: '#991b1b', label: 'Failed' },
  PENDING: { bg: '#fef3c7', color: '#92400e', label: 'Pending' },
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

export const EmailDeliveryHistoryPage = ({ embedded = false }) => {
  const [summary, setSummary] = useState({ total: 0, sent: 0, failed: 0, pending: 0 });
  const [logs, setLogs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [recipientFilter, setRecipientFilter] = useState('');
  const [fromDate, setFromDate] = useState('');
  const [toDate, setToDate] = useState('');
  const [detailLog, setDetailLog] = useState(null);
  const [notice, setNotice] = useState(null);

  const showNotice = (msg, type = 'success') => {
    setNotice({ msg, type });
    setTimeout(() => setNotice(null), 4000);
  };

  const loadHistory = useCallback(async () => {
    setLoading(true);
    try {
      const res = await reportSchedulerService.getDeliveryHistory({
        status: statusFilter,
        recipient: recipientFilter,
        from_date: fromDate || undefined,
        to_date: toDate || undefined,
      });
      const data = res?.data || res || {};
      setSummary(data.summary || { total: 0, sent: 0, failed: 0, pending: 0 });
      setLogs(data.results || []);
    } catch (err) {
      showNotice(extractErrorMessage(err), 'error');
    } finally {
      setLoading(false);
    }
  }, [statusFilter, recipientFilter, fromDate, toDate]);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  const handleRetry = async (log) => {
    try {
      const res = await reportSchedulerService.retryDelivery(log.id);
      const updated = res?.data || res;
      showNotice(`Retry status: ${updated?.delivery_status || 'Done'}.`);
      loadHistory();
      if (detailLog?.id === log.id) setDetailLog(updated);
    } catch (err) {
      showNotice(extractErrorMessage(err), 'error');
    }
  };

  const handleDownload = async (att) => {
    try {
      const blob = await reportSchedulerService.downloadAttachment(att.download_token || att.id);
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = att.file_name || 'hero-report.xlsx';
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);
    } catch (err) {
      showNotice(extractErrorMessage(err), 'error');
    }
  };

  return (
    <div className={embedded ? '' : 'screen-container'}>
      {embedded ? (
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px', marginBottom: '16px' }}>
          <div>
            <h2 style={{ margin: 0, fontSize: '1.15rem', fontWeight: 700, color: '#0f172a' }}>Email Delivery History</h2>
            <p style={{ margin: '2px 0 0', fontSize: '0.84rem', color: 'var(--text-muted)' }}>
              Audit log of scheduled, manual, and test report email dispatches
            </p>
          </div>
          <button type="button" className="btn-secondary" onClick={loadHistory}>
            <LucideRefreshCw size={14} /> Refresh
          </button>
        </div>
      ) : (
        <PageHeader
          title="Email Delivery History"
          subtitle="Audit log of scheduled, manual, and test report email dispatches"
          actions={
            <button type="button" className="btn-secondary" onClick={loadHistory}>
              <LucideRefreshCw size={14} /> Refresh
            </button>
          }
        />
      )}

      {notice && (
        <div
          className="app-card"
          style={{
            padding: '10px 14px',
            marginBottom: '12px',
            borderLeft: `4px solid ${notice.type === 'error' ? '#dc2626' : '#16a34a'}`,
            background: notice.type === 'error' ? '#fef2f2' : '#f0fdf4',
            color: notice.type === 'error' ? '#991b1b' : '#166534',
          }}
        >
          {notice.msg}
        </div>
      )}

      {/* KPI Summary */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))', gap: '12px', marginBottom: '16px' }}>
        <div className="app-card" style={{ padding: '14px 16px' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>TOTAL DISPATCHES</div>
          <div style={{ fontSize: '1.5rem', fontWeight: 800, color: '#0F2C59', marginTop: '4px' }}>{summary.total || 0}</div>
        </div>
        <div className="app-card" style={{ padding: '14px 16px' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>SENT</div>
          <div style={{ fontSize: '1.5rem', fontWeight: 800, color: '#16a34a', marginTop: '4px' }}>{summary.sent || 0}</div>
        </div>
        <div className="app-card" style={{ padding: '14px 16px' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>FAILED</div>
          <div style={{ fontSize: '1.5rem', fontWeight: 800, color: '#dc2626', marginTop: '4px' }}>{summary.failed || 0}</div>
        </div>
        <div className="app-card" style={{ padding: '14px 16px' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>PENDING</div>
          <div style={{ fontSize: '1.5rem', fontWeight: 800, color: '#d97706', marginTop: '4px' }}>{summary.pending || 0}</div>
        </div>
      </div>

      {/* Filters */}
      <div className="app-card" style={{ padding: '12px 14px', marginBottom: '14px', display: 'flex', gap: '10px', flexWrap: 'wrap', alignItems: 'center' }}>
        <select className="field-input" style={{ maxWidth: '160px' }} value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
          <option value="ALL">All Statuses</option>
          <option value="SENT">Sent</option>
          <option value="FAILED">Failed</option>
          <option value="PENDING">Pending</option>
        </select>
        <input
          type="text"
          className="field-input"
          style={{ maxWidth: '260px', flex: '1 1 200px' }}
          placeholder="Filter by recipient email..."
          value={recipientFilter}
          onChange={(e) => setRecipientFilter(e.target.value)}
        />
        <input type="date" className="field-input" style={{ maxWidth: '160px' }} value={fromDate} onChange={(e) => setFromDate(e.target.value)} />
        <input type="date" className="field-input" style={{ maxWidth: '160px' }} value={toDate} onChange={(e) => setToDate(e.target.value)} />
      </div>

      {/* Delivery Table */}
      <div className="app-card" style={{ overflowX: 'auto' }}>
        <table className="data-table">
          <thead>
            <tr>
              <th>Execution Time</th>
              <th>Schedule</th>
              <th>Report</th>
              <th>Recipient</th>
              <th>Period</th>
              <th>Format</th>
              <th>Status</th>
              <th>Retries</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td colSpan={9} style={{ textAlign: 'center', padding: '28px' }}>Loading delivery history...</td></tr>
            ) : logs.length === 0 ? (
              <tr><td colSpan={9} style={{ textAlign: 'center', padding: '28px', color: 'var(--text-muted)' }}>No email delivery logs found.</td></tr>
            ) : (
              logs.map((row) => {
                const badge = DELIVERY_BADGES[row.delivery_status] || DELIVERY_BADGES.PENDING;
                const firstAtt = (row.attachments || [])[0];
                return (
                  <tr key={row.id}>
                    <td style={{ fontSize: '0.78rem' }}>{formatDateTimeIst(row.execution_at)}</td>
                    <td>
                      <div style={{ fontWeight: 600, fontSize: '0.82rem' }}>{row.schedule_name}</div>
                      {row.is_test && <span style={{ fontSize: '0.68rem', color: '#d97706', fontWeight: 700 }}>TEST</span>}
                      {row.is_manual && !row.is_test && <span style={{ fontSize: '0.68rem', color: '#0284c7', fontWeight: 700 }}>MANUAL</span>}
                    </td>
                    <td style={{ fontSize: '0.8rem' }}>{row.report_name}</td>
                    <td>
                      <div style={{ fontSize: '0.8rem' }}>{row.recipient_email}</div>
                      <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>{row.recipient_type}</div>
                    </td>
                    <td style={{ fontSize: '0.78rem' }}>{row.report_period_label || '—'}</td>
                    <td style={{ fontSize: '0.78rem', fontWeight: 600 }}>{row.file_format}</td>
                    <td>
                      <span style={{ fontSize: '0.72rem', fontWeight: 700, padding: '3px 8px', borderRadius: '10px', background: badge.bg, color: badge.color }}>
                        {badge.label}
                      </span>
                    </td>
                    <td style={{ fontSize: '0.8rem' }}>{row.retry_count}</td>
                    <td>
                      <div style={{ display: 'flex', gap: '5px' }}>
                        <button type="button" className="btn-secondary" style={{ padding: '4px 7px' }} title="View Details" onClick={() => setDetailLog(row)}>
                          <LucideEye size={13} />
                        </button>
                        {firstAtt && (
                          <button type="button" className="btn-secondary" style={{ padding: '4px 7px' }} title="Download Generated Report" onClick={() => handleDownload(firstAtt)}>
                            <LucideDownload size={13} />
                          </button>
                        )}
                        {row.delivery_status === 'FAILED' && (
                          <button type="button" className="btn-primary" style={{ padding: '4px 8px', fontSize: '0.74rem' }} onClick={() => handleRetry(row)}>
                            <LucideRotateCcw size={12} /> Retry
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {/* Email Detail Modal */}
      {detailLog && (
        <div
          style={{ position: 'fixed', inset: 0, background: 'rgba(15, 23, 42, 0.55)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000, padding: '16px' }}
          onClick={() => setDetailLog(null)}
        >
          <div className="app-card" style={{ maxWidth: '640px', width: '95%', padding: '20px' }} onClick={(e) => e.stopPropagation()}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px' }}>
              <h3 style={{ margin: 0 }}>Delivery Log #{detailLog.id}</h3>
              <button type="button" onClick={() => setDetailLog(null)} style={{ background: 'none', border: 'none', cursor: 'pointer' }}><LucideX size={18} /></button>
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px', fontSize: '0.82rem', marginBottom: '12px' }}>
              <div><strong>Schedule:</strong> {detailLog.schedule_name}</div>
              <div><strong>Status:</strong> {detailLog.delivery_status}</div>
              <div><strong>Recipient:</strong> {detailLog.recipient_email} ({detailLog.recipient_type})</div>
              <div><strong>Report:</strong> {detailLog.report_name}</div>
              <div><strong>Period:</strong> {detailLog.report_period_label}</div>
              <div><strong>Format:</strong> {detailLog.file_format} ({detailLog.delivery_method})</div>
              <div><strong>Executed At:</strong> {formatDateTimeIst(detailLog.execution_at)}</div>
              <div><strong>Retries:</strong> {detailLog.retry_count}</div>
            </div>
            {detailLog.error_message && (
              <div style={{ padding: '10px', background: '#fef2f2', border: '1px solid #fecaca', borderRadius: '6px', color: '#991b1b', fontSize: '0.8rem', marginBottom: '12px' }}>
                <strong>Error:</strong> {detailLog.error_message}
              </div>
            )}
            <h4 style={{ fontSize: '0.84rem', marginBottom: '6px' }}>Generated Files</h4>
            {(detailLog.attachments || []).length === 0 ? (
              <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>No file attachments recorded.</div>
            ) : (
              (detailLog.attachments || []).map((att) => (
                <div key={att.id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '8px 10px', border: '1px solid var(--border)', borderRadius: '6px', marginBottom: '6px', fontSize: '0.8rem' }}>
                  <div>
                    <strong>{att.file_name}</strong> ({Math.max(1, Math.round((att.file_size_bytes || 0) / 1024))} KB)
                  </div>
                  <button type="button" className="btn-secondary" style={{ padding: '4px 10px' }} onClick={() => handleDownload(att)}>
                    <LucideDownload size={13} /> Download
                  </button>
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
};

export default EmailDeliveryHistoryPage;
