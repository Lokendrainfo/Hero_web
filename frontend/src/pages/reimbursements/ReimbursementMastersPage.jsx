import React, { useCallback, useEffect, useState } from 'react';
import {
  LucidePlus,
  LucideRefreshCw,
  LucideEdit,
  LucideTrash2,
  LucidePower,
  LucideStar,
  LucideLock,
  LucideX,
} from 'lucide-react';
import '../../styles/components.css';
import { reimbursementService } from '../../services/reimbursementService';
import { useToast } from '../../context/ToastContext';
import { NetInfraSessionBar } from './NetInfraSessionBar';

const MASTER_SLUGS = [
  { slug: 'categories', label: 'Categories', builtIn: true },
  { slug: 'sub-categories', label: 'Sub-Categories', builtIn: true },
  { slug: 'doc-types', label: 'Doc Types' },
  { slug: 'qa-products', label: 'QA Products' },
  { slug: 'beneficiaries', label: 'Beneficiaries' },
  { slug: 'parties', label: 'Parties' },
  { slug: 'bank-accounts', label: 'Bank Accounts', hasDefaultAction: true },
  { slug: 'items', label: 'Items' },
  { slug: 'state-settings', label: 'State Settings' },
  { slug: 'work-orders', label: 'Work Orders' },
  { slug: 'purchase-orders', label: 'Purchase Orders' },
  { slug: 'terms', label: 'Terms' },
  { slug: 'po-letterheads', label: 'PO Letterheads' },
  { slug: 'tenders', label: 'Tenders' },
  { slug: 'tender-documents', label: 'Tender Docs' },
];

