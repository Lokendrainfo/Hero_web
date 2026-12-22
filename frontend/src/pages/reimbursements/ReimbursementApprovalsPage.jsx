import React, { useCallback, useEffect, useState } from 'react';
import {
  LucideCheckCircle2,
  LucideXCircle,
  LucideRefreshCw,
  LucideUpload,
  LucideX,
  LucideAlertCircle,
} from 'lucide-react';
import '../../styles/components.css';
import { reimbursementService } from '../../services/reimbursementService';
import { useToast } from '../../context/ToastContext';
import { NetInfraSessionBar } from './NetInfraSessionBar';

const formatMoney = (val) =>
  `₹${Number(val || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export const ReimbursementApprovalsPage = () => {
  const { showToast } = useToast();
  const [approvals, setApprovals] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  // Approve modal state
  const [approveClaim, setApproveClaim] = useState(null);
  const [approveRemark, setApproveRemark] = useState('Approved');
  const [includePaymentUpdate, setIncludePaymentUpdate] = useState(false);
  const [paymentRows, setPaymentRows] = useState([]);
  const [approveDocs, setApproveDocs] = useState([]);
  const [uploading, setUploading] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  // Reject modal state
  const [rejectClaim, setRejectClaim] = useState(null);
  const [rejectRemark, setRejectRemark] = useState('');

  const loadApprovals = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await reimbursementService.listApprovals();
      const d = res?.data;
      setApprovals(Array.isArray(d) ? d : d?.content || []);
    } catch (err) {
      setError(err?.message || 'Failed to fetch pending approvals.');
      setApprovals([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadApprovals();
  }, [loadApprovals]);

  const openApprove = (claim) => {
    const basePayments = Array.isArray(claim.payments) && claim.payments.length > 0 ? claim.payments : [{}];
    const today = new Date().toISOString().slice(0, 10);
    setPaymentRows(
      basePayments.map((p, idx) => {
        const invAmt = Number(p.amount || 0) + Number(p.gstAmount || 0);
        return {
          index: idx,
          paymentId: p.id || p.paymentId || '',
          paidInvoiceNo: p.paidInvoiceNo || '',
          paidInvoiceAmount: invAmt,
          tdsAmount: 0,
          netPaidAmount: invAmt,
          utrNo: '',
          mode: 'NEFT',
          paymentDate: today,
          remarks: '',
        };
      }),
    );
    setApproveRemark('Approved');
    setIncludePaymentUpdate(false);
    setApproveDocs([]);
    setApproveClaim(claim);
  };

  const handlePaymentRowChange = (idx, field, val) => {
    setPaymentRows((prev) => {
      const next = [...prev];
      const row = { ...next[idx], [field]: val };
      if (field === 'paidInvoiceAmount' || field === 'tdsAmount') {
        const inv = Number(field === 'paidInvoiceAmount' ? val : row.paidInvoiceAmount) || 0;
        const tds = Number(field === 'tdsAmount' ? val : row.tdsAmount) || 0;
        row.netPaidAmount = Math.max(0, Math.round((inv - tds) * 100) / 100);
      }
      next[idx] = row;
      return next;
    });
  };

  const handleUploadApprovalDoc = async (fileList) => {
    if (!fileList || fileList.length === 0) return;
    setUploading(true);
    try {
      const paths = [];
      for (const file of Array.from(fileList)) {
        const res = await reimbursementService.uploadClaimFile(file);
        paths.push(res.path);
      }
      setApproveDocs((prev) => [...prev, ...paths]);
      showToast(`Uploaded ${paths.length} document(s).`, 'success');
    } catch (err) {
      showToast(err?.message || 'Document upload failed.', 'error');
    } finally {
      setUploading(false);
    }
  };

  const handleConfirmApprove = async () => {
    if (!approveClaim) return;
    setSubmitting(true);
    try {
      const payload = {
        remark: approveRemark.trim() || 'Approved',
        payments: includePaymentUpdate
          ? paymentRows.map((p) => ({
              ...p,
              paidInvoiceAmount: Number(p.paidInvoiceAmount) || 0,
              tdsAmount: Number(p.tdsAmount) || 0,
              netPaidAmount: Number(p.netPaidAmount) || 0,
            }))
          : [],
        documents: approveDocs,
      };
      await reimbursementService.approveClaim(approveClaim.id, payload);
      showToast('Claim step approved.', 'success');
      setApproveClaim(null);
      loadApprovals();
    } catch (err) {
      showToast(err?.message || 'Approval failed.', 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirmReject = async () => {
    if (!rejectClaim) return;
    if (!rejectRemark.trim()) {
      showToast('Rejection remark is required.', 'error');
      return;
    }
    setSubmitting(true);
    try {
      await reimbursementService.rejectClaim(rejectClaim.id, { remark: rejectRemark.trim() });
      showToast('Claim returned to maker.', 'success');
      setRejectClaim(null);
      setRejectRemark('');
      loadApprovals();
    } catch (err) {
      showToast(err?.message || 'Rejection failed.', 'error');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="page-container">
      <div className="page-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
        <div>
          <h1 className="page-title">Billing — My Action</h1>
          <p className="page-subtitle">Claims awaiting your workflow step (`/api/reimbursements/approvals`)</p>
        </div>
        <button type="button" className="btn-secondary" onClick={loadApprovals} style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
          <LucideRefreshCw size={15} /> Refresh
        </button>
      </div>

      <NetInfraSessionBar onSessionChange={loadApprovals} />

      {error && (
        <div className="card" style={{ padding: '0.85rem 1rem', marginBottom: '1rem', borderColor: '#fecaca', background: '#fef2f2', color: '#991b1b', display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <LucideAlertCircle size={18} />
          <span>{error}</span>
        </div>
      )}

      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <div style={{ overflowX: 'auto' }}>
          <table className="data-table" style={{ width: '100%' }}>
            <thead>
              <tr>
                <th>Claim ID</th>
                <th>Category / Sub-Category</th>
                <th>Location</th>
                <th>Period</th>
                <th>Waiting Step</th>
                <th style={{ textAlign: 'right' }}>Total Amount</th>
                <th style={{ textAlign: 'right' }}>Action</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr>
                  <td colSpan={7} style={{ textAlign: 'center', padding: '2rem', color: 'var(--text-muted)' }}>
                    Loading pending approvals...
                  </td>
                </tr>
              ) : approvals.length === 0 ? (
                <tr>
                  <td colSpan={7} style={{ textAlign: 'center', padding: '2.25rem', color: 'var(--text-muted)' }}>
                    No reimbursement claims waiting for your approval step.
                  </td>
                </tr>
              ) : (
                approvals.map((c) => {
                  const total =
                    c.totalAmount ??
                    c.claimTotal ??
                    (c.payments || []).reduce((acc, p) => acc + Number(p.amount || 0) + Number(p.gstAmount || 0), 0);
                  return (
                    <tr key={c.id}>
                      <td style={{ fontWeight: 700 }}>{c.claimNumber || c.claimNo || c.id}</td>
                      <td>
                        <div style={{ fontWeight: 600 }}>{c.category}</div>
                        <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>{c.subCategory}</div>
                      </td>
                      <td>{[c.circleName || c.circleId, c.blockName || c.blockId].filter(Boolean).join(' / ') || '—'}</td>
                      <td style={{ fontSize: '0.8rem' }}>
                        {c.claimPeriodFrom || c.claimPeriodTo ? `${c.claimPeriodFrom || ''} → ${c.claimPeriodTo || ''}` : 'One-Time'}
                      </td>
                      <td>
                        <span className="badge">{c.currentStep || c.status}</span>
                      </td>
                      <td style={{ textAlign: 'right', fontWeight: 700 }}>{formatMoney(total)}</td>
                      <td style={{ textAlign: 'right' }}>
                        <div style={{ display: 'inline-flex', gap: '0.4rem' }}>
                          <button type="button" className="btn-primary" style={{ fontSize: '0.78rem', padding: '5px 10px', display: 'inline-flex', alignItems: 'center', gap: '0.3rem' }} onClick={() => openApprove(c)}>
                            <LucideCheckCircle2 size={14} /> Approve
                          </button>
                          <button type="button" className="btn-secondary" style={{ fontSize: '0.78rem', padding: '5px 10px', color: '#dc2626', display: 'inline-flex', alignItems: 'center', gap: '0.3rem' }} onClick={() => { setRejectClaim(c); setRejectRemark(''); }}>
                            <LucideXCircle size={14} /> Reject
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
      </div>

      {/* Approve Modal */}
      {approveClaim && (
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(15, 23, 42, 0.6)', zIndex: 1000, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: '1rem' }}>
          <div className="card" style={{ width: '100%', maxWidth: '760px', maxHeight: '90vh', overflowY: 'auto', padding: '1.3rem' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.85rem' }}>
              <h3 style={{ margin: 0 }}>Approve Claim {approveClaim.claimNumber || approveClaim.id}</h3>
              <button type="button" className="btn-secondary" onClick={() => setApproveClaim(null)} style={{ padding: '4px' }}>
                <LucideX size={16} />
              </button>
            </div>

            <div style={{ marginBottom: '0.85rem' }}>
              <label className="form-label">Approval Remark</label>
              <input type="text" className="form-input" value={approveRemark} onChange={(e) => setApproveRemark(e.target.value)} />
            </div>

            <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.84rem', fontWeight: 600, marginBottom: '0.75rem', cursor: 'pointer' }}>
              <input type="checkbox" checked={includePaymentUpdate} onChange={(e) => setIncludePaymentUpdate(e.target.checked)} />
              Include Payment / UTR Details (required at Payment step)
            </label>

            {includePaymentUpdate && (
              <div style={{ marginBottom: '0.85rem' }}>
                {paymentRows.map((row, idx) => (
                  <div key={idx} style={{ border: '1px solid var(--border)', borderRadius: '8px', padding: '0.75rem', marginBottom: '0.6rem', display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: '0.6rem' }}>
                    <div>
                      <label className="form-label" style={{ fontSize: '0.73rem' }}>Paid Invoice No</label>
                      <input type="text" className="form-input" value={row.paidInvoiceNo} onChange={(e) => handlePaymentRowChange(idx, 'paidInvoiceNo', e.target.value)} />
                    </div>
                    <div>
                      <label className="form-label" style={{ fontSize: '0.73rem' }}>Invoice Amt</label>
                      <input type="number" step="0.01" className="form-input" value={row.paidInvoiceAmount} onChange={(e) => handlePaymentRowChange(idx, 'paidInvoiceAmount', e.target.value)} />
                    </div>
                    <div>
                      <label className="form-label" style={{ fontSize: '0.73rem' }}>TDS Amt</label>
                      <input type="number" step="0.01" className="form-input" value={row.tdsAmount} onChange={(e) => handlePaymentRowChange(idx, 'tdsAmount', e.target.value)} />
                    </div>
                    <div>
                      <label className="form-label" style={{ fontSize: '0.73rem' }}>Net Paid</label>
                      <input type="number" step="0.01" className="form-input" value={row.netPaidAmount} onChange={(e) => handlePaymentRowChange(idx, 'netPaidAmount', e.target.value)} />
                    </div>
                    <div>
                      <label className="form-label" style={{ fontSize: '0.73rem' }}>UTR No</label>
                      <input type="text" className="form-input" value={row.utrNo} onChange={(e) => handlePaymentRowChange(idx, 'utrNo', e.target.value)} placeholder="UTR..." />
                    </div>
                    <div>
                      <label className="form-label" style={{ fontSize: '0.73rem' }}>Mode</label>
                      <select className="form-input" value={row.mode} onChange={(e) => handlePaymentRowChange(idx, 'mode', e.target.value)}>
                        <option value="NEFT">NEFT</option>
                        <option value="RTGS">RTGS</option>
                        <option value="IMPS">IMPS</option>
                        <option value="UPI">UPI</option>
                        <option value="CHEQUE">CHEQUE</option>
                      </select>
                    </div>
                    <div>
                      <label className="form-label" style={{ fontSize: '0.73rem' }}>Payment Date</label>
                      <input type="date" className="form-input" value={row.paymentDate} onChange={(e) => handlePaymentRowChange(idx, 'paymentDate', e.target.value)} />
                    </div>
                  </div>
                ))}
              </div>
            )}

            <div style={{ marginBottom: '1rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center', border: '1px dashed var(--border)', padding: '0.65rem 0.85rem', borderRadius: '8px' }}>
              <span style={{ fontSize: '0.82rem' }}>Step Proof Documents ({approveDocs.length} uploaded)</span>
              <label className="btn-secondary" style={{ cursor: 'pointer', fontSize: '0.78rem', display: 'inline-flex', alignItems: 'center', gap: '0.3rem' }}>
                <LucideUpload size={14} /> {uploading ? 'Uploading...' : 'Attach Document'}
                <input type="file" hidden multiple onChange={(e) => handleUploadApprovalDoc(e.target.files)} />
              </label>
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem' }}>
              <button type="button" className="btn-secondary" onClick={() => setApproveClaim(null)}>Cancel</button>
              <button type="button" className="btn-primary" disabled={submitting} onClick={handleConfirmApprove}>
                {submitting ? 'Approving...' : 'Confirm Approval'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Reject Modal */}
      {rejectClaim && (
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(15, 23, 42, 0.6)', zIndex: 1000, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: '1rem' }}>
          <div className="card" style={{ width: '100%', maxWidth: '460px', padding: '1.25rem' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.75rem' }}>
              <h3 style={{ margin: 0 }}>Return Claim to Maker</h3>
              <button type="button" className="btn-secondary" onClick={() => setRejectClaim(null)} style={{ padding: '4px' }}>
                <LucideX size={16} />
              </button>
            </div>
            <div style={{ marginBottom: '1rem' }}>
              <label className="form-label">Rejection Remark (Required) *</label>
              <textarea
                className="form-input"
                rows={3}
                value={rejectRemark}
                onChange={(e) => setRejectRemark(e.target.value)}
                placeholder="e.g. Please attach the agreement"
              />
            </div>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem' }}>
              <button type="button" className="btn-secondary" onClick={() => setRejectClaim(null)}>Cancel</button>
              <button type="button" className="btn-primary" style={{ background: '#dc2626', borderColor: '#dc2626' }} disabled={submitting} onClick={handleConfirmReject}>
                {submitting ? 'Returning...' : 'Return Claim'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
