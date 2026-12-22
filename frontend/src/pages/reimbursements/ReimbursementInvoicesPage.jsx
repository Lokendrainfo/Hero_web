import React, { useCallback, useEffect, useState } from 'react';
import {
  LucidePlus,
  LucideRefreshCw,
  LucideEye,
  LucideEdit,
  LucideSend,
  LucideX,
  LucideTrash2,
  LucideAlertCircle,
} from 'lucide-react';
import '../../styles/components.css';
import { reimbursementService } from '../../services/reimbursementService';
import { useToast } from '../../context/ToastContext';
import { NetInfraSessionBar } from './NetInfraSessionBar';

const formatMoney = (val) =>
  `₹${Number(val || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

const EMPTY_ITEM = () => ({
  itemId: '',
  description: '',
  workOrderSrNo: '',
  quantity: 1,
  rate: 0,
});

const EMPTY_INVOICE_FORM = () => ({
  documentType: 'TAX_INVOICE',
  heading: '',
  blockName: '',
  blockLgdCode: '',
  irnAckNo: '',
  irnAckDate: '',
  agency: '',
  reverseCharge: false,
  claimIds: [],
  billFromId: '',
  billToId: '',
  dispatchFromId: '',
  shipToId: '',
  stateId: '',
  workOrderId: '',
  purchaseOrderId: '',
  bankAccountId: '',
  items: [EMPTY_ITEM()],
});

export const ReimbursementInvoicesPage = () => {
  const { showToast } = useToast();
  const [summary, setSummary] = useState({ total: 0, draft: 0, submitted: 0, invoices: [] });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  // Masters for dropdowns
  const [parties, setParties] = useState([]);
  const [bankAccounts, setBankAccounts] = useState([]);
  const [itemsMaster, setItemsMaster] = useState([]);
  const [stateSettings, setStateSettings] = useState([]);
  const [workOrders, setWorkOrders] = useState([]);
  const [purchaseOrders, setPurchaseOrders] = useState([]);
  const [eligibleClaims, setEligibleClaims] = useState([]);

  // Create / Edit modal
  const [modalOpen, setModalOpen] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [formState, setFormState] = useState(EMPTY_INVOICE_FORM);
  const [saving, setSaving] = useState(false);

  // Detail modal
  const [detailInvoice, setDetailInvoice] = useState(null);

  const loadMasters = useCallback(async () => {
    const [pRes, bRes, iRes, sRes, wRes, poRes] = await Promise.allSettled([
      reimbursementService.listMasters('parties', { includeInactive: false }),
      reimbursementService.listMasters('bank-accounts', { includeInactive: false }),
      reimbursementService.listMasters('items', { includeInactive: false }),
      reimbursementService.listMasters('state-settings', { includeInactive: false }),
      reimbursementService.listMasters('work-orders', { includeInactive: false }),
      reimbursementService.listMasters('purchase-orders', { includeInactive: false }),
    ]);
    const pick = (r) => (r.status === 'fulfilled' ? (Array.isArray(r.value?.data) ? r.value.data : r.value?.data?.content || []) : []);
    setParties(pick(pRes));
    setBankAccounts(pick(bRes));
    setItemsMaster(pick(iRes));
    setStateSettings(pick(sRes));
    setWorkOrders(pick(wRes));
    setPurchaseOrders(pick(poRes));
  }, []);

  const loadInvoices = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await reimbursementService.listInvoices();
      const d = res?.data || {};
      const invoices = Array.isArray(d) ? d : Array.isArray(d.invoices) ? d.invoices : d.content || [];
      setSummary({
        total: d.total ?? invoices.length,
        draft: d.draft ?? invoices.filter((i) => i.status === 'DRAFT').length,
        submitted: d.submitted ?? invoices.filter((i) => i.status !== 'DRAFT').length,
        invoices,
      });
    } catch (err) {
      setError(err?.message || 'Failed to fetch invoices.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadMasters();
    loadInvoices();
  }, [loadMasters, loadInvoices]);

  const loadEligibleClaims = async (invoiceId = '') => {
    try {
      const res = await reimbursementService.getEligibleClaims(invoiceId);
      const d = res?.data;
      setEligibleClaims(Array.isArray(d) ? d : d?.content || []);
    } catch {
      setEligibleClaims([]);
    }
  };

  const openCreateModal = async () => {
    setEditingId(null);
    setFormState(EMPTY_INVOICE_FORM());
    await loadEligibleClaims('');
    setModalOpen(true);
  };

  const openEditModal = async (inv) => {
    try {
      const res = await reimbursementService.getInvoice(inv.id);
      const d = res?.data || inv;
      setEditingId(d.id);
      await loadEligibleClaims(d.id);
      setFormState({
        documentType: d.documentType || 'TAX_INVOICE',
        heading: d.heading || '',
        blockName: d.blockName || '',
        blockLgdCode: d.blockLgdCode || '',
        irnAckNo: d.irnAckNo || '',
        irnAckDate: d.irnAckDate ? String(d.irnAckDate).slice(0, 10) : '',
        agency: d.agency || '',
        reverseCharge: Boolean(d.reverseCharge),
        claimIds: Array.isArray(d.claimIds) ? d.claimIds : [],
        billFromId: d.billFromId || '',
        billToId: d.billToId || '',
        dispatchFromId: d.dispatchFromId || '',
        shipToId: d.shipToId || '',
        stateId: d.stateId || '',
        workOrderId: d.workOrderId || '',
        purchaseOrderId: d.purchaseOrderId || '',
        bankAccountId: d.bankAccountId || '',
        items:
          Array.isArray(d.items) && d.items.length > 0
            ? d.items.map((it) => ({
                itemId: it.itemId || '',
                description: it.description || '',
                workOrderSrNo: it.workOrderSrNo || '',
                quantity: it.quantity ?? 1,
                rate: it.rate ?? 0,
              }))
            : [EMPTY_ITEM()],
      });
      setModalOpen(true);
    } catch (err) {
      showToast(err?.message || 'Failed to load invoice for editing.', 'error');
    }
  };

  const toggleClaimSelection = (claimId) => {
    setFormState((prev) => {
      const exists = prev.claimIds.includes(claimId);
      return {
        ...prev,
        claimIds: exists ? prev.claimIds.filter((id) => id !== claimId) : [...prev.claimIds, claimId],
      };
    });
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const payload = {
        documentType: formState.documentType,
        blockName: formState.blockName,
        blockLgdCode: formState.blockLgdCode,
        irnAckNo: formState.irnAckNo,
        irnAckDate: formState.irnAckDate || null,
        heading: formState.heading,
        claimIds: formState.claimIds,
        billFromId: formState.billFromId || null,
        billToId: formState.billToId || null,
        dispatchFromId: formState.dispatchFromId || null,
        shipToId: formState.shipToId || null,
        stateId: formState.stateId || null,
        workOrderId: formState.workOrderId || null,
        purchaseOrderId: formState.purchaseOrderId || null,
        agency: formState.agency,
        reverseCharge: Boolean(formState.reverseCharge),
        bankAccountId: formState.bankAccountId || null,
        items: formState.items.map((it) => ({
          itemId: it.itemId || null,
          description: it.description || '',
          workOrderSrNo: it.workOrderSrNo || '',
          quantity: Number(it.quantity) || 0,
          rate: Number(it.rate) || 0,
        })),
      };

      if (editingId) {
        await reimbursementService.updateInvoice(editingId, payload);
        showToast('Draft invoice updated.', 'success');
      } else {
        await reimbursementService.createInvoice(payload);
        showToast('Draft invoice created.', 'success');
      }
      setModalOpen(false);
      loadInvoices();
    } catch (err) {
      showToast(err?.message || 'Failed to save invoice.', 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleSubmitInvoice = async (inv) => {
    if (!window.confirm(`Submit invoice ${inv.invoiceNumber || inv.id}? This finalizes the invoice on NetInfra.`)) {
      return;
    }
    try {
      await reimbursementService.submitInvoice(inv.id);
      showToast('Invoice submitted.', 'success');
      loadInvoices();
    } catch (err) {
      showToast(err?.message || 'Failed to submit invoice.', 'error');
    }
  };

  const handleViewInvoice = async (inv) => {
    try {
      const res = await reimbursementService.getInvoice(inv.id);
      setDetailInvoice(res?.data || inv);
    } catch (err) {
      showToast(err?.message || 'Failed to load invoice details.', 'error');
    }
  };

  return (
    <div className="page-container">
      <div className="page-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem', marginBottom: '1rem' }}>
        <div>
          <h1 className="page-title">Billing — Invoices</h1>
          <p className="page-subtitle">Tax Invoices and Demand Notes from paid claims (`/api/invoices`)</p>
        </div>
        <div style={{ display: 'flex', gap: '0.5rem' }}>
          <button type="button" className="btn-secondary" onClick={loadInvoices} style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
            <LucideRefreshCw size={15} /> Refresh
          </button>
          <button type="button" className="btn-primary" onClick={openCreateModal} style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
            <LucidePlus size={16} /> New Draft Invoice
          </button>
        </div>
      </div>

      <NetInfraSessionBar onSessionChange={() => { loadMasters(); loadInvoices(); }} />

      {/* Summary Strip */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '0.85rem', marginBottom: '1rem' }}>
        <div className="card" style={{ padding: '0.9rem 1rem' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>TOTAL INVOICES</div>
          <div style={{ fontSize: '1.45rem', fontWeight: 700 }}>{summary.total}</div>
        </div>
        <div className="card" style={{ padding: '0.9rem 1rem' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>DRAFTS</div>
          <div style={{ fontSize: '1.45rem', fontWeight: 700, color: '#475569' }}>{summary.draft}</div>
        </div>
        <div className="card" style={{ padding: '0.9rem 1rem' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>SUBMITTED</div>
          <div style={{ fontSize: '1.45rem', fontWeight: 700, color: '#059669' }}>{summary.submitted}</div>
        </div>
      </div>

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
                <th>Invoice / ID</th>
                <th>Document Type</th>
                <th>Heading / Agency</th>
                <th>Block</th>
                <th style={{ textAlign: 'right' }}>Total</th>
                <th>Status</th>
                <th style={{ textAlign: 'right' }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan={7} style={{ textAlign: 'center', padding: '2rem', color: 'var(--text-muted)' }}>Loading invoices...</td></tr>
              ) : summary.invoices.length === 0 ? (
                <tr><td colSpan={7} style={{ textAlign: 'center', padding: '2.25rem', color: 'var(--text-muted)' }}>No invoices created yet. Paid reimbursement claims can be linked to draft invoices.</td></tr>
              ) : (
                summary.invoices.map((inv) => {
                  const isDraft = String(inv.status || '').toUpperCase() === 'DRAFT';
                  const itemsTotal = (inv.items || []).reduce((sum, it) => sum + Number(it.quantity || 0) * Number(it.rate || 0), 0);
                  return (
                    <tr key={inv.id}>
                      <td style={{ fontWeight: 700 }}>{inv.invoiceNumber || inv.id}</td>
                      <td>{inv.documentType || 'TAX_INVOICE'}</td>
                      <td>
                        <div>{inv.heading || '—'}</div>
                        <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>{inv.agency || ''}</div>
                      </td>
                      <td>{inv.blockName || '—'}</td>
                      <td style={{ textAlign: 'right', fontWeight: 700 }}>{formatMoney(inv.totalAmount ?? itemsTotal)}</td>
                      <td><span className="badge">{inv.status || 'DRAFT'}</span></td>
                      <td style={{ textAlign: 'right' }}>
                        <div style={{ display: 'inline-flex', gap: '0.35rem' }}>
                          <button type="button" className="btn-secondary" style={{ padding: '4px 8px' }} title="View" onClick={() => handleViewInvoice(inv)}>
                            <LucideEye size={14} />
                          </button>
                          {isDraft && (
                            <>
                              <button type="button" className="btn-secondary" style={{ padding: '4px 8px' }} title="Edit Draft" onClick={() => openEditModal(inv)}>
                                <LucideEdit size={14} />
                              </button>
                              <button type="button" className="btn-primary" style={{ padding: '4px 9px', fontSize: '0.75rem', display: 'inline-flex', alignItems: 'center', gap: '0.25rem' }} onClick={() => handleSubmitInvoice(inv)}>
                                <LucideSend size={13} /> Submit
                              </button>
                            </>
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
      </div>

      {/* Create / Edit Modal */}
      {modalOpen && (
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(15, 23, 42, 0.6)', zIndex: 1000, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: '1rem' }}>
          <div className="card" style={{ width: '100%', maxWidth: '920px', maxHeight: '92vh', overflowY: 'auto', padding: '1.35rem' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
              <h2 style={{ margin: 0 }}>{editingId ? 'Edit Draft Invoice' : 'Create Draft Invoice'}</h2>
              <button type="button" className="btn-secondary" onClick={() => setModalOpen(false)} style={{ padding: '4px' }}>
                <LucideX size={16} />
              </button>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '0.8rem', marginBottom: '1rem' }}>
              <div>
                <label className="form-label">Document Type</label>
                <select className="form-input" value={formState.documentType} onChange={(e) => setFormState((p) => ({ ...p, documentType: e.target.value }))}>
                  <option value="TAX_INVOICE">TAX_INVOICE</option>
                  <option value="DEMAND_NOTE">DEMAND_NOTE</option>
                </select>
              </div>
              <div>
                <label className="form-label">Heading</label>
                <input type="text" className="form-input" value={formState.heading} onChange={(e) => setFormState((p) => ({ ...p, heading: e.target.value }))} />
              </div>
              <div>
                <label className="form-label">Agency</label>
                <input type="text" className="form-input" value={formState.agency} onChange={(e) => setFormState((p) => ({ ...p, agency: e.target.value }))} />
              </div>
              <div>
                <label className="form-label">Block Name</label>
                <input type="text" className="form-input" value={formState.blockName} onChange={(e) => setFormState((p) => ({ ...p, blockName: e.target.value }))} />
              </div>
              <div>
                <label className="form-label">Block LGD Code</label>
                <input type="text" className="form-input" value={formState.blockLgdCode} onChange={(e) => setFormState((p) => ({ ...p, blockLgdCode: e.target.value }))} />
              </div>
              <div>
                <label className="form-label">IRN Ack No</label>
                <input type="text" className="form-input" value={formState.irnAckNo} onChange={(e) => setFormState((p) => ({ ...p, irnAckNo: e.target.value }))} />
              </div>
              <div>
                <label className="form-label">IRN Ack Date</label>
                <input type="date" className="form-input" value={formState.irnAckDate} onChange={(e) => setFormState((p) => ({ ...p, irnAckDate: e.target.value }))} />
              </div>
              <div>
                <label className="form-label">State Setting</label>
                <select className="form-input" value={formState.stateId} onChange={(e) => setFormState((p) => ({ ...p, stateId: e.target.value }))}>
                  <option value="">Select State Setting</option>
                  {stateSettings.map((s) => (
                    <option key={s.id} value={s.id}>{s.name}</option>
                  ))}
                </select>
              </div>
            </div>

            {/* Parties & Bank */}
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '0.8rem', marginBottom: '1rem' }}>
              {[
                { key: 'billFromId', label: 'Bill From' },
                { key: 'billToId', label: 'Bill To' },
                { key: 'dispatchFromId', label: 'Dispatch From' },
                { key: 'shipToId', label: 'Ship To' },
              ].map((fld) => (
                <div key={fld.key}>
                  <label className="form-label">{fld.label}</label>
                  <select className="form-input" value={formState[fld.key]} onChange={(e) => setFormState((p) => ({ ...p, [fld.key]: e.target.value }))}>
                    <option value="">Select Party</option>
                    {parties.map((pt) => (
                      <option key={pt.id} value={pt.id}>{pt.name}</option>
                    ))}
                  </select>
                </div>
              ))}
              <div>
                <label className="form-label">Bank Account</label>
                <select className="form-input" value={formState.bankAccountId} onChange={(e) => setFormState((p) => ({ ...p, bankAccountId: e.target.value }))}>
                  <option value="">Select Bank Account</option>
                  {bankAccounts.map((b) => (
                    <option key={b.id} value={b.id}>{b.name}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="form-label">Work Order</label>
                <select className="form-input" value={formState.workOrderId} onChange={(e) => setFormState((p) => ({ ...p, workOrderId: e.target.value }))}>
                  <option value="">None</option>
                  {workOrders.map((w) => (
                    <option key={w.id} value={w.id}>{w.name}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="form-label">Purchase Order</label>
                <select className="form-input" value={formState.purchaseOrderId} onChange={(e) => setFormState((p) => ({ ...p, purchaseOrderId: e.target.value }))}>
                  <option value="">None</option>
                  {purchaseOrders.map((po) => (
                    <option key={po.id} value={po.id}>{po.name}</option>
                  ))}
                </select>
              </div>
              <label style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', paddingTop: '1.5rem', cursor: 'pointer', fontSize: '0.84rem' }}>
                <input type="checkbox" checked={formState.reverseCharge} onChange={(e) => setFormState((p) => ({ ...p, reverseCharge: e.target.checked }))} />
                Reverse Charge Applicable
              </label>
            </div>

            {/* Eligible Claims */}
            <div style={{ marginBottom: '1rem' }}>
              <label className="form-label">Paid Claims Eligible for Invoice ({eligibleClaims.length})</label>
              {eligibleClaims.length === 0 ? (
                <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', padding: '0.5rem 0.75rem', border: '1px solid var(--border)', borderRadius: '6px' }}>
                  No paid reimbursement claims available for invoicing right now.
                </div>
              ) : (
                <div style={{ maxHeight: '140px', overflowY: 'auto', border: '1px solid var(--border)', borderRadius: '8px', padding: '0.5rem' }}>
                  {eligibleClaims.map((c) => (
                    <label key={c.id} style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', padding: '0.25rem 0.35rem', fontSize: '0.82rem', cursor: 'pointer' }}>
                      <input type="checkbox" checked={formState.claimIds.includes(c.id)} onChange={() => toggleClaimSelection(c.id)} />
                      <span>{c.claimNumber || c.id} — {c.category} / {c.subCategory}</span>
                    </label>
                  ))}
                </div>
              )}
            </div>

            {/* Line Items */}
            <div style={{ marginBottom: '1rem' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
                <label className="form-label" style={{ margin: 0 }}>Invoice Line Items</label>
                <button type="button" className="btn-secondary" style={{ fontSize: '0.78rem', padding: '4px 10px' }} onClick={() => setFormState((p) => ({ ...p, items: [...p.items, EMPTY_ITEM()] }))}>
                  + Add Item
                </button>
              </div>
              {formState.items.map((it, idx) => (
                <div key={idx} style={{ display: 'grid', gridTemplateColumns: '1.2fr 1.6fr 0.9fr 0.7fr 0.9fr auto', gap: '0.5rem', marginBottom: '0.5rem', alignItems: 'center' }}>
                  <select
                    className="form-input"
                    value={it.itemId}
                    onChange={(e) => {
                      const v = e.target.value;
                      setFormState((p) => {
                        const items = [...p.items];
                        items[idx] = { ...items[idx], itemId: v };
                        return { ...p, items };
                      });
                    }}
                  >
                    <option value="">Item Master</option>
                    {itemsMaster.map((m) => (
                      <option key={m.id} value={m.id}>{m.name}</option>
                    ))}
                  </select>
                  <input
                    type="text"
                    className="form-input"
                    placeholder="Description"
                    value={it.description}
                    onChange={(e) => {
                      const v = e.target.value;
                      setFormState((p) => {
                        const items = [...p.items];
                        items[idx] = { ...items[idx], description: v };
                        return { ...p, items };
                      });
                    }}
                  />
                  <input
                    type="text"
                    className="form-input"
                    placeholder="WO Sr No"
                    value={it.workOrderSrNo}
                    onChange={(e) => {
                      const v = e.target.value;
                      setFormState((p) => {
                        const items = [...p.items];
                        items[idx] = { ...items[idx], workOrderSrNo: v };
                        return { ...p, items };
                      });
                    }}
                  />
                  <input
                    type="number"
                    className="form-input"
                    placeholder="Qty"
                    value={it.quantity}
                    onChange={(e) => {
                      const v = e.target.value;
                      setFormState((p) => {
                        const items = [...p.items];
                        items[idx] = { ...items[idx], quantity: v };
                        return { ...p, items };
                      });
                    }}
                  />
                  <input
                    type="number"
                    step="0.01"
                    className="form-input"
                    placeholder="Rate"
                    value={it.rate}
                    onChange={(e) => {
                      const v = e.target.value;
                      setFormState((p) => {
                        const items = [...p.items];
                        items[idx] = { ...items[idx], rate: v };
                        return { ...p, items };
                      });
                    }}
                  />
                  {formState.items.length > 1 && (
                    <button
                      type="button"
                      className="btn-secondary"
                      style={{ color: '#dc2626', padding: '6px 8px' }}
                      onClick={() => setFormState((p) => ({ ...p, items: p.items.filter((_, i) => i !== idx) }))}
                    >
                      <LucideTrash2 size={14} />
                    </button>
                  )}
                </div>
              ))}
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem' }}>
              <button type="button" className="btn-secondary" onClick={() => setModalOpen(false)}>Cancel</button>
              <button type="button" className="btn-primary" disabled={saving} onClick={handleSave}>
                {saving ? 'Saving...' : editingId ? 'Update Draft' : 'Create Draft'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* View Detail Modal */}
      {detailInvoice && (
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(15, 23, 42, 0.6)', zIndex: 1000, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: '1rem' }}>
          <div className="card" style={{ width: '100%', maxWidth: '720px', maxHeight: '88vh', overflowY: 'auto', padding: '1.25rem' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.75rem' }}>
              <h3 style={{ margin: 0 }}>Invoice {detailInvoice.invoiceNumber || detailInvoice.id}</h3>
              <button type="button" className="btn-secondary" onClick={() => setDetailInvoice(null)} style={{ padding: '4px' }}>
                <LucideX size={16} />
              </button>
            </div>
            <pre style={{ margin: 0, fontSize: '0.78rem', background: '#f8fafc', padding: '0.85rem', borderRadius: '8px', overflowX: 'auto' }}>
              {JSON.stringify(detailInvoice, null, 2)}
            </pre>
          </div>
        </div>
      )}
    </div>
  );
};