export const ReimbursementMastersPage = () => {
  const { showToast } = useToast();
  const [activeTab, setActiveTab] = useState('categories'); // slug or 'catalog' | 'gst-states' | 'item-categories'
  const [records, setRecords] = useState([]);
  const [categoriesList, setCategoriesList] = useState([]);
  const [parentFilterId, setParentFilterId] = useState('');
  const [includeInactive, setIncludeInactive] = useState(true);
  const [loading, setLoading] = useState(true);

  // Catalog / views data
  const [viewPayload, setViewPayload] = useState(null);

  // Edit / Create modal
  const [modalOpen, setModalOpen] = useState(false);
  const [editingRecord, setEditingRecord] = useState(null);
  const [nameInput, setNameInput] = useState('');
  const [parentIdInput, setParentIdInput] = useState('');
  const [dataJsonInput, setDataJsonInput] = useState('{}');
  const [saving, setSaving] = useState(false);

  const activeMeta = MASTER_SLUGS.find((m) => m.slug === activeTab);

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      if (activeTab === 'catalog') {
        const res = await reimbursementService.getCatalog();
        setViewPayload(res?.data || null);
        return;
      }
      if (activeTab === 'gst-states') {
        const res = await reimbursementService.getGstStates();
        setViewPayload(res?.data || []);
        return;
      }
      if (activeTab === 'item-categories') {
        const res = await reimbursementService.getItemCategories();
        setViewPayload(res?.data || []);
        return;
      }

      if (activeTab === 'sub-categories' && categoriesList.length === 0) {
        try {
          const catsRes = await reimbursementService.listMasters('categories', { includeInactive: true });
          const cats = Array.isArray(catsRes?.data) ? catsRes.data : [];
          setCategoriesList(cats);
        } catch {
          // ignore
        }
      }

      const params = { includeInactive };
      if (activeTab === 'sub-categories' && parentFilterId) {
        params.parentId = parentFilterId;
      }
      const res = await reimbursementService.listMasters(activeTab, params);
      const list = Array.isArray(res?.data) ? res.data : res?.data?.content || [];
      setRecords(list);
      if (activeTab === 'categories') {
        setCategoriesList(list);
      }
    } catch (err) {
      showToast(err?.message || `Failed to load ${activeTab}.`, 'error');
      setRecords([]);
    } finally {
      setLoading(false);
    }
  }, [activeTab, includeInactive, parentFilterId, categoriesList.length, showToast]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const openCreateModal = () => {
    setEditingRecord(null);
    setNameInput('');
    setParentIdInput(activeTab === 'sub-categories' ? parentFilterId || '' : '');
    setDataJsonInput(
      activeTab === 'sub-categories'
        ? JSON.stringify(
            {
              frequencies: ['MONTHLY', 'YEARLY'],
              type: 'Rent agreement',
              level: 'BLOCK',
              claimDocuments: [],
              paymentDocuments: [],
              processingDocuments: [],
            },
            null,
            2,
          )
        : '{}',
    );
    setModalOpen(true);
  };

  const openEditModal = async (rec) => {
    try {
      const res = await reimbursementService.getMaster(activeTab, rec.id);
      const full = res?.data || rec;
      setEditingRecord(full);
      setNameInput(full.name || '');
      setParentIdInput(full.parentId || '');
      setDataJsonInput(JSON.stringify(full.data || {}, null, 2));
      setModalOpen(true);
    } catch (err) {
      showToast(err?.message || 'Failed to read master record.', 'error');
    }
  };

  const handleSave = async (e) => {
    e.preventDefault();
    if (!nameInput.trim()) {
      showToast('Name is required.', 'error');
      return;
    }
    let parsedData = {};
    try {
      parsedData = dataJsonInput.trim() ? JSON.parse(dataJsonInput) : {};
    } catch {
      showToast('Data field must be valid JSON.', 'error');
      return;
    }

    setSaving(true);
    try {
      if (editingRecord) {
        const body =
          activeTab === 'categories'
            ? { name: nameInput.trim() }
            : {
                name: nameInput.trim(),
                parentId: parentIdInput.trim() || null,
                data: parsedData,
              };
        await reimbursementService.updateMaster(activeTab, editingRecord.id, body);
        showToast('Master record updated.', 'success');
      } else {
        const body = {
          name: nameInput.trim(),
          parentId: parentIdInput.trim() || null,
          data: parsedData,
        };
        await reimbursementService.createMaster(activeTab, body);
        showToast('Master record created.', 'success');
      }
      setModalOpen(false);
      loadData();
    } catch (err) {
      showToast(err?.message || 'Operation failed.', 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleToggleActive = async (rec) => {
    try {
      if (rec.active) {
        await reimbursementService.deactivateMaster(activeTab, rec.id);
        showToast(`Deactivated "${rec.name}".`, 'info');
      } else {
        await reimbursementService.activateMaster(activeTab, rec.id);
        showToast(`Activated "${rec.name}".`, 'success');
      }
      loadData();
    } catch (err) {
      showToast(err?.message || 'Status update failed.', 'error');
    }
  };

  const handleSetDefault = async (rec) => {
    try {
      await reimbursementService.setDefaultBankAccount(rec.id);
      showToast(`"${rec.name}" set as default bank account.`, 'success');
      loadData();
    } catch (err) {
      showToast(err?.message || 'Failed to set default bank account.', 'error');
    }
  };

  const handleDelete = async (rec) => {
    if (!window.confirm(`Soft-delete "${rec.name}" from ${activeTab}? Built-in categories/sub-categories are protected (409).`)) {
      return;
    }
    try {
      await reimbursementService.deleteMaster(activeTab, rec.id);
      showToast(`Deleted "${rec.name}".`, 'success');
      loadData();
    } catch (err) {
      showToast(err?.message || 'Delete refused by NetInfra.', 'error');
    }
  };

  const isReferenceTab = ['catalog', 'gst-states', 'item-categories'].includes(activeTab);

  return (
    <div className="page-container">
      <div className="page-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem', marginBottom: '1rem' }}>
        <div>
          <h1 className="page-title">Reimbursements — Billing Masters &amp; Catalog</h1>
          <p className="page-subtitle">
            All 15 NetInfra Billing Masters (`/api/billing/masters/&lt;slug&gt;`) and Read-Only Views
          </p>
        </div>
        <div style={{ display: 'flex', gap: '0.5rem' }}>
          <button type="button" className="btn-secondary" onClick={loadData} style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
            <LucideRefreshCw size={15} /> Refresh
          </button>
          {!isReferenceTab && (
            <button
              type="button"
              className="btn-primary"
              onClick={openCreateModal}
              title={activeMeta?.builtIn ? 'Categories & sub-categories are built in on NetInfra (returns 409)' : `Add ${activeMeta?.label}`}
              style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}
            >
              <LucidePlus size={16} /> Add {activeMeta?.label || 'Record'}
            </button>
          )}
        </div>
      </div>

      <NetInfraSessionBar onSessionChange={loadData} />

      {/* Master Slug Tabs */}
      <div className="card" style={{ padding: '0.75rem', marginBottom: '1rem', display: 'flex', flexWrap: 'wrap', gap: '0.4rem' }}>
        {MASTER_SLUGS.map((m) => (
          <button
            key={m.slug}
            type="button"
            className={activeTab === m.slug ? 'btn-primary' : 'btn-secondary'}
            style={{ fontSize: '0.76rem', padding: '0.35rem 0.7rem', display: 'inline-flex', alignItems: 'center', gap: '0.25rem' }}
            onClick={() => setActiveTab(m.slug)}
          >
            {m.builtIn && <LucideLock size={12} />}
            {m.label}
          </button>
        ))}
        <button type="button" className={activeTab === 'catalog' ? 'btn-primary' : 'btn-secondary'} style={{ fontSize: '0.76rem', padding: '0.35rem 0.7rem' }} onClick={() => setActiveTab('catalog')}>
          View: Catalog
        </button>
        <button type="button" className={activeTab === 'gst-states' ? 'btn-primary' : 'btn-secondary'} style={{ fontSize: '0.76rem', padding: '0.35rem 0.7rem' }} onClick={() => setActiveTab('gst-states')}>
          View: GST States
        </button>
        <button type="button" className={activeTab === 'item-categories' ? 'btn-primary' : 'btn-secondary'} style={{ fontSize: '0.76rem', padding: '0.35rem 0.7rem' }} onClick={() => setActiveTab('item-categories')}>
          View: Item Categories
        </button>
      </div>

      {/* Filters for master lists */}
      {!isReferenceTab && (
        <div className="card" style={{ padding: '0.75rem 1rem', marginBottom: '1rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '1rem', flexWrap: 'wrap' }}>
            <label style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem', fontSize: '0.82rem', cursor: 'pointer' }}>
              <input type="checkbox" checked={includeInactive} onChange={(e) => setIncludeInactive(e.target.checked)} />
              Include Inactive (`includeInactive=true`)
            </label>

            {activeTab === 'sub-categories' && (
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
                <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Parent Category:</span>
                <select className="form-input" style={{ width: 'auto', padding: '4px 10px', fontSize: '0.82rem' }} value={parentFilterId} onChange={(e) => setParentFilterId(e.target.value)}>
                  <option value="">All Categories</option>
                  {categoriesList.map((c) => (
                    <option key={c.id} value={c.id}>{c.name}</option>
                  ))}
                </select>
              </div>
            )}
          </div>

          {activeMeta?.builtIn && (
            <span style={{ fontSize: '0.76rem', color: '#92400e', background: '#fffbeb', border: '1px solid #fde68a', padding: '0.25rem 0.6rem', borderRadius: '6px' }}>
              Built-in NetInfra Master: rename, edit settings, and activate/deactivate are allowed; add/delete return 409.
            </span>
          )}
        </div>
      )}

      {/* Content */}
      {isReferenceTab ? (
        <div className="card" style={{ padding: '1rem' }}>
          <h3 style={{ marginTop: 0, textTransform: 'capitalize' }}>{activeTab.replace('-', ' ')}</h3>
          {loading ? (
            <div style={{ color: 'var(--text-muted)' }}>Loading...</div>
          ) : (
            <pre style={{ margin: 0, fontSize: '0.78rem', background: '#f8fafc', padding: '0.85rem', borderRadius: '8px', overflowX: 'auto', maxHeight: '65vh' }}>
              {JSON.stringify(viewPayload, null, 2)}
            </pre>
          )}
        </div>
      ) : (
        <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
          <div style={{ overflowX: 'auto' }}>
            <table className="data-table" style={{ width: '100%' }}>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Module / Type</th>
                  <th>Metadata Summary</th>
                  <th>Status</th>
                  <th style={{ textAlign: 'right' }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  <tr><td colSpan={5} style={{ textAlign: 'center', padding: '2rem', color: 'var(--text-muted)' }}>Loading {activeTab}...</td></tr>
                ) : records.length === 0 ? (
                  <tr><td colSpan={5} style={{ textAlign: 'center', padding: '2rem', color: 'var(--text-muted)' }}>No records in `{activeTab}`.</td></tr>
                ) : (
                  records.map((rec) => (
                    <tr key={rec.id}>
                      <td>
                        <div style={{ fontWeight: 700 }}>{rec.name}</div>
                        <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>{rec.id}</div>
                      </td>
                      <td style={{ fontSize: '0.8rem' }}>
                        {rec.module || '—'} / {rec.masterType || activeTab}
                      </td>
                      <td style={{ fontSize: '0.76rem', color: 'var(--text-muted)', maxWidth: '340px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {rec.data && Object.keys(rec.data).length > 0 ? JSON.stringify(rec.data) : '—'}
                      </td>
                      <td>
                        <span
                          style={{
                            padding: '2px 8px',
                            borderRadius: '999px',
                            fontSize: '0.72rem',
                            fontWeight: 700,
                            background: rec.active ? '#ecfdf5' : '#f1f5f9',
                            color: rec.active ? '#047857' : '#64748b',
                          }}
                        >
                          {rec.active ? 'ACTIVE' : 'INACTIVE'}
                        </span>
                      </td>
                      <td style={{ textAlign: 'right' }}>
                        <div style={{ display: 'inline-flex', gap: '0.3rem' }}>
                          <button type="button" className="btn-secondary" style={{ padding: '4px 8px' }} title="Edit" onClick={() => openEditModal(rec)}>
                            <LucideEdit size={14} />
                          </button>
                          <button type="button" className="btn-secondary" style={{ padding: '4px 8px' }} title={rec.active ? 'Deactivate' : 'Activate'} onClick={() => handleToggleActive(rec)}>
                            <LucidePower size={14} color={rec.active ? '#d97706' : '#059669'} />
                          </button>
                          {activeMeta?.hasDefaultAction && (
                            <button type="button" className="btn-secondary" style={{ padding: '4px 8px' }} title="Set Default Bank Account" onClick={() => handleSetDefault(rec)}>
                              <LucideStar size={14} />
                            </button>
                          )}
                          <button type="button" className="btn-secondary" style={{ padding: '4px 8px', color: '#dc2626' }} title="Delete" onClick={() => handleDelete(rec)}>
                            <LucideTrash2 size={14} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Create / Edit Modal */}
      {modalOpen && (
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(15, 23, 42, 0.6)', zIndex: 1000, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: '1rem' }}>
          <div className="card" style={{ width: '100%', maxWidth: '620px', maxHeight: '90vh', overflowY: 'auto', padding: '1.25rem' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.85rem' }}>
              <h3 style={{ margin: 0 }}>{editingRecord ? `Edit ${activeTab}` : `Add ${activeTab}`}</h3>
              <button type="button" className="btn-secondary" onClick={() => setModalOpen(false)} style={{ padding: '4px' }}>
                <LucideX size={16} />
              </button>
            </div>
            <form onSubmit={handleSave} style={{ display: 'flex', flexDirection: 'column', gap: '0.85rem' }}>
              <div>
                <label className="form-label">Name *</label>
                <input type="text" className="form-input" value={nameInput} onChange={(e) => setNameInput(e.target.value)} required />
              </div>

              {activeTab !== 'categories' && (
                <>
                  <div>
                    <label className="form-label">Parent ID (optional)</label>
                    <input type="text" className="form-input" value={parentIdInput} onChange={(e) => setParentIdInput(e.target.value)} placeholder="parentId or leave blank" />
                  </div>
                  <div>
                    <label className="form-label">Data Payload (JSON)</label>
                    <textarea
                      className="form-input"
                      rows={9}
                      style={{ fontFamily: 'monospace', fontSize: '0.8rem' }}
                      value={dataJsonInput}
                      onChange={(e) => setDataJsonInput(e.target.value)}
                    />
                  </div>
                </>
              )}

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem' }}>
                <button type="button" className="btn-secondary" onClick={() => setModalOpen(false)}>Cancel</button>
                <button type="submit" className="btn-primary" disabled={saving}>
                  {saving ? 'Saving...' : 'Save'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
